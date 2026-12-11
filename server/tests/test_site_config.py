"""Site-specific exceptions now come from site_config; behaviour must be unchanged."""
import sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'opt' / 'zp-sendas'))
import site_config  # noqa: E402
import submission_filter as sf  # noqa: E402
import workspace_route_filter as wr  # noqa: E402

VG = ('<div dir="ltr">Tekst</div><div dir="ltr" class="gmail_signature">Best regards, Dmytro Hyk '
      'Vitagramma CEO e-mail: dg@vitagramma.com www.vitagramma.com</div>')


class SiteConfig(unittest.TestCase):
    def test_source_mailbox_html_signature_removed(self):
        body, removed = sf.remove_source_html_signature(VG, len(VG))
        self.assertTrue(removed)
        self.assertNotIn('vitagramma', body.lower())
        self.assertIn('Tekst', body)

    def test_company_signature_is_never_treated_as_source(self):
        html = VG.replace('Vitagramma CEO', 'Zdrowa Polska Vitagramma CEO')
        body, removed = sf.remove_source_html_signature(html, len(html))
        self.assertFalse(removed)

    def test_source_plain_signature_removed(self):
        text = ('Hej\nBest regards,\n\n*Dmytro Hyk*\nVitagramma\nCEO\nmob. +48 000\n'
                'e-mail: dg@vitagramma.com\nwww.vitagramma.com\n')
        self.assertEqual(sf.SOURCE_PLAIN_SIGNATURE.sub('', text), 'Hej\n')

    def test_route_constants(self):
        self.assertEqual(wr.PILOT, 'dhyk@zdrowapolskagroup.pl')
        self.assertEqual(set(site_config.CLINIC_GATEWAYS.values()), {'lublin_gateway', 'krynki_gateway'})
        self.assertEqual(site_config.GROUP_SENDER, 'administracja@zdrowapolskagroup.pl')


if __name__ == '__main__':
    unittest.main()
