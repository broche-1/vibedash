"""Owner-approved OAuth code + S256 PKCE for registered assistant clients.

Tokens are issued directly to a connector's token endpoint client, never chat.
Existing device credentials and pairings are deliberately unchanged.
"""
import base64
import hashlib
import hmac
from html import escape
import json
import os
import re
import secrets
import time
from urllib.parse import parse_qs, urlencode, urlsplit

SCOPE = 'tablet:manage'
TOKEN_SECONDS = 30 * 24 * 60 * 60


def initialize(db):
    db.execute('''CREATE TABLE IF NOT EXISTS assistant_oauth_codes (
        code_hash TEXT PRIMARY KEY, client_id TEXT NOT NULL, redirect_uri TEXT NOT NULL,
        challenge TEXT NOT NULL, device_id TEXT NOT NULL, subject TEXT NOT NULL,
        expires_at INTEGER NOT NULL)''')
    db.execute('''CREATE TABLE IF NOT EXISTS assistant_oauth_tokens (
        token_hash TEXT PRIMARY KEY, expires_at INTEGER NOT NULL)''')
    now = int(time.time())
    db.execute('DELETE FROM assistant_oauth_codes WHERE expires_at <= ?', (now,))
    db.execute('DELETE FROM agent_memberships WHERE token_hash IN (SELECT token_hash FROM assistant_oauth_tokens WHERE expires_at <= ?)', (now,))
    db.execute('DELETE FROM agent_credentials WHERE token_hash IN (SELECT token_hash FROM assistant_oauth_tokens WHERE expires_at <= ?)', (now,))
    db.execute('DELETE FROM assistant_oauth_tokens WHERE expires_at <= ? OR token_hash NOT IN (SELECT token_hash FROM agent_credentials)', (now,))


def clients():
    """Explicit operator registration; never trust a callback supplied by a prompt."""
    configured = json.loads(os.environ.get('WONDERFRAMED_OAUTH_CLIENTS', '{}'))
    if not isinstance(configured, dict):
        raise ValueError('OAuth clients must be an object.')
    for identifier, client in configured.items():
        if not isinstance(client, dict) or not isinstance(client.get('name'), str):
            raise ValueError('Each OAuth client needs a display name.')
        redirects = client.get('redirect_uris')
        if not isinstance(redirects, list) or not redirects:
            raise ValueError('Each OAuth client needs exact HTTPS redirect URIs.')
        for uri in redirects:
            parsed = urlsplit(uri)
            if (parsed.scheme != 'https' or not parsed.hostname or parsed.username or
                    parsed.password or parsed.fragment or any(ord(c) <= 32 for c in uri)):
                raise ValueError('Use HTTPS redirect URIs without credentials or fragments.')
    return configured


def authorization(params):
    client = clients().get(params.get('client_id'))
    if not client or params.get('redirect_uri') not in client['redirect_uris']:
        raise ValueError('Unknown assistant or callback. The connector must be registered first.')
    if (params.get('response_type') != 'code' or params.get('scope') != SCOPE or
            params.get('code_challenge_method') != 'S256' or
            not re.fullmatch(r'[A-Za-z0-9_-]{43}', params.get('code_challenge', '')) or
            not 16 <= len(params.get('state', '')) <= 1024):
        raise ValueError('Use authorization code, tablet:manage, S256 PKCE, and a random state.')
    return client


def exchange(db, params, hash_token, now):
    if params.get('grant_type') != 'authorization_code':
        raise ValueError('unsupported_grant_type')
    if params.get('client_id') not in clients():
        raise ValueError('invalid_client')
    code = params.get('code', '')
    verifier = params.get('code_verifier', '')
    if not re.fullmatch(r'[A-Za-z0-9._~-]{43,128}', verifier):
        raise ValueError('invalid_grant')
    row = db.execute('SELECT client_id,redirect_uri,challenge,device_id,subject,expires_at FROM assistant_oauth_codes WHERE code_hash=?', (hash_token(code),)).fetchone()
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode('ascii')).digest()).decode().rstrip('=')
    if (not row or row[0] != params.get('client_id') or row[1] != params.get('redirect_uri') or
            row[1] not in clients()[row[0]]['redirect_uris'] or row[5] <= now or
            not hmac.compare_digest(row[2], challenge) or
            not db.execute('SELECT 1 FROM device_owners WHERE device_id=? AND subject=?', (row[3], row[4])).fetchone()):
        raise ValueError('invalid_grant')
    db.execute('DELETE FROM assistant_oauth_codes WHERE code_hash=?', (hash_token(code),))
    token = secrets.token_urlsafe(32)
    digest = hash_token(token)
    db.execute('INSERT INTO agent_credentials VALUES (?,?)', (digest, row[3]))
    db.execute('INSERT INTO agent_memberships VALUES (?,?)', (digest, row[4]))
    db.execute('INSERT INTO assistant_oauth_tokens VALUES (?,?)', (digest, now + TOKEN_SECONDS))
    return {'access_token': token, 'token_type': 'Bearer', 'expires_in': TOKEN_SECONDS, 'scope': SCOPE}


