"""Mobile opt-out protocol candidate; invoke only AFTER sender authentication.

This module does not send mail or alter headers. None means no mobile choice.
The caller must convert UnsafeSignature to a temporary SMTP processing failure,
not forward an unprocessed instruction or guess which body text is a signature.
"""
from html.parser import HTMLParser
import re

BASE = 'https://zdrowapolskagroup.pl/.well-known/zp-signature-choice/v1/'
VOID = {'br', 'hr', 'img', 'input', 'meta', 'link', 'wbr', 'source'}


class UnsafeSignature(ValueError):
    pass


class Choices(HTMLParser):
    def __init__(self, source):
        super().__init__(convert_charrefs=True)
        self.source = source
        self.lines = [0]
        for line in source.splitlines(keepends=True):
            self.lines.append(self.lines[-1] + len(line))
        self.active = None
        self.spans = []
        self.stopped = False

    def source_position(self):
        line, col = self.getpos()
        return self.lines[line - 1] + col

    def handle_starttag(self, tag, attrs):
        if self.stopped:
            return
        attrs = dict(attrs)
        if self.active is not None:
            self.stopped = True
            return
        if tag == 'a' and attrs.get('href') in (BASE + 'on', BASE + 'off'):
            self.active = (self.source_position(), attrs['href'][len(BASE):])
        elif tag not in ('html', 'body', 'div', 'p', 'span', 'br'):
            self.stopped = True
        elif set(attrs.get('class', '').split()) & {'gmail_quote', 'gmail_signature'}:
            self.stopped = True

    def handle_endtag(self, tag):
        if self.stopped:
            return
        if self.active is not None:
            if tag != 'a':
                self.stopped = True
                return
            start, mode = self.active
            self.spans.append((start, self.source.find('>', self.source_position()) + 1, mode))
            self.active = None

    def handle_data(self, text):
        if self.stopped:
            return
        # Only zero-width/whitespace content can constitute a control.
        if text.replace('\u200b', '').strip():
            self.stopped = True


def extract_choices(body):
    parser = Choices(body)
    parser.feed(body)
    parser.close()
    if parser.active is not None:
        raise UnsafeSignature('Incomplete mobile signature choice')
    if not parser.spans:
        return body, None
    cleaned = body
    for start, end, _ in reversed(parser.spans):
        cleaned = cleaned[:start] + cleaned[end:]
    return cleaned, parser.spans[0][2]


class SignatureSpans(HTMLParser):
    def __init__(self, source):
        super().__init__(convert_charrefs=True)
        self.source = source
        self.lines = [0]
        for line in source.splitlines(keepends=True):
            self.lines.append(self.lines[-1] + len(line))
        self.stack = []
        self.spans = []
        self.current_end = len(source)

    def source_position(self):
        line, col = self.getpos()
        return self.lines[line - 1] + col

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        classes = set(attrs.get('class', '').split())
        quote = tag == 'blockquote' or 'gmail_quote' in classes or attrs.get('id') == 'divRplyFwdMsg'
        if quote:
            self.current_end = min(self.current_end, self.source_position())
        protected = quote or any(x[3] for x in self.stack)
        if tag not in VOID:
            self.stack.append((tag, self.source_position(),
                               'gmail_signature' in classes or attrs.get('data-smartmail') == 'gmail_signature',
                               protected))

    def handle_endtag(self, tag):
        if tag in VOID:
            return
        if not self.stack or self.stack[-1][0] != tag:
            # Never guess boundaries on malformed signature markup.
            if any(x[2] for x in self.stack):
                raise UnsafeSignature('Malformed signature markup')
            return
        _, start, signature, protected = self.stack.pop()
        if signature and not protected and start < self.current_end:
            end = self.source.find('>', self.source_position()) + 1
            self.spans.append((start, end))


class VisibleText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.text = []

    def handle_data(self, data):
        self.text.append(data)


def visible_text(source):
    parser = VisibleText()
    parser.feed(source)
    parser.close()
    return ' '.join(parser.text)


