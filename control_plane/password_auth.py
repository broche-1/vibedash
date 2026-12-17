"""Local username accounts sharing the portal's existing owner sessions."""
import hashlib
import hmac
from html import escape
import re
import secrets
import time
from threading import BoundedSemaphore
from urllib.parse import parse_qs, urlsplit

if __package__:
    from . import portal_auth, assistant_oauth, onboarding
else:
    import portal_auth, assistant_oauth, onboarding

COOKIE = '__Host-wonderframed-account-form'
PASSWORD_WORKERS = BoundedSemaphore(2)


def initialize(db):
    db.execute('CREATE TABLE IF NOT EXISTS password_accounts (username TEXT PRIMARY KEY, subject TEXT UNIQUE NOT NULL, salt TEXT NOT NULL, digest TEXT NOT NULL)')
    db.execute('CREATE TABLE IF NOT EXISTS password_attempts (bucket TEXT NOT NULL, at INTEGER NOT NULL)')
    db.execute('CREATE INDEX IF NOT EXISTS password_attempt_bucket ON password_attempts(bucket, at)')


def digest(password, salt):
    return hashlib.scrypt(password.encode('utf-8'), salt=bytes.fromhex(salt), n=16384, r=8, p=1, dklen=32).hex()


def page(handler, template, context=None, error='', status=200):
    context = context or {}
    nonce = secrets.token_urlsafe(32)
    fields = '<input type="hidden" name="nonce" value="' + nonce + '">'
    for key in ('code', 'invite', 'oauth_return'):
        fields += f'<input type="hidden" name="{key}" value="{escape(context.get(key, ""), quote=True)}">'
    body = template.replace('<!--account-fields-->', fields).replace('<!--account-error-->', escape(error))
    handler.send_body(status, 'text/html; charset=utf-8', body.encode(), google_login=True,
                      cookies=(portal_auth.cookie_header(COOKIE, nonce, 600),), referrer_policy='same-origin')


def destination(form, origin):
    target = form.get('oauth_return', '')
    if target:
        if not target.startswith('/oauth/authorize?') or len(target) > 4096:
            raise ValueError('Invalid authorization return.')
        values = parse_qs(urlsplit(target).query, strict_parsing=True, max_num_fields=16)
        if any(len(v) != 1 for v in values.values()):
            raise ValueError('Repeated authorization parameter.')
        assistant_oauth.authorization({k: v[0] for k, v in values.items()}, origin + '/mcp')
        return target
    invite = form.get('invite', '')
    if re.fullmatch(r'[A-Za-z0-9_-]{43}', invite):
        return '/portal/join#invite=' + invite
    code = onboarding.normalize(form.get('code', ''))
    return '/portal#code=' + code if onboarding.valid_code(code) else '/portal'


def submit(handler, template):
    try:
        form = handler.portal_form(max_fields=8)
        nonce = portal_auth.read_cookie(handler.headers, COOKIE)
        if (not nonce or not hmac.compare_digest(form.get('nonce', ''), nonce) or
                handler.headers.get('Origin', handler.app_origin) != handler.app_origin):
            raise ValueError('Invalid account request.')
        target = destination(form, handler.app_origin)
    except (ValueError, TypeError, KeyError, UnicodeError):
        handler.send_error(400)
        return
    username = form.get('username', '').strip().lower()
    password = form.get('password', '')
    if not re.fullmatch(r'[a-z0-9][a-z0-9_.-]{2,31}', username) or not 1 <= len(password) <= 256:
        page(handler, template, form, 'Use a username of 3–32 letters, numbers, dots, underscores or hyphens and a password of up to 256 characters.', 400)
        return
    now = int(time.time())
    # Persist limits across workers and restarts; never trust forwarded IP headers.
    buckets = (('user:' + username, 10), ('ip:' + handler.client_address[0], 40), ('global', 300))
    with handler.app_connect() as db, db:
        db.execute('BEGIN IMMEDIATE')
        db.execute('DELETE FROM password_attempts WHERE at<=?', (now - 600,))
        if any(db.execute('SELECT COUNT(*) FROM password_attempts WHERE bucket=?', (b,)).fetchone()[0] >= limit for b, limit in buckets):
            handler.send_error(429, 'Too many account attempts. Try again in ten minutes.')
            return
        db.executemany('INSERT INTO password_attempts VALUES (?,?)', [(b, now) for b, _ in buckets])
        row = db.execute('SELECT subject,salt,digest FROM password_accounts WHERE username=?', (username,)).fetchone()
    signup = handler.path == '/portal/signup'
    if signup and len(password) < 15:
        page(handler, template, form, 'Choose a password with at least 15 characters. Spaces and password managers are welcome.', 400)
        return
    salt = row[1] if row else secrets.token_hex(16)
    if not PASSWORD_WORKERS.acquire(blocking=False):
        handler.send_error(503, "Account service is busy. Try again shortly.")
        return
    try:
        hashed = digest(password, salt)
    finally:
        PASSWORD_WORKERS.release()
    if signup:
        if row:
            page(handler, template, form, 'That username is unavailable. Choose another or sign in.', 400)
            return
        subject = 'wonderframed:local:' + secrets.token_hex(32)
    elif not row or not hmac.compare_digest(hashed, row[2]):
        page(handler, template, form, 'Username or password is incorrect.', 401)
        return
    else:
        subject = row[0]
    session = secrets.token_urlsafe(32)
    old = portal_auth.read_cookie(handler.headers, portal_auth.SESSION_COOKIE)
    with handler.app_connect() as db, db:
        db.execute('BEGIN IMMEDIATE')
        if signup:
            # A concurrent registration must never adopt an existing account.
            if db.execute('SELECT 1 FROM password_accounts WHERE username=?', (username,)).fetchone():
                page(handler, template, form, 'That username is unavailable. Choose another or sign in.', 400)
                return
            db.execute('INSERT INTO password_accounts VALUES (?,?,?,?)', (username, subject, salt, hashed))
        db.execute('DELETE FROM portal_sessions WHERE expires_at<=? OR token_hash=?', (now, portal_auth.token_hash(old) if old else None))
        db.execute('INSERT INTO portal_sessions VALUES (?,?,?)', (portal_auth.token_hash(session), subject, now + portal_auth.SESSION_SECONDS))
    handler.redirect(target, portal_auth.cookie_header(COOKIE, '', 0),
                     portal_auth.cookie_header(portal_auth.SESSION_COOKIE, session, portal_auth.SESSION_SECONDS))
