"""Read-only HTML projection; storage precision/provenance remain unchanged."""
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from urllib.parse import urlsplit
import re

KST = timezone(timedelta(hours=9))
LABELS = {'KOSPI':'코스피','KOSDAQ':'코스닥','SP500':'S&P 500','NASDAQ':'나스닥',
          'KR3Y':'한국 국고채 3년','KR_CORP_AA_3Y':'회사채 3년 AA−',
          'US10Y':'미국 국채 10년','KR10Y':'한국 국채 10년','GOLD':'금 선물','WTI':'WTI 원유'}


def _number(value):
    try:
        number = Decimal(str(value))
        return number if number.is_finite() else None
    except (InvalidOperation, ValueError, TypeError):
        return None


def percentage(value, *, signed=True):
    number = _number(value)
    if number is None:
        return '—'
    number = number.quantize(Decimal('.1'), rounding=ROUND_HALF_UP)
    if not number:
        number = abs(number)
    return ('+' if signed and number > 0 else '') + format(number, '.1f') + '%'


def number_text(value, *, signed=False):
    number = _number(value)
    if number is None:
        return '—'
    rounded = number.quantize(Decimal('.01'), rounding=ROUND_HALF_UP)
    # A tiny observed change must not silently become zero.
    text = format(number, ',f') if number and not rounded else format(abs(rounded) if not rounded else rounded, ',.2f')
    text = text.rstrip('0').rstrip('.') if '.' in text else text
    return ('+' if signed and number > 0 else '') + text


def safe_url(value):
    for candidate in str(value or '').split(' / '):
        try:
            parsed = urlsplit(candidate.strip())
            if (parsed.scheme in ('http','https') and parsed.hostname and not parsed.username and not parsed.password
                    and not any(c.isspace() or ord(c)<32 for c in candidate)):
                return candidate.strip()
        except ValueError:
            pass
    return ''


def _day(value):
    return str(value or '')[:10].replace('-', '.') or '기준일 미확인'


def _stamp(value):
    try:
        stamp = datetime.fromisoformat(str(value).replace('Z','+00:00'))
        if stamp.tzinfo is not None:
            return stamp.astimezone(KST)
    except ValueError:
        pass
    return None


def capture_label(values):
    stamps = sorted(stamp for value in values if (stamp := _stamp(value)))
    if not stamps:
        return '수집시각 미확인'
    first,last = stamps[0],stamps[-1]
    label = last.strftime('%Y.%m.%d %H:%M')
    if first != last:
        label = first.strftime('%Y.%m.%d %H:%M')+'–'+last.strftime('%H:%M' if first.date()==last.date() else '%Y.%m.%d %H:%M')
    return '수집 '+label+' KST'


def _records(context,name):
    rows = context.tables.get(name,())
    return [dict(zip(rows[0],row)) for row in rows[1:]] if rows else []


def _name(text,source='',note=''):
    return dict(text=str(text or '이름 미확인'),href=safe_url(source),css='name',note=note)


def _display_unit(unit):
    unit = str(unit or '').strip()
    if unit in ('point','points','포인트'):
        return 'pt'
    if unit=='KRW':
        return '원'
    basis = re.fullmatch(r'KRW/(\d+) (USD|EUR|JPY|CNH|CNY)',unit)
    if basis:
        amount,currency = basis.groups()
        return '원/'+('' if amount=='1' else amount)+currency
    if unit.casefold().replace(' ','') == '%payable':
        return '%'
    return re.sub(r'^(?:US\$|\$|USD)\s*', 'USD', unit, flags=re.I).replace('/tonne','/t')


def _value(value, *, percent=False,signed=False,unit=''):
    number = _number(value)
    css = 'numeric'
    if signed and number:
        css += ' positive' if number>0 else ' negative'
    text = percentage(value,signed=signed) if percent else number_text(value,signed=signed)
    suffix = _display_unit(unit)
    if percent:
        suffix = suffix.replace('%','').strip()
    if number is not None and suffix:
        text += ' '+suffix
    return dict(text=text,css=css,href='',note='')

