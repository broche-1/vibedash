"""Private single-file app releases. Uploaded code never executes on the portal origin."""
from hashlib import sha256
from html.parser import HTMLParser
import json
import re

if __package__:
    from . import hosted
else:
    import hosted

MAX_HTML_BYTES = 1024 * 1024
BODY_LIMIT = 2 * 1024 * 1024
DEVICE_QUOTA = 16 * 1024 * 1024
REGISTRY_QUOTA = 128 * 1024 * 1024
RELEASE_LIMIT = 64
LIFETIME_RELEASE_LIMIT = 2048
MIN_WEBVIEW_MAJOR = 120
DEVICE_PATH = '/v1/device/apps/'
# Preview has an opaque origin; tablet rendering uses a unique, intercepted HTTPS origin.
POLICY = ("default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
          "img-src data: blob:; media-src data: blob:; font-src data:; connect-src 'none'; "
          "worker-src 'none'; frame-src 'none'; object-src 'none'; base-uri 'none'; "
          "form-action 'none'; sandbox allow-scripts; frame-ancestors 'self'")


BOOTSTRAP = "(function(){['RTCPeerConnection','webkitRTCPeerConnection','mozRTCPeerConnection','RTCIceGatherer','RTCIceTransport','RTCDtlsTransport','WebTransport','ShadowRealm'].forEach(function(name){Object.defineProperty(window,name,{value:undefined,writable:false,configurable:false});});})();"


def render_html(html):
    # First executable script in a fresh document; no app can retain a networking constructor.
    return "<!doctype html><script>" + BOOTSTRAP + "</script>\n" + html


def initialize(db):
    db.executescript('''
        CREATE TABLE IF NOT EXISTS app_releases (
            device_id TEXT NOT NULL, id TEXT NOT NULL, app_id TEXT NOT NULL,
            title TEXT NOT NULL, html TEXT NOT NULL, digest TEXT NOT NULL,
            size INTEGER NOT NULL, archived INTEGER NOT NULL DEFAULT 0, original_title TEXT NOT NULL,
            PRIMARY KEY(device_id, id));
        CREATE TABLE IF NOT EXISTS app_tombstones (
            device_id TEXT NOT NULL, id TEXT NOT NULL, PRIMARY KEY(device_id,id));
        CREATE TABLE IF NOT EXISTS app_verifications (
            device_id TEXT NOT NULL, release_id TEXT NOT NULL, report TEXT NOT NULL,
            PRIMARY KEY(device_id, release_id));
        CREATE TABLE IF NOT EXISTS device_runtimes (
            device_id TEXT PRIMARY KEY, runtime TEXT NOT NULL);
    ''')


class PackageParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.errors = set()
        self.has_body = False

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == 'body':
            self.has_body = True
        if tag in ('iframe', 'frame', 'frameset', 'object', 'embed', 'base', 'form'):
            self.errors.add('Remove frames, embeds, base URLs, and forms; this release must be self-contained.')
        if tag == 'meta' and attrs.get('http-equiv', '').lower() in ('refresh', 'content-security-policy'):
            self.errors.add('Remove refresh and Content-Security-Policy meta tags; Wonderframed supplies isolation.')
        if tag == 'script' and (attrs.get('src') or attrs.get('type', '').lower() in ('module', 'importmap')):
            self.errors.add('Use inline classic JavaScript, without external scripts, modules, or import maps.')
        if tag == 'link' and attrs.get('href'):
            self.errors.add('Inline styles, fonts, and icons instead of link dependencies.')
        for key, value in attrs.items():
            if key in ('src', 'poster', 'background', 'xlink:href') and value and not value.startswith(('data:', '#')):
                self.errors.add('Embed assets as data URLs; external and relative asset URLs are not supported.')
            if key in ('srcset', 'ping') and value:
                self.errors.add('Remove srcset and ping dependencies.')
        if tag == 'a' and attrs.get('href', '').strip() and not attrs['href'].startswith('#'):
            self.errors.add('Remove external navigation; keep navigation inside the app.')

    handle_startendtag = handle_starttag


