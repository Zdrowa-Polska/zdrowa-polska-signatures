#!/usr/bin/env python3
"""Fresh read-only Directory + Gmail delegation proof for one clinic, never bodies.

Usage: clinic_access.py <slug>   (slug = lower-case clinic name from site_config.CLINICS)
"""
import json
import re
import sys
from pathlib import Path

EMAIL=re.compile(r'[a-z0-9._+\-]+@zdrowapolskagroup\.pl')

class Unavailable(RuntimeError):pass

def owner_for(slug):
    sys.path.insert(0,str(Path(__file__).resolve().parent))
    import site_config
    owners=[mailbox for mailbox,name in site_config.CLINICS.items() if name.lower()==slug]
    if len(owners)!=1:raise Unavailable('Unknown clinic')
    return owners[0]

def prove(owner,snapshot,delegates):
    accounts=snapshot.get('accounts',{})
    managers=snapshot.get('clinics',{}).get(owner,[])
    if owner not in accounts or len(managers)!=1 or managers[0] not in accounts:raise Unavailable('Active clinic mailbox and one manager required')
    actors={};seen=set()
    for row in delegates:
        email=row.get('emailAddress','').lower()
        if not EMAIL.fullmatch(email) or email in seen:raise Unavailable('Ambiguous delegate identity')
        seen.add(email)
        if email!=owner and row.get('verificationStatus')=='accepted' and email in accounts and email not in snapshot.get('clinic_accounts',[]):
            actors[email]=accounts[email]
    return {'owner':owner,'owner_id':accounts[owner],'manager':managers[0],'actors':actors}

def main(slug):
    if not re.fullmatch(r'[a-z0-9]+',slug):raise Unavailable('Invalid clinic')
    owner=owner_for(slug)
    settings=json.loads(Path('/etc/zp-%s-access.json'%slug).read_text())
    if settings.get('owner')!=owner:raise Unavailable('Wrong mailbox')
    sys.path.insert(0,'/opt/zp-clinic-access')
    from directory_source import google_source
    from core import GmailBackend
    snapshot=google_source(settings['delegator'],settings['admin'],settings['domain'],[owner]).read(force=True)
    delegates=GmailBackend(delegator=settings['delegator']).list(owner)
    print(json.dumps(prove(owner,snapshot,delegates)),flush=True)

if __name__=='__main__':
    try:main(sys.argv[1] if len(sys.argv)==2 else '')
    except Exception:
        print('Clinic identity verification unavailable',file=sys.stderr,flush=True)
        raise SystemExit(1)
