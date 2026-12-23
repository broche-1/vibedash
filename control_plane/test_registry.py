import base64
import json
import re
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from io import BytesIO
from pathlib import Path
import secrets
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import patch
from urllib.parse import urlencode

from control_plane import media, portal_auth, registry


class RegistryPairingTest(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.db = Path(directory.name) / "test.sqlite3"
        with patch.object(registry, "ThreadingHTTPServer") as server:
            registry.serve(self.db, "127.0.0.1", 0)
            self.handler = server.call_args.args[1]

    def cli(self, *args):
        return subprocess.run(
            [sys.executable, str(Path(registry.__file__)), "--db", str(self.db), *args],
            capture_output=True,
            text=True,
            check=False,
        )

    def request(self, method, path, token):
        status, headers, body = self.http(method, path, f"Bearer {token}")
        return status, json.loads(body) if b"application/json" in headers else None

    def http(self, method, path, auth="", form=None, data=None, cookie=None, displayed=None, *, binary=None, extra=""):
        headers = f"{method} {path} HTTP/1.0\r\nAuthorization: {auth}\r\n"
        if displayed is not None:
            headers += f"{registry.DISPLAY_HEADER}: {displayed}\r\n"
        if cookie:
            headers += f"Cookie: {cookie}\r\n"
        body = b""
        if form is not None:
            body = urlencode(form).encode()
            headers += f"Content-Type: application/x-www-form-urlencoded\r\nContent-Length: {len(body)}\r\n"
        if data is not None:
            body = json.dumps(data).encode()
            headers += f"Content-Type: application/json\r\nContent-Length: {len(body)}\r\n"
        if binary is not None:
            body, content_type = binary
            headers += f"Content-Type: {content_type}\r\nContent-Length: {len(body)}\r\n"
        wire = (headers + extra).encode() + b"\r\n" + body

        class Handler(self.handler):
            def setup(self):
                self.rfile = BytesIO(wire)
                self.wfile = BytesIO()

            def finish(self):
                pass

            def log_message(self, *_):
                pass

        response = Handler(None, ("127.0.0.1", 0), None).wfile.getvalue()
        headers, body = response.split(b"\r\n\r\n", 1)
        status = int(headers.split()[1])
        return status, headers, body

    def begin(self, token):
        return self.request("POST", "/v1/device/pairing", token)

    def assignment(self, token):
        return self.request("GET", "/v1/device/assignment", token)

    def test_pairing_is_idempotent_and_claim_is_single_use(self):
        token = secrets.token_urlsafe(32)
        self.assertEqual(self.assignment(token), (401, None))
        status, payload = self.begin(token)
        self.assertEqual(status, 201)
        self.assertEqual(self.begin(token), (200, payload))
        self.assertEqual(self.assignment(payload["code"]), (401, None))

        names = ("kitchen", "office")
        with ThreadPoolExecutor(max_workers=2) as executor:
            claims = executor.map(lambda name: self.cli("claim", payload["code"], name), names)
            results = list(claims)
        self.assertEqual(sorted(result.returncode for result in results), [0, 2])

        winner = next(name for name, result in zip(names, results) if result.returncode == 0)
        self.assertEqual(self.assignment(token), (200, {"url": None}))
        self.assertEqual(self.begin(token), (200, {"code": None}))
        self.assertEqual(self.cli("assign", winner, "https://example.com/first").returncode, 0)
        self.assertEqual(self.assignment(token)[1]["url"], "https://example.com/first")
        self.assertEqual(self.assignment(secrets.token_urlsafe(32)), (401, None))

    def test_expired_codes_cannot_be_claimed(self):
        token = secrets.token_urlsafe(32)
        status, payload = self.begin(token)
        self.assertEqual(status, 201)
        with closing(registry.connect(self.db)) as db, db:
            db.execute("UPDATE pairings SET expires_at = ?", (int(time.time()) - 1,))
        self.assertEqual(self.cli("claim", payload["code"], "kitchen").returncode, 2)
        status, _ = self.begin(token)
        self.assertEqual(status, 201)

    def test_duplicate_device_name_does_not_consume_code(self):
        manual = self.cli("register", "kitchen")
        self.assertEqual(manual.returncode, 0)
        self.assertEqual(self.assignment(manual.stdout.strip()), (200, {"url": None}))
        token = secrets.token_urlsafe(32)
        _, payload = self.begin(token)
        self.assertEqual(self.cli("claim", payload["code"], "kitchen").returncode, 2)
        self.assertEqual(self.cli("claim", payload["code"], "office").returncode, 0)
        self.assertEqual(self.assignment(token), (200, {"url": None}))

    def test_operator_can_claim_and_assign_from_portal(self):
        password = secrets.token_urlsafe(24)
        with patch.object(registry, "ThreadingHTTPServer") as server:
            registry.serve(self.db, "127.0.0.1", 0, password)
            self.handler = server.call_args.args[1]

        credentials = base64.b64encode(f"operator:{password}".encode()).decode()
        auth = f"Basic {credentials}"
        status, headers, _ = self.http("GET", "/portal")
        self.assertEqual(status, 401)
        self.assertIn(b"WWW-Authenticate: Basic", headers)

        token = secrets.token_urlsafe(32)
        _, pairing = self.begin(token)
        status, headers, html = self.http("GET", "/portal", auth)
        self.assertEqual(status, 200)
        self.assertIn(b"frame-ancestors 'none'", headers)
        csrf = re.search(rb'name="csrf" value="([^"]+)"', html).group(1).decode()
        device = 'Kitchen <test> "tablet"'
        claim = {"code": pairing["code"], "device": device}
        self.assertEqual(self.http("POST", "/portal/claim", auth, claim)[0], 403)
        self.assertEqual(self.assignment(token), (401, None))
        claim["csrf"] = csrf
        status, _, html = self.http("POST", "/portal/claim", auth, claim)
        self.assertEqual(status, 200)
        self.assertIn(b"Kitchen &lt;test&gt; &quot;tablet&quot; paired.", html)
        self.assertEqual(self.http("POST", "/portal/claim", auth, claim)[0], 400)
        self.assertEqual(self.assignment(token), (200, {"url": None}))
        assign = {"csrf": csrf, "device": device, "url": "http://example.com/no"}
        self.assertEqual(self.http("POST", "/portal/assign", auth, assign)[0], 400)
        assign["url"] = "https://example.com/calendar"
        self.assertEqual(self.http("POST", "/portal/assign", auth, assign)[0], 200)
        good = self.assignment(token)[1]
        self.assertEqual(good["url"], assign["url"])
        report = {"id": good["deployment_id"], "status": "active"}
        self.assertEqual(self.http("POST", "/v1/device/report", f"Bearer {token}", data=report)[0], 200)
        self.assertEqual(self.http("GET", "/v1/device/assignment", f"Bearer {token}",
                                   displayed=good["deployment_id"])[0], 200)
        assign["url"] = "https://example.com/new"
        status, _, html = self.http("POST", "/portal/assign", auth, assign)
        self.assertEqual(status, 200)
        self.assertIn(b"Connection: Online", html)
        self.assertIn(b"Last reported source: <code>https://example.com/calendar</code>", html)
        self.assertIn(b"Restore this version", html)
        rollback_form = html.split(b'action="/portal/rollback"', 1)[1].split(b'</form>', 1)[0]
        rollback_id = re.search(rb'name="id" value="([^"]+)"', rollback_form).group(1).decode()
        data = {"csrf": csrf, "device": device, "id": rollback_id,
                "target_id": good["deployment_id"], "current_id": self.assignment(token)[1]["deployment_id"]}
        status, _, html = self.http("POST", "/portal/rollback", auth, data)
        self.assertEqual(status, 200)
        self.assertIn(b"pending", html)
        self.assertEqual(self.assignment(token), (200, {"url": good["url"], "deployment_id": rollback_id}))

    def test_unconfigured_portal_is_disabled(self):
        self.assertEqual(self.http("GET", "/portal")[0], 404)
        self.assertEqual(self.http("POST", "/portal/claim", form={"csrf": "no"})[0], 404)

    def test_assistant_connection_requires_the_owner_and_matching_code(self):
        settings = portal_auth.GoogleSignIn("test-client", "test-secret", "https://registry.example.com")
        with patch.object(registry, "ThreadingHTTPServer") as server:
            registry.serve(self.db, "127.0.0.1", 0, google_signin=settings)
            self.handler = server.call_args.args[1]

        self.cli("register", "tablet-id")
        session, other_session = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        with closing(registry.connect(self.db)) as db, db:
            db.execute("INSERT INTO device_owners VALUES (?, ?, ?)", ("tablet-id", "owner", "Kitchen"))
            for token, subject in ((session, "owner"), (other_session, "other")):
                db.execute("INSERT INTO portal_sessions VALUES (?, ?, ?)",
                           (registry.token_hash(token), subject, int(time.time()) + 3600))
        cookie = f"{portal_auth.SESSION_COOKIE}={session}"
        other_cookie = f"{portal_auth.SESSION_COOKIE}={other_session}"
        csrf = registry.token_hash("csrf:" + session)
        other_csrf = registry.token_hash("csrf:" + other_session)
        fields = {"csrf": csrf, "device": "tablet-id", "provider": "muse"}
        self.assertEqual(self.http("POST", "/portal/assistant", form={**fields, "csrf": other_csrf},
                                   cookie=other_cookie)[0], 400)
        status, headers, _ = self.http("POST", "/portal/assistant", form=fields, cookie=cookie)
        self.assertEqual(status, 303)
        path = re.search(rb"Location: (/portal/assistant/[a-f0-9]{32})", headers).group(1).decode()
        identifier = path.rsplit("/", 1)[1]
        setup = f"/v1/connect/{identifier}"
        status, _, setup_page = self.http("GET", path, cookie=cookie)
        self.assertEqual(status, 200)
        self.assertIn(b"Connect Muse", setup_page)
        self.assertNotIn(b"Share setup link", setup_page)
        self.assertNotIn(b'id="share-setup"', setup_page)
        self.assertIn(b'id="copy-setup"', setup_page)
        self.assertIn(b'href="https://applink.muse.ai/"', setup_page)
        self.assertEqual(self.http("GET", path, cookie=other_cookie)[0], 404)
        status, _, instructions = self.http("GET", setup)
        self.assertEqual(status, 200)
        self.assertNotIn(b"Kitchen", instructions)
        self.assertEqual(self.http("POST", setup + "/start")[0], 401)

        agent = secrets.token_urlsafe(32)
        intruder = secrets.token_urlsafe(32)
        _, challenge = self.request("POST", setup + "/start", agent)
        self.assertRegex(challenge["approval_code"], r"^[0-9]{6}$")
        self.assertEqual(self.request("POST", setup + "/start", agent)[1], challenge)
        self.assertEqual(self.request("POST", setup + "/start", intruder)[0], 409)
        self.assertEqual(self.request("GET", "/v1/agent/device", agent)[0], 401)
        self.assertEqual(self.request("GET", setup, agent)[1], {"status": "awaiting_approval"})

        approval = {"csrf": csrf, "connection_id": identifier, "approval_code": challenge["approval_code"]}
        self.assertEqual(self.http("POST", "/portal/assistant/approve",
                                   form={**approval, "csrf": other_csrf}, cookie=other_cookie)[0], 404)
        status, _, rejected = self.http("POST", "/portal/assistant/approve",
                                         form={**approval, "approval_code": "wrong"}, cookie=cookie)
        self.assertEqual(status, 400)
        self.assertIn(b'id="approval-error" class="notice" role="alert"', rejected)
        self.assertIn(b'aria-describedby="approval-error"', rejected)
        for _ in range(2):
            self.assertEqual(self.http("POST", "/portal/assistant/approve", form=approval, cookie=cookie)[0], 303)
        self.assertEqual(self.request("GET", setup, agent)[1]["status"], "connected")
        self.assertEqual(self.request("GET", setup, intruder)[0], 403)
        self.assertEqual(self.request("GET", "/v1/agent/device", agent)[1]["device_name"], "Kitchen")
        status, _, confirmation = self.http("GET", path, cookie=cookie)
        self.assertEqual(status, 200)
        self.assertIn(b"<h1>Muse is connected</h1>", confirmation)
        self.assertIn(b"<strong>Kitchen</strong>", confirmation)
        for choice in (b"Family Dashboard", b"Fitness Dashboard", b"Loon Mountain Trail Report"):
            self.assertIn(b"<h3>" + choice + b"</h3>", confirmation)
        self.assertIn(b"data-copy data-idea=", confirmation)
        self.assertNotIn(b"approved health source", confirmation)
        self.assertIn(b"Preview Muse", confirmation)
        self.assertIn(b"Open Muse", confirmation)
        status, _, home = self.http("GET", "/portal", cookie=cookie)
        self.assertEqual(status, 200)
        self.assertIn(b'href="https://applink.muse.ai/" target="_blank" rel="noopener noreferrer">Ask your assistant for a change</a>', home)
        self.assertNotIn(b'class="request-composer"', home)
        self.assertIn(b"/portal/starters.js", confirmation)
        starter_path = "/portal/starters?device=tablet-id"
        self.assertEqual(self.http("GET", starter_path, cookie=other_cookie)[0], 404)
        status, _, ideas = self.http("GET", starter_path, cookie=cookie)
        self.assertEqual(status, 200)
        self.assertIn(b"<h1>Dashboard ideas</h1>", ideas)
        self.assertIn(b"Open Muse", ideas)
        for choice in (b"Living Portrait", b"Family Arcade"):
            self.assertIn(b"<h3>" + choice + b"</h3>", ideas)
        self.assertNotIn(b'src="https://vibedash-phi.vercel.app/', ideas)
        for filename, mime, magic in (
                ("family.webp", b"image/webp", b"RIFF"),
                ("portrait.jpg", b"image/jpeg", b"\xff\xd8"),
                ("loon.webp", b"image/webp", b"RIFF"),
                ("fitness.webp", b"image/webp", b"RIFF"),
                ("arcade.svg", b"image/svg+xml", b"<svg")):
            asset_path = "/portal/starter-images/" + filename
            self.assertIn(('src="' + asset_path + '"').encode(), ideas)
            status, headers, body = self.http("GET", asset_path)
            self.assertEqual(status, 200)
            self.assertIn(b"Content-Type: " + mime, headers)
            self.assertTrue(body.startswith(magic))
        self.assertEqual(self.http("GET", "/portal/starter-images/unknown.jpg")[0], 404)
        home = self.http("GET", "/portal", cookie=cookie)[2]
        self.assertIn(b"Ready for your first experience", home)
        self.assertNotIn(b"starter-grid", home)
        self.assertIn(b'id="pairing" hidden', home)
        self.assertIn(b'<a href="/portal?add=1">Add a tablet</a>', home)
        adding = self.http("GET", "/portal?add=1", cookie=cookie)[2]
        self.assertNotIn(b'id="pairing" hidden', adding)
        self.assertIn(b'id="tablets" hidden', adding)
        new_owner = self.http("GET", "/portal", cookie=other_cookie)[2]
        self.assertIn(b"Pair your first tablet</h1>", new_owner)
        self.assertIn(b'id="tablets" hidden', new_owner)
        self.assertNotIn(b"Approve connection", confirmation)
        self.assertNotIn(agent.encode(), confirmation)

        with patch.object(registry.time, "time", return_value=time.time() + 601):
            self.assertEqual(self.request("GET", setup, agent)[0], 404)
            self.assertEqual(self.request("GET", "/v1/agent/device", agent)[0], 200)
        self.assertEqual(self.cli("revoke-agents", "tablet-id").returncode, 0)
        self.assertEqual(self.request("GET", "/v1/agent/device", agent)[0], 401)

    def test_managed_dashboard_publish_is_private_and_idempotent(self):
        settings = portal_auth.GoogleSignIn("client", "secret", "https://registry.example.com")
        with patch.object(registry, "ThreadingHTTPServer") as server:
            registry.serve(self.db, "127.0.0.1", 0, google_signin=settings)
            self.handler = server.call_args.args[1]

        tablet = self.cli("register", "kitchen").stdout.strip()
        other_tablet = self.cli("register", "office").stdout.strip()
        agent = self.cli("grant-agent", "kitchen").stdout.strip()
        identifier = "a" * 32
        draft = {"id": identifier, "html": "<!doctype html><h1>Family Dashboard</h1><p>Lemon chicken</p>"}

        def publish(body):
            status, _, response = self.http("POST", registry.PUBLISH_PATH, f"Bearer {agent}", data=body)
            return status, json.loads(response)

        self.assertEqual(publish({**draft, "html": " "})[0], 400)
        self.assertEqual(publish({**draft, "html": "x" * registry.PUBLISH_BODY_LIMIT})[0], 400)
        self.assertEqual(self.assignment(tablet), (200, {"url": None}))
        status, created = publish(draft)
        self.assertEqual(status, 202)
        self.assertEqual(created["status"], "pending")
        self.assertEqual(publish(draft), (202, created))
        self.assertEqual(publish({**draft, "html": "<h1>Different</h1>"})[0], 409)
        self.assertEqual(self.assignment(tablet)[1]["url"], created["url"])

        path = registry.DASHBOARD_PATH + identifier
        self.assertEqual(self.http("GET", path)[0], 401)
        for unauthorized in (other_tablet, agent):
            self.assertEqual(self.http("GET", path, f"Bearer {unauthorized}")[0], 404)
        status, headers, body = self.http("GET", path, f"Bearer {tablet}")
        self.assertEqual(status, 200)
        self.assertIn(b"Content-Type: text/html; charset=utf-8", headers)
        self.assertIn(b"default-src 'none'", headers)
        self.assertNotIn(b"script-src 'self'", headers)
        self.assertEqual(body, draft["html"].encode())

        session, other_session = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        with closing(registry.connect(self.db)) as db, db:
            db.execute("INSERT INTO device_owners VALUES (?, ?, ?)", ("kitchen", "owner", "Kitchen"))
            for token, subject in ((session, "owner"), (other_session, "other")):
                db.execute("INSERT INTO portal_sessions VALUES (?, ?, ?)",
                           (registry.token_hash(token), subject, int(time.time()) + 3600))
        owner_cookie = f"{portal_auth.SESSION_COOKIE}={session}"
        other_cookie = f"{portal_auth.SESSION_COOKIE}={other_session}"
        preview_path = f"/portal/preview?device=kitchen&release={identifier}"
        self.assertEqual(self.http("GET", preview_path, cookie=owner_cookie)[0], 404)
        self.http("GET", "/v1/device/assignment", f"Bearer {tablet}", displayed=identifier)
        self.assertEqual(self.http("GET", preview_path, cookie=other_cookie)[0], 404)
        status, headers, preview = self.http("GET", preview_path, cookie=owner_cookie)
        self.assertEqual((status, preview), (200, body))
        self.assertIn(b"Content-Security-Policy: sandbox;", headers)
        self.assertIn(b"frame-ancestors 'self'", headers)
        home = self.http("GET", "/portal", cookie=owner_cookie)[2]
        self.assertIn(b"<iframe sandbox", home)
        self.assertIn(b"Showing Household dashboard", home)

        report = {"id": identifier, "status": "failed", "failure_reason": "dashboard_empty"}
        self.assertEqual(self.http("POST", "/v1/device/report", f"Bearer {tablet}", data=report)[0], 200)
        status, result = publish(draft)
        self.assertEqual((status, result["status"], result["failure_reason"]), (202, "failed", "dashboard_empty"))

    def test_private_binary_media_publish_download_preview_and_rollback(self):
        settings = portal_auth.GoogleSignIn("client", "secret", "https://registry.example.com")
        with patch.object(registry, "ThreadingHTTPServer") as server:
            registry.serve(self.db, "127.0.0.1", 0, google_signin=settings)
            self.handler = server.call_args.args[1]

        tablet = self.cli("register", "kitchen").stdout.strip()
        other_tablet = self.cli("register", "office").stdout.strip()
        agent = self.cli("grant-agent", "kitchen").stdout.strip()
        identifier = "a" * 32
        payload = b"\x00\x00\x00\x18ftypisom\x00\x00\x00\x00fixture"
        publish_path = media.AGENT_PATH + identifier
        download_path = media.DEVICE_PATH + identifier + ".mp4"

        def upload(token, body=payload, content_type="video/mp4"):
            status, _, result = self.http("PUT", publish_path, f"Bearer {token}", binary=(body, content_type))
            return status, json.loads(result)

        self.assertEqual(upload(tablet)[0], 401)
        self.assertEqual(upload(agent, content_type="text/html")[0], 415)
        self.assertEqual(upload(agent, body=b"not an mp4")[0], 400)
        with patch.object(media, "MAX_BYTES", 16):
            self.assertEqual(upload(agent)[0], 413)
        with patch.object(media, "TABLET_QUOTA", 1):
            self.assertEqual(upload(agent)[0], 507)
        self.assertEqual(self.assignment(tablet), (200, {"url": None}))
        status, release = upload(agent)
        self.assertEqual(status, 202)
        self.assertEqual({k:v for k,v in release.items() if k not in ("readiness","device","status_message")}, {"id": identifier, "url": settings.origin + download_path,
                                   "status": "pending", "current": True})
        self.assertEqual(upload(agent), (202, release))
        self.assertEqual(upload(agent, payload + b"different")[0], 409)

        self.assertEqual(self.http("GET", download_path)[0], 401)
        for unauthorized in (agent, other_tablet):
            self.assertEqual(self.http("GET", download_path, f"Bearer {unauthorized}")[0], 404)
        status, headers, body = self.http("GET", download_path, f"Bearer {tablet}", extra="Range: bytes=4-7\r\n")
        self.assertEqual((status, body), (206, b"ftyp"))
        self.assertIn(b"Content-Range: bytes 4-7/", headers)
        self.assertEqual(self.http("GET", download_path, f"Bearer {tablet}", extra="Range: bytes=999-\r\n")[0], 416)
        status, _, body = self.http("GET", download_path, f"Bearer {tablet}")
        self.assertEqual((status, body), (200, payload))

        with closing(registry.connect(self.db)) as db, db:
            db.execute("INSERT INTO device_owners VALUES (?, ?, ?)", ("kitchen", "owner", "Kitchen"))
            session = secrets.token_urlsafe(32)
            db.execute("INSERT INTO portal_sessions VALUES (?, ?, ?)",
                       (registry.token_hash(session), "owner", int(time.time()) + 3600))
        cookie = f"{portal_auth.SESSION_COOKIE}={session}"
        preview = f"/portal/preview?device=kitchen&release={identifier}"
        self.assertEqual(self.http("GET", preview, cookie=cookie)[0], 404)
        self.http("GET", "/v1/device/assignment", f"Bearer {tablet}", displayed=identifier)
        self.assertEqual(self.http("GET", preview, cookie=cookie)[2], payload)
        self.assertIn(b"<video ", self.http("GET", "/portal", cookie=cookie)[2])

        report = {"id": identifier, "status": "active"}
        self.assertEqual(self.http("POST", "/v1/device/report", f"Bearer {tablet}", data=report)[0], 200)
        self.assertEqual(self.cli("assign", "kitchen", "https://example.com/another").returncode, 0)
        current = self.assignment(tablet)[1]["deployment_id"]
        rollback = {"id": "b" * 32, "target_id": identifier, "current_id": current}
        status, _, body = self.http("POST", "/v1/agent/rollback", f"Bearer {agent}", data=rollback)
        self.assertEqual(status, 202)
        self.assertEqual(json.loads(body)["url"], release["url"])
        with closing(registry.connect(self.db)) as db, db:
            registry.unpair_device(db, "kitchen")
            self.assertEqual(db.execute("SELECT COUNT(*) FROM media_releases").fetchone()[0], 0)

    def test_agent_scope_idempotency_and_device_reports(self):
        tablet = self.cli("register", "kitchen").stdout.strip()
        other_tablet = self.cli("register", "office").stdout.strip()
        agent = self.cli("grant-agent", "kitchen").stdout.strip()
        other_agent = self.cli("grant-agent", "office").stdout.strip()
        first = {"id": "a" * 32, "url": "https://example.com/one"}
        second = {"id": "b" * 32, "url": "https://example.com/two"}

        def request(method, path, token, data=None):
            status, _, body = self.http(method, path, f"Bearer {token}", data=data)
            return status, json.loads(body)

        endpoint = "/v1/agent/deployments"
        self.assertEqual(request("POST", endpoint, tablet, first)[0], 401)
        with ThreadPoolExecutor(max_workers=2) as executor:
            replays = list(executor.map(lambda _: request("POST", endpoint, agent, first), range(2)))
        self.assertEqual(replays[0], replays[1])
        self.assertEqual((replays[0][0], {k:v for k,v in replays[0][1].items() if k not in ("readiness","device","status_message")}), (202, {**first, "status": "pending", "current": True}))
        self.assertEqual(replays[0][1]["readiness"]["phase"], "queued")
        self.assertEqual(request("POST", endpoint, agent, {**first, "url": second["url"]})[0], 409)
        self.assertEqual(self.assignment(tablet), (200, {"url": first["url"], "deployment_id": first["id"]}))
        self.assertEqual(self.assignment(other_tablet), (200, {"url": None}))
        self.assertEqual(request("GET", f"{endpoint}/{first['id']}", other_agent)[0], 404)

        self.assertEqual(request("POST", endpoint, agent, second)[0], 202)
        report_endpoint = "/v1/device/report"
        self.assertEqual(request("POST", report_endpoint, tablet, {"id": first["id"], "status": "active"})[0], 409)
        self.assertEqual(request("POST", report_endpoint, agent, {"id": second["id"], "status": "active"})[0], 401)
        self.assertEqual(request("POST", report_endpoint, other_tablet, {"id": second["id"], "status": "active"})[0], 409)
        self.assertEqual(request("GET", f"{endpoint}/{first['id']}", agent)[1]["status"], "superseded")
        for state in ("failed", "active"):
            self.assertEqual(request("POST", report_endpoint, tablet, {"id": second["id"], "status": state})[0], 200)
            self.assertEqual(request("GET", f"{endpoint}/{second['id']}", agent)[1]["status"], state)

        self.assertEqual(request("POST", endpoint, agent, first)[1]["current"], False)
        self.assertEqual(request("GET", "/v1/agent/device", agent)[1]["deployment"]["id"], second["id"])
        self.assertEqual(self.cli("revoke-agents", "kitchen").returncode, 0)
        self.assertEqual(request("GET", "/v1/agent/device", agent)[0], 401)
        self.assertEqual(request("GET", "/v1/agent/device", other_agent)[0], 200)

    def test_existing_assignment_remains_readable(self):
        tablet = self.cli("register", "kitchen").stdout.strip()
        url = "https://example.com/existing"
        with closing(registry.connect(self.db)) as db, db:
            db.execute("UPDATE devices SET url = ? WHERE id = 'kitchen'", (url,))
        self.assertEqual(self.assignment(tablet), (200, {"url": url}))

    def test_heartbeat_distinguishes_offline_from_a_failed_update(self):
        tablet = self.cli("register", "kitchen").stdout.strip()
        agent = self.cli("grant-agent", "kitchen").stdout.strip()
        other_tablet = self.cli("register", "office").stdout.strip()
        lookup = "/v1/agent/device"
        assignment = "/v1/device/assignment"
        good_url = "https://example.com/calendar"
        failed_url = "https://example.com/missing"
        self.assertEqual(self.request("GET", lookup, agent)[1]["health"],
                         {"status": "unknown", "last_seen": None, "displayed": None,
                          "surface": {"mode": "unknown"},
                          "status_message": "Waiting for the tablet’s first check-in. Open Wonderframed and connect to Wi-Fi."})
        self.cli("assign", "kitchen", good_url)
        good = self.assignment(tablet)[1]["deployment_id"]
        self.http("POST", "/v1/device/report", f"Bearer {tablet}", data={"id": good, "status": "active"})
        self.cli("assign", "kitchen", failed_url)
        bad = self.assignment(tablet)[1]["deployment_id"]
        report = {"id": bad, "status": "failed", "failure_reason": "cross_origin_redirect"}
        self.assertEqual(self.http("POST", "/v1/device/report", f"Bearer {tablet}", data=report)[0], 200)
        self.assertEqual(self.http("POST", "/v1/device/report", f"Bearer {tablet}",
                                   data={**report, "failure_reason": "arbitrary text"})[0], 400)

        with patch.object(registry.time, "time", return_value=1_800_000_000):
            self.assertEqual(self.http("GET", assignment, f"Bearer {agent}", displayed=good)[0], 401)
            self.assertEqual(self.http("GET", assignment, f"Bearer {other_tablet}", displayed=good)[0], 200)
            self.assertEqual(self.request("GET", lookup, agent)[1]["health"]["status"], "unknown")
            self.assertEqual(self.http("GET", assignment, f"Bearer {tablet}", displayed=good)[0], 200)
            _, details = self.request("GET", lookup, agent)
            self.assertEqual(details["deployment"]["status"], "failed")
            self.assertEqual(details["deployment"]["failure_reason"], "cross_origin_redirect")
            self.assertEqual(details["health"]["status"], "online")
            self.assertIsNotNone(details["health"]["last_seen"])
            self.assertEqual(details["health"]["displayed"]["id"], good)
            self.assertFalse(details["health"]["displayed"]["current"])

        with patch.object(registry.time, "time", return_value=1_800_000_060):
            self.assignment(tablet)  # A legacy poll doesn't change the visible-release record.
            health = self.request("GET", lookup, agent)[1]["health"]
            self.assertEqual(health["status"], "offline")
            self.assertEqual(health["displayed"]["id"], good)
            self.http("GET", assignment, f"Bearer {tablet}", displayed="none")
            health = self.request("GET", lookup, agent)[1]["health"]
            self.assertEqual(health["status"], "online")
            self.assertIsNone(health["displayed"])

    def test_customer_pairing_and_account_isolation(self):
        google = portal_auth.GoogleSignIn("test-client", "test-secret", "https://registry.example.com")

        def restart():
            with patch.object(registry, "ThreadingHTTPServer") as server:
                registry.serve(self.db, "127.0.0.1", 0, google_signin=google)
                self.handler = server.call_args.args[1]

        def sign_in(subject, pairing_code):
            status, headers, _ = self.http("POST", "/portal/login", form={"code": pairing_code})
            self.assertEqual(status, 303)
            self.assertIn(b"code_challenge_method=S256", headers)
            self.assertIn(b"prompt=select_account", headers)
            state = re.search(rb"Set-Cookie: (__Host-vibedash-signin=([A-Za-z0-9_-]+));", headers)
            cookie, value = state.group(1).decode(), state.group(2).decode()
            callback = "/portal/callback?" + urlencode({"state": value, "code": "google-code"})
            self.assertEqual(self.http("GET", callback)[0], 400)
            with patch.object(portal_auth.GoogleSignIn, "subject_for_code", return_value=subject) as exchange:
                status, headers, _ = self.http("GET", callback, cookie=cookie)
                self.assertEqual(status, 303)
                self.assertEqual(exchange.call_args.args[0], "google-code")
                self.assertEqual(self.http("GET", callback, cookie=cookie)[0], 400)
                self.assertEqual(exchange.call_count, 1)
            self.assertIn(f"Location: /portal#code={pairing_code}".encode(), headers)
            self.assertIn(b"Secure; HttpOnly; SameSite=Lax", headers)
            return re.search(rb"Set-Cookie: (__Host-vibedash-session=[A-Za-z0-9_-]+);", headers).group(1).decode()

        def csrf_for(cookie):
            status, _, html = self.http("GET", "/portal", cookie=cookie)
            self.assertEqual(status, 200)
            return re.search(rb'name="csrf" value="([^"]+)"', html).group(1).decode()

        restart()
        status, headers, html = self.http("GET", "/portal")
        self.assertEqual(status, 200)
        self.assertIn(b"form-action 'self' https://accounts.google.com;", headers)
        self.assertIn(b"Continue with Google", html)
        devices = [secrets.token_urlsafe(32) for _ in range(2)]
        owners = {}
        for subject, device_token in zip(("household-one", "household-two"), devices):
            _, pairing = self.begin(device_token)
            cookie = sign_in(subject, pairing["code"])
            csrf = csrf_for(cookie)
            claim = {"csrf": csrf, "device": "Kitchen", "code": pairing["code"]}
            status, headers, body = self.http("POST", "/portal/claim", form=claim, cookie=cookie)
            self.assertEqual(status, 303)
            location = re.search(rb'Location: ([^\r\n]+)', headers).group(1).decode()
            status, _, body = self.http("GET", location, cookie=cookie)
            self.assertEqual(status, 200)
            self.assertIn(b"Kitchen paired", body)
            identifier = re.search(rb'name="device" value="([a-f0-9]{32})"', body).group(1).decode()
            owners[subject] = (cookie, csrf, identifier)
        first_cookie, first_csrf, first_id = owners["household-one"]
        other_cookie, other_csrf, other_id = owners["household-two"]
        self.assertNotEqual(first_id, other_id)

        restart()
        self.assertEqual(csrf_for(first_cookie), first_csrf)
        _, _, page = self.http("GET", "/portal", cookie=other_cookie)
        self.assertIn(other_id.encode(), page)
        self.assertNotIn(first_id.encode(), page)
        assignment = {"csrf": other_csrf, "device": first_id, "url": "https://example.com/private"}
        self.assertEqual(self.http("POST", "/portal/assign", form=assignment, cookie=other_cookie)[0], 400)
        self.assertEqual(self.assignment(devices[0]), (200, {"url": None}))

        fields = {"csrf": first_csrf, "device": first_id}
        assigned = {**fields, "url": "https://example.com/private"}
        self.assertEqual(self.http("POST", "/portal/assign", form=assigned, cookie=first_cookie)[0], 200)
        self.assertEqual(self.assignment(devices[0])[1]["url"], assigned["url"])
        self.assertEqual(self.http("POST", "/portal/grant", form=fields, cookie=other_cookie)[0], 403)
        status, _, html = self.http("POST", "/portal/grant", form=fields, cookie=first_cookie)
        self.assertEqual(status, 200)
        token = re.search(rb"shown once: ([A-Za-z0-9_-]{43})", html).group(1).decode()
        self.assertEqual(self.request("GET", "/v1/agent/device", token)[1]["device_name"], "Kitchen")
        self.assertEqual(self.http("POST", "/portal/unpair", form=fields, cookie=first_cookie)[0], 400)
        self.assertEqual(self.http("POST", "/portal/unpair", form={**fields, "confirm": "yes"},
                                   cookie=first_cookie)[0], 200)
        self.assertEqual(self.assignment(devices[0])[0], 410)
        self.assertEqual(self.begin(devices[0])[0], 410)
        self.assertEqual(self.request("GET", "/v1/agent/device", token)[0], 401)
        self.assertEqual(self.assignment(devices[1]), (200, {"url": None}))
        self.assertEqual(self.http("POST", "/portal/logout", form={"csrf": first_csrf}, cookie=first_cookie)[0], 303)
        self.assertIn(b"Continue with Google", self.http("GET", "/portal", cookie=first_cookie)[2])
        with closing(sqlite3.connect(self.db)) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM device_owners").fetchone()[0], 1)

    def test_rollback_requires_a_confirmed_release_and_current_assignment(self):
        tablet = self.cli("register", "kitchen").stdout.strip()
        agent = self.cli("grant-agent", "kitchen").stdout.strip()
        self.cli("register", "office")
        other_agent = self.cli("grant-agent", "office").stdout.strip()
        history = "/v1/agent/deployments"
        rollback = "/v1/agent/rollback"
        good = {"id": "a" * 32, "url": "https://example.com/calendar"}
        bad = {"id": "b" * 32, "url": "https://example.com/missing"}
        repair = {"id": "c" * 32, "target_id": good["id"], "current_id": bad["id"]}

        def request(method, path, credential, data=None):
            status, _, body = self.http(method, path, f"Bearer {credential}", data=data)
            return status, json.loads(body)

        self.assertEqual(request("POST", history, agent, good)[0], 202)
        self.assertEqual(request("POST", rollback, agent, repair)[0], 409)
        report = "/v1/device/report"
        self.assertEqual(request("POST", report, tablet, {"id": good["id"], "status": "active"})[0], 200)
        self.assertEqual(request("POST", history, agent, bad)[0], 202)
        self.assertEqual(request("POST", report, tablet, {"id": bad["id"], "status": "failed"})[0], 200)
        self.assertEqual(request("POST", rollback, agent, {**repair, "target_id": bad["id"]})[0], 409)
        self.assertEqual(request("POST", rollback, agent, {**repair, "current_id": good["id"]})[0], 409)
        office = {"id": "d" * 32, "url": "https://example.com/office"}
        self.assertEqual(request("POST", history, other_agent, office)[0], 202)
        self.assertEqual(request("POST", rollback, other_agent, {**repair, "current_id": office["id"]})[0], 409)
        self.assertEqual(request("GET", history, other_agent)[1]["deployments"][0]["id"], office["id"])

        result = {"id": repair["id"], "url": good["url"], "status": "pending", "current": True,
                  "rollback_of": good["id"]}
        with ThreadPoolExecutor(max_workers=2) as executor:
            attempts = list(executor.map(lambda _: request("POST", rollback, agent, repair), range(2)))
        result.update(readiness=attempts[0][1]["readiness"],device=attempts[0][1]["device"], status_message=attempts[0][1]["status_message"])
        self.assertEqual(attempts, [(202, result), (202, result)])
        self.assertEqual(self.assignment(tablet), (200, {"url": good["url"], "deployment_id": repair["id"]}))
        self.assertEqual(request("POST", history, agent, {"id": repair["id"], "url": good["url"]})[0], 409)
        self.assertEqual(request("POST", report, tablet, {"id": repair["id"], "status": "active"})[0], 200)
        self.assertEqual(request("POST", rollback, agent, repair)[1]["status"], "active")
        _, response = request("GET", history, agent)
        self.assertEqual([(entry["id"], entry["status"]) for entry in response["deployments"]],
                         [(repair["id"], "active"), (bad["id"], "failed"), (good["id"], "active")])


if __name__ == "__main__":
    unittest.main()
