"""Shared gateway for all clinic mailboxes listed in site_config.CLINICS.

Caller MUST authenticate the Google Workspace route first. Every clinic gets
exactly the same rules; only its mailbox, display name, config file and state
directory differ. No message bodies are persisted. A clinic without an approved
live config stays synthetic-only.
"""
import hashlib
from contextlib import closing
import json
import re
import sqlite3
import subprocess
from datetime import datetime, timezone
from email import policy
from email.parser import BytesParser
from email.utils import formataddr, getaddresses
from html import escape
from pathlib import Path
from urllib.parse import quote

CLINIC_CONFIG = Path('/opt/zp-signature-gateway/signatures.json')
SAFE = {'from', 'to', 'cc', 'date', 'subject', 'message-id', 'in-reply-to',
        'references', 'mime-version', 'content-type', 'content-transfer-encoding',
        'content-disposition', 'content-language'}
ADDRESS = re.compile(r'[^\s<>@]+@[^\s<>@]+')


class Rejected(ValueError):
    pass


class Clinic:
    """One clinic mailbox; files follow /etc/zp-<slug>-gateway.json, /var/lib/zp-<slug>-gateway."""
    def __init__(self, owner, name):
        self.owner = str(owner).lower()
        self.name = name
        self.slug = name.lower()
        if not re.fullmatch(r'[a-z0-9]+', self.slug) or not ADDRESS.fullmatch(self.owner):
            raise ValueError('Invalid clinic definition')
        self.config = Path('/etc/zp-%s-gateway.json' % self.slug)
        self.state = Path('/var/lib/zp-%s-gateway' % self.slug)


def clinic_for(mailbox):
    import site_config
    mailbox = str(mailbox or '').lower()
    name = site_config.CLINICS.get(mailbox)
    return Clinic(mailbox, name) if name else None


def one_address(msg, header):
    values = msg.get_all(header, [])
    addresses = getaddresses([str(v) for v in values])
    if len(values) != 1 or len(addresses) != 1:
        raise Rejected('Missing or ambiguous ' + header)
    address = addresses[0][1].lower()
    if not ADDRESS.fullmatch(address):
        raise Rejected('Invalid ' + header)
    return address


def attachment_hashes(msg):
    # Hash whole attachment subtrees, including attached messages/inline images.
    found = []
    def visit(part):
        if part.get_content_disposition() == 'attachment' or part.get_filename() or part.get('Content-ID'):
            found.append(hashlib.sha256(part.as_bytes(policy=policy.SMTP)).hexdigest())
        elif part.is_multipart():
            for child in part.iter_parts():
                visit(child)
    visit(msg)
    return sorted(found)


def fresh_access(clinic):
    NAME = clinic.name
    # Authenticated route data stays in this process: only identity settings are
    # sent to the helper. No message body, recipient or attachment is passed.
    try:
        result = subprocess.run(
            ['/opt/zp-clinic-access/venv/bin/python', '-B', '/opt/zp-sendas/clinic_access.py', clinic.slug],
            capture_output=True, text=True, timeout=25, check=True,
            env={'PATH':'/usr/bin:/bin','PYTHONDONTWRITEBYTECODE':'1'})
        proof = json.loads(result.stdout)
        validate_access(clinic, proof)
        return proof
    except Exception:
        raise TemporarilyUnavailable(NAME + ' access verification unavailable') from None


class TemporarilyUnavailable(RuntimeError):
    pass


def validate_access(clinic, proof):
    OWNER, NAME = clinic.owner, clinic.name
    if not isinstance(proof, dict) or proof.get('owner') != OWNER or not isinstance(proof.get('owner_id'), str) or not proof['owner_id']:
        raise Rejected(NAME + ' access proof invalid')
    manager = proof.get('manager', '')
    if not isinstance(manager, str) or not re.fullmatch(r'[a-z0-9._+\-]+@zdrowapolskagroup\.pl', manager) or manager == OWNER:
        raise Rejected(NAME + ' manager invalid')
    actors = proof.get('actors')
    if not isinstance(actors, dict) or any(not isinstance(email, str) or not re.fullmatch(r'[a-z0-9._+\-]+@zdrowapolskagroup\.pl', email) or not isinstance(uid, str) or not uid or email == OWNER for email, uid in actors.items()):
        raise Rejected(NAME + ' delegates invalid')