def _cap_value(value, unit, *, signed=False):
    number = _number(value)
    unit = str(unit or '').strip()
    scale = {'억원': Decimal('10000'), '원': Decimal('1e12'), 'KRW': Decimal('1e12'),
             '조원': Decimal(1)}.get(unit)
    if number is None or not unit or unit == '미확인':
        return _value(None)
    if scale is None:
        return _value(number, unit=unit, signed=signed)
    converted = number / scale
    cell = _value(converted, unit='조원', signed=signed)
    rounded = converted.quantize(Decimal('1'), rounding=ROUND_HALF_UP)
    if converted and not rounded:
        cell['text'] = ('−' if converted < 0 else '+' if signed else '') + '<1 조원'
    else:
        cell['text'] = format(abs(rounded) if not rounded else rounded, '+,.0f' if signed and rounded else ',.0f') + ' 조원'
    return cell

def tonne_scale(unit):
    """Metric tonnes per quoted mass. Ratios, currencies and assays stay separate."""
    basis=str(unit or '').lower().replace(' ','').replace('us$','usd').replace('$','usd')
    return {'usd/lb':Decimal('0.00045359237'),'usd/kg':Decimal('0.001'),
            'usd/t':Decimal(1),'usd/mt':Decimal(1),'usd/tonne':Decimal(1)}.get(basis)


def tonne_series(series):
    scale=tonne_scale(series.get('unit'))
    if scale is None:
        return series
    points=[]
    for point in series['points']:
        value=_number(point['value'])
        points.append(dict(point,value=float(value/scale) if value is not None else None))
    return dict(series,points=points,unit='USD/t')


def _metal_value(label, value, unit):
    scale=tonne_scale(unit)
    number=_number(value)
    if scale is not None:
        return _value(number/scale if number is not None else None,unit='USD/t')
    return _value(value, percent='%' in str(unit), unit=unit)


def _table(kind,title,subtitle,headers,rows, *, overview=False):
    return dict(kind=kind,name=title,subtitle=subtitle,headers=headers,rows=rows,overview=overview)


def _groups(rows,*keys):
    groups = defaultdict(list)
    for row in rows:
        groups[tuple(row.get(key) or '' for key in keys)].append(row)
    return sorted(groups.items(),key=lambda item:tuple(str(v) for v in item[0]),reverse=True)


def _latest_caps(rows):
    """Latest capture-day cohort, no price-only history or old-code forward fill."""
    samples = [r for r in rows if _number(r.get('시가총액')) is not None]
    if not samples:
        return []
    cohort = max((r.get('수집시각') or r.get('시장일') or '')[:10] for r in samples)
    samples = [r for r in samples if (r.get('수집시각') or r.get('시장일') or '')[:10]==cohort]
    selected = defaultdict(list)
    for row in samples:
        selected[row.get('코드') or row.get('종목명')].append(row)
    result = []
    for candidates in selected.values():
        latest = max(r.get('수집시각') or r.get('시장일') or '' for r in candidates)
        newest = [r for r in candidates if (r.get('수집시각') or r.get('시장일') or '')==latest]
        row = dict(newest[-1])
        if len({(str(r.get('시가총액')),r.get('단위'),r.get('종목명')) for r in newest})>1:
            row['시가총액'] = None
        result.append(row)
    return sorted(result,key=lambda r:(r.get('순위') or 999,r.get('코드') or ''))


def _age_note(context, day):
    try:
        age = (datetime.fromisoformat(str(getattr(context,'end',None))).date() - datetime.fromisoformat(str(day)).date()).days
    except (ValueError, TypeError):
        return ''
    return f'{age}일 경과' if age >= 30 else ''


