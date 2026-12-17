"""QR lifetime, identity continuity, context privacy and narration acceptance checks."""
from contextlib import closing
from concurrent.futures import ThreadPoolExecutor
import json
import re
import secrets
import sqlite3
import time
import unittest
from unittest.mock import patch

from control_plane import onboarding, password_auth, portal_auth, registry, progress
from control_plane import test_registry, test_password_auth


class QrTests(unittest.TestCase):
    setUp = test_registry.RegistryPairingTest.setUp
    cli = test_registry.RegistryPairingTest.cli
    request = test_registry.RegistryPairingTest.request
    http = test_registry.RegistryPairingTest.http
    begin = test_registry.RegistryPairingTest.begin
    assignment = test_registry.RegistryPairingTest.assignment
    def test_qr_lifetime_replay_and_stable_polling(self):
        token = secrets.token_urlsafe(32)
        status, pairing = self.begin(token)
        self.assertEqual(status, 201)
        qr = pairing['pairing_token']
        self.assertRegex(qr, r'^[A-Za-z0-9_-]{43}$')
        self.assertNotIn(token, json.dumps(pairing))
        self.assertEqual(self.begin(token)[1]['pairing_token'], qr)
        scan = lambda: self.http('POST', '/v1/onboarding/scan', form={'code': qr})
        self.assertEqual(scan()[0], 200)
        with closing(registry.connect(self.db)) as db, db:
            scan_at = db.execute('SELECT scanned_at FROM onboarding_scans').fetchone()[0]
            self.assertNotIn(qr, str(db.execute('SELECT * FROM pairing_qr').fetchall()))
        self.assertEqual(scan()[0], 200)
        with closing(registry.connect(self.db)) as db, db:
            self.assertEqual(db.execute('SELECT scanned_at FROM onboarding_scans').fetchone()[0], scan_at)
            registry.claim_device(db, qr, 'Kitchen')
        self.assertEqual(scan()[0], 410)
        self.assertEqual(self.cli('claim', pairing['code'], 'Other').returncode, 2)
        self.assertEqual(self.assignment(token), (200, {'url': None}))

    def test_expired_qr_and_fallback_share_one_lifetime(self):
        token = secrets.token_urlsafe(32)
        _, pairing = self.begin(token)
        with closing(registry.connect(self.db)) as db, db:
            db.execute('UPDATE pairings SET expires_at=?', (int(time.time()) - 1,))
        self.assertEqual(self.http('POST', '/v1/onboarding/scan', form={'code': pairing['pairing_token']})[0], 410)
        self.assertEqual(self.cli('claim', pairing['pairing_token'], 'Kitchen').returncode, 2)
        self.assertNotEqual(self.begin(token)[1]['pairing_token'], pairing['pairing_token'])

    def test_qr_and_fallback_race_have_exactly_one_winner(self):
        _, pairing = self.begin(secrets.token_urlsafe(32))
        choices = ((pairing['pairing_token'], 'Kitchen'), (pairing['code'], 'Bedroom'))
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda choice: self.cli('claim', *choice).returncode, choices))
        self.assertEqual(sorted(results), [0, 2])

    def test_scan_rate_limit_and_expiry(self):
        for _ in range(60):
            self.assertEqual(self.http('POST', '/v1/onboarding/scan', form={'code': 'x'*43})[0], 410)
        self.assertEqual(self.http('POST', '/v1/onboarding/scan', form={'code': 'x'*43})[0], 429)
        with closing(registry.connect(self.db)) as db, db:
            db.execute('UPDATE onboarding_attempts SET at=?', (int(time.time())-601,))
        self.assertEqual(self.http('POST', '/v1/onboarding/scan', form={'code': 'x'*43})[0], 410)


