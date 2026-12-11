"""Workspace route proof header: single key (as today) and two keys during rotation."""
import sys, unittest
from pathlib import Path
from email.message import EmailMessage
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'opt' / 'zp-sendas'))
import workspace_route_filter as wr  # noqa: E402

OLD, NEW = 'o' * 64, 'n' * 64
ME = 'test.user@zdrowapolskagroup.pl'


def msg(key):
    m = EmailMessage(); m['From'] = ME
    if key is not None:
        m[wr.ROUTE_HEADER] = key
    return m


class RouteKeys(unittest.TestCase):
    def test_single_key_string(self):
        self.assertTrue(wr.authenticate_route(msg(OLD), ME, OLD, {ME}))
        self.assertFalse(wr.authenticate_route(msg(NEW), ME, OLD, {ME}))

    def test_rotation_accepts_both(self):
        for key in (OLD, NEW):
            m = msg(key)
            self.assertTrue(wr.authenticate_route(m, ME, [OLD, NEW], {ME}))
            self.assertIsNone(m.get(wr.ROUTE_HEADER), 'proof header must be removed')

    def test_rejections(self):
        self.assertFalse(wr.authenticate_route(msg(None), ME, [OLD], {ME}))
        self.assertFalse(wr.authenticate_route(msg('x' * 64), ME, [OLD, NEW], {ME}))
        self.assertFalse(wr.authenticate_route(msg(OLD), 'other@zdrowapolskagroup.pl', [OLD], {ME}))
        self.assertFalse(wr.authenticate_route(msg('short'), ME, ['short'], {ME}))


if __name__ == '__main__':
    unittest.main()
