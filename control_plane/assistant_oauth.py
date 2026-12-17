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
import threading
from urllib.request import Request
from urllib.error import URLError
from urllib.parse import parse_qs, urlencode, urlsplit

SCOPE = 'tablet:manage'
TOKEN_SECONDS = 30 * 24 * 60 * 60
OPENAI_CLIENT = 'https://chatgpt.com/oauth/client.json'
OPENAI_CALLBACK = 'https://chatgpt.com/connector_platform_oauth_redirect'
OPENAI_SUBMISSION_CLIENT = 'https://chatgpt.com/oauth/X0pcu6ciU7Zc/client.json'
OPENAI_SUBMISSION_CALLBACK = 'https://chatgpt.com/connector/oauth/X0pcu6ciU7Zc'
OPENAI_CLIENTS = {
    OPENAI_CLIENT: OPENAI_CALLBACK,
    OPENAI_SUBMISSION_CLIENT: OPENAI_SUBMISSION_CALLBACK,
}
CLAUDE_CLIENT = 'https://claude.ai/oauth/mcp-oauth-client-metadata'
CLAUDE_CALLBACK = 'https://claude.ai/api/mcp/auth_callback'
PINNED_CLIENTS = {
    **{identifier: ('ChatGPT', callback) for identifier, callback in OPENAI_CLIENTS.items()},
    CLAUDE_CLIENT: ('Claude', CLAUDE_CALLBACK),
}
_metadata_lock = threading.Lock()
_metadata_cache = None


def pinned_client(identifier):
    # Pinned public document only: no user-controlled fetch URLs or redirects.
    global _metadata_cache
    if identifier not in PINNED_CLIENTS:
        raise ValueError('Unknown assistant client.')
    name, callback = PINNED_CLIENTS[identifier]
    if __package__:
        from .portal_auth import google_http
    else:
        from portal_auth import google_http
    with _metadata_lock:
        if _metadata_cache is None:
            _metadata_cache = {}
        cached = _metadata_cache.get(identifier)
        if cached and cached[0] > time.monotonic():
            return cached[1]
        try:
            with google_http.open(Request(identifier, headers={
                    'Accept': 'application/json',
                    'User-Agent': 'Wonderframed/1.0 (+https://vibedash-phi.vercel.app)',
                }), timeout=5) as response:
                raw = response.read(16385)
                if len(raw) > 16384:
                    raise ValueError('Client metadata too large.')
                data = json.loads(raw)
            # Claude publishes the standard singular field; OpenAI also publishes
            # its supported-methods list. Never infer public-client support.
            methods = data.get('token_endpoint_auth_methods_supported', [])
            public = (data.get('token_endpoint_auth_method') == 'none'
                      if identifier == CLAUDE_CLIENT else
                      isinstance(methods, list) and 'none' in methods)
            if (data.get('client_id') != identifier or
                    data.get('redirect_uris') != [callback] or
                    not public):
                raise ValueError('Unexpected assistant client metadata.')
        except (URLError, TimeoutError, ValueError, TypeError, AttributeError) as error:
            raise ValueError('Assistant client metadata could not be verified.') from error
        client = {'name': name, 'redirect_uris': [callback]}
        _metadata_cache[identifier] = (time.monotonic() + 300, client)
        return client


def openai_client(identifier=OPENAI_CLIENT):
    # Retain the existing helper for callers and registered OpenAI tests.
    if identifier not in OPENAI_CLIENTS:
        raise ValueError('Unknown OpenAI client.')
    return pinned_client(identifier)


def client_for(identifier):
    if identifier in OPENAI_CLIENTS:
        return openai_client(identifier)
    if identifier == CLAUDE_CLIENT:
        return pinned_client(identifier)
    return clients().get(identifier)



