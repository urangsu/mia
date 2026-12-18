"""Optional isolated AKShare worker. No account data or private endpoints."""
import json
import math
import re
import sys
from datetime import date


def prices(frame,day,exchange):
    rows=[]
    for r in frame.to_dict('records'):
        symbol=r['symbol'].strip().upper()
        if not re.fullmatch(r'(LC|NI)\d{2}(0[1-9]|1[012])',symbol):
            continue
        if (exchange=='GFEX') != symbol.startswith('LC') or str(r['date'])!=day.replace('-',''):
            raise ValueError('contract/date mismatch')
        close,settle=float(r['close']),float(r['settle'])
        if not math.isfinite(close) or close<=0:
            continue
        rows.append((exchange,symbol,day,close,settle if math.isfinite(settle) and settle>0 else None))
    return rows


def receipts(frame,day,exchange):
    result=[]
    for name,code in ([('碳酸锂','LC'),('氢氧化锂','LI')] if exchange=='GFEX' else [('铜','CU'),('镍','NI')]):
        rows=frame[frame['品种']==name]
        if rows.empty:
            continue
        if exchange=='SHFE':
            values=rows.loc[(rows['行类型']=='总计') & (rows['仓库']=='总计'),'期货仓单']
            if len(values)!=1:
                continue
            total=float(values.iloc[0])
        else:
            if rows['仓库/分库'].duplicated().any() or rows['今日仓单量'].isna().any():
                continue
            total=sum(float(v) for v in rows['今日仓单量'])
        if math.isfinite(total) and total>=0:
            result.append((exchange,code+'-WR',day,total,None))
    return result


def run(day):
    import akshare as ak
    day=date.fromisoformat(day).isoformat()
    rows=[]
    errors=[]
    for venue in ('GFEX','SHFE'):
        for kind,parse in [('daily',prices),('warehouse_receipt',receipts)]:
            method='futures_'+kind+'_'+venue.lower()
            try:
                frame=getattr(ak,method)(date=day.replace('-',''))
                part=parse(frame,day,venue)
                required={'GFEX':{'LC'},'SHFE':{'NI'} if kind=='daily' else {'NI','CU'}}[venue]
                if not required.issubset({r[1][:2] for r in part}):
                    errors.append(method+' empty')
                rows.extend(part)
            except Exception as exc:
                errors.append(method+' '+type(exc).__name__)
    return dict(rows=rows,errors=errors)


if __name__=='__main__':
    print(json.dumps(run(sys.argv[1]),allow_nan=False))
