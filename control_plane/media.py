"""Private, immutable media attached to existing device deployments."""

from hashlib import sha256
import re
import shutil


MAX_BYTES = 24 * 1024 * 1024
TABLET_QUOTA = 96 * 1024 * 1024
REGISTRY_QUOTA = 384 * 1024 * 1024
DEVICE_PATH = "/v1/device/media/"
AGENT_PATH = "/v1/agent/media/"
TYPES = {"jpg": "image/jpeg", "png": "image/png", "webp": "image/webp", "mp4": "video/mp4"}
EXTENSIONS = {mime: ext for ext, mime in TYPES.items()}
DEVICE_ROUTE = re.compile(DEVICE_PATH + r"([a-f0-9]{32})\.(jpg|png|webp|mp4)")
UPLOAD_ROUTE = re.compile(AGENT_PATH + r"([a-f0-9]{32})")


class QuotaExceeded(ValueError):
    pass


def initialize(db):
    db.execute("""
        CREATE TABLE IF NOT EXISTS media_releases (
            device_id TEXT NOT NULL,
            id TEXT NOT NULL,
            extension TEXT NOT NULL,
            size INTEGER NOT NULL,
            digest TEXT NOT NULL,
            content BLOB NOT NULL,
            UNIQUE (device_id, id)
        )
    """)


def read_upload(source, upload, length, extension):
    """Copy a bounded request to a temporary file before acquiring the write lock."""
    digest = sha256()
    remaining = length
    while remaining:
        chunk = source.read(min(remaining, 64 * 1024))
        if not chunk:
            raise ValueError("The media upload ended early.")
        digest.update(chunk)
        upload.write(chunk)
        remaining -= len(chunk)
    upload.seek(0)
    header = upload.read(16)
    valid = {
        "jpg": header.startswith(b"\xff\xd8\xff"),
        "png": header.startswith(b"\x89PNG\r\n\x1a\n"),
        "webp": header.startswith(b"RIFF") and header[8:12] == b"WEBP",
        "mp4": len(header) >= 16 and header[4:8] == b"ftyp",
    }
    if not valid[extension]:
        raise ValueError("The file does not match the declared media type.")
    upload.seek(0)
    return digest.hexdigest()


def save(db, device_id, identifier, extension, length, digest, upload):
    old = db.execute("""
        SELECT extension, digest FROM media_releases WHERE device_id = ? AND id = ?
    """, (device_id, identifier)).fetchone()
    if old:
        if old != (extension, digest):
            raise ValueError("This deployment ID is already used for different media.")
        return

    global_total, tablet_total = db.execute("""
        SELECT COALESCE(SUM(size), 0), COALESCE(SUM(CASE WHEN device_id = ? THEN size END), 0)
        FROM media_releases
    """, (device_id,)).fetchone()
    if tablet_total + length > TABLET_QUOTA or global_total + length > REGISTRY_QUOTA:
        raise QuotaExceeded("The media storage limit has been reached.")

    row = db.execute("""
        INSERT INTO media_releases VALUES (?, ?, ?, ?, ?, zeroblob(?))
    """, (device_id, identifier, extension, length, digest, length))
    with db.blobopen("media_releases", "content", row.lastrowid) as target:
        shutil.copyfileobj(upload, target, 64 * 1024)


def byte_range(value, size):
    if value is None:
        return 0, size - 1
    match = re.fullmatch(r"bytes=([0-9]{0,20})-([0-9]{0,20})", value)
    if not match or not any(match.groups()):
        raise ValueError
    first, last = match.groups()
    if not first:
        count = int(last)
        if count == 0:
            raise ValueError
        return max(0, size - count), size - 1
    start = int(first)
    end = min(int(last), size - 1) if last else size - 1
    if start > end:
        raise ValueError
    return start, end
