import recipient_policy
import site_config
import signature_optout
#!/usr/bin/env python3
import gateway_safety
import json
import os
import re
import smtplib
import smtp_compat as smtpd  # aiosmtpd-backed; stdlib smtpd was removed in 3.12
from html.parser import HTMLParser
from email import policy
from email.parser import BytesParser
from email.utils import getaddresses
from pathlib import Path

LISTEN_HOST = os.environ.get("ZP_SUBMISSION_FILTER_HOST", "127.0.0.1")
LISTEN_PORT = int(os.environ.get("ZP_SUBMISSION_FILTER_PORT", "10027"))
REINJECT_HOST = os.environ.get("ZP_SUBMISSION_REINJECT_HOST", "127.0.0.1")
REINJECT_PORT = int(os.environ.get("ZP_SUBMISSION_REINJECT_PORT", "10026"))
SIGNATURES_FILE = Path(os.environ.get(
    "ZP_EMPLOYEE_SIGNATURES_FILE",
    "/opt/zp-signature-gateway/employee-signatures.json",
))
CORPORATE_DOMAIN = os.environ.get("ZP_CORPORATE_DOMAIN", "zdrowapolskagroup.pl").lower()

SMTP_WIRE_POLICY = policy.SMTP.clone(max_line_length=998)

def smtp_bytes(msg):
    for part in msg.walk():
        for name in ('Content-Type', 'Content-Disposition'):
            value = part.get(name)
            if value is not None:
                part.replace_header(name, str(value))
    return msg.as_bytes(policy=SMTP_WIRE_POLICY)


HEADER_MARKER = "X-ZP-Employee-Signature-Applied"
HTML_MARKER = '<!-- ZP-EMPLOYEE-SIGNATURE -->'
PL_DISCLAIMER_MARKER = "Niniejsza wiadomość wraz z załącznikami zawiera ściśle poufne"
EN_DISCLAIMER_MARKER = "This email with all its attachments is confidential"

HTML_QUOTE_MARKERS = (
    '<div class="gmail_quote',
    "<blockquote",
    '<div id="divrplyfwdmsg"',
    '<div class="gmail_attr"',
)

PLAIN_QUOTE_PATTERNS = (
    re.compile(r"(?im)^-{2,}\s*Forwarded message\s*-{2,}\s*$"),
    re.compile(r"(?im)^-{2,}\s*Переслане повідомлення\s*-{2,}\s*$"),
    re.compile(r"(?im)^-{2,}\s*Wiadomość przekazana\s*-{2,}\s*$"),
    re.compile(r"(?im)^-----Original Message-----\s*$"),
    re.compile(r"(?im)^.+\b(?:wrote|napisał|napisała|napisał\(a\)|пише|писав|написав|написала|написал):\s*$"),
)


def load_signatures():
    import profile_runtime
    unified = profile_runtime.signatures()
    if unified is not None:
        return unified
    with SIGNATURES_FILE.open("r", encoding="utf-8") as handle:
        payload = json.load(handle)

    signatures = payload.get("signatures", payload)
    if not isinstance(signatures, dict):
        raise ValueError("employee-signatures.json must contain an object mapping email -> signature")

    out = {}
    for email, item in signatures.items():
        address = str(email).strip().lower()
        if not address.endswith("@" + CORPORATE_DOMAIN):
            continue
        if not isinstance(item, dict) or not item.get("html") or not item.get("text"):
            continue
        out[address] = {
            "html": str(item["html"]),
            "text": str(item["text"]),
        }
    return out


def already_has_signature(text):
    value = text or ""
    return (
        HTML_MARKER in value
        or PL_DISCLAIMER_MARKER in value
        or EN_DISCLAIMER_MARKER in value
    )



