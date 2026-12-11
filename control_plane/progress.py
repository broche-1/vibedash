"""Device observations, kept separate from assignment intent and task attestation."""
from datetime import datetime, timezone
import re
import time

PHASES = {'received', 'loading', 'downloaded', 'verified', 'outer_loaded', 'inner_rendered', 'active', 'failed', 'api_fetched'}


def initialize(db):
    db.executescript('''
        CREATE TABLE IF NOT EXISTS deployment_observations (
            device_id TEXT NOT NULL, deployment_id TEXT NOT NULL, phase TEXT NOT NULL,
            observed_at INTEGER NOT NULL, received_at INTEGER NOT NULL,
            PRIMARY KEY(device_id,deployment_id,phase));
        CREATE TABLE IF NOT EXISTS deployment_api_observations (
            device_id TEXT NOT NULL, deployment_id TEXT NOT NULL, origin TEXT NOT NULL,
            observed_at INTEGER NOT NULL, received_at INTEGER NOT NULL,
            PRIMARY KEY(device_id,deployment_id,origin));
        CREATE TABLE IF NOT EXISTS device_surfaces (
            device_id TEXT PRIMARY KEY, mode TEXT NOT NULL, manifest_revision INTEGER,
            received_at INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS deployment_kinds (
            device_id TEXT NOT NULL, deployment_id TEXT NOT NULL, kind TEXT NOT NULL,
            PRIMARY KEY(device_id,deployment_id));
    ''')
    # Old rows retain only the latest observation; never label that as full history.
    columns = {row[1] for row in db.execute('PRAGMA table_info(deployment_observations)')}
    for name, definition in [('first_observed_at', 'REAL'), ('first_received_at', 'INTEGER'),
                             ('first_observation_complete', 'INTEGER NOT NULL DEFAULT 0')]:
        if name not in columns:
            db.execute(f'ALTER TABLE deployment_observations ADD COLUMN {name} {definition}')
    db.execute('''UPDATE deployment_observations
        SET first_observed_at=observed_at, first_received_at=received_at
        WHERE first_observed_at IS NULL''')


def iso(value):
    return datetime.fromtimestamp(value, timezone.utc).isoformat() if value is not None else None


def record(db, device_id, identifier, phase, observed_at=None, origin=None):
    now = int(time.time())
    if observed_at is None:
        observed_at = now
    if not isinstance(observed_at, (int,float)) or isinstance(observed_at, bool) or not 0 < observed_at <= now + 300:
        raise ValueError('Invalid device observation time.')
    if phase == 'api_fetched':
        db.execute('''INSERT INTO deployment_api_observations VALUES (?,?,?,?,?)
            ON CONFLICT(device_id,deployment_id,origin) DO UPDATE SET
            observed_at=MAX(observed_at,excluded.observed_at),received_at=excluded.received_at''',
            (device_id, identifier, origin, observed_at, now))
    else:
        db.execute('''INSERT INTO deployment_observations
            (device_id,deployment_id,phase,observed_at,received_at,
             first_observed_at,first_received_at,first_observation_complete)
            VALUES (?,?,?,?,?,?,?,1)
            ON CONFLICT(device_id,deployment_id,phase) DO UPDATE SET
            observed_at=MAX(observed_at,excluded.observed_at),received_at=excluded.received_at,
            first_observed_at=MIN(first_observed_at,excluded.first_observed_at),
            first_received_at=MIN(first_received_at,excluded.first_received_at)''',
            (device_id, identifier, phase, observed_at, now, observed_at, now))


def observation(db, device_id, now=None):
    now = now or int(time.time())
    row = db.execute('SELECT last_seen FROM device_heartbeats WHERE device_id=?', (device_id,)).fetchone()
    surface = db.execute('SELECT mode,manifest_revision,received_at FROM device_surfaces WHERE device_id=?', (device_id,)).fetchone()
    return {'status': 'unknown' if not row else 'online' if now-row[0] < 60 else 'offline',
            'last_seen': iso(row[0]) if row else None,
            'surface': {'mode': surface[0], 'manifest_revision': surface[1], 'reported_at': iso(surface[2])} if surface else {'mode':'unknown'}}


