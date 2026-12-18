from types import SimpleNamespace
from pathlib import Path
import json
import tempfile
import unittest


class WatchTests(unittest.TestCase):
    def test_negative_changes_are_numeric_and_formula_text_inert(self):
        from report_model import make_workbook_sheets
        from excel_secure import MANAGED
        ctx=SimpleNamespace(_sheets={'Daily':[('change_pct','description'),('-1.20','=A1')],
                '환율원본':[('전일대비',),('-0.90',)]},source_dates={},warnings=[],snapshot_id='',
                as_of='',label='',workspace_id='',start='',end='')
        sheets=make_workbook_sheets(ctx)
        self.assertEqual(sheets['Daily'][1],(-1.2,"'=A1"))
        self.assertEqual(sheets['환율원본'][1],(-0.9,))
        self.assertTrue({'금속_자료상태','LME_스프레드','KRX_일별원본','보고용_SMM','SMM_시세원본'}<=set(MANAGED))

    def test_public_iso_dates(self):
        from test_smm_public import fixture,CAPTURE
        from smm_public import parse
        rows=parse(fixture(day='2026-10-27'),captured_at=CAPTURE)['rows']
        self.assertEqual(len(rows),3)
        self.assertEqual({r['market_date'] for r in rows},{'2026-10-27'})

    def test_watch_sources(self):
        from desktop_watch import watch_items,palette
        def series(code,mode):
            return dict(code=code,mode=mode,source='FMB',id=code+mode,points=[dict(date='2026-01-01',value=1)])
        data={'metals':{'series':[series('MB-LI-0033','Actual'),series('MB-LI-0029','Forecast'),
                                  series('MB-LI-0029','Actual'),series('MB-BMS-0002','Actual')]}}
        rows=watch_items(data)
        self.assertEqual([r[0] for r in rows],['니켈','코발트','탄산리튬','USD'])
        self.assertEqual(rows[2][-1],'MB-LI-0029Actual')
        self.assertIsNone(rows[1][-1])
        self.assertEqual(palette('전지급 탄산리튬')[1:],('#ffffff','#101014'))
        self.assertNotEqual(palette('황산니켈'),palette('황산코발트'))

    def test_archive_only_extends_earlier_settlement(self):
        from watch_history import attach_history
        item=dict(source='LME',code='LME_NI_CASH_ASK',contract='Cash',mode='Official',side='Ask',
                  unit='USD/t',is_settlement=True,conditions='',points=[dict(date='2026-10-21',value=7)])
        previous=dict(item,points=[dict(date=d,value=8,status='observed') for d in ('2026-10-20','2026-10-21')])
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder)/'previous_mia_report.html').write_text("<tr data-history='"+json.dumps(previous)+"'></tr>")
            attach_history([item],folder)
        self.assertEqual([r['value'] for r in item['points']],[8,7])
        self.assertTrue(item['points'][0]['archive'])

    def test_report_opens_with_four_cards(self):
        from test_report_presentation import sample_context
        from report_exports import export_html
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'watch.html'
            export_html(sample_context(),path)
            html=path.read_text(encoding='utf8')
        strip=html.split('<section id="watch"',1)[1].split('<div id="metals">',1)[0]
        self.assertEqual(strip.count('<article class="quote"'),4)
        self.assertEqual([s.split('"')[0] for s in strip.split('<article class="quote" data-mark="')[1:]],
                         ['Ni','Co','Li','$'])

    def test_spark_preserves_gaps_and_flat_series(self):
        from watch_history import spark
        runs=spark([dict(date=f'2026-01-0{i}',value=v) for i,v in enumerate([2,None,2,2],1)])
        self.assertEqual(len(runs),2)
        self.assertEqual(runs[0]['y'],runs[1]['y'])
        self.assertEqual(runs[-1]['x'],235)

    def test_fmb_grid_label_is_not_a_url_and_tonnes_leave_payable_unchanged(self):
        from unittest.mock import patch
        from dataclasses import replace
        from test_report_presentation import sample_context
        from report_presentation import html_tables,tonne_series
        from report_model import _freeze_tables
        from watch_history import watch_items
        ctx=sample_context()
        tables=dict(ctx.tables)
        label='Lithium carbonate 99.5% min, spot, $/kg'
        tables['보고용_금속시세']=(tables['보고용_금속시세'][0],
            ('탄산리튬','2026-10-27',12,'$/kg','Actual','Chart','MB-LI-0029','리튬',label+' · FMB · $/kg · Actual'))
        ctx=replace(ctx,workspace_id='synthetic_workspace',tables=_freeze_tables(tables))
        source=dict(id='a',code='MB-LI-0029',source='FMB',source_url='Chart',mode='Actual',unit='$/kg',
                    points=[dict(date='2026-10-27',value=12)])
        data={'series':[source]}
        with patch('metal_dashboard.dashboard_data',return_value=data):
            cell=next(t for t in html_tables(ctx) if t['kind']=='metals')['rows'][0][0]
        self.assertEqual(cell['spec'],label)
        self.assertEqual(cell['history']['points'][0]['value'],12000)
        self.assertEqual(watch_items({'metals':data})[2][3][0]['value'],12000)
        self.assertEqual(tonne_series(dict(source,unit='% payable'))['points'][0]['value'],12)
        self.assertEqual(source['points'][0]['value'],12)
