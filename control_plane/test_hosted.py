from contextlib import closing
from io import BytesIO
import json
import os
import secrets
import unittest
from unittest.mock import patch

from control_plane import hosted, interactive, launcher, registry
from control_plane import test_interactive as fixtures
HTML = fixtures.HTML

ENV = {'WONDERFRAMED_APPS_ORIGIN': 'https://apps.example.com',
       'WONDERFRAMED_PUBLIC_API_ORIGINS': 'https://api-v3.mbta.com'}


class HostedTests(unittest.TestCase):
    setUp = fixtures.InteractiveTests.setUp
    http = fixtures.InteractiveTests.http
    cli = fixtures.InteractiveTests.cli
    request = fixtures.InteractiveTests.request
    assignment = fixtures.InteractiveTests.assignment
    owner = fixtures.InteractiveTests.owner
    upload = fixtures.InteractiveTests.upload
    assign = fixtures.InteractiveTests.assign

    def configure(self):
        self.environment = patch.dict(os.environ, ENV)
        self.environment.start()
        self.addCleanup(self.environment.stop)
        fixtures.InteractiveTests.configure(self)
        self.payload = {**self.payload, 'html': HTML.replace('localStorage.setItem("score","1")', 'fetch("https://api-v3.mbta.com/predictions")'),
                        'delivery': 'hosted', 'network_origins': ['https://api-v3.mbta.com']}

    def test_discovery_upload_review_assignment_and_private_delivery(self):
        self.configure()
        status, _, body = self.http('GET', '/v1/agent/capabilities', f'Bearer {self.agent}')
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(body)['hosted_apps']['available'])
        self.assertEqual(json.loads(body)['managed_apps']['network'], 'none')
        status, app = self.upload()
        self.assertEqual(status, 201)
        self.assertEqual(app['delivery'], 'hosted')
        self.assertIn('Anyone with', app['privacy'])
        self.assertEqual(self.assignment(self.tablet)[1], {'url': None})
        self.assertEqual(self.upload()[1]['url'], app['url'])
        self.assertNotIn('access_token', app)
        token = app['url'].split('/')[-2]
        status, headers, body = self.http('GET', hosted.CONTENT_PREFIX + token)
        self.assertEqual(status, 200)
        self.assertIn(b'application/json', headers)
        self.assertIn(b"default-src 'none'", headers)
        self.assertNotIn(b'Access-Control-Allow-Origin', headers)
        self.assertEqual(json.loads(body)['html'], self.payload['html'])
        self.assertEqual(self.http('GET', hosted.CONTENT_PREFIX + secrets.token_urlsafe(32))[0], 404)
        self.assertEqual(self.http('GET', '/v1/device/apps/' + self.identifier, f'Bearer {self.tablet}')[0], 404)
        self.assertEqual(self.http('GET', '/v1/agent/apps/' + self.identifier, f'Bearer {self.other_agent}')[0], 404)
        cookie, _ = self.owner()
        status, headers, body = self.http('GET', app['preview_url'].removeprefix('https://registry.example.com'), cookie=cookie)
        self.assertEqual(status, 200)
        self.assertIn(app['url'].encode(), body)
        self.assertIn(b'Anyone with its private link', body)
        self.assertIn(b"frame-src 'self' https://apps.example.com", headers)
        self.assertEqual(self.http('POST', '/v1/agent/deployments', f'Bearer {self.agent}', data={'id':'b'*32,'url':app['url']})[0], 409)
        self.assertEqual(self.assign()[0], 202)
        self.assertEqual(self.assignment(self.tablet)[1]['url'], app['url'])
        self.assertEqual(self.http('DELETE', '/v1/agent/apps/' + self.identifier, f'Bearer {self.agent}')[0], 400)
        self.http('POST', '/v1/device/report', f'Bearer {self.tablet}', data={'id': 'b'*32, 'status': 'active'})
        self.http('GET', '/v1/device/assignment', f'Bearer {self.tablet}', displayed='b'*32)
        status, _, body = self.http('POST', '/v1/agent/apps/' + self.identifier + '/verify', f'Bearer {self.agent}',
                                     data={'environment': 'target_device', 'checks': ['launch','touch','complete_task']})
        self.assertEqual(status, 200)
        self.assertIn(b'Breakfast', self.http('GET', '/portal', cookie=cookie)[2])

    def test_permissions_are_bounded_immutable_and_require_configured_hosting(self):
        self.configure()
        for changes in ({'network_origins': []}, {'network_origins': ['https://registry.example.com']},
                        {'network_origins': ['http://api-v3.mbta.com']}, {'network_origins': 'https://api-v3.mbta.com'},
                        {'network_origins': ['https://api-v3.mbta.com']*2}, {'delivery': 'managed'}, {'delivery': 'unknown'}):
            self.assertEqual(self.upload({**self.payload, **changes})[0], 400, changes)
        with patch.object(self.handler, 'hosted_config', hosted.Config()):
            self.assertEqual(self.upload()[0], 400)
        self.assertEqual(self.upload()[0], 201)
        with patch.object(self.handler, 'hosted_config', hosted.Config()):
            self.assertEqual(self.http('GET', '/v1/agent/apps', f'Bearer {self.agent}')[0], 200)
        self.assertEqual(self.upload({**self.payload, 'delivery': 'managed', 'network_origins': []})[0], 409)
        self.assertEqual(self.upload({**self.payload, 'id': 'c'*32, 'app_id': self.identifier, 'delivery': 'managed', 'network_origins': []})[0], 400)

    def test_deletion_unpairing_and_operator_api_removal_revoke_content(self):
        self.configure()
        app = self.upload()[1]
        route = hosted.CONTENT_PREFIX + app['url'].split('/')[-2]
        with patch.object(self.handler, 'hosted_config', hosted.Config(ENV['WONDERFRAMED_APPS_ORIGIN'], ())):
            self.assertEqual(self.http('GET', route)[0], 403)
        self.assertEqual(self.http('DELETE', '/v1/agent/apps/'+self.identifier, f'Bearer {self.agent}')[0], 200)
        self.assertEqual(self.http('GET', route)[0], 404)
        self.assertEqual(self.upload()[0], 409)
        app = self.upload({**self.payload, 'id': 'c'*32})[1]
        route = hosted.CONTENT_PREFIX + app['url'].split('/')[-2]
        with closing(registry.connect(self.db)) as db, db:
            registry.unpair_device(db, 'kitchen')
        self.assertEqual(self.http('GET', route)[0], 404)

    def test_connected_versions_preserve_launcher_identity_pin_and_rollback(self):
        self.configure()
        first = self.upload()[1]
        self.assign()
        with closing(registry.connect(self.db)) as db, db:
            launcher.bump(db, 'kitchen')
            db.execute('UPDATE launcher_settings SET enabled=1 WHERE device_id=?', ('kitchen',))
            launcher.add(db, 'kitchen', 'b'*32)
            launcher.set_pin(db, 'kitchen', '123456', '123456')
            item = launcher.manifest(db, 'kitchen')['items'][0]
            db.execute('UPDATE launcher_items SET title=?,requires_pin=1 WHERE id=?', ('Transit', item['id']))
        self.http('POST','/v1/device/report',f'Bearer {self.tablet}',data={'id':'b'*32,'status':'active'})
        second = self.upload({**self.payload,'id':'c'*32,'app_id':self.identifier,'html':self.payload['html']+'<!-- v2 -->'})[1]
        self.assertEqual(self.assign('c'*32,'d'*32,'b'*32)[0], 202)
        with closing(registry.connect(self.db)) as db:
            updated = launcher.manifest(db, 'kitchen')['items']
        self.assertEqual(len(updated), 1)
        self.assertEqual(updated[0]['id'], item['id'])
        self.assertEqual(updated[0]['title'], 'Transit')
        self.assertTrue(updated[0]['requires_pin'])
        self.assertEqual(updated[0]['url'], second['url'])
        with closing(registry.connect(self.db)) as db:
            self.assertTrue(launcher.logical_key(db, 'kitchen', second['url'].replace('https://apps.example.com', 'https://evil.example.com'))[0].startswith('url:'))
        status, _, body = self.http('POST','/v1/agent/rollback',f'Bearer {self.agent}',data={'id':'e'*32,'target_id':'b'*32,'current_id':'d'*32})
        self.assertEqual(status,202)
        self.assertEqual(json.loads(body)['url'],first['url'])

    def test_host_configuration_fails_closed(self):
        for value in ('https://registry.example.com', 'http://apps.example.com', 'https://apps.example.com/path', 'https://127.0.0.1'):
            with patch.dict(os.environ, {'WONDERFRAMED_APPS_ORIGIN': value}):
                with self.assertRaises(ValueError):
                    hosted.configure('https://registry.example.com')