def initialize(db):
    db.execute('''CREATE TABLE IF NOT EXISTS assistant_oauth_codes (
        code_hash TEXT PRIMARY KEY, client_id TEXT NOT NULL, redirect_uri TEXT NOT NULL,
        challenge TEXT NOT NULL, device_id TEXT NOT NULL, subject TEXT NOT NULL,
        expires_at INTEGER NOT NULL)''')
    db.execute('''CREATE TABLE IF NOT EXISTS assistant_oauth_tokens (
        token_hash TEXT PRIMARY KEY, expires_at INTEGER NOT NULL)''')
    # Separate bindings preserve the existing table layouts for rollback compatibility.
    db.execute('CREATE TABLE IF NOT EXISTS assistant_oauth_resources (identifier_hash TEXT PRIMARY KEY, resource TEXT NOT NULL)')
    db.execute('CREATE TABLE IF NOT EXISTS assistant_oauth_attempts (\n        code_hash TEXT PRIMARY KEY, device_id TEXT NOT NULL, subject TEXT NOT NULL,\n        approved_at INTEGER NOT NULL, completed_at INTEGER)')
    now = int(time.time())
    db.execute('DELETE FROM assistant_oauth_codes WHERE expires_at <= ?', (now,))
    db.execute('DELETE FROM agent_memberships WHERE token_hash IN (SELECT token_hash FROM assistant_oauth_tokens WHERE expires_at <= ?)', (now,))
    db.execute('DELETE FROM agent_credentials WHERE token_hash IN (SELECT token_hash FROM assistant_oauth_tokens WHERE expires_at <= ?)', (now,))
    db.execute('DELETE FROM assistant_oauth_tokens WHERE expires_at <= ? OR token_hash NOT IN (SELECT token_hash FROM agent_credentials)', (now,))
    db.execute('DELETE FROM assistant_oauth_resources WHERE identifier_hash NOT IN (SELECT code_hash FROM assistant_oauth_codes UNION SELECT token_hash FROM assistant_oauth_tokens)')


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


def provider_client(provider):
    registered = clients()
    if provider in registered:
        return provider
    matches = [identifier for identifier, client in registered.items() if client['name'].casefold() == provider.casefold()]
    return matches[0] if len(matches) == 1 else None


def preferred_tablet(db, subject, client_id, rows):
    # A recent explicit setup request is a hint, never authorization. Ownership is
    # checked in this join and checked again when the consent form is submitted.
    provider = 'muse' if provider_client('muse') == client_id else None
    if provider:
        targets = db.execute("""SELECT DISTINCT c.device_id FROM assistant_connections c
            JOIN device_owners o ON o.device_id=c.device_id
            WHERE o.subject=? AND c.provider=? AND c.expires_at>? AND c.approved=0""",
            (subject, provider, int(time.time()))).fetchall()
        if len(targets) == 1:
            return targets[0][0]
    return rows[0][0] if len(rows) == 1 else None


def authorization(params, resource=None):
    client = client_for(params.get('client_id'))
    if not client or params.get('redirect_uri') not in client['redirect_uris']:
        raise ValueError('Unknown assistant or callback. The connector must be registered first.')
    if ((params.get('resource') and params.get('resource') != resource) or
            (params.get('client_id') in PINNED_CLIENTS and (not resource or params.get('resource') != resource))):
        raise ValueError('Use the canonical MCP resource.')
    if (params.get('response_type') != 'code' or params.get('scope') != SCOPE or
            params.get('code_challenge_method') != 'S256' or
            not re.fullmatch(r'[A-Za-z0-9_-]{43}', params.get('code_challenge', '')) or
            not 16 <= len(params.get('state', '')) <= 1024):
        raise ValueError('Use authorization code, tablet:manage, S256 PKCE, and a random state.')
    return client