def _reader_metals(context):
    """Collapse corroborating views only in the reader projection."""
    rows = _records(context, '보고용_금속시세')
    def identity(r):
        condition = str(r.get('원본 조건') or '').removesuffix(' · '+str(r.get('구분')))
        return (r.get('코드'), r.get('품목명'), r.get('고시일'), r.get('단위'), _number(r.get('Mid')), condition)
    actual = Counter(identity(r) for r in rows if r.get('구분')=='Actual' and r.get('출처') in ('AG Grid','Chart'))
    kept, skipped = [], Counter()
    for r in rows:
        key = identity(r)
        if (r.get('구분')=='Unspecified' and r.get('출처')=='Chart' and all(key[:4])
                and key[4] is not None and actual[key]):
            actual[key] -= 1
            skipped[key[1:5]] += 1
        else:
            kept.append(r)
    return kept, skipped


def presentation_tables(context):
    """Semantic display cells, grouped by actual date; never changes context."""
    tables = []
    metals, skipped = _reader_metals(context)
    for (day,),rows in _groups(metals+_records(context,'보고용_SMM'),'고시일'):
        body = []
        for row in rows:
            unit = str(row.get('단위') or '단위 미확인')
            note = ''
            if row.get('구분')=='Forecast':
                note = '전망치'
            source = row.get('출처')
            if (not safe_url(source) and source in ('Chart','AG Grid','FMB')
                    and re.fullmatch(r'[a-zA-Z0-9_-]{12,80}',context.workspace_id)):
                source = 'https://dashboard.fastmarkets.com/w/'+context.workspace_id+'/'
            cell = _name(row.get('품목명'),source,note)
            cell['detail'] = (row.get('원본 조건') or '').replace('$/','USD/')
            cell['spec'] = (row.get('원본 조건') or '').split(' · FMB · ')[0]
            cell['raw_price'] = _number(row.get('Mid'))
            cell['series_key'] = (row.get('코드'),row.get('단위'),row.get('구분'))
            body.append([cell,_metal_value(cell['text'],row.get('Mid'),unit)])
        tables.append(_table('metals','금속 가격 ('+_day(day)+')','',('품목','가격'),body))
    for (day,),rows in _groups(_records(context,'보고용_LME'),'고시일'):
        body = [[_name(r['금속']+(' 현물' if r['계약']=='Cash' else ' 3개월물'),r.get('출처')),_metal_value(r['금속'],r.get('가격'),r.get('단위'))] for r in rows]
        for item,r in zip(body,rows):
            item[0]['series_key']=('LME_'+{'니켈':'NI','구리':'CU','코발트':'CO'}[r['금속']]+'_'+('CASH' if r['계약']=='Cash' else '3M')+'_ASK',r['단위'],'Official')
        tables.append(_table('metals','금속 공식가격 ('+_day(day)+')','Ask · 현물은 Official Settlement',('금속','가격'),body))
    for (day,),rows in _groups(_records(context,'보고용_환율'),'고시일'):
        body = []
        for row in rows:
            source = safe_url(row.get('출처'))
            if not source and row.get('출처') in ('SMBS','서울외국환중개'):
                source = 'http://www.smbs.biz/ExRate/StdExRate.jsp'
            unit = row.get('단위') or ''
            body.append([_name(row.get('통화'),source),_value(row.get('매매기준율'),unit=unit),_value(row.get('전일대비'),signed=True,unit='원')])
        tables.append(_table('fx','환율 ('+_day(day)+')','매매기준율',('통화','기준율','전일 대비'),body))
    for name,kind,title in (('보고용_시장지표','market','시장지표'),('보고용_주가','stocks','주가')):
        for (day,prior),rows in _groups(_records(context,name),'시장일','비교일'):
            body = []
            for row in rows:
                unit = row.get('단위') or ''
                label = row.get('종목명') or LABELS.get(row.get('지표'),row.get('지표'))
                change = _value(row.get('전일대비'),signed=True,unit=unit)
                if unit=='%' and _number(row.get('전일대비')) is not None:
                    # Yield changes: percentage points -> basis points, not % return.
                    change['text'] = percentage(_number(row['전일대비'])*100).replace('%',' bp')
                item=_name(label,row.get('출처'))
                if row.get('상태')=='close_pair_krx':
                    item['note']='KRX'
                item['session_status']=row.get('상태')
                body.append([item,_value(row.get('수치'),percent=unit=='%',unit=unit),
                    _value(row.get('비교종가'),percent=unit=='%',unit=unit),change,
                    _value(row.get('등락률(%)'),percent=True,signed=True)])
            subtitle = '확정 종가' if kind=='stocks' else '확정 종가 비교'
            if any(r.get('상태') in ('calendar_unverified','stale_history','missing_history') for r in rows):
                subtitle = '관측 종가 · 최신 거래일 확인 필요'
            tables.append(_table(kind,title+' ('+_day(day)+')',subtitle,
                ('종목' if kind=='stocks' else '지표','종가','비교 ('+_day(prior)+')','등락','등락률'),body))
    cap_report = _records(context,'보고용_시총')
    raw_caps = _records(context,'증시_시총스냅샷')
    # A quarantined current report value must never be replaced by raw cache.
    caps = cap_report if cap_report else _latest_caps(raw_caps)
    for (day,prior,unit),rows in _groups(caps,'시장일','비교수집일','단위'):
        capture = any(r.get('수집시각') for r in rows)
        subtitle = capture_label([r.get('수집시각') for r in rows])+' · 확정 종가 아님' if capture else '시장 기준일 '+_day(day)
        comparison = any('비교시총' in r for r in rows)
        if comparison:
            subtitle += ' · 수집 스냅샷 비교 ('+_day(prior)+')' if prior else ' · 첫 수집: 이전 비교 자료 없음'
        headers = ['순위','종목','시가총액']+(['비교 시총','증감','등락률'] if comparison else [])
        body = []
        for row in rows:
            item = [_value(row.get('순위')),_name(row.get('종목명'),row.get('출처')),_value(row.get('시가총액') if unit and unit!='미확인' else None,unit=unit)]
            if comparison:
                item += [_value(row.get('비교시총'),unit=unit),_value(row.get('시총증감'),signed=True,unit=unit),_value(row.get('등락률(%)'),percent=True,signed=True)]
            body.append(item)
        tables.append(_table('caps','시가총액'+(' · 수집 스냅샷' if capture else ' ('+_day(day)+')'),subtitle,headers,body))
    # One metal surface. Dates belong to individual observations, not duplicate
    # sections. Sources remain distinct instruments, never interchangeable prices.
    metal_tables = [table for table in tables if table['kind']=='metals']
    from metal_dashboard import dashboard_data
    series = dashboard_data(context)['series']
    from watch_history import attach_history
    attach_history(series,quotes=getattr(context,'prior_lme',()))
    metal_rows = []
    for table in metal_tables:
        day = table['name'].split('(',1)[-1].rstrip(')')
        for row in table['rows']:
            row.append(dict(text=day,href='',css='date',note=_age_note(context,day.replace('.','-'))))
            metal_rows.append(row)
    for row in metal_rows:
        name = row[0]
        key=name.get('series_key')
        matches = [s for s in series if
                   ((key and (s['code'],s['unit'],s['mode'])==key) or (not key and s['name']==name['text'])) and
                   (not name.get('href') or safe_url(s.get('source_url'))==name['href'] or
                    (s.get('source')=='FMB' and s.get('source_url') in ('Chart','AG Grid','FMB')
                     and key and key[0].startswith('MB-') and urlsplit(name['href']).hostname=='dashboard.fastmarkets.com'))]
        if len(matches)>1:
            matches=[s for s in matches if s.get('conditions','').split(' · FMB · ')[0]==name.get('spec')]
        if len(matches)>1 and all(s.get('source')=='FMB' for s in matches):
            # Duplicate dashboard views can cover different periods. Keep one
            # validated series with the reported quote, never splice views.
            day=row[-1]['text'].replace('.','-')
            valid=[s for s in matches if s['points'] and s['points'][-1]['date']==day
                   and name.get('raw_price') is not None and _number(s['points'][-1]['value'])==name['raw_price']]
            if valid:
                matches=[max(valid,key=lambda s:sum(p['value'] is not None for p in s['points']))]
        if len(matches)==1 and matches[0]['points']:
            history = tonne_series(matches[0])
            name['spec']=name.get('spec') or history.get('conditions','').split(' · FMB · ')[0]
            name['history'] = dict(history, unit=_display_unit(history['unit']))
    tables = [t for t in tables if t['kind']!='metals']
    if metal_rows:
        tables.insert(0,_table('metals','금속 가격','품목을 누르면 저장된 가격 추이를 확인할 수 있습니다.',
                              ('품목','가격','고시일'),metal_rows))
    order = {'metals':0,'fx':1,'market':2,'caps':3,'stocks':4}
    tables.sort(key=lambda table:order[table['kind']])
    names = {str(r.get('코드')):r.get('종목명') for r in cap_report+raw_caps+_records(context,'보고용_주가')}
    for (day,),rows in _groups(_records(context,'보고용_종합'),'시장·고시일'):
        body = []
        for row in rows:
            if row.get('구분')=='금속 LME' and str(row.get('종목')).startswith('구리 3-'):
                continue
            label = names.get(str(row.get('종목'))) or LABELS.get(row.get('종목'),row.get('종목'))
            unit = row.get('단위') or ''
            key = (row.get('종목'), day, unit, _number(row.get('수치')))
            if row.get('구분')=='금속' and row.get('상태')=='Unspecified' and row.get('출처')=='Chart' and skipped[key]:
                skipped[key] -= 1
                continue
            if row.get('구분')=='시총':
                value = _cap_value(row.get('수치'),unit)
            elif str(row.get('구분')).startswith('금속'):
                value = _metal_value(label,row.get('수치'),unit)
            else:
                value = _value(row.get('수치'),percent='%' in unit,unit=unit)
                if row.get('종목') in ('US10Y','KR10Y','KR3Y','KR_CORP_AA_3Y') and key[-1] is not None:
                    value['text'] = f'{key[-1]:.3f}%'
            body.append([_name(label,row.get('출처')),value])
        tables.append(_table('overview','종합 ('+_day(day)+')','',('항목','수치'),body,overview=True))
    return tables


