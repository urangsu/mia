"""Append-only source observations for monthly futures, inventories and KRX."""
from contextlib import closing
from datetime import date,datetime,timedelta
from pathlib import Path
import json
import math
import re
import sqlite3
import subprocess
import sys
import time

from market_sessions import KST

WEST='https://www.westmetall.com/en/markdaten.php?action=table&field=LME_Ni_cash'
ECB='https://www.ecb.europa.eu/stats/eurofxref/eurofxref-hist-90d.xml'
KRX='https://data-dbg.krx.co.kr/svc/apis/'
SERVICES=('sto/stk_bydd_trd','sto/ksq_bydd_trd','idx/kospi_dd_trd','idx/kosdaq_dd_trd',
          'idx/krx_dd_trd','sto/stk_isu_base_info','gen/gold_bydd_trd','gen/oil_bydd_trd','gen/ets_bydd_trd')


def store(db,rows):
    stamp=datetime.now(KST).isoformat()
    seen={}
    for venue,code,day,value,settle in rows:
        identity=(venue,code,date.fromisoformat(day).isoformat())
        if not math.isfinite(value) or value<0 or (settle is not None and (not math.isfinite(settle) or settle<=0)):
            raise ValueError('invalid observation')
        if seen.setdefault(identity,(value,settle))!=(value,settle):
            raise ValueError('conflicting observations')
    count=0
    with closing(sqlite3.connect(db,timeout=15)) as cx,cx:
        cx.execute('CREATE TABLE IF NOT EXISTS exchange_history(venue TEXT,code TEXT,day TEXT,value REAL,settle REAL,stamp TEXT)')
        cx.execute('CREATE INDEX IF NOT EXISTS exchange_key ON exchange_history(venue,code,day)')
        cx.execute('BEGIN IMMEDIATE')
        for key,pair in seen.items():
            old=cx.execute('SELECT value,settle FROM exchange_history WHERE venue=? AND code=? AND day=? ORDER BY rowid DESC LIMIT 1',key).fetchone()
            if old==pair or (old and old[1] is not None and pair[1] is None):
                continue
            cx.execute('INSERT INTO exchange_history VALUES(?,?,?,?,?,?)',(*key,*pair,stamp))
            count+=1
    return count


def smm_rows(symbol,lines):
    if not re.fullmatch(r'LC\d{2}(0[1-9]|1[012])',symbol):
        raise ValueError('invalid GFEX symbol')
    result=[]
    for line in lines:
        fields=line.replace(',','').split()
        if len(fields)!=10 or not re.fullmatch(r'\d{4}-\d\d-\d\d',fields[0]):
            continue
        day=date.fromisoformat(fields[0]).isoformat()
        close=float(fields[4])
        settle=None if fields[5] in ('-','—') else float(fields[5])
        if not float(fields[3])<=close<=float(fields[2]):
            raise ValueError('SMM range')
        result.append(('SMM',symbol,day,close,settle))
    return result


def west_rows(html):
    from bs4 import BeautifulSoup
    rows=[]
    months='January February March April May June July August September October November December'.split()
    for table in BeautifulSoup(html,'html.parser').select('table'):
        if 'LME Nickel stock' not in table.get_text(' ',strip=True):
            continue
        for tr in table.select('tr'):
            cells=[c.get_text(strip=True).replace(',','') for c in tr.select('td')]
            if len(cells)!=4 or not re.match(r'^\d+\. ',cells[0]):
                continue
            d,m,y=cells[0].split()
            day=date(int(y),months.index(m)+1,int(d[:-1])).isoformat()
            for code,value in zip(('NI-CASH','NI-3M','NI-STOCK'),cells[1:]):
                if re.fullmatch(r'\d+(\.\d+)?',value):
                    rows.append(('Westmetall',code,day,float(value),None))
    return rows


def fx_rows(xml):
    from xml.etree import ElementTree
    for node in ElementTree.fromstring(xml).iter():
        if 'time' not in node.attrib:
            continue
        rates={r.get('currency'):float(r.get('rate')) for r in node}
        if rates.get('USD') and rates.get('CNY'):
            yield ('ECB','USDCNY',node.get('time'),rates['CNY']/rates['USD'],None)


