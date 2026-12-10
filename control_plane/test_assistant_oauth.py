import base64
import hashlib
import json
import os
from contextlib import closing
from unittest.mock import patch
import secrets
import time
import unittest
from urllib.parse import parse_qs, urlencode, urlsplit

from control_plane import assistant_oauth as oauth, portal_auth, registry
from control_plane import test_registry



class AssistantOAuthTest(unittest.TestCase):
    setUp = test_registry.RegistryPairingTest.setUp
    http = test_registry.RegistryPairingTest.http
    request = test_registry.RegistryPairingTest.request

    def setUp(self):
        test_registry.RegistryPairingTest.setUp(self)
        self.addCleanup(patch.stopall)
        patch.dict(os.environ, {'WONDERFRAMED_OAUTH_CLIENTS': json.dumps({'muse-test': {
            'name': 'Muse test connector', 'redirect_uris': ['https://connector.example/callback']}})}).start()
        with patch.object(registry, 'ThreadingHTTPServer') as server:
            registry.serve(self.db, '127.0.0.1', 0, google_signin=portal_auth.GoogleSignIn('id', 'secret', 'https://registry.example'))
            self.handler = server.call_args.args[1]
        session = secrets.token_urlsafe(32)
        self.cookie = f'{portal_auth.SESSION_COOKIE}={session}'
        self.csrf = registry.token_hash('csrf:' + session)
        with closing(registry.connect(self.db)) as db, db:
            db.execute('INSERT INTO devices VALUES (?,?,?)', ('tablet', registry.token_hash('device'), 'https://example.com/old'))
            db.execute('INSERT INTO device_owners VALUES (?,?,?)', ('tablet', 'owner', 'Kitchen'))
            db.execute('INSERT INTO portal_sessions VALUES (?,?,?)', (registry.token_hash(session), 'owner', int(time.time()) + 3600))
        self.verifier = secrets.token_urlsafe(32)
        self.params = {'client_id': 'muse-test', 'redirect_uri': 'https://connector.example/callback',
            'response_type': 'code', 'scope': oauth.SCOPE, 'state': secrets.token_urlsafe(32),
            'code_challenge_method': 'S256', 'code_challenge': base64.urlsafe_b64encode(hashlib.sha256(self.verifier.encode()).digest()).decode().rstrip('=')}

    def approve(self, **changes):
        return self.http('POST', '/oauth/authorize', form={**self.params, 'csrf': self.csrf,
            'device': 'tablet', 'decision': 'approve', **changes}, cookie=self.cookie)

    def code(self):
        status, headers, _ = self.approve()
        self.assertEqual(status, 303)
        location = next(line.split(b': ', 1)[1].decode() for line in headers.split(b'\r\n') if line.startswith(b'Location:'))
        query = parse_qs(urlsplit(location).query)
        self.assertEqual(query['state'], [self.params['state']])
        self.assertEqual(query['iss'], ['https://registry.example'])
        return query['code'][0]

    def token(self, code, **changes):
        status, headers, body = self.http('POST', '/oauth/token', form={'grant_type': 'authorization_code',
            'client_id': 'muse-test', 'redirect_uri': self.params['redirect_uri'], 'code': code,
            'code_verifier': self.verifier, **changes})
        self.assertIn(b'Cache-Control: no-store', headers)
        return status, json.loads(body)

    def test_owner_consent_pkce_exchange_and_single_use(self):
        status, headers, body = self.http('GET', '/oauth/authorize?' + urlencode(self.params), cookie=self.cookie)
        self.assertEqual(status, 200)
        self.assertIn(b"form-action 'self' https://connector.example;", headers)
        self.assertNotIn(b'form-action *', headers)
        _, ordinary_headers, _ = self.http('GET', '/portal', cookie=self.cookie)
        self.assertNotIn(b'https://connector.example', ordinary_headers)
        self.assertIn(b'Allow tablet access', body)
        self.assertIn(b'full tablet access', body)
        code = self.code()
        status, payload = self.token(code)
        self.assertEqual(status, 200)
        token = payload['access_token']
        self.assertEqual(self.request('GET', '/v1/agent/device', token)[1]['device_name'], 'Kitchen')
        self.assertEqual(self.token(code)[0], 400)
        with closing(registry.connect(self.db)) as db:
            self.assertEqual(db.execute('SELECT subject FROM agent_memberships WHERE token_hash=?', (registry.token_hash(token),)).fetchone(), ('owner',))
            self.assertEqual(db.execute('SELECT url FROM devices').fetchone()[0], 'https://example.com/old')

    def test_rejects_callback_pkce_csrf_and_other_tablet(self):
        for changes, expected in [({'redirect_uri': 'https://evil.example'}, 400),
                ({'code_challenge_method': 'plain'}, 400), ({'scope': 'everything'}, 400),
                ({'csrf': 'wrong'}, 403), ({'device': 'someone-elses-tablet'}, 403)]:
            self.assertEqual(self.approve(**changes)[0], expected)
        code = self.code()
        self.assertEqual(self.token(code, code_verifier=secrets.token_urlsafe(32))[0], 400)
        self.assertEqual(self.token(code, redirect_uri='https://evil.example')[0], 400)
        self.assertEqual(self.token(code, client_id='unknown')[0], 400)
        self.assertEqual(self.token(code)[0], 200)

    def test_expired_code_and_removed_owner_cannot_exchange(self):
        code = self.code()
        with closing(registry.connect(self.db)) as db, db:
            db.execute('UPDATE assistant_oauth_codes SET expires_at=0')
        self.assertEqual(self.token(code)[0], 400)
        code = self.code()
        with closing(registry.connect(self.db)) as db, db:
            db.execute('DELETE FROM device_owners')
        self.assertEqual(self.token(code)[0], 400)

    def test_cancel_and_unauthenticated_cannot_issue(self):
        self.assertEqual(self.http('POST', '/oauth/authorize', form={**self.params, 'decision': 'approve', 'device': 'tablet', 'csrf': self.csrf})[0], 303)
        status, headers, _ = self.approve(decision='deny')
        self.assertEqual(status, 303)
        self.assertIn(b'error=access_denied', headers)
        with closing(registry.connect(self.db)) as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM assistant_oauth_codes').fetchone()[0], 0)

    def test_token_expiration_and_revocation_preserve_pairing(self):
        token = self.token(self.code())[1]['access_token']
        with closing(registry.connect(self.db)) as db, db:
            db.execute('UPDATE assistant_oauth_tokens SET expires_at=0')
        self.assertEqual(self.request('GET', '/v1/agent/device', token)[0], 401)
        token = self.token(self.code())[1]['access_token']
        with closing(registry.connect(self.db)) as db, db:
            registry.revoke_agent_credentials(db, 'tablet')
        self.assertEqual(self.request('GET', '/v1/agent/device', token)[0], 401)
        with closing(registry.connect(self.db)) as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM devices').fetchone()[0], 1)

    def test_google_signin_returns_to_consent_without_granting_access(self):
        destination = '/oauth/authorize?' + urlencode(self.params)
        status, _, page = self.http('GET', destination)
        self.assertEqual(status, 200)
        self.assertIn(b'name="oauth_return"', page)
        status, headers, _ = self.http('POST', '/portal/login', form={'oauth_return': destination})
        self.assertEqual(status, 303)
        import re
        match = re.search(rb'Set-Cookie: (__Host-vibedash-signin=([A-Za-z0-9_-]+));', headers)
        callback = '/portal/callback?' + urlencode({'state': match.group(2).decode(), 'code': 'google-code'})
        with patch.object(portal_auth.GoogleSignIn, 'subject_for_code', return_value='owner'):
            status, headers, _ = self.http('GET', callback, cookie=match.group(1).decode())
        self.assertEqual(status, 303)
        self.assertIn(('Location: ' + destination).encode(), headers)
        with closing(registry.connect(self.db)) as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM agent_credentials').fetchone()[0], 0)
        self.assertEqual(self.http('POST', '/portal/login', form={'oauth_return': '/oauth/authorize?client_id=evil'})[0], 400)

    def test_revocation_cancels_pending_codes(self):
        code = self.code()
        with closing(registry.connect(self.db)) as db, db:
            registry.revoke_agent_credentials(db, 'tablet')
        self.assertEqual(self.token(code)[0], 400)

    def test_discovery_and_connection_prompt_are_scoped(self):
        status, _, body = self.http('GET', '/.well-known/oauth-authorization-server')
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)['code_challenge_methods_supported'], ['S256'])
        status, _, _ = self.http('POST', '/portal/assistant', form={'csrf': self.csrf, 'device': 'tablet', 'provider': 'muse'}, cookie=self.cookie)
        self.assertEqual(status, 303)
        with closing(registry.connect(self.db)) as db:
            identifier = db.execute('SELECT id FROM assistant_connections').fetchone()[0]
        _, _, body = self.http('GET', '/portal/assistant/' + identifier, cookie=self.cookie)
        self.assertIn(b'assistant-auth.md', body)
        prompt = body.split(b'id="setup-message"', 1)[1].split(b'</textarea>', 1)[0]
        self.assertNotIn(b'PIN', prompt)
        self.assertNotIn(b'candidate upload', prompt)


if __name__ == '__main__':
    unittest.main()
