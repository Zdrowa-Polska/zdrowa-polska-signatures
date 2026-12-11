"""Remove the sender's own client signature placed AFTER the quoted history.

Gmail puts the signature below the quote when "insert signature before quoted
text" is off. The gateway is the only signature source, so such a block must go.
Only unquoted blocks containing one of the sender's addresses are removed.
Anything ambiguous is left untouched; this module never raises.
"""
import re
import mobile_choice as mobile

EMAIL = re.compile(r'[\w.+-]+@zdrowapolskagroup\.pl', re.I)
HTML_PREFIX = re.compile(
    r'(?:<div>\s*<br\s+clear="all"\s*/?>\s*</div>\s*)?(?:<div>\s*<br\s*/?>\s*</div>\s*)?'
    r'<span class="gmail_signature_prefix">\s*--\s*</span>\s*(?:<br\s*/?>\s*)?\Z', re.I)


class _TrailingSpans(mobile.SignatureSpans):
    def handle_endtag(self, tag):
        if tag in mobile.VOID:
            return
        if not self.stack or self.stack[-1][0] != tag:
            if any(x[2] for x in self.stack):
                raise mobile.UnsafeSignature('Malformed signature markup')
            return
        _, start, signature, protected = self.stack.pop()
        if signature and not protected and start >= self.current_end:
            self.spans.append((start, self.source.find('>', self.source_position()) + 1))


def remove_html(body, recognition, removed):
    parser = _TrailingSpans(body)
    try:
        parser.feed(body)
        parser.close()
    except mobile.UnsafeSignature:
        return body
    emails = {e.lower() for e in EMAIL.findall(recognition.get('text', ''))}
    if not emails:
        return body
    spans = [(a, b) for a, b in parser.spans
             if not any(c <= a and b <= d and (a, b) != (c, d) for c, d in parser.spans)]
    for a, b in sorted(spans, reverse=True):
        fragment = body[a:b]
        text = mobile.visible_text(fragment).strip()
        if text and not any(e in fragment.lower() for e in emails):
            continue
        if text:
            removed.append(mobile.visible_text(fragment))
        body = HTML_PREFIX.sub('', body[:a]) + body[b:]
    return body


def remove_plain(body, removed):
    end = mobile.plain_current_end(body)
    newline = '\r\n' if '\r\n' in body else '\n'
    for html_text in removed:
        tokens = mobile.plain_tokens(body)
        target = [m[0] for m in mobile.plain_tokens(html_text)]
        if not target or len(tokens) < len(target):
            continue
        if [m[0] for m in tokens[-len(target):]] != target:
            continue
        start = tokens[-len(target)].start()
        if start < end:
            continue
        prefix = re.sub(r'(?:\s|\[image:[^\]]*\])*\Z', '', body[:start], flags=re.I)
        prefix = re.sub(r'\r?\n--\Z', '', prefix)
        body = prefix.rstrip() + newline
    return body
