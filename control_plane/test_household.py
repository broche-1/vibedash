from contextlib import closing
import json
import re
import secrets
import sqlite3
import time
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs,urlsplit
from control_plane import registry,portal_auth,household
from control_plane import test_interactive as fixture

class HouseholdTests(unittest.TestCase):
    setUp=fixture.InteractiveTests.setUp
    http=fixture.InteractiveTests.http
    cli=fixture.InteractiveTests.cli
    request=fixture.InteractiveTests.request
    assignment=fixture.InteractiveTests.assignment
    owner=fixture.InteractiveTests.owner

    def configure(self):
        fixture.InteractiveTests.configure(self)
        self.cookie,self.csrf=self.owner()
        self.dad_cookie,self.dad_csrf=self.session('dad')

    def session(self,subject):
        token=secrets.token_urlsafe(32)
        with closing(registry.connect(self.db)) as db,db:
            db.execute('INSERT INTO portal_sessions VALUES (?,?,?)',(registry.token_hash(token),subject,int(time.time())+3600))
        return f'{portal_auth.SESSION_COOKIE}={token}',registry.token_hash('csrf:'+token)

    def invite(self):
        status,_,body=self.http('POST','/portal/household',cookie=self.cookie,form={'csrf':self.csrf,'device':'kitchen','action':'invite','label':'Dad','confirm':'yes'})
        self.assertEqual(status,200)
        return re.search(rb'#invite=([A-Za-z0-9_-]{43})',body).group(1).decode()

    def accept(self,token,cookie=None,csrf=None):
        return self.http('POST','/portal/join',cookie=cookie or self.dad_cookie,form={'csrf':csrf or self.dad_csrf,'invite':token})

    def test_second_parent_joins_without_changing_device(self):
        self.configure()
        self.cli('assign','kitchen','https://example.com/game')
        original=self.assignment(self.tablet)
        token=self.invite()
        self.assertEqual(self.accept(token)[0],303)
        self.assertEqual(self.assignment(self.tablet),original)
        for cookie in (self.cookie,self.dad_cookie):
            self.assertIn(b'Kitchen',self.http('GET','/portal',cookie=cookie)[2])
            self.assertEqual(self.http('GET','/portal/launcher?device=kitchen',cookie=cookie)[0],200)
        self.assertEqual(self.accept(token)[0],400)
        self.assertNotIn(b'data-tablet="Kitchen"',self.http('GET','/portal',cookie=self.session('stranger')[0])[2])
        self.assertEqual(self.http('GET','/portal/household?device=other',cookie=self.dad_cookie)[0],404)
        with closing(registry.connect(self.db)) as db:
            stored=db.execute('SELECT token_hash FROM household_invites').fetchall()
            self.assertNotIn(token,str(stored))

    def test_existing_parent_does_not_consume_invite_and_csrf_required(self):
        self.configure();token=self.invite()
        self.assertEqual(self.accept(token,self.cookie,self.csrf)[0],400)
        self.assertEqual(self.accept(token,csrf='wrong')[0],403)
        self.assertEqual(self.accept(token)[0],303)

    def test_cancel_expire_replace_and_remove_inviter(self):
        self.configure();old=self.invite();token=self.invite()
        self.assertEqual(self.accept(old)[0],400)
        with closing(registry.connect(self.db)) as db,db:
            db.execute('UPDATE household_invites SET expires_at=0')
        self.assertEqual(self.accept(token)[0],400)
        token=self.invite()
        self.assertEqual(self.http('POST','/portal/household',cookie=self.cookie,form={'csrf':self.csrf,'device':'kitchen','action':'cancel','invitation':registry.token_hash(token)})[0],303)
        self.assertEqual(self.accept(token)[0],400)

    def test_removing_parent_revokes_only_their_access_and_assistant(self):
        self.configure();self.assertEqual(self.accept(self.invite())[0],303)
        status,_,body=self.http('POST','/portal/grant',cookie=self.dad_cookie,form={'csrf':self.dad_csrf,'device':'kitchen'})
        self.assertEqual(status,200)
        dad_agent=re.search(rb'shown once: ([A-Za-z0-9_-]{43})',body).group(1).decode()
        self.assertEqual(self.request('GET','/v1/agent/device',dad_agent)[0],200)
        self.assertEqual(self.http('POST','/portal/household',cookie=self.cookie,form={'csrf':self.csrf,'device':'kitchen','action':'remove','member':'dad','confirm':'yes'})[0],303)
        self.assertEqual(self.request('GET','/v1/agent/device',dad_agent)[0],401)
        self.assertEqual(self.request('GET','/v1/agent/device',self.agent)[0],200)
        self.assertEqual(self.http('GET','/portal/launcher?device=kitchen',cookie=self.dad_cookie)[0],404)
        self.assertEqual(self.assignment(self.tablet)[0],200)
        self.assertEqual(self.http('POST','/portal/household',cookie=self.cookie,form={'csrf':self.csrf,'device':'kitchen','action':'remove','member':'owner','confirm':'yes'})[0],400)

    def test_agent_invite_needs_explicit_full_access_confirmation(self):
        self.configure()
        data={'action':'invite','member_name':'Dad'}
        self.assertEqual(self.http('POST','/v1/agent/household',f'Bearer {self.agent}',data=data)[0],400)
        status,_,body=self.http('POST','/v1/agent/household',f'Bearer {self.agent}',data={**data,'confirm_full_access':True})
        self.assertEqual(status,201)
        result=json.loads(body)
        self.assertEqual(result['permissions'],'full_tablet_management')
        self.assertEqual(self.accept(result['invite_url'].split('=')[-1])[0],303)
        self.assertEqual(self.request('GET','/v1/agent/household',self.other_agent)[1]['members'],[])

    def test_invitation_survives_google_signin_without_auto_accept(self):
        self.configure();token=self.invite()
        _,headers,_=self.http('POST','/portal/login',form={'invite':token,'code':''})
        state=parse_qs(urlsplit(re.search(rb'Location: ([^\r\n]+)',headers).group(1).decode()).query)['state'][0]
        with patch.object(portal_auth.GoogleSignIn,'subject_for_code',return_value='new-parent'):
            status,headers,_=self.http('GET','/portal/callback?state='+state+'&code=google-code',cookie=f'{portal_auth.SIGNIN_COOKIE}={state}')
        self.assertEqual(status,303)
        self.assertIn(('/portal/join#invite='+token).encode(),headers)
        with closing(registry.connect(self.db)) as db:
            self.assertIsNone(db.execute('SELECT 1 FROM device_owners WHERE subject="new-parent"').fetchone())

    def test_legacy_owner_migration_preserves_data(self):
        # A real pre-change schema, not a database already initialized by the new registry.
        old=self.db.parent/'legacy.sqlite3'
        with closing(sqlite3.connect(old)) as db,db:
            db.execute('CREATE TABLE device_owners(device_id TEXT PRIMARY KEY,subject TEXT NOT NULL,name TEXT NOT NULL)')
            db.execute('INSERT INTO device_owners VALUES ("old","mom","Kitchen")')
        with closing(registry.connect(old)) as db,db:
            self.assertEqual(db.execute('SELECT * FROM device_owners').fetchall(),[('old','mom','Kitchen')])
            db.execute('INSERT INTO device_owners VALUES ("old","dad","Kitchen")')
            self.assertEqual(db.execute('SELECT COUNT(*) FROM device_owners').fetchone()[0],2)

    def test_unpair_is_explicitly_global_and_clears_shared_access(self):
        self.configure();self.assertEqual(self.accept(self.invite())[0],303)
        self.invite()
        status,_,_=self.http('POST','/portal/unpair',cookie=self.cookie,form={'csrf':self.csrf,'device':'kitchen','confirm':'yes'})
        self.assertEqual(status,200)
        with closing(registry.connect(self.db)) as db:
            for table in ('device_owners','household_members','household_invites','agent_credentials'):
                self.assertEqual(db.execute(f'SELECT COUNT(*) FROM {table} WHERE device_id="kitchen"').fetchone()[0],0)
        self.assertEqual(self.assignment(self.tablet)[0],410)

    def test_shared_rename_preserves_assignment_and_rejects_stale_names(self):
        self.configure()
        self.cli('assign','kitchen','https://example.com/game')
        original = self.assignment(self.tablet)
        self.assertEqual(self.accept(self.invite())[0], 303)
        form = dict(action='rename', device='kitchen', csrf=self.dad_csrf,
                    current_name='Kitchen', new_name='  Mom & Dad  ')
        def rename(cookie, **changes):
            return self.http('POST','/portal/household',cookie=cookie,form={**form,**changes})[0]
        stranger, csrf = self.session('stranger')
        self.assertEqual(rename(stranger, csrf=csrf), 404)
        self.assertEqual(rename(self.dad_cookie, csrf='wrong'), 403)
        self.assertEqual(rename(self.dad_cookie), 303)
        self.assertEqual(rename(self.cookie, csrf=self.csrf, new_name='Stale'), 400)
        for cookie in (self.cookie, self.dad_cookie):
            page = self.http('GET','/portal',cookie=cookie)[2]
            self.assertIn(b'Rename tablet', page)
            self.assertIn(b'data-tablet="Mom &amp; Dad"', page)
        self.assertEqual(self.assignment(self.tablet), original)
        self.assertEqual(self.request('GET','/v1/agent/device',self.agent)[1]['device_name'], 'Mom & Dad')

    def test_agent_rename_validates_name_device_and_membership(self):
        self.configure()
        def rename(**changes):
            data = dict(action='rename',device_id='kitchen',current_name='Kitchen',new_name='Family Room')
            return self.http('POST','/v1/agent/household',f'Bearer {self.agent}',data={**data,**changes})[0]
        for name in ('  ', 'a'*61, 'a\nb', None, 123):
            self.assertEqual(rename(new_name=name),400)
        self.assertEqual(rename(device_id='other'),400)
        self.assertEqual(rename(current_name='Bedroom'),400)
        self.assertEqual(rename(),200)
        self.assertEqual(self.request('GET','/v1/agent/device',self.agent)[1]['device_name'], 'Family Room')
        # A single owner is automatically attributed during legacy credential migration.
        self.assertEqual(self.accept(self.invite())[0], 303)
        with closing(registry.connect(self.db)) as db, db:
            db.execute('DELETE FROM agent_memberships')
        self.assertEqual(rename(current_name='Family Room',new_name='Unauthorized'),400)

    def test_discovery_and_read_only_device_rename_guidance(self):
        self.configure()
        device = self.request('GET', '/v1/agent/device', self.agent)[1]
        caps = self.request('GET', '/v1/agent/capabilities', self.agent)[1]
        for key in ('household', 'rename_tablet', 'capabilities_version', 'launcher'):
            self.assertEqual(caps[key], device['capabilities'][key])
        self.assertGreaterEqual(caps['capabilities_version'], 1)
        self.assertEqual(caps['household']['actions'], ['invite', 'rename'])
        self.assertEqual(caps['household']['endpoint'], caps['rename_tablet']['path'])
        self.assertIn('switch', caps['launcher']['actions'])
        for method in ('PATCH', 'POST'):
            status, headers, body = self.http(method, '/v1/agent/device', f'Bearer {self.agent}',
                                              data={'device_name':'Unintended'})
            self.assertEqual(status, 405)
            self.assertIn(b'Allow: GET', headers)
            self.assertEqual(json.loads(body)['rename_tablet'], caps['rename_tablet'])
        self.assertEqual(self.request('GET','/v1/agent/device',self.agent)[1]['device_name'], 'Kitchen')
