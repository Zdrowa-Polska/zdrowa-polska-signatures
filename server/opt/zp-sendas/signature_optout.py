"""An explicit first-line instruction, consumed only after sender validation."""
import re
import mobile_choice
from html.parser import HTMLParser

MARKER = '[bez-podpisu]'

class LeadingMarker(HTMLParser):
    def __init__(self, source):
        super().__init__(convert_charrefs=True)
        self.source = source
        self.offsets = [0]
        for line in source.splitlines(keepends=True):
            self.offsets.append(self.offsets[-1] + len(line))
        self.span = None
        self.done = False
        self.valid = False

    def handle_starttag(self, tag, attrs):
        if self.done:
            return
        attrs = dict(attrs)
        if tag in ('blockquote', 'script', 'style') or any(
                c in attrs.get('class', '').split()
                for c in ('gmail_quote', 'gmail_signature')):
            self.done = True
        elif self.span and tag in ('br', 'div', 'p'):
            self.valid = self.done = True
        elif tag in ('img', 'hr', 'input', 'video'):
            self.done = True

    def handle_endtag(self, tag):
        if not self.done and self.span and tag in ('div', 'p', 'body', 'html'):
            self.valid = self.done = True

    def handle_data(self, data):
        if self.done or not data.strip():
            return
        if self.span or data.strip() != MARKER:
            self.done = True
            return
        line, col = self.getpos()
        start = self.offsets[line - 1] + col
        end = self.source.find('<', start)
        segment = self.source[start:end if end >= 0 else len(self.source)]
        pos = segment.find(MARKER)
        if pos >= 0:
            self.span = (start + pos, start + pos + len(MARKER))

def strip_marker(body, subtype):
    if subtype == 'plain':
        match = re.match(r'\A[ \t\r\n]*\[bez-podpisu\][ \t]*(?:\r?\n|\Z)', body)
        return (body[match.end():], True) if match else (body, False)
    parser = LeadingMarker(body)
    parser.feed(body)
    parser.close()
    if parser.span and (parser.valid or not parser.done):
        start, end = parser.span
        return body[:start] + body[end:], True
    return body, False

def body_parts(msg):
    if msg.get_content_disposition() == 'attachment' or msg.get_content_type() == 'message/rfc822':
        return
    if msg.is_multipart():
        for child in msg.iter_parts():
            yield from body_parts(child)
    elif msg.get_content_type() in ('text/plain', 'text/html'):
        yield msg

def consume(msg, replace_text_part, signature=None):
    mobile = mobile_choice.consume_mobile(msg, replace_text_part, signature) if signature is not None else None
    changed = False
    for part in body_parts(msg):
        body = part.get_content()
        if isinstance(body, str):
            updated, found = strip_marker(body, part.get_content_subtype())
            if found:
                replace_text_part(part, updated, part.get_content_subtype())
                changed = True
    return mobile if mobile is not None else changed