def equity_table(context):
    caps=_records(context,'보고용_시총') or _latest_caps(_records(context,'증시_시총스냅샷'))
    stocks=_records(context,'보고용_주가')
    codes={str(cap.get('코드')) for cap in caps}
    caps=list(caps)
    for stock in stocks:
        code=str(stock.get('코드'))
        if code not in codes and re.fullmatch('[0-9]{6}',code) and str(stock.get('상태')).startswith('close_pair'):
            caps.append({'코드':code,'종목명':stock.get('종목명'),'출처':stock.get('출처')})
            codes.add(code)
    if not any(str(cap.get('코드'))=='005490' for cap in caps):
        # Keep the watchlist entry visible without inventing a rank or observation.
        caps=[*caps,{'코드':'005490','종목명':'POSCO홀딩스',
                     '출처':'https://stock.naver.com/domestic/stock/005490/price'}]
    body=[];stock_days=set()
    for cap in caps:
        code=str(cap.get('코드') or '')
        candidates = [s for s in stocks if code and str(s.get('코드')) == code and s.get('시장일')]
        day = max((s['시장일'] for s in candidates), default='')
        matches = [s for s in candidates if s['시장일'] == day]
        stock = matches[0] if len(matches) == 1 else {}
        status = stock.get('상태')
        note = ''
        if status in ('stale_history', 'calendar_unverified', 'missing_history','conflict'):
            note = '최근 종가 확인 필요 · ' + _day(day)
            stock = {}
        elif stock and not status and cap.get('시장일') and day != cap['시장일']:
            stock = {}
        if stock and _number(stock.get('수치')) is not None:
            stock_days.add(stock['시장일'])
        change=_value(stock.get('전일대비'),signed=True,unit='원')
        if _number(stock.get('등락률(%)')) is not None:
            change['text']+=' ('+percentage(stock['등락률(%)'])+')'
        name=_name(cap.get('종목명'),cap.get('출처'))
        if re.fullmatch(r'[0-9]{6}',code):
            name['logo']='https://ssl.pstatic.net/imgstock/fn/real/logo/stock/Stock'+code+'.svg'
        price = _value(stock.get('수치'),unit='원')
        price['note'] = note
        body.append([_value(cap.get('순위')),name,
            _cap_value(cap.get('시가총액'),cap.get('단위')),price,change])
    cap_days=sorted({str(r['시장일']) for r in caps if r.get('시장일')})
    cap_basis=capture_label(r.get('수집시각') for r in caps)
    if cap_basis!='수집시각 미확인':
        stamps = [stamp for r in caps if (stamp := _stamp(r.get('수집시각')))]
        age = _age_note(context,max(stamps).date().isoformat()) if stamps else ''
        cap_basis='시총 '+cap_basis+' (스냅샷)' + (' · '+age+' · 과거 순위' if age else '')
    elif cap_days:
        cap_basis='시총 기준일 '+', '.join(map(_day,cap_days))
    else:
        cap_basis='시총 기준일 미확인'
    stock_basis='주가 종가 '+', '.join(map(_day,sorted(stock_days))) if stock_days else '주가 종가 미확인'
    return _table('caps','주가·시가총액',cap_basis+' · '+stock_basis,
        ('순위','종목','시가총액','주가','등락(등락률)'),body)


