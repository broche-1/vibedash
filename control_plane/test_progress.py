from contextlib import closing
import json
import sqlite3
import time
import unittest
from unittest.mock import patch

from control_plane import progress, registry, launcher, assistant_oauth
from control_plane import test_hosted as hosted_fixture
from control_plane import test_interactive as app_fixture
from control_plane import test_assistant_oauth as oauth_fixture


class FirstObservationTests(unittest.TestCase):
    def test_reopens_and_out_of_order_reports_preserve_first_and_latest(self):
        with closing(sqlite3.connect(':memory:')) as db:
            progress.initialize(db)
            now = int(time.time())
            for offset in (-20, -5, -30):
                progress.record(db, 'tablet', 'deployment', 'loading', now + offset)
            stage = progress.describe(db, 'tablet', 'deployment')['stages']['loading']
            self.assertEqual(stage['first_observed_at'], progress.iso(now - 30))
            self.assertEqual(stage['observed_at'], progress.iso(now - 5))
            self.assertTrue(stage['first_observation_complete'])
            progress.initialize(db)
            self.assertEqual(progress.describe(db, 'tablet', 'deployment')['stages']['loading'], stage)

    def test_event_and_receipt_minima_are_independent(self):
        with closing(sqlite3.connect(':memory:')) as db:
            progress.initialize(db)
            with patch.object(progress.time, 'time', return_value=1000):
                progress.record(db, 'tablet', 'deployment', 'loading', 900)
            with patch.object(progress.time, 'time', return_value=1100):
                progress.record(db, 'tablet', 'deployment', 'loading', 800)
            stage = progress.describe(db, 'tablet', 'deployment')['stages']['loading']
            self.assertEqual(stage['first_observed_at'], progress.iso(800))
            self.assertEqual(stage['first_received_at'], progress.iso(1000))
            self.assertEqual(stage['observed_at'], progress.iso(900))
            self.assertEqual(stage['received_at'], progress.iso(1100))

    def test_legacy_migration_marks_irrecoverable_history_incomplete(self):
        with closing(sqlite3.connect(':memory:')) as db:
            db.execute("""CREATE TABLE deployment_observations (
                device_id TEXT, deployment_id TEXT, phase TEXT,
                observed_at INTEGER, received_at INTEGER,
                PRIMARY KEY(device_id,deployment_id,phase))""")
            now = int(time.time())
            db.execute('INSERT INTO deployment_observations VALUES (?,?,?,?,?)',
                       ('tablet', 'deployment', 'active', now - 20, now - 10))
            progress.initialize(db)
            progress.record(db, 'tablet', 'deployment', 'active', now)
            progress.initialize(db)
            stage = progress.describe(db, 'tablet', 'deployment')['stages']['active']
            self.assertFalse(stage['first_observation_complete'])
            self.assertEqual(stage['first_observed_at'], progress.iso(now - 20))
            self.assertEqual(stage['first_received_at'], progress.iso(now - 10))
            self.assertEqual(stage['observed_at'], progress.iso(now))


