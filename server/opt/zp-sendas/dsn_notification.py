"""Convert local null-sender DSNs to non-recursive, SES-compatible notices."""
import smtp_compat as smtpd  # aiosmtpd-backed; stdlib smtpd was removed in 3.12
import smtplib
from email import policy
from email.message import EmailMessage
from email.parser import BytesParser
from email.utils import formatdate, make_msgid

DOMAIN = 'zdrowapolskagroup.pl'
SENDER = 'mailer-daemon@' + DOMAIN
WIRE_POLICY = policy.SMTP.clone(max_line_length=998)


def notification(data, recipients):
    report = BytesParser(policy=policy.SMTP).parsebytes(data)
    details = []
    parts = report.get_payload() if report.is_multipart() else [report]
    for part in parts:
        if part.get_content_type() == 'text/plain':
            details.append(part.get_content(errors='replace'))
        elif part.get_content_type() == 'message/delivery-status':
            details.extend(str(block) for block in part.get_payload())
    if not details:
        raise ValueError('No delivery report explanation')
    delayed = any(part.get_content_type() == 'message/delivery-status' and any(str(block.get('Action', '')).lower() == 'delayed' for block in part.get_payload()) for part in parts)
    out = EmailMessage(policy=WIRE_POLICY)
    out['From'] = 'Zdrowa Polska - niedostarczenie <' + SENDER + '>'
    out['To'] = ', '.join(recipients)
    out['Subject'] = ('Opóźnienie dostarczenia: ' if delayed else 'Niedostarczenie: ') + str(report.get('Subject', 'wiadomość'))
    out['Date'] = formatdate(localtime=False)
    out['Message-ID'] = make_msgid(domain=DOMAIN)
    out['Auto-Submitted'] = 'auto-generated'
    out['X-Auto-Response-Suppress'] = 'All'
    out['X-ZP-Delivery-Notification'] = 'yes'
    out.set_content(('Automatyczne powiadomienie Zdrowa Polska. Dostarczenie jest opóźnione; próby będą kontynuowane.\n' if delayed else 'Automatyczne powiadomienie Zdrowa Polska. Wiadomość nie została dostarczona.\n') +
                    'Nie odpowiadaj na ten automatyczny raport.\n\n' + '\n\n'.join(details), cte='base64')
    return out.as_bytes(policy=WIRE_POLICY)


class DeliveryNotificationServer(smtpd.SMTPServer):
    def process_message(self, peer, mailfrom, rcpttos, data, **kwargs):
        if peer[0] != '127.0.0.1' or mailfrom not in (str(), chr(60)+chr(62)):
            return '550 5.7.1 Local null-sender reports only'
        if not rcpttos or any(not r.lower().endswith('@' + DOMAIN) for r in rcpttos):
            return '550 5.7.1 Corporate notification recipients only'
        try:
            wire = notification(data, rcpttos)
            with smtplib.SMTP('127.0.0.1', 10026, timeout=30) as client:
                client.ehlo()
                if not client.has_extn('dsn'):
                    raise ValueError('Reinjection must support NOTIFY=NEVER')
                refused = client.sendmail(SENDER, rcpttos, wire, rcpt_options=['NOTIFY=NEVER'])
                if refused:
                    raise ValueError('Reinjection refused a recipient')
            print('Delivery notification reinjected with NOTIFY=NEVER', flush=True)
        except Exception as error:
            print('Delivery notification deferred: ' + type(error).__name__, flush=True)
            return '451 4.3.0 Delivery notification temporarily unavailable'


if __name__ == '__main__':
    DeliveryNotificationServer(('127.0.0.1', 10029), None)
    smtpd.loop()
