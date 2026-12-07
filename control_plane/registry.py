"""Prototype device registry. Run behind an HTTPS proxy for tablet access."""

import argparse
import base64
import binascii
from contextlib import closing
from datetime import datetime, timezone
from html import escape
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
from string import Template
import time
from urllib.parse import parse_qs, urlsplit
from urllib.error import URLError

if __package__:
    from . import portal_auth
else:
    import portal_auth

token_hash = portal_auth.token_hash

PAIRING_TTL_SECONDS = 600
MAX_PENDING_PAIRINGS = 100
HISTORY_LIMIT = 25
DEPLOYMENT_ID = re.compile(r"[a-f0-9]{32}")
DEVICE_ONLINE_SECONDS = 60
DISPLAY_HEADER = "X-VibeDash-Displayed-Deployment"
DEPLOYMENT_FAILURES = {
    "cross_origin_redirect": "The page redirected to a different origin",
    "http_error": "The host returned an HTTP error",
    "network_error": "Android could not load the page",
    "renderer_exited": "The WebView renderer exited",
    "load_timeout": "The page did not become visible in time",
}


def connect(path):
    db = sqlite3.connect(path)
    with db:
        db.execute("""
            CREATE TABLE IF NOT EXISTS devices (
                id TEXT PRIMARY KEY,
                token_hash TEXT NOT NULL UNIQUE,
                url TEXT
            )
        """)
        db.execute("""
            CREATE TABLE IF NOT EXISTS pairings (
                token_hash TEXT PRIMARY KEY,
                code TEXT NOT NULL UNIQUE,
                expires_at INTEGER NOT NULL
            )
        """)
        db.execute("""
            CREATE TABLE IF NOT EXISTS deployments (
                device_id TEXT NOT NULL,
                id TEXT NOT NULL,
                url TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending',
                PRIMARY KEY (device_id, id)
            )
        """)
        db.execute("""
            CREATE TABLE IF NOT EXISTS agent_credentials (
                token_hash TEXT PRIMARY KEY,
                device_id TEXT NOT NULL
            )
        """)
        db.execute("""
            CREATE TABLE IF NOT EXISTS rollback_sources (
                device_id TEXT NOT NULL,
                deployment_id TEXT NOT NULL,
                target_id TEXT NOT NULL,
                PRIMARY KEY (device_id, deployment_id)
            )
        """)
        db.execute("""
            CREATE TABLE IF NOT EXISTS deployment_failures (
                device_id TEXT NOT NULL,
                deployment_id TEXT NOT NULL,
                reason TEXT NOT NULL,
                PRIMARY KEY (device_id, deployment_id)
            )
        """)
        db.execute("""
            CREATE TABLE IF NOT EXISTS device_owners (
                device_id TEXT PRIMARY KEY,
                subject TEXT NOT NULL,
                name TEXT NOT NULL
            )
        """)
        db.execute("CREATE TABLE IF NOT EXISTS revoked_devices (token_hash TEXT PRIMARY KEY)")
        db.execute("""
            CREATE TABLE IF NOT EXISTS device_heartbeats (
                device_id TEXT PRIMARY KEY,
                last_seen INTEGER NOT NULL,
                displayed_id TEXT
            )
        """)
        db.execute("""
            CREATE TABLE IF NOT EXISTS portal_signins (
                state_hash TEXT PRIMARY KEY,
                verifier TEXT NOT NULL,
                pairing_code TEXT,
                expires_at INTEGER NOT NULL
            )
        """)
        db.execute("""
            CREATE TABLE IF NOT EXISTS portal_sessions (
                token_hash TEXT PRIMARY KEY,
                subject TEXT NOT NULL,
                expires_at INTEGER NOT NULL
            )
        """)
    return db


def app_url(value):
    try:
        url = urlsplit(value)
        if (
            len(value) > 4096
            or any(not char.isascii() or ord(char) <= 32 or char in "\\\x7f" for char in value)
            or not value.startswith("https://")
            or not url.hostname
            or re.search(r'[%](?![0-9A-Fa-f]{2})|[<>"{}|^`]', value)
            or url.username is not None
            or url.password is not None
            or url.port not in (None, 443)
        ):
            raise ValueError
    except ValueError as error:
        raise argparse.ArgumentTypeError("Use an HTTPS URL on the default port without credentials.") from error
    return value


