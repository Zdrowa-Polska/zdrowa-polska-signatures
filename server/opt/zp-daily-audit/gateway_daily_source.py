"""Read-only mail metadata collector. Does not alter Postfix or its queue."""
import datetime as dt
import gzip
import glob
import hashlib
import json
import re
import subprocess
import smtplib
from pathlib import Path
from email.message import EmailMessage
from email.utils import formatdate,make_msgid
from zoneinfo import ZoneInfo

TZ = ZoneInfo('Europe/Warsaw')
QUEUE = re.compile(r'postfix/[^ ]+\[\d+\]: ([A-Za-z0-9]+): (.*)')

def bounds(day):
    date = dt.date.fromisoformat(day)
    return (dt.datetime.combine(date,dt.time(),TZ),
            dt.datetime.combine(date+dt.timedelta(days=1),dt.time(),TZ))

def summarize(lines, day):
    start,end = bounds(day)
    messages,events,rejections = {},{},{}
    for line in set(lines):
        try: timestamp=dt.datetime.fromisoformat(line.split()[0])
        except (ValueError,IndexError): continue
        if timestamp.tzinfo is None: continue
        match=QUEUE.search(line)
        if not match: continue
        qid,msg=match.groups()
        if qid=='NOQUEUE':
            if start<=timestamp<end and 'reject:' in msg:
                rejection=re.search(r'from=<([^>]*)> to=<([^>]*)>',msg)
                if rejection:
                    sender,recipient=rejection.groups()
                    key=hashlib.sha256((timestamp.isoformat()+msg).encode()).hexdigest()
                    rejections[key]={'time':timestamp.isoformat(),'sender':sender,'recipient':recipient,'kind':'smtp_reject','reason':msg[:1000]}
            continue
        record=messages.setdefault(qid,{'queue_id':qid,'sender':None,'message_id':None,'dsn_queue_id':None})
        sender=re.search(r'(?:^|, )from=<([^>]*)>',msg)
        message_id=re.search(r'message-id=<([^>]*)>',msg)
        dsn=re.search(r'sender non-delivery notification: ([A-Za-z0-9]+)',msg)
        if sender: record['sender']=sender.group(1)
        if message_id: record['message_id']=message_id.group(1)
        if dsn: record['dsn_queue_id']=dsn.group(1)
        delivery=re.search(r'to=<([^>]*)>.*?status=(sent|deferred|bounced)(?: \((.*)\))?',msg)
        if delivery and start<=timestamp<end:
            recipient,status,reason=delivery.groups()
            key=hashlib.sha256((qid+'|'+recipient+'|'+status+'|'+timestamp.isoformat()).encode()).hexdigest()
            events[key]={'time':timestamp.isoformat(),'queue_id':qid,'recipient':recipient,'kind':status,'reason':(reason or '')[:1000]}
    # Keep only exceptions plus later successes for those queue/recipient pairs.
    affected={(e['queue_id'],e['recipient']) for e in events.values() if e['kind']!='sent'}
    selected=[dict(e,sender=messages[e['queue_id']]['sender'],message_id=messages[e['queue_id']]['message_id'],dsn_queue_id=messages[e['queue_id']]['dsn_queue_id']) for e in events.values() if (e['queue_id'],e['recipient']) in affected]
    for entry in selected:
        entry['dsn_message_id']=messages.get(entry.get('dsn_queue_id'),{}).get('message_id')
    return {'schema':1,'period':day,'timezone':'Europe/Warsaw','source':'gateway-postfix','events':sorted(selected+list(rejections.values()),key=lambda e:e['time']),'queue_ids_seen':len(messages)}

def main():
    import sys
    day=next((s for s in sys.argv[1:] if not s.startswith('--')),None) or (dt.datetime.now(TZ).date()-dt.timedelta(days=1)).isoformat()
    lines=[]
    files=glob.glob('/var/log/mail.log*')
    for filename in files:
        opener=gzip.open if filename.endswith('.gz') else open
        with opener(filename,'rt',errors='replace') as source: lines.extend(source)
    result=summarize(lines,day)
    result['files_read']=len(files)
    tech=Path('/var/lib/zp-gateway-health/recovery-events.jsonl')
    result['technical_events']=[]
    if tech.exists():
        start,end=bounds(day)
        for row in tech.read_text().splitlines():
            entry=json.loads(row)
            if start<=dt.datetime.fromisoformat(entry['time'])<end:result['technical_events'].append(entry)
    result['generated_at']=dt.datetime.now(dt.timezone.utc).isoformat()
    queue=subprocess.run(['postqueue','-j'],capture_output=True,text=True,check=True,timeout=30)
    result['queue']=[{k:v for k,v in json.loads(row).items() if k in ('queue_id','arrival_time','sender','recipients')} for row in queue.stdout.splitlines() if row.strip()]
    result['services']={}
    for name in ['postfix','zp-signature-gateway','zp-employee-submission-filter','zp-workspace-pilot-filter','zp-delivery-notification','zp-submission-auth']:
        result['services'][name]=subprocess.run(['systemctl','is-active',name],capture_output=True,text=True,timeout=10).stdout.strip()
    if not files: raise RuntimeError('No mail log files: cannot claim coverage')
    if '--send' in sys.argv:
        state=Path('/var/lib/zp-daily-audit')
        state.mkdir(mode=0o700,parents=True,exist_ok=True)
        marker=state/(day+'.sent')
        if marker.exists() and '--force' not in sys.argv:
            print('SOURCE_ALREADY_SENT '+day);return
        message=EmailMessage()
        sender='mailer-daemon@zdrowapolskagroup.pl'
        recipient='dhyk@zdrowapolskagroup.pl'
        message['From']=sender;message['To']=recipient
        message['Subject']='[ZP-AUDIT-SOURCE] '+day
        message['Date']=formatdate();message['Message-ID']=make_msgid(domain='zdrowapolskagroup.pl')
        message['Auto-Submitted']='auto-generated'
        message.set_content(json.dumps(result,ensure_ascii=False))
        with smtplib.SMTP('127.0.0.1',10026,timeout=30) as smtp:
            refused=smtp.sendmail(sender,[recipient],message.as_bytes(),rcpt_options=['NOTIFY=NEVER'])
            if refused:raise RuntimeError('Source report refused')
        marker.write_text(result['generated_at'])
        print('SOURCE_ENQUEUED '+day)
    else:
        print(json.dumps(result,ensure_ascii=False))

if __name__=='__main__': main()
