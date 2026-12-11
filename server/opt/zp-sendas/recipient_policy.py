"""Internal-recipient policy. SMTP envelope recipients are mandatory evidence."""
from email.utils import getaddresses

DOMAIN = 'zdrowapolskagroup.pl'

def internal_only(msg, recipients):
    """Require every envelope and visible recipient to use the exact domain.

    Header recipients augment, never replace, envelope recipients: this covers
    Bcc on the SMTP transaction and visible recipients in split delivery batches.
    Unknown/malformed recipient evidence keeps the external-signature default.
    """
    if not recipients:
        return False
    addresses = []
    for value in recipients:
        if not isinstance(value, str) or value.count('@') != 1:
            return False
        addresses.append(value.strip())
    for name in ('To', 'Cc', 'Bcc', 'Resent-To', 'Resent-Cc', 'Resent-Bcc'):
        for header in msg.get_all(name, []):
            if getattr(header, 'defects', ()):
                return False
            parsed = getaddresses([str(header)])
            # Empty groups (undisclosed recipients) are valid; envelope decides.
            addresses.extend(address for _, address in parsed if address)
    for address in addresses:
        if address.count('@') != 1:
            return False
        local, domain = address.rsplit('@', 1)
        if not local or domain.lower() != DOMAIN or any(c.isspace() for c in address):
            return False
    return True

def remove_signature(msg, signature, replace_text_part):
    """Stage body-only edits; protect quotes and MIME attachments."""
    import mobile_choice
    if any(p.get_content_type() in ('multipart/signed', 'multipart/encrypted', 'application/pkcs7-mime') for p in msg.walk()):
        raise mobile_choice.UnsafeSignature('Cannot modify cryptographically protected message')
    parts = [(p, p.get_content()) for p in mobile_choice.body_parts(msg)]
    removed = []
    staged = []
    for part, body in parts:
        if not isinstance(body, str):
            continue
        if part.get_content_subtype() == 'html':
            updated = mobile_choice.remove_client_html(body, signature, removed)
            # Also recognize the exact server template if a client dropped the
            # Gmail wrapper. Match only within the current, unquoted message.
            parser = mobile_choice.SignatureSpans(updated)
            parser.feed(updated); parser.close()
            current, history = updated[:parser.current_end], updated[parser.current_end:]
            exact = signature['html']
            if exact and exact in current:
                removed.append(mobile_choice.visible_text(exact))
                current = current.replace('<!-- ZP-EMPLOYEE-SIGNATURE -->' + exact, '').replace(exact, '')
            staged.append((part, current + history))
    for part, body in parts:
        if isinstance(body, str) and part.get_content_subtype() == 'plain':
            staged.append((part, mobile_choice.remove_client_plain(body, signature, removed)))
    for part, updated in staged:
        if updated != part.get_content():
            replace_text_part(part, updated, part.get_content_subtype())
    while msg.get('X-ZP-Employee-Signature-Applied'):
        del msg['X-ZP-Employee-Signature-Applied']


def automatic_internal_message(msg, signature, replace_text_part):
    """Best-effort formatting must never defer otherwise valid internal mail.

    Work on a copy: ambiguous signatures and signed/encrypted messages keep
    the complete original message. Explicit opt-out uses the strict path.
    """
    import copy
    import mobile_choice
    candidate = copy.deepcopy(msg)
    try:
        import internal_signature
        internal_signature.remove(candidate, signature, replace_text_part)
    except mobile_choice.UnsafeSignature as error:
        known = {
            'Malformed signature markup', 'Unclosed signature markup',
            'Unrecognised client signature', 'Cannot safely locate the plain signature',
            'Cannot modify cryptographically protected message',
        }
        reason = str(error) if str(error) in known else 'Ambiguous signature'
        print('INTERNAL_SIGNATURE_PRESERVED reason=' + reason, flush=True)
        return msg
    return candidate