def claim_device(db, code, device_id):
    db.execute("BEGIN IMMEDIATE")
    pairing = db.execute(
        "SELECT token_hash FROM pairings WHERE code = ? AND expires_at > ?",
        (code.upper(), int(time.time())),
    ).fetchone()
    if pairing is None:
        raise ValueError("Pairing code is invalid or expired.")
    try:
        db.execute("INSERT INTO devices (id, token_hash) VALUES (?, ?)", (device_id, pairing[0]))
    except sqlite3.IntegrityError as error:
        raise ValueError("That device name is already in use.") from error
    db.execute("DELETE FROM pairings WHERE token_hash = ?", (pairing[0],))


def assign_device(db, device_id, url, deployment_id=None, rollback_of=None):
    deployment_id = deployment_id or secrets.token_hex(16)
    existing = deployment(db, device_id, deployment_id)
    if existing:
        if existing["url"] != url or existing.get("rollback_of") != rollback_of:
            raise ValueError("This deployment ID is already used for a different request.")
        return existing
    result = db.execute("UPDATE devices SET url = ? WHERE id = ?", (url, device_id))
    if result.rowcount == 0:
        raise ValueError("Unknown device.")
    db.execute("UPDATE deployments SET status = 'superseded' WHERE device_id = ? AND status = 'pending'",
               (device_id,))
    db.execute("INSERT INTO deployments (device_id, id, url) VALUES (?, ?, ?)",
               (device_id, deployment_id, url))
    if rollback_of:
        db.execute("INSERT INTO rollback_sources VALUES (?, ?, ?)",
                   (device_id, deployment_id, rollback_of))
    return deployment(db, device_id, deployment_id)


def deployment_records(db, device_id, deployment_id=None, limit=1):
    rows = db.execute("""
        SELECT d.id, d.url, d.status,
               d.rowid = (SELECT MAX(rowid) FROM deployments WHERE device_id = ?),
               r.target_id, f.reason
        FROM deployments d
        LEFT JOIN rollback_sources r ON r.device_id = d.device_id AND r.deployment_id = d.id
        LEFT JOIN deployment_failures f ON f.device_id = d.device_id AND f.deployment_id = d.id
        WHERE d.device_id = ? AND (? IS NULL OR d.id = ?)
        ORDER BY d.rowid DESC LIMIT ?
    """, (device_id, device_id, deployment_id, deployment_id, limit)).fetchall()
    return [
        {"id": identifier, "url": url, "status": status, "current": bool(current),
         **({"rollback_of": target} if target else {}),
         **({"failure_reason": reason} if reason else {})}
        for identifier, url, status, current, target, reason in rows
    ]


def deployment(db, device_id, deployment_id=None):
    records = deployment_records(db, device_id, deployment_id)
    return records[0] if records else None


def previous_active_deployment(db, device_id):
    return db.execute("""
        SELECT id, url
        FROM deployments
        WHERE device_id = ? AND status = 'active'
          AND rowid < (SELECT MAX(rowid) FROM deployments WHERE device_id = ?)
        ORDER BY rowid DESC LIMIT 1
    """, (device_id, device_id)).fetchone()


def rollback_device(db, device_id, request_id, target_id, current_id):
    existing = deployment(db, device_id, request_id)
    if existing:
        if existing.get("rollback_of") != target_id:
            raise ValueError("This deployment ID is already used for a different request.")
        return existing
    current = deployment(db, device_id)
    if not current or current["id"] != current_id:
        raise ValueError("The current deployment has changed. Review it before rolling back.")
    target = deployment(db, device_id, target_id)
    if not target or target["current"] or target["status"] != "active":
        raise ValueError("Choose an earlier deployment that the tablet confirmed as active.")
    return assign_device(db, device_id, target["url"], request_id, rollback_of=target_id)


def valid_deployment_id(value):
    return isinstance(value, str) and DEPLOYMENT_ID.fullmatch(value) is not None


def record_heartbeat(db, device_id, displayed, now):
    if displayed == "none" or not db.execute(
        "SELECT 1 FROM deployments WHERE device_id = ? AND id = ?", (device_id, displayed),
    ).fetchone():
        displayed = None
    db.execute("""
        INSERT INTO device_heartbeats (device_id, last_seen, displayed_id) VALUES (?, ?, ?)
        ON CONFLICT(device_id) DO UPDATE
        SET last_seen = excluded.last_seen, displayed_id = excluded.displayed_id
    """, (device_id, now, displayed))