class GmailSignatureSpans(HTMLParser):
    """Locate complete Gmail signature elements without rewriting other markup."""
    def __init__(self, source):
        super().__init__(convert_charrefs=False)
        self.source = source
        self.lines = [0]
        for match in re.finditer("\n", source):
            self.lines.append(match.end())
        self.stack = []
        self.spans = []

    def source_offset(self):
        line, column = self.getpos()
        return self.lines[line - 1] + column

    def handle_starttag(self, tag, attrs):
        if tag == "div":
            classes = dict(attrs).get("class", "").split()
            self.stack.append((self.source_offset(), "gmail_signature" in classes))

    def handle_endtag(self, tag):
        if tag == "div" and self.stack:
            start, signature = self.stack.pop()
            if signature:
                end = self.source.find(">", self.source_offset()) + 1
                self.spans.append((start, end))


def remove_source_html_signature(body, current_end):
    parser = GmailSignatureSpans(body[:current_end])
    parser.feed(body[:current_end])
    spans = []
    for start, end in parser.spans:
        block = body[start:end].lower()
        if "zdrowa polska" in block:
            continue
        if any(src['company'].lower() in block and src['mailbox'].lower() in block
               for src in site_config.SOURCE_MAILBOXES):
            spans.append((start, end))
    for start, end in sorted(spans, reverse=True):
        body = body[:start] + body[end:]
    return body, bool(spans)


def _source_plain_pattern(src):
    esc = re.escape
    return (
        r"^Best regards,?[ \t]*\r?\n(?:[ \t]*\r?\n)*"
        r"\*?" + esc(src['name']) + r"\*?[ \t]*\r?\n(?:[ \t]*\r?\n)*"
        + esc(src['company']) + r"[ \t]*\r?\n" + esc(src['title']) + r"[ \t]*\r?\n"
        r"mob\.[^\r\n]*\r?\n"
        r"e-mail:[ \t]*" + esc(src['mailbox']) + r"[ \t]*\r?\n"
        + esc(src['site']) + r"[ \t]*(?:\r?\n|$)"
    )


SOURCE_PLAIN_SIGNATURE = re.compile(
    "|".join("(?:%s)" % _source_plain_pattern(src) for src in site_config.SOURCE_MAILBOXES) or r"(?!x)x",
    re.IGNORECASE | re.MULTILINE)


def insert_html_signature(body, signature):
    decorated = HTML_MARKER + signature
    lower = body.lower()
    positions = []

    for marker in HTML_QUOTE_MARKERS:
        pos = lower.find(marker)
        if pos >= 0:
            positions.append(pos)

    current_end = min(positions) if positions else len(body)
    # Repair only this company's image source URLs in the current message.
    # Quoted history, other links and attachments retain their original bytes.
    current, repaired = re.subn(
        r"(<img\b[^>]*?\bsrc\s*=\s*['\"])https://zdrowapolska\.github\.io/zdrowa-polska-signatures/(?=(?:photos/|assets/))",
        r'\1https://zdrowa-polska.github.io/zdrowa-polska-signatures/',
        body[:current_end], flags=re.IGNORECASE,
    )
    body = current + body[current_end:]
    current_end = len(current)
    body, removed = remove_source_html_signature(body, current_end)
    lower = body.lower()
    positions = [lower.find(marker) for marker in HTML_QUOTE_MARKERS if lower.find(marker) >= 0]
    current_end = min(positions) if positions else len(body)
    if already_has_signature(body[:current_end]):
        return body, removed or bool(repaired)

    if positions:
        pos = min(positions)
        return body[:pos] + decorated + body[pos:], True

    body_close = lower.rfind("</body>")
    if body_close >= 0:
        return body[:body_close] + decorated + body[body_close:], True

    return body + decorated, True


def plain_quote_positions(body):
    """Start offsets of quoted history in a plain-text body.

    Besides the generic patterns, use the same boundary as signature removal
    (mobile_choice.plain_current_end): it recognises Gmail's Polish attribution
    wrapped over two lines ("... <a@b.pl>\nnapisał(a):"), which the line-based
    patterns miss, so the signature lands above the quote, not below it.
    """
    positions = [m.start() for pattern in PLAIN_QUOTE_PATTERNS for m in [pattern.search(body)] if m]
    import mobile_choice
    end = mobile_choice.plain_current_end(body)
    if end < len(body):
        positions.append(end)
    return positions