class PhoneFlowTests(unittest.TestCase):
    setUp = test_password_auth.PasswordAccountsTest.setUp
    http = test_registry.RegistryPairingTest.http
    submit = test_password_auth.PasswordAccountsTest.submit

    def test_qr_signup_claim_context_and_first_screen(self):
        token = secrets.token_urlsafe(32)
        _, _, raw = self.http('POST', '/v1/device/pairing', 'Bearer ' + token)
        qr = json.loads(raw)['pairing_token']
        self.http('POST', '/v1/onboarding/scan', form={'code': qr})
        status, headers, _ = self.submit(code=qr)
        self.assertEqual(status, 303)
        self.assertIn(('/portal#code=' + qr).encode(), headers)
        session = re.search(rb'Set-Cookie: __Host-vibedash-session=([^;]+)', headers).group(1).decode()
        cookie = portal_auth.SESSION_COOKIE + '=' + session
        _, headers, page = self.http('GET', '/portal', cookie=cookie)
        self.assertIn(b"connect-src 'self'", headers)
        self.assertIn(b'data-room="Living room"', page)
        csrf = re.search(rb'name="csrf" value="([^"]+)"', page).group(1).decode()
        claim = {'csrf': csrf, 'code': qr, 'device': 'Living room', 'timezone': 'America/New_York', 'latitude': '42.36', 'longitude': '-71.06'}
        status, headers, page = self.http('POST', '/portal/claim', form=claim, cookie=cookie)
        self.assertEqual(status, 303)
        location = re.search(rb'Location: ([^\r\n]+)', headers).group(1).decode()
        status, _, page = self.http('GET', location, cookie=cookie)
        self.assertEqual(status, 200)
        self.assertIn(b'Living room paired.', page)
        with closing(registry.connect(self.db)) as db, db:
            device = db.execute('SELECT id FROM devices').fetchone()[0]
            row = db.execute('SELECT timezone,latitude,longitude,method,scanned_at FROM device_setup').fetchone()
            self.assertEqual(row[:4], ('America/New_York', 42.4, -71.1, 'qr'))
            self.assertIsNotNone(row[4])
            self.assertEqual(db.execute('SELECT COUNT(*) FROM agent_credentials').fetchone()[0], 0)
        runtime = json.dumps({'launcher_v1': True, 'android_sdk': 30, 'webview_version': '120.0', 'managed_apps_v1': True})
        self.http('GET', '/v1/device/assignment', 'Bearer '+token, displayed='none', extra='X-VibeDash-Runtime: '+runtime+'\r\n')
        with closing(registry.connect(self.db)) as db, db:
            self.assertTrue(db.execute('SELECT enabled FROM launcher_settings WHERE device_id=?', (device,)).fetchone()[0])
            registry.assign_device(db, device, 'https://example.com/board', 'a'*32)
            now = int(time.time())
            registry.record_heartbeat(db, device, 'a'*32, now)
            registry.record_heartbeat(db, device, 'a'*32, now+10)
            metrics = onboarding.metrics(db)
            self.assertEqual(metrics['completed_first_display'], 1)
            self.assertEqual(metrics['fallback_rate'], 0)
            self.assertEqual(db.execute('SELECT first_displayed_at FROM device_setup').fetchone()[0], now)
            self.assertEqual(metrics['pairing_approval_submissions_per_completed_pair'], 1)
            onboarding.displayed(db, device, 'a'*32, now + 7*86400)
            self.assertEqual(onboarding.metrics(db)['day7_first_tile_display_observations'], 1)
        self.assertEqual(self.http('POST', '/portal/claim', form=claim, cookie=cookie)[0], 400)

    def test_google_and_password_preserve_case_sensitive_qr(self):
        qr = 'aB_' + 'z'*40
        self.assertEqual(password_auth.destination({'code': qr}, 'https://registry.example'), '/portal#code='+qr)
        status, _, _ = self.http('POST', '/portal/login', form={'code': qr})
        self.assertEqual(status, 303)
        with closing(registry.connect(self.db)) as db:
            self.assertEqual(db.execute('SELECT pairing_code FROM portal_signins').fetchone()[0], qr)


class NarrationTests(unittest.TestCase):
    def test_offline_display_and_failed_update_do_not_claim_success(self):
        with closing(registry.connect(':memory:')) as db, db:
            db.execute('INSERT INTO devices VALUES (?,?,NULL)', ('kitchen', registry.token_hash('tablet')))
            registry.assign_device(db, 'kitchen', 'https://example.com/old', 'a'*32)
            now = int(time.time())
            registry.record_heartbeat(db, 'kitchen', 'a'*32, now)
            self.assertIn('on screen now', registry.deployment(db, 'kitchen')['status_message'])
            registry.assign_device(db, 'kitchen', 'https://example.com/new', 'b'*32)
            db.execute('UPDATE device_heartbeats SET last_seen=?', (now-120,))
            result = registry.deployment(db, 'kitchen')
            self.assertEqual(result['status'], 'pending')
            self.assertIn('offline since', result['status_message'])
            self.assertIn('when it reconnects', result['status_message'])
            self.assertNotIn('on screen now', registry.deployment(db, 'kitchen', 'a'*32)['status_message'])
            db.execute('UPDATE deployments SET status="failed" WHERE id=?', ('b'*32,))
            registry.record_heartbeat(db, 'kitchen', 'a'*32, now)
            self.assertIn('could not open', registry.deployment(db, 'kitchen')['status_message'])

    def test_context_validation_and_safe_repeated_migration(self):
        self.assertEqual(onboarding.context({}), (None, None, None))
        for fields in ({'timezone': 'Invalid/Zone'}, {'latitude': 'nan', 'longitude': '1'}, {'latitude': '1'}):
            with self.assertRaises(ValueError):
                onboarding.context(fields)
        with closing(registry.connect(':memory:')) as db:
            onboarding.initialize(db)
            onboarding.initialize(db)