def validate(html):
    if not isinstance(html, str) or not html.strip():
        raise ValueError('Provide a complete HTML document.')
    size = len(html.encode('utf-8'))
    if size > MAX_HTML_BYTES:
        raise ValueError('An app is limited to 1 MiB of UTF-8 HTML.')
    parser = PackageParser()
    parser.feed(html)
    if not parser.has_body:
        parser.errors.add('Include an explicit body element.')
    # This is a helpful dependency check, not the security boundary. CSP + native request blocking enforce isolation.
    if re.search(r'@import\b|url\(\s*[\"\']?\s*(?:https?:|//|[./])', html, re.I):
        parser.errors.add('Inline CSS dependencies; network and relative URLs are blocked.')
    if parser.errors:
        raise ValueError(' '.join(sorted(parser.errors)))
    return {'status': 'validated', 'checks': ['single_file', 'embedded_assets', 'bounded_size'],
            'limitations': ['Does not execute JavaScript or verify gameplay.',
                            'Network, frames, forms, workers, and navigation are blocked.',
                            'Browser preview has no persistent storage; test saves on the tablet.']}


def metadata(row):
    identifier, app_id, title, digest, size, archived = row
    return {'id': identifier, 'app_id': app_id, 'title': title, 'sha256': digest,
            'size': size, 'archived': bool(archived), 'network': 'none',
            'validation': {'status': 'validated', 'task_verified': False}}


def find(db, device_id, identifier):
    row = db.execute('SELECT id, app_id, title, digest, size, archived FROM app_releases WHERE device_id=? AND id=?',
                     (device_id, identifier)).fetchone()
    if not row:
        return None
    result = metadata(row)
    result.update(hosted.details(db, device_id, identifier))
    verification = db.execute('SELECT report FROM app_verifications WHERE device_id=? AND release_id=?', (device_id, identifier)).fetchone()
    if verification:
        result['task_verification'] = json.loads(verification[0])
        result['validation']['task_verified'] = True
    return result


def save(db, device_id, identifier, app_id, title, html):
    validation = validate(html)
    if not isinstance(title, str) or not 1 <= len(title.strip()) <= 80 or not title.isprintable():
        raise ValueError('Use a printable title of 1–80 characters.')
    title = title.strip()
    digest = sha256(html.encode('utf-8')).hexdigest()
    old = find(db, device_id, identifier)
    if old:
        original_title = db.execute('SELECT original_title FROM app_releases WHERE device_id=? AND id=?', (device_id, identifier)).fetchone()[0]
        if (old['app_id'], original_title, old['sha256']) != (app_id, title, digest):
            raise FileExistsError('This release ID already has a different app, title, or content.')
        return old
    if db.execute('SELECT 1 FROM app_tombstones WHERE device_id=? AND id=?', (device_id, identifier)).fetchone():
        raise FileExistsError('This release ID was deleted. Use a new ID to preserve immutable release URLs.')
    if db.execute('SELECT 1 FROM deployments WHERE device_id=? AND id=?', (device_id, identifier)).fetchone():
        raise FileExistsError('This ID is already used by a deployment.')
    size = len(html.encode('utf-8'))
    count, total = db.execute('SELECT COUNT(*), COALESCE(SUM(size),0) FROM app_releases WHERE device_id=?', (device_id,)).fetchone()
    global_total = db.execute('SELECT COALESCE(SUM(size),0) FROM app_releases').fetchone()[0]
    retired = db.execute('SELECT COUNT(*) FROM app_tombstones WHERE device_id=?', (device_id,)).fetchone()[0]
    if count + retired >= LIFETIME_RELEASE_LIMIT:
        raise OverflowError('Device release history limit reached; contact the operator.')
    if count >= RELEASE_LIMIT or total + size > DEVICE_QUOTA or global_total + size > REGISTRY_QUOTA:
        raise OverflowError('App storage quota reached. Delete unused draft releases or contact the operator.')
    db.execute('INSERT INTO app_releases VALUES (?,?,?,?,?,?,?,0,?)', (device_id, identifier, app_id, title, html, digest, size, title))
    result = find(db, device_id, identifier)
    result['validation'] = {**validation, 'task_verified': False}
    return result


def runtime(db, device_id):
    row = db.execute('SELECT runtime FROM device_runtimes WHERE device_id=?', (device_id,)).fetchone()
    return json.loads(row[0]) if row else None