def exchange(db, params, hash_token, now):
    if params.get('grant_type') != 'authorization_code':
        raise ValueError('unsupported_grant_type')
    code = params.get('code', '')
    verifier = params.get('code_verifier', '')
    if not re.fullmatch(r'[A-Za-z0-9._~-]{43,128}', verifier):
        raise ValueError('invalid_grant')
    row = db.execute("SELECT c.client_id,c.redirect_uri,c.challenge,c.device_id,c.subject,c.expires_at,COALESCE(r.resource, '') FROM assistant_oauth_codes c LEFT JOIN assistant_oauth_resources r ON r.identifier_hash=c.code_hash WHERE c.code_hash=?", (hash_token(code),)).fetchone()
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode('ascii')).digest()).decode().rstrip('=')
    if (not row or row[0] != params.get('client_id') or row[1] != params.get('redirect_uri') or
            row[5] <= now or row[6] != params.get('resource', '') or
            not hmac.compare_digest(row[2], challenge) or
            not db.execute('SELECT 1 FROM device_owners WHERE device_id=? AND subject=?', (row[3], row[4])).fetchone()):
        raise ValueError('invalid_grant')
    client = client_for(params.get('client_id'))
    if not client or row[1] not in client['redirect_uris']:
        raise ValueError('invalid_client')
    db.execute('UPDATE assistant_oauth_attempts SET completed_at=? WHERE code_hash=?', (now,hash_token(code)))
    db.execute('DELETE FROM assistant_oauth_codes WHERE code_hash=?', (hash_token(code),))
    db.execute('DELETE FROM assistant_oauth_resources WHERE identifier_hash=?', (hash_token(code),))
    token = secrets.token_urlsafe(32)
    digest = hash_token(token)
    db.execute('INSERT INTO agent_credentials VALUES (?,?)', (digest, row[3]))
    db.execute('INSERT INTO agent_memberships VALUES (?,?)', (digest, row[4]))
    db.execute('INSERT INTO assistant_oauth_tokens VALUES (?,?)', (digest, now + TOKEN_SECONDS))
    if row[6]:
        db.execute('INSERT INTO assistant_oauth_resources VALUES (?,?)', (digest, row[6]))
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
                'authorization_response_iss_parameter_supported': True,
                'client_id_metadata_document_supported': True,
                'authorization_endpoint': self.app_origin + '/oauth/authorize',
                'token_endpoint': self.app_origin + '/oauth/token',
                'response_types_supported': ['code'], 'grant_types_supported': ['authorization_code'],
                'code_challenge_methods_supported': ['S256'],
                'token_endpoint_auth_methods_supported': ['none'], 'scopes_supported': [SCOPE]})
            return True
        if route == '/oauth/token' and method == 'POST':
            try:
                params = self.portal_form(max_fields=8)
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
                query = parse_qs(urlsplit(self.path).query, strict_parsing=True, max_num_fields=16)
                if any(len(v) != 1 for v in query.values()):
                    raise ValueError('Repeated authorization parameter.')
                params = {k: v[0] for k, v in query.items()}
            else:
                params = self.portal_form(max_fields=16)
            client = authorization(params, self.app_origin + '/mcp')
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
                if params.get('resource'):
                    db.execute('INSERT INTO assistant_oauth_resources VALUES (?,?)', (self.app_hash(code), params['resource']))
                db.execute('INSERT INTO assistant_oauth_attempts VALUES (?,?,?,?,NULL)',(self.app_hash(code),device,account.subject,int(time.time())))
                db.execute('DELETE FROM assistant_oauth_attempts WHERE device_id=? AND subject=? AND rowid NOT IN (SELECT rowid FROM assistant_oauth_attempts WHERE device_id=? AND subject=? ORDER BY rowid DESC LIMIT 20)',(device,account.subject,device,account.subject))
                self.redirect(callback + separator + urlencode({'code': code, 'state': params['state'], 'iss': self.app_origin}))
                return True
            rows = db.execute('SELECT device_id,name FROM device_owners WHERE subject=?', (account.subject,)).fetchall()
            preferred = preferred_tablet(db, account.subject, params['client_id'], rows)
        hidden = ''.join(f'<input type="hidden" name="{key}" value="{escape(params[key], quote=True)}">' for key in
            ('client_id', 'redirect_uri', 'response_type', 'scope', 'state', 'code_challenge', 'code_challenge_method'))
        if params.get('resource'):
            hidden += '<input type="hidden" name="resource" value="' + escape(params['resource'], quote=True) + '">'
        options = ('<option value="" disabled selected>Choose your tablet</option>' if not preferred else '')
        options += ''.join(f'<option value="{escape(device, quote=True)}"' + (' selected' if device == preferred else '') + f'>{escape(name)}</option>' for device, name in rows)
        self.household_page(
            f'<p class="eyebrow">One last step</p><h1>Connect {escape(client["name"])}</h1>'
            '<p>Let your assistant create and manage screens on this tablet.</p>'
            f'<form method="post" action="/oauth/authorize">{hidden}<input type="hidden" name="csrf" value="{account.csrf}">'
            f'<label>Tablet <select name="device" required>{options}</select></label>'
            '<p><strong>This gives full tablet access:</strong> read tablet content, publish dashboards, switch screens, change protection and manage household access.</p>'
            '<button name="decision" value="approve">Allow tablet access</button><button name="decision" value="deny" formnovalidate>Cancel</button></form>'
            f'<p>After approval, return to <strong>{escape(client["name"])}</strong> to finish connecting and choose a starter dashboard.</p>'
            '<details><summary>Access details</summary><p>Your pairing and saved content stay in place. Access expires after 30 days. Revoke access in the tablet portal under Access &amp; removal.</p>'
            f'<p>Returning securely to <strong>{escape(urlsplit(params["redirect_uri"]).hostname)}</strong>. Approval alone does not confirm connection; your assistant verifies it next.</p></details>',
            form_redirect=params['redirect_uri'])
        return True


def connection_notice(db, subject, device_id):
    if not subject:
        return None
    row = db.execute('SELECT approved_at,completed_at FROM assistant_oauth_attempts WHERE subject=? AND device_id=? ORDER BY rowid DESC LIMIT 1',(subject,device_id)).fetchone()
    if not row or row[1]:
        return None
    if int(time.time()) - row[0] <= 120:
        return 'Access approved. Waiting for your assistant to finish connecting. Return to the assistant to check its confirmation.'
    return 'Your assistant did not finish connecting after approval. Return to the assistant and start a new connection. Your tablet pairing and saved content are unchanged.'
