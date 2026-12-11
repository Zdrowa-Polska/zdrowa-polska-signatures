"""smtp_compat (aiosmtpd adapter) must behave like the removed stdlib smtpd."""
import os, socket, subprocess, sys, tempfile, time, unittest, smtplib
from pathlib import Path

CODE = Path(__file__).resolve().parents[1] / 'opt' / 'zp-sendas'
SERVER = r'''
import sys
sys.path.insert(0, sys.argv[1])
import smtp_compat
out = sys.argv[3]
class S(smtp_compat.SMTPServer):
    def process_message(self, peer, mailfrom, rcpttos, data, **kw):
        if mailfrom == 'reject@example.com':
            return '550 5.7.1 rejected'
        if mailfrom == 'boom@example.com':
            raise RuntimeError('boom')
        open(out, 'wb').write(mailfrom.encode() + b'|' + ','.join(rcpttos).encode() + b'|' + data)
S(('127.0.0.1', int(sys.argv[2])), None, data_size_limit=40_000_000)
smtp_compat.loop()
'''


def free_port():
    s = socket.socket(); s.bind(('127.0.0.1', 0)); p = s.getsockname()[1]; s.close(); return p


class SmtpCompat(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.mkdtemp()
        cls.out = os.path.join(cls.dir, 'msg')
        cls.port = free_port()
        cls.proc = subprocess.Popen([sys.executable, '-c', SERVER, str(CODE), str(cls.port), cls.out])
        for _ in range(50):
            try:
                socket.create_connection(('127.0.0.1', cls.port), 0.2).close(); break
            except OSError:
                time.sleep(0.1)

    @classmethod
    def tearDownClass(cls):
        cls.proc.terminate(); cls.proc.wait(10)

    def send(self, mailfrom, data):
        with smtplib.SMTP('127.0.0.1', self.port, timeout=30) as s:
            s.sendmail(mailfrom, ['a@zdrowapolskagroup.pl', 'b@example.com'], data)

    def test_roundtrip_bytes_long_lines_and_size(self):
        body = (b'X-Test: 1\r\n\r\n' + b'A' * 5000 + b'\r\n' + b'\xc5\xbc' * 10 + b'\r\n' + (b'B' * 76 + b'\r\n') * 40000)
        self.send('sender@zdrowapolskagroup.pl', body)
        got = open(self.out, 'rb').read()
        self.assertEqual(got, b'sender@zdrowapolskagroup.pl|a@zdrowapolskagroup.pl,b@example.com|' + body)

    def test_reply_code_is_passed_through(self):
        with self.assertRaises(smtplib.SMTPDataError) as cm:
            self.send('reject@example.com', b'Subject: x\r\n\r\nx\r\n')
        self.assertEqual(cm.exception.smtp_code, 550)

    def test_exception_becomes_temporary_failure(self):
        with self.assertRaises(smtplib.SMTPDataError) as cm:
            self.send('boom@example.com', b'Subject: x\r\n\r\nx\r\n')
        self.assertEqual(cm.exception.smtp_code, 451)

    def test_no_stdlib_smtpd(self):
        src = (CODE / 'submission_filter.py').read_text() + (CODE / 'dsn_notification.py').read_text()
        self.assertNotIn('import asyncore', src)
        self.assertNotIn('\nimport smtpd\n', src)


if __name__ == '__main__':
    unittest.main()
