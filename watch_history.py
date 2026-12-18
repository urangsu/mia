"""Optional prior MIA report for LME chart context only. No DB writes."""
from datetime import date
from html.parser import HTMLParser
import json
import math
from pathlib import Path


class HistoryReader(HTMLParser):
    def __init__(self):
        super().__init__()
        self.quotes={}

    def handle_starttag(self,tag,attrs):
        if tag!='tr':
            return
        value=dict(attrs).get('data-history')
        if not value:
            return
        item=json.loads(value)
        if (item.get('source')!='LME' or item.get('mode')!='Official' or item.get('side')!='Ask'
                or item.get('contract')!='Cash' or not item.get('is_settlement')):
            return
        code=item['code']
        if code not in ('LME_NI_CASH_ASK','LME_CU_CASH_ASK','LME_CO_CASH_ASK'):
            return
        if item.get('unit')!='USD/t':
            return
        dest=self.quotes.setdefault(code,{})
        for point in item['points']:
            day=date.fromisoformat(point['date']).isoformat()
            v=point.get('value')
            if point.get('status')!='observed' or type(v) not in (int,float) or not math.isfinite(v) or v<=0:
                continue
            if dest.setdefault(day,v)!=v:
                dest[day]=None


def prior_quotes(folder,start=None):
    path=Path(folder)/'previous_mia_report.html'
    try:
        if not path.is_file() or path.stat().st_size>15000000:
            return ()
        reader=HistoryReader()
        reader.feed(path.read_text(encoding='utf-8-sig'))
        reader.close()
    except (OSError,ValueError,TypeError,KeyError,AttributeError,OverflowError,RecursionError):
        return ()
    return tuple((code,day,v) for code,rows in sorted(reader.quotes.items())
                 for day,v in sorted(rows.items()) if v is not None and (not start or day>=start))


def attach_history(series,folder=None,*,quotes=None):
    by_code={}
    for code,day,v in prior_quotes(folder) if quotes is None else quotes:
        by_code.setdefault(code,{})[day]=v
    for item in series:
        history=by_code.get(item.get('code'))
        if not history or item.get('source')!='LME' or item.get('unit')!='USD/t' or not item.get('points'):
            continue
        first=item['points'][0]['date']
        past=[dict(date=day,value=v,status='이전 보고서',archive=True)
              for day,v in sorted(history.items()) if day<first and v is not None]
        if past:
            item['points']=past+item['points']
            item['conditions']+=' · 이전 보고서 이력 포함 (직전 관측 대비)'


def watch_items(data):
    series=data.get('metals',{}).get('series',[])
    items=[]
    for title,code in [('니켈','LME_NI_CASH_ASK'),('코발트','MB-CO-0005'),('탄산리튬','MB-LI-0029')]:
        matches=[s for s in series if s.get('code')==code and s.get('mode') in ('Actual','Official','Unspecified')]
        if title=='코발트' and not matches:
            matches=[s for s in series if s.get('code')=='LME_CO_CASH_ASK']
        current=max(matches,key=lambda s:(s.get('mode')!='Unspecified',s['points'][-1]['date'] if s.get('points') else ''),default={})
        from report_presentation import tonne_series
        current=tonne_series(current)
        src=current.get('source','')
        source='LME 현물 Ask' if src=='LME' else 'FMB 차트' if current.get('mode')=='Unspecified' else src
        unit=current.get('unit','').replace('$/','USD/')
        items.append((title,source,unit,current.get('points',[]),current.get('id')))
    items.append(('USD','서울외국환중개','원',data.get('usd',[]),None))
    return items


def usd_points(sheets):
    keys=[r[0] for r in sheets.get('가격열설정',())[1:]]
    if 'FX_USD_KRW_per_1' not in keys:
        return []
    column=1+keys.index('FX_USD_KRW_per_1')
    return sorted((dict(date=r[0],value=r[column]) for r in sheets.get('일별시세',())[2:]
                   if column<len(r) and type(r[column]) in (int,float) and math.isfinite(r[column])),
                  key=lambda r:r['date'])


def spark(points):
    """Use elapsed calendar days and break the line at withheld values."""
    values=[p['value'] for p in points if p['value'] is not None]
    if len(values)<2:
        return []
    days=[date.fromisoformat(p['date']).toordinal() for p in points]
    low,high=min(values),max(values)
    runs=[]
    run=[]
    for day,p in zip(days,points):
        v=p['value']
        if v is None:
            run=[]
            continue
        x=5+230*(day-days[0])/max(1,days[-1]-days[0])
        y=36 if high==low else 62-52*(v-low)/(high-low)
        if not run:
            run=[]
            runs.append(run)
        run.append((round(x,2),round(y,2)))
    return [dict(line=' '.join(f'{x},{y}' for x,y in run),first=run[0][0],
                 x=run[-1][0],y=run[-1][1]) for run in runs]


def report_cards(context):
    from metal_dashboard import dashboard_data
    metals=dashboard_data(context)
    attach_history(metals['series'],quotes=getattr(context,'prior_lme',()))
    data=dict(metals=metals,usd=usd_points(context._sheets))
    cards=[]
    for mark,(title,source,unit,points,identity) in zip(('Ni','Co','Li','$'),watch_items(data)):
        points=points[-30:]
        now=points[-1] if points else {}
        v=now.get('value')
        prev=points[-2].get('value') if len(points)>1 else None
        code=next((s['code'] for s in metals['series'] if s['id']==identity),'')
        change='비교 자료 없음'
        tone=''
        if v is not None and prev is not None and prev>0:
            delta=v-prev
            tone='rise' if delta>0 else 'fall' if delta<0 else ''
            change=f'{delta:+,.2f}  ({delta/prev:+.2%})' if delta else '보합  0.00%'
        selected=next((s for s in metals['series'] if s['id']==identity),{})
        spec=selected.get('conditions','').split(' · FMB · ')[0]
        cards.append(dict(market=selected.get('source',''),spec=spec,title=title,mark=mark,source=source,code=code,unit=unit,
                          value=f'{v:,.2f}' if v is not None else '—',day=now.get('date',''),
                          compare=points[-2]['date'] if len(points)>1 and prev is not None else '',
                          tone=tone,change=change,runs=spark(points),points=points,
                          archive=any(p.get('archive') for p in points)))
    return cards
