"""Bounded recovery for known service failures; no mail deletion, routing, DNS or credential changes."""
import datetime,json,subprocess,time
from pathlib import Path
from types import SimpleNamespace
STATE=Path('/var/lib/zp-gateway-health/recovery.json')
EVENTS=Path('/var/lib/zp-gateway-health/recovery-events.jsonl')
SERVICES=('postfix','zp-signature-gateway','zp-employee-submission-filter','zp-workspace-pilot-filter','zp-delivery-notification','zp-submission-auth')
def command(args):
    try:return subprocess.run(args,capture_output=True,text=True,timeout=15)
    except subprocess.TimeoutExpired:return SimpleNamespace(returncode=124)
def record(event):
    event['time']=datetime.datetime.now(datetime.timezone.utc).isoformat()
    with EVENTS.open('a') as f:f.write(json.dumps(event)+'\n')
def repair(now=None):
    now=int(now or time.time());STATE.parent.mkdir(parents=True,exist_ok=True)
    state=json.loads(STATE.read_text()) if STATE.exists() else {}
    for service in SERVICES:
        if command(['systemctl','is-active','--quiet',service]).returncode==0:continue
        previous=state.get(service,{})
        # At most two attempts per service/hour, never an endless restart loop.
        attempts=[t for t in previous.get('attempts',[]) if now-t<3600]
        if len(attempts)>=2:continue
        attempts.append(now);state[service]={'attempts':attempts}
        temp=STATE.with_suffix('.tmp');temp.write_text(json.dumps(state));temp.replace(STATE)
        action=command(['systemctl','restart',service])
        healthy=command(['systemctl','is-active','--quiet',service]).returncode==0
        record({'service':service,'action':'restart','status':'recovered' if healthy else 'failed','exit_code':action.returncode})
    temp=STATE.with_suffix('.tmp');temp.write_text(json.dumps(state));temp.replace(STATE)
def gate(issues,state,now):
    """Grace is only for transient infrastructure checks, never permanent rejection/unknown code errors."""
    if not issues:
        if state.pop('transient_since',None):record({'action':'transient-check','status':'recovered'})
        return issues
    transient=all(x.startswith(('Service inactive:','Queue ','SES connection/TLS probe failed:')) for x in issues)
    if not transient:return issues
    first=state.setdefault('transient_since',now)
    if now-first<600:return []
    return issues
