"""Private QQ Mail transport. No imports from the dashboard."""
import asyncio
import logging
import re
import smtplib
import ssl
import subprocess
import sys
from datetime import datetime
from email.message import EmailMessage
from pathlib import Path
from . import usage,live

log=logging.getLogger('dot.alerts')


def location(root):
    return Path.home()/'.dot-qq-bot'/('smtp-'+usage.project(root)+'.json')


def validate(sender, recipient, code):
    for addr in (sender,recipient):
        if (type(addr)!=str or len(addr)>254 or not re.fullmatch(
            r'[A-Za-z0-9][A-Za-z0-9._+-]{0,63}@(?:[A-Za-z0-9][A-Za-z0-9-]{0,62}\.)+[A-Za-z]{2,63}',addr)
            or '..' in addr or '.@' in addr):
            raise ValueError
    if not sender.lower().endswith('@qq.com') or not re.fullmatch('[a-zA-Z0-9]{12,64}',code):
        raise ValueError
    return dict(sender=sender,recipient=recipient,code=code)


def configure(root, sender, recipient, code):
    creds=validate(sender,recipient,code)
    path=location(root)
    path.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
    with live.control():
        # Changing recipients always requires a fresh opt-in.
        opts=usage.preferences(root)
        live.put(root/'.dot-alerts.json',dict(opts,enabled=False))
        live.put(path,creds)
        live.put(root/'.dot-mail-ready.json',dict(project=usage.project(root),ready=True))


def deliver(creds, day, lines):
    msg=EmailMessage()
    msg['From']=creds['sender']
    msg['To']=creds['recipient']
    msg['Subject']='Dot · 每日模型调用额度预警 '+day
    msg.set_content('\n'.join([day,*lines,'计数含可能失败的调用尝试。']))
    with smtplib.SMTP_SSL('smtp.qq.com',465,timeout=8,context=ssl.create_default_context()) as smtp:
        smtp.login(creds['sender'],creds['code'])
        if smtp.send_message(msg):
            raise RuntimeError


def check(root, c, now=None, send=deliver, db=None):
    opts=usage.preferences(root)
    if not opts['enabled'] or not usage.configured(root):
        return
    report=usage.stats(root,c,opts,now,db)
    day=report['day']
    candidates=[]
    for row in [report['total'],*report['groups']]:
        if not row['low'] or not row.get('active',True):
            continue
        group=row.get('group')
        scope='group' if group else 'total'
        ident=live.stamp([day,scope,group,opts[scope]])
        label='群 #'+live.stamp(group)[:8] if group else '全部群'
        candidates.append((ident,f"{label}   已用 {row['used']} / {row['limit']}   剩余 {row['left']}"))
    if not candidates:
        return
    path=root/'.dot-mail-history.json'
    moment=(now or datetime.now()).timestamp()
    with live.control():
        if usage.preferences(root)!=opts:
            return
        record=usage.load(path,dict(seen={},time=0))
        if moment-record['time']<300:
            return
        seen={k:v for k,v in record['seen'].items() if moment-v<8*86400}
        batch=[(k,line) for k,line in candidates if k not in seen][:100]
        if not batch:
            return
        seen.update({k:moment for k,_ in batch})
        # Reserve durably before any network activity. Never replay ambiguous sends.
        rec=dict(seen=seen,time=moment,status='pending')
        live.put(path,rec)
    try:
        creds=validate(**usage.load(location(root),{}))
        send(creds,day,[line for _,line in batch])
        status='sent'
    except Exception as exc:
        log.warning('QQ Mail: %s',type(exc).__name__)
        status='failed'
    with live.control():
        if usage.load(path,{})==rec:
            live.put(path,dict(rec,status=status))


def run_worker():
    try:
        subprocess.run([sys.executable,'-I',str(live.ROOT/'scripts/mail_setup.py'),'--monitor'],
                       cwd=live.ROOT,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,
                       timeout=25,check=True)
    except Exception as exc:
        log.warning('Mail worker: %s',type(exc).__name__)


async def monitor(db, runtime):
    custom=not runtime.desk or db.absolute()!=live.ROOT/usage.DB
    while True:
        try:
            marker=live.ROOT/'.dot-meter-mode.json'
            if usage.load(marker,{})!={'custom':custom}:
                live.put(marker,{'custom':custom})
            if not custom and usage.preferences(live.ROOT)['enabled']:
                await asyncio.to_thread(run_worker)
        except Exception as exc:
            log.warning('Mail monitor: %s',type(exc).__name__)
        await asyncio.sleep(30)