def insert_plain_signature(body, signature):
    positions = plain_quote_positions(body)

    current_end = min(positions) if positions else len(body)
    current, removed = SOURCE_PLAIN_SIGNATURE.subn("", body[:current_end])
    body = current + body[current_end:]
    positions = plain_quote_positions(body)
    current_end = min(positions) if positions else len(body)
    if already_has_signature(body[:current_end]):
        return body, bool(removed)

    decorated = "\n\n" + signature.strip() + "\n\n"

    if positions:
        pos = min(positions)
        return body[:pos].rstrip() + decorated + body[pos:], True

    return body.rstrip() + decorated, True


def replace_text_part(part, new_text, subtype):
    charset = part.get_content_charset() or "utf-8"
    disposition = part.get("Content-Disposition")
    content_id = part.get("Content-ID")

    try:
        new_text.encode(charset)
    except (UnicodeEncodeError, LookupError):
        charset = "utf-8"
    part.set_content(new_text, subtype=subtype, charset=charset)

    if disposition:
        del part["Content-Disposition"]
        part["Content-Disposition"] = disposition
    if content_id:
        del part["Content-ID"]
        part["Content-ID"] = content_id


def body_parts(msg):
    if msg.get_content_disposition() == "attachment" or msg.get_content_type() == "message/rfc822":
        return
    if msg.is_multipart():
        for child in msg.iter_parts():
            yield from body_parts(child)
    else:
        yield msg


def apply_signature(msg, signature):
    changed = False

    if msg.is_multipart():
        for part in body_parts(msg):
            if part.is_multipart():
                continue
            if (part.get_content_disposition() or "").lower() == "attachment":
                continue

            ctype = part.get_content_type().lower()
            if ctype not in ("text/plain", "text/html"):
                continue

            try:
                body = part.get_content()
            except Exception:
                continue

            if not isinstance(body, str):
                continue

            if ctype == "text/html":
                updated, did_change = insert_html_signature(body, signature["html"])
                if did_change:
                    replace_text_part(part, updated, "html")
                    changed = True
            else:
                updated, did_change = insert_plain_signature(body, signature["text"])
                if did_change:
                    replace_text_part(part, updated, "plain")
                    changed = True
    else:
        ctype = msg.get_content_type().lower()
        if ctype in ("text/plain", "text/html"):
            body = msg.get_content()
            if isinstance(body, str):
                if ctype == "text/html":
                    updated, changed = insert_html_signature(body, signature["html"])
                    if changed:
                        replace_text_part(msg, updated, "html")
                else:
                    updated, changed = insert_plain_signature(body, signature["text"])
                    if changed:
                        replace_text_part(msg, updated, "plain")

    if changed:
        while msg.get(HEADER_MARKER):
            del msg[HEADER_MARKER]
        msg[HEADER_MARKER] = "yes"

    return changed


def log_decision(action, msg=None, sender='', rcpttos=()):
    """One line per message: what the gateway did and why (no bodies, no full addresses)."""
    ext = sum(1 for r in rcpttos if not str(r).lower().endswith('@' + CORPORATE_DOMAIN))
    mid = str(msg.get('Message-ID', '')).strip()[:200] if msg is not None else ''
    print('DECISION action=%s from=%s rcpt_internal=%d rcpt_external=%d msgid=%s'
          % (action, sender or '-', len(rcpttos) - ext, ext, mid or '-'), flush=True)


def reinject(mailfrom, rcpttos, payload):
    with smtplib.SMTP(REINJECT_HOST, REINJECT_PORT, timeout=30) as client:
        gateway_safety.send_atomic(client, mailfrom, rcpttos, payload)


