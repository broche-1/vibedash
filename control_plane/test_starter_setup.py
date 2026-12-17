from contextlib import closing
import json
import re
import secrets
import time
import unittest
from urllib.parse import urlencode
from control_plane import registry, interactive, launcher, onboarding, starter_setup, test_onboarding_guidance


class StarterSetupTest(unittest.TestCase):
    setUp = test_onboarding_guidance.OnboardingGuidanceTest.setUp
    http = test_onboarding_guidance.OnboardingGuidanceTest.http
    request = test_onboarding_guidance.OnboardingGuidanceTest.request

    def configure(self, remote=True):
        self.tablet = secrets.token_urlsafe(32)
        with closing(registry.connect(self.db)) as db, db:
            db.execute('UPDATE devices SET token_hash=? WHERE id="living"', (registry.token_hash(self.tablet),))
            onboarding.paired(db,'living',registry.token_hash(self.tablet),'a'*43,('America/New_York',None,None))
        info = {'android_sdk':33,'webview_version':'159.0','managed_apps_v1':True,'launcher_v1':True,'remote_switch_v1':remote,'vibedash_version':'0.3.7'}
        self.assertEqual(self.http('GET','/v1/device/assignment','Bearer '+self.tablet,displayed='none',extra='X-VibeDash-Runtime: '+json.dumps(info)+'\r\n')[0],200)

    def preview(self, key='art'):
        status, _, page = self.http('POST','/portal/setup/preview',cookie=self.cookie,form={'csrf':self.csrf,'device':'living','starter':key})
        self.assertEqual(status,200, page)
        fields = {name: value for name,value in re.findall(r'name="([^"]+)" value="([^"]*)"',page.decode())}
        return fields,page

    def show(self, fields):
        return self.http('POST','/portal/setup/show',cookie=self.cookie,form=fields)

    def status(self):
        code, _, body = self.http('GET','/portal/setup/status?device=living',cookie=self.cookie)
        self.assertEqual(code,200)
        return json.loads(body)

    def test_gallery_and_real_previews_need_no_assistant_or_external_links(self):
        self.configure()
        status, _, gallery = self.http('GET','/portal/setup?device=living',cookie=self.cookie)
        self.assertEqual(status,200)
        for item in starter_setup.CATALOG.values():
            self.assertIn(item['title'].encode(),gallery)
        fields, page = self.preview()
        self.assertIn(b'sandbox="allow-scripts"',page)
        with closing(registry.connect(self.db)) as db:
            self.assertIsNone(registry.deployment(db,'living'))
            self.assertEqual(db.execute('SELECT COUNT(*) FROM agent_credentials WHERE device_id="living"').fetchone()[0],0)
            app = interactive.find(db,'living',fields['release_id'])
            self.assertEqual(app['network'],'none')
            source = db.execute('SELECT html FROM app_releases WHERE device_id="living"').fetchone()[0]
            self.assertNotIn('fetch(',source)
            self.assertIn('America/New_York',source)
        source_url = '/portal/apps/content?' + urlencode({'device':'living','id':fields['release_id']})
        self.assertIn(b'sandbox allow-scripts',self.http('GET',source_url,cookie=self.cookie)[1])

    def test_owner_csrf_runtime_and_invalid_template_guards(self):
        form={'csrf':self.csrf,'device':'living','starter':'art'}
        self.assertEqual(self.http('GET','/portal/setup?device=foreign',cookie=self.cookie)[0],404)
        self.assertEqual(self.http('POST','/portal/setup/preview',cookie=self.cookie,form={**form,'csrf':'bad'})[0],403)
        self.assertEqual(self.http('POST','/portal/setup/preview',cookie=self.cookie,form={**form,'starter':'../../secret'})[0],409)
        fields,_=self.preview()
        self.assertFalse(self.status()['can_show'])
        self.assertEqual(self.show(fields)[0],409)
        with closing(registry.connect(self.db)) as db:
            self.assertIsNone(registry.deployment(db,'living'))

    def test_assignment_and_retry_use_existing_app_and_native_switch(self):
        self.configure()
        fields,_=self.preview('counting')
        self.assertEqual(self.show(fields)[0],303)
        self.assertEqual(self.show(fields)[0],303)
        with closing(registry.connect(self.db)) as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM starter_assignments').fetchone()[0],1)
            self.assertEqual(db.execute('SELECT COUNT(*) FROM deployments WHERE device_id="living"').fetchone()[0],1)
            first = starter_setup.latest(db,'living')
            self.assertTrue(first['command_id'])
            manifest=launcher.manifest(db,'living')
            self.assertEqual(manifest['switch']['target'],manifest['items'][0]['id'])
        self.assertNotEqual(self.status()['state'],'on_screen')
        again,_=self.preview('counting')
        self.assertEqual(fields['release_id'],again['release_id'])
        with closing(registry.connect(self.db)) as db:
            self.assertEqual(starter_setup.latest(db,'living')['app_id'],first['app_id'])
        self.assertEqual(self.http('GET','/portal/setup?device=living&choose=1',cookie=self.cookie)[0],200)

    def test_setup_only_finishes_after_fresh_display_not_active_ack(self):
        self.configure();fields,_=self.preview('today');self.show(fields)
        identifier=fields['deployment_id']
        self.http('POST','/v1/device/report','Bearer '+self.tablet,data={'id':identifier,'status':'active'})
        self.assertNotEqual(self.status()['state'],'on_screen')
        self.http('GET','/v1/device/assignment','Bearer '+self.tablet,displayed=identifier)
        self.assertEqual(self.status()['state'],'on_screen')
        with closing(registry.connect(self.db)) as db,db:
            first=starter_setup.latest(db,'living')['displayed_at']
            self.assertIsNotNone(first)
            starter_setup.record_displayed(db,'living',identifier,int(time.time())+20)
            self.assertEqual(starter_setup.latest(db,'living')['displayed_at'],first)
            db.execute('UPDATE device_heartbeats SET last_seen=? WHERE device_id="living"',(int(time.time())-120,))
            metrics=onboarding.metrics(db)
            self.assertEqual(metrics['starter_pick_distribution'],{'today':1})
            self.assertEqual(metrics['first_displays_from_starters'],1)
        offline=self.status()
        self.assertEqual(offline['state'],'waiting')
        self.assertIn('offline since',offline['status_message'])
        page=self.http('GET','/portal/setup?device=living',cookie=self.cookie)[2]
        self.assertIn(b'data-after-first hidden',page)

    def test_stale_preview_cannot_replace_an_intervening_screen(self):
        self.configure();fields,_=self.preview()
        with closing(registry.connect(self.db)) as db,db:
            registry.assign_device(db,'living','https://example.com/new','e'*32)
        self.assertEqual(self.show(fields)[0],409)
        with closing(registry.connect(self.db)) as db:
            self.assertEqual(registry.deployment(db,'living')['id'],'e'*32)

    def test_reconnect_retries_expired_first_open_but_never_overrides_later_switch(self):
        self.configure();fields,_=self.preview();self.show(fields)
        with closing(registry.connect(self.db)) as db,db:
            first=starter_setup.latest(db,'living')['command_id']
            db.execute('UPDATE launcher_commands SET expires=? WHERE device_id="living"',(int(time.time())-1,))
        self.http('GET','/v1/device/assignment','Bearer '+self.tablet,displayed='none')
        with closing(registry.connect(self.db)) as db,db:
            second=starter_setup.latest(db,'living')['command_id']
            self.assertNotEqual(first,second)
            launcher.switch(db,'living',{'revision':launcher.settings(db,'living')[1],'target':'home'})
            home=launcher.manifest(db,'living')['switch']['id']
        self.http('GET','/v1/device/assignment','Bearer '+self.tablet,displayed='none')
        with closing(registry.connect(self.db)) as db:
            self.assertEqual(launcher.manifest(db,'living')['switch']['id'],home)
            self.assertTrue(starter_setup.latest(db,'living')['auto_open_cancelled'])

    def test_new_preview_invalidates_stale_approval_and_deletion_cleans_setup_rows(self):
        self.configure();old,_=self.preview();current,_=self.preview()
        self.assertEqual(self.show(old)[0],409)
        self.assertEqual(self.show(current)[0],303)
        with closing(registry.connect(self.db)) as db,db:
            registry.unpair_device(db,'living')
            for table in ('starter_candidates','starter_assignments'):
                self.assertEqual(db.execute('SELECT COUNT(*) FROM '+table).fetchone()[0],0)

    def test_gallery_reopening_is_a_choice_not_an_assignment(self):
        self.configure();fields,_=self.preview();self.show(fields)
        _,_,page=self.http('GET','/portal/setup?device=living&choose=1',cookie=self.cookie)
        self.assertIn(b'Pick your first screen',page)
        self.assertIn(b'Counting Garden',page)
        with closing(registry.connect(self.db)) as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM starter_assignments').fetchone()[0],1)


    def test_archived_starter_gets_new_candidate_without_changing_app_identity(self):
        self.configure();old,_=self.preview()
        with closing(registry.connect(self.db)) as db,db:
            before=interactive.find(db,'living',old['release_id'])
            db.execute('UPDATE app_releases SET archived=1 WHERE device_id="living" AND id=?',(old['release_id'],))
        new,_=self.preview()
        self.assertNotEqual(old['release_id'],new['release_id'])
        with closing(registry.connect(self.db)) as db:
            self.assertEqual(interactive.find(db,'living',new['release_id'])['app_id'],before['app_id'])
        self.assertEqual(self.show(new)[0],303)

    def test_protection_uses_native_unlock_and_is_not_bypassed_by_setup(self):
        self.configure()
        with closing(registry.connect(self.db)) as db,db:
            launcher.set_pin(db,'living','213579','213579')
        fields,_=self.preview();self.show(fields)
        self.assertIn('native PIN keypad',self.status()['status_message'])
        with closing(registry.connect(self.db)) as db:
            self.assertTrue(launcher.manifest(db,'living')['items'][0]['requires_pin'])
        self.assertNotIn('213579',json.dumps(self.status()))


    def test_malformed_context_and_unicode_csrf_fail_without_server_errors(self):
        self.assertEqual(self.http('GET','/portal/setup?a=1&b=2&c=3&d=4',cookie=self.cookie)[0],400)
        self.assertEqual(self.http('POST','/portal/setup/preview',cookie=self.cookie,data={})[0],400)
        self.assertEqual(self.http('POST','/portal/setup/preview',cookie=self.cookie,form={'csrf':'é','device':'living','starter':'art'})[0],403)

    def test_retry_after_an_owner_change_does_not_reassign_the_starter(self):
        self.configure();fields,_=self.preview();self.show(fields)
        with closing(registry.connect(self.db)) as db,db:
            registry.assign_device(db,'living','https://example.com/owner-choice','f'*32)
        self.assertEqual(self.show(fields)[0],303)
        with closing(registry.connect(self.db)) as db:
            self.assertEqual(registry.deployment(db,'living')['id'],'f'*32)
