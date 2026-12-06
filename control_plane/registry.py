"""Prototype device registry. Run behind an HTTPS proxy for tablet access."""

import argparse
import base64
import binascii
from contextlib import closing
import hashlib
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

PAIRING_TTL_SECONDS = 600
MAX_PENDING_PAIRINGS = 100
HISTORY_LIMIT = 25
DEPLOYMENT_ID = re.compile(r"[a-f0-9]{32}")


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
    return db


def token_hash(token):
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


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
               r.target_id
        FROM deployments d
        LEFT JOIN rollback_sources r ON r.device_id = d.device_id AND r.deployment_id = d.id
        WHERE d.device_id = ? AND (? IS NULL OR d.id = ?)
        ORDER BY d.rowid DESC LIMIT ?
    """, (device_id, device_id, deployment_id, deployment_id, limit)).fetchall()
    return [
        {"id": identifier, "url": url, "status": status, "current": bool(current),
         **({"rollback_of": target} if target else {})}
        for identifier, url, status, current, target in rows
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


def serve(path, host, port, portal_password=None):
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
            if self.path in ("/portal/claim", "/portal/assign", "/portal/rollback"):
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
                pairing = db.execute("SELECT code FROM pairings WHERE token_hash = ?", (digest,)).fetchone()
                if device:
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
            if (self.path in ("/v1/agent/device", "/v1/agent/deployments")
                    or re.fullmatch(r"/v1/agent/deployments/[a-f0-9]{32}", self.path)):
                self.agent_request()
                return
            if self.path in ("/portal", "/portal/pair.js"):
                if self.portal_authorized():
                    if self.path == "/portal":
                        self.portal_page()
                    else:
                        self.send_body(
                            200, "text/javascript; charset=utf-8",
                            (portal_files / "pair.js").read_bytes(),
                        )
                return
            if self.path != "/v1/device/assignment":
                self.send_error(404)
                return

            token = self.bearer_token()
            row = None
            desired = None
            if token:
                with closing(connect(path)) as db:
                    db.execute("BEGIN")
                    row = db.execute(
                        "SELECT id, url FROM devices WHERE token_hash = ?", (token_hash(token),)
                    ).fetchone()
                    if row:
                        desired = deployment(db, row[0])

            if row is None:
                self.send_error(401)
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
                    status, payload = 200, {"device_id": row[0], "deployment": deployment(db, row[0])}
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
                if not valid_deployment_id(identifier) or reported not in ("active", "failed"):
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
                        status, payload = 200, {"id": identifier, "status": reported}
            self.send_json(status, payload)

        def send_json(self, status, payload):
            self.send_body(status, "application/json", json.dumps(payload).encode("utf-8"))

        def send_body(self, status, content_type, body):
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Content-Security-Policy",
                             "default-src 'none'; script-src 'self'; style-src 'unsafe-inline'; "
                             "form-action 'self'; frame-ancestors 'none'; base-uri 'none'")
            self.end_headers()
            self.wfile.write(body)

        def portal_authorized(self):
            if portal_password is None:
                self.send_error(404)
                return False
            scheme, _, credential = self.headers.get("Authorization", "").partition(" ")
            if scheme.lower() == "basic":
                try:
                    decoded = base64.b64decode(credential, validate=True)
                except (binascii.Error, ValueError):
                    decoded = b""
                if hmac.compare_digest(decoded, expected_login):
                    return True
            self.send_response(401)
            self.send_header("WWW-Authenticate", 'Basic realm="VibeDash", charset="UTF-8"')
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return False

        def portal_submit(self):
            if not self.portal_authorized():
                return
            if (self.headers.get("Transfer-Encoding") or
                    self.headers.get_content_type() != "application/x-www-form-urlencoded"):
                self.send_error(400)
                return
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if not 0 < length <= 8192:
                    raise ValueError
                fields = parse_qs(self.rfile.read(length).decode("ascii"),
                                  strict_parsing=True, max_num_fields=5)
                if any(len(values) != 1 for values in fields.values()):
                    raise ValueError
                form = {key: values[0] for key, values in fields.items()}
            except (ValueError, UnicodeError):
                self.send_error(400)
                return
            if not hmac.compare_digest(form.get("csrf", "").encode("utf-8"), csrf.encode("ascii")):
                self.send_error(403)
                return
            device_id = form.get("device", "")
            try:
                with closing(connect(path)) as db, db:
                    if self.path == "/portal/claim":
                        device_id = device_id.strip()
                        if not 1 <= len(device_id) <= 60 or not device_id.isprintable():
                            raise ValueError("Enter a device name between 1 and 60 characters.")
                        claim_device(db, form.get("code", "").strip(), device_id)
                        message = f"{device_id} paired."
                    elif self.path == "/portal/rollback":
                        ids = [form.get(key) for key in ("id", "target_id", "current_id")]
                        if not all(map(valid_deployment_id, ids)):
                            raise ValueError("Reload the portal and choose a rollback target.")
                        db.execute("BEGIN IMMEDIATE")
                        restored = rollback_device(db, device_id, *ids)
                        message = f"Rollback for {device_id}: {restored['status']}."
                    else:
                        assign_device(db, device_id, app_url(form.get("url", "").strip()))
                        message = f"Page assigned to {device_id}."
            except (ValueError, argparse.ArgumentTypeError) as error:
                self.portal_page(str(error), status=400)
                return
            self.portal_page(message)

        def portal_page(self, message="", status=200):
            with closing(connect(path)) as db:
                db.execute("BEGIN")
                devices = db.execute("SELECT id, url FROM devices ORDER BY id").fetchall()
                devices = [(device_id, url, deployment(db, device_id), previous_active_deployment(db, device_id))
                           for device_id, url in devices]
            cards = []
            for device_id, url, current, previous in devices:
                device = escape(device_id)
                if current:
                    status_label = current["status"].capitalize()
                else:
                    status_label = "Status unavailable" if url else "No page assigned"
                cards.append(f"""
                    <article class="device-card">
                      <h3>{device}</h3>
                      <p>Deployment status: {status_label}</p>
                    <form method="post" action="/portal/assign" class="device">
                      <input type="hidden" name="csrf" value="{csrf}">
                      <input type="hidden" name="device" value="{device}">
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
                          <input type="hidden" name="csrf" value="{csrf}">
                          <input type="hidden" name="device" value="{device}">
                          <input type="hidden" name="id" value="{secrets.token_hex(16)}">
                          <input type="hidden" name="target_id" value="{target_id}">
                          <input type="hidden" name="current_id" value="{current['id']}">
                          <p>Previously confirmed page: <code>{escape(target_url)}</code></p>
                          <button type="submit">Restore previous page</button>
                        </form>""")
                cards.append("</article>")
            template = Template((portal_files / "index.html").read_text(encoding="utf-8"))
            page = template.substitute(
                csrf=csrf,
                message=f'<p role="status" class="notice">{escape(message)}</p>' if message else "",
                devices="".join(cards) or "<p>No tablets paired yet.</p>",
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
            if not db.execute("SELECT 1 FROM devices WHERE id = ?", (args.device_id,)).fetchone():
                parser.error("Unknown device.")
            token = secrets.token_urlsafe(32)
            db.execute("INSERT INTO agent_credentials VALUES (?, ?)", (token_hash(token), args.device_id))
        elif args.command == "revoke-agents":
            db.execute("DELETE FROM agent_credentials WHERE device_id = ?", (args.device_id,))

    if args.command in ("register", "grant-agent"):
        print(token)
    elif args.command == "serve":
        password = os.environ.get("VIBEDASH_PORTAL_PASSWORD")
        if password is not None and len(password) < 16:
            parser.error("Use a portal password of at least 16 characters.")
        serve(args.db, args.host, args.port, password)


if __name__ == "__main__":
    main()