class GatewayTests(unittest.TestCase):
    def request(self, path, package=None, method='GET'):
        wire = (method + ' ' + path + ' HTTP/1.0\r\nCookie: portal=secret\r\nAuthorization: Bearer secret\r\n\r\n').encode()
        class Handler(hosted.Gateway):
            def setup(self):
                self.rfile, self.wfile = BytesIO(wire), BytesIO()
            def finish(self): pass
            def log_message(self, *_): pass
        class Response(BytesIO):
            status = 200
            from email.message import Message
            headers = Message()
            headers['Content-Type'] = 'application/json'
        data = package or {'html': '<body><h1>Live</h1></body>', 'network_origins': ['https://api-v3.mbta.com'], 'hosting_origin': ENV['WONDERFRAMED_APPS_ORIGIN']}
        with patch.dict(os.environ, {**ENV, 'WONDERFRAMED_REGISTRY_ORIGIN': 'https://registry.example.com'}), patch.object(hosted, 'build_opener') as opener:
            opener.return_value.open.return_value = Response(json.dumps(data).encode())
            response = Handler(None, ('127.0.0.1', 0), None).wfile.getvalue()
        headers, body = response.split(b'\r\n\r\n', 1)
        return int(headers.split()[1]), headers, body, opener

    def test_wrapper_and_content_are_isolated_and_do_not_forward_credentials(self):
        token = 'a'*43
        status, headers, body, opener = self.request('/a/'+token+'/')
        self.assertEqual(status,200)
        opener.return_value.open.assert_called_once()
        self.assertIn(b'sandbox="allow-scripts"',body)
        self.assertNotIn(b'allow-same-origin',body)
        status, headers, body, opener = self.request('/a/'+token+'/content')
        self.assertEqual(status,200)
        self.assertIn(b"sandbox allow-scripts;",headers)
        self.assertIn(b'connect-src https://api-v3.mbta.com;',headers)
        self.assertNotIn(b'allow-same-origin',headers)
        self.assertIn(hosted.bootstrap(['https://api-v3.mbta.com']).encode(),body)
        request = opener.return_value.open.call_args.args[0]
        self.assertEqual(request.full_url,'https://registry.example.com'+hosted.CONTENT_PREFIX+token)
        self.assertNotIn('Cookie',dict(request.header_items()))
        self.assertNotIn('Authorization',dict(request.header_items()))
        self.assertNotIn(b'Set-Cookie:',headers)

    def test_gateway_rejects_bad_paths_permissions_and_oversized_packages(self):
        for path in ('/portal','/a/not-a-token/content','/a/'+'a'*43+'/content?url=https://evil.example'):
            self.assertEqual(self.request(path)[0],404)
        self.assertEqual(self.request('/a/'+'a'*43+'/', method='POST')[0],405)
        for changes in ({'hosting_origin':'https://other.example.com'}, {'network_origins':['https://registry.example.com']},
                        {'html':'x'*(1024*1024+1)}, {'network_origins':[]}):
            package={'html':'<body>Live</body>','network_origins':['https://api-v3.mbta.com'],'hosting_origin':ENV['WONDERFRAMED_APPS_ORIGIN'],**changes}
            self.assertEqual(self.request('/a/'+'a'*43+'/content',package)[0],503)


if __name__ == '__main__':
    unittest.main()