class ProgressTests(unittest.TestCase):
    setUp=app_fixture.InteractiveTests.setUp
    http=app_fixture.InteractiveTests.http
    cli=app_fixture.InteractiveTests.cli
    request=app_fixture.InteractiveTests.request
    assignment=app_fixture.InteractiveTests.assignment
    configure=app_fixture.InteractiveTests.configure
    upload=app_fixture.InteractiveTests.upload
    assign=app_fixture.InteractiveTests.assign

    def test_received_tile_is_not_downloaded_and_home_is_explicit(self):
        self.configure();self.upload();self.assign()
        with closing(registry.connect(self.db)) as db,db:
            launcher.bump(db,'kitchen')
            db.execute('UPDATE launcher_settings SET enabled=1 WHERE device_id="kitchen"')
            launcher.add(db,'kitchen','b'*32)
            revision=launcher.settings(db,'kitchen')[1]
        self.http('GET','/v1/device/assignment',f'Bearer {self.tablet}',displayed='none',extra=f'X-Wonderframed-Surface: home\r\nX-Wonderframed-Launcher-Revision: {revision}\r\n')
        data=self.request('GET','/v1/agent/deployments/'+'b'*32,self.agent)[1]
        self.assertEqual(data['status'],'pending')
        self.assertEqual(data['readiness']['phase'],'received')
        self.assertTrue(data['readiness']['awaiting_open'])
        self.assertFalse(data['readiness']['download_verified'])
        self.assertEqual(data['device']['surface']['mode'],'home')
        self.assertIsNotNone(data['device']['last_seen'])

    def test_visible_heartbeat_repairs_lost_acknowledgement_on_old_runtime(self):
        self.configure();self.upload();self.assign()
        self.assertEqual(self.request('GET','/v1/agent/deployments/'+'b'*32,self.agent)[1]['status'],'pending')
        self.http('GET','/v1/device/assignment',f'Bearer {self.tablet}',displayed='b'*32)
        result=self.request('GET','/v1/agent/deployments/'+'b'*32,self.agent)[1]
        self.assertEqual(result['status'],'active')
        self.assertIn('displayed',result['readiness']['stages'])
        self.assertFalse(result['readiness']['inner_rendered'])

    def test_batch_acknowledges_multiple_tiles_and_discards_superseded_reports(self):
        self.configure();self.upload();self.assign()
        with closing(registry.connect(self.db)) as db,db:
            launcher.bump(db,'kitchen');db.execute('UPDATE launcher_settings SET enabled=1 WHERE device_id="kitchen"');launcher.add(db,'kitchen','b'*32)
        self.upload({**self.payload,'id':'c'*32});self.assign('c'*32,'d'*32,'b'*32)
        reports=[{'id':'b'*32,'status':'active'},{'id':'d'*32,'status':'loading'},{'id':'f'*32,'status':'active'}]
        status,_,body=self.http('POST','/v1/device/report',f'Bearer {self.tablet}',data={'reports':reports})
        self.assertEqual(status,200)
        self.assertEqual(json.loads(body),{'accepted':2,'discarded':1})
        self.assertEqual(self.request('GET','/v1/agent/deployments/'+'b'*32,self.agent)[1]['status'],'active')
        self.assertEqual(self.request('GET','/v1/agent/deployments/'+'d'*32,self.agent)[1]['readiness']['phase'],'loading')

    def test_reopen_keeps_first_activation_and_recovery_uses_latest(self):
        self.configure(); self.upload(); self.assign()
        now = int(time.time() * 1000)
        for phase, at in [('loading', now-4000), ('active', now-3000),
                          ('failed', now-2000), ('loading', now-1000), ('active', now)]:
            status, _, _ = self.http('POST', '/v1/device/report', f'Bearer {self.tablet}',
                data={'reports': [{'id': 'b'*32, 'status': phase, 'event_time_ms': at}]})
            self.assertEqual(status, 200)
        result = self.request('GET', '/v1/agent/deployments/'+'b'*32, self.agent)[1]
        self.assertEqual(result['status'], 'active')
        self.assertEqual(result['readiness']['phase'], 'active')
        stages = result['readiness']['stages']
        self.assertEqual(stages['active']['first_observed_at'], progress.iso((now-3000)/1000))
        self.assertEqual(stages['active']['observed_at'], progress.iso(now/1000))
        self.assertEqual(stages['loading']['first_observed_at'], progress.iso((now-4000)/1000))
        self.assertTrue(stages['active']['first_observation_complete'])

    def test_unavailable_route_has_retry_after_and_does_not_reassign(self):
        self.configure()
        with patch.object(self.handler,'app_origin',None):
            status,headers,_=self.http('GET','/portal/apps?device=kitchen')
        self.assertEqual(status,503)
        self.assertIn(b'Retry-After: 2',headers)
        self.assertEqual(self.assignment(self.tablet)[1],{'url':None})

    def test_delayed_old_acknowledgement_cannot_erase_a_new_failure(self):
        self.configure();self.upload();self.assign()
        now=int(time.time()*1000)
        for phase,at in [('active',now-2000),('failed',now),('active',now-1000)]:
            self.assertEqual(self.http('POST','/v1/device/report',f'Bearer {self.tablet}',data={'reports':[{'id':'b'*32,'status':phase,'event_time_ms':at}]})[0],200)
        result=self.request('GET','/v1/agent/deployments/'+'b'*32,self.agent)[1]
        self.assertEqual(result['status'],'failed')
        self.assertEqual(result['readiness']['phase'],'failed')

    def test_explicit_assign_kind_preserves_household_label_on_update(self):
        self.configure();self.upload()
        with closing(registry.connect(self.db)) as db,db:
            launcher.bump(db,'kitchen');db.execute('UPDATE launcher_settings SET enabled=1 WHERE device_id="kitchen"')
        status,_,_=self.http('POST','/v1/agent/apps/'+self.identifier+'/assign',f'Bearer {self.agent}',data={'id':'b'*32,'current_id':None,'kind':'game'})
        self.assertEqual(status,202)
        with closing(registry.connect(self.db)) as db:
            self.assertEqual(launcher.manifest(db,'kitchen')['items'][0]['kind'],'game')
        self.upload({**self.payload,'id':'c'*32,'app_id':self.identifier})
        self.assign('c'*32,'d'*32,'b'*32)
        with closing(registry.connect(self.db)) as db:
            self.assertEqual(launcher.manifest(db,'kitchen')['items'][0]['kind'],'game')

    def test_probe_evidence_cannot_report_unapproved_origins_or_offline_apps(self):
        self.configure();self.upload();self.assign()
        status,_,_=self.http('POST','/v1/device/report',f'Bearer {self.tablet}',data={'reports':[{'id':'b'*32,'status':'api_fetched','api_origin':'https://evil.example.com'}]})
        self.assertEqual(status,400)
        self.assertEqual(self.http('POST','/v1/device/report',f'Bearer {self.other}',data={'id':'b'*32,'status':'active'})[0],409)


