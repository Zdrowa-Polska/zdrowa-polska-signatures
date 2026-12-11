"""Local service/queue/failure watcher. Alerts contain metadata, never message bodies."""
import local_notice_policy
import json,subprocess,time,shutil,smtplib,hashlib,re,sys,ssl
from pathlib import Path
from email.message import EmailMessage
from email.utils import formatdate,make_msgid
STATE=Path('/var/lib/zp-gateway-health/state.json')
SERVICES=['postfix','zp-signature-gateway','zp-employee-submission-filter','zp-workspace-pilot-filter','zp-delivery-notification','zp-submission-auth']
DOMAIN='zdrowapolskagroup.pl'
def run(args):return subprocess.run(args,check=True,capture_output=True,text=True,timeout=20).stdout

def issues_from_queue(queue,now):
 return ['Queue '+q['queue_id']+' delayed '+str(int((now-q['arrival_time'])/60))+' min' for q in queue if now-q['arrival_time']>1800]

def main():
 now=int(time.time());STATE.parent.mkdir(parents=True,exist_ok=True)
 state=json.loads(STATE.read_text()) if STATE.exists() else {'since':now,'lastAlert':0,'fingerprint':''}
 import recovery_guard
 recovery_guard.repair(now)
 issues=['Control test of the automatic delivery alert'] if '--test-alert' in sys.argv else []
 for name in SERVICES:
  result=subprocess.run(['systemctl','is-active','--quiet',name],timeout=10)
  if result.returncode:issues.append('Service inactive: '+name)
 try:
  queue=[json.loads(x) for x in run(['postqueue','-j']).splitlines() if x.strip()]
  issues+=issues_from_queue(queue,now)
 except Exception as e:issues.append('Queue inspection failed: '+type(e).__name__)
 try:
  with smtplib.SMTP('email-smtp.eu-central-1.amazonaws.com',587,timeout=10) as probe:
   probe.ehlo()
   probe.starttls(context=ssl.create_default_context())
   probe.ehlo()
 except Exception as error:
  issues.append('SES connection/TLS probe failed: '+type(error).__name__)
 disk=shutil.disk_usage('/var/spool/postfix')
 if disk.free<1024**3 or disk.free/disk.total<0.1:issues.append('Mail disk low: '+str(disk.free//1024**2)+' MiB free')
 try:
  rows=run(['journalctl','--since','@'+str(state['since']),'--until','@'+str(now),'-o','json','--no-pager'])
  failures=[]
  for row in rows.splitlines():
   e=json.loads(row);ident=e.get('SYSLOG_IDENTIFIER','');msg=e.get('MESSAGE','')
   if ident.startswith('postfix/') and ('status=bounced' in msg or ('reject:' in msg and ('552 5.3.4' in msg or '451 4.3.0' in msg))):
    failures.append(msg[:700])
  failures, quiet_notices = local_notice_policy.partition([json.loads(row) for row in rows.splitlines()], failures)
  if failures:issues.append('New mail failures or temporary deferrals: '+str(len(failures)));issues+=failures[:20]
 except Exception as e:issues.append('Journal inspection failed: '+type(e).__name__)
 try:
  issues=recovery_guard.gate(issues,state,now)
  import cloud_health
  cloud_health.publish(not issues)
 except Exception as error:
  issues.append('Cloud Monitoring heartbeat publication failed: '+type(error).__name__)
 if issues:
  fingerprint=hashlib.sha256(re.sub(r'delayed \d+ min','delayed', '\n'.join(issues)).encode()).hexdigest()
  if fingerprint!=state.get('fingerprint') or now-state.get('lastAlert',0)>21600:
   recovery_guard.record({'action':'escalation','status':'unresolved','issues':issues})
   m=EmailMessage();sender='mailer-daemon@'+DOMAIN;recipient='dhyk@'+DOMAIN
   m['From']=sender;m['To']=recipient;m['Subject']='[Gateway] Wymagana kontrola dostarczania poczty';m['Date']=formatdate();m['Message-ID']=make_msgid(domain=DOMAIN);m['Auto-Submitted']='auto-generated'
   m.set_content('Automatyczna kontrola Signature Gateway.\n\n'+'\n'.join(issues))
   with smtplib.SMTP('127.0.0.1',10026,timeout=30) as c:
    refused=c.sendmail(sender,[recipient],m.as_bytes(),rcpt_options=['NOTIFY=NEVER'])
    if refused:raise RuntimeError('Health alert refused')
   state.update(lastAlert=now,fingerprint=fingerprint)
  print('HEALTH_ALERT '+str(len(issues)),flush=True)
 else:
  state['fingerprint']='';print('HEALTH_OK',flush=True)
 # Failure to enqueue an alert raises before advancing the cursor.
 state['since']=now
 temporary=STATE.with_suffix('.tmp');temporary.write_text(json.dumps(state));temporary.replace(STATE)
if __name__=='__main__':main()