def describe(db, device_id, identifier):
    stages = {phase: {'observed_at': iso(observed), 'received_at': iso(received),
                      'first_observed_at': iso(first_observed), 'first_received_at': iso(first_received),
                      'first_observation_complete': bool(complete)}
              for phase, observed, received, first_observed, first_received, complete in db.execute(
                  '''SELECT phase,observed_at,received_at,first_observed_at,first_received_at,
                     first_observation_complete FROM deployment_observations
                     WHERE device_id=? AND deployment_id=?''', (device_id,identifier))}
    phases = ['queued','received','loading','downloaded','verified','outer_loaded','inner_rendered','active','displayed','failed']
    # Failures are only current if newer than the last successful render.
    candidates = {p for p in stages if p not in ('queued','received')} or set(stages)
    phase = max(candidates, key=lambda p:(stages[p]['observed_at'], phases.index(p) if p in phases else -1)) if stages else 'unknown'
    apis = [{'origin': origin, 'observed_at': iso(observed), 'received_at': iso(received)} for origin,observed,received in
            db.execute('SELECT origin,observed_at,received_at FROM deployment_api_observations WHERE device_id=? AND deployment_id=? ORDER BY origin', (device_id,identifier))]
    return {'phase': phase, 'stages': stages, 'awaiting_open': phase in ('queued','received'),
            'download_verified': 'verified' in stages, 'inner_rendered': 'inner_rendered' in stages,
            'api_fetches': apis, 'evidence': 'device_reported_not_task_attestation'}


def acknowledge_manifest(db, device_id, revision):
    current = db.execute('SELECT revision FROM launcher_settings WHERE device_id=? AND enabled=1', (device_id,)).fetchone()
    if not current or revision != str(current[0]):
        return None
    for identifier, in db.execute('SELECT deployment_id FROM launcher_items WHERE device_id=?', (device_id,)):
        if not db.execute('SELECT 1 FROM deployment_observations WHERE device_id=? AND deployment_id=? AND phase="received"', (device_id,identifier)).fetchone():
            record(db,device_id,identifier,'received')
    return current[0]


def surface(db, device_id, mode, displayed, revision):
    acknowledged = acknowledge_manifest(db,device_id,revision)
    enabled = db.execute('SELECT enabled FROM launcher_settings WHERE device_id=?', (device_id,)).fetchone()
    known = db.execute('SELECT displayed_id FROM device_heartbeats WHERE device_id=?',(device_id,)).fetchone()
    valid = ((mode == 'home' and displayed == 'none' and enabled and enabled[0])
             or (mode == 'experience' and known and known[0] == displayed and displayed != 'none')
             or (mode == 'idle' and displayed == 'none'))
    if valid:
        db.execute('INSERT INTO device_surfaces VALUES (?,?,?,?) ON CONFLICT(device_id) DO UPDATE SET mode=excluded.mode,manifest_revision=excluded.manifest_revision,received_at=excluded.received_at', (device_id,mode,acknowledged,int(time.time())))


def validate_report(data):
    if not isinstance(data, dict) or not re.fullmatch(r'[a-f0-9]{32}', str(data.get('id',''))) or data.get('status') not in PHASES:
        raise ValueError('Provide a deployment ID and a supported observation status.')
    if data.get('observed_at') is not None and (not isinstance(data['observed_at'], int) or isinstance(data['observed_at'], bool) or not 0 < data['observed_at'] <= int(time.time())+300):
        raise ValueError('Invalid device observation time.')
    milliseconds=data.get('event_time_ms')
    if milliseconds is not None and (not isinstance(milliseconds,int) or isinstance(milliseconds,bool) or not 0<milliseconds<=int(time.time()*1000)+300000):
        raise ValueError('Invalid device event time.')
    return data