def device_health(db, device_id, now):
    row = db.execute("SELECT last_seen, displayed_id FROM device_heartbeats WHERE device_id = ?",
                     (device_id,)).fetchone()
    if row is None:
        return {"status": "unknown", "last_seen": None, "displayed": None}
    last_seen, displayed_id = row
    return {
        "status": "online" if now - last_seen < DEVICE_ONLINE_SECONDS else "offline",
        "last_seen": datetime.fromtimestamp(last_seen, timezone.utc).isoformat(),
        "displayed": deployment(db, device_id, displayed_id) if displayed_id else None,
    }


def issue_agent_token(db, device_id):
    if not db.execute("SELECT 1 FROM devices WHERE id = ?", (device_id,)).fetchone():
        raise ValueError("Unknown device.")
    token = secrets.token_urlsafe(32)
    db.execute("INSERT INTO agent_credentials VALUES (?, ?)", (token_hash(token), device_id))
    return token


def unpair_device(db, device_id):
    db.execute("INSERT INTO revoked_devices SELECT token_hash FROM devices WHERE id = ?", (device_id,))
    db.execute("DELETE FROM agent_credentials WHERE device_id = ?", (device_id,))
    db.execute("DELETE FROM device_heartbeats WHERE device_id = ?", (device_id,))
    db.execute("DELETE FROM rollback_sources WHERE device_id = ?", (device_id,))
    db.execute("DELETE FROM deployment_failures WHERE device_id = ?", (device_id,))
    db.execute("DELETE FROM deployments WHERE device_id = ?", (device_id,))
    db.execute("DELETE FROM device_owners WHERE device_id = ?", (device_id,))
    db.execute("DELETE FROM devices WHERE id = ?", (device_id,))


