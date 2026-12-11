"""Allow-list for signature HTML published through the public GitHub repository.

The gateway inserts this HTML into every external e-mail of the company, and the
source file is public on GitHub. A compromised token or a bad commit must not be
able to inject scripts, tracking pixels or foreign links into company mail, so
profile_sync rejects the WHOLE snapshot (and keeps the last good one) when any
signature contains something outside this list. Extend the lists deliberately.
"""
import re
from html.parser import HTMLParser
from urllib.parse import urlparse

TAGS = {'a', 'b', 'br', 'div', 'em', 'font', 'hr', 'i', 'img', 'p', 'small', 'span',
        'strong', 'table', 'tbody', 'td', 'th', 'thead', 'tr', 'u'}
ATTRS = {'align', 'alt', 'border', 'cellpadding', 'cellspacing', 'class', 'color', 'colspan',
         'dir', 'face', 'height', 'href', 'rel', 'rowspan', 'size', 'src', 'style', 'target',
         'title', 'valign', 'width'}
LINK_HOSTS = {'zdrowapolskagroup.pl', 'www.zdrowapolskagroup.pl', 'zdrowa-polska.github.io',
              'linkedin.com', 'www.linkedin.com', 'facebook.com', 'www.facebook.com',
              'youtube.com', 'www.youtube.com'}
IMAGE_HOSTS = {'zdrowa-polska.github.io'}
BAD_STYLE = re.compile(r'url\s*\(|expression\s*\(|javascript:|@import|behavior\s*:|-moz-binding', re.I)


class UnsafeSignatureHTML(ValueError):
    pass


class _Check(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.problems = []

    def handle_starttag(self, tag, attrs):
        self._tag(tag, attrs)

    def handle_startendtag(self, tag, attrs):
        self._tag(tag, attrs)

    def _tag(self, tag, attrs):
        if tag not in TAGS:
            self.problems.append('tag <%s>' % tag)
        for name, value in attrs:
            value = (value or '').strip()
            if name.startswith('on') or name not in ATTRS:
                self.problems.append('attribute %s on <%s>' % (name, tag))
            elif name == 'style' and BAD_STYLE.search(value):
                self.problems.append('style on <%s>' % tag)
            elif name == 'href' and value:
                u = urlparse(value)
                if u.scheme in ('mailto', 'tel'):
                    continue
                if u.scheme != 'https' or u.netloc.lower() not in LINK_HOSTS:
                    self.problems.append('link to %s' % (u.netloc or u.scheme or value[:40]))
            elif name == 'src':
                u = urlparse(value)
                if tag != 'img' or u.scheme != 'https' or u.netloc.lower() not in IMAGE_HOSTS:
                    self.problems.append('image from %s' % (u.netloc or value[:40]))

    def handle_comment(self, data):
        self.problems.append('HTML comment')

    def handle_decl(self, decl):
        self.problems.append('declaration')

    def handle_pi(self, data):
        self.problems.append('processing instruction')


def check(html, owner=''):
    """Raise UnsafeSignatureHTML if html contains anything outside the allow-list."""
    parser = _Check()
    parser.feed(html)
    parser.close()
    if parser.problems:
        raise UnsafeSignatureHTML('Unsafe signature HTML for %s: %s'
                                  % (owner or 'profile', ', '.join(sorted(set(parser.problems)))[:300]))