class HandlerMixin:
    def dispatch_assistant_oauth(self, method):
        route = urlsplit(self.path).path
        if route not in ('/.well-known/oauth-authorization-server', '/oauth/authorize', '/oauth/token'):
            return False
        if not self.app_origin:
            self.send_error(404)
            return True
        if route == '/.well-known/oauth-authorization-server' and method == 'GET':
            self.send_json(200, {'issuer': self.app_origin,
                'authorization_endpoint': self.app_origin + '/oauth/authorize',
                'token_endpoint': self.app_origin + '/oauth/token',
                'response_types_supported': ['code'], 'grant_types_supported': ['authorization_code'],
                'code_challenge_methods_supported': ['S256'],
                'token_endpoint_auth_methods_supported': ['none'], 'scopes_supported': [SCOPE]})
            return True
        if route == '/oauth/token' and method == 'POST':
            try:
                params = self.portal_form(max_fields=6)
                with self.app_connect() as db, db:
                    db.execute('BEGIN IMMEDIATE')
                    result = exchange(db, params, self.app_hash, int(time.time()))
            except (ValueError, UnicodeError):
                self.send_json(400, {'error': 'invalid_grant'})
            else:
                self.send_json(200, result)
            return True
        if route != '/oauth/authorize' or method not in ('GET', 'POST'):
            self.send_error(405)
            return True
        try:
            if method == 'GET':
                query = parse_qs(urlsplit(self.path).query, strict_parsing=True, max_num_fields=8)
                if any(len(v) != 1 for v in query.values()):
                    raise ValueError('Repeated authorization parameter.')
                params = {k: v[0] for k, v in query.items()}
            else:
                params = self.portal_form(max_fields=12)
            client = authorization(params)
        except (ValueError, UnicodeError, TypeError, KeyError):
            self.send_json(400, {'error': 'invalid_request', 'error_description': 'Use a registered connector, exact callback, and S256 PKCE.'})
            return True
        account = self.portal_account()
        if account is None:
            return True
        if account.subject is None:
            self.send_error(403)
            return True
        with self.app_connect() as db, db:
            if method == 'POST':
                if not hmac.compare_digest(params.get('csrf', ''), account.csrf):
                    self.send_error(403)
                    return True
                callback = params['redirect_uri']
                separator = '&' if urlsplit(callback).query else '?'
                if params.get('decision') == 'deny':
                    self.redirect(callback + separator + urlencode({'error': 'access_denied', 'state': params['state'], 'iss': self.app_origin}))
                    return True
                device = params.get('device', '')
                if params.get('decision') != 'approve' or not self.app_owner(db, account, device):
                    self.send_error(403)
                    return True
                if db.execute('SELECT COUNT(*) FROM assistant_oauth_codes WHERE subject=?', (account.subject,)).fetchone()[0] >= 20:
                    self.send_error(429)
                    return True
                code = secrets.token_urlsafe(32)
                db.execute('INSERT INTO assistant_oauth_codes VALUES (?,?,?,?,?,?,?)',
                    (self.app_hash(code), params['client_id'], callback, params['code_challenge'], device, account.subject, int(time.time()) + 120))
                self.redirect(callback + separator + urlencode({'code': code, 'state': params['state'], 'iss': self.app_origin}))
                return True
            rows = db.execute('SELECT device_id,name FROM device_owners WHERE subject=?', (account.subject,)).fetchall()
        hidden = ''.join(f'<input type="hidden" name="{key}" value="{escape(params[key], quote=True)}">' for key in
            ('client_id', 'redirect_uri', 'response_type', 'scope', 'state', 'code_challenge', 'code_challenge_method'))
        options = ''.join(f'<option value="{escape(device, quote=True)}">{escape(name)}</option>' for device, name in rows)
        self.household_page(f'<h1>Connect {escape(client["name"])}</h1><p>Choose the tablet this assistant may manage. It can read tablet status, replace content, change tile protection, and manage household access. Approve only an assistant you trust with full tablet access.</p><p>Your existing tablet pairing and saved content stay in place. Access expires after 30 days; you can revoke it under Access &amp; removal.</p><form method="post" action="/oauth/authorize">{hidden}<input type="hidden" name="csrf" value="{account.csrf}"><label>Tablet <select name="device">{options}</select></label><button name="decision" value="approve">Allow tablet access</button><button name="decision" value="deny">Cancel</button></form>', form_redirect=params['redirect_uri'])
        return True