class SubmissionSignatureServer(smtpd.SMTPServer):
    def process_message(self, peer, mailfrom, rcpttos, data, **kwargs):
        try:
            return self.handle_message(mailfrom, rcpttos, data)
        except Exception as error:
            print("Employee filter temporary failure: " + type(error).__name__ + (": " + str(error) if type(error).__name__ == "UnsafeSignature" else ""), flush=True)
            return "451 4.3.0 Employee signature processing temporarily unavailable"

    def handle_message(self, mailfrom, rcpttos, data):
        msg = BytesParser(policy=policy.SMTP).parsebytes(data)
        return self.handle_parsed_message(mailfrom, rcpttos, msg)

    def handle_parsed_message(self, mailfrom, rcpttos, msg):
        addresses = getaddresses([str(msg.get("From", ""))])
        if len(msg.get_all("From", [])) != 1 or len(addresses) != 1:
            log_decision('rejected:from', msg, '', rcpttos)
            return "550 5.7.1 A single corporate From address is required"
        header_from = addresses[0][1].lower()
        envelope_from = str(mailfrom or "").strip().lower()

        if len(msg.get_all("From", [])) != 1 or not header_from.endswith("@" + CORPORATE_DOMAIN):
            log_decision('rejected:from', msg, header_from, rcpttos)
            return "550 5.7.1 A single corporate From address is required"

        if not envelope_from or envelope_from != header_from:
            log_decision('rejected:envelope', msg, header_from, rcpttos)
            return "550 5.7.1 Envelope sender must match the corporate From address"

        if header_from == site_config.GROUP_SENDER:
            log_decision('group', msg, header_from, rcpttos)
            import group_submission
            return group_submission.handle(
                msg, mailfrom, rcpttos, gateway_safety.normalize_sender,
                reinject, smtp_bytes)

        signatures = load_signatures()
        signature = signatures.get(header_from)
        if not signature:
            log_decision('rejected:no-signature', msg, header_from, rcpttos)
            return "550 5.7.1 No employee signature is configured for this sender"

        gateway_safety.normalize_sender(msg, header_from)
        import profile_runtime
        # Preserve ambiguous or signed internal messages.
        if not recipient_policy.internal_only(msg, rcpttos):
            import profile_delivery
            candidate = profile_delivery.prepare(msg, signature, replace_text_part)
            if candidate is None:
                log_decision('preserved:ambiguous-client-signature', msg, header_from, rcpttos)
                reinject(mailfrom, rcpttos, smtp_bytes(msg))
                return None
            msg = candidate
        if signature.get('enabled') is False:
            log_decision('disabled', msg, header_from, rcpttos)
            reinject(mailfrom, rcpttos, smtp_bytes(msg))
            return None
        if recipient_policy.internal_only(msg, rcpttos):
            import copy
            import mobile_choice
            staged = copy.deepcopy(msg)
            try:
                optout = signature_optout.consume(staged, replace_text_part, signature)
                if optout:
                    recipient_policy.remove_signature(staged, signature, replace_text_part)
                    action = 'internal:optout'
                else:
                    staged = recipient_policy.automatic_internal_message(staged, signature, replace_text_part)
                    action = 'internal:no-signature'
            except mobile_choice.UnsafeSignature as error:
                # Sender/route checks above have passed. Formatting must never
                # block internal mail; keep the complete normalized original.
                print('INTERNAL_SIGNATURE_PRESERVED reason=' + str(error), flush=True)
                staged = msg
                action = 'internal:preserved'
            log_decision(action, msg, header_from, rcpttos)
            reinject(mailfrom, rcpttos, smtp_bytes(staged))
            return None
        optout = signature_optout.consume(msg, replace_text_part, signature)
        if optout:
            recipient_policy.remove_signature(msg, signature, replace_text_part)
            action = 'optout'
        elif recipient_policy.internal_only(msg, rcpttos):
            msg = recipient_policy.automatic_internal_message(msg, signature, replace_text_part)
            action = 'internal:no-signature'
        else:
            action = 'signed' if apply_signature(msg, signature) else 'signed:already-present'
        log_decision(action, msg, header_from, rcpttos)
        reinject(mailfrom, rcpttos, smtp_bytes(msg))
        return None


if __name__ == "__main__":
    server = SubmissionSignatureServer((LISTEN_HOST, LISTEN_PORT), None, data_size_limit=40_000_000)
    print(
        "Zdrowa Polska employee submission signature filter listening on "
        f"{LISTEN_HOST}:{LISTEN_PORT}; reinject={REINJECT_HOST}:{REINJECT_PORT}"
    )
    smtpd.loop()
