import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

import krx_daily as k
import market_sessions as sessions


class MarketChecks(unittest.TestCase):
    def test_us_dst_holiday_early_close_and_grace(self):
        self.assertEqual(sessions.expected_pair('XNYS','2026-11-28T03:19:00+09:00')[0],'2026-11-25')
        self.assertEqual(sessions.expected_pair('XNYS','2026-11-28T03:20:00+09:00')[0],'2026-11-27')
        self.assertTrue(sessions.session_finished('XNYS','2026-07-06','2026-07-07T05:20:00+09:00'))
        self.assertFalse(sessions.session_finished('XNYS','2026-12-07','2026-12-08T05:20:00+09:00'))
        self.assertEqual(sessions.expected_pair('XKRX','2026-12-28T08:30:00+09:00')[0],'2026-12-24')

    def test_rank_is_not_a_close(self):
        from naver_markets import completion,INDICATORS
        ranks=[dict(rank=i,stock_code=f'{i:06}',market_cap='100',status='unverified',
                    raw_json=json.dumps(dict(kind='live_ranking',market_scope='KRX_ALL',market_cap_unit='억원')))
               for i in range(1,11)]
        stamp='2026-12-14T08:30:00+09:00'
        days=['2026-12-11','2026-12-10']
        indicators=[dict(instrument_id=c,market_date=d,status='final') for c in INDICATORS for d in days]
        rows=ranks+[dict(stock_code=c,market_date=d,status='final') for c in
                    [r['stock_code'] for r in ranks]+['005490'] for d in days]
        self.assertEqual(completion(rows,indicators,stamp),[])
        self.assertIn('005490',completion(rows[:-1],indicators,stamp))

    def test_krx_cache_and_reporting(self):
        import FastmarketsCollector_v3_4 as core
        import report_model as model
        def response(market,day,key):
            return [dict(BAS_DD=day.replace('-',''),ISU_CD='005490',ISU_NM='Example',
                         MKT_NM=market,TDD_CLSPRC='101' if day.endswith('11') else '99',MKTCAP='123000')]
        stamp=datetime.fromisoformat('2026-12-14T08:30:00+09:00')
        with tempfile.TemporaryDirectory() as folder, patch('keyring.get_password',return_value='fixture'), \
                patch.object(k,'fetch',side_effect=response) as fetch:
            db=core.path_bundle(Path(folder))['db']
            for count in (2,0):
                self.assertEqual(k.collect(db,lambda:False,['005490'],now=stamp)['count'],count)
            self.assertEqual(fetch.call_count,2)
            ctx=model.build_context(folder,captured_at=stamp.isoformat())
            self.assertEqual(ctx.tables['보고용_주가'][1][3:7],(101,'2026-12-10',99,2))
            self.assertNotIn('KRX_일별원본',model.make_accumulation_sheets(ctx))
            self.assertNotIn('fixture',str(ctx.to_dict()))

    def test_krx_rejects_wrong_date_and_conflict(self):
        with self.assertRaises(ValueError):
            k.parse([dict(ISU_CD='005490',BAS_DD='20260101')],'KOSPI','2026-12-11',{'005490'})
        stocks=[(),('005490','Example','2026-12-11',10,'2026-12-10',9,1,1,'원','close_pair_naver','')]
        k.supplement(stocks,[dict(day='2026-12-11',code='005490',price='11')],'2026-12-14T08:30:00+09:00',[])
        self.assertEqual(stocks[1][9],'conflict')
        self.assertIsNone(stocks[1][3])

    def test_denied_service_is_not_retried_or_logged_with_key(self):
        with tempfile.TemporaryDirectory() as folder,patch('keyring.get_password',return_value='fixture-secret'), \
                patch.object(k,'fetch',side_effect=PermissionError('fixture-secret')) as fetch:
            result=k.collect(Path(folder)/'test.db',lambda:False,['005490'],
                             now=datetime.fromisoformat('2026-12-14T08:30:00+09:00'))
            self.assertEqual(result['status'],'partial')
            self.assertEqual(fetch.call_count,2)
            self.assertNotIn('fixture-secret',str(result))