def remove_client_html(body, signature, removed_text=None):
    parser = SignatureSpans(body)
    parser.feed(body)
    parser.close()
    if any(x[2] and not x[3] for x in parser.stack):
        raise UnsafeSignature('Unclosed signature markup')
    # Accept only a signature containing a configured sender address.
    emails = set(re.findall(r'[\w.+-]+@zdrowapolskagroup\.pl', signature['text'], re.I))
    spans = []
    for start, end in parser.spans:
        fragment = body[start:end]
        if not visible_text(fragment).strip():
            spans.append((start, end))
            continue
        if not emails or not any(email.lower() in fragment.lower() for email in emails):
            raise UnsafeSignature('Unrecognised client signature')
        spans.append((start, end))
    # Nested signature containers describe one removable outer span.
    spans = [(a, b) for a, b in spans if not any(c <= a and b <= d and (a, b) != (c, d) for c, d in spans)]
    for start, end in sorted(spans, reverse=True):
        if removed_text is not None and visible_text(body[start:end]).strip():
            removed_text.append(visible_text(body[start:end]))
        body = body[:start] + body[end:]
    return body


def plain_tokens(source):
    # Gmail's plain alternative adds image annotations and link destinations.
    # Mask them without shifting offsets into the original body.
    source = re.sub(r'\[image:[^\]]*\]|<[^<>\r\n]+>',
                    lambda m: ' ' * len(m[0]), source, flags=re.I)
    return list(re.finditer(r'\w+|[^\w\s\u200b]', source))


def plain_current_end(body):
    quote = re.search(r'(?im)^(?:>|On .+wrote:|W dniu .+napisał|Dnia .+napisał|У .+писав|.+пише:|.+написал:|[-]{2,}\s*(?:Forwarded|Original|Wiadomość|Переслане))', body)
    end = quote.start() if quote else len(body)
    # Polish Gmail wraps the sender address onto a second line. Include its
    # dated attribution in the quoted history, rather than the signature suffix.
    # Require a dated weekday, time, email, attribution and a following line break.
    polish = re.compile(
        r'(?im)^(?:pn|pon|wt|śr|czw|pt|sob|nd|niedz|пн|вт|ср|чт|пт|сб|нд)\.?,?[^\S\r\n]+'
        r'\d{1,2}[^\S\r\n]+[^\W\d_]+\.?[^\S\r\n]+\d{4}(?:[^\S\r\n]*[rр]\.)?[^\S\r\n]+[oо][^\S\r\n]+\d{1,2}:\d{2}[^\S\r\n]+'
        r'[^\r\n]*(?:\r?\n[^\r\n]*){0,2}?(?:napisał(?:\(a\)|a)?|pisze|пише|написав|написала)[^\S\r\n]*:'
        r'[^\S\r\n]*(?:\r?\n[^\S\r\n]*)+')
    for attribution in polish.finditer(body):
        if re.search(r'[\w.+-]+@[\w.-]+\.[\w-]+', attribution.group()):
            end = min(end, attribution.start())
            break
    return end


def remove_client_plain(body, signature, removed_html_text=()):
    """Remove an exact token suffix verified against the removed HTML signature."""
    end = plain_current_end(body)
    current, history = body[:end], body[end:]
    target = signature['text'].strip()
    if target and current.rstrip().endswith(target):
        current = current.rstrip()[:-len(target)].rstrip() + '\n\n'
    else:
        tokens = plain_tokens(current)
        for html_text in removed_html_text:
            target_tokens = [m[0] for m in plain_tokens(html_text)]
            # A Google compliance footer can follow the verified HTML signature.
            # Remove only the unique exact signature token span; preserve the footer.
            if target_tokens:
                values = [m[0] for m in tokens]
                hits = [i for i in range(len(tokens)-len(target_tokens)+1)
                        if values[i:i+len(target_tokens)] == target_tokens]
                if len(hits) == 1:
                    i = hits[0]
                    stop = tokens[i+len(target_tokens)-1].end()
                    tail = current[stop:]
                    if re.match(r'\s*--[ \t]*\r?\nCONFIDENTIALITY NOTICE:', tail):
                        prefix = current[:tokens[i].start()]
                        prefix = re.sub(r'(?:\s|\[image:[^\]]*\])*\Z', '', prefix, flags=re.I)
                        current = prefix.rstrip() + '\n\n' + tail.lstrip('\r\n')
                        break
            if target_tokens and len(tokens) >= len(target_tokens) and [m[0] for m in tokens[-len(target_tokens):]] == target_tokens:
                start = tokens[-len(target_tokens)].start()
                # Include image-only lines immediately preceding the signature.
                prefix = current[:start]
                prefix = re.sub(r'(?:\s|\[image:[^\]]*\])*\Z', '', prefix, flags=re.I)
                current = prefix.rstrip() + '\n\n'
                break
        else:
            if removed_html_text:
                emails = re.findall(r'[\w.+-]+@zdrowapolskagroup\.pl', signature['text'], re.I)
                if any(email.lower() in current.lower() for email in emails):
                    raise UnsafeSignature('Cannot safely locate the plain signature')
    return current + history


