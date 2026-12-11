"""Recognize only verified local sudo password notices; unknown failures alert."""
import json
import mailbox
import re

HOST = 'signature-gateway.zdrowapolskagroup.pl'
COMMANDS = {'list', '/usr/bin/true', '/usr/bin/python3 /home/dhyk/lublin-check-w2.py'}

def candidate(message):
    return bool(re.fullmatch(
        r'[A-F0-9]+: to=<root@' + re.escape(HOST) +
        r'>, orig_to=<root>, relay=127\.0\.0\.1\[127\.0\.0\.1\]:10025, .*'
        r'dsn=5\.0\.0, status=bounced \(host 127\.0\.0\.1\[127\.0\.0\.1\] said: '
        r'550 Sender is not configured for this gateway \(in reply to end of DATA command\)\)', message))

def verified(message, entries, originals):
    if not candidate(message):
        return False
    queue = message.split(':', 1)[0]
    pickup = any(e.get('SYSLOG_IDENTIFIER', '').startswith('postfix/pickup') and
                 e.get('MESSAGE', '') == queue + ': uid=1000 from=<dhyk>' for e in entries)
    single = any(e.get('SYSLOG_IDENTIFIER', '').startswith('postfix/qmgr') and
                 re.fullmatch(re.escape(queue) + r': from=<dhyk@' + re.escape(HOST) +
                              r'>, size=\d+, nrcpt=1 \(queue active\)', e.get('MESSAGE', '')) for e in entries)
    if not (pickup and single):
        return False
    for dsn in originals:
        # Exact queue reference in the locally generated bounce, then inspect its original.
        if queue not in dsn.as_string() or not str(dsn.get('From', '')).startswith('Mail Delivery System'):
            continue
        for original in dsn.walk():
            subject = str(original.get('Subject', ''))
            if not (subject.startswith('*** SECURITY information for zp-signature-gateway.') and subject.endswith(' ***')):
                continue
            if original.get('To', '').strip() not in ('root', 'root@' + HOST):
                continue
            payload = original.get_payload(decode=True)
            if payload is None:
                continue
            body = payload.decode('utf-8', 'replace').strip()
            match = re.fullmatch(r'zp-signature-gateway\.[^\n]+ : [^\n]+ : dhyk : a password is required ; PWD=/home/dhyk ; USER=root ; COMMAND=([^\n]+)', body)
            if match and match.group(1) in COMMANDS:
                return True
    return False

def partition(entries, messages, spool='/var/mail/dhyk'):
    if not any(candidate(m) for m in messages):
        return messages, []
    try:
        originals = list(mailbox.mbox(spool, create=False))
        quiet = [m for m in messages if verified(m, entries, originals)]
        actionable = [m for m in messages if m not in quiet]
        for m in quiet:
            print(json.dumps({'event': 'known-local-sudo-notice', 'queue_id': m.split(':', 1)[0],
                              'result': 'journal-only', 'reason': 'verified local password-required notice'}), flush=True)
        return actionable, quiet
    except Exception as error:
        print('Local notice verification unavailable: ' + type(error).__name__, flush=True)
        return messages, []
