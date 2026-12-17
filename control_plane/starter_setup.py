"""Owner-reviewed first screens, using existing managed releases and launcher commands."""
from hashlib import sha256
from html import escape
import json
from pathlib import Path
import secrets
import time
from urllib.parse import parse_qs, urlencode, urlsplit

if __package__:
    from . import interactive, launcher, portal_home, progress
else:
    import interactive, launcher, portal_home, progress

FILES = Path(__file__).with_name('starters')
CATALOG = {
    'arcade': {'title': 'Dinosaur Breakfast', 'category': 'Play together', 'description': 'Feed a friendly dinosaur by matching three shapes.', 'symbol': '🦕', 'kind': 'game'},
    'counting': {'title': 'Counting Garden', 'category': 'A little learning', 'description': 'Count a garden full of flowers. Five short rounds to explore.', 'symbol': '🌼', 'kind': 'game'},
    'art': {'title': 'Calm Art', 'category': 'Make room for calm', 'description': 'An original landscape, three palettes, and your local clock.', 'symbol': '◒', 'kind': 'art'},
    'today': {'title': 'Today Board', 'category': 'A home for today', 'description': 'The time, a small focus, and three good things to tick off.', 'symbol': '☀', 'kind': 'dashboard'},
}


def capabilities():
    return {'setup': '/portal/setup?device=<connected device_id>', 'templates': list(CATALOG),
            'delivery': 'managed', 'extra_accounts': False,
            'flow': 'Owner preview, explicit Show approval, fresh displayed heartbeat, then optional assistant connection.',
            'identity': 'Read device.starter.app_id and reuse it when refining the starter.'}


def initialize(db):
    db.executescript('''
        CREATE TABLE IF NOT EXISTS starter_candidates (
            device_id TEXT NOT NULL, starter_key TEXT NOT NULL, release_id TEXT NOT NULL,
            app_id TEXT NOT NULL, digest TEXT NOT NULL, reviewed_current_id TEXT,
            deployment_id TEXT NOT NULL, PRIMARY KEY(device_id,starter_key));
        CREATE TABLE IF NOT EXISTS starter_assignments (
            device_id TEXT NOT NULL, deployment_id TEXT NOT NULL, starter_key TEXT NOT NULL,
            release_id TEXT NOT NULL, app_id TEXT NOT NULL, requested_at INTEGER NOT NULL,
            command_id TEXT, displayed_at INTEGER, auto_open_cancelled INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY(device_id,deployment_id));
    ''')


def build(key, timezone=None):
    if key not in CATALOG:
        raise ValueError('Choose one of the starter screens.')
    config = json.dumps({'timezone': timezone}, separators=(',', ':')).replace('<', '\\u003c')
    shared = (FILES / 'shared.js').read_text().replace('__CONFIG__', config)
    html = (FILES / (key + '.html')).read_text().replace('__STYLE__', (FILES / 'shared.css').read_text()).replace('__SHARED__', shared)
    interactive.validate(html)
    return html


def record_displayed(db, device_id, identifier, now):
    if identifier:
        db.execute('UPDATE starter_assignments SET displayed_at=? WHERE device_id=? AND deployment_id=? AND displayed_at IS NULL', (now, device_id, identifier))


def latest(db, device_id):
    row = db.execute('''SELECT deployment_id,starter_key,release_id,app_id,requested_at,command_id,displayed_at,auto_open_cancelled
        FROM starter_assignments WHERE device_id=? ORDER BY rowid DESC LIMIT 1''', (device_id,)).fetchone()
    return dict(zip(('deployment_id','starter_key','release_id','app_id','requested_at','command_id','displayed_at','auto_open_cancelled'), row)) if row else None


def compatible(runtime):
    version = str((runtime or {}).get('vibedash_version', '')).split('.')
    return bool(runtime and runtime.get('managed_apps_v1') and len(version) == 3 and all(p.isdigit() for p in version)
                and tuple(map(int, version)) >= (0,2,1) and str(runtime.get('webview_version','')).split('.')[0].isdigit()
                and int(runtime['webview_version'].split('.')[0]) >= interactive.MIN_WEBVIEW_MAJOR)


