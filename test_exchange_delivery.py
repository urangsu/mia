import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import exchange_data as ex
import daily_delivery as mail


class ExchangeTests(unittest.TestCase):
    def test_receipt_order_and_no_copper_curve(self):
        from types import SimpleNamespace
        from exchange_report import panels
        rows=[(v,c,'2026-12-17',10,None,'') for v,c in (
            ('GFEX','LI-WR'),('Westmetall','NI-STOCK'),('GFEX','LC-WR'),
            ('SHFE','NI2701'),('SHFE','CU2701'))]
        sections=[dict(section='extra',rows=[[dict(text='수산화리튬')]])]
        result=panels(SimpleNamespace(tables={'거래소별시세':[()]+rows}),sections)
        self.assertEqual([r[0]['text'] for r in sections[0]['rows']],
                         ['LME 니켈 재고','탄산리튬 창고증권','수산화리튬','수산화리튬 창고증권'])
        self.assertEqual([c['title'] for c in result['curves']],['니켈'])

    def test_no_substitution_for_blank_settlement(self):
        rows=ex.smm_rows('LC2705',['2026-12-18 100 102 90 99 - +1 200 300 +5'])
        self.assertEqual(rows[0][3:],(99,None))
        with tempfile.TemporaryDirectory() as folder:
            db=Path(folder)/'test.db'
            self.assertEqual(ex.store(db,rows),1)
            self.assertEqual(ex.store(db,rows),0)
            self.assertEqual(ex.store(db,[rows[0][:-1]+(98,)]),1)
            self.assertEqual(ex.store(db,rows),0)

    def test_prefer_complete_pair_only(self):
        data=[('KRX','KOSPI','2026-12-17',22,None,''),('KRX','KOSPI','2026-12-16',20,None,'')]
        rows=[('KOSPI','2026-12-17',22,'2026-12-16',20,2,10,'pt','close_pair','naver')]
        stamp='2026-12-18T08:30:00+09:00'
        ex.prefer_indices(rows,data[:1],stamp,[])
        self.assertEqual(rows[0][-1],'naver')
        ex.prefer_indices(rows,data,stamp,[])
        self.assertEqual(rows[0][-2],'close_pair_krx')
        self.assertEqual(rows[0][5],2)

    def test_only_html_once_after_success(self):
        with tempfile.TemporaryDirectory() as folder,patch('keyring.get_password',return_value='fixture'),patch('smtplib.SMTP_SSL') as smtp:
            cfg=dict(mail_enabled=True,mail_from='sender@gmail.com',mail_to='receiver@example.org',data_dir=folder)
            path=Path(folder)/('report_'+'a'*16+'.html')
            path.write_text('a'*64+'<div class="quote"><div class="quote-name">Ni</div><div class="quote-value">123</div></div><script>bad()</script>')
            diag=dict(status='complete',reports=dict(html=str(path)),snapshot_id='a'*64,stages={})
            self.assertEqual(mail.deliver(cfg,dict(diag,fmb_failed=True)),'held')
            self.assertEqual(mail.deliver(cfg,diag),'sent')
            self.assertEqual(mail.deliver(cfg,diag),'duplicate')
            send=smtp.return_value.__enter__.return_value.send_message
            send.assert_called_once()
            body=send.call_args.args[0].get_body(('html',)).get_content()
            self.assertIn('123',body)
            self.assertNotIn('<script',body)
            self.assertEqual(len(list(send.call_args.args[0].iter_attachments())),1)


    def test_krx_static_metadata_has_no_trade_date(self):
        with patch('requests.get') as get:
            get.return_value.json.return_value={'OutBlock_1':[dict(ISU_CD='KR7000000000',ISU_SRT_CD='000000',MKT_TP_NM='KOSPI')]}
            self.assertEqual(len(ex.krx_rows('2026-12-17','sto/stk_isu_base_info','fixture')),1)
            with self.assertRaises(ValueError):
                ex.krx_rows('2026-12-17','sto/stk_bydd_trd','fixture')

    def test_forward_curve_and_same_day_fx(self):
        from types import SimpleNamespace
        from exchange_report import panels
        data=[(),('GFEX','LC2705','2026-12-17',105,100,''),
              ('ECB','USDCNY','2026-12-16',7,None,'')]
        cell=dict(series_key=('MB-LI-0029','$/kg','Actual'),history=dict(unit='USD/t',points=[dict(date='2026-12-17',value=12)]))
        def report():
            return panels(SimpleNamespace(tables={'거래소별시세':data}),[dict(section='base',rows=[[cell]])])
        self.assertIsNone(report()['history'][0]['spread'])
        data.append(('ECB','USDCNY','2026-12-17',7,None,''))
        self.assertEqual(report()['history'][0]['spread'],3)
        self.assertEqual(report()['curves'][0]['fourth'],'LC2704')