def krx_rows(day,path,key):
    import requests
    if path not in SERVICES:
        raise ValueError('unknown service')
    stamp=date.fromisoformat(day).strftime('%Y%m%d')
    r=requests.get(KRX+path,params={'basDd':stamp},headers={'AUTH_KEY':key},timeout=(4,10),allow_redirects=False)
    r.raise_for_status()
    rows=r.json()['OutBlock_1']
    if path=='sto/stk_isu_base_info':
        # This endpoint identifies instruments, not closing observations.
        if not rows or any(not x.get('ISU_CD') or not x.get('ISU_SRT_CD') or x.get('MKT_TP_NM')!='KOSPI' for x in rows):
            raise ValueError('KRX instrument identity')
        return rows
    if not rows or any(x.get('BAS_DD')!=stamp for x in rows):
        raise ValueError('KRX date mismatch')
    return rows


def domestic(db,cancel):
    import keyring
    from market_sessions import expected_pair
    key=keyring.get_password('MIA-KRX','AUTH_KEY')
    if not key:
        return {'status':'partial','warnings':['KRX 키 미등록']}
    warnings=[]
    count=0
    for day in expected_pair('XKRX',datetime.now(KST)):
        for path,name,code in [(SERVICES[2],'코스피','KOSPI'),(SERVICES[3],'코스닥','KOSDAQ'),(SERVICES[-1],None,'KAU')]:
            if cancel():
                return {'status':'cancelled'}
            try:
                rows=krx_rows(day,path,key)
                if name:
                    values=[('KRX',code,day,float(r['CLSPRC_IDX']),None) for r in rows if r['IDX_NM']==name]
                else:
                    values=[('KRX',r['ISU_NM'],day,float(r['TDD_CLSPRC']),None) for r in rows
                            if re.fullmatch('KAU[0-9]{2}',r['ISU_NM']) and float(r.get('ACC_TRDVOL') or 0)>0]
                if not values:
                    raise ValueError('empty')
                count+=store(db,values)
            except Exception as e:
                warnings.append(f'KRX {code} {day} {type(e).__name__}')
    return dict(count=count,warnings=warnings,status='partial' if warnings else 'complete')


def worker(python,day,cancel):
    cmd=[python or sys.executable,'-I',str(Path(__file__).with_name('exchange_worker.py')),day]
    with subprocess.Popen(cmd,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0)) as proc:
        deadline=time.monotonic()+95
        while not cancel() and time.monotonic()<deadline:
            try:
                output=proc.communicate(timeout=.5)[0]
                if proc.returncode:
                    raise RuntimeError('AKShare worker')
                return json.loads(output.splitlines()[-1])
            except subprocess.TimeoutExpired:
                pass
        proc.kill()
        proc.communicate()
        raise TimeoutError('AKShare')


def collect(db,cancel,python='',days=None):
    import requests
    now=datetime.now(KST)
    errors=[]
    count=0
    for source,url,parse in [('Westmetall',WEST,west_rows),('ECB',ECB,fx_rows)]:
        if cancel():
            return dict(status='cancelled')
        try:
            resp=requests.get(url,timeout=(5,15))
            resp.raise_for_status()
            rows=list(parse(resp.content))
            if not rows:
                raise ValueError('empty')
            count+=store(db,rows)
        except Exception as e:
            errors.append(source+' '+type(e).__name__)
    if days is None:
        import exchange_calendars as xc
        cal=xc.get_calendar('XSHG')
        target=now.date()-timedelta(days=int(now.hour<18))
        days=[cal.date_to_session(target.isoformat(),direction='previous').date().isoformat()]
    for day in days:
        if cancel():
            return dict(status='cancelled')
        try:
            result=worker(python,day,cancel)
            count+=store(db,result['rows'])
            errors.extend(result['errors'])
        except Exception as e:
            errors.append(day+' AKShare '+type(e).__name__)
    return dict(status='partial' if errors else 'complete',count=count,warnings=errors)



