from contextlib import closing
import json
import os
import secrets
import time
import unittest
from unittest.mock import patch
from urllib.parse import urlencode
from control_plane import registry, agent_connect, assistant_oauth, onboarding, test_assistant_oauth


class OnboardingGuidanceTest(unittest.TestCase):
    http = test_assistant_oauth.AssistantOAuthTest.http
    request = test_assistant_oauth.AssistantOAuthTest.request

    def setUp(self):
        test_assistant_oauth.AssistantOAuthTest.setUp(self)
        patch.dict(os.environ, {'WONDERFRAMED_OAUTH_CLIENTS': json.dumps({'muse-test': {'name': 'Muse', 'redirect_uris': ['https://connector.example/callback']}})}).start()
        with closing(registry.connect(self.db)) as db, db:
            db.execute('INSERT INTO devices VALUES (?,?,NULL)', ('living', registry.token_hash('living-device')))
            db.execute('INSERT INTO device_owners VALUES (?,?,?)', ('living', 'owner', 'Living room'))

    def consent(self):
        status, _, body = self.http('GET', '/oauth/authorize?' + urlencode(self.params), cookie=self.cookie)
        self.assertEqual(status, 200)
        return body.decode()

    def test_recent_setup_preselects_intended_tablet_with_multiple_owned_devices(self):
        with closing(registry.connect(self.db)) as db, db:
            agent_connect.create(db, 'living', 'muse', int(time.time()))
        page = self.consent()
        self.assertIn('<option value="living" selected>Living room</option>', page)
        self.assertNotIn('<option value="tablet" selected>', page)
        self.assertIn('full tablet access', page)
        self.assertIn('read tablet content', page)
        self.assertIn('Access expires after 30 days', page)

    def test_missing_expired_foreign_or_ambiguous_hint_requires_explicit_choice(self):
        self.assertIn('Choose your tablet', self.consent())
        with closing(registry.connect(self.db)) as db, db:
            agent_connect.create(db, 'living', 'muse', int(time.time())-601)
        self.assertIn('Choose your tablet', self.consent())
        with closing(registry.connect(self.db)) as db, db:
            db.execute('INSERT INTO devices VALUES (?,?,NULL)', ('foreign', registry.token_hash('foreign')))
            db.execute('INSERT INTO device_owners VALUES (?,?,?)', ('foreign', 'another-owner', 'Private tablet'))
            agent_connect.create(db, 'foreign', 'muse', int(time.time()))
        page = self.consent()
        self.assertIn('Choose your tablet', page)
        self.assertNotIn('Private tablet', page)
        with closing(registry.connect(self.db)) as db, db:
            agent_connect.create(db, 'tablet', 'muse', int(time.time()))
            agent_connect.create(db, 'living', 'muse', int(time.time()))
        self.assertIn('Choose your tablet', self.consent())

    def test_muse_handoff_uses_registered_id_and_guides_first_screen(self):
        with closing(registry.connect(self.db)) as db, db:
            identifier = agent_connect.create(db, 'living', 'muse', int(time.time()))
        status, _, page = self.http('GET', '/portal/assistant/'+identifier, cookie=self.cookie)
        self.assertEqual(status, 200)
        self.assertIn(b'<code>muse-test</code>', page)
        self.assertIn(b'After connecting, call GET /v1/agent/device', page)
        self.assertIn(b'proactively suggest two', page)
        self.assertIn(b'device ID living', page)
        self.assertNotIn(b'Legacy connection approval', page)
        self.assertIn(b'Connecting alone is not permission to publish', page)

    def test_device_read_gives_first_screen_guidance_only_for_empty_tablet(self):
        with closing(registry.connect(self.db)) as db, db:
            token = registry.issue_agent_token(db, 'living')
        status, payload = self.request('GET', '/v1/agent/device', token)
        self.assertEqual(status, 200)
        self.assertTrue(payload['onboarding']['needs_first_screen'])
        self.assertTrue(payload['onboarding']['publishing_requires_owner_approval'])
        self.assertEqual(payload['deployment'], None)
        with closing(registry.connect(self.db)) as db, db:
            registry.assign_device(db, 'living', 'https://example.com/board', 'c'*32)
        self.assertNotIn('onboarding', self.request('GET', '/v1/agent/device', token)[1])
        with closing(registry.connect(self.db)) as db:
            self.assertIsNone(onboarding.first_screen(db, 'tablet'))
