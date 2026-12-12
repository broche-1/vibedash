"""Claude wire-format contract tests; these do not simulate a real Duet account."""
from contextlib import closing
from io import BytesIO
import json
import re
import secrets
import unittest
from unittest.mock import patch
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode

from control_plane import assistant_oauth as oauth, portal_auth, registry
from control_plane import test_assistant_oauth, test_mcp


def metadata(**changes):
    return json.dumps({
        'client_id': oauth.CLAUDE_CLIENT, 'client_name': 'Claude',
        'client_uri': 'https://claude.ai',
        'redirect_uris': [oauth.CLAUDE_CALLBACK],
        'grant_types': ['authorization_code', 'refresh_token', 'urn:ietf:params:oauth:grant-type:jwt-bearer'],
        'response_types': ['code'], 'token_endpoint_auth_method': 'none', **changes,
    }).encode()


class ClaudeConnectionTest(unittest.TestCase):
    http = test_mcp.MCPTest.http
    request = test_mcp.MCPTest.request
    approve = test_mcp.MCPTest.approve
    code = test_mcp.MCPTest.code
    token = test_mcp.MCPTest.token
    connect_mcp = test_mcp.MCPTest.connect_mcp
    rpc = test_mcp.MCPTest.rpc

    def setUp(self):
        test_assistant_oauth.AssistantOAuthTest.setUp(self)
        self.addCleanup(setattr, oauth, '_metadata_cache', None)
        oauth._metadata_cache = None
        self.fetch = patch.object(portal_auth.google_http, 'open',
            side_effect=lambda *args, **kwargs: BytesIO(metadata())).start()
        self.params.update(client_id=oauth.CLAUDE_CLIENT, redirect_uri=oauth.CLAUDE_CALLBACK,
            resource='https://registry.example/mcp')

    def test_discovery_consent_and_read_match_hosted_claude_contract(self):
        _, _, raw = self.http('GET', '/.well-known/oauth-authorization-server')
        discovery = json.loads(raw)
        self.assertTrue(discovery['client_id_metadata_document_supported'])
        self.assertEqual(discovery['token_endpoint_auth_methods_supported'], ['none'])
        self.assertNotIn('offline_access', discovery['scopes_supported'])
        self.assertNotIn('refresh_token', discovery['grant_types_supported'])
        _, _, raw = self.http('GET', '/.well-known/oauth-protected-resource/mcp')
        self.assertEqual(json.loads(raw)['resource'], self.params['resource'])
        status, headers, body = self.http('GET', '/oauth/authorize?' + urlencode(self.params), cookie=self.cookie)
        self.assertEqual(status, 200)
        self.assertIn(b'Connect Claude', body)
        self.assertIn(b'claude.ai</strong>', body)
        self.assertIn(b'full tablet access', body)
        self.assertIn(b"form-action 'self' https://claude.ai;", headers)
        _, ordinary_headers, _ = self.http('GET', '/portal', cookie=self.cookie)
        self.assertNotIn(b"form-action 'self' https://claude.ai", ordinary_headers)
        token = self.connect_mcp()
        for version in ('2025-03-26', '2025-06-18', '2025-11-25'):
            status, _, result = self.rpc(token, 'initialize', {'protocolVersion': version})
            self.assertEqual(status, 200)
            self.assertEqual(result['result']['protocolVersion'], version)
        _, _, result = self.rpc(token, 'tools/call', {'name': 'get_tablet'})
        self.assertEqual(result['result']['structuredContent']['device_name'], 'Kitchen')
        self.assertNotIn(token, json.dumps(result))
        self.assertEqual(self.fetch.call_count, 1)
        self.assertEqual(self.fetch.call_args.args[0].full_url, oauth.CLAUDE_CLIENT)
        self.assertEqual(self.fetch.call_args.kwargs['timeout'], 5)
        self.assertIn('Wonderframed/', self.fetch.call_args.args[0].get_header('User-agent'))
        with closing(registry.connect(self.db)) as db:
            self.assertEqual(db.execute('SELECT url FROM devices').fetchone()[0], 'https://example.com/old')

    def test_callback_resource_pkce_replay_and_owner_boundaries(self):
        for changes in ({'redirect_uri': 'https://evil.example/callback'},
                {'redirect_uri': oauth.CLAUDE_CALLBACK + '/extra'},
                {'client_id': 'https://claude.ai/oauth/claude-code-client-metadata'},
                {'resource': ''}, {'resource': 'https://evil.example/mcp'},
                {'code_challenge_method': 'plain'}):
            self.assertEqual(self.approve(**changes)[0], 400)
        self.assertEqual(self.approve(device='other-tablet')[0], 403)
        self.assertEqual(self.approve(csrf='wrong')[0], 403)
        code = self.code()
        for changes in ({'resource': ''}, {'resource': 'https://evil.example/mcp'},
                {'client_id': oauth.OPENAI_CLIENT}, {'redirect_uri': oauth.OPENAI_CALLBACK},
                {'code_verifier': secrets.token_urlsafe(32)}):
            self.assertEqual(self.token(code, **changes)[0], 400)
        self.assertEqual(self.token(code)[0], 200)
        self.assertEqual(self.token(code)[0], 400)

    def test_revocation_expiry_and_removed_owner_preserve_pairing(self):
        token = self.connect_mcp()
        with closing(registry.connect(self.db)) as db, db:
            db.execute('UPDATE assistant_oauth_tokens SET expires_at=0')
        self.assertEqual(self.rpc(token, 'tools/list')[0], 401)
        token = self.connect_mcp()
        pending = self.code()
        with closing(registry.connect(self.db)) as db, db:
            registry.revoke_agent_credentials(db, 'tablet')
        self.assertEqual(self.rpc(token, 'tools/list')[0], 401)
        self.assertEqual(self.token(pending)[0], 400)
        code = self.code()
        with closing(registry.connect(self.db)) as db, db:
            db.execute('DELETE FROM device_owners')
        self.assertEqual(self.token(code)[0], 400)
        with closing(registry.connect(self.db)) as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM devices').fetchone()[0], 1)

    def test_setup_uses_current_registry_and_never_legacy_codes(self):
        status, headers, _ = self.http('POST', '/portal/assistant', form={
            'csrf': self.csrf, 'device': 'tablet', 'provider': 'claude'}, cookie=self.cookie)
        self.assertEqual(status, 303)
        path = re.search(rb'Location: ([^\r\n]+)', headers).group(1).decode()
        status, _, body = self.http('GET', path, cookie=self.cookie)
        self.assertEqual(status, 200)
        self.assertIn(b'https://registry.example/mcp', body)
        self.assertIn(b'Kitchen', body)
        self.assertIn(b'CIMD', body)
        self.assertIn(b'id="copy-setup"', body)
        self.assertIn(b'src="/portal/pair.js"', body)
        self.assertLess(body.index(b'Continue with your agent'), body.index(b'Manual setup'))
        from html import unescape
        prompt = unescape(body.split(b'id="setup-message"', 1)[1].split(b'>', 1)[1].split(b'</textarea>', 1)[0].decode())
        self.assertIn('named “Kitchen”', prompt)
        self.assertIn('https://registry.example/mcp', prompt)
        self.assertIn('available tools support', prompt)
        self.assertIn('get_tablet and get_capabilities', prompt)
        self.assertIn('Do not publish content', prompt)
        self.assertIn('never ask me to paste credentials', prompt)
        self.assertNotIn(self.csrf, prompt)
        self.assertNotIn(self.cookie, prompt)
        self.assertIn(b'not yet been verified', body)
        self.assertNotIn(b'approval_code', body)
        self.assertNotIn(b'/v1/connect/', body)
        self.assertEqual(self.http('GET', path)[0], 200)  # sign-in page, no household data
        self.assertNotIn(b'Kitchen', self.http('GET', path)[2])
        legacy = '/v1/connect/' + path.rsplit('/', 1)[1]
        for method, route, token in [('GET', legacy, None), ('POST', legacy + '/start', secrets.token_urlsafe(32))]:
            status, _, raw = self.http(method, route, 'Bearer ' + token if token else None)
            self.assertEqual(status, 409)
            self.assertIn('OAuth MCP connector', json.loads(raw)['error'])
        with closing(registry.connect(self.db)) as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM agent_credentials').fetchone()[0], 0)