class OAuthNoticeTests(unittest.TestCase):
    setUp=oauth_fixture.AssistantOAuthTest.setUp
    http=oauth_fixture.AssistantOAuthTest.http
    approve=oauth_fixture.AssistantOAuthTest.approve
    code=oauth_fixture.AssistantOAuthTest.code
    token=oauth_fixture.AssistantOAuthTest.token

    def test_incomplete_and_completed_approvals_are_visible_without_secrets(self):
        code=self.code()
        with closing(registry.connect(self.db)) as db:
            self.assertIn('Waiting',assistant_oauth.connection_notice(db,'owner','tablet'))
            self.assertIsNone(assistant_oauth.connection_notice(db,'someone-else','tablet'))
        self.assertEqual(self.token(code)[0],200)
        with closing(registry.connect(self.db)) as db:
            self.assertIsNone(assistant_oauth.connection_notice(db,'owner','tablet'))

    def test_expired_exchange_shows_reconnect_guidance(self):
        self.code()
        with closing(registry.connect(self.db)) as db,db:
            db.execute('UPDATE assistant_oauth_attempts SET approved_at=?',(int(time.time())-121,))
            notice=assistant_oauth.connection_notice(db,'owner','tablet')
        self.assertIn('did not finish',notice)
        self.assertIn('start a new connection',notice)


class HostedProbeEvidenceTests(hosted_fixture.HostedTests):
    def test_hosted_response_signal_is_scoped_and_not_task_attestation(self):
        self.configure();self.upload();self.assign()
        status,_,_=self.http('POST','/v1/device/report',f'Bearer {self.tablet}',data={'reports':[
            {'id':'b'*32,'status':'inner_rendered'},
            {'id':'b'*32,'status':'api_fetched','api_origin':'https://api-v3.mbta.com'}]})
        self.assertEqual(status,200)
        result=self.request('GET','/v1/agent/deployments/'+'b'*32,self.agent)[1]
        self.assertTrue(result['readiness']['inner_rendered'])
        self.assertEqual(result['readiness']['api_fetches'][0]['origin'],'https://api-v3.mbta.com')
        self.assertEqual(result['readiness']['evidence'],'device_reported_not_task_attestation')