def prefer_indices(market,rows,capture,warnings):
    from market_sessions import expected_pair
    try:
        a,b=expected_pair('XKRX',capture)
    except Exception:
        return
    quotes={(r[1],r[2]):r[3] for r in rows if r[0]=='KRX'}
    for code,path in zip(('KOSPI','KOSDAQ'),SERVICES[2:4]):
        x,y=quotes.get((code,a)),quotes.get((code,b))
        if not x or not y:
            continue
        i=next((i for i,r in enumerate(market) if r[0]==code),None)
        if i is None:
            continue
        old=market[i]
        if old[1]==a and old[3]==b and any(v is not None and abs(float(v)-k)>.005 for v,k in ((old[2],x),(old[4],y))):
            warnings.append(code+' KRX/NAVER 종가 충돌')
            market[i]=(code,a,None,b,None,None,None,'pt','conflict',KRX+path)
        else:
            market[i]=(code,a,x,b,y,x-y,round(100*(x-y)/y,6),'pt','close_pair_krx',KRX+path)


def sign_in_smm(driver,account):
    """Only a visible first-party email/password form. Never automate a challenge."""
    from selenium.webdriver.common.by import By
    from urllib.parse import urlsplit,urljoin
    import keyring
    origin='https://www.metal.com'
    def trusted(url):
        p=urlsplit(url)
        return p.scheme=='https' and p.netloc=='www.metal.com'
    if not account or not trusted(driver.current_url):
        return False
    buttons=[e for e in driver.find_elements(By.CSS_SELECTOR,'button,a') if e.is_displayed() and e.text.strip().lower()=='sign in']
    if len(buttons)==1:
        buttons[0].click()
        time.sleep(1)
    if not trusted(driver.current_url):
        return False
    for form in driver.find_elements(By.CSS_SELECTOR,'form'):
        if not trusted(urljoin(origin,form.get_attribute('action') or '/')):
            continue
        def visible(css):
            return [e for e in form.find_elements(By.CSS_SELECTOR,css) if e.is_displayed()]
        user=visible('input[type=email],input[autocomplete=username]')
        password=visible('input[type=password]')
        submit=visible('button[type=submit]')
        if not len(user)==len(password)==len(submit)==1 or submit[0].text.strip().lower() not in ('sign in','log in'):
            continue
        secret=keyring.get_password('MIA-SMM',account)
        if not secret or not trusted(driver.current_url):
            return False
        user[0].clear()
        user[0].send_keys(account)
        password[0].send_keys(secret)
        submit[0].click()
        return True
    return False


def smm_contract(driver,db,cancel,account=''):
    """Read the visible SMM day table in a temporary, collector-owned tab."""
    from urllib.parse import urlsplit
    from selenium.webdriver.common.by import By
    day=datetime.now(KST).date()
    if day>date(2027,5,31):
        return dict(status='partial',warnings=['LC2705 만기 후 월물 재선택 필요'])
    url=f'https://www.metal.com/gfex/lc2705?begin_date={day-timedelta(days=35)}&end_date={day}&shfe_line_type=1day&currency_type=2'
    original=driver.current_window_handle
    driver.switch_to.new_window('tab')
    owned=driver.current_window_handle
    if owned==original:
        raise RuntimeError('SMM tab')
    try:
        driver.get(url)
        attempted=False
        deadline=time.monotonic()+18
        while not cancel() and time.monotonic()<deadline:
            page=urlsplit(driver.current_url)
            if (page.scheme,page.hostname,page.path)!=('https','www.metal.com','/gfex/lc2705'):
                break
            text=driver.find_element(By.TAG_NAME,'body').text
            if account and not attempted and 'Sign in to view' in text:
                attempted=True
                sign_in_smm(driver,account)
                continue
            if 'CNY/mt' in text and 'lc2705' in text.lower():
                for table in driver.find_elements(By.CSS_SELECTOR,'#future-table table'):
                    lines=[' '.join(tr.text.split()) for tr in table.find_elements(By.TAG_NAME,'tr')]
                    if 'Date Open High Low Close Settle Change Vol. OI I.O Change' not in lines:
                        continue
                    rows=smm_rows('LC2705',lines)
                    if rows:
                        return dict(status='complete',count=store(db,rows))
            time.sleep(.6)
        return dict(status='partial',warnings=['SMM LC2705 일별 표 미확인 · GFEX 공식 자료 별도 유지'])
    finally:
        if owned in driver.window_handles:
            driver.switch_to.window(owned)
            driver.close()
        driver.switch_to.window(original)
