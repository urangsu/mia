"""Render only observed contracts. Never join quotes on different dates."""
from datetime import date
import re


def panels(context,sections):
    from report_presentation import _name,_value
    lookup={}
    for venue,code,day,value,settle,_ in context.tables.get('거래소별시세',())[1:]:
        lookup.setdefault((venue,code),{})[day]=(value,settle)
    extra=next((t for t in sections if t['section']=='extra'),None)
    if extra is None:
        extra=dict(kind='metals',name='기타',section='extra',headers=['품목','가격','고시일'],rows=[])
        sections.append(extra)
    all_rows=extra['rows']
    def add(venue,code,name,mark,unit,link):
        data=lookup.get((venue,code),{})
        if not data:
            return
        day=max(data)
        points=[dict(date=d,value=data[d][0]) for d in sorted(data)]
        cell=dict(_name(name,link),market=venue,metal_mark=mark,spec=code,
                  history=dict(code=code,source=venue,unit=unit,points=points))
        all_rows.append([cell,_value(data[day][0],unit=unit),dict(css='date',text=day.replace('-','.'))])
    from exchange_data import WEST
    for venue,code in sorted(lookup):
        if venue=='KRX' and re.fullmatch('KAU[0-9]{2}',code):
            add(venue,code,'탄소배출권 '+code,'KAU','원/tCO₂','https://openapi.krx.co.kr/')
    add('Westmetall','NI-STOCK','LME 니켈 재고','Ni','t',WEST)
    for venue,code,name,mark in [('GFEX','LC-WR','탄산리튬','LC'),('GFEX','LI-WR','수산화리튬','LH'),
                                 ('SHFE','NI-WR','니켈','Ni'),('SHFE','CU-WR','구리','Cu')]:
        add(venue,code,name+' 창고증권',mark,'t','')
    def group(row):
        label=row[0]['text']
        for i,word in enumerate(['니켈 재고','탄산리튬 창고증권','수산화리튬 창고증권','수산화리튬','황산니켈','탄소배출권']):
            if word in label:
                return (0,1,3,2,4,5)[i]
        return 6
    extra['rows']=sorted([r for r in all_rows if group(r)<6],key=group)
    hidden=[r for r in all_rows if group(r)==6 and '구리 3개월물' not in r[0]['text']]
    if hidden:
        sections.append(dict(extra,section='remaining',name='그 외 금속·월물',rows=hidden))
    futures=[]
    for name in ('니켈','코발트'):
        quotes={(r[1],r[2]):r[4] for r in context.tables.get('보고용_LME',())[1:]
                if r[0]==name and r[3]=='Ask' and r[5]=='USD/t' and r[4] is not None}
        days={d for d,k in quotes if k=='3-month' or k=='3M' or k=='3m'}
        if name=='니켈' and not days:
            for d,(v,_) in lookup.get(('Westmetall','NI-3M'),{}).items():
                if d not in days and d in lookup.get(('Westmetall','NI-CASH'),{}):
                    quotes[d,'3M']=v
                    quotes[d,'Cash']=lookup['Westmetall','NI-CASH'][d][0]
        pairs=sorted((d,k) for d,k in quotes if k!='Cash')
        if not pairs:
            continue
        d,k=pairs[-1]
        v=quotes[d,k]
        cash=quotes.get((d,'Cash'))
        futures.append(dict(name=name,contract='LME 3M Ask' if d in days else 'LME 3M · Westmetall',
                            day=d,value=v,cash=cash,settle=None,unit='USD/t',spread=v-cash if cash else None))
    curves=[]
    for venue,prefix,name in [('GFEX','LC','탄산리튬'),('SHFE','NI','니켈')]:
        contracts={code:values for (src,code),values in lookup.items()
                   if src==venue and re.fullmatch(prefix+r'\d{4}',code)}
        if not contracts:
            continue
        day=max(max(x) for x in contracts.values())
        current=sorted((code,*values[day]) for code,values in contracts.items() if day in values)
        target=date.fromisoformat(day)
        month=target.year*12+target.month-1+4
        fourth=prefix+f'{month//12%100:02d}{month%12+1:02d}'
        values=[x[1] for x in current]
        points=[(round(8+284*i/max(len(current)-1,1),1),round(66-54*(v-min(values))/(max(values)-min(values) or 1),1))
                for i,v in enumerate(values)]
        curves.append(dict(venue=venue,title=name,day=day,quotes=current,fourth=fourth,points=points))
    lc=lookup.get(('GFEX','LC2705'),{})
    preview=lookup.get(('SMM','LC2705'),{})
    history=[]
    li=next((r[0].get('history',{}) for t in sections for r in t['rows']
             if (r[0].get('series_key') or ('',))[0]=='MB-LI-0029' and r[0]['series_key'][2]=='Actual'),{})
    spot={p['date']:p['value'] for p in li.get('points',[]) if li.get('unit')=='USD/t'}
    for d in sorted(set(lc)|set(preview),reverse=True):
        v,s=lc.get(d,preview.get(d))
        conflict=d in lc and d in preview and (v!=preview[d][0] or (s is not None and preview[d][1] not in (None,s)))
        fx=lookup.get(('ECB','USDCNY'),{}).get(d,(None,))[0]
        spread=v/fx-spot[d] if fx and spot.get(d) and s and not conflict else None
        history.append(dict(day=d,value=v,settle=s,spread=spread,source='차이 있음' if conflict else 'GFEX' if d in lc else 'SMM'))
    if history:
        h=next((x for x in history if x['settle'] is not None),history[0])
        futures.append(dict(name='탄산리튬',contract='GFEX LC2705',unit='CNY/t',**h))
    return dict(futures=futures,curves=curves,history=history)
