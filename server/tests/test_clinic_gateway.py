"""One shared gateway serves every clinic with identical rules."""
import sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'opt' / 'zp-sendas'))
import clinic_gateway as cg  # noqa: E402
import clinic_access as ca  # noqa: E402

D = 'zdrowapolskagroup.pl'


def config(owner, name, mode='live'):
    return {'owner': owner, 'mode': mode, 'live_approved': True, 'dynamic_delegates': True,
            'display_name': 'Przychodnia ' + name, 'reports_enabled': True,
            'synthetic_recipients': ['test@example.com']}


def access(owner):
    return {'owner': owner, 'owner_id': 'id-owner', 'manager': 'kierownik@' + D,
            'actors': {'rejestracja@' + D: 'id-rej'}}


def message(owner, to='pacjent@example.com', cc='', subject='Wizyta', sender='rejestracja@' + D):
    lines = ['From: ' + owner, 'Sender: ' + sender, 'To: ' + to]
    if cc:
        lines.append('Cc: ' + cc)
    lines += ['Subject: ' + subject, 'Message-ID: <abc@mail.gmail.com>', 'X-Secret: x',
              'Content-Type: text/plain; charset=utf-8', '', 'Dzien dobry', '']
    return '\r\n'.join(lines).encode()


class ClinicGateway(unittest.TestCase):
    def setUp(self):
        self.clinics = [cg.clinic_for('lublin@' + D), cg.clinic_for('KRYNKI@' + D)]

    def test_known_clinics_only(self):
        self.assertEqual([c.name for c in self.clinics], ['Lublin', 'Krynki'])
        self.assertEqual(str(self.clinics[0].config), '/etc/zp-lublin-gateway.json')
        self.assertEqual(str(self.clinics[1].state), '/var/lib/zp-krynki-gateway')
        self.assertIsNone(cg.clinic_for('dhyk@' + D))
        self.assertIsNone(cg.clinic_for(None))

    def test_same_rules_for_every_clinic(self):
        for c in self.clinics:
            msg, record, _ = cg.prepare(c, message(c.owner), c.owner, ['pacjent@example.com'],
                                        config(c.owner, c.name), access(c.owner))
            self.assertEqual(str(msg['From']), 'Przychodnia %s <%s>' % (c.name, c.owner))
            self.assertIsNone(msg['Sender'])
            self.assertIsNone(msg['X-Secret'])
            self.assertEqual(record, {'owner': c.owner, 'actor': 'rejestracja@' + D,
                                      'message_id': '<abc@mail.gmail.com>', 'kind': 'delegate',
                                      'actor_id': 'id-rej'})

    def test_intentional_employee_recipient_allowed_everywhere(self):
        # Lublin now uses the stricter per-header check Krynki already had.
        for c in self.clinics:
            cg.prepare(c, message(c.owner, cc='lekarz@' + D), c.owner,
                       ['pacjent@example.com', 'lekarz@' + D], config(c.owner, c.name), access(c.owner))

    def test_employee_identity_in_other_header_rejected(self):
        for c in self.clinics:
            data = message(c.owner, subject='Pytanie od lekarz@' + D)
            with self.assertRaisesRegex(cg.Rejected, 'Employee identity'):
                cg.prepare(c, data, c.owner, ['pacjent@example.com'], config(c.owner, c.name), access(c.owner))

    def test_clinic_cannot_send_as_another_clinic(self):
        lublin, krynki = self.clinics
        with self.assertRaisesRegex(cg.Rejected, 'Outside Lublin mailbox'):
            cg.prepare(lublin, message(krynki.owner), krynki.owner, ['pacjent@example.com'],
                       config(lublin.owner, 'Lublin'), access(lublin.owner))
        with self.assertRaisesRegex(cg.Rejected, 'Krynki access proof invalid'):
            cg.prepare(krynki, message(krynki.owner), krynki.owner, ['pacjent@example.com'],
                       config(krynki.owner, 'Krynki'), access(lublin.owner))

    def test_unknown_delegate_rejected(self):
        c = self.clinics[0]
        with self.assertRaisesRegex(cg.Rejected, 'Unrecognized Lublin delegate'):
            cg.prepare(c, message(c.owner, sender='obcy@' + D), c.owner, ['pacjent@example.com'],
                       config(c.owner, c.name), access(c.owner))

    def test_report_subject_uses_clinic_name(self):
        for c in self.clinics:
            subject = c.name + ' — raport Gmail — 11-12-2026'
            data = message(c.owner, to='kierownik@' + D, subject=subject, sender=c.owner)
            _, record, _ = cg.prepare(c, data, c.owner, ['kierownik@' + D], config(c.owner, c.name), access(c.owner))
            self.assertEqual(record['kind'], 'report')

    def test_synthetic_mode_needs_clinic_prefix(self):
        for c in self.clinics:
            cfg = config(c.owner, c.name, mode='synthetic')
            cg.prepare(c, message(c.owner, to='test@example.com', subject='[PILOT] %s test' % c.name),
                       c.owner, ['test@example.com'], cfg, access(c.owner))
            with self.assertRaisesRegex(cg.Rejected, 'synthetic controls only'):
                cg.prepare(c, message(c.owner, to='test@example.com', subject='Wizyta'),
                           c.owner, ['test@example.com'], cfg, access(c.owner))


class ClinicAccess(unittest.TestCase):
    def test_slug_maps_to_one_mailbox(self):
        self.assertEqual(ca.owner_for('lublin'), 'lublin@' + D)
        self.assertEqual(ca.owner_for('krynki'), 'krynki@' + D)
        with self.assertRaises(ca.Unavailable):
            ca.owner_for('skoki')

    def test_prove(self):
        owner = 'krynki@' + D
        snap = {'accounts': {owner: 'o', 'k@' + D: 'k', 'r@' + D: 'r', 'lublin@' + D: 'l'},
                'clinics': {owner: ['k@' + D]}, 'clinic_accounts': ['lublin@' + D]}
        rows = [{'emailAddress': 'r@' + D, 'verificationStatus': 'accepted'},
                {'emailAddress': 'lublin@' + D, 'verificationStatus': 'accepted'}]
        self.assertEqual(ca.prove(owner, snap, rows),
                         {'owner': owner, 'owner_id': 'o', 'manager': 'k@' + D, 'actors': {'r@' + D: 'r'}})


if __name__ == '__main__':
    unittest.main()
