#!/usr/bin/env python3
"""Fresh read-only Directory + Gmail delegation proof for Lublin, never bodies."""
import json
import re
import sys
from pathlib import Path

OWNER='lublin@zdrowapolskagroup.pl'
SETTINGS=Path('/etc/zp-lublin-access.json')
EMAIL=re.compile(r'[a-z0-9._+\-]+@zdrowapolskagroup\.pl')

class Unavailable(RuntimeError):pass

def prove(snapshot,delegates):
    accounts=snapshot.get('accounts',{})
    managers=snapshot.get('clinics',{}).get(OWNER,[])
    if OWNER not in accounts or len(managers)!=1 or managers[0] not in accounts:raise Unavailable('Active Lublin and one manager required')
    actors={};seen=set()
    for row in delegates:
        email=row.get('emailAddress','').lower()
        if not EMAIL.fullmatch(email) or email in seen:raise Unavailable('Ambiguous delegate identity')
        seen.add(email)
        if email!=OWNER and row.get('verificationStatus')=='accepted' and email in accounts and email not in snapshot.get('clinic_accounts',[]):
            actors[email]=accounts[email]
    return {'owner':OWNER,'owner_id':accounts[OWNER],'manager':managers[0],'actors':actors}

def main():
    settings=json.loads(SETTINGS.read_text())
    if settings.get('owner')!=OWNER:raise Unavailable('Wrong mailbox')
    sys.path.insert(0,'/opt/zp-clinic-access')
    from directory_source import google_source
    from core import GmailBackend
    snapshot=google_source(settings['delegator'],settings['admin'],settings['domain'],[OWNER]).read(force=True)
    delegates=GmailBackend(delegator=settings['delegator']).list(OWNER)
    result=prove(snapshot,delegates)
    print(json.dumps(result),flush=True)
if __name__=='__main__':
    try:main()
    except Exception:
        print('Lublin identity verification unavailable',file=sys.stderr,flush=True)
        raise SystemExit(1)