def html_tables(context):
    tables=presentation_tables(context)
    primary={row[0]:row[1] for row in context.tables.get('금속_자료상태',())[1:] if row[-1]}
    result=[t for t in tables if t['kind'] not in ('caps','stocks')]
    bond_labels={'미국 국채 10년','한국 국채 10년','한국 국고채 3년','회사채 3년 AA−'}
    for table in result:
        if table['kind']=='metals':
            table['reserved']={metal_priority(label) for label in primary.values() if label!='등록 품목'}
            table['rows']=order_metal_rows(table['rows'])
            table['subtitle']=''
        if table['kind']=='market':
            table['rows']=[r for r in table['rows'] if r[0]['text'] not in bond_labels]
            if table['rows'] and all(str(r[0].get('session_status')).startswith('close_pair') for r in table['rows']):
                table['subtitle']='확정 종가 비교'
        for row in table['rows']:
            row[0]['icon'] = indicator_icon(table['kind'], row[0]['text'])
            if table['kind']=='metals':
                rank=metal_priority(row[0]['text'])
                mark={0:'Ni',1:'Co',2:'LC',3:'Mn',5:'BM'}.get(rank,'')
                if not mark and any(word in row[0]['text'].casefold() for word in ('구리','copper')):
                    mark='Cu'
                row[0]['metal_mark']=mark
                code,unit,mode = row[0].get('series_key') or ('','','')
                source,field = (('LME','ASK') if mode=='Official' else
                                ('SMM','AVG') if code and code.startswith('SMM-') else ('FMB','MID'))
                row[0]['market']=source if code else ''
                row[0]['primary']=f'{source}|{code}|{unit}|{mode}|{field}' in primary
                if mode=='Unspecified':
                    row[0]['note']='관측 유형 미확인'
    combined=equity_table(context)
    if combined['rows']:result.append(combined)
    for table in result:
        for row in table['rows']:
            for cell in row:
                if cell.get('css','').endswith('negative') and cell['text'].startswith('-'):
                    cell['text']='△'+cell['text'][1:].replace('(-','(△')
    return [t for t in result if t['rows']]


