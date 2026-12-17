"""Household launcher metadata and owner-controlled tablet PIN settings."""
import base64
from hashlib import pbkdf2_hmac
from html import escape
import json
import re
import secrets
import time
from urllib.parse import parse_qs, urlencode, urlsplit

MAX_ITEMS = 32
PIN_ITERATIONS = 600_000
KINDS = ('game', 'dashboard', 'art', 'other')


def initialize(db):
    db.executescript('''
        CREATE TABLE IF NOT EXISTS launcher_commands (
            device_id TEXT PRIMARY KEY, command_id TEXT NOT NULL,
            revision INTEGER NOT NULL, target TEXT NOT NULL, expires INTEGER NOT NULL,
            received INTEGER NOT NULL DEFAULT 0);
        CREATE TABLE IF NOT EXISTS launcher_settings (
            device_id TEXT PRIMARY KEY, enabled INTEGER NOT NULL DEFAULT 0,
            revision INTEGER NOT NULL DEFAULT 0, pin_revision INTEGER NOT NULL DEFAULT 0,
            pin_salt TEXT, pin_digest TEXT);
        CREATE TABLE IF NOT EXISTS launcher_items (
            device_id TEXT NOT NULL, id TEXT NOT NULL, logical_key TEXT NOT NULL,
            deployment_id TEXT NOT NULL, title TEXT NOT NULL, kind TEXT NOT NULL,
            position INTEGER NOT NULL, hidden INTEGER NOT NULL DEFAULT 0,
            requires_pin INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY(device_id,id), UNIQUE(device_id,logical_key));
    ''')


def settings(db, device_id):
    row = db.execute('SELECT enabled,revision,pin_revision,pin_salt,pin_digest FROM launcher_settings WHERE device_id=?', (device_id,)).fetchone()
    return row or (0, 0, 0, None, None)


def bump(db, device_id):
    db.execute('INSERT INTO launcher_settings(device_id,revision) VALUES (?,1) ON CONFLICT(device_id) DO UPDATE SET revision=revision+1', (device_id,))


def switch(db, device_id, data):
    record = db.execute('SELECT runtime FROM device_runtimes WHERE device_id=?', (device_id,)).fetchone()
    if not record or not json.loads(record[0]).get('remote_switch_v1'):
        raise ValueError('Update and open Wonderframed 0.3.6 or newer on this tablet.')
    if not settings(db, device_id)[0]:
        raise ValueError('Enable Home first.')
    target = data.get('target')
    if target != 'home' and (not isinstance(target, str) or not db.execute(
            'SELECT 1 FROM launcher_items WHERE device_id=? AND id=? AND hidden=0',
            (device_id, target)).fetchone()):
        raise ValueError('Choose a visible tile on this tablet or home.')
    db.execute('INSERT OR REPLACE INTO launcher_commands VALUES (?,?,?,?,?,0)',
               (device_id, secrets.token_hex(16), data['revision'], target, int(time.time()) + 60))


def manifest(db, device_id, private=False):
    enabled, revision, pin_revision, salt, digest = settings(db, device_id)
    rows = db.execute('''SELECT i.id,i.deployment_id,i.title,i.kind,i.position,i.hidden,i.requires_pin,d.url
        FROM launcher_items i JOIN deployments d ON d.device_id=i.device_id AND d.id=i.deployment_id
        WHERE i.device_id=? ORDER BY i.position,i.rowid''', (device_id,)).fetchall()
    result = {'enabled': bool(enabled), 'revision': revision, 'pin_revision': pin_revision,
              'pin_configured': bool(digest), 'startup': 'home',
              'items': [dict(zip(('id','deployment_id','title','kind','position','hidden','requires_pin','url'), row)) for row in rows]}
    if __package__:
        from . import hosted, progress
    else:
        import hosted, progress
    for item in result['items']:
        item['hosted'] = bool(hosted.identify(db,device_id,item['url']))
        item['readiness'] = progress.describe(db,device_id,item['deployment_id'])
        item['hidden'], item['requires_pin'] = bool(item['hidden']), bool(item['requires_pin'])
    if not private:
        result['switch_ttl_seconds'] = 60
    command = db.execute('SELECT command_id, revision, target, expires, received FROM launcher_commands WHERE device_id=?',
                         (device_id,)).fetchone()
    if command and enabled and command[1] == revision:
        remaining = command[3] - int(time.time())
        status = 'received' if command[4] else 'pending' if remaining > 0 else 'expired'
        if not private or status == 'pending':
            message = ('The tablet received the switch request. Verify the screen or complete any native PIN unlock.' if status == 'received' else
                       'This switch request expired. Check the tablet connection before requesting another switch.' if status == 'expired' else
                       'Switch requested. Waiting for the tablet to receive it; delivery expires in 60 seconds.')
            result['switch'] = dict(id=command[0], target=command[2], status=status, status_message=message, seconds_left=max(0, remaining))
    if private:
        result['pin_verifier'] = {'salt': salt, 'digest': digest, 'iterations': PIN_ITERATIONS} if digest else None
    return result