class ClaudeMetadataTest(unittest.TestCase):
    def setUp(self):
        self.addCleanup(setattr, oauth, '_metadata_cache', None)
        oauth._metadata_cache = None

    def test_pinned_identity_cache_expiry_and_no_untrusted_fetch(self):
        with patch.object(portal_auth.google_http, 'open', side_effect=lambda *a, **kw: BytesIO(metadata())) as fetch:
            with patch.object(oauth.time, 'monotonic', return_value=10):
                self.assertEqual(oauth.client_for(oauth.CLAUDE_CLIENT)['name'], 'Claude')
                oauth.client_for(oauth.CLAUDE_CLIENT)
            self.assertEqual(fetch.call_count, 1)
            with patch.object(oauth.time, 'monotonic', return_value=311):
                oauth.client_for(oauth.CLAUDE_CLIENT)
            self.assertEqual(fetch.call_count, 2)
            for identifier in ('https://evil.example/client.json', oauth.CLAUDE_CLIENT + '?extra=1'):
                with self.assertRaises(ValueError):
                    oauth.pinned_client(identifier)
            self.assertEqual(fetch.call_count, 2)

    def test_bad_changed_oversized_and_unavailable_metadata_fail_closed(self):
        for raw in (b'{}', b'null', b'[]', b'not json', b'x' * 16385,
                metadata(client_id=oauth.OPENAI_CLIENT),
                metadata(redirect_uris=[oauth.CLAUDE_CALLBACK, 'https://evil.example']),
                metadata(redirect_uris=['https://evil.example']),
                metadata(token_endpoint_auth_method='client_secret_post'),
                metadata(token_endpoint_auth_method='client_secret_post', token_endpoint_auth_methods_supported=['none'])):
            with self.subTest(raw=raw[:100]), patch.object(portal_auth.google_http, 'open', return_value=BytesIO(raw)):
                with self.assertRaises(ValueError):
                    oauth.client_for(oauth.CLAUDE_CLIENT)
        for error in (URLError('offline'), TimeoutError(),
                HTTPError(oauth.CLAUDE_CLIENT, 302, 'redirect', {'Location': 'https://evil.example'}, None)):
            with patch.object(portal_auth.google_http, 'open', side_effect=error):
                with self.assertRaises(ValueError):
                    oauth.client_for(oauth.CLAUDE_CLIENT)


if __name__ == '__main__':
    unittest.main()
