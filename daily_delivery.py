"""Gmail submission for explicitly configured scheduled HTML reports only."""
from contextlib import closing
from datetime import datetime
from email.message import EmailMessage
import re
import smtplib
import sqlite3
import ssl
from pathlib import Path

from market_sessions import KST


def validate_addresses(cfg):
    sender=cfg.get('mail_from','').strip()
    recipient=cfg.get('mail_to','').strip()
    if not re.fullmatch(r'[a-zA-Z0-9._+-]+@gmail\.com',sender) or not re.fullmatch(r'[a-zA-Z0-9._+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}',recipient):
        raise ValueError('Gmail 발신 주소와 수신 주소 한 개를 입력하세요.')
    return sender,recipient


def deliver(cfg,diag,now=None):
    if cfg.get('mail_enabled') is not True:
        return 'disabled'
    sender,recipient=validate_addresses(cfg)
    now=now or datetime.now(KST)
    day=now.date().isoformat()
    html=diag.get('reports',{}).get('html')
    stages=diag.get('stages',{})
    if not html or diag.get('status') not in ('complete','partial'):
        return 'held'
    if diag.get('fmb_failed') and not diag.get('fmb',{}).get('prices'):
        return 'held'
    for name in ('fmb','fx','lme','smm','exchange','naver'):
        if name=='naver' and diag.get('naver',{}).get('status') in ('complete','skipped_daily'):
            continue
        if name=='fmb' and diag.get('fmb',{}).get('prices',0)>0 and diag['fmb'].get('status','complete')=='complete':
            continue
        if cfg.get(name+'_enabled') and stages.get(name,{}).get('status') not in ('complete','skipped_daily'):
            return 'held'
    path=Path(html)
    snapshot=diag.get('snapshot_id') or ''
    if not re.fullmatch('[0-9a-f]{64}',snapshot) or path.name!='report_'+snapshot[:16]+'.html':
        return 'held'
    data=path.read_bytes()
    if cfg.get('fmb_enabled') and (data.count(b'class="quote"')!=4 or 'class="quote-value">—'.encode() in data):
        return 'held'
    if snapshot.encode() not in data or datetime.fromtimestamp(path.stat().st_mtime,KST).date()!=now.date():
        return 'held'
    import keyring
    secret=keyring.get_password('MIA-Gmail',sender)
    if not secret:
        return 'needs_auth'
    msg=EmailMessage()
    msg['From']=sender
    msg['To']=recipient
    msg['Subject']='MIA 금속 시황 · '+day
    msg.set_content('일일 금속 시황 보고서를 첨부합니다. 품목마다 고시일과 비교일이 다르므로 각 표의 날짜를 확인해 주세요.')
    msg.add_attachment(data,maintype='text',subtype='html',filename='MIA_'+day+'.html')
    with closing(sqlite3.connect(Path(cfg['data_dir'])/'mia_delivery.sqlite3')) as cx:
        cx.execute('CREATE TABLE IF NOT EXISTS delivery(day TEXT PRIMARY KEY,status TEXT)')
        prior=cx.execute('SELECT status FROM delivery WHERE day=?',(day,)).fetchone()
        if prior:
            return 'duplicate' if prior[0]=='sent' else 'check_pending'
        with smtplib.SMTP_SSL('smtp.gmail.com',465,timeout=25,context=ssl.create_default_context()) as smtp:
            smtp.login(sender,secret)
            with cx:
                if not cx.execute('INSERT OR IGNORE INTO delivery VALUES(?,?)',(day,'pending')).rowcount:
                    return 'duplicate'
            # If the connection fails after DATA, retain pending until manual reconciliation.
            smtp.send_message(msg)
            with cx:
                cx.execute('UPDATE delivery SET status=? WHERE day=?',('sent',day))
    return 'sent'