def logical_key(db, device_id, url):
    if __package__:
        from . import hosted
    else:
        import hosted
    connected = hosted.identify(db, device_id, url)
    if connected:
        row = db.execute('SELECT app_id,title FROM app_releases WHERE device_id=? AND id=?', (device_id, connected[0])).fetchone()
        if row:
            return 'app:' + row[0], row[1], 'dashboard'
    match = re.search(r'/v1/device/apps/([a-f0-9]{32})$', url)
    if match:
        row = db.execute('SELECT app_id,title FROM app_releases WHERE device_id=? AND id=?', (device_id, match[1])).fetchone()
        if row:
            return 'app:' + row[0], row[1], 'dashboard'
    return 'url:' + url, 'My screen', 'dashboard'


def add(db, device_id, deployment_id, title=None, kind=None):
    row = db.execute('SELECT url,status FROM deployments WHERE device_id=? AND id=?', (device_id, deployment_id)).fetchone()
    if not row or row[1] == 'deleted':
        raise ValueError('Choose an existing release for this tablet.')
    key, default_title, default_kind = logical_key(db, device_id, row[0])
    old = db.execute('SELECT id FROM launcher_items WHERE device_id=? AND logical_key=?', (device_id, key)).fetchone()
    if old:
        # Content updates preserve the household-chosen label, ordering, visibility, and lock.
        db.execute('UPDATE launcher_items SET deployment_id=? WHERE device_id=? AND id=?', (deployment_id, device_id, old[0]))
        identifier = old[0]
    else:
        count = db.execute('SELECT COUNT(*) FROM launcher_items WHERE device_id=?', (device_id,)).fetchone()[0]
        if count >= MAX_ITEMS:
            raise ValueError('The collection is limited to 32 experiences. Remove an unused tile first.')
        requested_kind = db.execute("SELECT kind FROM deployment_kinds WHERE device_id=? AND deployment_id=?",(device_id,deployment_id)).fetchone()
        title, kind = title or default_title, kind or (requested_kind[0] if requested_kind else default_kind)
        if not isinstance(title,str) or not 1 <= len(title.strip()) <= 60 or not title.isprintable() or kind not in KINDS:
            raise ValueError('Choose a title of 1–60 characters and a supported category.')
        position = db.execute('SELECT COALESCE(MAX(position),0)+1 FROM launcher_items WHERE device_id=?', (device_id,)).fetchone()[0]
        identifier = secrets.token_hex(16)
        db.execute('INSERT INTO launcher_items VALUES (?,?,?,?,?,?,?,0,?)', (device_id, identifier, key, deployment_id, title.strip(), kind, position, int(bool(settings(db,device_id)[4]))))
    bump(db, device_id)
    return identifier


def set_pin(db, device_id, pin, confirm):
    if not isinstance(pin,str) or not re.fullmatch(r'[0-9]{6}', pin) or pin != confirm:
        raise ValueError('Enter the same six-digit tablet PIN twice.')
    salt = secrets.token_bytes(16)
    digest = pbkdf2_hmac('sha256', pin.encode(), salt, PIN_ITERATIONS)
    encode = lambda value: base64.urlsafe_b64encode(value).decode().rstrip('=')
    bump(db, device_id)
    db.execute('UPDATE launcher_settings SET pin_salt=?,pin_digest=?,pin_revision=pin_revision+1 WHERE device_id=?',
               (encode(salt), encode(digest), device_id))