def ensure_open(handler, db, device_id):
    """Retry a first-screen command on reconnect, without overriding later owner intent."""
    selection = latest(db, device_id)
    if not selection or selection['displayed_at'] or selection['auto_open_cancelled'] or int(time.time()) - selection['requested_at'] > 900:
        return
    current = handler.app_current(db, device_id)
    if not current or current['id'] != selection['deployment_id']:
        return
    runtime = interactive.runtime(db, device_id) or {}
    if not runtime.get('remote_switch_v1') or not launcher.settings(db, device_id)[0]:
        return
    command = db.execute('SELECT command_id,expires,revision,received FROM launcher_commands WHERE device_id=?', (device_id,)).fetchone()
    if command and selection['command_id'] and command[0] != selection['command_id']:
        db.execute('UPDATE starter_assignments SET auto_open_cancelled=1 WHERE device_id=? AND deployment_id=?', (device_id, selection['deployment_id']))
        return
    if command and command[2] == launcher.settings(db,device_id)[1] and (command[1] > int(time.time()) or command[3]):
        return
    tile = db.execute('SELECT id FROM launcher_items WHERE device_id=? AND deployment_id=? AND hidden=0', (device_id,selection['deployment_id'])).fetchone()
    if tile:
        launcher.switch(db, device_id, {'revision':launcher.settings(db,device_id)[1], 'target':tile[0]})
        identifier = db.execute('SELECT command_id FROM launcher_commands WHERE device_id=?', (device_id,)).fetchone()[0]
        db.execute('UPDATE starter_assignments SET command_id=? WHERE device_id=? AND deployment_id=?', (identifier,device_id,selection['deployment_id']))


def status(handler, db, device_id):
    observed = progress.observation(db, device_id)
    runtime = interactive.runtime(db, device_id)
    selection = latest(db, device_id)
    result = {'state':'choosing', 'can_show':compatible(runtime), 'last_seen':observed['last_seen'], 'online':observed['status']=='online',
              'status_message': 'Your tablet is ready. Preview a starter, then choose Show.' if compatible(runtime) else ('The tablet needs an update to open starters. Update Wonderframed and Android System WebView, then reopen Wonderframed.' if runtime else 'Waiting for the tablet’s first check-in. Keep Wonderframed open on the tablet.')}
    if not selection:
        return result
    result.update(starter_key=selection['starter_key'], title=CATALOG[selection['starter_key']]['title'], deployment_id=selection['deployment_id'])
    current = handler.app_current(db,device_id)
    heartbeat = db.execute('SELECT displayed_id FROM device_heartbeats WHERE device_id=?', (device_id,)).fetchone()
    if not current or current['id'] != selection['deployment_id']:
        result.update(state='changed',status_message='The tablet’s screen changed. Review it before trying another starter.')
    elif observed['status'] != 'online':
        result.update(state='waiting',status_message=observed['status_message'])
    elif current['status'] == 'failed':
        result.update(state='failed',status_message=current['status_message'])
    elif selection['displayed_at'] and heartbeat and heartbeat[0] == selection['deployment_id']:
        result.update(state='on_screen',status_message=result['title'] + ' is on your tablet. Try it out!')
    else:
        message = 'Sending your starter. Keep Wonderframed open; this usually takes a few seconds.'
        protected = db.execute('SELECT requires_pin FROM launcher_items WHERE device_id=? AND deployment_id=?', (device_id,selection['deployment_id'])).fetchone()
        if protected and protected[0]:
            message = 'Unlock this starter using the native PIN keypad on the tablet to finish setup.'
        elif not (runtime or {}).get('remote_switch_v1') or selection['auto_open_cancelled'] or int(time.time())-selection['requested_at']>900:
            message = 'Your starter is in Home. Open its tile on the tablet to finish setup.'
        result.update(state='opening',status_message=message)
    return result


