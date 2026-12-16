import base64
from contextlib import closing
from hashlib import pbkdf2_hmac
import json
import unittest
from control_plane import registry, launcher
from control_plane import test_interactive as fixture

class LauncherTests(unittest.TestCase):
    setUp = fixture.InteractiveTests.setUp
    http = fixture.InteractiveTests.http
    cli = fixture.InteractiveTests.cli
    request = fixture.InteractiveTests.request
    assignment = fixture.InteractiveTests.assignment
    upload = fixture.InteractiveTests.upload
    assign = fixture.InteractiveTests.assign
    owner = fixture.InteractiveTests.owner

    def configure(self):
        fixture.InteractiveTests.configure(self)
        info = json.dumps({'launcher_v1':True,'managed_apps_v1':True,'vibedash_version':'0.3.0','webview_version':'161.0.8211.0','android_sdk':30})
        self.http('GET','/v1/device/assignment',f'Bearer {self.tablet}',extra=f'X-VibeDash-Runtime: {info}\r\n')
        self.assertEqual(self.upload()[0],201)
        self.assertEqual(self.assign()[0],202)
        self.http('POST','/v1/device/report',f'Bearer {self.tablet}',data={'id':'b'*32,'status':'active'})

    def change(self, action, **fields):
        info = self.request('GET','/v1/agent/launcher',self.agent)[1]
        status,_,body = self.http('POST','/v1/agent/launcher',f'Bearer {self.agent}',data={'revision':info['revision'],'action':action,**fields})
        return status,json.loads(body)

    def test_protection_is_scoped_and_redacted(self):
        self.configure()
        self.assertEqual(self.change('enable')[0],200)
        info = self.request('GET','/v1/agent/launcher',self.agent)[1]
        tile = info['items'][0]['id']
        self.assertEqual(self.change('edit',item_id=tile,requires_pin=True)[0],400)
        self.assertEqual(self.change('set_pin',pin='617392',pin_confirm='617392')[0],200)
        status, info = self.change('edit',item_id=tile,requires_pin=True,title='Parent dashboard')
        self.assertEqual(status,200)
        self.assertNotIn('pin_verifier',info)
        self.assertNotIn('617392',json.dumps(info))
        self.assertTrue(info['items'][0]['requires_pin'])
        private = self.request('GET','/v1/device/launcher',self.tablet)[1]
        verifier=private['pin_verifier']
        decode=lambda s:base64.urlsafe_b64decode(s+'='*(-len(s)%4))
        self.assertEqual(decode(verifier['digest']),pbkdf2_hmac('sha256',b'617392',decode(verifier['salt']),600000))
        self.assertEqual(self.request('GET','/v1/agent/launcher',self.other_agent)[1]['items'],[])
        self.assertEqual(self.request('GET','/v1/device/launcher',self.agent)[0],401)
        self.assertEqual(self.request('GET','/v1/agent/launcher',self.tablet)[0],401)
        _,_,body=self.http('POST','/v1/agent/launcher',f'Bearer {self.agent}',data={'revision':0,'action':'remove','item_id':tile})
        self.assertIn('changed',json.loads(body)['error'])

    def test_content_update_keeps_lock_and_old_tile_reports(self):
        self.configure(); self.change('enable'); self.change('set_pin',pin='617392',pin_confirm='617392')
        tile=self.request('GET','/v1/agent/launcher',self.agent)[1]['items'][0]['id']
        self.change('edit',item_id=tile,requires_pin=True,title='Ted',hidden=True)
        self.assertEqual(self.upload({**self.payload,'id':'c'*32,'app_id':self.identifier})[0],201)
        self.assertEqual(self.assign('c'*32,'d'*32,'b'*32)[0],202)
        item=self.request('GET','/v1/agent/launcher',self.agent)[1]['items'][0]
        self.assertEqual(item['id'],tile)
        self.assertEqual(item['title'],'Ted')
        self.assertTrue(item['requires_pin']); self.assertTrue(item['hidden'])
        self.assertEqual(item['deployment_id'],'d'*32)
        with closing(registry.connect(self.db)) as db, db:
            registry.assign_device(db,'kitchen','https://example.com/board','e'*32)
        self.assertTrue(self.request('GET','/v1/agent/launcher',self.agent)[1]['items'][1]['requires_pin'])
        self.assertEqual(self.http('POST','/v1/device/report',f'Bearer {self.tablet}',data={'id':'d'*32,'status':'active'})[0],200)
        self.assertEqual(self.http('DELETE','/v1/agent/apps/'+'c'*32,f'Bearer {self.agent}')[0],400)

    def test_enable_requires_supported_runtime_and_portal_owner(self):
        fixture.InteractiveTests.configure(self)
        self.assertEqual(self.change('enable')[0],400)
        self.assertEqual(self.assignment(self.tablet)[1],{'url':None})
        cookie,csrf=self.owner()
        self.assertEqual(self.http('GET','/portal/launcher?device=other',cookie=cookie)[0],404)
        self.assertEqual(self.http('POST','/portal/launcher-save',cookie=cookie,form={'device':'kitchen','csrf':'bad','revision':'0','action':'pin','pin':'617392','pin_confirm':'617392'})[0],403)

    def test_full_collection_does_not_partially_assign(self):
        self.configure(); self.change('enable')
        with closing(registry.connect(self.db)) as db, db:
            for i in range(31):
                registry.assign_device(db,'kitchen',f'https://example.com/{i}')
            before=registry.deployment(db,'kitchen')
            with self.assertRaises(ValueError):
                registry.assign_device(db,'kitchen','https://example.com/overflow','f'*32)
            self.assertEqual(registry.deployment(db,'kitchen'),before)
            self.assertIsNone(registry.deployment(db,'kitchen','f'*32))

    def test_portal_home_is_not_first_time_setup(self):
        self.configure(); self.change('enable')
        cookie,_=self.owner()
        self.http('GET','/v1/device/assignment',f'Bearer {self.tablet}',displayed='none',extra='X-Wonderframed-Surface: home\r\n')
        status,_,body=self.http('GET','/portal',cookie=cookie)
        self.assertEqual(status,200)
        self.assertIn(b'On Home',body)
        self.assertIn(b'Breakfast',body)
        self.assertIn(b'Ask your assistant for a change',body)
        self.assertNotIn(b'Choose your first dashboard',body)
        self.assertNotIn(b'class="starter-grid"',body)
        # The manual website form must not offer a private managed app URL.
        form=body.split(b'action="/portal/assign"',1)[1].split(b'</form>',1)[0]
        self.assertIn(b'name="url" value=""',form)
        self.assertNotIn(b'/v1/device/apps/',form)
        self.change('set_pin',pin='617392',pin_confirm='617392')
        tile=self.request('GET','/v1/agent/launcher',self.agent)[1]['items'][0]['id']
        self.change('edit',item_id=tile,requires_pin=True)
        body=self.http('GET','/portal',cookie=cookie)[2]
        self.assertIn(b'Tablet PIN',body)
        self.assertNotIn(b'617392',body)
        self.assertNotIn(b'pin_verifier',body)

    def test_portal_failed_update_keeps_current_experience_clear(self):
        self.configure(); self.change('enable'); cookie,_=self.owner()
        with closing(registry.connect(self.db)) as db,db:
            registry.record_heartbeat(db,'kitchen','b'*32,__import__('time').time())
            registry.assign_device(db,'kitchen','https://example.com/new','e'*32)
            db.execute('UPDATE deployments SET status="failed" WHERE device_id="kitchen" AND id=?',('e'*32,))
        body=self.http('GET','/portal',cookie=cookie)[2]
        self.assertIn(b'Showing Breakfast',body)
        self.assertIn('The latest update couldn’t open'.encode(),body)
        self.assertIn(b'still showing the previous experience',body)
        self.assertNotIn(b'Choose your first dashboard',body)

    def test_portal_does_not_offer_wrapper_recovery(self):
        self.configure(); cookie,_=self.owner()
        with closing(registry.connect(self.db)) as db,db:
            registry.assign_device(db,'kitchen','https://muse.ai/s/old-game','e'*32)
            db.execute('UPDATE deployments SET status="active" WHERE device_id="kitchen" AND id=?',('e'*32,))
            registry.assign_device(db,'kitchen','https://example.com/new','f'*32)
        body=self.http('GET','/portal',cookie=cookie)[2]
        self.assertIn(b'older version is an assistant share page',body)
        self.assertNotIn(b'action="/portal/rollback"',body)

    def test_switch_is_scoped_expiring_and_acknowledged(self):
        self.configure()
        tile = self.change('enable')[1]['items'][0]['id']
        self.assertEqual(self.change('switch', target=tile)[0], 400)
        runtime = json.dumps(dict(android_sdk=30, webview_version='161', managed_apps_v1=True,
                                  launcher_v1=True, remote_switch_v1=True))
        self.http('GET', '/v1/device/assignment', f'Bearer {self.tablet}', extra=f'X-VibeDash-Runtime: {runtime}\r\n')
        self.assertEqual(self.change('switch', target='f'*32)[0], 400)
        self.change('edit', item_id=tile, hidden=True)
        self.assertEqual(self.change('switch', target=tile)[0], 400)
        self.change('set_pin', pin='123456', pin_confirm='123456')
        self.change('edit', item_id=tile, hidden=False, requires_pin=True)
        command = self.change('switch', target=tile)[1]['switch']
        self.assertEqual(command['status'], 'pending')
        self.assertNotIn('switch', self.request('GET', '/v1/agent/launcher', self.other_agent)[1])
        def fetch():
            return self.request('GET', '/v1/device/launcher', self.tablet)[1]
        self.assertTrue(fetch()['items'][0]['requires_pin'])
        self.assertEqual(fetch()['switch']['target'], tile)
        self.http('GET', '/v1/device/assignment', f'Bearer {self.tablet}', displayed='none',
                  extra='X-Wonderframed-Switch: '+command['id']+'\r\n')
        self.assertNotIn('switch', fetch())
        self.assertEqual(self.request('GET', '/v1/agent/launcher', self.agent)[1]['switch']['status'], 'received')
        self.change('switch', target='home')
        self.assertEqual(fetch()['switch']['target'], 'home')
        with closing(registry.connect(self.db)) as db, db:
            db.execute('UPDATE launcher_commands SET expires=0')
        self.assertNotIn('switch', fetch())
        self.change('switch', target=tile)
        self.change('edit', item_id=tile, hidden=True)
        self.assertNotIn('switch', fetch())
