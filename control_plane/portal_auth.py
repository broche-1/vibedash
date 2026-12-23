"""Google OpenID Connect for the pilot portal."""

import base64
from dataclasses import dataclass
import hashlib
from http.cookies import CookieError, SimpleCookie
import json
import re
import secrets
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener


SESSION_COOKIE = "__Host-vibedash-session"
SIGNIN_COOKIE = "__Host-vibedash-signin"
TOKEN = re.compile(r"[A-Za-z0-9_-]{43}")
SESSION_SECONDS = 7 * 24 * 60 * 60
SIGNIN_SECONDS = 600
MAX_PENDING_SIGNINS = 1000


class NoRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


google_http = build_opener(NoRedirects)


def token_hash(token):
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def read_cookie(headers, name):
    try:
        cookie = SimpleCookie(headers.get("Cookie", "")).get(name)
    except CookieError:
        return None
    return cookie.value if cookie and TOKEN.fullmatch(cookie.value) else None


def cookie_header(name, value, max_age):
    return f"{name}={value}; Path=/; Max-Age={max_age}; Secure; HttpOnly; SameSite=Lax"


@dataclass(frozen=True)
class PortalAccount:
    subject: str | None
    csrf: str


@dataclass(frozen=True)
class GoogleSignIn:
    client_id: str
    client_secret: str
    origin: str

    def __post_init__(self):
        url = urlsplit(self.origin)
        if (url.scheme != "https" or not url.hostname or url.username or url.password or
                url.path not in ("", "/") or url.query or url.fragment or
                not self.client_id or not self.client_secret):
            raise ValueError("Set a Google OAuth client ID, client secret, and an HTTPS portal origin.")

    @property
    def callback(self):
        return self.origin.rstrip("/") + "/portal/callback"

    def authorization_url(self, state, verifier):
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest())
        return "https://accounts.google.com/o/oauth2/v2/auth?" + urlencode({
            "client_id": self.client_id,
            "redirect_uri": self.callback,
            "response_type": "code",
            "scope": "openid",
            "prompt": "select_account",
            "state": state,
            "code_challenge": challenge.rstrip(b"=").decode("ascii"),
            "code_challenge_method": "S256",
        })

    def subject_for_code(self, code, verifier):
        form = urlencode({
            "grant_type": "authorization_code",
            "code": code,
            "client_id": self.client_id,
            "client_secret": self.client_secret,
            "redirect_uri": self.callback,
            "code_verifier": verifier,
        }).encode("ascii")
        with google_http.open(Request("https://oauth2.googleapis.com/token", data=form), timeout=10) as response:
            token = json.load(response)["access_token"]

        # The token was obtained directly from Google using our confidential client and PKCE.
        request = Request("https://openidconnect.googleapis.com/v1/userinfo",
                          headers={"Authorization": f"Bearer {token}"})
        with google_http.open(request, timeout=10) as response:
            subject = json.load(response)["sub"]
        if not isinstance(subject, str) or not 1 <= len(subject) <= 255:
            raise ValueError("Google did not return an account identifier.")
        return subject


def start_signin(db, pairing_code, now):
    db.execute("DELETE FROM portal_signins WHERE expires_at <= ?", (now,))
    if db.execute("SELECT COUNT(*) FROM portal_signins").fetchone()[0] >= MAX_PENDING_SIGNINS:
        return None
    state = secrets.token_urlsafe(32)
    verifier = secrets.token_urlsafe(48)
    db.execute("INSERT INTO portal_signins VALUES (?, ?, ?, ?)",
               (token_hash(state), verifier, pairing_code, now + SIGNIN_SECONDS))
    return state, verifier


def consume_signin(db, state, now):
    db.execute("BEGIN IMMEDIATE")
    digest = token_hash(state)
    row = db.execute(
        "SELECT verifier, pairing_code FROM portal_signins WHERE state_hash = ? AND expires_at > ?",
        (digest, now),
    ).fetchone()
    db.execute("DELETE FROM portal_signins WHERE state_hash = ?", (digest,))
    return row
