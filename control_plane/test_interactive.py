from contextlib import closing
import json
from pathlib import Path
import secrets
import time
import unittest
from unittest.mock import patch

from control_plane import interactive, portal_auth, registry
from control_plane import test_registry as harness

HTML = '<!doctype html><html><head><title>Game</title></head><body><h1>Breakfast</h1><button onclick="this.textContent=\'Yum\'">Feed Ted</button><script>localStorage.setItem("score","1")</script></body></html>'


class InteractiveTests(unittest.TestCase):
    setUp = harness.RegistryPairingTest.setUp
    http = harness.RegistryPairingTest.http
    cli = harness.RegistryPairingTest.cli
    request = harness.RegistryPairingTest.request
    assignment = harness.RegistryPairingTest.assignment

    def configure(self, runtime=True):
        with patch.object(registry, 'ThreadingHTTPServer') as server:
            registry.serve(self.db, '127.0.0.1', 0, google_signin=portal_auth.GoogleSignIn('client', 'secret', 'https://registry.example.com'))
            self.handler = server.call_args.args[1]
        self.tablet = self.cli('register', 'kitchen').stdout.strip()
        self.agent = self.cli('grant-agent', 'kitchen').stdout.strip()
        self.other = self.cli('register', 'other').stdout.strip()
        self.other_agent = self.cli('grant-agent', 'other').stdout.strip()
        if runtime:
            info = json.dumps({'android_sdk': 30, 'webview_version': '161.0.8211.0', 'managed_apps_v1': True, 'vibedash_version': '0.2.1'})
            self.http('GET', '/v1/device/assignment', f'Bearer {self.tablet}', extra=f'X-VibeDash-Runtime: {info}\r\n')
        self.identifier = 'a' * 32
        self.payload = {'id': self.identifier, 'title': 'Breakfast', 'html': HTML}

    def test_install_icons_are_public_and_portal_manifest_opens_management(self):
        self.configure()
        for size in (32, 180, 192, 512):
            status, headers, body = self.http('GET', f'/icons/portal-{size}.png')
            self.assertEqual(status, 200)
            self.assertIn(b'image/png', headers)
            self.assertTrue(body.startswith(b'\x89PNG\r\n\x1a\n'))
        status, _, body = self.http('GET', '/site.webmanifest')
        self.assertEqual(status, 200)
        manifest = json.loads(body)
        self.assertEqual(manifest['name'], 'Wonderframed')
        self.assertEqual(manifest['start_url'], '/portal')
        self.assertEqual(self.http('GET', '/icons/not-an-asset.png')[0], 404)
        status, headers, body = self.http('GET', '/portal')
        self.assertEqual(status, 200)
        self.assertIn(b'apple-touch-icon', body)
        self.assertIn(b"manifest-src 'self'", headers)

    def upload(self, payload=None, agent=None):
        status, _, body = self.http('POST', '/v1/agent/apps', f'Bearer {agent or self.agent}', data=payload or self.payload)
        return status, json.loads(body)

    def assign(self, release=None, identifier='b' * 32, current=None):
        return self.http('POST', '/v1/agent/apps/' + (release or self.identifier) + '/assign', f'Bearer {self.agent}',
                         data={'id': identifier, 'current_id': current})

    def owner(self):
        token = secrets.token_urlsafe(32)
        with closing(registry.connect(self.db)) as db, db:
            db.execute('INSERT INTO device_owners VALUES (?,?,?)', ('kitchen','owner','Kitchen'))
            db.execute('INSERT INTO portal_sessions VALUES (?,?,?)', (registry.token_hash(token),'owner',int(time.time())+3600))
        return f'{portal_auth.SESSION_COOKIE}={token}', registry.token_hash('csrf:' + token)

    def test_upload_is_private_idempotent_and_never_assigns(self):
        self.configure()
        first_status, first_upload = self.upload()
        self.assertEqual(first_status, 201)
        self.assertIn('single_file', first_upload['validation']['checks'])
        self.assertEqual(self.assignment(self.tablet)[1], {'url': None})
        first = self.upload()[1]
        self.assertEqual(first['sha256'], self.upload()[1]['sha256'])
        self.assertEqual(first['validation']['task_verified'], False)
        self.assertEqual(self.upload({**self.payload, 'html': HTML+'<!-- changed -->'})[0], 409)
        self.assertEqual(self.http('GET', '/v1/agent/apps/'+self.identifier)[0], 401)
        self.assertEqual(self.http('GET', '/v1/agent/apps/'+self.identifier, f'Bearer {self.other_agent}')[0], 404)
        self.assertEqual(self.http('GET', '/v1/device/apps/'+self.identifier, f'Bearer {self.other}')[0], 404)
        status, headers, body = self.http('GET', '/v1/device/apps/'+self.identifier, f'Bearer {self.tablet}')
        self.assertEqual(status, 200)
        self.assertIn(b'application/json', headers)
        self.assertEqual(json.loads(body)['html'], HTML)
        status, headers, body = self.http('GET', '/v1/agent/apps/'+self.identifier+'/source', f'Bearer {self.agent}')
        self.assertEqual(status, 200)
        self.assertIn(b'text/plain', headers)
        self.assertEqual(body.decode(), HTML)
        self.assertEqual(self.http('GET', '/v1/device/apps/../device.json', f'Bearer {self.tablet}')[0], 404)

    def test_assignment_requires_current_runtime_and_reviewed_screen(self):
        self.configure(runtime=False)
        self.upload()
        self.assertEqual(self.assign()[0], 400)
        with closing(registry.connect(self.db)) as db, db:
            interactive.record_runtime(db,'kitchen',json.dumps({'android_sdk':30,'webview_version':'91.0','managed_apps_v1':True, 'vibedash_version':'0.2.1'}))
        self.assertEqual(self.assign()[0], 400)
        with closing(registry.connect(self.db)) as db, db:
            interactive.record_runtime(db,'kitchen',json.dumps({'android_sdk':30,'webview_version':'161.0','managed_apps_v1':True, 'vibedash_version':'0.2.1'}))
        with closing(registry.connect(self.db)) as db, db:
            interactive.record_runtime(db,'kitchen',json.dumps({'android_sdk':30,'webview_version':'161.0','managed_apps_v1':True,'vibedash_version':'0.2.0'}))
        self.assertEqual(self.assign()[0], 400)
        with closing(registry.connect(self.db)) as db, db:
            interactive.record_runtime(db,'kitchen',json.dumps({'android_sdk':30,'webview_version':'161.0','managed_apps_v1':True,'vibedash_version':'0.2.1'}))
        self.assertEqual(self.assign(current='f'*32)[0], 400)
        self.assertEqual(self.assign()[0], 202)
        self.assertEqual(self.assign()[0], 202)
        self.assertEqual(self.assignment(self.tablet)[1]['deployment_id'], 'b'*32)
        # Retry can't repurpose an existing deployment ID.
        self.upload({**self.payload, 'id':'c'*32})
        self.assertEqual(self.assign('c'*32)[0], 409)

    def test_validation_enforces_supported_packaging_and_limits(self):
        self.configure()
        for bad in ('<h1>missing body</h1>', '<body><iframe src="https://example.com"></iframe></body>',
                    '<body><script src="app.js"></script></body>', '<body><img src="/private.png"></body>',
                    '<body><link rel="stylesheet" href="https://fonts.example.com"></body>',
                    '<body><meta http-equiv="refresh" content="0;url=https://example.com"></body>'):
            self.assertEqual(self.upload({**self.payload,'html':bad})[0], 400, bad)
        self.assertEqual(self.upload({**self.payload,'html':'<body>'+('x'*(interactive.MAX_HTML_BYTES))+'</body>'})[0],400)
        with patch.object(interactive, 'DEVICE_QUOTA', 1):
            self.assertEqual(self.upload()[0],507)
        self.assertEqual(self.assignment(self.tablet)[1],{'url':None})

    def test_portal_preview_is_authenticated_opaque_and_csrf_protected(self):
        self.configure()
        self.upload()
        cookie, csrf = self.owner()
        query='?device=kitchen&id='+self.identifier
        self.assertNotEqual(self.http('GET','/portal/apps/content'+query)[2].decode(), HTML)
        status, headers, body = self.http('GET','/portal/apps/content'+query,cookie=cookie)
        self.assertEqual(status,200)
        self.assertTrue(body.decode().endswith(HTML))
        self.assertIn(interactive.BOOTSTRAP.encode(),body)
        self.assertIn(b"sandbox allow-scripts;",headers)
        self.assertNotIn(b'allow-same-origin',headers)
        self.assertIn(b"connect-src 'none'",headers)
        status, _, body = self.http('GET','/portal/apps/preview'+query,cookie=cookie)
        self.assertEqual(status,200)
        self.assertIn(b'sandbox="allow-scripts"',body)
        form={'csrf':'bad','device':'kitchen','release_id':self.identifier,'id':'b'*32,'current_id':''}
        self.assertEqual(self.http('POST','/portal/app-assign',cookie=cookie,form=form)[0],403)
        self.assertEqual(self.http('POST','/portal/app-assign',cookie=cookie,form={**form,'csrf':csrf})[0],303)
        status, _, body = self.http('GET','/portal/apps?device=kitchen',cookie=cookie)
        self.assertEqual(status,200)
        self.assertIn(b'Breakfast',body)
        self.http('POST','/v1/device/report',f'Bearer {self.tablet}',data={'id':'b'*32,'status':'active'})
        self.http('GET','/v1/device/assignment',f'Bearer {self.tablet}',displayed='b'*32)
        home = self.http('GET','/portal',cookie=cookie)[2]
        self.assertIn(b'Showing Breakfast',home)
        self.assertIn(b'Preview experience',home)
        self.assertNotIn(b'An external page was last reported on screen.',home)


    def test_versions_saves_rollback_retention_and_unpair(self):
        self.configure()
        self.upload()
        self.assign()
        self.http('POST','/v1/device/report',f'Bearer {self.tablet}',data={'id':'b'*32,'status':'active'})
        self.upload({**self.payload,'id':'c'*32,'app_id':self.identifier,'html':HTML+'<!-- v2 -->'})
        self.assertEqual(self.assign('c'*32,'d'*32,'b'*32)[0],202)
        self.assertEqual(self.http('DELETE','/v1/agent/apps/'+self.identifier,f'Bearer {self.agent}')[0],400)
        self.assertEqual(self.http('DELETE','/v1/agent/apps/'+'c'*32,f'Bearer {self.agent}')[0],400)
        status, _, body = self.http('POST','/v1/agent/rollback',f'Bearer {self.agent}',data={'id':'e'*32,'target_id':'b'*32,'current_id':'d'*32})
        self.assertEqual(status,202)
        self.assertEqual(json.loads(body)['url'],'https://registry.example.com/v1/device/apps/'+self.identifier)
        self.upload({**self.payload,'id':'f'*32})
        self.assertEqual(self.http('DELETE','/v1/agent/apps/'+'f'*32,f'Bearer {self.agent}')[0],200)
        self.cli('revoke-agents','kitchen')
        self.assertEqual(self.http('GET','/v1/agent/apps',f'Bearer {self.agent}')[0],401)
        with closing(registry.connect(self.db)) as db, db:
            registry.unpair_device(db,'kitchen')
            self.assertEqual(db.execute('SELECT COUNT(*) FROM app_releases WHERE device_id="kitchen"').fetchone()[0],0)
        self.assertNotEqual(self.http('GET','/v1/device/apps/'+self.identifier,f'Bearer {self.tablet}')[0],200)

    def test_task_verification_is_a_labelled_attestation_after_display(self):
        self.configure()
        self.upload()
        endpoint = '/v1/agent/apps/' + self.identifier + '/verify'
        body = {'environment': 'target_device', 'checks': ['launch', 'touch', 'complete_task']}
        self.assertEqual(self.http('POST', endpoint, f'Bearer {self.agent}', data=body)[0], 400)
        self.assign()
        self.http('POST', '/v1/device/report', f'Bearer {self.tablet}', data={'id': 'b'*32, 'status': 'active'})
        self.http('GET', '/v1/device/assignment', f'Bearer {self.tablet}', displayed='b'*32)
        self.assertEqual(self.http('POST', endpoint, f'Bearer {self.agent}', data={**body, 'environment': 'browser'})[0], 400)
        status, _, data = self.http('POST', endpoint, f'Bearer {self.agent}', data=body)
        self.assertEqual(status, 200)
        report = json.loads(data)
        self.assertEqual(report['task_verification']['reported_by'], 'assistant')
        self.assertEqual(report['task_verification']['kind'], 'attestation_not_automated_certification')
        self.assertTrue(report['validation']['task_verified'])
        self.assertEqual(self.http('POST', endpoint, f'Bearer {self.other_agent}', data=body)[0], 404)

    def test_old_version_deletion_frees_quota_but_reserves_immutable_id(self):
        self.configure()
        self.upload()
        self.assign()
        self.http('POST','/v1/device/report',f'Bearer {self.tablet}',data={'id':'b'*32,'status':'active'})
        self.upload({**self.payload,'id':'c'*32,'app_id':self.identifier})
        self.assign('c'*32,'d'*32,'b'*32)
        self.http('POST','/v1/device/report',f'Bearer {self.tablet}',data={'id':'d'*32,'status':'active'})
        self.upload({**self.payload,'id':'e'*32,'app_id':self.identifier})
        self.assign('e'*32,'f'*32,'d'*32)
        self.http('POST','/v1/device/report',f'Bearer {self.tablet}',data={'id':'f'*32,'status':'active'})
        self.http('GET','/v1/device/assignment',f'Bearer {self.tablet}',displayed='f'*32)
        self.assertEqual(self.http('DELETE','/v1/agent/apps/'+self.identifier,f'Bearer {self.agent}')[0],200)
        self.assertEqual(self.upload()[0],409)
        status, payload = self.request('GET','/v1/agent/deployments/'+'b'*32,self.agent)
        self.assertEqual(payload['status'],'deleted')
        self.assertEqual(self.http('DELETE','/v1/agent/apps/'+'c'*32,f'Bearer {self.agent}')[0],400)
        self.assertEqual(self.http('DELETE','/v1/agent/apps/'+'e'*32,f'Bearer {self.agent}')[0],400)

    def test_archive_and_rename_do_not_mutate_release_content(self):
        self.configure()
        self.upload()
        cookie, csrf = self.owner()
        form={'csrf':csrf,'device':'kitchen','release_id':self.identifier,'title':'New name'}
        self.assertEqual(self.http('POST','/portal/app-rename',cookie=cookie,form=form)[0],303)
        self.assertEqual(self.upload()[0],201)  # Original request remains safely retryable after a label edit.
        self.assertEqual(self.upload()[1]['title'],'New name')
        status, _, _ = self.http('POST','/v1/agent/apps/'+self.identifier+'/archive',f'Bearer {self.agent}',data={'archived':True})
        self.assertEqual(status,200)
        self.assertEqual(self.assign()[0],400)
        self.assertEqual(self.http('POST','/v1/agent/apps/'+self.identifier+'/archive',f'Bearer {self.agent}',data={'archived':False})[0],200)
        self.assertEqual(self.assign()[0],202)


if __name__ == '__main__':
    unittest.main()
