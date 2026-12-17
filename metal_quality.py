"""Checks shared by incremental collection and the immutable market report."""
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
import json
from pathlib import Path


def policy(folder):
    """Optional explicit publication dates. Do not infer from stock calendars."""
    path=Path(folder)/'metal_policy.json'
    if not path.is_file():
        return {},[]
    try:
        rules=json.loads(path.read_text(encoding='utf-8-sig'))
        if not isinstance(rules,dict):
            raise ValueError
        for key,rule in rules.items():
            source,code,unit,mode,field=key.split('|')
            dates=rule.get('dates',[])
            if (source not in ('FMB','LME','SMM') or not all((code,unit,mode,field))
                    or not isinstance(rule.get('label',''),str)
                    or not isinstance(dates,list) or type(rule.get('primary',False)) is not bool
                    or any(date.fromisoformat(d).isoformat()!=d for d in dates)):
                raise ValueError
        return rules,[]
    except (ValueError,TypeError,AttributeError,OSError):
        return {},['metal_policy.json 형식 확인 필요 · 자동 대표 지정 중지']


def catalogue(tables, records, lme, smm, rules, start, end, warnings):
    """One row per source series. No mixing averages, Payables or contracts."""
    meta={}
    history=defaultdict(dict)
    for name in ('보고용_금속시세','보고용_SMM'):
        for label,day,value,unit,mode,source,code,group,spec in tables.get(name,())[1:]:
            if mode not in ('Actual','Unspecified'):
                continue
            key=f'FMB|{code}|{unit}|{mode}|MID' if name=='보고용_금속시세' else f'SMM|{code}|{unit}|{mode}|AVG'
            meta[key]=(label,spec)
    for day,row in records.items():
        for key,value in row.items():
            if key in meta and value is not None:
                history[key][day]=value
    for r in smm:
        key=f"SMM|{r['code']}|{r['unit']}|Actual|AVG"
        if r['status']=='observed' and r['value'] is not None:
            history[key][r['market_date']]=r['value']
    for r in lme:
        key=f"LME|{r['instrument_id']}|{r['unit']}|Official|{r['side'].upper()}"
        meta[key]=(r['metal'],r['contract']+' '+r['side'])
        history[key][r['market_date']]=r['value']
    result=[('시리즈','품목','조건','최근 유효일','경과일','상태','누락 예정일','대표')]
    for key in sorted(set(meta)|set(rules)):
        rule=rules.get(key,{})
        days=history[key]
        latest=max(days,default=None)
        age=(date.fromisoformat(end)-date.fromisoformat(latest)).days if latest else None
        due={d for d in rule.get('dates',[]) if (not start or start<=d) and d<=end}
        gaps=sorted(due-days.keys())
        state=('미확인' if not latest else '누락' if gaps else '일정 충족' if due else '주기 미확인')
        if gaps or (key in rules and not latest):
            warnings.append(f'{key} · {state} · '+(', '.join(gaps[:5]) or '조회 범위 내 유효값 없음'))
        primary=rule.get('primary') and key.split('|')[3] in ('Actual','Official')
        result.append((key,*meta.get(key,(rule.get('label') or '등록 품목','')),latest,age,state,', '.join(gaps),'대표' if primary else ''))
    return result


def check_contract(cx, workspace, p):
    previous = cx.execute(
        """SELECT period_label,description FROM prices WHERE workspace_id=? AND symbol=?
           AND assessment_date=? AND price_mode=? AND unit=? AND view_key=?""",
        (workspace,p.symbol,p.date,p.price_mode,p.unit,p.view_key)).fetchone()
    if previous:
        period, description = previous
        def normalized(text):
            return ' '.join((text or '').split()).casefold()
        if period != p.period_label or (description and p.description and
                                       normalized(description) != normalized(p.description)):
            raise ValueError(f'{p.symbol} {p.date} 평가 기간 또는 상품 조건 충돌. FMB 저장 취소, 원본 유지')


def verified_days(prices):
    today = datetime.now(timezone(timedelta(hours=9))).date().isoformat()
    daily = defaultdict(set)
    for p in prices:
        if p.price_mode != 'Actual' or p.period_label or not p.mid or p.date > today:
            continue
        try:
            mid = Decimal(p.mid)
            if not mid.is_finite() or date.fromisoformat(p.date).isoformat()!=p.date:
                continue
            if (p.low and Decimal(p.low)>mid) or (p.high and Decimal(p.high)<mid):
                continue
        except (InvalidOperation,ValueError):
            continue
        daily[p.symbol,p.unit,p.date].add(mid)
    latest = {}
    for (symbol,unit,day),values in daily.items():
        if len(values)==1:
            latest[symbol,unit] = max(latest.get((symbol,unit),''),day)
    result = {}
    for (symbol,unit),day in latest.items():
        result[symbol] = min(day,result.get(symbol,day))
    return result


def repair_window(folder, db, workspace, normal, limit):
    """Extend the next authorized screen scan only for explicitly scheduled gaps."""
    import sqlite3
    from contextlib import closing
    rules,_ = policy(folder)
    if not rules or not limit:
        return normal
    today = datetime.now(timezone(timedelta(hours=9))).date()
    earliest = today-timedelta(days=limit)
    with closing(sqlite3.connect(db)) as cx:
        if not cx.execute("SELECT 1 FROM sqlite_master WHERE name='prices'").fetchone():
            return limit
        for key,rule in rules.items():
            src,code,unit,mode,field=key.split('|')
            if (src,mode,field)!=('FMB','Actual','MID'):
                continue
            due={date.fromisoformat(d) for d in rule.get('dates',[])}
            due={d for d in due if earliest<=d<=today}
            if not due:
                continue
            rows=cx.execute("""SELECT assessment_date,mid FROM prices WHERE workspace_id=?
                AND symbol=? AND unit=? AND price_mode='Actual' AND period_label=''
                AND assessment_date BETWEEN ? AND ? AND mid IS NOT NULL""",
                (workspace,code,unit,earliest.isoformat(),today.isoformat()))
            observed=defaultdict(set)
            for day,mid in rows:
                try:
                    value=Decimal(mid)
                    if value.is_finite():
                        observed[day].add(value)
                except InvalidOperation:
                    continue
            for d in due:
                if len(observed[d.isoformat()])!=1:
                    normal=max(normal,(today-d).days+1)
    return min(normal,limit)


def spreads(rows):
    """Input is validated LME Official data, never inferred or forward-filled."""
    groups = defaultdict(dict)
    for row in rows:
        if row['side']=='Ask' and row['unit']=='USD/t':
            groups[row['metal'],row['market_date']][row['contract']] = Decimal(row['value'])
    result = [('금속','고시일','Cash Ask','3개월 Ask','현물−3개월 (USD/t)')]
    for (metal,day),values in sorted(groups.items(),reverse=True):
        if 'Cash' in values and '3-month' in values:
            spot,forward = values['Cash'],values['3-month']
            result.append((metal,day,float(spot),float(forward),float(spot-forward)))
    return result
