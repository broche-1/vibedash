import base64
from contextlib import closing
from io import BytesIO
import json
import secrets
import time
import unittest
from unittest.mock import patch
from urllib.error import URLError

from control_plane import assistant_oauth as oauth, mcp_server, registry, portal_auth, test_assistant_oauth, test_registry


class MCPTest(unittest.TestCase):
    http = test_registry.RegistryPairingTest.http
    request = test_registry.RegistryPairingTest.request
    approve = test_assistant_oauth.AssistantOAuthTest.approve
    code = test_assistant_oauth.AssistantOAuthTest.code

    def setUp(self):
        test_assistant_oauth.AssistantOAuthTest.setUp(self)
        self.metadata = patch.object(oauth, 'openai_client', return_value={'name': 'ChatGPT', 'redirect_uris': [oauth.OPENAI_CALLBACK]})
        self.metadata.start()
        self.params.update(client_id=oauth.OPENAI_CLIENT, redirect_uri=oauth.OPENAI_CALLBACK, resource='https://registry.example/mcp')

    def token(self, code, **changes):
        status, headers, body = self.http('POST', '/oauth/token', form={'grant_type': 'authorization_code',
            'client_id': self.params['client_id'], 'redirect_uri': self.params['redirect_uri'],
            'code': code, 'code_verifier': self.verifier, 'resource': self.params['resource'], **changes})
        return status, json.loads(body)

    def connect_mcp(self):
        status, result = self.token(self.code())
        self.assertEqual(status, 200)
        return result['access_token']

    def rpc(self, token, method, params=None, **options):
        status, headers, body = self.http('POST', '/mcp', 'Bearer ' + token,
            data={'jsonrpc': '2.0', 'id': 1, 'method': method, 'params': params or {}}, **options)
        return status, headers, json.loads(body) if body and b'application/json' in headers else None

    def test_discovery_and_no_access_without_resource_bound_token(self):
        _, _, body = self.http('GET', '/.well-known/oauth-protected-resource/mcp')
        self.assertEqual(json.loads(body)['resource'], self.params['resource'])
        status, headers, _ = self.rpc('invalid', 'initialize')
        self.assertEqual(status, 401)
        self.assertIn(b'WWW-Authenticate: Bearer resource_metadata=', headers)
        with closing(registry.connect(self.db)) as db, db:
            token = secrets.token_urlsafe(32)
            db.execute('INSERT INTO agent_credentials VALUES (?,?)', (registry.token_hash(token), 'tablet'))
        self.assertEqual(self.rpc(token, 'tools/list')[0], 401)

    def test_openai_requires_exact_resource_at_authorize_and_exchange(self):
        self.assertEqual(self.approve(resource='https://evil.example/mcp')[0], 400)
        self.assertEqual(self.approve(resource='')[0], 400)
        code = self.code()
        self.assertEqual(self.token(code, resource='https://evil.example/mcp')[0], 400)
        self.assertEqual(self.token(code, resource='')[0], 400)
        self.assertEqual(self.token(code)[0], 200)
        self.assertEqual(self.token(code)[0], 400)

    def test_submission_client_authorizes_and_reads_only_its_tablet(self):
        self.params.update(client_id=oauth.OPENAI_SUBMISSION_CLIENT,
            redirect_uri=oauth.OPENAI_SUBMISSION_CALLBACK)
        with patch.object(oauth, 'openai_client', return_value={
                'name': 'ChatGPT', 'redirect_uris': [oauth.OPENAI_SUBMISSION_CALLBACK]}):
            from urllib.parse import urlencode
            _,headers,_=self.http('GET','/oauth/authorize?'+urlencode(self.params),cookie=self.cookie)
            self.assertIn(b"form-action 'self' https://chatgpt.com https://platform.openai.com;",headers)
            _,ordinary_headers,_=self.http('GET','/portal',cookie=self.cookie)
            self.assertNotIn(b'https://platform.openai.com',ordinary_headers)
            self.assertEqual(self.approve(redirect_uri=oauth.OPENAI_CALLBACK)[0], 400)
            self.assertEqual(self.approve(resource='')[0], 400)
            token = self.connect_mcp()
            _, _, result = self.rpc(token, 'tools/call', {'name': 'get_tablet'})
            self.assertEqual(result['result']['structuredContent']['device_id'], 'tablet')

    def test_initialize_tools_and_tablet_read_do_not_leak_tokens(self):
        token = self.connect_mcp()
        status, _, result = self.rpc(token, 'initialize', {'protocolVersion': '2025-06-18'})
        self.assertEqual(status, 200)
        self.assertEqual(result['result']['protocolVersion'], '2025-06-18')
        _, _, result = self.rpc(token, 'tools/list')
        tools = result['result']['tools']
        self.assertEqual(len(tools), len(mcp_server.TOOLS))
        self.assertFalse(any('_route' in tool for tool in tools))
        _, _, result = self.rpc(token, 'tools/call', {'name': 'get_tablet'})
        data = result['result']['structuredContent']
        self.assertEqual(data['device_id'], 'tablet')
        self.assertEqual(data['device_name'], 'Kitchen')
        self.assertNotIn(token, json.dumps(result))

    def test_rename_connected_tablet(self):
        token = self.connect_mcp()
        args = dict(device_id='tablet', current_name='Kitchen', new_name='Breakfast nook')
        _, _, result = self.rpc(token, 'tools/call', {'name':'rename_tablet', 'arguments':args})
        self.assertEqual(result['result']['structuredContent'], {'device_id':'tablet','device_name':'Breakfast nook'})
        _, _, check = self.rpc(token, 'tools/call', {'name':'get_tablet'})
        self.assertEqual(check['result']['structuredContent']['device_name'], 'Breakfast nook')

    def test_switch_home_uses_connected_tablet(self):
        token = self.connect_mcp()
        with closing(registry.connect(self.db)) as db, db:
            db.execute("INSERT OR REPLACE INTO device_runtimes VALUES (?,?)", ('tablet', json.dumps({'remote_switch_v1': True})))
            db.execute("INSERT INTO launcher_settings(device_id,enabled,revision) VALUES ('tablet',1,4)")
        def switch(revision):
            return self.rpc(token, 'tools/call', {'name': 'switch_tile',
                'arguments': {'revision': revision, 'target': 'home'}})[2]
        self.assertIn('error', switch(True))
        self.assertTrue(switch(3)['result']['isError'])
        command = switch(4)['result']['structuredContent']['switch']
        self.assertEqual(command['target'], 'home')
        self.assertEqual(command['status'], 'pending')

    def test_origin_version_notifications_and_methods(self):
        token = self.connect_mcp()
        self.assertEqual(self.rpc(token, 'ping', extra='Origin: https://evil.example\r\n')[0], 403)
        self.assertEqual(self.rpc(token, 'ping', extra='MCP-Protocol-Version: unsupported\r\n')[0], 400)
        self.assertEqual(self.rpc(token, 'ping', extra='Origin: https://chatgpt.com\r\n')[0], 200)
        status, _, body = self.http('POST', '/mcp', 'Bearer ' + token, data={'jsonrpc': '2.0', 'method': 'notifications/initialized'})
        self.assertEqual((status, body), (202, b''))
        self.assertEqual(self.http('GET', '/mcp', 'Bearer ' + token)[0], 405)
        self.assertEqual(self.http('DELETE', '/mcp', 'Bearer ' + token)[0], 405)

    def test_tools_enforce_approval_schema_and_scope(self):
        token = self.connect_mcp()
        args = {'id': 'a' * 32, 'html': '<html><body>Hello</body></html>'}
        for extra in ({}, {'confirm_owner_approval': False}, {'confirm_owner_approval': True, 'device_id': 'other'}):
            _, _, result = self.rpc(token, 'tools/call', {'name': 'publish_dashboard', 'arguments': {**args, **extra}})
            self.assertEqual(result['error']['code'], -32602)
        with closing(registry.connect(self.db)) as db, db:
            db.execute('INSERT INTO devices VALUES (?,?,?)', ('other', registry.token_hash('other-device'), None))
            db.execute('INSERT INTO device_owners VALUES (?,?,?)', ('other', 'other-owner', 'Other tablet'))
        _, _, result = self.rpc(token, 'tools/call', {'name': 'publish_dashboard', 'arguments': {**args, 'confirm_owner_approval': True}})
        self.assertFalse(result['result']['isError'])
        with closing(registry.connect(self.db)) as db:
            self.assertIsNone(db.execute('SELECT url FROM devices WHERE id="other"').fetchone()[0])
            self.assertEqual(db.execute('SELECT COUNT(*) FROM dashboard_releases WHERE device_id="tablet"').fetchone()[0], 1)
        _, _, result = self.rpc(token, 'tools/call', {'name': 'get_deployment', 'arguments': {'id': '../portal'}})
        self.assertEqual(result['error']['code'], -32602)
        _, _, result = self.rpc(token, 'tools/call', {'name': 'unpair_tablet'})
        self.assertEqual(result['error']['code'], -32602)

    def test_candidate_upload_source_and_stale_assignment(self):
        token = self.connect_mcp()
        args = {'id': 'b' * 32, 'app_id': 'c' * 32, 'title': 'Counter', 'html': '<!doctype html><html><body><button onclick="this.textContent=1">Count</button></body></html>'}
        _, _, result = self.rpc(token, 'tools/call', {'name': 'upload_app_candidate', 'arguments': args})
        self.assertFalse(result['result']['isError'], result)
        self.assertIn('preview_url', result['result']['structuredContent'])
        _, _, result = self.rpc(token, 'tools/call', {'name': 'get_app_source', 'arguments': {'release_id': 'b' * 32}})
        self.assertEqual(result['result']['structuredContent']['source'], args['html'])
        with closing(registry.connect(self.db)) as db:
            self.assertEqual(db.execute('SELECT url FROM devices WHERE id="tablet"').fetchone()[0], 'https://example.com/old')
        # Delegate all runtime/current-assignment checks to the existing agent API.
        _, _, result = self.rpc(token, 'tools/call', {'name': 'assign_app', 'arguments': {'release_id': 'b' * 32,
            'id': 'd' * 32, 'current_id': 'e' * 32, 'confirm_owner_approval': True}})
        self.assertTrue(result['result']['isError'])

    def test_revoked_and_expired_connections_are_rejected(self):
        token = self.connect_mcp()
        with closing(registry.connect(self.db)) as db, db:
            registry.revoke_agent_credentials(db, 'tablet')
        self.assertEqual(self.rpc(token, 'tools/list')[0], 401)
        token = self.connect_mcp()
        with closing(registry.connect(self.db)) as db, db:
            db.execute('UPDATE assistant_oauth_tokens SET expires_at=0')
        self.assertEqual(self.rpc(token, 'tools/list')[0], 401)


