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


def email_body(data, day):
    """Static, inline formatting only. Never copy markup from the attachment."""
    from bs4 import BeautifulSoup
    from html import escape
    doc = BeautifulSoup(data.decode('utf-8'), 'html.parser')
    def label(node):
        return escape(node.get_text(' ', strip=True)) if node else ''
    def row(values, header=False):
        bg = '#e7f2f1' if header else '#ffffff'
        cells = []
        for i, value in enumerate(values):
            align = 'right' if i else 'left'
            cells.append(f'<td align="{align}" bgcolor="{bg}" style="padding:10px 6px;border-bottom:1px solid #dde5ea;color:#183446;font-size:14px">{value}</td>')
        return '<tr>'+''.join(cells)+'</tr>'
    def table(title, headings, rows):
        if not rows:
            return ''
        return (f'<h3 style="color:#146d68">{title}</h3>'
                '<table width="100%" cellspacing="0" cellpadding="0" style="border-collapse:collapse">'
                +row(headings, True)+''.join(rows)+'</table>')
    quotes, futures = [], []
    for node in doc.select('.quote'):
        name = node.select_one('.quote-name')
        price = node.select_one('.quote-value')
        if not name or not price:
            continue
        stamp = name.find('time')
        date = label(stamp)
        for tag in name.select('time,.metal-mark'):
            tag.decompose()
        delta = node.select_one('.quote-delta')
        comparison = delta.find('small') if delta else None
        note = label(comparison)
        if comparison:
            comparison.decompose()
        quotes.append(row([f'<b>{label(name)}</b><br><small>{date}</small>',
                           f'<b>{label(price)}</b>',label(delta)+'<br><small>'+note+'</small>']))
    for node in doc.select('#futures .future-row'):
        for tag in node.select('.metal-mark,.future-arrow'):
            tag.decompose()
        cells = node.find_all('td',recursive=False)
        if len(cells)==4:
            futures.append(row([label(cells[0]),label(cells[1])+'<br>정산 '+label(cells[2]),label(cells[3])]))
    if not quotes and not futures:
        return ''
    return ('<div style="max-width:660px;font-family:Arial,sans-serif;color:#183446">'
            f'<h2>MIA 금속 시황 · {escape(day)}</h2>'
            +table('주요 시세',['품목 / 고시일','가격','등락'],quotes)
            +table('선물',['품목 / 계약','가격 / 정산가','선물 − 현물 (USD/t)'],futures)
            +'<p style="font-size:13px;color:#475569">가격 이력과 월물별 차트는 첨부 HTML을 다운로드해 브라우저에서 열어 주세요.</p></div>')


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
    body=email_body(data,day)
    if body:
        msg.add_alternative(body,subtype='html')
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
