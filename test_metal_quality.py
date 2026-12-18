import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from dataclasses import replace
import FastmarketsCollector_v3_4 as core
from storage_runtime import checkpoint_prices


class Quality(unittest.TestCase):
    def setUp(self):
        self.quote = core.Price('NI','2020-12-11','9','10','11',None,'USD/t',
                                'Nickel','Grid','Actual','AG Grid','v')

    def test_forecast_and_empty_mid_do_not_advance(self):
        p = self.quote
        with closing(sqlite3.connect(':memory:')) as cx:
            cx.execute('CREATE TABLE source_checkpoints(workspace_id,symbol,last_assessment_date,last_verified_at,PRIMARY KEY(workspace_id,symbol))')
            checkpoint_prices(cx,'w',[p,replace(p,date='2027-02-01',price_mode='Forecast'),
                              replace(p,date='2026-12-12',mid=None)],[{'codes':['NI']}])
            self.assertEqual(cx.execute('SELECT last_assessment_date FROM source_checkpoints').fetchone()[0],p.date)

    def test_no_overwrite_on_contract_collision(self):
        with tempfile.TemporaryDirectory() as folder:
            db=Path(folder)/'test.db'
            def save(row):
                core.save_sqlite(db,[row],[{'codes':['NI'],'description_by_code':{'NI':'Nickel'}}],
                                 dict(widget_count=1,found_symbols=['NI'],warnings=[]))
            save(self.quote)
            for row in (replace(self.quote,period_label='month'),replace(self.quote,description='Nickel CIF')):
                with self.assertRaises(ValueError):
                    save(row)
            save(replace(self.quote,mid='10.5'))
            save(replace(self.quote,mid='10.5'))
            with closing(sqlite3.connect(db)) as cx:
                self.assertEqual(cx.execute('SELECT description,period_label,mid FROM prices').fetchone(),('Nickel','','10.5'))
                self.assertEqual(cx.execute('SELECT count(*) FROM price_revisions').fetchone()[0],1)

    def test_spread_same_day_only(self):
        from metal_quality import spreads
        row=dict(metal='Nickel',market_date='2026-12-11',contract='Cash',side='Ask',value='14.3',unit='USD/t')
        other=dict(row,contract='3-month',value='14.1')
        self.assertEqual(spreads([row,other])[1][-1],0.2)
        for change in (dict(side='Bid'),dict(market_date='2026-12-10'),dict(unit='USD/kg')):
            self.assertEqual(len(spreads([row,dict(other,**change)])),1)

    def test_explicit_gaps_and_lookback(self):
        import json
        from datetime import datetime,timedelta,timezone
        from metal_quality import repair_window
        from report_model import build_context,make_accumulation_sheets
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            today=datetime.now(timezone(timedelta(hours=9))).date()
            missing=(today-timedelta(days=16)).isoformat()
            key='FMB|NI|USD/t|Actual|MID'
            (root/'metal_policy.json').write_text(json.dumps({key:{'dates':[missing],'primary':True}}))
            db=core.path_bundle(root)['db']
            core.save_sqlite(db,[replace(self.quote,date=today.isoformat())],[],
                             dict(widget_count=1,found_symbols=['NI'],warnings=[]))
            workspace=core.current_workspace()[1]
            self.assertEqual(repair_window(root,db,workspace,7,31),17)
            ctx=build_context(root)
            self.assertEqual(ctx.tables['금속_자료상태'][1][3:],(today.isoformat(),0,'누락',missing,'대표'))
            self.assertNotIn('금속_자료상태',make_accumulation_sheets(ctx))

    def test_reserved_cobalt_never_switches_to_another_market(self):
        from report_presentation import metal_sections
        cells=[[dict(text='코발트 현물',series_key=('LME_CO_CASH_ASK','USD/t','Official')),
                dict(text='10'),dict(text='2026.12.11')]]
        self.assertEqual(metal_sections({'rows':cells,'reserved':{1}})[0]['section'],'extra')
        cells[0][0]['primary']=True
        self.assertEqual(metal_sections({'rows':cells,'reserved':{1}})[0]['section'],'base')