class ClientMetadataTest(unittest.TestCase):
    def setUp(self):
        self.addCleanup(setattr, oauth, '_metadata_cache', None)
        oauth._metadata_cache = None

    def metadata(self, **changes):
        return json.dumps({'client_id': oauth.OPENAI_CLIENT, 'redirect_uris': [oauth.OPENAI_CALLBACK],
            'token_endpoint_auth_method': 'private_key_jwt',
            'token_endpoint_auth_methods_supported': ['none', 'private_key_jwt'], **changes}).encode()

    def test_pinned_metadata_is_verified_and_cached(self):
        with patch.object(portal_auth.google_http, 'open', return_value=BytesIO(self.metadata())) as fetch:
            self.assertEqual(oauth.openai_client()['name'], 'ChatGPT')
            self.assertEqual(oauth.openai_client()['redirect_uris'], [oauth.OPENAI_CALLBACK])
            self.assertEqual(fetch.call_count, 1)
            self.assertEqual(fetch.call_args.args[0].full_url, oauth.OPENAI_CLIENT)

    def test_submission_metadata_has_separate_cache_and_exact_callback(self):
        raw = self.metadata(client_id=oauth.OPENAI_SUBMISSION_CLIENT,
            redirect_uris=[oauth.OPENAI_SUBMISSION_CALLBACK])
        with patch.object(portal_auth.google_http, 'open', side_effect=[BytesIO(self.metadata()), BytesIO(raw)]) as fetch:
            oauth.openai_client()
            client = oauth.client_for(oauth.OPENAI_SUBMISSION_CLIENT)
            self.assertEqual(client['redirect_uris'], [oauth.OPENAI_SUBMISSION_CALLBACK])
            self.assertEqual(oauth.openai_client()['redirect_uris'], [oauth.OPENAI_CALLBACK])
            self.assertEqual(fetch.call_count, 2)
            self.assertEqual(fetch.call_args.args[0].full_url, oauth.OPENAI_SUBMISSION_CLIENT)
            with self.assertRaises(ValueError):
                oauth.openai_client('https://chatgpt.com/oauth/unregistered/client.json')
            self.assertEqual(fetch.call_count, 2)
        oauth._metadata_cache = None
        with patch.object(portal_auth.google_http, 'open', return_value=BytesIO(self.metadata())):
            with self.assertRaises(ValueError):
                oauth.openai_client(oauth.OPENAI_SUBMISSION_CLIENT)

    def test_invalid_unavailable_or_oversized_metadata_fails_closed(self):
        for raw in (self.metadata(redirect_uris=['https://evil.example']), self.metadata(client_id='other'),
                self.metadata(token_endpoint_auth_methods_supported=['client_secret_post']), b'x' * 16385):
            with patch.object(portal_auth.google_http, 'open', return_value=BytesIO(raw)):
                with self.assertRaises(ValueError):
                    oauth.openai_client()
        with patch.object(portal_auth.google_http, 'open', side_effect=URLError('unavailable')):
            with self.assertRaises(ValueError):
                oauth.openai_client()
