"""Additive QR credentials and private setup measurements; never log pairing secrets."""
import base64
import hashlib
import hmac
import re
import statistics
import time
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


def valid_code(value):
    return bool(re.fullmatch(r'[0-9A-Fa-f]{8}|[A-Za-z0-9_-]{43}', value))


def normalize(value):
    value = value.strip()
    return value.upper() if re.fullmatch(r'[0-9A-Fa-f]{8}', value) else value


def initialize(db):
    db.executescript("""
        CREATE TABLE IF NOT EXISTS onboarding_attempts (bucket TEXT NOT NULL, at INTEGER NOT NULL);
        CREATE INDEX IF NOT EXISTS onboarding_attempt_bucket ON onboarding_attempts(bucket,at);
        CREATE TABLE IF NOT EXISTS pairing_qr (
            qr_hash TEXT PRIMARY KEY, token_hash TEXT UNIQUE NOT NULL);
        CREATE TABLE IF NOT EXISTS onboarding_approvals (token_hash TEXT PRIMARY KEY, submissions INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS onboarding_scans (
            token_hash TEXT PRIMARY KEY, scanned_at INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS device_setup (
            device_id TEXT PRIMARY KEY, timezone TEXT, latitude REAL, longitude REAL,
            paired_at INTEGER NOT NULL, scanned_at INTEGER, method TEXT NOT NULL,
            first_displayed_at INTEGER, first_deployment_id TEXT, home_initialized INTEGER NOT NULL DEFAULT 0,
            approval_submissions INTEGER NOT NULL DEFAULT 1, day7_displayed_at INTEGER);
    """)
    db.execute('DELETE FROM onboarding_approvals WHERE token_hash NOT IN (SELECT token_hash FROM pairings)')
    db.execute('DELETE FROM pairing_qr WHERE token_hash NOT IN (SELECT token_hash FROM pairings)')
    db.execute('DELETE FROM onboarding_scans WHERE token_hash NOT IN (SELECT token_hash FROM pairings)')


def qr_token(db, token, code, digest):
    # Stable for one pairing lifetime, unpredictable without the tablet credential.
    expires = db.execute('SELECT expires_at FROM pairings WHERE token_hash=?', (digest,)).fetchone()[0]
    raw = base64.urlsafe_b64encode(hmac.new(token.encode(), f'pair:{code}:{expires}'.encode(), hashlib.sha256).digest()).decode().rstrip('=')
    db.execute('INSERT OR REPLACE INTO pairing_qr VALUES (?,?)', (hashlib.sha256(raw.encode()).hexdigest(), digest))
    return raw


def resolve(db, code):
    if len(code) == 43:
        return db.execute('SELECT p.token_hash FROM pairings p JOIN pairing_qr q ON q.token_hash=p.token_hash WHERE q.qr_hash=? AND p.expires_at>?',
                          (hashlib.sha256(code.encode()).hexdigest(), int(time.time()))).fetchone()
    return db.execute('SELECT token_hash FROM pairings WHERE code=? AND expires_at>?', (normalize(code), int(time.time()))).fetchone()


def context(form):
    zone = form.get('timezone', '')
    if zone:
        try:
            ZoneInfo(zone)
        except (ZoneInfoNotFoundError, ValueError):
            raise ValueError('Choose a valid timezone.')
    lat = lon = None
    if form.get('latitude') or form.get('longitude'):
        try:
            lat, lon = float(form['latitude']), float(form['longitude'])
            if not (-90 <= lat <= 90 and -180 <= lon <= 180):
                raise ValueError()
        except (KeyError, ValueError):
            raise ValueError('Location could not be read. Skip location and try again.')
        lat, lon = round(lat, 1), round(lon, 1)
    return zone or None, lat, lon


def paired(db, device_id, digest, code, settings):
    scan = db.execute('SELECT scanned_at FROM onboarding_scans WHERE token_hash=?', (digest,)).fetchone()
    db.execute('INSERT INTO device_setup (device_id,timezone,latitude,longitude,paired_at,scanned_at,method) VALUES (?,?,?,?,?,?,?)',
               (device_id, *settings, int(time.time()), scan[0] if scan else None, 'qr' if len(code) == 43 else 'code'))
    approvals = db.execute('SELECT submissions FROM onboarding_approvals WHERE token_hash=?', (digest,)).fetchone()
    db.execute('UPDATE device_setup SET approval_submissions=? WHERE device_id=?', (approvals[0] if approvals else 1, device_id))
    db.execute('DELETE FROM onboarding_approvals WHERE token_hash=?', (digest,))
    db.execute('DELETE FROM pairing_qr WHERE token_hash=?', (digest,))
    db.execute('DELETE FROM onboarding_scans WHERE token_hash=?', (digest,))