def check_revision(db, device_id, revision):
    if type(revision) is not int or revision != settings(db, device_id)[1]:
        raise ValueError('The collection changed. Reload before saving.')


class HandlerMixin:
    def dispatch_launcher(self, method):
        route = urlsplit(self.path).path
        if route not in ('/v1/device/launcher','/v1/agent/launcher','/portal/launcher','/portal/launcher-save'):
            return False
        if route == '/v1/device/launcher' and method == 'GET':
            token = self.bearer_token()
            with self.app_connect() as db:
                row = db.execute('SELECT id FROM devices WHERE token_hash=?', (self.app_hash(token or ''),)).fetchone()
                if not token or not row:
                    self.send_error(401)
                    return True
                self.send_json(200, manifest(db, row[0], private=True))
            return True
        if route == '/v1/agent/launcher' and method in ('GET','POST'):
            self.launcher_agent(method)
            return True
        if route == '/portal/launcher' and method == 'GET':
            self.launcher_portal()
            return True
        if route == '/portal/launcher-save' and method == 'POST':
            self.launcher_save()
            return True
        self.send_error(405)
        return True

    def launcher_agent(self, method):
        token = self.bearer_token()
        data = None
        if method == 'POST':
            try: data = self.json_object()
            except ValueError:
                self.send_json(400, {'error':'Invalid launcher request.'})
                return
        with self.app_connect() as db, db:
            db.execute('BEGIN IMMEDIATE' if method == 'POST' else 'BEGIN')
            row = db.execute('SELECT device_id FROM agent_credentials WHERE token_hash=?', (self.app_hash(token or ''),)).fetchone()
            if not token or not row:
                self.send_json(401, {'error':'A connected device-scoped agent credential is required.'})
                return
            device_id = row[0]
            if method == 'POST':
                try:
                    check_revision(db, device_id, data.get('revision'))
                    action = data.get('action', 'add')
                    if action == 'switch':
                        switch(db, device_id, data)
                    elif action == 'enable':
                        self.launcher_enable(db, device_id)
                    elif action == 'set_pin':
                        set_pin(db,device_id,data.get('pin'),data.get('pin_confirm'))
                    elif action == 'edit':
                        self.launcher_edit(db,device_id,data)
                    elif action == 'remove':
                        if not db.execute('DELETE FROM launcher_items WHERE device_id=? AND id=?',(device_id,data.get('item_id'))).rowcount:
                            raise ValueError('Tile not found.')
                        bump(db,device_id)
                    elif action == 'add':
                        if not settings(db,device_id)[0]:
                            raise ValueError('Enable the launcher after the household approves the collection.')
                        add(db,device_id,data.get('deployment_id'),data.get('title'),data.get('kind'))
                    else: raise ValueError('Unknown launcher action.')
                except ValueError as error:
                    db.rollback()
                    self.send_json(400, {'error':str(error)})
                    return
            self.send_json(200, manifest(db, device_id))

    def launcher_enable(self, db, device_id):
        target = db.execute('SELECT runtime FROM device_runtimes WHERE device_id=?',(device_id,)).fetchone()
        if not target or not json.loads(target[0]).get('launcher_v1'):
            raise ValueError('Update and open Wonderframed 0.3.0 or newer before enabling the launcher.')
        if settings(db,device_id)[0]: return
        current = db.execute("""SELECT d.id FROM device_heartbeats h JOIN deployments d ON d.device_id=h.device_id AND d.id=h.displayed_id
            WHERE h.device_id=? AND d.status='active'""",(device_id,)).fetchone()
        if not current:
            current = db.execute('SELECT id FROM deployments WHERE device_id=? AND status="active" ORDER BY rowid DESC LIMIT 1',(device_id,)).fetchone()
        bump(db,device_id)
        db.execute('UPDATE launcher_settings SET enabled=1 WHERE device_id=?',(device_id,))
        if current: add(db,device_id,current[0])

    def launcher_edit(self, db, device_id, data):
        item = data.get('item_id')
        old = db.execute('SELECT title,kind,position,hidden,requires_pin FROM launcher_items WHERE device_id=? AND id=?',(device_id,item)).fetchone()
        if not old: raise ValueError('Tile not found.')
        title, kind = data.get('title',old[0]), data.get('kind',old[1])
        position = data.get('position',old[2])
        hidden,locked = data.get('hidden',bool(old[3])),data.get('requires_pin',bool(old[4]))
        if (not isinstance(title,str) or not 1<=len(title.strip())<=60 or not title.isprintable() or kind not in KINDS
                or type(position) is not int or not 0<=position<=9999 or type(hidden) is not bool or type(locked) is not bool):
            raise ValueError('Check the tile name, category, order, and protection flags.')
        if locked and not settings(db,device_id)[4]:
            raise ValueError('Ask the household member for a six-digit PIN and set it before protecting a tile.')
        db.execute('UPDATE launcher_items SET title=?,kind=?,position=?,hidden=?,requires_pin=? WHERE device_id=? AND id=?',
                   (title.strip(),kind,position,int(hidden),int(locked),device_id,item))
        bump(db,device_id)

    def launcher_portal(self):
        account = self.portal_account()
        if account is None: return
        params = parse_qs(urlsplit(self.path).query, max_num_fields=4)
        device_id = params.get('device',[''])[0]
        with self.app_connect() as db:
            owner = self.app_owner(db, account, device_id)
            if not owner:
                self.send_error(404)
                return
            info = manifest(db, device_id)
            fields = (f'<input type="hidden" name="csrf" value="{escape(account.csrf)}">'
                      f'<input type="hidden" name="device" value="{escape(device_id)}">'
                      f'<input type="hidden" name="revision" value="{info["revision"]}">')
            body = (f'<h1>Family launcher</h1><p>Choose what {escape(owner[0])} can open. Ask your agent to manage tiles and optional protection for you; these controls are a fallback.</p>'
                    '<p>Protected tiles ask for the tablet PIN on the tablet. They lock again on Home, backgrounding, or restart.</p>')
            if not info['enabled']:
                body += f'<form action="/portal/launcher-save" method="post">{fields}<input type="hidden" name="action" value="enable"><p>Start with the current approved experience. The launcher will open on startup.</p><button>Enable family launcher</button></form>'
            else:
                body += '<p>Enabled · Starts on Home · Changes do not interrupt a running game, except when a tile is hidden, removed, or newly locked.</p>'
            body += (f'<details><summary>{"Change" if info["pin_configured"] else "Choose"} tablet PIN</summary><form action="/portal/launcher-save" method="post">{fields}<input type="hidden" name="action" value="pin">'
                     f'<h2>{"Change" if info["pin_configured"] else "Choose"} tablet PIN</h2><p>Use one six-digit PIN for this tablet’s protected experiences. Enter it on the tablet to unlock a tile.</p>'
                     '<label>Tablet PIN<input type="password" name="pin" inputmode="numeric" pattern="[0-9]{6}" minlength="6" maxlength="6" autocomplete="new-password" required></label>'
                     '<label>Confirm PIN<input type="password" name="pin_confirm" inputmode="numeric" pattern="[0-9]{6}" minlength="6" maxlength="6" autocomplete="new-password" required></label>'
                     '<button>Save tablet PIN</button></form></details>')
            for item in info['items']:
                options=''.join(f'<option value="{kind}" {"selected" if kind==item["kind"] else ""}>{kind.title()}</option>' for kind in KINDS)
                body += (f'<form action="/portal/launcher-save" method="post">{fields}<input type="hidden" name="action" value="item"><input type="hidden" name="item" value="{item["id"]}">'
                         f'<h2>{escape(item["title"])}</h2><label>Tile name<input name="title" value="{escape(item["title"])}" maxlength="60" required></label>'
                         f'<label>Category<select name="kind">{options}</select></label><label>Order<input name="position" type="number" min="0" max="9999" value="{item["position"]}" required></label>'
                         f'<label class="confirmation"><input type="checkbox" name="hidden" value="yes" {"checked" if item["hidden"] else ""}> Hide this tile</label>'
                         f'<label class="confirmation"><input type="checkbox" name="requires_pin" value="yes" {"checked" if item["requires_pin"] else ""}> Ask for the tablet PIN when opening</label>'
                         '<p>PIN protection controls opening in Wonderframed. It does not make an underlying public website private or lock Android itself.</p><button>Save tile</button>'
                         f'<button name="remove" value="yes">Remove tile</button></form>')
            releases = db.execute('SELECT id,url,status FROM deployments WHERE device_id=? AND status!="deleted" ORDER BY rowid DESC LIMIT 50', (device_id,)).fetchall()
            choices = ''.join(f'<option value="{row[0]}">{escape(row[1])} · {escape(row[2])}</option>' for row in releases)
            if choices:
                body += (f'<form action="/portal/launcher-save" method="post">{fields}<input type="hidden" name="action" value="add">'
                         '<h2>Add an approved experience</h2><label>Release<select name="deployment_id">'+choices+'</select></label>'
                         '<label>Tile name<input name="title" maxlength="60" required></label><label>Category<select name="kind">'+''.join(f'<option>{kind}</option>' for kind in KINDS)+'</select></label><button>Add to Home</button></form>')
            page = ('<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
                    '<title>Family launcher · Wonderframed</title><link rel="stylesheet" href="/portal/home.css"><link rel="icon" type="image/png" sizes="32x32" href="/icons/portal-32.png"><link rel="icon" href="/icons/favicon.ico" sizes="any"><link rel="apple-touch-icon" sizes="180x180" href="/icons/portal-180.png"><link rel="manifest" href="/site.webmanifest"><meta name="apple-mobile-web-app-title" content="Wonderframed"><meta name="theme-color" content="#21182f"></head><body><main>'
                    '<header class="topbar"><a href="/portal">My tablets</a></header>'+body+'</main></body></html>')
        self.send_body(200,'text/html; charset=utf-8',page.encode())

    def launcher_save(self):
        import hmac
        account = self.portal_account()
        if account is None: return
        try:
            form = self.portal_form(max_fields=16)
            if not hmac.compare_digest(form.get('csrf','').encode(),account.csrf.encode()):
                self.send_error(403)
                return
            device_id = form.get('device','')
            with self.app_connect() as db, db:
                db.execute('BEGIN IMMEDIATE')
                if not self.app_owner(db,account,device_id):
                    self.send_error(404)
                    return
                check_revision(db,device_id,int(form.get('revision','-1')))
                action = form.get('action')
                if action == 'enable':
                    self.launcher_enable(db,device_id)
                elif action == 'pin':
                    set_pin(db,device_id,form.get('pin'),form.get('pin_confirm'))
                elif action == 'add':
                    add(db,device_id,form.get('deployment_id'),form.get('title'),form.get('kind'))
                elif action == 'item':
                    item=form.get('item','')
                    if not db.execute('SELECT 1 FROM launcher_items WHERE device_id=? AND id=?',(device_id,item)).fetchone():
                        raise ValueError('Tile not found.')
                    if form.get('remove') == 'yes':
                        db.execute('DELETE FROM launcher_items WHERE device_id=? AND id=?',(device_id,item))
                    else:
                        title,kind=form.get('title','').strip(),form.get('kind','')
                        position=int(form.get('position','0'))
                        locked=form.get('requires_pin')=='yes'
                        if locked and not settings(db,device_id)[4]:
                            raise ValueError('Choose a tablet PIN before protecting a tile.')
                        if not 1<=len(title)<=60 or not title.isprintable() or kind not in KINDS or not 0<=position<=9999:
                            raise ValueError('Check the tile name, category, and order.')
                        db.execute('UPDATE launcher_items SET title=?,kind=?,position=?,hidden=?,requires_pin=? WHERE device_id=? AND id=?',
                                   (title,kind,position,int(form.get('hidden')=='yes'),int(locked),device_id,item))
                    bump(db,device_id)
                else: raise ValueError('Unknown collection action.')
            self.redirect('/portal/launcher?'+urlencode({'device':device_id}))
        except (ValueError,TypeError) as error:
            self.send_body(400,'text/html; charset=utf-8',('<h1>Collection could not be updated</h1><p>'+escape(str(error))+'</p><a href="/portal">Return to My tablets</a>').encode())
