"""Undeployed pilot adapter for a separately authorized Workspace route."""
import hmac
import json
import os
from pathlib import Path
from email import policy
from email.parser import BytesParser
import submission_filter as employee

ROUTE_HEADER = 'X-ZP-Workspace-Pilot-Key'
import site_config
PILOT = site_config.PILOT_SENDER
TOKEN_FILE = Path('/opt/zp-sendas/workspace-pilot-key')
ALLOWED_SENDERS_FILE = Path('/opt/zp-sendas/workspace-allowed-senders.json')

def authenticate_route(msg, envelope, token, allowed_senders=None):
    """token: one key or a list of keys (key rotation: old and new accepted together)."""
    values = msg.get_all(ROUTE_HEADER, [])
    allowed_senders = {PILOT} if allowed_senders is None else allowed_senders
    if envelope.lower() not in allowed_senders:
        return False
    keys = [token] if isinstance(token, str) else list(token or [])
    keys = [k for k in keys if k and len(k) >= 40]
    if len(values) != 1 or not keys:
        return False
    supplied = str(values[0]).strip().encode()
    match = [i for i, k in enumerate(keys) if hmac.compare_digest(supplied, k.encode())]
    if not match:
        return False
    if len(keys) > 1:
        # During key rotation: shows when Google has switched to the new key (slot 2).
        print('ROUTE_KEY_MATCH slot=%d of %d' % (match[0] + 1, len(keys)), flush=True)
    del msg[ROUTE_HEADER]
    return True


def read_keys():
    """workspace-pilot-key may hold several keys, one per line, during rotation."""
    return [line.strip() for line in TOKEN_FILE.read_text(encoding='ascii').splitlines() if line.strip()]

class WorkspacePilotServer(employee.SubmissionSignatureServer):
    def handle_message(self, mailfrom, rcpttos, data):
        msg = BytesParser(policy=policy.SMTP).parsebytes(data)
        token = read_keys()
        if ALLOWED_SENDERS_FILE.exists():
            allowed = set(json.loads(ALLOWED_SENDERS_FILE.read_text()))
        else:
            allowed = {PILOT}
        import profile_runtime
        unified_allowed = profile_runtime.allowed_senders()
        if unified_allowed is not None:
            allowed = unified_allowed
        allowed.update(site_config.CLINIC_GATEWAYS)
        if not authenticate_route(msg, str(mailfrom or ''), token, allowed):
            return '550 5.7.1 Workspace pilot route authentication failed'
        gateway = site_config.CLINIC_GATEWAYS.get(str(mailfrom or '').lower())
        if gateway:
            import importlib
            return importlib.import_module(gateway).handle(mailfrom, rcpttos, employee.smtp_bytes(msg), employee)
        # This gateway changes the signed body and removes the private route key.
        # SES signs the resulting message; do not forward invalid upstream proofs.
        for header in ('DKIM-Signature', 'ARC-Seal', 'ARC-Message-Signature',
                       'ARC-Authentication-Results', 'Authentication-Results'):
            while msg.get(header):
                del msg[header]
        return super().handle_parsed_message(mailfrom, rcpttos, msg)

if __name__ == '__main__':
    WorkspacePilotServer(('127.0.0.1', 10028), None, data_size_limit=40_000_000)
    employee.smtpd.loop()