def displayed(db, device_id, identifier, now):
    if identifier:
        db.execute('UPDATE device_setup SET day7_displayed_at=? WHERE device_id=? AND first_deployment_id=? AND first_displayed_at<=? AND first_displayed_at>? AND day7_displayed_at IS NULL', (now, device_id, identifier, now-7*86400, now-8*86400))
        db.execute('UPDATE device_setup SET first_displayed_at=?,first_deployment_id=? WHERE device_id=? AND first_displayed_at IS NULL', (now, identifier, device_id))


def allow_attempt(db, action, address):
    now = int(time.time())
    db.execute('DELETE FROM onboarding_attempts WHERE at<=?', (now - 600,))
    # Hash addresses and cap global volume; failed guesses never create setup rows.
    buckets = ((action + ':ip:' + hashlib.sha256(address.encode()).hexdigest(), 60), (action + ':global', 1000))
    if any(db.execute('SELECT COUNT(*) FROM onboarding_attempts WHERE bucket=?', (key,)).fetchone()[0] >= limit for key, limit in buckets):
        return False
    db.executemany('INSERT INTO onboarding_attempts VALUES (?,?)', [(key, now) for key, _ in buckets])
    return True


def metrics(db):
    rows = db.execute('SELECT scanned_at,paired_at,method,first_displayed_at FROM device_setup').fetchall()
    samples = sorted(displayed - scan for scan, _, _, displayed in rows if scan is not None and displayed is not None and displayed >= scan)
    def percentile(fraction):
        import math
        return samples[max(0, math.ceil(fraction * len(samples)) - 1)] if samples else None
    total_approvals, day7 = db.execute('SELECT SUM(approval_submissions), COUNT(day7_displayed_at) FROM device_setup').fetchone()
    picks = dict(db.execute('SELECT starter_key,COUNT(*) FROM starter_assignments GROUP BY starter_key'))
    first_templates = db.execute('''SELECT COUNT(*) FROM device_setup s JOIN starter_assignments a
        ON a.device_id=s.device_id AND a.deployment_id=s.first_deployment_id''').fetchone()[0]
    return {'starter_pick_distribution': picks, 'first_displays_from_starters': first_templates, 'setups': len(rows), 'completed_first_display': len(samples),
            'scan_to_first_display_seconds': {'median': statistics.median(samples) if samples else None, 'p90': percentile(.9)},
            'fallback_rate': sum(method == 'code' for _, _, method, _ in rows) / len(rows) if rows else None,
            'pairing_approval_submissions_per_completed_pair': total_approvals / len(rows) if rows else None,
            'day7_first_tile_display_observations': day7,
            'limitations': 'Scan starts when the phone opens the link. First display is a tablet heartbeat, not task verification. Approval submissions count server requests, not every physical tap. Account and location permission taps are not counted. Legacy QR scans using short codes count with fallback entries. Starter picks count approved assignments, with retries deduplicated. Agent funnel metrics require later phases; day-7 observations are not proof of continuous display.'}




def first_screen(db, device_id):
    """Agent guidance only: suggestions never assign content or confer consent."""
    device = db.execute('SELECT url FROM devices WHERE id=?', (device_id,)).fetchone()
    if not device or device[0]:
        return None
    if db.execute('SELECT 1 FROM deployments WHERE device_id=? AND status!="deleted" LIMIT 1', (device_id,)).fetchone():
        return None
    return {
        'needs_first_screen': True,
        'next_action': 'After verifying the tablet identity and connection, proactively offer two relevant starter ideas that need no extra accounts, such as games, learning or art. Use calendar or other systems only if you already have authorized access; do not send the owner to link another account during setup. Ask which one to try; do not stop at a connected message or ask an empty what-now question. Read the agent guide, ask only essential questions, preview the chosen idea and obtain approval before assigning. Confirm fresh display evidence afterward. Do not repeat the offer if the owner declines.',
        'starters': [
            {'title': 'Today Board', 'description': 'Time, focus and simple local checklists; no calendar connection', 'brief_url': 'https://vibedash-phi.vercel.app/starter-briefs/family.md'},
            {'title': 'Family Arcade', 'description': 'Simple touch games to try together', 'brief_url': 'https://vibedash-phi.vercel.app/starter-briefs/arcade.md'},
            {'title': 'Living Portrait', 'description': 'A chosen photo or subtle artwork loop', 'brief_url': 'https://vibedash-phi.vercel.app/starter-briefs/portrait.md'},
        ],
        'guide_url': 'https://vibedash-phi.vercel.app/agent-guide',
        'publishing_requires_owner_approval': True,
    }


if __name__ == '__main__':
    import argparse
    import json
    from pathlib import Path
    import sqlite3
    parser = argparse.ArgumentParser(description='Read private onboarding measurements from a registry database.')
    parser.add_argument('--db', required=True)
    args = parser.parse_args()
    with sqlite3.connect(Path(args.db).resolve().as_uri() + '?mode=ro', uri=True) as db:
        print(json.dumps(metrics(db), indent=2))