def clean_plain_controls(body, expected):
    # Some clients render a zero-width link as just its text; others include URL.
    # Parse that representation only after a valid HTML choice was authenticated.
    body = re.sub(r'\A[\s\u200b]*', '', body)
    first = True
    pattern = re.compile(r'\A(?:<(' + re.escape(BASE) + r'(on|off))>|\[(' +
                         re.escape(BASE) + r'(on|off))\]|(' + re.escape(BASE) + r'(on|off))' +
                         r'(?=[\s\u200b]|\Z))[\s\u200b]*')
    while (match := pattern.match(body)):
        mode = match[2] or match[4] or match[6]
        if first and mode != expected:
            raise UnsafeSignature('Plain and HTML mobile choices disagree')
        first = False
        body = body[match.end():]
    if not first:
        end = plain_current_end(body)
        current, history = body[:end], body[end:]
        repeated = re.compile(r'<(' + re.escape(BASE) + r'(on|off))>|\[(' + re.escape(BASE) + r'(on|off))\]')
        def remove_repeated(match):
            if (match[2] or match[4]) != expected:
                raise UnsafeSignature('Plain and HTML mobile choices disagree')
            return ''
        body = repeated.sub(remove_repeated, current) + history
    if BASE in body[:plain_current_end(body)]:
        raise UnsafeSignature('Unrecognised plain-text mobile choice representation')
    return body


def body_parts(msg):
    if msg.get_content_disposition() == 'attachment' or msg.get_content_type() == 'message/rfc822':
        return
    if msg.is_multipart():
        for child in msg.iter_parts():
            yield from body_parts(child)
    elif msg.get_content_type() in ('text/plain', 'text/html'):
        yield msg


def consume_mobile(msg, replace_text_part, signature):
    """Return None/no choice, False/standard signature, True/opt out.

    Stage all modifications before mutating the message. Multipart alternatives
    must agree; attachments and attached messages never supply instructions.
    """
    parts = list(body_parts(msg))
    parsed = []
    modes = set()
    for part in parts:
        body = part.get_content()
        if not isinstance(body, str):
            continue
        mode = None
        if part.get_content_subtype() == 'html':
            body, mode = extract_choices(body)
            if mode:
                modes.add(mode)
        parsed.append((part, body))
    if not modes:
        return None
    if any(p.get_content_type() in ('multipart/signed', 'multipart/encrypted', 'application/pkcs7-mime') for p in msg.walk()):
        raise UnsafeSignature('Cannot modify cryptographically protected message')
    if len(modes) != 1:
        raise UnsafeSignature('Conflicting mobile signature choices')
    mode = modes.pop()
    staged = []
    removed_html_text = []
    if mode == 'off':
        parsed = [(part, remove_client_html(body, signature, removed_html_text)
                   if part.get_content_subtype() == 'html' else body)
                  for part, body in parsed]
    for part, body in parsed:
        subtype = part.get_content_subtype()
        if subtype == 'plain':
            body = clean_plain_controls(body, mode)
        if mode == 'off' and subtype == 'plain':
            body = remove_client_plain(body, signature, removed_html_text)
        staged.append((part, body, subtype))
    for part, body, subtype in staged:
        replace_text_part(part, body, subtype)
    return mode == 'off'