class HandlerMixin:
    def dispatch_starter_setup(self, method):
        route = urlsplit(self.path).path
        if route not in ('/portal/setup','/portal/setup/status','/portal/setup/preview','/portal/setup/show'):
            return False
        if method not in ('GET','POST') or (method=='POST') != (route in ('/portal/setup/preview','/portal/setup/show')):
            self.send_error(405)
            return True
        account = self.portal_account()
        if account is None:
            return True
        device_id = ''
        try:
            if method == 'POST':
                form = self.portal_form(max_fields=7)
                if not secrets.compare_digest(form.get('csrf','').encode('utf-8'), account.csrf.encode('ascii')):
                    self.send_error(403)
                    return True
            else:
                query = parse_qs(urlsplit(self.path).query, max_num_fields=3)
                if any(len(values)!=1 for values in query.values()):
                    raise ValueError('Repeated setup parameter.')
                form = {key:values[0] for key,values in query.items()}
            device_id = form.get('device','')
            with self.app_connect() as db, db:
                if method == 'POST':
                    db.execute('BEGIN IMMEDIATE')
                owner = self.app_owner(db, account, device_id)
                if not owner or account.subject is None:
                    self.send_error(404)
                    return True
                if route == '/portal/setup/status':
                    self.send_json(200,status(self,db,device_id))
                    return True
                if route == '/portal/setup/preview':
                    key = form.get('starter','')
                    zone = db.execute('SELECT timezone FROM device_setup WHERE device_id=?', (device_id,)).fetchone()
                    # Discover the installed runtime before preparing a candidate; assignment
                    # still enforces the same runtime/WebView contract as the agent API.
                    interactive.runtime(db,device_id)
                    html = build(key,zone[0] if zone else None)
                    digest = sha256(html.encode()).hexdigest()
                    previous = db.execute('SELECT release_id,app_id,digest FROM starter_candidates WHERE device_id=? AND starter_key=?',(device_id,key)).fetchone()
                    app_id = previous[1] if previous else secrets.token_hex(16)
                    release_id = previous[0] if previous and previous[2]==digest and (existing := interactive.find(db,device_id,previous[0])) and not existing['archived'] else secrets.token_hex(16)
                    interactive.save(db,device_id,release_id,app_id,CATALOG[key]['title'],html)
                    current = self.app_current(db,device_id)
                    deployment_id = secrets.token_hex(16)
                    db.execute('''INSERT INTO starter_candidates VALUES (?,?,?,?,?,?,?)
                        ON CONFLICT(device_id,starter_key) DO UPDATE SET release_id=excluded.release_id,digest=excluded.digest,
                        reviewed_current_id=excluded.reviewed_current_id,deployment_id=excluded.deployment_id''',
                        (device_id,key,release_id,app_id,digest,current['id'] if current else None,deployment_id))
                elif route == '/portal/setup/show':
                    key = form.get('starter','')
                    candidate = db.execute('SELECT release_id,app_id,reviewed_current_id,deployment_id FROM starter_candidates WHERE device_id=? AND starter_key=?',(device_id,key)).fetchone()
                    if not candidate or candidate[0]!=form.get('release_id') or candidate[3]!=form.get('deployment_id'):
                        raise ValueError('This preview changed. Choose the starter again before showing it.')
                    # Preserve retries, first-screen identity, existing launcher/PIN behavior,
                    # and the standard stale-assignment guard.
                    self.app_assign(db,device_id,candidate[0],{'id':candidate[3], 'current_id':candidate[2], 'kind':CATALOG[key]['kind']})
                    db.execute('INSERT OR IGNORE INTO starter_assignments(device_id,deployment_id,starter_key,release_id,app_id,requested_at) VALUES (?,?,?,?,?,?)',
                        (device_id,candidate[3],key,candidate[0],candidate[1],int(time.time())))
                    ensure_open(self,db,device_id)
            if route == '/portal/setup/show':
                self.redirect('/portal/setup?' + urlencode({'device':device_id}))
            elif route == '/portal/setup/preview':
                self.starter_setup_page(account,device_id,preview_key=key)
            else:
                self.starter_setup_page(account,device_id,choosing=form.get('choose')=='1')
        except (ValueError, FileExistsError, OverflowError) as error:
            if not device_id:
                self.send_error(400)
                return True
            self.starter_setup_page(account,device_id,message=str(error),choosing=True,response_status=409)
        return True

    def starter_setup_page(self, account, device_id, message='', preview_key=None, choosing=False, response_status=200):
        with self.app_connect() as db:
            owner = self.app_owner(db,account,device_id)
            if not owner or account.subject is None:
                self.send_error(404)
                return
            info = status(self,db,device_id)
            fields = f'<input type="hidden" name="csrf" value="{escape(account.csrf)}"><input type="hidden" name="device" value="{escape(device_id)}">'
            query = urlencode({'device':device_id})
            if preview_key:
                row = db.execute('SELECT release_id,deployment_id,reviewed_current_id FROM starter_candidates WHERE device_id=? AND starter_key=?',(device_id,preview_key)).fetchone()
                title = CATALOG[preview_key]['title']
                source = '/portal/apps/content?' + urlencode({'device':device_id,'id':row[0]})
                notice = ('This replaces the current experience on ' if row[2] else 'Your first screen for ') + owner[0] + '.'
                body = f'''<p class="eyebrow">Try it first</p><h1>{escape(title)}</h1><p>{escape(notice)}</p>
                    <p>No extra accounts. Saves work on your tablet; preview changes aren’t saved.</p>
                    <iframe class="starter-preview" sandbox="allow-scripts" title="Starter preview" src="{escape(source)}"></iframe>
                    <form method="post" action="/portal/setup/show">{fields}<input type="hidden" name="starter" value="{preview_key}">
                    <input type="hidden" name="release_id" value="{row[0]}"><input type="hidden" name="deployment_id" value="{row[1]}">
                    <p data-setup-status role="status">{escape(info['status_message'])}</p><button data-show-starter {'disabled' if not info['can_show'] else ''}>Show on {escape(owner[0])}</button></form>
                    <p><a href="/portal/setup?{query}">Choose a different starter</a></p>'''
            elif latest(db,device_id) and not choosing:
                ready = info['state']=='on_screen'
                has_agent = bool(db.execute('SELECT 1 FROM agent_credentials WHERE device_id=?',(device_id,)).fetchone())
                next_step = ('<p>Your assistant is already connected. Ask it to make this starter yours.</p><a class="button" href="/portal">Ask for a change</a>' if has_agent else
                    '<p>Want your assistant to build the next one?</p>' + portal_home.assistant_picker(fields,None,False))
                body = f'''<p class="eyebrow">{'Ready to try' if ready else 'One moment'}</p><h1>{escape(info['title'])}</h1>
                    <section class="setup-progress"><span class="setup-check" data-setup-check aria-hidden="true">{'✓' if ready else '◌'}</span>
                    <p role="status" aria-live="polite" data-setup-status>{escape(info['status_message'])}</p></section>
                    <p>Keep the tablet open. We’ll confirm when this screen is on it.</p>
                    <section data-after-first {'' if ready else 'hidden'}><h2>Your first screen is ready</h2>{next_step}</section>
                    <p><a href="/portal/setup?{query}&choose=1">Try a different starter</a> · <a href="/portal">My tablets</a></p>'''
            else:
                cards = ''.join(f'''<form class="first-starter" method="post" action="/portal/setup/preview">{fields}<input type="hidden" name="starter" value="{key}">
                    <div class="starter-poster poster-{key}" aria-hidden="true">{item['symbol']}</div><p class="eyebrow">{item['category']}</p><h2>{item['title']}</h2><p>{item['description']}</p>
                    <button>Try {item['title']}</button></form>''' for key,item in CATALOG.items())
                body = f'''<p role="status" class="notice">{escape(owner[0])} paired.</p><p class="eyebrow">Make it yours</p><h1>Pick your first screen</h1><p>Something useful, playful, or just beautiful. No extra accounts or connections.</p>
                    <div class="first-starters">{cards}</div><p>Preview a starter, then choose to show it on your tablet. Games and boards save on the tablet and can reopen offline after download.</p>
                    <details><summary>Prefer to create with your assistant?</summary>{portal_home.assistant_picker(fields,None,False)}</details>'''
        # The gallery is also reachable when intentionally changing a starter.
        from string import Template
        template = Template((Path(__file__).with_name('portal')/'first-screen.html').read_text())
        if message:
            body = '<p class="notice" role="alert">' + escape(message) + '</p>' + body
        self.send_body(response_status,'text/html; charset=utf-8',template.substitute(device=escape(device_id,quote=True), body=body).encode())
