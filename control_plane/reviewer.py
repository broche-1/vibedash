"""Opt-in, password-protected review account with synthetic data only.

Disabled unless an operator supplies a salted scrypt verifier. The fixed subject
cannot claim tablets or accept invitations through the portal.
"""
import hashlib
import hmac
from html import escape
import os
import re
import secrets
import time
from urllib.parse import parse_qs, urlsplit

if __package__:
    from . import portal_auth, interactive
else:
    import portal_auth, interactive

SUBJECT = 'wonderframed:reviewer-demo:v1'
DEVICE = '9eeb2f279fa049f987ba9555ba6a6e8d'
USERNAME = 'wonderframed-reviewer'
COOKIE = '__Host-wonderframed-review-login'
COUNTER = '<!doctype html><html><head><title>Sample counter</title></head><body><h1>Sample counter</h1><p>Synthetic reviewer data. No physical tablet is attached.</p><button onclick="this.textContent=Number(this.textContent)+1">0</button></body></html>'


def verifier(password, salt):
    return hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=16384, r=8, p=1, dklen=32).hex()


class ReviewLogin:
    def __init__(self, value):
        if not re.fullmatch(r'[a-f0-9]{32}:[a-f0-9]{64}', value):
            raise ValueError('Use a salted scrypt reviewer password verifier.')
        self.salt, self.digest = value.split(':')

    def initialize(self, db):
        # Never adopt or overwrite an existing physical tablet or household.
        db.execute('CREATE TABLE IF NOT EXISTS reviewer_demo (device_id TEXT PRIMARY KEY)')
        db.execute('CREATE TABLE IF NOT EXISTS reviewer_login_attempts (at INTEGER NOT NULL)')
        marked = db.execute('SELECT 1 FROM reviewer_demo WHERE device_id=?', (DEVICE,)).fetchone()
        if not marked and (db.execute('SELECT 1 FROM devices WHERE id=?', (DEVICE,)).fetchone() or
                db.execute('SELECT 1 FROM device_owners WHERE subject=?', (SUBJECT,)).fetchone()):
            raise ValueError('Reviewer identity collides with existing data.')
        if marked:
            owners = db.execute('SELECT device_id,subject FROM device_owners WHERE device_id=? OR subject=?', (DEVICE,SUBJECT)).fetchall()
            if owners != [(DEVICE,SUBJECT)]:
                raise ValueError('Reviewer data isolation changed; disable review login and inspect it.')
            return
        db.execute('INSERT INTO devices VALUES (?,?,NULL)', (DEVICE,portal_auth.token_hash(secrets.token_urlsafe(32))))
        db.execute('INSERT INTO device_owners VALUES (?,?,?)', (DEVICE,SUBJECT,'Reviewer sample tablet (no hardware)'))
        db.execute('INSERT INTO reviewer_demo VALUES (?)', (DEVICE,))
        # Explicit synthetic fixture, never a claim about a real device/runtime.
        import json
        db.execute('INSERT INTO device_runtimes VALUES (?,?)', (DEVICE,json.dumps({'android_sdk':33,'webview_version':'158.0','managed_apps_v1':True,'launcher_v1':True,'vibedash_version':'0.3.4','synthetic':True})))
        interactive.save(db,DEVICE,'ae228cc333ca4f6b83e25ac5fa8f26b9','cee0ad311d534c09bdfd38e8aec29c87','Sample counter',COUNTER)

    def page(self, handler, oauth_return='', error=''):
        nonce = secrets.token_urlsafe(32)
        body = ('<!doctype html><html><head><title>Reviewer demo · Wonderframed</title></head><body><main>'
            '<h1>Wonderframed reviewer demo</h1><p>Dedicated sample account. No household data or physical tablet is connected. '
            'Previews work in the browser; screen assignments stay pending because there is no hardware to confirm rendering.</p>'
            f'<p>{escape(error)}</p><form method="post" action="/review/login">'
            f'<input type="hidden" name="nonce" value="{nonce}"><input type="hidden" name="oauth_return" value="{escape(oauth_return,quote=True)}">'
            '<label>Username <input name="username" autocomplete="username" required></label>'
            '<label>Password <input type="password" name="password" autocomplete="current-password" required maxlength="256"></label>'
            '<button>Sign in to sample account</button></form></main></body></html>').encode()
        handler.send_body(200,'text/html; charset=utf-8',body,
            # Chrome derives a null Origin for form POSTs from no-referrer pages.
            # Keep same-origin POST identification without leaking cross-site referrers.
            cookies=(portal_auth.cookie_header(COOKIE,nonce,600),), referrer_policy='same-origin')

    def submit(self, handler):
        try:
            form = handler.portal_form()
            nonce = portal_auth.read_cookie(handler.headers,COOKIE)
            if (not nonce or not hmac.compare_digest(form.get('nonce',''),nonce) or
                    handler.headers.get('Origin',handler.app_origin) != handler.app_origin):
                raise ValueError('Invalid login request.')
            destination = form.get('oauth_return','') or '/portal'
            if destination != '/portal':
                if not destination.startswith('/oauth/authorize?') or len(destination)>4096:
                    raise ValueError('Invalid return destination.')
                values = parse_qs(urlsplit(destination).query,strict_parsing=True,max_num_fields=16)
                if any(len(v)!=1 for v in values.values()):
                    raise ValueError('Repeated authorization parameter.')
                if __package__:
                    from . import assistant_oauth
                else:
                    import assistant_oauth
                assistant_oauth.authorization({k:v[0] for k,v in values.items()},handler.app_origin+'/mcp')
        except (ValueError,UnicodeError,TypeError):
            handler.send_error(400)
            return
        now = int(time.time())
        with handler.app_connect() as db,db:
            db.execute('BEGIN IMMEDIATE')
            db.execute('DELETE FROM reviewer_login_attempts WHERE at<=?',(now-600,))
            if db.execute('SELECT COUNT(*) FROM reviewer_login_attempts').fetchone()[0]>=10:
                handler.send_error(429,'Try again in ten minutes.')
                return
            db.execute('INSERT INTO reviewer_login_attempts VALUES (?)',(now,))
        password = form.get('password','')
        valid = len(password)<=256 and hmac.compare_digest(verifier(password,self.salt),self.digest)
        if not valid or not hmac.compare_digest(form.get('username','').encode(),USERNAME.encode()):
            self.page(handler,form.get('oauth_return',''),'Sign-in failed.')
            return
        session = secrets.token_urlsafe(32)
        with handler.app_connect() as db,db:
            db.execute('DELETE FROM portal_sessions WHERE expires_at<=?',(now,))
            db.execute('INSERT INTO portal_sessions VALUES (?,?,?)',(handler.app_hash(session),SUBJECT,now+3600))
        handler.redirect(destination,portal_auth.cookie_header(COOKIE,'',0),
            portal_auth.cookie_header(portal_auth.SESSION_COOKIE,session,3600))


def is_session(handler):
    session = portal_auth.read_cookie(handler.headers,portal_auth.SESSION_COOKIE)
    if not session:
        return False
    with handler.app_connect() as db:
        return db.execute('SELECT 1 FROM portal_sessions WHERE token_hash=? AND subject=? AND expires_at>?', (handler.app_hash(session),SUBJECT,int(time.time()))).fetchone() is not None



def configured():
    value = os.environ.get('WONDERFRAMED_REVIEW_PASSWORD_HASH')
    return ReviewLogin(value) if value else None