def prepare(clinic, data, envelope, recipients, config, access=None):
    OWNER, NAME = clinic.owner, clinic.name
    msg = BytesParser(policy=policy.SMTP).parsebytes(data)
    if config.get('owner') != OWNER or str(envelope).lower() != OWNER or one_address(msg, 'From') != OWNER:
        raise Rejected('Outside ' + NAME + ' mailbox')
    mode = config.get('mode')
    if mode not in ('synthetic', 'live') or mode == 'live' and config.get('live_approved') is not True:
        raise Rejected(NAME + ' working mode not approved')
    dynamic = config.get('dynamic_delegates') is True
    if mode == 'live' and not dynamic:
        raise Rejected('Fresh Google delegation required in live mode')
    if dynamic:
        validate_access(clinic, access)
        manager, delegates = access['manager'], set(access['actors'])
    else:
        manager, delegates = config['manager'], set(config['delegates'])
    targets = {str(x).lower() for x in recipients}
    if not targets or any(not ADDRESS.fullmatch(x) for x in targets):
        raise Rejected('Invalid recipients')
    subject = str(msg.get('Subject', ''))
    report = (config.get('reports_enabled') is True and
              targets == {manager} and
              bool(re.fullmatch(re.escape(NAME) + r' — raport Gmail — \d{2}-\d{2}-\d{4}', subject)))
    if report:
        if one_address(msg, 'To') != manager or msg.get_all('Cc') or msg.get_all('Bcc'):
            raise Rejected('Report recipient mismatch')
    if mode == 'synthetic' and not report:
        if not targets <= set(config['synthetic_recipients']) or not re.sub(r'^(?:(?:Re|Fwd|Fw|Odp):\s*)+', '', subject, flags=re.I).startswith('[PILOT] ' + NAME + ' '):
            raise Rejected(NAME + ' synthetic controls only')
    actor = OWNER if report and not msg.get_all('Sender') else one_address(msg, 'Sender')
    if actor not in delegates and not (report and actor == OWNER):
        raise Rejected('Unrecognized ' + NAME + ' delegate')
    ids = msg.get_all('Message-ID', [])
    message_id = str(ids[0]).strip() if len(ids) == 1 else ''
    if not re.fullmatch(r'<[^\s<>]+@[^\s<>]+>', message_id):
        raise Rejected('Invalid Message-ID')
    if msg.get_content_type() in ('multipart/signed', 'multipart/encrypted', 'application/pkcs7-mime'):
        raise Rejected('Protected content requires separate handling')
    attachments = attachment_hashes(msg)
    for header in list(msg.keys()):
        if header.lower() not in SAFE:
            del msg[header]
    del msg['From']
    msg['From'] = formataddr((config['display_name'], OWNER))
    # All corporate employee addresses are private, including people not currently
    # delegated. Do not strip required To/Cc/References silently if they expose one.
    for header, value in msg.items():
        addresses = re.findall(r'[a-z0-9.!#$%&\x27*+/=?^_`{|}~-]+@zdrowapolskagroup\.pl', str(value).lower())
        if any(x != OWNER for x in addresses):
            # Manager delivery and its own address are intentional report metadata.
            recipient_addresses = {address.lower() for _, address in getaddresses([str(value)])}
            intentional = (mode == 'live' and header.lower() in ('to', 'cc')
                           and bool(recipient_addresses)
                           and all(ADDRESS.fullmatch(address) for address in recipient_addresses)
                           and set(addresses) <= recipient_addresses)
            if not (intentional or report and header.lower() == 'to' and one_address(msg, 'To') == manager):
                raise Rejected('Employee identity in retained header')
    refs = str(msg.get('References', '')).strip()
    if message_id not in refs.split():
        if msg.get('References') is not None:
            del msg['References']
        msg['References'] = (refs + ' ' + message_id).strip()
    record = dict(owner=OWNER, actor=actor, message_id=message_id, kind='report' if report else 'delegate')
    if dynamic:
        record['actor_id'] = access['owner_id'] if actor == OWNER else access['actors'][actor]
    return msg, record, attachments


