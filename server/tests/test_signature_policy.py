"""Signature HTML from the public repository must stay within the allow-list."""
import sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'opt' / 'zp-sendas'))
import signature_policy as sp  # noqa: E402
import profile_sync  # noqa: E402

GOOD = ('<table cellpadding="0" cellspacing="0" border="0" style="font-family:Arial"><tr><td valign="top" style="padding:0">'
        '<img src="https://zdrowa-polska.github.io/zdrowa-polska-signatures/assets/logo.png" width="120" alt="Zdrowa Polska" style="display:block">'
        '</td><td colspan="2"><div style="color:#333">Jan Kowalski</div>'
        '<a href="mailto:jan@zdrowapolskagroup.pl" style="color:#0a66c2">jan@zdrowapolskagroup.pl</a> '
        '<a href="tel:+48600000000">+48 600 000 000</a> <a href="https://zdrowapolskagroup.pl/">www</a> '
        '<a href="https://www.linkedin.com/in/x/"><img src="https://zdrowa-polska.github.io/zdrowa-polska-signatures/assets/in.png"></a>'
        '</td></tr></table>')


class Policy(unittest.TestCase):
    def test_current_style_signature_passes(self):
        sp.check(GOOD)

    def test_rejects_dangerous_content(self):
        bad = ['<script>alert(1)</script>', '<img src="https://zdrowa-polska.github.io/a.png" onerror="x()">',
               '<a href="javascript:alert(1)">x</a>', '<a href="https://evil.example/login">x</a>',
               '<img src="https://tracker.example/p.gif">', '<div style="background:url(https://t.example/x)">x</div>',
               '<iframe src="https://zdrowapolskagroup.pl/"></iframe>', '<a href="http://zdrowapolskagroup.pl/">x</a>',
               '<form action="https://zdrowapolskagroup.pl/"><input name="p"></form>', '<!-- hidden -->']
        for html in bad:
            with self.assertRaises(sp.UnsafeSignatureHTML, msg=html):
                sp.check(GOOD + html)

    def test_profile_sync_rejects_whole_snapshot(self):
        profile = {'id': 'a' * 64, 'active': True, 'enabled': True, 'email': 'jan@zdrowapolskagroup.pl',
                   'html': GOOD + '<img src="https://tracker.example/p.gif">', 'text': 'Jan'}
        source = {'version': 1, 'complete': True, 'domain': 'zdrowapolskagroup.pl', 'profiles': [profile]}
        with self.assertRaises(ValueError):
            profile_sync.compile_snapshot(source, {}, {})
        profile['html'] = GOOD
        snap, state, logins = profile_sync.compile_snapshot(source, {}, {})
        self.assertIn('jan@zdrowapolskagroup.pl', snap['signatures'])


if __name__ == '__main__':
    unittest.main()
