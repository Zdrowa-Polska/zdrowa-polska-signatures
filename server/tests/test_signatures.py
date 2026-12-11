"""Regression tests for employee signatures (no network, no mail is sent).

Covers the 2026-12-11 fix: Gmail's own signature placed AFTER the quote must be
removed so the gateway signature appears exactly once.
"""
import sys, unittest
from pathlib import Path
from email.message import EmailMessage
from email.parser import BytesParser
from email import policy

CODE = Path(__file__).resolve().parents[1] / 'opt' / 'zp-sendas'
sys.path.insert(0, str(CODE))
import submission_filter as sf  # noqa: E402

ME = 'test.user@zdrowapolskagroup.pl'
TITLE = 'Tester role ZP'
HTML = ('<table cellpadding="0" cellspacing="0" border="0"><tr><td>Test User</td></tr>'
        '<tr><td>' + TITLE + '</td></tr><tr><td>Email: ' + ME + '</td></tr><tr><td>www.zdrowapolskagroup.pl</td></tr></table>')
TEXT = 'Test User\n' + TITLE + '\nEmail: ' + ME + '\nwww.zdrowapolskagroup.pl\n'
SIG = {'html': HTML, 'text': TEXT, '_known_signatures': [{'html': HTML, 'text': TEXT}],
       '_recognition_emails': [ME]}
GSIG_HTML = '<span class="gmail_signature_prefix">-- </span><br><div dir="ltr" class="gmail_signature">' + HTML + '</div>'
GSIG_PLAIN = '-- \r\nTest User\r\n' + TITLE + '\r\nEmail: ' + ME + '\r\nwww.zdrowapolskagroup.pl\r\n'
BODY_HTML = '<div dir="ltr">Dzień dobry,<div>tekst testowy.</div><div>Pozdrawiam</div></div>'
BODY_PLAIN = 'Dzień dobry,\r\ntekst testowy.\r\nPozdrawiam\r\n'
Q_HTML = ('<div class="gmail_quote gmail_quote_container"><div dir="ltr" class="gmail_attr">śr., 9 gru 2026 o 13:41 '
          'Ktoś &lt;<a href="mailto:x@zdrowapolskagroup.pl">x@zdrowapolskagroup.pl</a>&gt; napisał(a):<br></div>'
          '<blockquote class="gmail_quote"><div dir="ltr">Stara wiadomość</div><br><span class="gmail_signature_prefix">-- </span><br>'
          '<div dir="ltr" class="gmail_signature">OLDSIG ' + ME + '</div></blockquote></div>')
Q_PLAIN = ('\r\nśr., 9 gru 2026 o 13:41 Ktoś <x@zdrowapolskagroup.pl>\r\nnapisał(a):\r\n\r\n'
           '> Stara wiadomość\r\n>\r\n> --\r\n> OLDSIG ' + ME + '\r\n>\r\n')
EXT = ['someone@example.com', 'x@zdrowapolskagroup.pl']
INT = ['x@zdrowapolskagroup.pl']


def build(kind, start=''):
    h, p = {
        'after_quote': (BODY_HTML + Q_HTML + '<div><br clear="all"></div><div><br></div>' + GSIG_HTML,
                        BODY_PLAIN + Q_PLAIN + '\r\n\r\n\r\n' + GSIG_PLAIN),
        'before_quote': (BODY_HTML + '<br>' + GSIG_HTML + '<br>' + Q_HTML, BODY_PLAIN + '\r\n' + GSIG_PLAIN + Q_PLAIN),
        'no_client_sig': (BODY_HTML + Q_HTML, BODY_PLAIN + Q_PLAIN),
        'new_with_sig': (BODY_HTML + '<br>' + GSIG_HTML, BODY_PLAIN + '\r\n' + GSIG_PLAIN),
    }[kind]
    if start:
        h, p = '<div dir="ltr">' + start + '</div>' + h, start + '\r\n' + p
    m = EmailMessage()
    m['From'] = 'Test User <' + ME + '>'
    m['Subject'] = 'Test ' + kind
    m.set_content(p)
    m.add_alternative(h, subtype='html')
    return m


class SignatureCases(unittest.TestCase):
    def run_case(self, kind, rcpts, start='', attach=None):
        m = build(kind, start)
        if attach:
            m.add_attachment(attach, maintype='application', subtype='octet-stream', filename='zażółć.bin')
        m['To'] = ', '.join(rcpts)
        out = []
        orig = (sf.load_signatures, sf.reinject)
        sf.load_signatures = lambda: {ME: dict(SIG)}
        sf.reinject = lambda mf, rc, payload: out.append(payload)
        try:
            res = sf.SubmissionSignatureServer.handle_parsed_message(
                None, ME, rcpts, BytesParser(policy=policy.SMTP).parsebytes(m.as_bytes(policy=policy.SMTP)))
        finally:
            sf.load_signatures, sf.reinject = orig
        self.assertIsNone(res, res)
        o = BytesParser(policy=policy.default).parsebytes(out[0])
        return o, o.get_body(('html',)).get_content(), o.get_body(('plain',)).get_content()

    def check(self, h, p, sigs):
        self.assertEqual(h.count(TITLE), sigs, h)
        self.assertEqual(p.count(TITLE), sigs, p)
        self.assertIn('OLDSIG', h) if 'Stara' in h else None
        self.assertIn('Pozdrawiam', h)
        self.assertIn('Pozdrawiam', p)

    def test_reply_gmail_signature_after_quote(self):
        o, h, p = self.run_case('after_quote', EXT); self.check(h, p, 1)
        self.assertLess(h.index(TITLE), h.index('gmail_quote'))
        self.assertIn('OLDSIG', p)

    def test_decision_is_logged(self):
        import io, contextlib
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self.run_case('after_quote', EXT)
            self.run_case('after_quote', INT)
            self.run_case('after_quote', EXT, '[bez-podpisu]')
        log = buf.getvalue()
        self.assertIn('DECISION action=signed from=' + ME + ' rcpt_internal=1 rcpt_external=1', log)
        self.assertIn('DECISION action=internal:no-signature', log)
        self.assertIn('DECISION action=optout', log)

    def test_plain_signature_above_polish_quote(self):
        o, h, p = self.run_case('no_client_sig', EXT)
        self.assertLess(p.index(TITLE), p.index('napisał(a):'))

    def test_reply_gmail_signature_before_quote(self):
        o, h, p = self.run_case('before_quote', EXT); self.check(h, p, 1)

    def test_reply_without_client_signature(self):
        o, h, p = self.run_case('no_client_sig', EXT); self.check(h, p, 1)

    def test_new_message(self):
        o, h, p = self.run_case('new_with_sig', EXT); self.check(h, p, 1)

    def test_internal_only_has_no_signature(self):
        o, h, p = self.run_case('after_quote', INT); self.check(h, p, 0)

    def test_manual_optout(self):
        o, h, p = self.run_case('after_quote', EXT, '[bez-podpisu]'); self.check(h, p, 0)
        self.assertNotIn('[bez-podpisu]', h + p)

    def test_attachment_preserved(self):
        data = bytes(range(256)) * 4096
        o, h, p = self.run_case('new_with_sig', EXT, attach=data); self.check(h, p, 1)
        att = [a for a in o.iter_attachments()]
        self.assertEqual(len(att), 1)
        self.assertEqual(att[0].get_content(), data)


if __name__ == '__main__':
    unittest.main()