def signature(clinic, OWNER, NAME):
    if clinic.get('email') != OWNER:
        raise Rejected(NAME + ' signature identity mismatch')
    website = 'https://zdrowapolskagroup.pl/'
    return {
        'text': '\n'.join([clinic['name'], clinic['address'], 'Tel. ' + clinic['phone'], 'Email: ' + OWNER, website]),
        'html': '<div style="font:13px Arial;line-height:1.45;margin:4px 0 20px">'
                '<strong>Z poważaniem,<br>' + escape(clinic['name']) + '</strong><br>'
                '<a href="https://www.google.com/maps/search/?api=1&amp;query=' + quote(clinic['address']) + '">' + escape(clinic['address']) + '</a><br>'
                'Tel. <a href="tel:' + ''.join(c for c in clinic['phone'] if c.isdigit() or c == '+') + '">' + escape(clinic['phone']) + '</a><br>'
                'Email: <a href="mailto:' + OWNER + '">' + OWNER + '</a><br>'
                '<a href="' + website + '">www.zdrowapolskagroup.pl</a></div>'
    }


def record_prepared(database, record, payload, NAME):
    OWNER = record['owner']
    digest = hashlib.sha256(payload).hexdigest()
    with closing(sqlite3.connect(database, timeout=15)) as db, db:
        db.execute('PRAGMA synchronous=FULL')
        db.execute('CREATE TABLE IF NOT EXISTS authors (owner TEXT NOT NULL, message_id TEXT NOT NULL, actor TEXT NOT NULL, payload_sha256 TEXT NOT NULL, created_utc TEXT NOT NULL, PRIMARY KEY(owner,message_id))')
        db.execute('CREATE TABLE IF NOT EXISTS actor_identities (email TEXT PRIMARY KEY, directory_id TEXT NOT NULL)')
        if record.get('actor_id'):
            pin = db.execute('SELECT directory_id FROM actor_identities WHERE email=?', (record['actor'],)).fetchone()
            if pin and pin[0] != record['actor_id']:
                raise Rejected(NAME + ' account identity changed; administrator review required')
            db.execute('INSERT OR IGNORE INTO actor_identities VALUES (?,?)', (record['actor'], record['actor_id']))
        old = db.execute('SELECT actor,payload_sha256 FROM authors WHERE owner=? AND message_id=?', (OWNER, record['message_id'])).fetchone()
        if old and old != (record['actor'], digest):
            raise Rejected('Conflicting ' + NAME + ' author or payload')
        db.execute('INSERT OR IGNORE INTO authors VALUES (?,?,?,?,?)', (OWNER, record['message_id'], record['actor'], digest, datetime.now(timezone.utc).isoformat()))


def handle(clinic, mailfrom, recipients, data, employee):
    OWNER, NAME = clinic.owner, clinic.name
    try:
        config = json.loads(clinic.config.read_text())
        access = fresh_access(clinic) if config.get('dynamic_delegates') is True else None
        msg, record, attachments = prepare(clinic, data, mailfrom, recipients, config, access)
        import signature_optout
        clinic_data = json.loads(CLINIC_CONFIG.read_text())[OWNER]
        sig = signature(clinic_data, OWNER, NAME)
        # API reports already carry the same clinic signature for direct internal
        # delivery. Do not append another one if Google also routes the report.
        has_report_signature = record['kind'] == 'report' and any(
            part.get_content_type() == 'text/plain' and not part.get_filename()
            and sig['text'] in part.get_content().replace('\r\n', '\n') for part in msg.walk())
        if not has_report_signature and not signature_optout.consume(msg, employee.replace_text_part, sig):
            employee.apply_signature(msg, sig)
        final = msg.as_bytes(policy=policy.SMTP)
        if attachment_hashes(BytesParser(policy=policy.SMTP).parsebytes(final)) != attachments:
            raise Rejected('Attachment changed during processing')
        record_prepared(clinic.state / 'authors.sqlite', record, final, NAME)
    except Rejected as error:
        return '550 5.7.1 ' + NAME + ': ' + str(error)
    except Exception:
        return '451 4.3.0 ' + NAME + ' preparation unavailable; retry later'
    employee.reinject(mailfrom, recipients, final)
    print(NAME + ': prepared and handed to relay', flush=True)
    return None