def indicator_icon(kind, label):
    if kind == 'fx':
        return {'USD':'us','EUR':'eu','JPY':'jp','CNH':'cn','CNY':'cn','GBP':'gb'}.get(label,'fx')
    if kind == 'metals':
        return {2:'lithium',5:'recycle'}.get(metal_priority(label),'metal')
    if kind == 'market':
        return {'코스피':'kr','코스닥':'kr','S&P 500':'us','나스닥':'us',
                '금 선물':'gold','WTI 원유':'oil'}.get(label,'index')
    return ''


def metal_priority(name):
    text=str(name).casefold()
    if any(s in text for s in ('payable','블랙매스','black mass')):return 5
    for rank,words in enumerate((('니켈','nickel'),('코발트','cobalt'),('탄산리튬','lithium carbonate'),('망간','manganese'))):
        if any(word in text for word in words):return rank
    return 4


def metal_sort_key(name):
    text = name.casefold()
    rank = metal_priority(text)
    if rank == 5:
        return (5, 0)
    if any(word in text for word in ('3-month', '3m ', '황산', '환산', '3개월', 'sulfate', 'sulphate')):
        return (6, rank)
    if rank == 4 and not any(word in text for word in ('구리','copper')):
        return (6, rank)
    preferred = ('현물', '중국', '전지급', '망간', '현물')[rank]
    return (rank, int(preferred not in text and 'cash ask' not in text))