def record_runtime(db, device_id, value):
    if not value or len(value) > 1024:
        return
    try:
        data = json.loads(value)
        if (not isinstance(data, dict) or not isinstance(data.get('android_sdk'), int)
                or not isinstance(data.get('webview_version'), str) or len(data['webview_version']) > 80
                or not isinstance(data.get('managed_apps_v1'), bool)):
            return
        clean = {k: data[k] for k in ('android_sdk', 'webview_version', 'managed_apps_v1')}
        if data.get('remote_switch_v1') is True:
            clean['remote_switch_v1'] = True
        clean['launcher_v1'] = data.get('launcher_v1') is True
        clean['deployment_observations_v1'] = data.get('deployment_observations_v1') is True
        clean['hosted_probe_v1'] = data.get('hosted_probe_v1') is True
        version = data.get('vibedash_version', 'unknown')
        if isinstance(version, str) and len(version) <= 40 and version.isprintable():
            clean['vibedash_version'] = version
        db.execute('INSERT INTO device_runtimes VALUES (?,?) ON CONFLICT(device_id) DO UPDATE SET runtime=excluded.runtime',
                   (device_id, json.dumps(clean)))
    except (ValueError, TypeError):
        return


def capabilities():
    return {
        # Bump when the agent contract changes, independently of Android releases.
        'capabilities_version': 2,
        'discovery': 'Refresh GET /v1/agent/capabilities before configuration, after updates and before reporting a missing feature. Check runtime separately.',
        'household': {
            'endpoint': '/v1/agent/household', 'permissions': 'equal_parent_management',
            'actions': ['invite', 'rename'], 'invite_ttl_seconds': 86400, 'single_use': True,
            'rename': 'See rename_tablet. Read device_id and device_name from GET /v1/agent/device first.',
        },
        'launcher': {'version': 1, 'minimum_vibedash_version': '0.3.0', 'endpoint': '/v1/agent/launcher',
            'actions': ['enable', 'add', 'edit', 'remove', 'set_pin', 'switch'],
            'switch': {'requires': 'runtime.remote_switch_v1', 'required': ['revision', 'target'], 'target': 'visible tile ID or home'},
            'startup': 'home', 'pin_digits': 6, 'pin_unlock': 'native tablet keypad',
            'configuration': 'Agent-managed with household authorization; never echo or invent a tablet PIN.'}, 'managed_apps': {'version': 1, 'format': 'single_html', 'max_html_bytes': MAX_HTML_BYTES,
            'max_json_bytes': BODY_LIMIT, 'max_releases_per_device': RELEASE_LIMIT,
            'device_storage_bytes': DEVICE_QUOTA, 'registry_html_storage_bytes': REGISTRY_QUOTA,
            'max_lifetime_releases': LIFETIME_RELEASE_LIMIT, 'network': 'none', 'inline_scripts': True,
            'storage': 'local_per_app_on_tablet', 'offline': 'after_verified_download',
            'minimum_webview_major': MIN_WEBVIEW_MAJOR, 'minimum_vibedash_version': '0.2.1',
            'upload': 'POST /v1/agent/apps', 'list': 'GET /v1/agent/apps',
            'assign': 'POST /v1/agent/apps/{release_id}/assign',
            'preview': 'Sign in to preview_url; upload does not assign or replace the screen.',
            'verification': 'Package checks are not execution or task verification; active means rendered.'}}


