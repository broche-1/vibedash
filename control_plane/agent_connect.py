"""Unattended assistants can request a device credential that only its owner can activate."""

from dataclasses import dataclass
import hmac
import secrets
import os
import re


TTL = 600
PROVIDERS = {
    "muse": ("Muse", "Open your Muse conversation.", "https://applink.muse.ai/"),
    "instinct": ("Instinct", "Open your existing text or WhatsApp conversation with Instinct.", None),
    "dots": ("Dots", "Open your dot in the ChatGPT app.", None),
    "claude": ("Claude / Duet", "Add Wonderframed in your Claude account, then use it in Duet.", "https://claude.ai/duet"),
    "grok": ("Grok Bot", "Open your Grok Bot conversation.", None),
    "other": ("Another assistant", "Open your usual conversation with your assistant.", None),
}


def public_chatgpt_plugin_url():
    """Operator config must name the reviewed public listing, never a private test link."""
    value = os.environ.get('WONDERFRAMED_CHATGPT_PLUGIN_URL',
                           'https://chatgpt.com/plugins/plugin_asdk_app_6b1b504ac2588191999bc2a136a74fc6')
    if value and not re.fullmatch(r'https://chatgpt[.]com/plugins/(?:Plugin_|plugin_asdk_app_|plugin_connector_)[a-f0-9]{32}', value):
        raise ValueError('Use the exact public ChatGPT plugin listing URL without query parameters.')
    return value


@dataclass(frozen=True)
class Connection:
    device_id: str
    device_name: str
    provider: str
    credential_hash: str | None
    approval_code: str | None
    approved: bool


def initialize(db):
    db.execute("""
        CREATE TABLE IF NOT EXISTS assistant_connections (
            id TEXT PRIMARY KEY,
            device_id TEXT NOT NULL,
            provider TEXT NOT NULL,
            expires_at INTEGER NOT NULL,
            credential_hash TEXT,
            approval_code TEXT,
            approved INTEGER NOT NULL DEFAULT 0
        )
    """)


def create(db, device_id, provider, now):
    if provider not in PROVIDERS:
        raise ValueError("Choose an assistant to continue.")
    db.execute("DELETE FROM assistant_connections WHERE expires_at <= ? OR (device_id = ? AND approved = 0)",
               (now, device_id))
    identifier = secrets.token_hex(16)
    db.execute("INSERT INTO assistant_connections (id, device_id, provider, expires_at) VALUES (?, ?, ?, ?)",
               (identifier, device_id, provider, now + TTL))
    return identifier


def find(db, identifier, now, subject=None):
    row = db.execute("""
        SELECT c.device_id, o.name, c.provider, c.credential_hash, c.approval_code, c.approved
        FROM assistant_connections c
        JOIN device_owners o ON o.device_id = c.device_id
        WHERE c.id = ? AND c.expires_at > ? AND (? IS NULL OR o.subject = ?)
    """, (identifier, now, subject, subject)).fetchone()
    return Connection(*row) if row else None


def pending_id(db, device_id, now):
    row = db.execute("""
        SELECT id FROM assistant_connections WHERE device_id = ? AND expires_at > ? AND approved = 0
    """, (device_id, now)).fetchone()
    return row[0] if row else None


def request(db, connection, identifier, digest):
    if connection.provider == "claude":
        raise ValueError("Connect Claude through the Wonderframed OAuth MCP connector, not a setup code.")
    if connection.credential_hash and not hmac.compare_digest(connection.credential_hash, digest):
        raise ValueError("Another assistant already started this link. Ask for a fresh setup link.")
    if connection.approved and not credential_active(db, connection):
        raise ValueError("This connection was revoked. Ask for a fresh setup link.")
    if connection.approval_code:
        return connection.approval_code
    if db.execute("SELECT 1 FROM agent_credentials WHERE token_hash = ?", (digest,)).fetchone():
        raise ValueError("Generate a new credential for this connection.")
    code = f"{secrets.randbelow(1_000_000):06d}"
    db.execute("UPDATE assistant_connections SET credential_hash = ?, approval_code = ? WHERE id = ?",
               (digest, code, identifier))
    return code


def approve(db, connection, identifier, code):
    if not connection.credential_hash or not connection.approval_code or not hmac.compare_digest(
        connection.approval_code.encode("ascii"), code.encode("utf-8")
    ):
        raise ValueError("Enter the six-digit code your assistant gave you.")
    if connection.approved:
        if credential_active(db, connection):
            return
        raise ValueError("This connection was revoked. Start a new connection.")
    result = db.execute("INSERT INTO agent_credentials VALUES (?, ?) ON CONFLICT(token_hash) DO NOTHING",
                        (connection.credential_hash, connection.device_id))
    if result.rowcount != 1:
        raise ValueError("Start a new connection so your assistant can generate a fresh credential.")
    db.execute("UPDATE assistant_connections SET approved = 1 WHERE id = ?", (identifier,))


def credential_active(db, connection):
    return bool(db.execute("SELECT 1 FROM agent_credentials WHERE token_hash = ? AND device_id = ?",
                           (connection.credential_hash, connection.device_id)).fetchone())
