"""Opt-in domestic close fallback. No browser, no API key in files or URLs."""
from contextlib import closing
from datetime import datetime
from decimal import Decimal
import json
import re
import sqlite3
import time

from market_sessions import expected_pair, KST

BASE = 'https://data-dbg.krx.co.kr/svc/apis/sto/'
MARKETS = {'KOSPI':'stk_bydd_trd', 'KOSDAQ':'ksq_bydd_trd'}


def fetch(market, day, key):
    import requests
    response = requests.get(BASE+MARKETS[market], params={'basDd':day.replace('-','')},
                            headers={'AUTH_KEY':key}, timeout=(3,5), allow_redirects=False)
    if response.status_code in (401,403):
        raise PermissionError('KRX service not authorized')
    if response.status_code != 200:
        raise ValueError('KRX response unavailable')
    return response.json()['OutBlock_1']


def parse(rows, market, day, wanted):
    result = {}
    for row in rows:
        code = row.get('ISU_CD')
        if code not in wanted:
            continue
        if row.get('BAS_DD') != day.replace('-','') or row.get('MKT_NM') != market:
            raise ValueError('KRX market or date mismatch')
        price = str(row.get('TDD_CLSPRC'))
        cap = str(row.get('MKTCAP'))
        if not all(re.fullmatch('[1-9][0-9]{0,21}',x) for x in (price,cap)):
            continue
        item = (market,code,day,str(row.get('ISU_NM') or code),price,cap)
        if result.setdefault(code,item) != item:
            raise ValueError('KRX duplicate conflict')
    return list(result.values())


def collect(db, cancelled, codes, *, now=None):
    from naver_markets import _previous_rank_names
    from naver_close import is_verified_close
    now = now or datetime.now(KST)
    dates = expected_pair('XKRX',now)
    targets = {c for c in codes if isinstance(c,str) and re.fullmatch('[0-9]{6}',c)}
    with closing(sqlite3.connect(db)) as cx:
        cx.row_factory = sqlite3.Row
        tables = {r[0] for r in cx.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if 'naver_raw_captures' in tables:
            targets.update(_previous_rank_names(cx))
        if not targets or len(targets)>40:
            return dict(status='partial',warnings=['KRX 관심 종목은 1~40개로 지정하세요.'])
        missing = {day:set(targets) for day in dates}
        if 'equity_rank_snapshots' in tables:
            for row in cx.execute('SELECT * FROM equity_rank_snapshots WHERE market_date IN (?,?)',dates):
                if is_verified_close(dict(row)) and row['price'] and row['unit']=='원':
                    missing[row['market_date']].discard(row['stock_code'])
        # Fetch both dates for any incomplete NAVER pair. Never combine providers.
        needed = set.union(*missing.values())
        missing = {day:set(needed) for day in dates}
        if 'krx_daily' in tables:
            for code,day in cx.execute('SELECT code,day FROM krx_daily WHERE day IN (?,?)',dates):
                missing[day].discard(code)
    if not any(missing.values()):
        return dict(status='complete',count=0)
    try:
        import keyring
        key = keyring.get_password('MIA-KRX','AUTH_KEY')
    except Exception:
        key = None
    if not key:
        return dict(status='partial',warnings=['KRX 키 미등록 · Windows 자격 증명 MIA-KRX 확인'])
    count = 0
    warnings = []
    deadline = time.monotonic()+20
    denied = set()
    for day,wanted in missing.items():
        for market in MARKETS:
            if cancelled():
                return dict(status='cancelled',count=count)
            if not wanted or time.monotonic()>=deadline:
                break
            if market in denied:
                continue
            try:
                batch = parse(fetch(market,day,key),market,day,wanted)
            except PermissionError:
                denied.add(market)
                warnings.append(f'KRX {market} 인증 거부 · 인증키 및 개별 일별매매정보 서비스 승인 확인')
                continue
            except Exception:
                warnings.append(f'KRX {market} {day} 응답 또는 서비스 권한 확인')
                continue
            if not batch or cancelled():
                continue
            with closing(sqlite3.connect(db)) as cx,cx:
                cx.execute("""CREATE TABLE IF NOT EXISTS krx_daily(
                    market TEXT,code TEXT,day TEXT,name TEXT,price TEXT,cap_krw TEXT,
                    captured_at TEXT,PRIMARY KEY(market,code,day))""")
                cx.executemany('INSERT OR IGNORE INTO krx_daily VALUES(?,?,?,?,?,?,?)',
                               [(*r,now.isoformat()) for r in batch])
            wanted.difference_update(r[1] for r in batch)
            count += len(batch)
        if wanted:
            warnings.append(f'KRX {day} 미확인 {len(wanted)}종목')
    return dict(status='partial' if warnings else 'complete',count=count,warnings=warnings)


def supplement(stocks, rows, capture, warnings):
    """Keep the two closes on one source. Never replace a conflicting quote."""
    if not rows:
        return
    try:
        days = expected_pair('XKRX',capture)
    except Exception:
        warnings.append('KRX 기대 거래일 미확인')
        return
    by_code = {}
    for row in rows:
        if row['day'] in days:
            by_code.setdefault(row['code'],{})[row['day']] = row
    indexes = {row[0]:i for i,row in enumerate(stocks) if i}
    for code,pair in sorted(by_code.items()):
        i = indexes.get(code)
        if i and stocks[i][9].startswith('close_pair'):
            current = stocks[i]
            if any(day in pair and Decimal(pair[day]['price'])!=Decimal(str(value))
                   for day,value in ((current[2],current[3]),(current[4],current[5])) if value is not None):
                stocks[i] = (*current[:3],None,current[4],None,None,None,'원','conflict',current[10])
                warnings.append(code+' KRX 종가 충돌 · 표시 보류')
            continue
        if len(pair)!=2:
            continue
        a,b = (pair[d] for d in days)
        if a['market']!=b['market']:
            continue
        x,y = int(a['price']),int(b['price'])
        item = (code,a['name'],days[0],x,days[1],y,x-y,round((x-y)*100/y,6),
                '원','close_pair_krx',BASE+MARKETS[a['market']])
        if i:
            stocks[i]=item
        else:
            stocks.append(item)
