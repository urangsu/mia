"""Explicit public-data diagnostics and date-bounded backfill. Never writes Excel or sends mail."""
import argparse
from datetime import date,datetime
from pathlib import Path

from exchange_data import SERVICES,collect,krx_rows
from market_sessions import expected_pair,KST


def main():
    parser=argparse.ArgumentParser()
    modes=parser.add_mutually_exclusive_group(required=True)
    modes.add_argument('--check-krx',action='store_true')
    modes.add_argument('--backfill',nargs=2,metavar=('START','END'))
    args=parser.parse_args()
    now=datetime.now(KST)
    if args.check_krx:
        import keyring
        key=keyring.get_password('MIA-KRX','AUTH_KEY')
        if not key:
            parser.error('KRX 키 미등록')
        day=expected_pair('XKRX',now)[0]
        failures=0
        for path in SERVICES:
            try:
                print(day,path,len(krx_rows(day,path,key)))
            except Exception as exc:
                failures+=1
                print(day,path,type(exc).__name__)
        return int(bool(failures))
    import exchange_calendars as xc
    import FastmarketsCollector_v3_4 as core
    start,end=map(date.fromisoformat,args.backfill)
    if start>end or end>=now.date() or (end-start).days>90:
        parser.error('과거 날짜 순으로 최대 91일을 지정하세요.')
    cfg=core.config_load()
    days=[d.date().isoformat() for d in xc.get_calendar('XSHG').sessions_in_range(str(start),str(end))]
    with core.exclusive_browser_job():
        result=collect(core.path_bundle(Path(cfg['data_dir']))['db'],lambda:False,cfg.get('ak_python'),days)
    print(result)
    return int(result['status']!='complete')


if __name__=='__main__':
    raise SystemExit(main())