def order_metal_rows(rows):
    return sorted(rows, key=lambda row: metal_sort_key(row[0]['text']))


def metal_sections(table):
    groups = [[], [], []]
    leaders = set()
    seen = set()
    ordered=order_metal_rows(table['rows'])
    ordered.sort(key=lambda row:(metal_sort_key(row[0]['text'])[0],not row[0].get('primary',False)))
    for row in ordered:
        cell = row[0]
        history = cell.get('history') or {}
        identity = (cell.get('raw_price'), cell.get('series_key'), cell.get('href'), cell.get('detail'),
                    history.get('id'), tuple(c['text'] for c in row))
        if identity in seen:
            continue
        seen.add(identity)
        rank, _ = metal_sort_key(cell['text'])
        if rank == 5:
            short_name = re.sub(r'^블랙매스\s+', '', cell['text'])
            groups[1].append([dict(cell, text=short_name), *row[1:]])
        elif (rank in leaders and cell.get('market') and
              cell.get('series_key',('',))[0] in ('MB-CO-0005','LME_CO_CASH_ASK','SMM-CO-CM-001',
                                                   'MB-LI-0029','SMM-Li-LC-001') and
              cell['series_key'][2] in ('Official','Actual') and cell.get('raw_price',True) is not None):
            label={1:'코발트',2:'탄산리튬'}.get(rank,cell['text'])
            note=' · '.join(filter(None,(cell['text'] if cell['text']!=label else '',cell['series_key'][0])))
            groups[0].append([dict(cell,text=label,note=note,full_name=cell['text']),*row[1:]])
        elif (rank < 5 and rank not in leaders and cell.get('note') != '전망치'
              and (rank not in table.get('reserved',()) or cell.get('primary'))
              and (not cell.get('series_key') or (cell['series_key'][2] in ('Actual','Official')
                   and cell.get('raw_price',True) is not None))):
            label = ('니켈','코발트','탄산리튬','망간','구리')[rank]
            detail = ' · '.join(filter(None, (cell['text'], cell.get('detail') or history.get('conditions'))))
            note = cell.get('note') or ''
            if cell.get('series_key'):
                note = ' · '.join(filter(None,(cell['text'] if cell['text']!=label else '',cell['series_key'][0],note)))
            groups[0].append([dict(cell, text=label, detail=detail, note=note, full_name=cell['text']), *row[1:]])
            leaders.add(rank)
        else:
            groups[2].append(row)
    order=['LME_NI_CASH_ASK','MB-CO-0005','SMM-CO-CM-001','LME_CO_CASH_ASK','MB-LI-0029','SMM-Li-LC-001','MB-MN-0001','LME_CU_CASH_ASK']
    def rank_code(row):
        code=(row[0].get('series_key') or ('',))[0]
        return order.index(code) if code in order else len(order)
    groups[0].sort(key=rank_code)
    for row in groups[2]:
        if '황산니켈' in row[0]['text']:
            converted='환산' in row[0]['text']
            row[0]=dict(row[0],text='황산니켈',market='SMM/니켈환산' if converted else row[0].get('market',''),note=row[0]['text'])
        if '수산화리튬' in row[0]['text']:
            row[0]=dict(row[0],metal_mark='LH',text='수산화리튬',note=row[0]['text'])
    return [dict(table, name=name, rows=rows, section=key)
            for (key,name),rows in zip((('base','기본 금속'),('black','블랙매스'),('extra','기타')),groups)
            if rows]
