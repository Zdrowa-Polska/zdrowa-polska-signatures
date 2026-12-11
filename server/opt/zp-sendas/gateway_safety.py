"""SMTP boundary safeguards shared by authenticated signature routes."""
import smtplib
from email import policy
MAX_MESSAGE_BYTES = 40_000_000
WIRE_POLICY = policy.SMTP.clone(max_line_length=998)

def normalize_sender(msg, corporate_sender):
    # Call only after the route has authenticated envelope == corporate From.
    # Calendar's Sender is Google's service, which SES cannot authenticate for us.
    if msg.get_all('Sender'):
        del msg['Sender']
        msg['Sender'] = corporate_sender
    # A relay generates the final Return-Path from the SMTP envelope.
    if msg.get_all('Return-Path'):
        del msg['Return-Path']

def smtp_bytes(msg):
    for part in msg.walk():
        for name in ('Content-Type', 'Content-Disposition'):
            if part.get(name) is not None:
                part.replace_header(name, str(part[name]))
    return msg.as_bytes(policy=WIRE_POLICY)

def send_atomic(client, sender, recipients, payload):
    """Never send DATA after a partial RCPT rejection (avoids silent loss)."""
    if len(payload) > MAX_MESSAGE_BYTES:
        raise smtplib.SMTPDataError(552, b'5.3.4 Message exceeds 40 MB gateway limit')
    client.ehlo_or_helo_if_needed()
    options = ['size='+str(len(payload))] if client.has_extn('size') else []
    code,reply=client.mail(sender,options)
    if code != 250:
        raise smtplib.SMTPSenderRefused(code,reply,sender)
    refused={}
    for recipient in recipients:
        code,reply=client.rcpt(recipient)
        if code not in (250,251):refused[recipient]=(code,reply)
    if refused or not recipients:
        client.rset()
        raise smtplib.SMTPRecipientsRefused(refused)
    code,reply=client.data(payload)
    if code != 250:raise smtplib.SMTPDataError(code,reply)
