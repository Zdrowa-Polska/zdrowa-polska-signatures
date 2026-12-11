"""Undeployed pilot adapter for a separately authorized Workspace route."""
import hmac
import json
import os
from pathlib import Path
from email import policy
from email.parser import BytesParser
import submission_filter as employee

ROUTE_HEADER = 'X-ZP-Workspace-Pilot-Key'
PILOT = 'dhyk@zdrowapolskagroup.pl'
TOKEN_FILE = Path('/opt/zp-sendas/workspace-pilot-key')
ALLOWED_SENDERS_FILE = Path('/opt/zp-sendas/workspace-allowed-senders.json')

def authenticate_route(msg, envelope, token, allowed_senders=None):
    values = msg.get_all(ROUTE_HEADER, [])
    allowed_senders = {PILOT} if allowed_senders is None else allowed_senders
    if envelope.lower() not in allowed_senders:
        return False
    if len(values) != 1 or not token or len(token) < 40:
        return False
    if not hmac.compare_digest(str(values[0]).strip().encode(), token.encode()):
        return False
    del msg[ROUTE_HEADER]
    return True

class WorkspacePilotServer(employee.SubmissionSignatureServer):
    def handle_message(self, mailfrom, rcpttos, data):
        msg = BytesParser(policy=policy.SMTP).parsebytes(data)
        token = TOKEN_FILE.read_text(encoding='ascii').strip()
        if ALLOWED_SENDERS_FILE.exists():
            allowed = set(json.loads(ALLOWED_SENDERS_FILE.read_text()))
        else:
            allowed = {PILOT}
        import profile_runtime
        unified_allowed = profile_runtime.allowed_senders()
        if unified_allowed is not None:
            allowed = unified_allowed
        allowed.add('lublin@zdrowapolskagroup.pl')
        allowed.add('krynki@zdrowapolskagroup.pl')
        if not authenticate_route(msg, str(mailfrom or ''), token, allowed):
            return '550 5.7.1 Workspace pilot route authentication failed'
        if str(mailfrom or '').lower() == 'lublin@zdrowapolskagroup.pl':
            import lublin_gateway
            return lublin_gateway.handle(mailfrom, rcpttos, employee.smtp_bytes(msg), employee)
        if str(mailfrom or '').lower() == 'krynki@zdrowapolskagroup.pl':
            import krynki_gateway
            return krynki_gateway.handle(mailfrom, rcpttos, employee.smtp_bytes(msg), employee)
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
