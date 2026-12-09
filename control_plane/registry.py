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
from tempfile import TemporaryFile
import time
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.error import URLError

if __package__:
    from . import agent_connect, media, portal_auth, interactive, launcher
else:
    import agent_connect
    import media
    import portal_auth
    import interactive
    import launcher

token_hash = portal_auth.token_hash

PAIRING_TTL_SECONDS = 600
MAX_PENDING_PAIRINGS = 100
HISTORY_LIMIT = 25
PUBLISH_BODY_LIMIT = 262_144
PUBLISH_PATH = "/v1/agent/publish"
DASHBOARD_PATH = "/v1/device/dashboard/"
DEPLOYMENT_ID = re.compile(r"[a-f0-9]{32}")
DEVICE_ONLINE_SECONDS = 60
DISPLAY_HEADER = "X-VibeDash-Displayed-Deployment"
DEPLOYMENT_FAILURES = {
    "cross_origin_redirect": "The page redirected to a different origin",
    "http_error": "The host returned an HTTP error",
    "network_error": "Android could not load the page",
    "renderer_exited": "The WebView renderer exited",
    "download_response": "The host sent a download instead of a web page",
    "dashboard_empty": "The dashboard opened without visible content",
    "media_download": "The tablet could not download the artwork",
    "media_decode": "The tablet could not play or display the artwork",
    "app_download": "The tablet could not verify the app download",
    "app_script_error": "The app reported a JavaScript error",
    "app_runtime_unsupported": "Update VibeDash or Android System WebView for this app",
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
        db.execute("""
            CREATE TABLE IF NOT EXISTS dashboard_releases (
                device_id TEXT NOT NULL,
                id TEXT NOT NULL,
                html TEXT NOT NULL,
                PRIMARY KEY (device_id, id)
            )
        """)
        agent_connect.initialize(db)
        media.initialize(db)
        interactive.initialize(db)
        launcher.initialize(db)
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
    if launcher.settings(db, device_id)[0]:
        key = launcher.logical_key(db, device_id, url)[0]
        known = db.execute("SELECT 1 FROM launcher_items WHERE device_id=? AND logical_key=?", (device_id,key)).fetchone()
        if not known and db.execute("SELECT COUNT(*) FROM launcher_items WHERE device_id=?",(device_id,)).fetchone()[0] >= launcher.MAX_ITEMS:
            raise ValueError("The collection is full. Remove an unused tile before assigning another experience.")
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
    if launcher.settings(db, device_id)[0]:
        launcher.add(db, device_id, deployment_id)
    return deployment(db, device_id, deployment_id)



def publish_dashboard(db, device_id, identifier, url, html):
    release = db.execute("SELECT html FROM dashboard_releases WHERE device_id = ? AND id = ?",
                         (device_id, identifier)).fetchone()
    if release:
        if release[0] != html:
            raise ValueError("This deployment ID is already used for different dashboard content.")
        return deployment(db, device_id, identifier)
    if deployment(db, device_id, identifier):
        raise ValueError("This deployment ID is already used for a different request.")
    result = assign_device(db, device_id, url, identifier)
    db.execute("INSERT INTO dashboard_releases VALUES (?, ?, ?)", (device_id, identifier, html))
    return result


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


def revoke_agent_credentials(db, device_id):
    db.execute("DELETE FROM agent_credentials WHERE device_id = ?", (device_id,))
    db.execute("DELETE FROM assistant_connections WHERE device_id = ?", (device_id,))


def unpair_device(db, device_id):
    db.execute("INSERT INTO revoked_devices SELECT token_hash FROM devices WHERE id = ?", (device_id,))
    revoke_agent_credentials(db, device_id)
    db.execute("DELETE FROM launcher_items WHERE device_id = ?", (device_id,))
    db.execute("DELETE FROM launcher_settings WHERE device_id = ?", (device_id,))
    db.execute("DELETE FROM app_tombstones WHERE device_id = ?", (device_id,))
    db.execute("DELETE FROM app_verifications WHERE device_id = ?", (device_id,))
    db.execute("DELETE FROM app_releases WHERE device_id = ?", (device_id,))
    db.execute("DELETE FROM device_runtimes WHERE device_id = ?", (device_id,))
    db.execute("DELETE FROM device_heartbeats WHERE device_id = ?", (device_id,))
    db.execute("DELETE FROM rollback_sources WHERE device_id = ?", (device_id,))
    db.execute("DELETE FROM deployment_failures WHERE device_id = ?", (device_id,))
    db.execute("DELETE FROM dashboard_releases WHERE device_id = ?", (device_id,))
    db.execute("DELETE FROM media_releases WHERE device_id = ?", (device_id,))
    db.execute("DELETE FROM deployments WHERE device_id = ?", (device_id,))
    db.execute("DELETE FROM device_owners WHERE device_id = ?", (device_id,))
    db.execute("DELETE FROM devices WHERE id = ?", (device_id,))


def serve(path, host, port, portal_password=None, google_signin=None):
    if portal_password is not None and google_signin is not None:
        raise ValueError("Configure either the bench operator or customer accounts.")
    # Media previews can hold a read transaction while streaming to a slow client.
    with closing(connect(path)) as db:
        db.execute("PRAGMA journal_mode=WAL").fetchone()
    csrf = secrets.token_urlsafe(32)
    portal_files = Path(__file__).with_name("portal")
    expected_login = f"operator:{portal_password}".encode("utf-8")

    class Handler(launcher.HandlerMixin, interactive.HandlerMixin, BaseHTTPRequestHandler):
        app_origin = google_signin.origin.rstrip("/") if google_signin else None
        app_hash = staticmethod(token_hash)
        app_failure_label = staticmethod(lambda code: DEPLOYMENT_FAILURES.get(code, "The app could not open"))

        def app_connect(self):
            return closing(connect(path))

        def app_current(self, db, device_id):
            return deployment(db, device_id)

        def app_assign(self, db, device_id, release_id, data):
            identifier = data.get("id")
            if not valid_deployment_id(identifier) or identifier == release_id:
                raise ValueError("Use a new deployment id, separate from the release id.")
            app = interactive.find(db, device_id, release_id)
            if not app or app["archived"]:
                raise ValueError("Choose a non-archived app release.")
            url = self.app_origin + interactive.DEVICE_PATH + release_id
            old = deployment(db, device_id, identifier)
            if old:
                if old["url"] != url or old.get("rollback_of"):
                    raise FileExistsError("Deployment id already used for another request.")
                return {**old, "app": app}
            current = deployment(db, device_id)
            if "current_id" not in data or data["current_id"] != (current["id"] if current else None):
                raise ValueError("The screen changed. Review its current deployment before assigning this app.")
            target = interactive.runtime(db, device_id)
            if not target or not target.get("managed_apps_v1"):
                raise ValueError("Update and open VibeDash on the tablet before assigning managed apps.")
            app_version = target.get("vibedash_version", "")
            if not re.fullmatch(r"[0-9]+[.][0-9]+[.][0-9]+", app_version) or tuple(map(int, app_version.split("."))) < (0, 2, 1):
                raise ValueError("Update and open VibeDash 0.2.1 or newer; earlier builds cannot download streamed app packages reliably.")
            version = target.get("webview_version", "").split(".")[0]
            if not version.isdigit() or int(version) < interactive.MIN_WEBVIEW_MAJOR:
                raise ValueError("Update Android System WebView to version 120 or newer.")
            return {**assign_device(db, device_id, url, identifier), "app": app}

        def bearer_token(self):
            scheme, _, token = self.headers.get("Authorization", "").partition(" ")
            if scheme.lower() == "bearer" and re.fullmatch(r"[A-Za-z0-9_-]{43}", token):
                return token
            return None

        def do_PUT(self):
            match = media.UPLOAD_ROUTE.fullmatch(self.path)
            if google_signin and match:
                self.publish_media(match[1])
            else:
                self.send_error(404)

        def publish_media(self, identifier):
            token = self.bearer_token()
            if token is None:
                self.send_json(401, {"error": "A VibeDash agent credential is required."})
                return
            digest = token_hash(token)
            with closing(connect(path)) as db:
                agent = db.execute("SELECT device_id FROM agent_credentials WHERE token_hash = ?", (digest,)).fetchone()
            if not agent:
                self.send_json(401, {"error": "Invalid agent credential."})
                return
            extension = media.EXTENSIONS.get(self.headers.get_content_type())
            if not extension:
                self.send_json(415, {"error": "Use JPEG, PNG, WebP, or MP4."})
                return
            length = self.headers.get("Content-Length", "")
            if self.headers.get("Transfer-Encoding") or not re.fullmatch(r"[1-9][0-9]{0,8}", length):
                self.send_json(400, {"error": "Send the binary file with Content-Length."})
                return
            length = int(length)
            if length > media.MAX_BYTES:
                self.send_json(413, {"error": "Media releases are limited to 24 MiB."})
                return

            with TemporaryFile() as upload:
                try:
                    if getattr(self, "connection", None) is not None:
                        self.connection.settimeout(20)
                    checksum = media.read_upload(self.rfile, upload, length, extension)
                except (ValueError, TimeoutError) as error:
                    self.send_json(400, {"error": str(error)})
                    return
                try:
                    with closing(connect(path)) as db, db:
                        db.execute("BEGIN IMMEDIATE")
                        agent = db.execute("SELECT device_id FROM agent_credentials WHERE token_hash = ?", (digest,)).fetchone()
                        if not agent:
                            self.send_json(401, {"error": "Invalid agent credential."})
                            return
                        device_id = agent[0]
                        url = google_signin.origin.rstrip("/") + media.DEVICE_PATH + f"{identifier}.{extension}"
                        existing = deployment(db, device_id, identifier)
                        if existing and (existing["url"] != url or existing.get("rollback_of") or not db.execute(
                            "SELECT 1 FROM media_releases WHERE device_id = ? AND id = ?", (device_id, identifier)
                        ).fetchone()):
                            raise ValueError("This deployment ID is already used for a different request.")
                        media.save(db, device_id, identifier, extension, length, checksum, upload)
                        result = assign_device(db, device_id, url, identifier)
                except media.QuotaExceeded as error:
                    self.send_json(507, {"error": str(error)})
                    return
                except ValueError as error:
                    self.send_json(409, {"error": str(error)})
                    return
            self.send_json(202, result)

        def device_media(self, identifier, extension):
            token = self.bearer_token()
            if token is None:
                self.send_error(401)
                return
            with closing(connect(path)) as db, db:
                db.execute("BEGIN")
                row = db.execute("""
                    SELECT r.rowid, r.extension, r.size FROM media_releases r
                    JOIN devices d ON d.id = r.device_id
                    WHERE d.token_hash = ? AND r.id = ? AND r.extension = ?
                """, (token_hash(token), identifier, extension)).fetchone()
                if row is None:
                    self.send_error(404)
                    return
                self.send_media(db, row)

        def send_media(self, db, row):
            rowid, extension, size = row
            requested = self.headers.get("Range")
            try:
                start, end = media.byte_range(requested, size)
            except ValueError:
                self.send_response(416)
                self.send_header("Content-Range", f"bytes */{size}")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            with db.blobopen("media_releases", "content", rowid, readonly=True) as content:
                self.send_response(206 if requested else 200)
                self.send_header("Content-Type", media.TYPES[extension])
                self.send_header("Content-Length", str(end - start + 1))
                self.send_header("Accept-Ranges", "bytes")
                self.send_header("Cache-Control", "private, no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("Cross-Origin-Resource-Policy", "same-origin")
                if requested:
                    self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
                self.end_headers()
                content.seek(start)
                remaining = end - start + 1
                try:
                    while remaining:
                        chunk = content.read(min(remaining, 64 * 1024))
                        self.wfile.write(chunk)
                        remaining -= len(chunk)
                except (BrokenPipeError, ConnectionResetError):
                    return

        def do_DELETE(self):
            if not self.dispatch_apps("DELETE"):
                self.send_error(404)

        def do_POST(self):
            if self.dispatch_launcher("POST"):
                return
            if self.dispatch_apps("POST"):
                return
            if google_signin and (match := re.fullmatch(r"/v1/connect/([a-f0-9]{32})/start", self.path)):
                self.assistant_request(match[1], start=True)
                return
            if google_signin and self.path == "/portal/assistant/approve":
                self.approve_assistant()
                return
            if self.path == "/portal/login" and google_signin:
                self.start_google_signin()
                return
            if self.path in ("/portal/claim", "/portal/assign", "/portal/rollback",
                             "/portal/unpair", "/portal/grant", "/portal/revoke", "/portal/logout",
                             "/portal/assistant"):
                self.portal_submit()
                return
            if self.path in ("/v1/agent/deployments", "/v1/agent/rollback", PUBLISH_PATH):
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
            if self.dispatch_launcher("GET"):
                return
            if self.dispatch_apps("GET"):
                return
            if match := media.DEVICE_ROUTE.fullmatch(self.path):
                self.device_media(*match.groups())
                return
            if self.path.startswith(DASHBOARD_PATH) and valid_deployment_id(self.path[len(DASHBOARD_PATH):]):
                self.dashboard_page(self.path[len(DASHBOARD_PATH):])
                return
            if google_signin and (match := re.fullmatch(r"/v1/connect/([a-f0-9]{32})", self.path)):
                self.assistant_request(match[1])
                return
            if google_signin and (match := re.fullmatch(r"/portal/assistant/([a-f0-9]{32})", self.path)):
                account = self.portal_account()
                if account:
                    self.assistant_setup(account, match[1])
                return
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
            route = urlsplit(self.path).path
            if google_signin and route == "/portal/starters":
                self.dashboard_starters()
                return
            if google_signin and route == "/portal/preview":
                self.dashboard_preview()
                return
            assets = {"/portal/pair.js": "text/javascript", "/portal/starters.js": "text/javascript",
                      "/portal/home.css": "text/css", "/portal/apps.js": "text/javascript"}
            if route in assets and (google_signin or portal_password is not None):
                body = (portal_files / route.rsplit("/", 1)[1]).read_bytes()
                self.send_body(200, f"{assets[route]}; charset=utf-8", body)
                return
            starter_images = {
                "/portal/starter-images/family.webp": ("showcase/family-screen.webp", "image/webp"),
                "/portal/starter-images/portrait.jpg": ("demos/ted/poster.jpg", "image/jpeg"),
                "/portal/starter-images/loon.webp": ("showcase/loon-screen.webp", "image/webp"),
                "/portal/starter-images/fitness.webp": ("showcase/fitness-screen.webp", "image/webp"),
                "/portal/starter-images/arcade.svg": ("showcase/arcade-screen.svg", "image/svg+xml"),
            }
            if route in starter_images and (google_signin or portal_password is not None):
                asset, content_type = starter_images[route]
                body = (portal_files.parent.parent / "public" / asset).read_bytes()
                self.send_body(200, content_type, body)
                return
            if route == "/portal":
                account = self.portal_account()
                if account is not None:
                    add_tablet = parse_qs(urlsplit(self.path).query).get("add") == ["1"]
                    self.portal_page(account, add_tablet=add_tablet)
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
                        interactive.record_runtime(db, row[0], self.headers.get("X-VibeDash-Runtime"))
                        if heartbeat:
                            record_heartbeat(db, row[0], displayed, int(time.time()))
                    else:
                        revoked = db.execute("SELECT 1 FROM revoked_devices WHERE token_hash = ?",
                                             (token_hash(token),)).fetchone()

            if row is None:
                self.send_error(410 if revoked else 401)
                return

            with closing(connect(path)) as library_db:
                enabled, revision, *_ = launcher.settings(library_db,row[0])
            self.send_json(200, {"url": row[1], **({"deployment_id": desired["id"]} if desired else {}),
                                **({"launcher": {"enabled": True, "revision": revision}} if enabled else {})})

        def dashboard_page(self, identifier):
            token = self.bearer_token()
            if token is None:
                self.send_error(401)
                return
            with closing(connect(path)) as db:
                row = db.execute("""
                    SELECT r.html FROM dashboard_releases r
                    JOIN devices d ON d.id = r.device_id
                    WHERE d.token_hash = ? AND r.id = ?
                """, (token_hash(token), identifier)).fetchone()
            if row is None:
                self.send_error(404)
                return
            self.send_body(200, "text/html; charset=utf-8", row[0].encode("utf-8"), dashboard=True)

        def json_object(self, limit=8192):
            if self.headers.get("Transfer-Encoding") or self.headers.get_content_type() != "application/json":
                raise ValueError
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= limit:
                raise ValueError
            data = json.loads(self.rfile.read(length))
            if not isinstance(data, dict):
                raise ValueError
            return data

        def assistant_request(self, identifier, *, start=False):
            token = self.bearer_token()
            if start and not token:
                self.send_json(401, {"error": "Use a new randomly generated bearer credential."})
                return
            if start and (self.headers.get("Transfer-Encoding") or self.headers.get("Content-Length", "0") != "0"):
                self.send_json(400, {"error": "Send the credential in Authorization and leave the body empty."})
                return
            with closing(connect(path)) as db, db:
                db.execute("BEGIN IMMEDIATE" if start else "BEGIN")
                connection = agent_connect.find(db, identifier, int(time.time()))
                if connection is None:
                    status, payload = 404, {"error": "Setup link expired. Ask for a new link in VibeDash."}
                elif start:
                    try:
                        code = agent_connect.request(db, connection, identifier, token_hash(token))
                    except (ValueError, FileExistsError) as error:
                        status, payload = 409, {"error": str(error)}
                    else:
                        if connection.approved:
                            status, payload = 200, {"status": "connected", "device_id": connection.device_id}
                        else:
                            status, payload = 200, {"status": "awaiting_approval", "approval_code": code}
                elif token is None:
                    status, payload = 200, {
                        "service": "VibeDash",
                        "setup": [
                            "Generate a fresh credential from 32 cryptographically random bytes, base64url without padding (for example Python secrets.token_urlsafe(32)). Keep it in your private credential store or runtime. Never print it in chat.",
                            f"POST {self.path}/start on this HTTPS origin with Authorization: Bearer <credential> and an empty body.",
                            "Tell the user the six-digit approval_code and ask them to enter it on the VibeDash setup screen. Wait for approval.",
                            f"Poll GET {self.path} with the same bearer credential, at most every 5 seconds. When status is connected, the same credential can use GET /v1/agent/device and the VibeDash deployment API on this origin.",
                            "Confirm you are connected before proposing a first dashboard. Ask the user what would help in this room and obtain approval before replacing a page.",
                            "Read the agent guide before building or publishing. Discover GET /v1/agent/capabilities. Configure tiles and optional protection through the agent API; the portal is a fallback. Ask for a parent-chosen PIN only if none exists and protection is requested; never echo it. Unlock protected tiles with the native tablet keypad. Self-contained interactive apps use POST /v1/agent/apps for candidate upload and POST /v1/agent/apps/{release_id}/assign after preview approval; no hosting account is needed. Apps needing network access require standalone HTTPS hosting. Never assign assistant share/preview wrappers. Check the target Android WebView and verify the actual task inside VibeDash; active status only confirms the outer page opened.",
                        ],
                        "capabilities_url": "/v1/agent/capabilities",
                        "agent_guide": "https://vibedash-phi.vercel.app/agent-guide",
                    }
                elif not connection.credential_hash or not hmac.compare_digest(
                    token_hash(token), connection.credential_hash,
                ):
                    status, payload = 403, {"error": "Use the credential that started this connection."}
                elif not connection.approved:
                    status, payload = 200, {"status": "awaiting_approval"}
                elif not agent_connect.credential_active(db, connection):
                    status, payload = 403, {"error": "This connection was revoked."}
                else:
                    status, payload = 200, {"status": "connected", "device_id": connection.device_id,
                                            "device_name": connection.device_name}
            self.send_json(status, payload)

        def agent_request(self):
            token = self.bearer_token()
            if not token:
                self.send_error(401)
                return
            publish = self.path == PUBLISH_PATH
            if publish and google_signin is None:
                self.send_json(503, {"error": "Dashboard publishing requires a configured HTTPS registry origin."})
                return
            if self.command == "POST":
                rollback = self.path == "/v1/agent/rollback"
                try:
                    data = self.json_object(PUBLISH_BODY_LIMIT if publish else 8192)
                    deployment_id = data.get("id")
                    if not valid_deployment_id(deployment_id):
                        raise ValueError
                    if publish:
                        html = data.get("html")
                        if not isinstance(html, str) or not html.strip():
                            raise ValueError
                        html.encode("utf-8")
                        url = google_signin.origin.rstrip("/") + DASHBOARD_PATH + deployment_id
                    elif rollback:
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
                    if publish:
                        error = "Provide a 32-character lowercase hex ID and a nonempty HTML document (256 KiB JSON limit)."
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
                        if publish:
                            payload = publish_dashboard(db, row[0], deployment_id, url, html)
                        elif rollback:
                            payload = rollback_device(db, row[0], deployment_id, target_id, current_id)
                        else:
                            match = re.fullmatch(re.escape(self.app_origin or "") + r"/v1/device/apps/([a-f0-9]{32})", url)
                            if match:
                                payload = self.app_assign(db, row[0], match[1], data)
                            else:
                                payload = assign_device(db, row[0], url, deployment_id)
                        status = 202
                    except (ValueError, FileExistsError) as error:
                        status, payload = 409, {"error": str(error)}
                elif self.path == "/v1/agent/device":
                    owner = db.execute("SELECT name FROM device_owners WHERE device_id = ?", (row[0],)).fetchone()
                    status, payload = 200, {"device_id": row[0], "deployment": deployment(db, row[0]),
                                            "health": device_health(db, row[0], int(time.time())),
                                            "launcher": launcher.manifest(db, row[0]), "capabilities": interactive.capabilities(), "runtime": interactive.runtime(db, row[0]),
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
                    in_library = launcher.settings(db,row[0])[0] and db.execute(
                        "SELECT 1 FROM launcher_items WHERE device_id=? AND deployment_id=?",(row[0],identifier)).fetchone()
                    if (desired is None or desired["id"] != identifier) and not in_library:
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

        def send_body(self, status, content_type, body, *, google_login=False, dashboard=False, preview=False):
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            form_action = "'self' https://accounts.google.com" if google_login else "'self'"
            policy = "default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'; "
            if preview:
                policy = ("sandbox; default-src 'none'; style-src 'unsafe-inline'; img-src data:; "
                          "form-action 'none'; frame-ancestors 'self'; base-uri 'none';")
            elif dashboard:
                policy += "img-src data:; form-action 'none';"
            else:
                policy = policy.replace("style-src 'unsafe-inline'", "style-src 'self' 'unsafe-inline'")
                policy += f"script-src 'self'; frame-src 'self'; img-src 'self'; media-src 'self'; form-action {form_action};"
            self.send_header("Content-Security-Policy", policy)
            self.end_headers()
            self.wfile.write(body)

        def log_request(self, code="-", size="-"):
            route = re.sub(r"(?<=/connect/)[a-f0-9]{32}|(?<=/assistant/)[a-f0-9]{32}",
                           "[setup-link]", urlsplit(self.path).path)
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

        def portal_form(self, max_fields=5):
            if (self.headers.get("Transfer-Encoding") or
                    self.headers.get_content_type() != "application/x-www-form-urlencoded"):
                raise ValueError
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 8192:
                raise ValueError
            fields = parse_qs(self.rfile.read(length).decode("ascii"),
                              strict_parsing=True, max_num_fields=max_fields, keep_blank_values=True)
            if any(len(values) != 1 for values in fields.values()):
                raise ValueError
            return {key: values[0] for key, values in fields.items()}

        def managed_release_id(self, url):
            if not google_signin or not url:
                return None
            prefix = google_signin.origin.rstrip("/") + DASHBOARD_PATH
            return url[len(prefix):] if url.startswith(prefix) and valid_deployment_id(url[len(prefix):]) else None

        def media_release(self, url):
            if not google_signin or not url:
                return None
            origin = google_signin.origin.rstrip("/")
            return media.DEVICE_ROUTE.fullmatch(url[len(origin):]) if url.startswith(origin) else None

        def dashboard_preview(self):
            account = self.portal_account()
            if account is None:
                return
            query = parse_qs(urlsplit(self.path).query)
            device_id = query.get("device", [""])[0]
            release = query.get("release", [""])[0]
            with closing(connect(path)) as db, db:
                db.execute("BEGIN")
                row = db.execute("""
                    SELECT d.url FROM deployments d
                    JOIN device_owners o ON o.device_id = d.device_id
                    JOIN device_heartbeats h ON h.device_id = d.device_id AND h.displayed_id = d.id
                    WHERE o.subject = ? AND d.device_id = ? AND d.id = ?
                """, (account.subject, device_id, release)).fetchone()
                artwork = self.media_release(row[0]) if row else None
                if artwork:
                    media_row = db.execute("""
                        SELECT rowid, extension, size FROM media_releases
                        WHERE device_id = ? AND id = ? AND extension = ?
                    """, (device_id, *artwork.groups())).fetchone()
                    if media_row is None:
                        self.send_error(404)
                    else:
                        self.send_media(db, media_row)
                    return
                identifier = self.managed_release_id(row[0]) if row else None
                content = db.execute("SELECT html FROM dashboard_releases WHERE device_id = ? AND id = ?",
                                     (device_id, identifier)).fetchone() if identifier else None
            if content is None:
                self.send_error(404)
                return
            self.send_body(200, "text/html; charset=utf-8", content[0].encode("utf-8"), preview=True)

        def starter_cards(self, provider=None):
            template = Template((portal_files / "starter-cards.html").read_text(encoding="utf-8"))
            name = agent_connect.PROVIDERS[provider][0] if provider else "your assistant"
            return template.substitute(assistant=escape(name), launch=self.assistant_launch(provider) if provider else "")

        def starter_page(self, device, heading, provider=None):
            template = Template((portal_files / "connected.html").read_text(encoding="utf-8"))
            page = template.substitute(heading=escape(heading), device=escape(device), cards=self.starter_cards(provider))
            self.send_body(200, "text/html; charset=utf-8", page.encode("utf-8"))

        def connected_provider(self, db, device_id):
            row = db.execute("""
                SELECT c.provider FROM assistant_connections c
                JOIN agent_credentials a ON a.token_hash = c.credential_hash AND a.device_id = c.device_id
                WHERE c.device_id = ? AND c.approved = 1
                ORDER BY c.rowid DESC LIMIT 1
            """, (device_id,)).fetchone()
            return row[0] if row else None

        def dashboard_starters(self):
            account = self.portal_account()
            if account is None:
                return
            device_id = parse_qs(urlsplit(self.path).query).get("device", [""])[0]
            with closing(connect(path)) as db:
                owner = db.execute("""
                    SELECT o.name FROM device_owners o
                    WHERE o.device_id = ? AND o.subject = ?
                      AND EXISTS (SELECT 1 FROM agent_credentials a WHERE a.device_id = o.device_id)
                """, (device_id, account.subject)).fetchone()
                provider = self.connected_provider(db, device_id) if owner else None
            if owner is None:
                self.send_error(404)
                return
            self.starter_page(owner[0], "Dashboard ideas", provider)

        def assistant_launch(self, provider):
            name, _, launch = agent_connect.PROVIDERS[provider]
            if launch:
                return f'<a class="button" href="{launch}" target="_blank" rel="noopener noreferrer">Open {escape(name)}</a>'
            return ""

        def assistant_setup(self, account, identifier, message="", status=200):
            with closing(connect(path)) as db:
                connection = agent_connect.find(db, identifier, int(time.time()), account.subject)
                connected = connection and connection.approved and agent_connect.credential_active(db, connection)
            if connection is None or (connection.approved and not connected):
                self.portal_page(account, "That setup link is no longer usable. Choose your assistant again.", status=404)
                return
            name, instruction, _ = agent_connect.PROVIDERS[connection.provider]
            launch_link = self.assistant_launch(connection.provider)
            if connected:
                self.starter_page(connection.device_name, f"{name} is connected", connection.provider)
                return
            share = google_signin.origin.rstrip("/") + f"/v1/connect/{identifier}"
            prompt = ("Please connect to my VibeDash screen using this setup link: " + share
                      + "\nRead the supplied agent guide before building or publishing. For self-contained interactive apps, prefer VibeDash managed app publishing (candidate upload, private preview, then approved assignment), with no separate hosting account. Discover capabilities first. Handle setup and tile configuration through the agent API wherever supported; use the portal only as a fallback. When asked to protect a tile, ask for a parent-chosen six-digit PIN only if none exists, never echo it, and use the native tablet keypad for unlocking. Never deploy an assistant share/preview wrapper. Check Android WebView compatibility and verify the task on the tablet; active status alone is not proof it works.")
            template = Template((portal_files / "connect.html").read_text(encoding="utf-8"))
            page = template.substitute(
                title=f"Connect {escape(name)}", assistant=escape(name),
                device=escape(connection.device_name), instruction=escape(instruction),
                launch=launch_link, prompt=escape(prompt), csrf=account.csrf, connection_id=identifier,
                message=f'<p id="approval-error" class="notice" role="alert">{escape(message)}</p>' if message else "",
                code_feedback='autofocus aria-describedby="approval-error"' if message else "",
            )
            self.send_body(status, "text/html; charset=utf-8", page.encode("utf-8"))

        def approve_assistant(self):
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
            identifier = form.get("connection_id")
            if not valid_deployment_id(identifier):
                self.send_error(400)
                return
            code = form.get("approval_code", "").strip()
            try:
                with closing(connect(path)) as db, db:
                    db.execute("BEGIN IMMEDIATE")
                    connection = agent_connect.find(db, identifier, int(time.time()), account.subject)
                    if connection is None:
                        raise ValueError("That setup link is no longer usable.")
                    agent_connect.approve(db, connection, identifier, code)
            except ValueError as error:
                self.assistant_setup(account, identifier, str(error), status=400)
                return
            self.redirect(f"/portal/assistant/{identifier}")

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
                        message = (f"{name} paired. Next, choose your assistant below."
                                   if account.subject is not None else f"{name} paired.")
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
                            target_url = app_url(form.get("url", "").strip())
                            if target_url.startswith((self.app_origin or "") + interactive.DEVICE_PATH):
                                raise ValueError("Assign managed apps from the App library after previewing them.")
                            assign_device(db, device_id, target_url)
                            message = f"Page assigned to {name}."
                        elif action == "assistant":
                            identifier = agent_connect.create(db, device_id, form.get("provider"), int(time.time()))
                        elif action == "grant":
                            agent_token = issue_agent_token(db, device_id)
                            message = f"Copy the agent token for {name} now. It is shown once: {agent_token}"
                        elif action == "revoke":
                            revoke_agent_credentials(db, device_id)
                            message = f"Agent access revoked for {name}."
                        else:
                            if form.get("confirm") != "yes":
                                raise ValueError("Confirm that you want to unpair the tablet.")
                            unpair_device(db, device_id)
                            message = f"{name} unpaired."
            except (ValueError, argparse.ArgumentTypeError) as error:
                self.portal_page(account, str(error), status=400, add_tablet=action == "claim")
                return
            if action == "assistant":
                self.redirect(f"/portal/assistant/{identifier}")
                return
            next_device = device_id if action == "claim" and account.subject is not None else None
            self.portal_page(account, message, next_device=next_device)

        def portal_page(self, account, message="", status=200, next_device=None, add_tablet=False):
            csrf = account.csrf
            with closing(connect(path)) as db:
                db.execute("BEGIN")
                if account.subject is None:
                    devices = db.execute("SELECT id, url, id FROM devices ORDER BY id").fetchall()
                else:
                    devices = db.execute("""
                        SELECT d.id, d.url, o.name FROM devices d
                        JOIN device_owners o ON o.device_id = d.id
                        WHERE o.subject = ? ORDER BY o.rowid DESC
                    """, (account.subject,)).fetchall()
                now = int(time.time())
                devices = [(device_id, url, name, deployment(db, device_id), previous_active_deployment(db, device_id),
                            device_health(db, device_id, now), agent_connect.pending_id(db, device_id, now),
                            bool(db.execute("SELECT 1 FROM agent_credentials WHERE device_id = ?", (device_id,)).fetchone()),
                            self.connected_provider(db, device_id) if account.subject is not None else None)
                           for device_id, url, name in devices]
            if next_device:
                devices.sort(key=lambda device: device[0] != next_device)
            cards = []
            for index, (device_id, url, name, current, previous, health, pending_link, has_agent, provider) in enumerate(devices):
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
                with closing(connect(path)) as runtime_db:
                    runtime_info = interactive.runtime(runtime_db, device_id)
                display = (f'<p>Last reported on screen: <code>{escape(reported["url"])}</code></p>'
                           if reported else "<p>No displayed release reported.</p>")
                title_tag = "h1" if index == 0 else "h2"
                cards.append(f"""
                    <article class="device-card" data-tablet="{escape(name)}">
                      <header class="device-header">
                        <{title_tag}>{escape(name)}</{title_tag}>
                        <span class="pill">{health['status'].capitalize()}</span>
                        <p class="muted">Deployment status: {status_label}</p>
                      </header>""")
                if google_signin:
                    cards.append(f'<p><a href="/portal/launcher?{urlencode({"device": device_id})}">Family launcher · tiles and PIN protection</a></p>')
                    cards.append(f'<p><a href="/portal/apps?{urlencode({"device": device_id})}">Apps · upload, preview, and manage</a></p>')
                if runtime_info:
                    cards.append(f'<p class="muted">VibeDash {escape(runtime_info.get("vibedash_version", "unknown"))} · Android API {runtime_info["android_sdk"]} · WebView {escape(runtime_info["webview_version"])}</p>')
                media_preview = self.media_release(reported["url"]) if reported else None
                if reported and account.subject is not None and (media_preview or self.managed_release_id(reported["url"])):
                    preview_query = escape(urlencode({"device": device_id, "release": reported["id"]}))
                    source = f"/portal/preview?{preview_query}"
                    if media_preview and media_preview[2] == "mp4":
                        preview = f'<video src="{source}" muted autoplay loop playsinline aria-label="Artwork preview"></video>'
                    elif media_preview:
                        preview = f'<img src="{source}" alt="Artwork on {escape(name)}">'
                    else:
                        preview = (f'<iframe sandbox title="Preview of {escape(name)}" src="{source}" '
                                   'tabindex="-1"></iframe>')
                    caption = "On screen" if health["status"] == "online" else "Last reported on screen"
                    cards.append(f"""
                      <figure class="preview">
                        <div class="preview-window">{preview}</div>
                        <figcaption>{caption} · { "Artwork" if media_preview else "Dashboard" } preview</figcaption>
                      </figure>""")
                elif reported:
                    app_match = re.fullmatch(re.escape(self.app_origin or "") + interactive.DEVICE_PATH + r"([a-f0-9]{32})", reported["url"])
                    if app_match and account.subject is not None:
                        query = escape(urlencode({"device": device_id, "id": app_match[1]}))
                        cards.append(f'<p class="muted">A managed app was last reported on screen. <a href="/portal/apps/preview?{query}">Preview this version</a></p>')
                    else:
                        cards.append('<p class="muted">An external page was last reported on screen.</p>')

                picker = ""
                if account.subject is not None:
                    choices = "".join(f'<button name="provider" value="{key}">{escape(label)}</button>'
                                      for key, (label, _, _) in agent_connect.PROVIDERS.items())
                    resume = (f'<a href="/portal/assistant/{pending_link}">Continue assistant setup</a>'
                              if pending_link else "")
                    prompt = "Connect another assistant" if has_agent else "Connect your assistant"
                    picker = f"""
                        <form method="post" action="/portal/assistant" class="assistant-picker">
                          {device_fields}
                          <h3>{prompt}</h3>
                          <p>Choose the assistant you want to send dashboards to this tablet.</p>
                          {resume}
                          <div class="assistant-choices">{choices}</div>
                        </form>"""
                    if not has_agent:
                        cards.append(picker)
                        picker = ""
                    elif not reported:
                        cards.append("<h3>Choose your first dashboard</h3>")
                        cards.append(self.starter_cards(provider))
                    else:
                        starter_query = urlencode({"device": device_id})
                        cards.append(f'<p><a href="/portal/starters?{starter_query}">Dashboard ideas</a></p>')
                cards.append(f"""
                    <details class="settings"><summary>Tablet settings</summary>
                    <div class="settings-content">
                      <p>Tablet: {health['status'].capitalize()}{last_seen}</p>
                      {display}
                      {picker}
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
                cards.append("</div></details></article>")
            template = Template((portal_files / "index.html").read_text(encoding="utf-8"))
            logout = (f'<form method="post" action="/portal/logout"><input type="hidden" name="csrf" value="{csrf}">'
                      '<button>Sign out</button></form>' if account.subject is not None else "")
            add_link = '<a href="/portal?add=1">Add a tablet</a>' if devices else ""
            menu = (f'<details class="menu"><summary>Menu</summary><nav class="menu-panel">{add_link}{logout}'
                    '</nav></details>' if add_link or logout else "")
            pairing = not devices or add_tablet
            pair_heading = "Pair your first tablet" if not devices else "Add a tablet"
            page = template.substitute(
                heading=pair_heading if pairing else "My tablets", pair_heading=pair_heading if pairing else "Add a tablet",
                csrf=csrf, menu=menu,
                message=f'<p role="status" class="notice">{escape(message)}</p>' if message else "",
                devices="".join(cards),
                pairing_hidden="" if pairing else "hidden",
                tablets_hidden="hidden" if pairing else "",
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
            revoke_agent_credentials(db, args.device_id)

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
