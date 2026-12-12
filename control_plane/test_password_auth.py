import re
import secrets
import unittest
from contextlib import closing
from unittest.mock import patch
from control_plane import registry, portal_auth, password_auth, test_registry


class PasswordAccountsTest(unittest.TestCase):
    http = test_registry.RegistryPairingTest.http

    def setUp(self):
        test_registry.RegistryPairingTest.setUp(self)
        with patch.object(registry, 'ThreadingHTTPServer') as server:
            registry.serve(self.db, '127.0.0.1', 0, google_signin=portal_auth.GoogleSignIn('id', 'secret', 'https://registry.example'))
            self.handler = server.call_args.args[1]
        self.password = secrets.token_urlsafe(24)

    def submit(self, route='/portal/signup', **changes):
        _, headers, body = self.http('GET', '/portal')
        nonce = re.search(rb'name="nonce" value="([^"]+)"', body).group(1).decode()
        return self.http('POST', route, form={'nonce': nonce, 'username': 'Test.Parent', 'password': self.password, **changes}, cookie=password_auth.COOKIE + '=' + nonce)

    def test_signup_login_logout_and_isolation(self):
        status, headers, _ = self.submit(code='ABCDEF12')
        self.assertEqual(status, 303)
        self.assertIn(b'Location: /portal#code=ABCDEF12', headers)
        session = re.search(rb'Set-Cookie: __Host-vibedash-session=([^;]+)', headers).group(1).decode()
        cookie = portal_auth.SESSION_COOKIE + '=' + session
        self.assertEqual(self.http('GET', '/portal', cookie=cookie)[0], 200)
        with closing(registry.connect(self.db)) as db:
            row = db.execute('SELECT username,subject,salt,digest FROM password_accounts').fetchone()
            self.assertEqual(row[0], 'test.parent')
            self.assertTrue(row[1].startswith('wonderframed:local:'))
            self.assertNotIn(self.password, row)
            self.assertEqual(db.execute('SELECT COUNT(*) FROM device_owners WHERE subject=?', (row[1],)).fetchone()[0], 0)
        self.assertEqual(self.submit()[0], 400)
        self.assertEqual(self.submit('/portal/password-login', password='wrong')[0], 401)
        self.assertEqual(self.submit('/portal/password-login', username='TEST.PARENT')[0], 303)
        self.assertEqual(self.http('POST', '/portal/logout', form={'csrf': registry.token_hash('csrf:' + session)}, cookie=cookie)[0], 303)
        self.assertIn(b'Continue with Google', self.http('GET', '/portal', cookie=cookie)[2])

    def test_validation_csrf_redirect_and_throttling(self):
        self.assertEqual(self.http('POST', '/portal/signup', form={'username': 'parent', 'password': self.password})[0], 400)
        self.assertEqual(self.submit(password='short')[0], 400)
        self.assertEqual(self.submit(oauth_return='https://evil.example')[0], 400)
        _, _, body = self.http('GET', '/portal')
        nonce = re.search(rb'name="nonce" value="([^"]+)"', body).group(1).decode()
        self.assertEqual(self.http('POST', '/portal/signup', form={'nonce': nonce, 'username': 'parent', 'password': self.password}, cookie=password_auth.COOKIE+'='+nonce, extra='Origin: https://evil.example\r\n')[0], 400)
        for _ in range(9):
            self.assertEqual(self.submit('/portal/password-login', password='wrong')[0], 401)
        self.assertEqual(self.submit('/portal/password-login')[0], 429)

    def test_invitation_and_password_unicode(self):
        invite = secrets.token_urlsafe(32)
        self.password = 'a long password with spaces 🔐'
        status, headers, _ = self.submit(invite=invite)
        self.assertEqual(status, 303)
        self.assertIn(('/portal/join#invite='+invite).encode(), headers)
        self.assertEqual(self.submit('/portal/password-login')[0], 303)