class HandlerMixin:
    """Integrated with registry auth, transactions, and deployment semantics."""
    def dispatch_apps(self, method):
        from urllib.parse import urlsplit, parse_qs
        route = urlsplit(self.path).path
        if hosted.dispatch(self, method):
            return True
        if route.startswith('/v1/agent/apps') or route == '/v1/agent/capabilities':
            self.app_agent(method, route)
            return True
        if route.startswith(DEVICE_PATH):
            if method != 'GET':
                self.send_error(405)
            else:
                self.app_device(route[len(DEVICE_PATH):])
            return True
        if route in ('/portal/apps', '/portal/apps/preview', '/portal/apps/content'):
            if method == 'GET':
                if self.app_origin is None:
                    self.send_error(503, 'Managed apps require the customer registry.')
                else:
                    try:
                        params = parse_qs(urlsplit(self.path).query, max_num_fields=8)
                    except ValueError:
                        self.send_error(400)
                        return True
                    self.app_portal(route, params)
            else:
                self.send_error(405)
            return True
        if route in ('/portal/app-upload', '/portal/app-assign', '/portal/app-rename', '/portal/app-archive', '/portal/app-delete', '/portal/app-verify'):
            if method == 'POST':
                self.app_portal_submit(route)
            else:
                self.send_error(405)
            return True
        return False

    def app_capabilities(self):
        if __package__:
            from . import feedback, starter_setup
        else:
            import feedback, starter_setup
        return {
            **capabilities(),
            'rename_tablet': {
                'method': 'POST', 'path': '/v1/agent/household', 'action': 'rename',
                'required': ['device_id', 'current_name', 'new_name'], 'max_length': 60, 'shared': True,
            },
            'feedback': feedback.capabilities(),
            'starter_screens': starter_setup.capabilities(),
            'deployment_observations': {
                'version': 1, 'home': 'health.surface', 'stages': 'deployment.readiness',
                'requires_runtime': '0.3.5', 'evidence': 'Transport/render observations do not attest task correctness.',
            },
            'hosted_apps': hosted.capabilities(self.hosted_config),
        }

    def app_release_url(self, db, device_id, identifier):
        return hosted.release_url(db, self.hosted_config, device_id, identifier) or self.app_origin + DEVICE_PATH + identifier

    def app_result(self, device_id, result):
        from urllib.parse import urlencode
        if result.get('delivery') == 'hosted':
            with self.app_connect() as db:
                result = {**result, 'url': self.app_release_url(db, device_id, result['id']),
                          'privacy': 'Anyone with the private app link can open it. Do not embed secrets.'}
        return {**result, 'preview_url': self.app_origin + '/portal/apps/preview?' + urlencode({'device': device_id, 'id': result['id']}),
                'source_url': self.app_origin + '/v1/agent/apps/' + result['id'] + '/source'}

    def app_agent(self, method, route):
        if self.app_origin is None:
            self.send_json(503, {'error': 'Managed apps require a configured HTTPS customer registry.'})
            return
        token = self.bearer_token()
        with self.app_connect() as db:
            row = db.execute('SELECT device_id FROM agent_credentials WHERE token_hash=?', (self.app_hash(token or ''),)).fetchone()
        if not token or not row:
            self.send_json(401, {'error': 'A connected device-scoped agent credential is required.'})
            return
        device_id = row[0]
        match = re.fullmatch(r'/v1/agent/apps/([a-f0-9]{32})(?:/(assign|source|archive|verify))?', route)
        try:
            if getattr(self, 'connection', None) is not None:
                self.connection.settimeout(20)
            request_data = self.json_object(BODY_LIMIT if route == '/v1/agent/apps' else 8192) if method == 'POST' else None
            with self.app_connect() as db, db:
                db.execute('BEGIN IMMEDIATE' if method != 'GET' else 'BEGIN')
                # Revocation/unpairing during an upload must take effect before the write.
                if not db.execute('SELECT 1 FROM agent_credentials WHERE token_hash=? AND device_id=?',
                                  (self.app_hash(token), device_id)).fetchone():
                    self.send_json(401, {'error': 'Agent access was revoked.'})
                    return
                if route == '/v1/agent/capabilities' and method == 'GET':
                    self.send_json(200, {**self.app_capabilities(), 'runtime': runtime(db, device_id)})
                    return
                if route == '/v1/agent/apps' and method == 'GET':
                    rows = db.execute('SELECT id,app_id,title,digest,size,archived FROM app_releases WHERE device_id=? ORDER BY rowid DESC', (device_id,)).fetchall()
                    self.send_json(200, {'apps': [self.app_result(device_id, find(db, device_id, r[0])) for r in rows]})
                    return
                if route == '/v1/agent/apps' and method == 'POST':
                    data = request_data
                    identifier = data.get('id')
                    app_id = data.get('app_id', identifier)
                    if not all(isinstance(i, str) and re.fullmatch('[a-f0-9]{32}', i) for i in (identifier, app_id)):
                        raise ValueError('Provide id and optional app_id as 32 lowercase hexadecimal characters.')
                    delivery, origins = hosted.validate_request(db, self.hosted_config, device_id, identifier, app_id, data)
                    result = save(db, device_id, identifier, app_id, data.get('title'), data.get('html'))
                    hosted.save(db, self.hosted_config, device_id, identifier, delivery, origins)
                    result.update(hosted.details(db, device_id, identifier))
                    if delivery == 'hosted':
                        result['validation']['limitations'] = hosted.capabilities(self.hosted_config)['limitations']
                    status = 201
                elif match:
                    identifier, action = match.groups()
                    result = find(db, device_id, identifier)
                    if not result:
                        self.send_json(404, {'error': 'Unknown app release.'})
                        return
                    if method == 'GET' and action == 'source':
                        html = db.execute('SELECT html FROM app_releases WHERE device_id=? AND id=?', (device_id, identifier)).fetchone()[0]
                        self.send_body(200, 'text/plain; charset=utf-8', html.encode())
                        return
                    if method == 'GET' and action is None:
                        status = 200
                    elif method == 'POST' and action == 'assign':
                        data = request_data
                        result = self.app_assign(db, device_id, identifier, data)
                        self.send_json(202, result)
                        return
                    elif method == 'POST' and action == 'verify':
                        data = request_data
                        self.app_verify(db, device_id, identifier, data, 'assistant')
                        result = find(db, device_id, identifier)
                        status = 200
                    elif method == 'POST' and action == 'archive':
                        data = request_data
                        if not isinstance(data.get('archived'), bool):
                            raise ValueError('Provide archived as true or false.')
                        db.execute('UPDATE app_releases SET archived=? WHERE device_id=? AND id=?', (int(data['archived']), device_id, identifier))
                        result = find(db, device_id, identifier)
                        status = 200
                    elif method == 'DELETE' and action is None:
                        self.app_delete(db, device_id, identifier)
                        self.send_json(200, {'deleted': identifier})
                        return
                    else:
                        self.send_error(405)
                        return
                else:
                    self.send_error(404)
                    return
            self.send_json(status, self.app_result(device_id, result))
        except (ValueError, UnicodeError, TimeoutError) as error:
            self.send_json(400, {'error': str(error) or 'Invalid app request.'})
        except FileExistsError as error:
            self.send_json(409, {'error': str(error)})
        except OverflowError as error:
            self.send_json(507, {'error': str(error)})

    def app_verify(self, db, device_id, identifier, data, reporter):
        from datetime import datetime, timezone
        import time
        checks = data.get('checks')
        allowed = {'launch', 'touch', 'complete_task', 'sound', 'reload', 'saves', 'offline'}
        if (data.get('environment') != 'target_device' or not isinstance(checks, list)
                or not 3 <= len(checks) <= len(allowed) or any(not isinstance(c, str) or c not in allowed for c in checks)
                or not {'launch', 'touch', 'complete_task'}.issubset(checks)):
            raise ValueError('Report target_device checks including launch, touch, and complete_task. Never mark browser preview as tablet verification.')
        if hosted.details(db, device_id, identifier)['delivery'] == 'hosted' and {'saves', 'offline'}.intersection(checks):
            raise ValueError('Connected apps do not support persistent saves or offline reopening.')
        url = self.app_release_url(db, device_id, identifier)
        displayed = db.execute("""SELECT d.url FROM device_heartbeats h JOIN deployments d
            ON d.device_id=h.device_id AND d.id=h.displayed_id
            WHERE h.device_id=? AND h.last_seen>?""", (device_id, int(time.time())-60)).fetchone()
        if not displayed or displayed[0] != url:
            raise ValueError('This release must be reported on screen by the online tablet before recording a task check.')
        report = {'reported_by': reporter, 'reported_at': datetime.now(timezone.utc).isoformat(),
                  'checks': sorted(set(checks)), 'environment': 'target_device', 'runtime': runtime(db, device_id),
                  'kind': 'attestation_not_automated_certification'}
        db.execute('INSERT INTO app_verifications VALUES (?,?,?) ON CONFLICT(device_id,release_id) DO UPDATE SET report=excluded.report',
                   (device_id, identifier, json.dumps(report)))

    def app_delete(self, db, device_id, identifier):
        url = self.app_release_url(db, device_id, identifier)
        protected = {row[0] for row in db.execute('SELECT url FROM devices WHERE id=?', (device_id,))}
        protected.update(row[0] for row in db.execute("""SELECT d.url FROM device_heartbeats h JOIN deployments d
            ON d.device_id=h.device_id AND d.id=h.displayed_id WHERE h.device_id=?""", (device_id,)))
        protected.update(row[0] for row in db.execute('SELECT url FROM deployments WHERE device_id=? AND status="active" ORDER BY rowid DESC LIMIT 1', (device_id,)))
        current = self.app_current(db, device_id)
        if current:
            protected.update(row[0] for row in db.execute('SELECT url FROM deployments WHERE device_id=? AND status="active" AND id!=? ORDER BY rowid DESC LIMIT 1', (device_id, current['id'])))
        protected.update(row[0] for row in db.execute('SELECT d.url FROM launcher_items i JOIN deployments d ON d.device_id=i.device_id AND d.id=i.deployment_id WHERE i.device_id=?',(device_id,)))
        if url in protected:
            raise ValueError('Keep the assigned, displayed, and last working version for recovery. Archive it instead.')
        db.execute('INSERT OR IGNORE INTO app_tombstones VALUES (?,?)', (device_id, identifier))
        db.execute('UPDATE deployments SET status="deleted" WHERE device_id=? AND url=?', (device_id, url))
        db.execute('DELETE FROM app_verifications WHERE device_id=? AND release_id=?', (device_id, identifier))
        db.execute('DELETE FROM hosted_releases WHERE device_id=? AND release_id=?', (device_id, identifier))
        db.execute('DELETE FROM app_releases WHERE device_id=? AND id=?', (device_id, identifier))

    def app_device(self, identifier):
        if not re.fullmatch('[a-f0-9]{32}', identifier):
            self.send_error(404)
            return
        token = self.bearer_token()
        if not token:
            self.send_error(401)
            return
        with self.app_connect() as db:
            row = db.execute('''SELECT a.device_id,a.html FROM app_releases a JOIN devices d ON d.id=a.device_id
                WHERE d.token_hash=? AND a.id=?''', (self.app_hash(token), identifier)).fetchone()
            if not row:
                self.send_error(404)
                return
            result = find(db, row[0], identifier)
            if result.get('delivery') == 'hosted':
                self.send_error(404)
                return
            # This is JSON, never executable HTML on the credential-bearing registry origin.
            self.send_json(200, {**result, 'html': row[1]})

    def app_owner(self, db, account, device_id):
        if account.subject is None:
            return db.execute('SELECT id FROM devices WHERE id=?', (device_id,)).fetchone()
        return db.execute('SELECT name FROM device_owners WHERE device_id=? AND subject=?', (device_id, account.subject)).fetchone()

    def app_portal(self, route, params):
        from html import escape
        from urllib.parse import urlencode
        import secrets
        account = self.portal_account()
        if account is None:
            return
        device_id, identifier = params.get('device', [''])[0], params.get('id', [''])[0]
        with self.app_connect() as db:
            owner = self.app_owner(db, account, device_id)
            if not owner:
                self.send_error(404)
                return
            field = f'<input type="hidden" name="csrf" value="{escape(account.csrf)}"><input type="hidden" name="device" value="{escape(device_id)}">'
            if route != '/portal/apps':
                result = find(db, device_id, identifier)
                if not result:
                    self.send_error(404)
                    return
                connected = result.get('delivery') == 'hosted'
                if route == '/portal/apps/content' and connected:
                    self.send_error(404)
                    return
                if route == '/portal/apps/content':
                    html = render_html(db.execute('SELECT html FROM app_releases WHERE device_id=? AND id=?', (device_id, identifier)).fetchone()[0])
                    self.send_response(200)
                    self.send_header('Content-Type', 'text/html; charset=utf-8')
                    self.send_header('Content-Length', str(len(html.encode())))
                    self.send_header('Content-Security-Policy', POLICY)
                    self.send_header('Cache-Control', 'no-store')
                    self.send_header('Referrer-Policy', 'no-referrer')
                    self.send_header('X-DNS-Prefetch-Control', 'off')
                    self.send_header('X-Content-Type-Options', 'nosniff')
                    self.send_header('Permissions-Policy', 'camera=(), microphone=(), geolocation=(), payment=(), usb=()')
                    self.end_headers()
                    self.wfile.write(html.encode())
                    return
                source = '/portal/apps/content?' + urlencode({'device': device_id, 'id': identifier})
                if connected:
                    source = self.app_release_url(db, device_id, identifier)
                current = self.app_current(db, device_id)
                notice = ('Connected app. Public API access: ' + ', '.join(result['network_origins']) + '. Anyone with its private link can open it. No secrets, offline reopening, or persistent saves.'
                          if connected else 'Network access is disabled. Persistent storage is unavailable in this preview; verify saves and audio on the tablet.')
                sandbox = '' if connected else ' sandbox="allow-scripts"'
                body = (f'<h1>{escape(result["title"])}</h1><p>Preview for {escape(owner[0])}. Viewing this page does not change your screen.</p>'
                        f'<p>{escape(notice)}</p>'
                        f'<iframe class="app-preview"{sandbox} title="App preview" src="{escape(source)}"></iframe>'
                        '<p>Check the preview, then assign the approved release. A successful load does not verify the game or task.</p>')
                if not result['archived']:
                    body += (f'<form method="post" action="/portal/app-assign">{field}'
                             f'<input type="hidden" name="release_id" value="{identifier}">'
                             f'<input type="hidden" name="id" value="{secrets.token_hex(16)}">'
                             f'<input type="hidden" name="current_id" value="{current["id"] if current else ""}">'
                             f'<p>This replaces {escape(current["url"]) if current else "the empty screen"} on {escape(owner[0])}.</p>'
                             '<button>Assign this version</button></form>')
            else:
                rows = db.execute('SELECT id,app_id,title,digest,size,archived FROM app_releases WHERE device_id=? ORDER BY rowid DESC', (device_id,)).fetchall()
                body = f'<h1>Apps for {escape(owner[0])}</h1><p>Upload one self-contained HTML file, preview it, then choose when to put it on your tablet. Up to 1 MiB; no network dependencies.</p>'
                choices = {}
                for record in rows:
                    choices.setdefault(record[1], record[2])
                options = '<option value="">Create a new app</option>' + ''.join(
                    f'<option value="{key}">Update {escape(title)}</option>' for key, title in choices.items())
                body += (f'<form method="post" action="/portal/app-upload">{field}'
                         f'<input type="hidden" name="id" value="{secrets.token_hex(16)}">'
                         '<label>App title<input name="title" maxlength="80" required></label>'
                         f'<label>Save as<select name="app_id">{options}</select></label>'
                         '<label>HTML file<input type="file" accept=".html,text/html" data-app-file></label>'
                         '<label>HTML source<textarea name="html" data-app-source rows="5" required></textarea></label>'
                         '<p data-app-feedback role="status"></p><button>Upload for preview</button></form>')
                if self.hosted_config.origin:
                    body += '<p>Your assistant can also upload connected apps using approved public APIs. Connected previews explain their link access and storage limits.</p>'
                for row in rows:
                    app = find(db, device_id, row[0])
                    delivery_label = 'Connected app' if app.get('delivery') == 'hosted' else 'Offline app'
                    task_label = 'Task check reported by ' + app['task_verification']['reported_by'] if app.get('task_verification') else 'Task not verified'
                    app_url = self.app_release_url(db, device_id, app['id'])
                    assigned = db.execute("""SELECT d.status, f.reason FROM deployments d LEFT JOIN deployment_failures f
                        ON f.device_id=d.device_id AND f.deployment_id=d.id
                        WHERE d.device_id=? AND d.url=? ORDER BY d.rowid DESC LIMIT 1""", (device_id, app_url)).fetchone()
                    reported = db.execute("""SELECT d.url FROM device_heartbeats h JOIN deployments d
                        ON d.device_id=h.device_id AND d.id=h.displayed_id WHERE h.device_id=?""", (device_id,)).fetchone()
                    if reported and reported[0] == app_url:
                        delivery = 'Last reported on screen'
                    elif assigned and assigned[0] == 'active':
                        delivery = 'Previously rendered on tablet'
                    elif assigned and assigned[0] == 'failed':
                        delivery = 'Could not open: ' + self.app_failure_label(assigned[1])
                    else:
                        delivery = 'Assignment ' + assigned[0] if assigned else 'Not assigned'
                    query = urlencode({'device': device_id, 'id': app['id']})
                    body += (f'<article class="panel"><h2>{escape(app["title"])}</h2>'
                             f'<p>{delivery_label} · {"Archived" if app["archived"] else "Validated package"} · {app["size"]} bytes · {escape(task_label)}</p><p>{escape(delivery)}</p>'
                             f'<p>Version {app["id"][:8]} · {"Archived" if app["archived"] else "Available"}</p>'
                             f'<a href="/portal/apps/preview?{escape(query)}">Preview this version</a>'
                             f'<details><summary>Manage version</summary><form method="post" action="/portal/app-rename">{field}'
                             f'<input type="hidden" name="release_id" value="{app["id"]}">'
                             f'<label>Title<input name="title" maxlength="80" value="{escape(app["title"])}" required></label><button>Rename</button></form>'
                             f'<form method="post" action="/portal/app-archive">{field}<input type="hidden" name="release_id" value="{app["id"]}">'
                             f'<input type="hidden" name="archived" value="{0 if app["archived"] else 1}"><button>{"Restore to library" if app["archived"] else "Archive"}</button></form>')
                    body += (f'<form method="post" action="/portal/app-delete">{field}<input type="hidden" name="release_id" value="{app["id"]}">'
                             '<label><input type="checkbox" name="confirm" value="yes" required> Permanently remove this version from the server</label>'
                             '<p>Assigned, displayed, and last working versions are protected. Deleted versions cannot be restored or used for rollback.</p><button>Delete version</button></form>')
                    body += (f'<form method="post" action="/portal/app-verify">{field}<input type="hidden" name="release_id" value="{app["id"]}">'
                             '<label><input type="checkbox" name="confirm" value="yes" required> I tested opening, touch, and a complete task on this tablet</label>'
                             '<button>Record task check</button></form></details></article>')
        page = ('<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
                '<title>Apps · Wonderframed</title><link rel="stylesheet" href="/portal/home.css"><script src="/portal/apps.js" defer></script><link rel="icon" type="image/png" sizes="32x32" href="/icons/portal-32.png"><link rel="icon" href="/icons/favicon.ico" sizes="any"><link rel="apple-touch-icon" sizes="180x180" href="/icons/portal-180.png"><link rel="manifest" href="/site.webmanifest"><meta name="apple-mobile-web-app-title" content="Wonderframed"><meta name="theme-color" content="#21182f"></head>'
                '<body><main><header class="topbar"><a href="/portal">My tablets</a>'
                f'<a href="/portal/apps?{escape(urlencode({"device": device_id}))}">App library</a></header>' + body + '</main></body></html>')
        self.send_body(200, 'text/html; charset=utf-8', page.encode())

    def app_portal_submit(self, route):
        from urllib.parse import parse_qs, urlencode
        import hmac
        account = self.portal_account()
        if account is None:
            return
        try:
            length = int(self.headers.get('Content-Length', '0'))
            if (self.headers.get('Transfer-Encoding') or self.headers.get_content_type() != 'application/x-www-form-urlencoded'
                    or not 0 < length <= BODY_LIMIT * 3):
                raise ValueError('App form too large or invalid.')
            values = parse_qs(self.rfile.read(length).decode('utf-8'), max_num_fields=12, keep_blank_values=True)
            if any(len(v) != 1 for v in values.values()):
                raise ValueError('Duplicate form fields.')
            form = {k: v[0] for k, v in values.items()}
            if not hmac.compare_digest(form.get('csrf', '').encode(), account.csrf.encode()):
                self.send_error(403)
                return
            device_id = form.get('device', '')
            with self.app_connect() as db, db:
                db.execute('BEGIN IMMEDIATE')
                if not self.app_owner(db, account, device_id):
                    self.send_error(404)
                    return
                identifier = form.get('id') if route == '/portal/app-upload' else form.get('release_id')
                if not isinstance(identifier, str) or not re.fullmatch('[a-f0-9]{32}', identifier):
                    raise ValueError('Invalid release ID.')
                if route == '/portal/app-upload':
                    app_id = form.get('app_id') or identifier
                    if not re.fullmatch('[a-f0-9]{32}', app_id):
                        raise ValueError('Invalid app ID.')
                    save(db, device_id, identifier, app_id, form.get('title'), form.get('html'))
                else:
                    if not find(db, device_id, identifier):
                        raise ValueError('Unknown app release.')
                    if route == '/portal/app-assign':
                        self.app_assign(db, device_id, identifier, {'id': form.get('id'), 'current_id': form.get('current_id') or None})
                    elif route == '/portal/app-rename':
                        title = form.get('title', '').strip()
                        if not 1 <= len(title) <= 80 or not title.isprintable():
                            raise ValueError('Use a printable title of 1–80 characters.')
                        # Display labels may change; immutable content and digest never do.
                        db.execute('UPDATE app_releases SET title=? WHERE device_id=? AND id=?', (title, device_id, identifier))
                    elif route == '/portal/app-archive':
                        db.execute('UPDATE app_releases SET archived=? WHERE device_id=? AND id=?', (int(form.get('archived') != '0'), device_id, identifier))
                    elif route == '/portal/app-verify':
                        if form.get('confirm') != 'yes':
                            raise ValueError('Confirm the actual tablet task check first.')
                        self.app_verify(db, device_id, identifier, {'environment': 'target_device', 'checks': ['launch', 'touch', 'complete_task']}, 'household')
                    elif route == '/portal/app-delete':
                        if form.get('confirm') != 'yes':
                            raise ValueError('Confirm permanent deletion of this version.')
                        self.app_delete(db, device_id, identifier)
            destination = '/portal/apps/preview' if route == '/portal/app-upload' else '/portal/apps'
            self.redirect(destination + '?' + urlencode({'device': device_id, **({'id': identifier} if route == '/portal/app-upload' else {})}))
        except (ValueError, UnicodeError, FileExistsError, OverflowError, TimeoutError) as error:
            from html import escape
            self.send_body(400, 'text/html; charset=utf-8', ('<h1>App could not be updated</h1><p>' + escape(str(error)) + '</p><a href="/portal">Return to My tablets</a>').encode())