def serve(path, host, port, portal_password=None, google_signin=None):
    if portal_password is not None and google_signin is not None:
        raise ValueError("Configure either the bench operator or customer accounts.")
    csrf = secrets.token_urlsafe(32)
    portal_files = Path(__file__).with_name("portal")
    expected_login = f"operator:{portal_password}".encode("utf-8")

    class Handler(BaseHTTPRequestHandler):
        def bearer_token(self):
            scheme, _, token = self.headers.get("Authorization", "").partition(" ")
            if scheme.lower() == "bearer" and re.fullmatch(r"[A-Za-z0-9_-]{43}", token):
                return token
            return None

        def do_POST(self):
            if self.path == "/portal/login" and google_signin:
                self.start_google_signin()
                return
            if self.path in ("/portal/claim", "/portal/assign", "/portal/rollback",
                             "/portal/unpair", "/portal/grant", "/portal/revoke", "/portal/logout"):
                self.portal_submit()
                return
            if self.path in ("/v1/agent/deployments", "/v1/agent/rollback"):
                self.agent_request()
                return
            if self.path == "/v1/device/report":
                self.device_report()
                return
            if self.path != "/v1/device/pairing":
                self.send_error(404)
                return
            token = self.bearer_token()
            if token is None:
                self.send_error(401)
                return
            if self.headers.get("Transfer-Encoding") or self.headers.get("Content-Length", "0") != "0":
                self.send_error(400)
                return

            digest = token_hash(token)
            with closing(connect(path)) as db, db:
                db.execute("BEGIN IMMEDIATE")
                now = int(time.time())
                db.execute("DELETE FROM pairings WHERE expires_at <= ?", (now,))
                device = db.execute("SELECT 1 FROM devices WHERE token_hash = ?", (digest,)).fetchone()
                revoked = db.execute("SELECT 1 FROM revoked_devices WHERE token_hash = ?", (digest,)).fetchone()
                pairing = db.execute("SELECT code FROM pairings WHERE token_hash = ?", (digest,)).fetchone()
                if revoked:
                    status, payload = 410, {"error": "Tablet was unpaired."}
                elif device:
                    status, payload = 200, {"code": None}
                elif pairing:
                    status, payload = 200, {"code": pairing[0]}
                elif db.execute("SELECT COUNT(*) FROM pairings").fetchone()[0] >= MAX_PENDING_PAIRINGS:
                    status, payload = 429, {"error": "Pairing queue full"}
                else:
                    code = secrets.token_hex(4).upper()
                    result = db.execute(
                        "INSERT INTO pairings VALUES (?, ?, ?) ON CONFLICT(code) DO NOTHING",
                        (digest, code, now + PAIRING_TTL_SECONDS),
                    )
                    if result.rowcount:
                        status, payload = 201, {"code": code}
                    else:
                        status, payload = 503, {"error": "Retry pairing"}
            self.send_json(status, payload)

        def do_GET(self):
            if self.path == "/health":
                with closing(connect(path)) as db:
                    db.execute("SELECT 1 FROM devices LIMIT 1").fetchone()
                self.send_json(200, {"status": "ok", "service": "vibedash-registry"})
                return
            if google_signin and urlsplit(self.path).path == "/portal/callback":
                self.finish_google_signin()
                return
            if (self.path in ("/v1/agent/device", "/v1/agent/deployments")
                    or re.fullmatch(r"/v1/agent/deployments/[a-f0-9]{32}", self.path)):
                self.agent_request()
                return
            if self.path in ("/portal", "/portal/pair.js"):
                if self.path == "/portal/pair.js" and (google_signin or portal_password is not None):
                    self.send_body(200, "text/javascript; charset=utf-8", (portal_files / "pair.js").read_bytes())
                else:
                    account = self.portal_account()
                    if account is not None:
                        self.portal_page(account)
                return
            if self.path != "/v1/device/assignment":
                self.send_error(404)
                return

            token = self.bearer_token()
            displayed = self.headers.get(DISPLAY_HEADER)
            heartbeat = displayed == "none" or valid_deployment_id(displayed)
            row = None
            desired = None
            revoked = None
            if token:
                with closing(connect(path)) as db, db:
                    db.execute("BEGIN IMMEDIATE" if heartbeat else "BEGIN")
                    row = db.execute(
                        "SELECT id, url FROM devices WHERE token_hash = ?", (token_hash(token),)
                    ).fetchone()
                    if row:
                        desired = deployment(db, row[0])
                        if heartbeat:
                            record_heartbeat(db, row[0], displayed, int(time.time()))
                    else:
                        revoked = db.execute("SELECT 1 FROM revoked_devices WHERE token_hash = ?",
                                             (token_hash(token),)).fetchone()

            if row is None:
                self.send_error(410 if revoked else 401)
                return

            self.send_json(200, {"url": row[1], **({"deployment_id": desired["id"]} if desired else {})})

        def json_object(self):
            if self.headers.get("Transfer-Encoding") or self.headers.get_content_type() != "application/json":
                raise ValueError
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 8192:
                raise ValueError
            data = json.loads(self.rfile.read(length))
            if not isinstance(data, dict):
                raise ValueError
            return data

        def agent_request(self):
            token = self.bearer_token()
            if not token:
                self.send_error(401)
                return
            if self.command == "POST":
                rollback = self.path == "/v1/agent/rollback"
                try:
                    data = self.json_object()
                    deployment_id = data.get("id")
                    if not valid_deployment_id(deployment_id):
                        raise ValueError
                    if rollback:
                        target_id, current_id = data.get("target_id"), data.get("current_id")
                        if not all(map(valid_deployment_id, (target_id, current_id))):
                            raise ValueError
                    else:
                        url = data.get("url")
                        if not isinstance(url, str):
                            raise ValueError
                        url = app_url(url)
                except (ValueError, argparse.ArgumentTypeError):
                    error = ("Provide id, target_id, and current_id as 32-character lowercase hex IDs."
                             if rollback else "Provide a 32-character lowercase hex ID and an HTTPS URL.")
                    self.send_json(400, {"error": error})
                    return

            with closing(connect(path)) as db, db:
                db.execute("BEGIN IMMEDIATE" if self.command == "POST" else "BEGIN")
                row = db.execute("SELECT device_id FROM agent_credentials WHERE token_hash = ?",
                                 (token_hash(token),)).fetchone()
                if not row:
                    status, payload = 401, {"error": "Invalid agent credential."}
                elif self.command == "POST":
                    try:
                        if rollback:
                            payload = rollback_device(db, row[0], deployment_id, target_id, current_id)
                        else:
                            payload = assign_device(db, row[0], url, deployment_id)
                        status = 202
                    except ValueError as error:
                        status, payload = 409, {"error": str(error)}
                elif self.path == "/v1/agent/device":
                    owner = db.execute("SELECT name FROM device_owners WHERE device_id = ?", (row[0],)).fetchone()
                    status, payload = 200, {"device_id": row[0], "deployment": deployment(db, row[0]),
                                            "health": device_health(db, row[0], int(time.time())),
                                            **({"device_name": owner[0]} if owner else {})}
                elif self.path == "/v1/agent/deployments":
                    status, payload = 200, {"deployments": deployment_records(db, row[0], limit=HISTORY_LIMIT)}
                else:
                    found = deployment(db, row[0], self.path.rsplit("/", 1)[1])
                    status, payload = (200, found) if found else (404, {"error": "Unknown deployment."})
            self.send_json(status, payload)

        def device_report(self):
            token = self.bearer_token()
            if not token:
                self.send_error(401)
                return
            try:
                data = self.json_object()
                identifier = data.get("id")
                reported = data.get("status")
                reason = data.get("failure_reason")
                if not valid_deployment_id(identifier) or reported not in ("active", "failed"):
                    raise ValueError
                if reason is not None and (
                    reported != "failed" or not isinstance(reason, str) or reason not in DEPLOYMENT_FAILURES
                ):
                    raise ValueError
            except ValueError:
                self.send_json(400, {"error": "Provide a deployment ID and active or failed status."})
                return
            with closing(connect(path)) as db, db:
                db.execute("BEGIN IMMEDIATE")
                row = db.execute("SELECT id FROM devices WHERE token_hash = ?", (token_hash(token),)).fetchone()
                if row is None:
                    status, payload = 401, {"error": "Invalid device credential."}
                else:
                    desired = deployment(db, row[0])
                    if desired is None or desired["id"] != identifier:
                        status, payload = 409, {"error": "This deployment is no longer current."}
                    else:
                        db.execute("UPDATE deployments SET status = ? WHERE device_id = ? AND id = ?",
                                   (reported, row[0], identifier))
                        if reason:
                            db.execute("""
                                INSERT INTO deployment_failures VALUES (?, ?, ?)
                                ON CONFLICT(device_id, deployment_id) DO UPDATE SET reason = excluded.reason
                            """, (row[0], identifier, reason))
                        else:
                            db.execute("DELETE FROM deployment_failures WHERE device_id = ? AND deployment_id = ?",
                                       (row[0], identifier))
                        status, payload = 200, {"id": identifier, "status": reported}
            self.send_json(status, payload)

        def send_json(self, status, payload):
            self.send_body(status, "application/json", json.dumps(payload).encode("utf-8"))

        def send_body(self, status, content_type, body, *, google_login=False):
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            form_action = "'self' https://accounts.google.com" if google_login else "'self'"
            self.send_header("Content-Security-Policy",
                             "default-src 'none'; script-src 'self'; style-src 'unsafe-inline'; "
                             f"form-action {form_action}; frame-ancestors 'none'; base-uri 'none'")
            self.end_headers()
            self.wfile.write(body)

        def log_request(self, code="-", size="-"):
            route = urlsplit(self.path).path
            self.log_message('"%s %s" %s %s', self.command, route, str(code), str(size))

        def portal_account(self):
            if google_signin:
                session = portal_auth.read_cookie(self.headers, portal_auth.SESSION_COOKIE)
                if session:
                    with closing(connect(path)) as db:
                        row = db.execute(
                            "SELECT subject FROM portal_sessions WHERE token_hash = ? AND expires_at > ?",
                            (token_hash(session), int(time.time())),
                        ).fetchone()
                    if row:
                        return portal_auth.PortalAccount(row[0], token_hash("csrf:" + session))
                if self.command == "GET":
                    login = (portal_files / "login.html").read_bytes()
                    self.send_body(200, "text/html; charset=utf-8", login, google_login=True)
                else:
                    self.redirect("/portal")
                return None
            if portal_password is None:
                self.send_error(404)
                return None
            scheme, _, credential = self.headers.get("Authorization", "").partition(" ")
            if scheme.lower() == "basic":
                try:
                    decoded = base64.b64decode(credential, validate=True)
                except (binascii.Error, ValueError):
                    decoded = b""
                if hmac.compare_digest(decoded, expected_login):
                    return portal_auth.PortalAccount(None, csrf)
            self.send_response(401)
            self.send_header("WWW-Authenticate", 'Basic realm="VibeDash", charset="UTF-8"')
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return None

        def redirect(self, location, *cookies):
            self.send_response(303)
            self.send_header("Location", location)
            self.send_header("Cache-Control", "no-store")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Content-Length", "0")
            for cookie in cookies:
                self.send_header("Set-Cookie", cookie)
            self.end_headers()

        def portal_form(self):
            if (self.headers.get("Transfer-Encoding") or
                    self.headers.get_content_type() != "application/x-www-form-urlencoded"):
                raise ValueError
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 8192:
                raise ValueError
            fields = parse_qs(self.rfile.read(length).decode("ascii"),
                              strict_parsing=True, max_num_fields=5, keep_blank_values=True)
            if any(len(values) != 1 for values in fields.values()):
                raise ValueError
            return {key: values[0] for key, values in fields.items()}

        def start_google_signin(self):
            try:
                form = self.portal_form()
            except ValueError:
                self.send_error(400)
                return
            pairing_code = form.get("code", "").strip().upper()
            if not re.fullmatch(r"[0-9A-F]{8}", pairing_code):
                pairing_code = None
            with closing(connect(path)) as db, db:
                pending = portal_auth.start_signin(db, pairing_code, int(time.time()))
            if pending is None:
                self.send_error(429, "Too many pending sign-ins. Try again shortly.")
                return
            state, verifier = pending
            self.redirect(google_signin.authorization_url(state, verifier),
                          portal_auth.cookie_header(portal_auth.SIGNIN_COOKIE, state, portal_auth.SIGNIN_SECONDS))

        def finish_google_signin(self):
            try:
                params = parse_qs(urlsplit(self.path).query, max_num_fields=12)
            except ValueError:
                self.send_error(400)
                return
            states, codes = params.get("state", []), params.get("code", [])
            cookie_state = portal_auth.read_cookie(self.headers, portal_auth.SIGNIN_COOKIE)
            if len(states) != 1 or len(codes) != 1 or states[0] != cookie_state or len(codes[0]) > 2048:
                self.send_error(400, "Sign-in could not be verified. Start again at /portal.")
                return
            with closing(connect(path)) as db, db:
                sign_in = portal_auth.consume_signin(db, cookie_state, int(time.time()))
            if not sign_in:
                self.send_error(400, "Sign-in expired or was already used. Start again at /portal.")
                return
            verifier, pairing_code = sign_in
            try:
                subject = google_signin.subject_for_code(codes[0], verifier)
            except (URLError, KeyError, TypeError, ValueError, TimeoutError):
                self.send_error(502, "Google sign-in could not be completed. Start again at /portal.")
                return

            session = secrets.token_urlsafe(32)
            old_session = portal_auth.read_cookie(self.headers, portal_auth.SESSION_COOKIE)
            now = int(time.time())
            with closing(connect(path)) as db, db:
                db.execute("DELETE FROM portal_sessions WHERE expires_at <= ? OR token_hash = ?",
                           (now, token_hash(old_session) if old_session else None))
                db.execute("INSERT INTO portal_sessions VALUES (?, ?, ?)",
                           (token_hash(session), subject, now + portal_auth.SESSION_SECONDS))
            location = f"/portal#code={pairing_code}" if pairing_code else "/portal"
            self.redirect(location, portal_auth.cookie_header(portal_auth.SIGNIN_COOKIE, "", 0),
                          portal_auth.cookie_header(portal_auth.SESSION_COOKIE, session, portal_auth.SESSION_SECONDS))

        def portal_submit(self):
            account = self.portal_account()
            if account is None:
                return
            try:
                form = self.portal_form()
            except ValueError:
                self.send_error(400)
                return
            if not hmac.compare_digest(form.get("csrf", "").encode("utf-8"), account.csrf.encode("ascii")):
                self.send_error(403)
                return
            action = self.path.rsplit("/", 1)[1]
            if action == "logout" and account.subject is not None:
                session = portal_auth.read_cookie(self.headers, portal_auth.SESSION_COOKIE)
                with closing(connect(path)) as db, db:
                    db.execute("DELETE FROM portal_sessions WHERE token_hash = ?", (token_hash(session),))
                self.redirect("/portal", portal_auth.cookie_header(portal_auth.SESSION_COOKIE, "", 0))
                return

            device_id = form.get("device", "")
            try:
                with closing(connect(path)) as db, db:
                    if action == "claim":
                        name = device_id.strip()
                        if not 1 <= len(name) <= 60 or not name.isprintable():
                            raise ValueError("Enter a device name between 1 and 60 characters.")
                        device_id = name if account.subject is None else secrets.token_hex(16)
                        claim_device(db, form.get("code", "").strip(), device_id)
                        if account.subject is not None:
                            db.execute("INSERT INTO device_owners VALUES (?, ?, ?)",
                                       (device_id, account.subject, name))
                        message = f"{name} paired."
                    else:
                        db.execute("BEGIN IMMEDIATE")
                        if account.subject is None:
                            if action not in ("assign", "rollback"):
                                raise ValueError("This action requires a customer account.")
                            name = device_id
                        else:
                            owner = db.execute(
                                "SELECT name FROM device_owners WHERE device_id = ? AND subject = ?",
                                (device_id, account.subject),
                            ).fetchone()
                            if not owner:
                                raise ValueError("Tablet not found in your account.")
                            name = owner[0]
                        if action == "rollback":
                            ids = [form.get(key) for key in ("id", "target_id", "current_id")]
                            if not all(map(valid_deployment_id, ids)):
                                raise ValueError("Reload the portal and choose a rollback target.")
                            restored = rollback_device(db, device_id, *ids)
                            message = f"Rollback for {name}: {restored['status']}."
                        elif action == "assign":
                            assign_device(db, device_id, app_url(form.get("url", "").strip()))
                            message = f"Page assigned to {name}."
                        elif action == "grant":
                            agent_token = issue_agent_token(db, device_id)
                            message = f"Copy the agent token for {name} now. It is shown once: {agent_token}"
                        elif action == "revoke":
                            db.execute("DELETE FROM agent_credentials WHERE device_id = ?", (device_id,))
                            message = f"Agent access revoked for {name}."
                        else:
                            if form.get("confirm") != "yes":
                                raise ValueError("Confirm that you want to unpair the tablet.")
                            unpair_device(db, device_id)
                            message = f"{name} unpaired."
            except (ValueError, argparse.ArgumentTypeError) as error:
                self.portal_page(account, str(error), status=400)
                return
            self.portal_page(account, message)

        def portal_page(self, account, message="", status=200):
            csrf = account.csrf
            with closing(connect(path)) as db:
                db.execute("BEGIN")
                if account.subject is None:
                    devices = db.execute("SELECT id, url, id FROM devices ORDER BY id").fetchall()
                else:
                    devices = db.execute("""
                        SELECT d.id, d.url, o.name FROM devices d
                        JOIN device_owners o ON o.device_id = d.id
                        WHERE o.subject = ? ORDER BY o.name
                    """, (account.subject,)).fetchall()
                now = int(time.time())
                devices = [(device_id, url, name, deployment(db, device_id), previous_active_deployment(db, device_id),
                            device_health(db, device_id, now))
                           for device_id, url, name in devices]
            cards = []
            for device_id, url, name, current, previous, health in devices:
                device = escape(device_id)
                if current:
                    status_label = current["status"].capitalize()
                    reason = DEPLOYMENT_FAILURES.get(current.get("failure_reason"))
                    if reason:
                        status_label += f" · {reason}"
                else:
                    status_label = "Status unavailable" if url else "No page assigned"
                device_fields = (f'<input type="hidden" name="csrf" value="{csrf}">'
                                 f'<input type="hidden" name="device" value="{device}">')
                last_seen = (f' · Last check-in <time datetime="{health["last_seen"]}">{health["last_seen"]}</time>'
                             if health["last_seen"] else "")
                reported = health["displayed"]
                display = (f'<p>Last reported on screen: <code>{escape(reported["url"])}</code></p>'
                           if reported else "<p>No displayed release reported.</p>")
                cards.append(f"""
                    <article class="device-card">
                      <h3>{escape(name)}</h3>
                      <p>Tablet: {health['status'].capitalize()}{last_seen}</p>
                      <p>Deployment status: {status_label}</p>
                      {display}
                    <form method="post" action="/portal/assign" class="device">
                      {device_fields}
                      <label>Page URL
                        <input type="url" name="url" value="{escape(url or '')}"
                               placeholder="https://…" required>
                      </label>
                      <button type="submit">Assign page</button>
                    </form>""")
                if current and previous:
                    target_id, target_url = previous
                    cards.append(f"""
                        <form method="post" action="/portal/rollback">
                          {device_fields}
                          <input type="hidden" name="id" value="{secrets.token_hex(16)}">
                          <input type="hidden" name="target_id" value="{target_id}">
                          <input type="hidden" name="current_id" value="{current['id']}">
                          <p>Previously confirmed page: <code>{escape(target_url)}</code></p>
                          <button type="submit">Restore previous page</button>
                        </form>""")
                if account.subject is not None:
                    cards.append(f"""
                        <details><summary>Device access</summary>
                          <form method="post" action="/portal/grant">
                            {device_fields}<button>Create agent token</button>
                          </form>
                          <form method="post" action="/portal/revoke">
                            {device_fields}<button>Revoke all agent tokens</button>
                          </form>
                          <form method="post" action="/portal/unpair">
                            {device_fields}
                            <label class="confirmation"><input type="checkbox" name="confirm" value="yes" required>
                              Remove this tablet, its assignment history, and its agent tokens
                            </label>
                            <button>Unpair tablet</button>
                          </form>
                        </details>""")
                cards.append("</article>")
            template = Template((portal_files / "index.html").read_text(encoding="utf-8"))
            logout = (f'<form method="post" action="/portal/logout"><input type="hidden" name="csrf" value="{csrf}">'
                      '<button>Sign out</button></form>' if account.subject is not None else "")
            page = template.substitute(
                csrf=csrf,
                message=f'<p role="status" class="notice">{escape(message)}</p>' if message else "",
                devices="".join(cards) or "<p>No tablets paired yet.</p>",
                logout=logout,
            )
            self.send_body(status, "text/html; charset=utf-8", page.encode("utf-8"))

    with ThreadingHTTPServer((host, port), Handler) as server:
        server.serve_forever()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", default="vibedash.sqlite3")
    commands = parser.add_subparsers(dest="command", required=True)
    register = commands.add_parser("register")
    register.add_argument("device_id")
    claim = commands.add_parser("claim")
    claim.add_argument("code")
    claim.add_argument("device_id")
    assign = commands.add_parser("assign")
    assign.add_argument("device_id")
    assign.add_argument("url", type=app_url)
    grant = commands.add_parser("grant-agent")
    grant.add_argument("device_id")
    revoke = commands.add_parser("revoke-agents")
    revoke.add_argument("device_id")
    server = commands.add_parser("serve")
    server.add_argument("--host", default="127.0.0.1")
    server.add_argument("--port", type=int, default=8080)
    args = parser.parse_args()

    with closing(connect(args.db)) as db, db:
        if args.command == "register":
            token = secrets.token_urlsafe(32)
            try:
                db.execute("INSERT INTO devices (id, token_hash) VALUES (?, ?)", (
                    args.device_id, token_hash(token),
                ))
            except sqlite3.IntegrityError:
                parser.error("That device ID is already registered.")
        elif args.command == "claim":
            try:
                claim_device(db, args.code, args.device_id)
            except ValueError as error:
                parser.error(str(error))
        elif args.command == "assign":
            try:
                assign_device(db, args.device_id, args.url)
            except ValueError as error:
                parser.error(str(error))
        elif args.command == "grant-agent":
            db.execute("BEGIN IMMEDIATE")
            try:
                token = issue_agent_token(db, args.device_id)
            except ValueError as error:
                parser.error(str(error))
        elif args.command == "revoke-agents":
            db.execute("DELETE FROM agent_credentials WHERE device_id = ?", (args.device_id,))

    if args.command in ("register", "grant-agent"):
        print(token)
    elif args.command == "serve":
        password = os.environ.get("VIBEDASH_PORTAL_PASSWORD")
        if password is not None and len(password) < 16:
            parser.error("Use a portal password of at least 16 characters.")
        oidc_settings = tuple(os.environ.get(key, "") for key in (
            "VIBEDASH_GOOGLE_CLIENT_ID", "VIBEDASH_GOOGLE_CLIENT_SECRET", "VIBEDASH_PUBLIC_ORIGIN",
        ))
        try:
            google_signin = portal_auth.GoogleSignIn(*oidc_settings) if any(oidc_settings) else None
            if password is not None and google_signin is not None:
                parser.error("Configure either the bench operator or customer accounts.")
        except ValueError as error:
            parser.error(str(error))
        serve(args.db, args.host, args.port, password, google_signin)


if __name__ == "__main__":
    main()
