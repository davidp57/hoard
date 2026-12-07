import base64
import hashlib
import hmac
import ipaddress
import json
import logging
import logging.handlers
import mimetypes
import os
import queue as _queue_module
import re
import secrets
import shutil
import signal
import socket
import sqlite3
import string as _string
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.request
import uuid
import weakref
import zipfile
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import quote, unquote, urlparse

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

# ── Logging ──────────────────────────────────────────────────────────────────
# This block must stay at the very top: every logger.* call below depends on it.
# The default log directory sits next to the SQLite database (a persistent volume
# in production), hence the direct DB_PATH env read — the DB_PATH constant itself
# is defined further down, in the Config section.
_log_level = os.environ.get("LOG_LEVEL", "INFO").upper()
_LOG_FORMAT = "%(asctime)s [%(levelname)s] %(name)s: %(message)s"
_default_log_dir = Path(os.environ.get("DB_PATH", "/data/progress.db")).parent / "logs"
# Empty LOG_DIR disables file logging entirely (used by the test suite).
LOG_DIR = os.environ.get("LOG_DIR", str(_default_log_dir))
LOG_RETENTION_DAYS = int(os.environ.get("LOG_RETENTION_DAYS", "30"))

LOG_FILE: Path | None = None
_log_handlers: list[logging.Handler] = [logging.StreamHandler()]
_log_setup_error: str | None = None

if LOG_DIR:
    try:
        log_dir_path = Path(LOG_DIR)
        log_dir_path.mkdir(parents=True, exist_ok=True)
        LOG_FILE = log_dir_path / "hoard.log"
        _log_handlers.append(
            logging.handlers.TimedRotatingFileHandler(
                LOG_FILE,
                when="midnight",
                backupCount=LOG_RETENTION_DAYS,
                encoding="utf-8",
            )
        )
    except OSError as exc:
        # Never fail startup because of logging — fall back to stdout only.
        LOG_FILE = None
        _log_setup_error = f"file logging disabled ({LOG_DIR}): {exc}"

logging.basicConfig(
    level=getattr(logging, _log_level, logging.INFO),
    format=_LOG_FORMAT,
    handlers=_log_handlers,
)
logger = logging.getLogger("hoard")
if _log_setup_error:
    logger.warning(_log_setup_error)


# Paths already reported as unreadable. A listing that keeps hitting the same
# untraversable folder (every refresh, every client) must not flood the log, so
# each path is warned about once; the set is reset when it grows too large, which
# at worst repeats a warning instead of growing without bound.
_unreadable_warned: set[str] = set()
_UNREADABLE_WARNED_MAX = 4096


def _warn_unreadable(path: Path, exc: OSError) -> None:
    """Log, once per path, an entry the server is not allowed to read or traverse."""
    key = str(path)
    if key in _unreadable_warned:
        return
    if len(_unreadable_warned) >= _UNREADABLE_WARNED_MAX:
        _unreadable_warned.clear()
    _unreadable_warned.add(key)
    logger.warning("Cannot access %s: %s", path, exc)


def _is_dir(path: Path) -> bool:
    """``path.is_dir()``, with a path the server may not access counted as absent.

    On Python 3.12 (the Docker image), pathlib only swallows ENOENT/ENOTDIR/EBADF/ELOOP: a folder
    behind a parent the server cannot traverse (a Synology shared folder whose ACL
    does not admit the container's group) raises EACCES instead of answering False.
    For a path that comes from the settings or the DB, inaccessible means unusable,
    so it is reported as absent and logged.
    """
    try:
        return path.is_dir()
    except OSError as exc:
        _warn_unreadable(path, exc)
        return False


# ── Config ────────────────────────────────────────────────────────────────────
MEDIA_ROOT = Path(os.environ.get("MEDIA_ROOT", "/media"))
# MEDIA_ROOT can be reassigned at runtime via POST /api/settings. Guard writes
# with a lock and read through get_media_root() so a concurrent request never
# sees a torn value mid-update (notably safe_path(), which must resolve against
# a single consistent root).
_media_root_lock = threading.Lock()


def get_media_root() -> Path:
    with _media_root_lock:
        return MEDIA_ROOT


def set_media_root(new_root: Path) -> None:
    global MEDIA_ROOT
    with _media_root_lock:
        MEDIA_ROOT = new_root


def _client_ip(request: Request) -> str:
    """Best-effort client IP for the audit log."""
    return request.client.host if request.client else "unknown"


DB_PATH = Path(os.environ.get("DB_PATH", "/data/progress.db"))


def _resolve_ffmpeg() -> str:
    explicit = os.environ.get("FFMPEG_BIN")
    if explicit:
        return explicit
    if shutil.which("ffmpeg"):
        return "ffmpeg"
    # Search WinGet packages on Windows
    local_app = os.environ.get("LOCALAPPDATA", "")
    if local_app:
        winget_base = Path(local_app) / "Microsoft" / "WinGet" / "Packages"
        if winget_base.exists():
            for candidate in winget_base.rglob("ffmpeg.exe"):
                if "LosslessCut" not in str(candidate):
                    return str(candidate)
    return "ffmpeg"


def _resolve_ffprobe() -> str:
    explicit = os.environ.get("FFPROBE_BIN")
    if explicit:
        return explicit
    if shutil.which("ffprobe"):
        return "ffprobe"
    explicit_ffmpeg = os.environ.get("FFMPEG_BIN") or ""
    if explicit_ffmpeg:
        ffmpeg_path = Path(explicit_ffmpeg)
        if ffmpeg_path.exists():
            probe_name = "ffprobe.exe" if ffmpeg_path.suffix.lower() == ".exe" else "ffprobe"
            candidate = ffmpeg_path.with_name(probe_name)
            if candidate.exists():
                return str(candidate)
    local_app = os.environ.get("LOCALAPPDATA", "")
    if local_app:
        winget_base = Path(local_app) / "Microsoft" / "WinGet" / "Packages"
        if winget_base.exists():
            for candidate in winget_base.rglob("ffprobe.exe"):
                if "LosslessCut" not in str(candidate):
                    return str(candidate)
    return ""


FFMPEG_BIN = _resolve_ffmpeg()
FFPROBE_BIN = _resolve_ffprobe()


# ── App ───────────────────────────────────────────────────────────────────────
def _read_version() -> str:
    """Single source of truth for the app version: pyproject.toml at the repo root
    (copied into the Docker image). Falls back to '0.0.0' if unavailable."""
    try:
        import tomllib  # noqa: PLC0415 — stdlib (py3.11+)

        pyproject = Path(__file__).resolve().parent.parent / "pyproject.toml"
        with pyproject.open("rb") as fh:
            return tomllib.load(fh)["project"]["version"]
    except Exception:
        return "0.0.0"


VERSION = _read_version()

app = FastAPI(title="Hoard", version=VERSION)


@app.exception_handler(PermissionError)
async def permission_error_handler(request: Request, exc: PermissionError):
    """A path the server is not allowed to access answers 403, not 500.

    Every ``exists()`` / ``is_dir()`` / ``is_file()`` on a user-supplied path can
    raise EACCES when a parent folder is not traversable by the container's user
    (see ``_is_dir``). Routes that must degrade gracefully (settings, quick folders,
    home roots, listings) guard their own probes; for every other route the request
    simply cannot be served, and 403 says why. The path is logged once.
    """
    _warn_unreadable(Path(exc.filename) if exc.filename else Path(request.url.path), exc)
    return JSONResponse({"detail": "Access denied"}, status_code=403)


class BookmarkletCORSMiddleware:
    """CORS for the two bookmarklet routes, and for nothing else.

    The UI is served by this same process, so it never needs CORS. The bookmarklet
    does: it runs on a third-party page and must read the answer of
    DOWNLOAD_TOKEN_PATHS. Opening every route to every origin instead would let any
    web page the user visits read and drive the whole API — browse the server,
    switch the media root, read files back — whenever authentication is off.
    """

    def __init__(self, app):
        self.app = app
        self.cors = CORSMiddleware(
            app, allow_origins=["*"], allow_methods=["POST"], allow_headers=["Content-Type"]
        )

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and scope["path"] in DOWNLOAD_TOKEN_PATHS:
            await self.cors(scope, receive, send)
        else:
            await self.app(scope, receive, send)


app.add_middleware(BookmarkletCORSMiddleware)

# Security headers applied to every response. The CSP keeps the single-file
# inline CSS/JS frontend working ('unsafe-inline'), allows the Google Fonts
# import used by the UI, and permits blob:/data: sources needed by the media
# and PDF.js viewers.
_CSP = (
    "default-src 'self'; "
    "script-src 'self' 'unsafe-inline'; "
    "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
    "font-src 'self' https://fonts.gstatic.com; "
    "img-src 'self' data: blob:; "
    "media-src 'self' blob:; "
    "worker-src 'self' blob:; "
    "connect-src 'self'; "
    "frame-ancestors 'none'"
)
SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Content-Security-Policy": _CSP,
}


@app.middleware("http")
async def add_security_headers(request: Request, call_next):
    response = await call_next(request)
    for key, value in SECURITY_HEADERS.items():
        response.headers.setdefault(key, value)
    return response


# Withholding CORS stops a third-party page from READING the API, not from sending to
# it: a POST without a body (/api/restart, retrying or cancelling a download,
# regenerating the bookmarklet token) needs no preflight. Without authentication nothing
# else tells such a request from the UI's own — the session cookie is SameSite=Lax only
# once auth is on. Browsers say where a
# request comes from in Sec-Fetch-Site; anything but the UI's own origin is refused for
# the methods that change state. Clients that send no Sec-Fetch-* (curl, a native
# client) are not browsers and are let through. The bookmarklet routes are the one
# legitimate cross-site caller.
_STATE_CHANGING_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})


@app.middleware("http")
async def reject_cross_site_writes(request: Request, call_next):
    if (
        request.method in _STATE_CHANGING_METHODS
        and request.url.path not in DOWNLOAD_TOKEN_PATHS
        and request.headers.get("sec-fetch-site") in ("cross-site", "same-site")
    ):
        return JSONResponse({"detail": "Cross-site request refused"}, status_code=403)
    return await call_next(request)


# Optional HTTP Basic auth, opt-in via env vars. Disabled unless BOTH HOARD_AUTH_USER
# and HOARD_AUTH_PASS are set — suitable for exposing Hoard behind a reverse proxy
# or direct HTTPS without building a full account system. When disabled, behavior
# is unchanged.
HOARD_AUTH_USER = os.environ.get("HOARD_AUTH_USER", "")
HOARD_AUTH_PASS = os.environ.get("HOARD_AUTH_PASS", "")
_AUTH_ENABLED = bool(HOARD_AUTH_USER and HOARD_AUTH_PASS)


def _check_basic_auth(header: str) -> bool:
    if not header.startswith("Basic "):
        return False
    try:
        user, _, pwd = base64.b64decode(header[6:]).decode("utf-8").partition(":")
    except (ValueError, UnicodeDecodeError):
        return False
    # Constant-time comparison on both fields (always evaluate both).
    user_ok = hmac.compare_digest(user, HOARD_AUTH_USER)
    pass_ok = hmac.compare_digest(pwd, HOARD_AUTH_PASS)
    return user_ok and pass_ok


# The container's HEALTHCHECK has no credentials to offer, so it needs one
# route it can always reach. Exact match only: a prefix test would let
# "/healthz-something" slip past the guard.
HEALTH_PATH = "/healthz"

# Routes the bookmarklet calls from a third-party page. They are cross-origin, so
# the browser never attaches Basic credentials to them and sends a CORS preflight
# first. This middleware runs OUTSIDE CORSMiddleware, so a 401 raised here carries
# no CORS headers at all — the browser then discards it and the caller only ever
# sees an opaque "Failed to fetch", which is how the bookmarklet came to report a
# CSP problem for what is really an authentication failure. These two routes are
# therefore let through here and authenticate themselves (see _require_download_auth),
# which lets their 401 travel back through CORSMiddleware and be readable.
DOWNLOAD_TOKEN_PATHS = frozenset({"/api/download", "/api/download/status"})


# The login screen posts here, so it cannot itself require credentials.
LOGIN_PATH = "/api/login"
LOGOUT_PATH = "/api/logout"

# The app shell, served without credentials so the login screen can exist at all.
# Withholding WWW-Authenticate from browsers (below) removes the native dialog; if
# the page were also behind the guard, an unauthenticated browser would get a blank
# 401 with no way in whatsoever.
#
# What this exposes is the shell and nothing else: every /api/* route stays guarded,
# so no file, setting or listing is reachable. It exposes the app's structure, which
# is already public — davidp57/hoard is a public repository and frontend/index.html
# can be read there.
SHELL_PATHS = frozenset(
    {"/", "/index.html", "/service-worker.js", "/manifest.webmanifest", "/favicon.svg"}
)

# ── Signed session cookie (BL-123) ────────────────────────────────────────────
# Basic auth protects correctly but has to be retyped in every new browser window,
# through the browser's own native dialog — which is barely steerable with a
# gamepad on the Deck and the Frame. A signed cookie removes the retyping without
# removing Basic, which curl, a future native client and any external reader still
# need.
#
# Signed, NOT encrypted: the payload says who and until when, and neither is a
# secret. What matters is that it cannot be forged, which the HMAC gives.
#
# SameSite=Lax is not optional here. Basic credentials are never sent by a browser
# on a cross-site request, so a third-party page could not trigger anything; a
# cookie would be sent, and this API exposes DELETE /api/files and
# POST /api/files/move. Lax is what keeps that door shut.
SESSION_COOKIE = "hoard_session"
SESSION_MAX_AGE = 30 * 24 * 3600  # 30 days
SESSION_SECRET_SETTING = "session_secret"

# The backend sits behind the Synology reverse proxy and is spoken to in plain HTTP,
# so it cannot detect that the client is on HTTPS — hence a setting rather than
# request introspection. Default on: getting this wrong in the safe direction costs
# a cookie that is not sent over plain HTTP, the other way it leaks the session.
HOARD_COOKIE_SECURE = os.environ.get("HOARD_COOKIE_SECURE", "1") not in ("0", "false", "False")

# An explicit key makes session revocation possible: change it and every cookie
# stops verifying. Without one, a key is minted on first use and kept in `settings`
# so a fresh install just works.
HOARD_SECRET_KEY = os.environ.get("HOARD_SECRET_KEY", "")


# Cached for the life of the process. Verifying a cookie signs a payload, which
# needs the key, and that happens on EVERY authenticated request — while get_db()
# opens a fresh SQLite connection (and an mkdir) each time it is called. Measured
# on GET /api/files: 4.97 ms with the lookup against 4.05 ms without, 23% slower,
# to re-read a value that cannot change while the process runs. This is the
# default path, on a NAS picked for being low-powered.
_session_secret_cached: str | None = None


def _session_secret() -> str:
    """HMAC key for the session cookie: the env var if set, else a generated one.

    The env var is read on every call rather than cached, so that changing it
    revokes sessions — that is the whole point of having it.
    """
    global _session_secret_cached
    if HOARD_SECRET_KEY:
        return HOARD_SECRET_KEY
    if _session_secret_cached is not None:
        return _session_secret_cached
    with get_db() as conn:
        row = conn.execute(
            "SELECT value FROM settings WHERE key = ?", (SESSION_SECRET_SETTING,)
        ).fetchone()
        if row and row["value"]:
            _session_secret_cached = row["value"]
            return _session_secret_cached
        secret = secrets.token_urlsafe(48)
        _write_setting(conn, SESSION_SECRET_SETTING, secret)
        conn.commit()
    _session_secret_cached = secret
    return secret


def _sign_session(payload: bytes) -> str:
    """Sign with the secret AND the current credentials.

    Binding the credentials into the key is what makes changing the password
    close every session. Without it, the reflex move after a suspected leak —
    change the password — revoked nothing: a stolen cookie stayed valid for its
    full 30 days, and only rotating HOARD_SECRET_KEY (which nobody would think
    to do) would have helped.
    """
    # json.dumps keeps the two fields unambiguous: a separator character
    # appearing inside a username could otherwise make two different pairs
    # derive the same key.
    cred = json.dumps([HOARD_AUTH_USER, HOARD_AUTH_PASS], separators=(",", ":")).encode()
    key = hmac.new(_session_secret().encode("utf-8"), cred, hashlib.sha256).digest()
    digest = hmac.new(key, payload, hashlib.sha256).digest()
    return base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")


def _make_session_cookie(user: str, expires_at: int | None = None) -> str:
    exp = expires_at if expires_at is not None else int(time.time()) + SESSION_MAX_AGE
    payload = json.dumps({"u": user, "exp": exp}, separators=(",", ":")).encode("utf-8")
    encoded = base64.urlsafe_b64encode(payload).decode("ascii").rstrip("=")
    return f"{encoded}.{_sign_session(payload)}"


def _read_session_cookie(raw: str | None) -> dict | None:
    """Return the cookie's payload, or None if it is absent, forged or expired.

    The signature is verified BEFORE the payload is parsed: parsing first would be
    acting on bytes nobody has vouched for yet.
    """
    if not raw or "." not in raw:
        return None
    encoded, _, signature = raw.partition(".")
    try:
        payload = base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4))
    except (ValueError, TypeError):
        return None
    if not hmac.compare_digest(signature, _sign_session(payload)):
        return None
    try:
        data = json.loads(payload)
    except (ValueError, UnicodeDecodeError):
        return None
    if not isinstance(data, dict) or not isinstance(data.get("exp"), int):
        return None
    if data["exp"] <= int(time.time()):
        return None
    return data


def _set_session_cookie(response: Response, user: str) -> None:
    response.set_cookie(
        SESSION_COOKIE,
        _make_session_cookie(user),
        max_age=SESSION_MAX_AGE,
        httponly=True,
        samesite="lax",
        secure=HOARD_COOKIE_SECURE,
        path="/",
    )


def _looks_like_a_browser(request: Request) -> bool:
    """Whether this request came from a browser, in any of its request modes.

    Testing `Accept: text/html` alone was wrong, and only wrong for the case that
    matters. Measured, per client:

        navigation      Accept: text/html,...   Sec-Fetch-Mode: navigate
        fetch()         Accept: */*             Sec-Fetch-Mode: cors
        curl            Accept: */*             (no Sec-Fetch-* at all)

    A page's first act is fetch('/api/settings'), which looks exactly like curl by
    the Accept header — so it got the challenge, and Firefox popped its native
    dialog on a fetch. Chrome suppresses that dialog for fetch/XHR, which is why a
    Chrome-only check missed it entirely.

    Three signals, any one of which is enough. Sec-Fetch-* is the reliable one
    (every request from a modern browser carries it, navigation or not); the other
    two cover a browser old enough not to send it. curl sends none of the three.
    """
    if any(name.startswith("sec-fetch-") for name in request.headers):
        return True
    if "text/html" in request.headers.get("accept", ""):
        return True
    return "Mozilla" in request.headers.get("user-agent", "")


@app.middleware("http")
async def require_basic_auth(request: Request, call_next):
    if request.url.path in (HEALTH_PATH, LOGIN_PATH, LOGOUT_PATH):
        return await call_next(request)
    if request.url.path in SHELL_PATHS:
        return await call_next(request)
    if request.url.path in DOWNLOAD_TOKEN_PATHS:
        return await call_next(request)
    if not _AUTH_ENABLED:
        return await call_next(request)
    # FramePlayerX fetches the video it was told to open with no cookie and no
    # Basic credentials: the signed URL is its whole authorisation (BL-144), and
    # it opens this one route, for the one path it was signed for.
    if request.url.path == FPX_FILE_PATH and _check_fpx_file_signature(request.query_params):
        return await call_next(request)
    # Same for Stash's media (thumbnails, preview, funscript) handed to the headset.
    if _check_stash_media_signature(request.url.path, request.query_params):
        return await call_next(request)

    # Cookie first: it spares a base64 decode on every request, and it is what the
    # browser sends on the overwhelming majority of them.
    session = _read_session_cookie(request.cookies.get(SESSION_COOKIE))
    if session:
        response = await call_next(request)
        # Sliding renewal: past the halfway mark, reissue. Without it "30 days"
        # would mean "30 days after the first login", which brings back exactly the
        # retyping this ticket removes.
        if session["exp"] - int(time.time()) < SESSION_MAX_AGE // 2:
            _set_session_cookie(response, session.get("u", ""))
        return response

    if _check_basic_auth(request.headers.get("authorization", "")):
        return await call_next(request)

    # WWW-Authenticate is withheld from browsers on purpose: while it is sent, the
    # browser opens its own credentials dialog and the in-app login screen never
    # gets a chance to appear.
    #
    # It is kept for everything else, though measurement says no client we use
    # actually needs it: `curl -u` sends Authorization on the FIRST request,
    # without waiting to be challenged — that wait is a Digest behaviour, not a
    # Basic one. (An earlier comment here claimed the opposite and was the stated
    # reason for this branch.) Keeping it costs nothing and leaves a client that
    # does wait for a challenge able to authenticate.
    headers = {} if _looks_like_a_browser(request) else {"WWW-Authenticate": 'Basic realm="Hoard"'}
    return Response(status_code=401, headers=headers)


# ── Bookmarklet download token ────────────────────────────────────────────────
# The bookmarklet posts from whatever third-party page the user is on, so it can
# offer neither Basic credentials (the browser does not attach them cross-origin)
# nor the session cookie (SameSite deliberately withholds it — that is the whole
# point of the attribute). It carries this dedicated token instead, in the request
# BODY, never in the URL: a credential in a URL ends up in the reverse proxy's
# access log and in the browser history.
#
# The token is deliberately narrow: it opens the two download routes and nothing
# else. It travels inside a bookmark, on arbitrary sites, so it must not be able
# to list, move or delete anything.
DOWNLOAD_TOKEN_SETTING = "download_token"


def _get_or_create_download_token() -> str:
    """Return the bookmarklet token, minting one on first use."""
    with get_db() as conn:
        row = conn.execute(
            "SELECT value FROM settings WHERE key = ?", (DOWNLOAD_TOKEN_SETTING,)
        ).fetchone()
        if row and row["value"]:
            return row["value"]
        token = secrets.token_urlsafe(32)
        _write_setting(conn, DOWNLOAD_TOKEN_SETTING, token)
        conn.commit()
    return token


def _regenerate_download_token() -> str:
    """Mint a fresh token, invalidating the previous one."""
    token = secrets.token_urlsafe(32)
    with get_db() as conn:
        _write_setting(conn, DOWNLOAD_TOKEN_SETTING, token)
        conn.commit()
    return token


def _check_download_token(token: str | None) -> bool:
    if not token:
        return False
    return hmac.compare_digest(token, _get_or_create_download_token())


def _require_download_auth(request: Request, token: str | None) -> None:
    """Guard the two routes the blanket auth middleware lets through.

    Accepts any of the three ways a caller can be legitimate here:

    - the **session cookie**, because the Hoard UI calls these same routes
      same-origin and that is how a browser is authenticated since BL-123.
      Accepting it is safe against CSRF: the cookie is SameSite=Lax, so a
      third-party page's POST carries no cookie at all.
    - **Basic**, for curl, a native client or any external reader.
    - the **bookmarklet token**, the only one of the three a third-party page
      can present.

    Raises 401 otherwise — and because these routes sit inside CORSMiddleware,
    that 401 reaches the bookmarklet with CORS headers, so it can show it.
    """
    if not _AUTH_ENABLED:
        return
    if _read_session_cookie(request.cookies.get(SESSION_COOKIE)):
        return
    if _check_basic_auth(request.headers.get("authorization", "")):
        return
    if _check_download_token(token):
        return
    raise HTTPException(status_code=401, detail="Invalid or missing download token")


@app.get(HEALTH_PATH)
def healthz():
    """Liveness probe, reachable without credentials.

    Deliberately says nothing an unauthenticated caller could use: no version,
    no paths, no counts — just whether the two things the app cannot work
    without are there. It still checks them rather than returning a constant,
    because the previous probe hit `/api/files` and did catch a broken
    database or a vanished media mount.
    """
    try:
        with get_db() as conn:
            conn.execute("SELECT 1").fetchone()
    except sqlite3.Error:
        return JSONResponse({"status": "error"}, status_code=503)
    if not _is_dir(get_media_root()):
        return JSONResponse({"status": "error"}, status_code=503)
    return {"status": "ok"}


# ── DB ────────────────────────────────────────────────────────────────────────
@contextmanager
def get_db():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
    finally:
        conn.close()


def init_db():
    with get_db() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS progress (
                path TEXT PRIMARY KEY,
                position REAL DEFAULT 0,
                duration REAL DEFAULT 0,
                cut_in REAL DEFAULT NULL,
                cut_out REAL DEFAULT NULL,
                watched INTEGER DEFAULT 0,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        # Migration: add cut_in/cut_out if upgrading from older schema
        for col in ("cut_in", "cut_out"):
            try:
                conn.execute(f"ALTER TABLE progress ADD COLUMN {col} REAL DEFAULT NULL")
            except Exception:
                pass
        # Migration (BL-003): explicit watched flag. "Watched" is a state, not a
        # position — a file that was never opened has no duration to express it with.
        try:
            conn.execute("ALTER TABLE progress ADD COLUMN watched INTEGER DEFAULT 0")
        except Exception:
            pass
        conn.execute("""
            CREATE TABLE IF NOT EXISTS quick_folders (
                path TEXT PRIMARY KEY,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            )
        """)
        # BL-121: the VR mode a file was last watched in. Kept server-side and
        # not in localStorage, because the whole point is that the choice made
        # on the laptop still holds on the Deck.
        conn.execute("""
            CREATE TABLE IF NOT EXISTS vr_modes (
                path TEXT PRIMARY KEY,
                mode TEXT NOT NULL,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        # Migration (BL-129): per-file convergence rides on the same row as the
        # mode. Same key, same lifecycle, same rename/move/delete rules — a table
        # of its own would duplicate all three for one number.
        try:
            conn.execute("ALTER TABLE vr_modes ADD COLUMN convergence REAL")
        except Exception:
            pass
        conn.execute("""
            CREATE TABLE IF NOT EXISTS initial_sweep_folders (
                path TEXT PRIMARY KEY,
                seconds INTEGER NOT NULL,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS home_roots (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                path TEXT NOT NULL UNIQUE,
                is_default INTEGER DEFAULT 0,
                sort_order INTEGER DEFAULT 0,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        # Migration: add is_default column if it doesn't exist yet
        existing = [r["name"] for r in conn.execute("PRAGMA table_info(home_roots)").fetchall()]
        if "is_default" not in existing:
            conn.execute("ALTER TABLE home_roots ADD COLUMN is_default INTEGER DEFAULT 0")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS file_tags (
                path TEXT NOT NULL,
                tag  TEXT NOT NULL,
                PRIMARY KEY (path, tag)
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS segments (
                id      INTEGER PRIMARY KEY AUTOINCREMENT,
                path    TEXT NOT NULL,
                seg_in  REAL NOT NULL,
                seg_out REAL NOT NULL
            )
        """)
        conn.execute("CREATE INDEX IF NOT EXISTS idx_segments_path ON segments(path)")
        # Durable mirror of download jobs: _jobs is the hot store, this table is
        # the history that survives the job TTL and container restarts.
        conn.execute("""
            CREATE TABLE IF NOT EXISTS downloads (
                id          TEXT PRIMARY KEY,
                url         TEXT NOT NULL,
                title       TEXT,
                output_name TEXT,
                output_path TEXT,
                status      TEXT NOT NULL,
                error       TEXT,
                created_at  TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                finished_at TIMESTAMP,
                referer     TEXT,
                candidates  TEXT
            )
        """)
        # Migration: retrying a download needs the Referer the bookmarklet sent.
        # Without it a re-run of a direct CDN URL is rejected on origin checks.
        dl_cols = [r["name"] for r in conn.execute("PRAGMA table_info(downloads)").fetchall()]
        if "referer" not in dl_cols:
            conn.execute("ALTER TABLE downloads ADD COLUMN referer TEXT")
        # Migration: and the stream manifests it saw (JSON list), the second
        # chance when yt-dlp cannot use the page URL.
        if "candidates" not in dl_cols:
            conn.execute("ALTER TABLE downloads ADD COLUMN candidates TEXT")
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_downloads_created ON downloads(created_at DESC)"
        )
        # Covering index for the progress-map scan in /api/files & /api/search
        # (SELECT path, position, duration ... WHERE duration > 0). progress.path
        # is already the PRIMARY KEY, so per-path lookups are indexed; this index
        # lets the whole-table map query run as an index-only range scan, skipping
        # duration<=0 rows and avoiding row reads on large libraries.
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_progress_active ON progress(duration, position, path)"
        )
        # One-shot migration (BL-125). 'vr_sbs_layout' gained an 'auto' default,
        # which only applies when no explicit choice is stored. The settings form
        # posts every field at once, so saving any unrelated setting wrote 'half'
        # — the old default — into the table, and that row would now read as a
        # deliberate choice and permanently suppress the guess. The setting was
        # introduced by BL-122 earlier the same day, so no stored 'half' can be
        # one. It runs once and leaves a marker: init_db() runs on every start,
        # and without the marker this would eat a deliberate 'half' at each
        # restart — which is the very thing the setting exists to let you pick.
        # Remove this block, and the marker row, once every instance has started.
        if not conn.execute(
            "SELECT 1 FROM settings WHERE key = 'vr_sbs_layout_reset_done'"
        ).fetchone():
            conn.execute("DELETE FROM settings WHERE key = 'vr_sbs_layout' AND value = 'half'")
            conn.execute(
                "INSERT INTO settings (key, value) VALUES ('vr_sbs_layout_reset_done', '1')"
            )
        # Same shape, same reason, for the field of view. 90° was the shipped
        # default and the form posts every field at once, so a stored 90 is
        # almost certainly that default written back rather than a choice — and
        # left there it would keep hiding the new one. Unlike BL-125's 'half' a
        # deliberate 90 is not impossible, only implausible: no XR glasses
        # present 90° to an eye, and anyone who wants it types it again after
        # this has run once.
        if not conn.execute(
            "SELECT 1 FROM settings WHERE key = 'vr_fov_default_45_done'"
        ).fetchone():
            conn.execute("DELETE FROM settings WHERE key = 'vr_fov' AND value = '90'")
            conn.execute("INSERT INTO settings (key, value) VALUES ('vr_fov_default_45_done', '1')")
        conn.commit()


# Download states that never change again once reached. 'interrupted' only ever
# comes from mark_interrupted_downloads() — a job can't reach it while running.
_TERMINAL_DOWNLOAD_STATES = ("done", "error", "cancelled", "interrupted")


def mark_interrupted_downloads():
    """Requalify downloads left mid-flight by a shutdown.

    Any row still in a non-terminal state at startup belonged to a job the
    process never finished — the container restarted underneath it. Without
    this, the history would show downloads stuck 'running' forever.
    """
    with get_db() as conn:
        # Spelled out rather than built from _TERMINAL_DOWNLOAD_STATES so no SQL
        # string is assembled at runtime. NOT IN (rather than listing the
        # non-terminal states) keeps this safe by default: an unknown status is
        # treated as unfinished. test_unknown_status_is_treated_as_unfinished
        # locks that in, and guards against the tuple drifting from this list.
        cur = conn.execute(
            "UPDATE downloads SET status='interrupted', finished_at=CURRENT_TIMESTAMP "
            "WHERE status NOT IN ('done', 'error', 'cancelled', 'interrupted')"
        )
        conn.commit()
    if cur.rowcount:
        logger.info("marked %d interrupted download(s) at startup", cur.rowcount)


def _purge_download_history() -> None:
    """Drop history rows older than the configured retention (0 = keep forever)."""
    try:
        with get_db() as conn:
            row = conn.execute(
                "SELECT value FROM settings WHERE key='download_history_days'"
            ).fetchone()
            days = int(row["value"]) if row and str(row["value"]).strip() else 0
            if days <= 0:
                return
            conn.execute(
                "DELETE FROM downloads WHERE created_at < datetime('now', ?)",
                (f"-{days} days",),
            )
            conn.commit()
    except (sqlite3.Error, ValueError) as exc:
        logger.warning("could not purge download history: %s", exc)


def reload_media_root():
    """Override MEDIA_ROOT from DB settings if set."""
    with get_db() as conn:
        row = conn.execute("SELECT value FROM settings WHERE key='media_root'").fetchone()
    if row:
        candidate = Path(row["value"])
        if _is_dir(candidate):
            set_media_root(candidate)


init_db()
mark_interrupted_downloads()
_purge_download_history()  # retention must apply even if no download is ever started
reload_media_root()
print(f"Hoard v{VERSION} — media: {MEDIA_ROOT}")

# A security control that switches itself off in silence is one nobody can
# notice. Hoard shipped with auth off by default and said nothing about it, so
# an instance published to the internet looked exactly like a healthy one from
# the logs. Say it loudly, every start, until credentials are set.
if _AUTH_ENABLED:
    print(f"Auth: HTTP Basic enabled for user {HOARD_AUTH_USER!r}")
else:
    print(
        "Auth: DISABLED — every endpoint is open, including file deletion "
        "and moves. Fine on a private LAN; if this instance is reachable "
        "from the internet, set HOARD_AUTH_USER and HOARD_AUTH_PASS."
    )
    logger.warning(
        "HTTP Basic auth is disabled (HOARD_AUTH_USER/HOARD_AUTH_PASS unset); "
        "all endpoints are unauthenticated"
    )


# ── Models ────────────────────────────────────────────────────────────────────
class ProgressUpdate(BaseModel):
    position: float
    duration: float
    cut_in: float | None = None
    cut_out: float | None = None
    # Sent on pause and close: the position is final for now, so it is copied to
    # Stash at once rather than at the next 30 s window (FEAT-STASH).
    final: bool = False


class WatchedUpdate(BaseModel):
    watched: bool


class MoveRequest(BaseModel):
    destination: str  # relative path from MEDIA_ROOT
    overwrite: bool = False  # replace a same-named file at the destination
    # BL-153 "Garder pour éditer": into the Stash folder, tagged Identify + Edit.
    stash_edit: bool = False


class QuickFolderRequest(BaseModel):
    path: str  # relative path from MEDIA_ROOT


class InitialSweepFolderRequest(BaseModel):
    path: str  # relative folder path from MEDIA_ROOT (empty string = root)
    seconds: int = Field(ge=0, le=7200)


class MkdirRequest(BaseModel):
    name: str  # folder name only (no slashes)


class RenameRequest(BaseModel):
    new_name: str  # new base name only (no slashes)


class HomeRootRequest(BaseModel):
    name: str  # display name
    path: str  # relative path from MEDIA_ROOT


class CutRequest(BaseModel):
    start: float  # seconds
    end: float  # seconds
    destination: str  # relative path from MEDIA_ROOT


class SegmentCreate(BaseModel):
    seg_in: float
    seg_out: float


class ExportSegmentsRequest(BaseModel):
    mode: str = "merged"  # "individual" | "merged"
    destination: str  # relative path from MEDIA_ROOT
    keep_original: bool = False


class DownloadRequest(BaseModel):
    url: str  # URL to download
    cookies: str | None = None  # document.cookie string from the bookmarklet
    referer: str | None = None  # page URL (when url is a direct video source)
    title: str | None = None  # user-supplied filename hint (from bookmarklet page title)
    token: str | None = None  # bookmarklet token; unused when the caller is the Hoard UI
    # Stream manifests (.m3u8 / .mpd) the bookmarklet saw an MSE player load, most
    # recent first; tried when yt-dlp cannot use the page URL (see _run_download).
    candidates: list[str] | None = Field(default=None, max_length=50)


class DownloadStatusRequest(BaseModel):
    """Progress lookup for the bookmarklet, POSTed so the token stays out of the URL."""

    job_id: str
    token: str | None = None


# ── Job store (in-memory) ─────────────────────────────────────────────────────
_jobs: dict[str, dict] = {}

# Sequential download queue: one download runs at a time
_download_task_queue: _queue_module.Queue = _queue_module.Queue()


def _job_for_api(job: dict) -> dict:
    """Return a JSON-serialisable view of a job (strips private _ keys)."""
    return {k: v for k, v in job.items() if not k.startswith("_")}


# Terminal job states and the TTL after which they are purged from _jobs to
# avoid unbounded memory growth on a long-running server.
_TERMINAL_JOB_STATES = ("done", "error", "cancelled")
JOB_TTL_SECONDS = int(os.environ.get("JOB_TTL_SECONDS", "3600"))

# Seconds of silence on a download socket before yt-dlp gives up.
DOWNLOAD_SOCKET_TIMEOUT = int(os.environ.get("DOWNLOAD_SOCKET_TIMEOUT", "30"))


def _purge_old_jobs() -> None:
    """Drop terminal jobs whose TTL has elapsed.

    The TTL clock starts when a job is *first observed* in a terminal state.
    Since clients poll the job list frequently this is effectively completion
    time, and it avoids stamping every status transition across the workers.
    Active (non-terminal) jobs are never purged.
    """
    now = time.monotonic()
    for job_id in list(_jobs.keys()):
        job = _jobs.get(job_id)
        if not job or job.get("status") not in _TERMINAL_JOB_STATES:
            continue
        finished = job.get("_finished_at")
        if finished is None:
            job["_finished_at"] = now
        elif now - finished > JOB_TTL_SECONDS:
            del _jobs[job_id]


def _download_output_rel(job: dict) -> str | None:
    """Relative path of a finished download, or None if not resolvable yet."""
    name = job.get("output_name")
    output_dir = (job.get("_params") or {}).get("output_dir")
    if not name or not output_dir:
        return None
    try:
        return to_rel(Path(output_dir) / name)
    except ValueError:
        # Destination outside MEDIA_ROOT (shouldn't happen — safe_path guards it)
        return None


def _persist_download(job: dict) -> None:
    """Mirror a download job into the `downloads` history table.

    Called on every meaningful transition. Failure to persist must never break
    a download, so DB errors are swallowed with a warning.
    """
    if job.get("type") != "download":
        return
    params = job.get("_params") or {}
    finished = job.get("status") in _TERMINAL_DOWNLOAD_STATES
    try:
        with get_db() as conn:
            conn.execute(
                """
                INSERT INTO downloads (id, url, title, output_name, output_path,
                                       status, error, finished_at, referer, candidates)
                VALUES (?, ?, ?, ?, ?, ?, ?, CASE WHEN ? THEN CURRENT_TIMESTAMP END, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    output_name = excluded.output_name,
                    output_path = excluded.output_path,
                    status      = excluded.status,
                    error       = excluded.error,
                    finished_at = COALESCE(downloads.finished_at, excluded.finished_at)
                """,
                (
                    job["id"],
                    job.get("url", ""),
                    params.get("title"),
                    job.get("output_name") or None,
                    _download_output_rel(job),
                    job.get("status", ""),
                    job.get("error"),
                    1 if finished else 0,
                    params.get("referer"),
                    json.dumps(params["candidates"]) if params.get("candidates") else None,
                ),
            )
            conn.commit()
    except sqlite3.Error as exc:
        logger.warning("could not persist download %s: %s", job.get("id"), exc)


def _fmt_hms(s: float) -> str:
    s = int(s)
    h, m, sec = s // 3600, (s % 3600) // 60, s % 60
    return f"{h:02d}h{m:02d}m{sec:02d}s"


def _run_cut(
    job_id: str, source: Path, output: Path, start: float, end: float, dest_dir: Path
) -> None:
    job = _jobs[job_id]
    job["status"] = "running"
    duration = end - start
    cmd = [
        FFMPEG_BIN,
        "-y",
        "-ss",
        str(start),
        "-i",
        str(source),
        "-t",
        str(duration),
        "-c",
        "copy",
        "-avoid_negative_ts",
        "make_zero",
        str(output),
    ]
    try:
        proc = subprocess.Popen(
            cmd,
            stderr=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            universal_newlines=True,
            errors="replace",
        )
        for line in proc.stderr:  # type: ignore[union-attr]
            m = re.search(r"time=(\d+):(\d+):(\d+\.?\d*)", line)
            if m:
                elapsed = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
                job["progress"] = min(99, int(elapsed / duration * 100)) if duration > 0 else 99
        proc.wait()
        if proc.returncode != 0:
            job["status"] = "error"
            job["error"] = f"FFmpeg exited with code {proc.returncode}"
            return
        # Move source to destination
        dest_source = dest_dir / source.name
        moved_source = None
        if dest_source.exists() and dest_source.resolve() != source.resolve():
            # Never clobber a same-named file as a side effect of an export: report it
            # and leave the source where it is.
            job["move_error"] = "Destination already exists"
        elif dest_source.resolve() != source.resolve():
            try:
                shutil.move(str(source), str(dest_source))
                old_rel = to_rel(source)
                new_rel = to_rel(dest_source)
                with get_db() as conn:
                    _purge_paths(conn, new_rel)  # orphaned rows would break the unique path
                    _migrate_renamed_paths(conn, old_rel, new_rel)
                    conn.commit()
                moved_source = (old_rel, dest_source)
            except Exception as e:
                job["move_error"] = str(e)
        _stash_after_export([output], moved_source)
        job["status"] = "done"
        job["progress"] = 100
    except FileNotFoundError:
        job["status"] = "error"
        job["error"] = "FFmpeg introuvable — installez-le (winget install ffmpeg)"
    except Exception as e:
        job["status"] = "error"
        job["error"] = str(e)


def _run_export_segments(
    job_id: str,
    source: Path,
    segments: list[dict],
    mode: str,
    dest_dir: Path,
    keep_original: bool,
    original_dir: Path | None = None,
) -> None:
    """`original_dir` is where the original goes when it is not kept in place:
    dest_dir without Stash, the edited folder with Stash (BL-153)."""
    job = _jobs[job_id]
    job["status"] = "running"
    outputs: list[Path] = []
    try:
        if mode == "individual":
            for i, seg in enumerate(segments, start=1):
                out_name = f"{source.stem} [seg{i}]{source.suffix}"
                output = dest_dir / out_name
                outputs.append(output)
                duration = seg["seg_out"] - seg["seg_in"]
                cmd = [
                    FFMPEG_BIN,
                    "-y",
                    "-ss",
                    str(seg["seg_in"]),
                    "-i",
                    str(source),
                    "-t",
                    str(duration),
                    "-c",
                    "copy",
                    "-avoid_negative_ts",
                    "make_zero",
                    str(output),
                ]
                proc = subprocess.Popen(
                    cmd,
                    stderr=subprocess.PIPE,
                    stdout=subprocess.DEVNULL,
                    universal_newlines=True,
                    errors="replace",
                )
                for line in proc.stderr:  # type: ignore[union-attr]
                    m = re.search(r"time=(\d+):(\d+):(\d+\.?\d*)", line)
                    if m:
                        elapsed = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
                        seg_pct = min(99, int(elapsed / duration * 100)) if duration > 0 else 99
                        job["progress"] = int(((i - 1) + seg_pct / 100) / len(segments) * 100)
                proc.wait()
                if proc.returncode != 0:
                    job["status"] = "error"
                    job["error"] = f"FFmpeg exited with code {proc.returncode} on segment {i}"
                    return
        else:
            # Merged mode: FFmpeg concat demuxer (lossless, same codec assumed)
            n = len(segments)
            out_name = f"{source.stem} [{n} segment{'s' if n > 1 else ''}]{source.suffix}"
            output = dest_dir / out_name
            outputs.append(output)
            total_duration = sum(s["seg_out"] - s["seg_in"] for s in segments)
            # The concat list is read line by line, so a line break in the path would
            # end the `file` directive and start one of the file name's own choosing.
            # No quoting can carry it: refuse. Inside single quotes the demuxer takes
            # everything literally, backslash included, so a quote is written '\''.
            if any(c in str(source) for c in "\r\n"):
                job["status"] = "error"
                job["error"] = "The file name contains a line break; merged export is impossible"
                return
            escaped_source = str(source).replace("'", "'\\''")
            with tempfile.NamedTemporaryFile(
                mode="w", suffix=".txt", delete=False, encoding="utf-8"
            ) as f:
                for seg in segments:
                    f.write(f"file '{escaped_source}'\n")
                    f.write(f"inpoint {seg['seg_in']}\n")
                    f.write(f"outpoint {seg['seg_out']}\n")
                filelist_path = f.name
            try:
                cmd = [
                    FFMPEG_BIN,
                    "-y",
                    "-f",
                    "concat",
                    "-safe",
                    "0",
                    "-i",
                    filelist_path,
                    "-c",
                    "copy",
                    str(output),
                ]
                proc = subprocess.Popen(
                    cmd,
                    stderr=subprocess.PIPE,
                    stdout=subprocess.DEVNULL,
                    universal_newlines=True,
                    errors="replace",
                )
                for line in proc.stderr:  # type: ignore[union-attr]
                    m = re.search(r"time=(\d+):(\d+):(\d+\.?\d*)", line)
                    if m:
                        elapsed = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
                        job["progress"] = (
                            min(99, int(elapsed / total_duration * 100))
                            if total_duration > 0
                            else 99
                        )
                proc.wait()
            finally:
                Path(filelist_path).unlink(missing_ok=True)
            if proc.returncode != 0:
                job["status"] = "error"
                job["error"] = f"FFmpeg concat exited with code {proc.returncode}"
                return

        # Post-export: move the original away (unless keep_original or same dir)
        rel_path = source_rel = to_rel(source)
        moved_source = None
        target_dir = original_dir or dest_dir
        if not keep_original and target_dir.resolve() != source.parent.resolve():
            dest_source = target_dir / source.name
            if dest_source.exists():
                # Never clobber a same-named file as a side effect of an export.
                job["move_error"] = (
                    f"« {source.name} » existe déjà dans {to_rel(target_dir) or '/'} :"
                    " l'original n'a pas bougé"
                )
            else:
                try:
                    target_dir.mkdir(parents=True, exist_ok=True)
                    shutil.move(str(source), str(dest_source))
                    new_rel = to_rel(dest_source)
                    with get_db() as conn:
                        _purge_paths(conn, new_rel)  # orphaned rows would break the unique path
                        _migrate_renamed_paths(conn, rel_path, new_rel)
                        conn.commit()
                    moved_source = (rel_path, dest_source)
                    rel_path = new_rel
                except Exception as e:
                    job["move_error"] = str(e)

        # Clear segments for this file after successful export
        with get_db() as conn:
            conn.execute("DELETE FROM segments WHERE path = ?", (rel_path,))
            conn.commit()
        _stash_after_export(outputs, moved_source, source_rel)

        job["status"] = "done"
        job["progress"] = 100
    except FileNotFoundError:
        job["status"] = "error"
        job["error"] = "FFmpeg introuvable — installez-le (winget install ffmpeg)"
    except Exception as e:
        job["status"] = "error"
        job["error"] = str(e)


def move_target(source: Path, destination: Path) -> Path:
    """Where `source` actually lands: inside `destination` when it is an existing
    folder, at `destination` itself otherwise. Both callers of the move must agree
    on this, or the endpoint would check a path the job does not use."""
    return (destination / source.name) if destination.is_dir() else destination


def _move_with_retry(source: Path, final_dest: Path, attempts: int = 5, delay: float = 0.6) -> None:
    """Move a file, retrying while it is still locked — a player can hold a handle
    for a moment after playback stops. Re-raises once it never frees up."""
    for attempt in range(attempts):
        try:
            shutil.move(str(source), str(final_dest))
            return
        except PermissionError:
            if attempt == attempts - 1:
                raise
            time.sleep(delay)


def _run_move(
    job_id: str,
    source: Path,
    destination: Path,
    overwrite: bool = False,
    stash_plan: str = "none",
    old_videos: list[str] | None = None,
    stash_edit: bool = False,
) -> None:
    job = _jobs[job_id]
    job["status"] = "running"
    try:
        final_dest = move_target(source, destination)
        if stash_plan == "within" and source.is_file() and is_video(source):
            if _run_stash_move(job, source, final_dest):
                if stash_edit:
                    cfg = _stash_config()
                    if cfg is not None:
                        _stash_submit(
                            _stash_tag_videos,
                            [to_rel(final_dest)],
                            [cfg["tag_identify"], cfg["tag_edit"]],
                        )
                return
        # Replacing is only ever a file-for-file swap: moving a folder onto an existing
        # one would nest it inside instead of replacing it, which is not what "overwrite"
        # means to the user.
        replaceable = overwrite and source.is_file() and final_dest.is_file()
        # Defence in depth: the endpoint already refused a taken destination, but the
        # job runs later and something may have appeared since. Never overwrite in
        # silence — on Linux shutil.move() clobbers the destination without a word.
        if final_dest.exists() and not replaceable:
            job["status"] = "error"
            job["error"] = "Destination already exists"
            return
        final_dest.parent.mkdir(parents=True, exist_ok=True)
        old_rel = to_rel(source)
        new_rel = to_rel(final_dest)
        # DB-first atomicity: stage the metadata move, perform the filesystem move,
        # and only commit if it succeeds. Roll back on failure so progress/segments
        # rows never point at a path the file was not actually moved to.
        with get_db() as conn:
            # The destination path must be free in the DB before the source takes it:
            # progress.path is a PRIMARY KEY and file_tags is keyed on (path, tag).
            # Rows can sit there because the occupant is being replaced on purpose, or
            # because it was removed outside Hoard and left its metadata orphaned.
            _purge_paths(conn, new_rel)
            _migrate_renamed_paths(conn, old_rel, new_rel)
            # Move the replaced file aside rather than deleting it: if the move then
            # fails we put it back, so a failed overwrite costs nothing.
            replaced = None
            if replaceable:
                replaced = final_dest.with_name(
                    f".{final_dest.name}.hoard-replaced-{uuid.uuid4().hex[:8]}"
                )
                final_dest.rename(replaced)
            try:
                _move_with_retry(source, final_dest)
            except Exception as e:
                conn.rollback()
                if replaced is not None:
                    try:
                        # os.replace, not rename: a cross-device move can die halfway
                        # and leave a truncated file the victim has to win over.
                        os.replace(replaced, final_dest)
                    except OSError:
                        # Nothing left to do but say where it went — losing the
                        # original error here would hide why the move failed.
                        logger.exception("could not restore %s", final_dest)
                job["status"] = "error"
                locked = isinstance(e, PermissionError)
                job["error"] = "File is locked by another process" if locked else str(e)
                return
            conn.commit()
            if replaced is not None:
                # The move is committed: a leftover aside copy is untidy, never a failure.
                try:
                    replaced.unlink(missing_ok=True)
                except OSError:
                    logger.warning("could not remove the replaced copy %s", replaced)
        # Stash hears about it afterwards, in the background: the move is done and
        # David's gesture does not wait for Stash (FEAT-STASH).
        _stash_after_move(stash_plan, old_rel, final_dest, old_videos or [], stash_edit)
        job["status"] = "done"
        job["progress"] = 100
    except Exception as e:
        # A job thread that dies on an unhandled error leaves the UI waiting on a
        # "running" job for ever. Every exit reports a status.
        logger.exception("move job failed: %s", job_id)
        job["status"] = "error"
        job["error"] = str(e)


def _run_stash_move(job: dict, source: Path, final_dest: Path) -> bool:
    """Move a video within the Stash folder through Stash (BL-150), then carry its
    metadata rows. Returns False when Stash does not know the file yet: the caller
    then moves it on disk like any other, and it is declared afterwards."""
    cfg = _stash_config()
    if cfg is None:
        return False
    old_rel = to_rel(source)
    try:
        if not _stash_move_file(cfg, source, final_dest):
            return False
    except StashError as exc:
        _stash_warn(cfg, f"moving {old_rel}", exc)
        job["status"] = "error"
        job["error"] = f"Stash : {exc}"
        return True
    new_rel = to_rel(final_dest)
    with get_db() as conn:
        _purge_paths(conn, new_rel)
        _migrate_renamed_paths(conn, old_rel, new_rel)
        conn.commit()
    logger.info("stash: %s moved to %s through Stash", old_rel, new_rel)
    job["status"] = "done"
    job["progress"] = 100
    return True


# ── Download helpers ──────────────────────────────────────────────────────────


def _cookies_to_netscape(cookie_str: str, domain: str) -> str:
    """Convert a document.cookie string into Netscape cookies.txt format.

    The resulting text can be passed directly to yt-dlp as a cookies file.
    HttpOnly and Secure attributes are unknown client-side, so we use safe
    defaults (non-secure, session-only).

    The Netscape format requires the include_subdomains field to be TRUE only
    when the domain starts with a dot.  We always add the leading dot so that
    cookies are sent to all sub-domains of the host (better download success).
    """
    lines = ["# Netscape HTTP Cookie File"]
    # Domain must start with '.' for include_subdomains=TRUE to be valid
    cookie_domain = domain if domain.startswith(".") else f".{domain}"
    for pair in cookie_str.split(";"):
        pair = pair.strip()
        if "=" not in pair:
            continue
        name, _, value = pair.partition("=")
        name = name.strip()
        # Remove characters that would break the tab-delimited format
        value = value.strip().replace("\t", "").replace("\n", "").replace("\r", "")
        if not name:
            continue
        # domain  include_subdomain  path  secure  expiry  name  value
        lines.append(f"{cookie_domain}\tTRUE\t/\tFALSE\t0\t{name}\t{value}")
    return "\n".join(lines) + "\n"


def _sanitize_filename(name: str) -> str:
    """Strip characters that are invalid in filenames on Windows and Linux."""
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", name)
    name = name.strip(". ")
    return name[:180] or "video"


def _stem_is_taken(output_dir: Path, stem: str) -> bool:
    """Whether any file named `stem.<something>` already sits in output_dir.

    The extension isn't known before yt-dlp runs, so the whole prefix is tested.
    Deliberately not glob(): a stem may contain '[', a glob metacharacter — the
    real-world `[[_downloads` folder is exactly that case.
    """
    prefix = f"{stem}."
    try:
        return any(p.name.startswith(prefix) for p in output_dir.iterdir())
    except OSError:
        return False


def _unique_output_stem(output_dir: Path, stem: str) -> str:
    """Free filename stem, suffixing ' (2)', ' (3)'... the way a browser does.

    Without this, yt-dlp silently SKIPS a download whose target already exists —
    no exception, and a 'finished' progress event all the same — so Hoard would
    report success for a file it never wrote. See BL-079.
    """
    if not _stem_is_taken(output_dir, stem):
        return stem
    for n in range(2, 1000):
        candidate = f"{stem} ({n})"
        if not _stem_is_taken(output_dir, candidate):
            return candidate
    return f"{stem} ({uuid.uuid4().hex[:8]})"


def _confirm_download_landed(job: dict, output_dir: Path, chunks: int) -> None:
    """Settle a finished job as 'done' only if a file really landed.

    yt-dlp raises nothing when it skips a download whose target already exists,
    and still emits a 'finished' progress event, so reaching this point proves
    nothing on its own. Two things are checked: bytes actually moved, and the
    file is on disk. Anything else is an error the user must see (BL-079).
    """
    name = job.get("output_name") or ""
    target = Path(job.get("_output_file") or (output_dir / name if name else ""))

    if chunks == 0:
        job["status"] = "error"
        job["error"] = (
            f"yt-dlp n'a téléchargé aucune donnée : un fichier nommé « {name} » "
            "existait déjà. Renomme ou supprime ce fichier, puis relance."
        )
        logger.warning("download skipped by yt-dlp, target already present: %s", target)
        return

    if not target.name or not target.exists():
        job["status"] = "error"
        job["error"] = f"Téléchargement terminé mais aucun fichier écrit ({target})."
        logger.warning("download reported success but no file at %s", target)
        return

    job["status"] = "done"
    job["progress"] = 100
    logger.info("download completed: path=%s size=%d", target, target.stat().st_size)


def _outtmpl_literal(text: str) -> str:
    """Escape a literal string for a yt-dlp output template.

    '%' starts a field reference: an unescaped title like 'Best of 50%(off) deal'
    silently became 'Best of 50NAeal'.
    """
    return text.replace("%", "%%")


# Known video-hosting domains whose embed URLs yt-dlp can extract directly.
# Mirrors the bookmarklet's iframe-detection strategy.
_VIDEO_HOSTS_RE = re.compile(
    r"mediadelivery\.net|bunnycdn\.com|youtube\.com/embed"
    r"|player\.vimeo\.com|dailymotion\.com/embed"
    r"|jwplatform\.com|brightcove\.net|kaltura\.com",
    re.IGNORECASE,
)

# Matches direct video file URLs found in attributes and inline JavaScript.
_DIRECT_VIDEO_RE = re.compile(
    r"https?://[^\s\"'\\<>{}()\[\]]+\.(?:mp4|m3u8|webm|mkv)(?:[?#][^\s\"'\\<>{}()\[\]]*)?",
    re.IGNORECASE,
)


def _sniff_video_source(page_url: str, cookies_str: str | None) -> str | None:
    """Fetch *page_url* as a browser would and look for an embedded video source.

    Detection strategies applied in priority order:
    1. ``<iframe src>`` pointing to a known video-hosting domain
    2. ``<video src>`` / ``<source src>`` (skip blob: URLs)
    3. ``<meta property="og:video*" content="...">`` (OpenGraph)
    4. URLs matching ``_VIDEO_HOSTS_RE`` or ``_DIRECT_VIDEO_RE`` in inline
       ``<script>`` blocks (covers JS-injected players, JSON-LD, etc.)
    5. ``data-*`` attributes containing known-host or direct video URLs

    Returns the best candidate URL or ``None`` if nothing is found.
    """
    from html.parser import HTMLParser
    from urllib.request import Request as _UrlRequest

    class _Parser(HTMLParser):
        def __init__(self) -> None:
            super().__init__()
            self.video_srcs: list[str] = []
            self.iframe_srcs: list[str] = []
            self.meta_video_srcs: list[str] = []
            self.script_video_srcs: list[str] = []
            self.data_srcs: list[str] = []
            self._in_script: bool = False

        def handle_starttag(self, tag: str, attrs: list) -> None:
            attrs_dict = dict(attrs)
            src = attrs_dict.get("src") or ""
            if tag in {"video", "source"}:
                if src and not src.startswith("blob:"):
                    self.video_srcs.append(src)
            elif tag == "iframe":
                if src and _VIDEO_HOSTS_RE.search(src):
                    self.iframe_srcs.append(src)
            elif tag == "meta":
                prop = (attrs_dict.get("property") or attrs_dict.get("name") or "").lower()
                if prop in {"og:video", "og:video:url", "og:video:secure_url"}:
                    content = attrs_dict.get("content") or ""
                    if content:
                        self.meta_video_srcs.append(content)
            elif tag == "script":
                self._in_script = True
            # Scan data-* attributes for known-host or direct video URLs
            for attr_name, attr_val in attrs:
                if attr_name.startswith("data-") and attr_val:
                    if _VIDEO_HOSTS_RE.search(attr_val):
                        self.data_srcs.append(attr_val)
                    else:
                        m = _DIRECT_VIDEO_RE.search(attr_val)
                        if m:
                            self.data_srcs.append(m.group())

        def handle_endtag(self, tag: str) -> None:
            if tag == "script":
                self._in_script = False

        def handle_data(self, data: str) -> None:
            if not self._in_script:
                return
            # Scan inline JS / JSON-LD for video URLs from known hosts or
            # direct media file extensions (.mp4, .m3u8, etc.)
            for m in re.finditer(r"https?://[^\s\"'\\<>{}()\[\]]+", data):
                url_str = m.group().rstrip(".,;)")
                if _VIDEO_HOSTS_RE.search(url_str) or _DIRECT_VIDEO_RE.search(url_str):
                    self.script_video_srcs.append(url_str)

    try:
        headers = {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/124.0.0.0 Safari/537.36"
            ),
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9",
        }
        if cookies_str:
            headers["Cookie"] = cookies_str
        _check_public_url(page_url)
        req = _UrlRequest(page_url, headers=headers)
        with _open_public_url(req, timeout=10) as resp:
            html_content = resp.read().decode("utf-8", errors="ignore")
        parser = _Parser()
        parser.feed(html_content)
        # Return the highest-priority source found
        if parser.iframe_srcs:
            return parser.iframe_srcs[0]
        if parser.video_srcs:
            return parser.video_srcs[0]
        if parser.meta_video_srcs:
            return parser.meta_video_srcs[0]
        if parser.script_video_srcs:
            return parser.script_video_srcs[0]
        if parser.data_srcs:
            return parser.data_srcs[0]
    except Exception:
        pass
    return None


# HLS quality upgrade. The bookmarklet often sends the media playlist the player
# happened to start with, its lowest quality: xHamster's MSE player fetches
# `<id>_240p.m3u8` first. Many CDNs name the other qualities the same way, so the
# higher heights are probed by name before yt-dlp starts. It is a file-name
# convention, not a list of hosts.
_HLS_HEIGHT_RE = re.compile(r"^(.*_)(\d{3,4})p(\.m3u8)$", re.IGNORECASE)
_HLS_UPGRADE_HEIGHTS = (2160, 1440, 1080, 720, 480, 360)
# Total time the probes may take, and the cap of one probe. A slow CDN costs at
# most this delay before the download starts, never a failed download.
HLS_UPGRADE_BUDGET = 5.0
_HLS_PROBE_TIMEOUT = 2.0
_HLS_PROBE_HEAD = 512
_BROWSER_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/124.0.0.0 Safari/537.36"
)


class DownloadRefused(Exception):
    """A download Hoard refuses on purpose; its message is shown to the user."""


# Error shown when every playlist the bookmarklet found is a live stream.
HLS_ONLY_LIVE_MESSAGE = "Seul un flux en direct a été trouvé (publicité ?) : rien à télécharger"
# Bookmarklet manifest candidates kept, and the time spent sorting them.
HLS_MAX_CANDIDATES = 8
HLS_SELECT_BUDGET = 6.0
# Bytes read to decide whether a playlist is live: a VOD media playlist lists
# every segment, so its end tag may be far down.
_HLS_LIVE_READ = 512 * 1024


def _same_site(target_host: str, page_host: str) -> bool:
    """*target_host* is the page's host or one of its subdomains, `www.` set
    aside: where the browser sends the page's cookies (www.xhamster.com →
    xhamster.com, cdn.xhamster.com). Never wider: no public-suffix guess, so
    a.co.uk and b.co.uk stay apart, and an IP address only matches itself."""
    t = (target_host or "").lower().rstrip(".")
    p = (page_host or "").lower().rstrip(".")
    if not t or not p:
        return False
    base = p[4:] if p.startswith("www.") and p.count(".") >= 2 else p
    return t in (p, base) or t.endswith("." + base)


def _bookmarklet_cookies_go_to(target_url: str, page_url: str | None) -> bool:
    """The bookmarklet's cookies are the page's document.cookie: they go only to
    a host of the page's site, as the browser itself would send them. Without a
    page, the URL is the page."""
    if not page_url:
        return True
    return _same_site(urlparse(target_url).hostname or "", urlparse(page_url).hostname or "")


class _HlsContext:
    """Headers and cookies of the probes: what yt-dlp would send for this job."""

    def __init__(self, referer: str | None, cookies_str: str | None, cookies_file_path: str):
        self.headers = {"User-Agent": _BROWSER_UA, "Accept": "*/*"}
        if referer:
            self.headers["Referer"] = referer
        self.page = referer
        self.cookies = cookies_str
        self.jar = None
        # Same precedence as _run_download: the persistent cookies file, else the
        # bookmarklet's cookies.
        if cookies_file_path and Path(cookies_file_path).is_file():
            import http.cookiejar

            jar = http.cookiejar.MozillaCookieJar(cookies_file_path)
            try:
                jar.load(ignore_discard=True, ignore_expires=True)
                # Expiry 0 marks a session cookie in cookies.txt, as yt-dlp
                # reads it; Python before 3.13 would take it as long expired.
                for c in jar:
                    if c.expires == 0:
                        c.expires = None
                        c.discard = True
                self.jar = jar
            except (OSError, http.cookiejar.LoadError):
                pass


def _fetch_playlist(url: str, ctx: _HlsContext, timeout: float, limit: int):
    """GET *url*; on a 200, return (URL after redirects, its first *limit* bytes
    as text), else None.

    Every fetched URL goes through _check_public_url, and redirects through the
    public-only opener, exactly as the URL the user queued."""
    import http.client

    try:
        _check_public_url(url)
        req = urllib.request.Request(url, headers=ctx.headers)
        # Unredirected: a redirect to another host must not carry the cookies.
        if ctx.jar is not None:
            ctx.jar.add_cookie_header(req)
        elif ctx.cookies and _bookmarklet_cookies_go_to(url, ctx.page):
            req.add_unredirected_header("Cookie", ctx.cookies)
        with _open_public_url(req, timeout=timeout) as resp:
            if getattr(resp, "status", 200) != 200:
                return None
            body = resp.read(limit)
            final = resp.geturl() or url
    except (urllib.error.URLError, OSError, ValueError, http.client.HTTPException):
        return None
    return final, body.decode("utf-8", errors="ignore").lstrip("\ufeff \t\r\n")


def _probe_hls_playlist(url: str, ctx: _HlsContext, timeout: float):
    """The URL *url* ends at when it answers 200 with an HLS playlist, else None.
    Reads only the head of the body."""
    got = _fetch_playlist(url, ctx, timeout, _HLS_PROBE_HEAD)
    if got and got[1].startswith("#EXTM3U"):
        return got[0]
    return None


def _first_variant(final_url: str, text: str) -> str | None:
    """The URI of the first variant of a master playlist, made absolute."""
    from urllib.parse import urljoin

    lines = [ln.strip() for ln in text.splitlines()]
    for i, line in enumerate(lines):
        if line.startswith("#EXT-X-STREAM-INF"):
            for nxt in lines[i + 1 :]:
                if nxt and not nxt.startswith("#"):
                    return urljoin(final_url, nxt)
            return None
    return None


def _manifest_is_live(url: str, ctx: _HlsContext, deadline: float) -> bool | None:
    """True for a live stream, False for a video on demand, None when unknown
    (unreachable, not a manifest, out of time).

    HLS: a media playlist without #EXT-X-ENDLIST is live; a master playlist is
    judged by its first variant. DASH: an MPD of type "dynamic" is live."""
    for _hop in range(2):
        remaining = deadline - time.monotonic()
        if remaining <= 0.1:
            return None
        got = _fetch_playlist(url, ctx, min(_HLS_PROBE_TIMEOUT, remaining), _HLS_LIVE_READ)
        if not got:
            return None
        final, text = got
        if text.startswith("<") and "<MPD" in text[:4096]:
            return bool(re.search(r"<MPD[^>]*\btype\s*=\s*[\"']dynamic[\"']", text))
        if not text.startswith("#EXTM3U"):
            return None
        if "#EXT-X-STREAM-INF" in text:
            url = _first_variant(final, text)
            if not url:
                return None
            continue
        if "#EXT-X-ENDLIST" in text:
            return False
        # A media playlist cut short by _HLS_LIVE_READ cannot show its end tag.
        return None if len(text) >= _HLS_LIVE_READ - 1024 else True
    return None


def _is_manifest_url(url: str) -> bool:
    try:
        parsed = urlparse(url)
    except ValueError:
        return False
    return parsed.scheme in ("http", "https") and parsed.path.lower().endswith((".m3u8", ".mpd"))


def _select_manifest(
    candidates: list[str],
    referer: str | None = None,
    cookies_str: str | None = None,
    cookies_file_path: str = "",
) -> str | None:
    """The manifest to download among *candidates*, live streams left out.

    *candidates* are http(s) .m3u8 / .mpd URLs, most recent first (the
    bookmarklet's order). The first video on demand wins. When every candidate
    that answered is live (a cam ad beside the player), DownloadRefused: a clean
    error, never a recording of an ad. A candidate that could not be judged
    (unreachable, out of time) is no evidence of live: with no video on demand
    found, the first such one is returned, for yt-dlp to try. None: no usable
    candidate at all.
    """
    pool = []
    for c in candidates:
        if not (isinstance(c, str) and _is_manifest_url(c)) or c in pool:
            continue
        # A candidate comes from the page, not from the user: a local address is
        # dropped here, never counted as "unknown" and handed to yt-dlp.
        try:
            _check_public_url(c)
        except ValueError as e:
            logger.info("download: manifest %s refused: %s", c, e)
            continue
        pool.append(c)
    pool = pool[:HLS_MAX_CANDIDATES]
    if not pool:
        return None
    ctx = _HlsContext(referer, cookies_str, cookies_file_path)
    deadline = time.monotonic() + HLS_SELECT_BUDGET
    unknown = []
    for c in pool:
        verdict = _manifest_is_live(c, ctx, deadline)
        logger.info(
            "download: manifest %s is %s",
            c,
            {True: "live, skipped", False: "on demand", None: "unknown"}[verdict],
        )
        if verdict is False:
            return c
        if verdict is None:
            unknown.append(c)
    if unknown:
        return unknown[0]
    raise DownloadRefused(HLS_ONLY_LIVE_MESSAGE)


def _hls_upgrade_url(
    url: str,
    referer: str | None = None,
    cookies_str: str | None = None,
    cookies_file_path: str = "",
) -> str:
    """Return the best-quality sibling of an HLS playlist named `..._<N>p.m3u8`.

    Tries 2160, 1440, 1080, 720, 480 and 360, highest first and only above N, and
    keeps the first that answers with a playlist (its URL after redirects). Any
    other URL, or no better quality, gives *url* back unchanged.
    """
    try:
        parsed = urlparse(url)
    except ValueError:
        return url
    if parsed.scheme not in ("http", "https"):
        return url
    m = _HLS_HEIGHT_RE.match(parsed.path)
    if not m:
        return url
    height = int(m.group(2))
    ctx = _HlsContext(referer, cookies_str, cookies_file_path)
    deadline = time.monotonic() + HLS_UPGRADE_BUDGET
    for h in _HLS_UPGRADE_HEIGHTS:
        if h <= height:
            break
        remaining = deadline - time.monotonic()
        if remaining <= 0.1:
            logger.info("download: quality probe out of time at %sp, keeping %sp", h, height)
            return url
        candidate = parsed._replace(path=f"{m.group(1)}{h}p{m.group(3)}").geturl()
        final = _probe_hls_playlist(candidate, ctx, min(_HLS_PROBE_TIMEOUT, remaining))
        if final:
            logger.info("download: upgraded %sp -> %sp", height, h)
            return final
    logger.info("download: no higher quality than %sp", height)
    return url


def _run_download(
    job_id: str,
    url: str,
    output_dir: Path,
    cookies_str: str | None,
    cookies_file_path: str,
    referer: str | None = None,
    title: str | None = None,
    candidates: list[str] | None = None,
) -> None:
    """Background worker: download a URL via yt-dlp and update the job dict.

    *candidates*: stream manifests the bookmarklet sent, most recent first, tried
    only when yt-dlp fails on *url* (see _select_manifest). Without a referer,
    *url* is a page whose player is MSE (`blob:`) and they are what that player
    loaded. With one, *url* is a source the bookmarklet resolved and they are its
    fallbacks (xHamster: the player's own playlist behind a rebuilt master).
    """
    import yt_dlp  # imported here to keep startup fast when yt-dlp isn't needed

    job = _jobs[job_id]
    cancel_event: threading.Event = job["_cancel_event"]

    # Bail out early if already cancelled while waiting in the queue
    if cancel_event.is_set():
        job["status"] = "cancelled"
        _persist_download(job)
        return

    job["status"] = "running"
    _persist_download(job)

    tmp_cookies_file: str | None = None

    try:
        # Build yt-dlp options
        # If a title hint was supplied (from bookmarklet page title), use it
        # directly as the output filename so we don't get the embed page title.
        # Two pages often share one title, so the stem is made unique first:
        # yt-dlp would otherwise skip the download entirely and report success.
        if title:
            stem = _unique_output_stem(output_dir, _sanitize_filename(title))
            job["output_name"] = f"{stem}.mp4"  # provisional, corrected after download
            outtmpl = str(output_dir / f"{_outtmpl_literal(stem)}.%(ext)s")
        else:
            outtmpl = str(output_dir / "%(title)s.%(ext)s")

        ydl_opts: dict = {
            "outtmpl": outtmpl,
            "format": "bestvideo+bestaudio/best",
            "merge_output_format": "mp4",
            "quiet": True,
            # Impersonate a real browser to bypass Cloudflare anti-bot challenges
            # (requires curl-cffi, see backend/requirements.txt)
            "impersonate": yt_dlp.networking.impersonate.ImpersonateTarget.from_str("chrome"),
            "no_warnings": True,
            "noprogress": False,
            # Without this a server that accepts the connection and then goes
            # quiet hangs the worker forever — and the queue is sequential, so
            # every later download waits behind it.
            "socket_timeout": DOWNLOAD_SOCKET_TIMEOUT,
        }

        # A manifest sent as is (bookmarklet direct pick, player data) must not
        # be a live stream: refused before anything is recorded. Then a
        # low-quality HLS playlist named `..._<N>p.m3u8` may have better
        # siblings. Before the cookies below: their domain follows the URL.
        if _is_manifest_url(url):
            _select_manifest([url], referer, cookies_str, cookies_file_path)
        upgraded = _hls_upgrade_url(url, referer, cookies_str, cookies_file_path)
        if upgraded != url:
            url = upgraded
            job["source_name"] = url

        # When downloading a direct video URL extracted from a page, send the
        # page URL as Referer so CDNs that check the origin don't reject us.
        if referer:
            ydl_opts["http_headers"] = {"Referer": referer}

        # Cookies: prefer persistent file, fall back to bookmarklet cookies
        def _write_cookies_for(target_url: str) -> str:
            domain = urlparse(target_url).hostname or ""
            netscape_content = _cookies_to_netscape(cookies_str, domain)
            tmp_fd, path = tempfile.mkstemp(suffix=".txt", prefix="hoard_cookies_")
            try:
                with os.fdopen(tmp_fd, "w", encoding="utf-8") as f:
                    f.write(netscape_content)
            except Exception:
                os.close(tmp_fd)
                raise
            return path

        use_cookies_file = bool(cookies_file_path and Path(cookies_file_path).is_file())
        if use_cookies_file:
            ydl_opts["cookiefile"] = cookies_file_path
        elif cookies_str:
            tmp_cookies_file = _write_cookies_for(url)
            ydl_opts["cookiefile"] = tmp_cookies_file

        # yt-dlp emits a 'finished' event even when it skipped the download
        # because the target file already existed, so 'finished' alone proves
        # nothing. Actual bytes moving is what emits 'downloading'.
        transfer = {"chunks": 0}

        def _progress_hook(d: dict) -> None:
            # Abort as soon as the user cancels — yt-dlp propagates the exception
            if cancel_event.is_set():
                raise Exception("Download cancelled by user")
            if d.get("status") == "downloading":
                transfer["chunks"] += 1
                total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
                downloaded = d.get("downloaded_bytes") or 0
                if total > 0:
                    job["progress"] = min(99, int(downloaded / total * 100))
                # Update output filename as soon as we know it
                filename = d.get("filename") or d.get("tmpfilename", "")
                if filename:
                    job["output_name"] = Path(filename).name
                # Track the .part path so it can be removed on cancel
                tmpfilename = d.get("tmpfilename", "")
                if tmpfilename:
                    job["_tmp_filename"] = tmpfilename
            elif d.get("status") == "finished":
                job["progress"] = 99  # will be set to 100 when all hooks complete

        ydl_opts["progress_hooks"] = [_progress_hook]

        def _extract(target_url: str, opts: dict) -> None:
            with yt_dlp.YoutubeDL(opts) as ydl:
                info = ydl.extract_info(target_url, download=True)
                if not info:
                    return
                # yt-dlp reports the file it actually wrote; prepare_filename()
                # is only a fallback. Never force merge_output_format onto the
                # name — a single-stream download isn't merged and keeps its own
                # extension, which used to leave the history pointing at a .mp4
                # that never existed.
                written = [
                    d.get("filepath")
                    for d in (info.get("requested_downloads") or [])
                    if d.get("filepath")
                ]
                final = written[0] if written else ydl.prepare_filename(info)
                job["output_name"] = Path(final).name
                job["_output_file"] = final

        try:
            _extract(url, ydl_opts)
        except yt_dlp.utils.DownloadError as first_err:
            # Second chances. *page* is where the bookmarklet ran: the URL
            # itself, or the referer when the URL is a source it resolved.
            # 1. The stream manifests the bookmarklet sent as `candidates`:
            #    - after a page URL: what the page's MSE player loaded. yt-dlp
            #      has no extractor for the page, or the site defeats it
            #      (xHamster's age check from France). Tried after the page, so
            #      a site yt-dlp knows keeps its extractor (separate audio,
            #      every quality), not one raw playlist.
            #    - after a direct source: its fallbacks. xHamster, 2026-12-07:
            #      the URL is a master playlist rebuilt from the player's own
            #      one, which stays in `candidates` in case the guess 404s or
            #      answers something else than a playlist.
            # 2. A page URL only, with no extractor at all: fetch the HTML for
            #    an embedded video or iframe source, the bookmarklet's strategy
            #    run server-side.
            page = referer or url
            fallbacks = [c for c in (candidates or []) if c != url]
            if referer and not fallbacks:
                raise
            target = None
            if fallbacks:
                logger.info(
                    "download: %s failed (%s), trying its manifests",
                    "source" if referer else "page",
                    first_err,
                )
                target = _select_manifest(fallbacks, page, cookies_str, cookies_file_path)
                if target:
                    target = _hls_upgrade_url(target, page, cookies_str, cookies_file_path)
                    # Checked again before yt-dlp, as the sniffed URL below.
                    _check_public_url(target)
                    if (
                        not use_cookies_file
                        and cookies_str
                        and _bookmarklet_cookies_go_to(target, page)
                    ):
                        # Same site as the page: its cookies follow the URL's
                        # host. Another site (a CDN) never gets them, as in the
                        # browser; the page's own cookie file stays as is.
                        page_cookies = tmp_cookies_file
                        tmp_cookies_file = _write_cookies_for(target)
                        ydl_opts["cookiefile"] = tmp_cookies_file
                        if page_cookies:
                            try:
                                os.unlink(page_cookies)
                            except OSError:
                                pass
            if not target and not referer and "Unsupported URL" in str(first_err):
                target = _sniff_video_source(url, cookies_str)
                if target:
                    # The sniffed URL comes from the remote page, not from the
                    # user: it must pass the same check as the URL that was queued.
                    _check_public_url(target)
            if not target:
                raise
            # Use the original page URL as Referer for the CDN request
            ydl_opts["http_headers"] = {"Referer": page}
            job["source_name"] = target
            _extract(target, ydl_opts)

        if cancel_event.is_set():
            job["status"] = "cancelled"
        else:
            _confirm_download_landed(job, output_dir, transfer["chunks"])

    except Exception as e:
        if cancel_event.is_set():
            job["status"] = "cancelled"
            # Remove partial download files left by yt-dlp (.part, .ytdl lock)
            tmp = job.get("_tmp_filename", "")
            if tmp:
                for fpath in (tmp, tmp + ".ytdl"):
                    try:
                        Path(fpath).unlink(missing_ok=True)
                    except OSError:
                        pass
        else:
            job["status"] = "error"
            job["error"] = str(e)
            logger.warning("download failed: name=%s error=%s", job.get("source_name"), e)
    finally:
        # Record the outcome whatever happened — this is the history entry.
        _persist_download(job)
        if tmp_cookies_file:
            try:
                os.unlink(tmp_cookies_file)
            except OSError:
                pass


def _enqueue_download(job_id: str) -> None:
    """Put a download job into the sequential processing queue."""
    _download_task_queue.put(job_id)


def _prepare_download(job_id: str) -> None:
    """Phase 1 — runs immediately in its own thread, even when the queue is busy.

    Transitions the job through 'resolving' so the bookmarklet toast has
    something meaningful to show right away.  Sets an output_name preview from
    the bookmarklet page title (so the 'pending' state displays a filename).
    Then enqueues the job for the actual sequential download (phase 2).
    """
    job = _jobs[job_id]
    cancel_event: threading.Event = job["_cancel_event"]

    if cancel_event.is_set():
        job["status"] = "cancelled"
        _persist_download(job)
        return

    job["status"] = "resolving"
    p = job["_params"]
    title = p.get("title")

    # Set a filename preview immediately from the bookmarklet page title so
    # the 'pending' state in the toast / queue list shows a meaningful name.
    if title and not job.get("output_name"):
        job["output_name"] = f"{_sanitize_filename(title)}.mp4"

    if cancel_event.is_set():
        job["status"] = "cancelled"
        _persist_download(job)
        return

    job["status"] = "pending"
    # Persist the filename preview so an interrupted job is still identifiable.
    _persist_download(job)
    _enqueue_download(job_id)


def _download_worker_loop() -> None:
    """Daemon thread: run download jobs one at a time (sequential queue)."""
    while True:
        job_id = _download_task_queue.get()
        try:
            job = _jobs.get(job_id)
            if job is None:
                continue
            # Job may have been cancelled while waiting in the queue
            if job.get("_cancel_event") and job["_cancel_event"].is_set():
                job["status"] = "cancelled"
                _persist_download(job)
                continue
            p = job["_params"]
            _run_download(
                job_id,
                p["url"],
                p["output_dir"],
                p["cookies"],
                p["cookies_file_path"],
                p.get("referer"),
                p.get("title"),
                p.get("candidates"),
            )
        except Exception as exc:
            # Anything escaping _run_download (a missing yt-dlp, a job removed
            # mid-flight...) used to kill this thread for good: every later
            # download then sat in 'pending' forever with no error anywhere.
            # Surface it on the job and keep the worker alive.
            logger.exception("download worker error on job %s: %s", job_id, exc)
            job = _jobs.get(job_id)
            if job is not None and job.get("status") not in _TERMINAL_DOWNLOAD_STATES:
                job["status"] = "error"
                job["error"] = f"{type(exc).__name__}: {exc}"
                _persist_download(job)
        finally:
            _download_task_queue.task_done()


# Start the sequential download worker (daemon — exits with the process)
threading.Thread(target=_download_worker_loop, daemon=True, name="dl-worker").start()


# ── Helpers ───────────────────────────────────────────────────────────────────
VIDEO_EXTENSIONS = {
    ".mp4",
    ".mkv",
    ".avi",
    ".mov",
    ".wmv",
    ".flv",
    ".m4v",
    ".ts",
    ".webm",
    ".mpg",
    ".mpeg",
}

IMAGE_EXTENSIONS = {
    ".jpg",
    ".jpeg",
    ".png",
    ".gif",
    ".webp",
    ".bmp",
    ".tiff",
    ".tif",
    ".avif",
}

AUDIO_EXTENSIONS = {".mp3", ".flac", ".ogg", ".m4a", ".aac", ".wav", ".opus"}
PDF_EXTENSIONS = {".pdf"}
ARCHIVE_EXTENSIONS = {".zip", ".cbz", ".cbr"}
# Text formats shown as gallery passengers (previewed client-side).
TEXT_EXTENSIONS = {".txt", ".md", ".nfo"}
# Sidecar subtitle formats. Browsers' <track> only accepts WebVTT, so .srt/.ass
# are converted to VTT on the fly when served (see /api/subtitle).
SUBTITLE_EXTENSIONS = {".srt", ".ass", ".ssa", ".vtt"}


def is_video(path: Path) -> bool:
    return path.suffix.lower() in VIDEO_EXTENSIONS


def is_image(path: Path) -> bool:
    return path.suffix.lower() in IMAGE_EXTENSIONS


def is_audio(path: Path) -> bool:
    return path.suffix.lower() in AUDIO_EXTENSIONS


def is_pdf(path: Path) -> bool:
    return path.suffix.lower() in PDF_EXTENSIONS


def is_archive(path: Path) -> bool:
    return path.suffix.lower() in ARCHIVE_EXTENSIONS


# VR 180° side-by-side detection (BL-121).
#
# None of the files carry spherical metadata (no st3d/sv3d box was found on any
# of the 24 sampled), so there is nothing authoritative to read. Two clues are
# left: the file name, and the 2:1 aspect ratio that a square-per-eye layout
# produces.
#
# Only the name is usable HERE. The listing does not know pixel dimensions, and
# running ffprobe per entry would mean one subprocess per file on a deliberately
# weak NAS, on every folder open. The ratio clue is therefore checked in the
# player, where the <video> hands over videoWidth/videoHeight for free.
#
# Measured on the sample: the name catches 15 of the 23 distinct files, the ratio
# catches the remaining 8. Neither is sufficient on its own, which is why both
# exist — and why the user can always override the verdict.
_VR_NAME_PATTERNS = (
    re.compile(r"(?:^|[\W_])vr180(?:[\W_]|$)"),
    re.compile(r"(?:^|[\W_])180x180(?:[\W_]|$)"),
    re.compile(r"(?:^|[\W_])3dh(?:[\W_]|$)"),
    re.compile(r"(?:^|[\W_])sbs(?:[\W_]|$)"),
    re.compile(r"(?:^|[\W_])lr(?:[\W_]|$)"),
    re.compile(r"oculus[-_ ]?rift"),
)
# A bare "180" was tried and dropped: it flagged "Episode 180 - The Long
# Goodbye.mkv", and measured against the sample it recognised not one file the
# patterns above had missed. It cost a false positive and bought nothing.


def guess_vr_from_name(name: str) -> str | None:
    """Return "sbs180" when the file name says side-by-side 180°, else None."""
    lowered = name.lower()
    for pattern in _VR_NAME_PATTERNS:
        if pattern.search(lowered):
            return "sbs180"
    return None


def get_media_type(path: Path) -> str:
    """Return media_type string for a file path."""
    if is_video(path):
        return "video"
    if is_image(path):
        return "image"
    if is_audio(path):
        return "audio"
    if is_pdf(path):
        return "pdf"
    if is_archive(path):
        return "archive"
    return "other"


def _safe_int(value):
    if value in (None, ""):
        return None
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return None


def _safe_float(value):
    if value in (None, ""):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _parse_frame_rate(value):
    if value in (None, "", "0/0"):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if "/" in str(value):
        num_str, den_str = str(value).split("/", 1)
        num = _safe_float(num_str)
        den = _safe_float(den_str)
        if not num or not den:
            return None
        return num / den
    return _safe_float(value)


def _infer_bit_depth(stream):
    bits = _safe_int(stream.get("bits_per_raw_sample")) or _safe_int(stream.get("bits_per_sample"))
    if bits:
        return bits
    pix_fmt = (stream.get("pix_fmt") or "").lower()
    match = re.search(r"p(\d+)(?:le|be)?$", pix_fmt)
    if match:
        return int(match.group(1))
    if pix_fmt.endswith("p"):
        return 8
    return None


_BROWSER_NATIVE_AUDIO = {"aac", "mp3", "opus", "vorbis", "flac"}


def _codec_parameter(codec_name: str | None, codec_tag: str | None) -> str | None:
    codec = (codec_name or "").lower()
    tag = (codec_tag or "").lower()
    if codec == "h264":
        return tag if tag in {"avc1", "avc3"} else "avc1"
    if codec in {"hevc", "h265"}:
        return tag if tag in {"hvc1", "hev1"} else "hvc1"
    if codec == "aac":
        return "mp4a.40.2"
    if codec in {"ac3", "ac-3"}:
        return "ac-3"
    if codec in {"eac3", "ec-3"}:
        return "ec-3"
    if codec == "mp3":
        return "mp4a.6B"
    if codec == "flac":
        return "flac"
    if codec == "opus":
        return "opus"
    if codec == "vorbis":
        return "vorbis"
    if codec == "vp8":
        return "vp8"
    if codec == "vp9":
        return "vp09"
    if codec == "av1":
        return "av01"
    return None


def _audio_mime_type(video_mime_type: str | None) -> str | None:
    if video_mime_type == "video/mp4":
        return "audio/mp4"
    if video_mime_type == "video/webm":
        return "audio/webm"
    return None


def _combine_content_type(mime_type: str | None, codec_params: list[str]) -> str | None:
    if not mime_type or not codec_params:
        return None
    joined = ", ".join(codec_params)
    return f'{mime_type}; codecs="{joined}"'


def _ffprobe_env() -> dict[str, str] | None:
    if not FFPROBE_BIN:
        raise HTTPException(status_code=503, detail="FFprobe not available")

    candidate = Path(FFPROBE_BIN)
    allowed_names = {"ffprobe", "ffprobe.exe"}
    if candidate.is_absolute():
        if candidate.name.lower() not in allowed_names or not candidate.is_file():
            raise HTTPException(status_code=503, detail="FFprobe not available")
        env = os.environ.copy()
        current_path = env.get("PATH", "")
        env["PATH"] = (
            f"{candidate.parent}{os.pathsep}{current_path}"
            if current_path
            else str(candidate.parent)
        )
        return env

    if FFPROBE_BIN.lower() not in allowed_names:
        raise HTTPException(status_code=503, detail="FFprobe not available")
    return None


def _playback_strategy(
    mime_type: str | None, video_codec: str | None, audio_codec: str | None
) -> str:
    codec = (video_codec or "").lower()
    audio = (audio_codec or "").lower() or None
    if mime_type == "video/mp4" and codec == "h264" and audio in {None, "aac"}:
        return "baseline"
    # Non-browser-native audio (AC3, EAC3, DTS, TrueHD…) requires the conservative
    # "fallback" path so the frontend's canPlayType check can detect incompatibility
    # and route to transcoding.
    if audio is not None and audio not in _BROWSER_NATIVE_AUDIO:
        return "fallback"
    if mime_type in {"video/mp4", "video/webm"} and codec in {
        "h264",
        "hevc",
        "h265",
        "vp8",
        "vp9",
        "av1",
    }:
        return "probe"
    return "fallback"


def _read_media_info(file: Path) -> dict:
    ffprobe_env = _ffprobe_env()
    try:
        completed = subprocess.run(
            [
                "ffprobe",
                "-v",
                "error",
                "-show_entries",
                "format=format_name,bit_rate,duration:stream=index,codec_type,codec_name,codec_tag_string,width,height,bit_rate,r_frame_rate,avg_frame_rate,bits_per_raw_sample,bits_per_sample,pix_fmt,channels,sample_rate",
                "-show_streams",
                "-of",
                "json",
                str(file),
            ],
            check=True,
            capture_output=True,
            text=True,
            encoding="utf-8",
            env=ffprobe_env,
            shell=False,
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=503, detail="FFprobe not available") from exc
    except subprocess.CalledProcessError as exc:
        raise HTTPException(status_code=422, detail="Could not read media metadata") from exc

    payload = json.loads(completed.stdout or "{}")
    streams = payload.get("streams") or []
    format_info = payload.get("format") or {}
    video_stream = next((stream for stream in streams if stream.get("codec_type") == "video"), None)
    audio_stream = next((stream for stream in streams if stream.get("codec_type") == "audio"), None)
    if not video_stream:
        raise HTTPException(status_code=422, detail="Video stream metadata missing")

    mime_type = mimetypes.guess_type(str(file))[0] or "video/mp4"
    container = file.suffix.lower().lstrip(".") or (format_info.get("format_name") or "unknown")

    video_codec_param = _codec_parameter(
        video_stream.get("codec_name"), video_stream.get("codec_tag_string")
    )
    audio_codec_param = None
    audio_mime_type = _audio_mime_type(mime_type)
    if audio_stream:
        audio_codec_param = _codec_parameter(
            audio_stream.get("codec_name"), audio_stream.get("codec_tag_string")
        )

    video_payload = {
        "codec": video_stream.get("codec_name"),
        "codec_tag": video_stream.get("codec_tag_string"),
        "width": _safe_int(video_stream.get("width")),
        "height": _safe_int(video_stream.get("height")),
        "bitrate": _safe_int(video_stream.get("bit_rate"))
        or _safe_int(format_info.get("bit_rate")),
        "framerate": _parse_frame_rate(video_stream.get("avg_frame_rate"))
        or _parse_frame_rate(video_stream.get("r_frame_rate")),
        "bit_depth": _infer_bit_depth(video_stream),
        "content_type": _combine_content_type(
            mime_type, [video_codec_param] if video_codec_param else []
        ),
    }

    audio_payload = None
    if audio_stream:
        audio_payload = {
            "codec": audio_stream.get("codec_name"),
            "codec_tag": audio_stream.get("codec_tag_string"),
            "channels": _safe_int(audio_stream.get("channels")),
            "sample_rate": _safe_int(audio_stream.get("sample_rate")),
            "bitrate": _safe_int(audio_stream.get("bit_rate")),
            "content_type": _combine_content_type(
                audio_mime_type, [audio_codec_param] if audio_codec_param else []
            ),
        }

    combined_codec_params = [video_codec_param] if video_codec_param else []
    if video_codec_param and audio_codec_param:
        combined_codec_params.append(audio_codec_param)
    audio_codec_name = (audio_stream.get("codec_name") or "").lower() if audio_stream else None
    audio_native = audio_codec_name is None or audio_codec_name in _BROWSER_NATIVE_AUDIO
    return {
        "path": to_rel(file),
        "container": container,
        "format_name": format_info.get("format_name"),
        "mime_type": mime_type,
        "duration": _safe_float(format_info.get("duration")),
        "bitrate": _safe_int(format_info.get("bit_rate")),
        "strategy": _playback_strategy(
            mime_type,
            video_stream.get("codec_name"),
            audio_stream.get("codec_name") if audio_stream else None,
        ),
        "content_type": _combine_content_type(mime_type, combined_codec_params),
        "audio_native": audio_native,
        "video": video_payload,
        "audio": audio_payload,
    }


def safe_path(rel: str) -> Path:
    """Resolve and ensure path stays within MEDIA_ROOT."""
    root = get_media_root()  # capture once: MEDIA_ROOT may change concurrently
    resolved = (root / rel).resolve()
    media_resolved = root.resolve()
    logger.debug("safe_path: rel=%r resolved=%s media_root=%s", rel, resolved, media_resolved)
    if not resolved.is_relative_to(media_resolved):
        logger.warning("safe_path DENIED: %s is outside %s", resolved, media_resolved)
        raise HTTPException(status_code=403, detail="Access denied")
    return resolved


def to_rel(path: Path) -> str:
    """Relative path from MEDIA_ROOT, always using forward slashes."""
    return str(path.relative_to(MEDIA_ROOT)).replace("\\", "/")


def _watch_percent(row) -> float:
    """Watched percentage of a progress row, the explicit flag winning over the
    position. Marking a file watched from the list cannot rely on a percentage: the
    file may never have been opened, so its duration is unknown."""
    if row["watched"]:
        return 100.0
    dur = row["duration"]
    return (row["position"] / dur * 100) if dur > 0 else 0.0


def get_progress(path: Path) -> dict:
    rel = to_rel(path)
    with get_db() as conn:
        row = conn.execute(
            "SELECT position, duration, cut_in, cut_out, watched FROM progress WHERE path = ?",
            (rel,),
        ).fetchone()
    if row:
        pos, dur = row["position"], row["duration"]
        return {
            "position": pos,
            "duration": dur,
            "percent": round(_watch_percent(row), 1),
            "watched": bool(row["watched"]),
            "cut_in": row["cut_in"],
            "cut_out": row["cut_out"],
            "has_saved_progress": True,
        }
    return {
        "position": 0,
        "duration": 0,
        "percent": 0,
        "watched": False,
        "cut_in": None,
        "cut_out": None,
        "has_saved_progress": False,
    }


def _validate_folder_setting_path(path: str) -> str:
    if path in ("", "."):
        return ""
    target = safe_path(path)
    if not target.exists() or not target.is_dir():
        raise HTTPException(status_code=404, detail="Folder not found")
    rel = to_rel(target)
    return "" if rel == "." else rel


def _get_initial_sweep_state(folder_path: str) -> dict[str, int | str | None]:
    folder_rel = _validate_folder_setting_path(folder_path)
    with get_db() as conn:
        settings = _read_all_settings(conn)
        row = conn.execute(
            "SELECT seconds FROM initial_sweep_folders WHERE path = ?", (folder_rel,)
        ).fetchone()
    default_seconds = max(0, int(settings.get("initial_sweep_seconds", "0") or 0))
    override_seconds = int(row["seconds"]) if row else None
    effective_seconds = override_seconds if override_seconds is not None else default_seconds
    return {
        "path": folder_rel,
        "default_seconds": default_seconds,
        "override_seconds": override_seconds,
        "effective_seconds": effective_seconds,
        "source": "override" if override_seconds is not None else "default",
    }


def _last_watched_index(conn) -> dict[str, int]:
    """Map every watched path — and each of its parent folders — to the most recent
    watch timestamp found beneath it.

    Filesystem mtimes cannot answer "what did I watch last": playing a media writes
    nothing to disk, and a change deep in a tree never propagates to its ancestors.
    The answer lives in the ``progress`` table instead. Each row is attributed to its
    own path and walked up its ancestor chain, keeping the maximum timestamp, so a
    folder inherits the watch date of the most recent media anywhere below it.
    """
    index: dict[str, int] = {}
    rows = conn.execute(
        "SELECT path, CAST(strftime('%s', updated_at) AS INTEGER) AS ts FROM progress"
    ).fetchall()
    for row in rows:
        ts = row["ts"] or 0
        if ts <= 0:
            continue
        rel = (row["path"] or "").strip("/")
        while rel:
            if ts > index.get(rel, 0):
                index[rel] = ts
            rel = rel.rpartition("/")[0]
    return index


def get_folder_state(folder: Path, progress_map: dict) -> str:
    """Return 'new', 'inprogress', or 'seen' based on recursive video file progress.

    Unreadable parts of the tree are left out: a sub-folder the server can list but
    not traverse yields children that cannot be stat-ed, and one such folder must not
    take the whole listing down. If the walk itself fails, the state is unknown and
    'new' (the neutral state) is returned rather than a partial, misleading count.
    """
    video_files = []
    try:
        for f in folder.rglob("*"):
            try:
                if is_video(f) and f.is_file():
                    video_files.append(f)
            except OSError as exc:
                _warn_unreadable(f.parent, exc)
    except OSError as exc:
        _warn_unreadable(folder, exc)
        return "new"
    if not video_files:
        return "new"
    total = len(video_files)
    seen_count = sum(1 for vf in video_files if progress_map.get(to_rel(vf), 0) >= 90)
    inprogress_count = sum(1 for vf in video_files if 0 < progress_map.get(to_rel(vf), 0) < 90)
    if seen_count == total:
        return "seen"
    if seen_count > 0 or inprogress_count > 0:
        return "inprogress"
    return "new"


def _natural_key(name: str):
    """Sort key for natural (numeric-aware) ordering: 'page-2' < 'page-10'."""
    return [int(tok) if tok.isdigit() else tok.lower() for tok in re.split(r"(\d+)", name)]


def is_gallery(folder: Path) -> bool:
    """A gallery is a *leaf* image folder: more than 3 images, no video, and no
    sub-directory. A folder that contains sub-folders is a browsable container, so a
    folder of galleries shows each sub-folder as its own gallery rather than flattening
    everything into one huge sequence. Own-level scan only (no recursion)."""
    media_root = MEDIA_ROOT.resolve()
    image_count = 0
    try:
        for f in folder.iterdir():
            if f.name.startswith("."):
                continue
            if f.is_symlink() and not f.resolve().is_relative_to(media_root):
                continue
            if f.is_dir():
                return False  # has a sub-folder → container, not a gallery
            if is_video(f):
                return False
            if is_image(f):
                image_count += 1
    except OSError as exc:
        # Listable but not traversable (or not listable at all): its content cannot
        # be classified, so it is shown as a plain folder.
        _warn_unreadable(folder, exc)
        return False
    return image_count > 3


def _gallery_item_type(path: Path) -> str | None:
    """Type of a gallery item, or None if the file is not shown in a gallery.

    Images are the main content; PDF/audio/archive/text files are 'passengers'.
    """
    if is_image(path):
        return "image"
    if is_pdf(path):
        return "pdf"
    if is_audio(path):
        return "audio"
    if is_archive(path):
        return "archive"
    if path.suffix.lower() in TEXT_EXTENSIONS:
        return "text"
    return None


def gallery_sequence(folder: Path) -> list[tuple[Path, str]]:
    """Ordered gallery items as (path, type), natural-sorted. Own-level only: a gallery
    is a leaf folder (see ``is_gallery``), so sub-folders are not descended into.
    Images plus passengers (PDF/audio/archive/text); other files are skipped.
    """
    media_root = MEDIA_ROOT.resolve()
    files: list[Path] = []
    try:
        children = list(folder.iterdir())
    except PermissionError:
        return []
    for c in children:
        if c.name.startswith("."):
            continue
        if c.is_symlink() and not c.resolve().is_relative_to(media_root):
            continue
        if c.is_file():
            files.append(c)
    files.sort(key=lambda p: _natural_key(p.name))
    items: list[tuple[Path, str]] = []
    for f in files:
        t = _gallery_item_type(f)
        if t:
            items.append((f, t))
    return items


# ── Routes ────────────────────────────────────────────────────────────────────


@app.get("/api/files")
def list_files(path: str = ""):
    folder = safe_path(path)
    if not folder.exists() or not folder.is_dir():
        raise HTTPException(status_code=404, detail="Folder not found")

    with get_db() as conn:
        qf_paths = {
            row["path"] for row in conn.execute("SELECT path FROM quick_folders").fetchall()
        }
        rows = conn.execute("SELECT path, position, duration, watched FROM progress").fetchall()
        progress_map = {row["path"]: _watch_percent(row) for row in rows}
        watched_map = _last_watched_index(conn)
        tag_rows = conn.execute("SELECT path, tag FROM file_tags").fetchall()
        vr_map = {
            r["path"]: (r["mode"], r["convergence"])
            for r in conn.execute("SELECT path, mode, convergence FROM vr_modes")
        }

    tags_map: dict[str, list[str]] = {}
    for tr in tag_rows:
        tags_map.setdefault(tr["path"], []).append(tr["tag"])

    # Gather items with stat cached. An entry that cannot even be stat-ed is skipped:
    # without a stat there is no telling a file from a folder, nor any way to open it.
    # One that can be stat-ed is listed, even if its content turns out unreadable.
    items_with_stat = []
    try:
        for item in folder.iterdir():
            if item.name.startswith("."):
                continue
            try:
                st = item.stat()
            except OSError as exc:
                _warn_unreadable(item, exc)
                continue
            items_with_stat.append((item, st))
    except PermissionError as exc:
        # The folder itself cannot be listed: a clear 403, not a 500.
        _warn_unreadable(folder, exc)
        raise HTTPException(status_code=403, detail="Access denied") from None

    # Sort by modification time descending (atime excluded — changes on every rglob scan)
    items_with_stat.sort(key=lambda x: x[1].st_mtime, reverse=True)

    entries = []
    for item, st in items_with_stat:
        rel = to_rel(item)
        is_directory = item.is_dir()
        folder_state = None
        if item.is_file():
            _media_type = get_media_type(item)
        elif is_gallery(item):
            # A gallery folder behaves like a media: it carries its own progress
            # percent instead of an aggregated folder_state.
            _media_type = "gallery"
        else:
            _media_type = "other"
            folder_state = get_folder_state(item, progress_map)
        entry = {
            "name": item.name,
            "path": rel,
            "is_dir": is_directory,
            "is_video": is_video(item) if item.is_file() else False,
            "media_type": _media_type,
            "size": st.st_size if item.is_file() else 0,
            "mtime": st.st_mtime,
            "last_watched": watched_map.get(rel, 0),
            "is_quick_folder": rel in qf_paths if is_directory else False,
            "folder_state": folder_state,
        }
        if _media_type != "other":
            entry["progress"] = get_progress(item)
        if entry["is_video"]:
            entry["vr_hint"] = guess_vr_from_name(item.name)
            row = vr_map.get(rel)
            entry["vr_mode"] = row[0] if row else None
            entry["vr_convergence"] = row[1] if row else None
        entry["tags"] = tags_map.get(rel, [])
        entries.append(entry)
    parts = []
    current = Path(path)
    accumulated = Path("")
    for part in current.parts:
        accumulated = accumulated / part
        parts.append({"name": part, "path": str(accumulated).replace("\\", "/")})

    return {"path": path, "breadcrumb": parts, "entries": entries}


def _search_matches(folder: Path, needle: str):
    """Yield (path, stat) for every entry under *folder* whose name contains *needle*.

    An entry the server cannot stat (typically a child of a folder it can list but
    not traverse) is skipped and logged, so one unreadable folder cannot fail the
    whole search.
    """
    media_root = MEDIA_ROOT.resolve()
    for item in folder.rglob("*"):
        if item.name.startswith("."):
            continue
        if needle not in item.name.lower():
            continue
        try:
            if item.is_symlink() and not item.resolve().is_relative_to(media_root):
                continue
            st = item.stat()
        except OSError as exc:
            _warn_unreadable(item.parent, exc)
            continue
        yield item, st


@app.get("/api/search")
def search_files(q: str, path: str = ""):
    """Search filenames recursively under *path* (default: MEDIA_ROOT)."""
    if not q or not q.strip():
        raise HTTPException(status_code=400, detail="Query required")
    folder = safe_path(path)
    if not folder.exists() or not folder.is_dir():
        raise HTTPException(status_code=404, detail="Folder not found")

    needle = q.strip().lower()

    with get_db() as conn:
        qf_paths = {
            row["path"] for row in conn.execute("SELECT path FROM quick_folders").fetchall()
        }
        tag_rows_s = conn.execute("SELECT path, tag FROM file_tags").fetchall()
        watched_map_s = _last_watched_index(conn)
        vr_map_s = {
            r["path"]: (r["mode"], r["convergence"])
            for r in conn.execute("SELECT path, mode, convergence FROM vr_modes")
        }

    tags_map_s: dict[str, list[str]] = {}
    for tr in tag_rows_s:
        tags_map_s.setdefault(tr["path"], []).append(tr["tag"])

    entries = []
    for item, st in _search_matches(folder, needle):
        rel = to_rel(item)
        _media_type_s = get_media_type(item) if item.is_file() else "other"
        entry = {
            "name": item.name,
            "path": rel,
            "is_dir": item.is_dir(),
            "is_video": is_video(item) if item.is_file() else False,
            "media_type": _media_type_s,
            "size": st.st_size if item.is_file() else 0,
            "mtime": st.st_mtime,
            "last_watched": watched_map_s.get(rel, 0),
            "is_quick_folder": rel in qf_paths if item.is_dir() else False,
            "folder_state": None,  # skip get_folder_state to avoid nested rglob in search
        }
        if _media_type_s != "other":
            entry["progress"] = get_progress(item)
        if entry["is_video"]:
            entry["vr_hint"] = guess_vr_from_name(item.name)
            row = vr_map_s.get(rel)
            entry["vr_mode"] = row[0] if row else None
            entry["vr_convergence"] = row[1] if row else None
        entry["tags"] = tags_map_s.get(rel, [])
        entries.append(entry)

    entries.sort(key=lambda e: e["name"].lower())
    return {"q": q, "path": path, "entries": entries}


@app.get("/api/progress")
def read_progress(path: str):
    file = safe_path(path)
    if not file.exists():
        raise HTTPException(status_code=404)
    return get_progress(file)


def _progress_seen(conn, rel: str, threshold: float) -> bool:
    row = conn.execute(
        "SELECT position, duration, watched FROM progress WHERE path = ?", (rel,)
    ).fetchone()
    return row is not None and _watch_percent(row) >= threshold


def _record_progress(rel: str, write, *, final: bool = False) -> None:
    """The one place playback progress is written: the web player, the list's
    "mark watched", HereSphere events and the FramePlayerX follow-up all go
    through here. `write(conn)` does the SQL; this commits it, then tells Stash
    (FEAT-STASH) -- after the commit, so Stash's background copy reads the new
    row, and outside the transaction, so Stash can never fail the write.
    """
    with get_db() as conn:
        threshold = _heresphere_threshold(conn)
        was_seen = _progress_seen(conn, rel, threshold)
        write(conn)
        conn.commit()
        seen = _progress_seen(conn, rel, threshold)
    _stash_progress_written(rel, became_seen=seen and not was_seen, final=final)


@app.post("/api/progress")
def save_progress(path: str, body: ProgressUpdate):
    file = safe_path(path)
    rel = to_rel(file)

    def write(conn):
        conn.execute(
            """
            INSERT INTO progress (path, position, duration, cut_in, cut_out, updated_at)
            VALUES (?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
            ON CONFLICT(path) DO UPDATE SET
                position=excluded.position,
                duration=excluded.duration,
                cut_in=excluded.cut_in,
                cut_out=excluded.cut_out,
                watched=0,
                updated_at=CURRENT_TIMESTAMP
        """,
            (rel, body.position, body.duration, body.cut_in, body.cut_out),
        )

    _record_progress(rel, write, final=body.final)
    return {"ok": True}


@app.post("/api/progress/watched")
def set_watched(path: str, body: WatchedUpdate):
    """Mark a media watched or unwatched without playing it (BL-003).

    Unmarking also rewinds the position: leaving a file at 80 % while showing it as
    unwatched would make it resume mid-way from a list that says it was never opened.
    Marking watched leaves the position alone — a film finished elsewhere keeps its
    bookmark harmlessly.
    """
    file = safe_path(path)
    if not file.exists():
        raise HTTPException(status_code=404)
    rel = to_rel(file)

    def write(conn):
        conn.execute(
            """
            INSERT INTO progress (path, position, duration, watched, updated_at)
            VALUES (?, 0, 0, ?, CURRENT_TIMESTAMP)
            ON CONFLICT(path) DO UPDATE SET
                watched=excluded.watched,
                position=CASE WHEN excluded.watched THEN progress.position ELSE 0 END,
                updated_at=CURRENT_TIMESTAMP
        """,
            (rel, 1 if body.watched else 0),
        )

    _record_progress(rel, write, final=True)
    return get_progress(file)


class VrModePayload(BaseModel):
    # BL-129: both optional, and at least one required — the pad can now set the
    # convergence on a file whose mode was never chosen, and the settings flow
    # still sets the mode alone.
    mode: str | None = None
    convergence: float | None = Field(default=None, ge=-3.0, le=3.0)


@app.post("/api/vr-mode")
def set_vr_mode(path: str, body: VrModePayload):
    """Remember how a file should be rendered: "off", "flat" or "sbs" (BL-121).

    An explicit choice always wins over the guess, including the choice to say
    "this is not a VR file" — the guess reads a file name and a shape, so it is
    wrong sometimes, and being wrong must be correctable rather than permanent.
    """
    if body.mode is None and body.convergence is None:
        raise HTTPException(status_code=400, detail="Nothing to set")
    if body.mode is not None and body.mode not in ("off", "flat", "sbs"):
        raise HTTPException(status_code=400, detail="Invalid VR mode")
    file = safe_path(path)
    if not file.exists():
        raise HTTPException(status_code=404)
    rel = to_rel(file)
    with get_db() as conn:
        # Two things to get right here. `mode` is NOT NULL, so a convergence-only
        # write on a file with no row yet must supply one — 'flat' rather than
        # 'off', which would switch VR off on a file being watched in VR. And the
        # UPDATE branch reads the parameters again rather than `excluded`: that
        # row already carries the 'flat' fallback, so COALESCE against it would
        # silently overwrite a mode the caller never meant to touch.
        conn.execute(
            """
            INSERT INTO vr_modes (path, mode, convergence, updated_at)
            VALUES (?, COALESCE(?, 'flat'), ?, CURRENT_TIMESTAMP)
            ON CONFLICT(path) DO UPDATE SET
                mode=COALESCE(?, vr_modes.mode),
                convergence=COALESCE(?, vr_modes.convergence),
                updated_at=CURRENT_TIMESTAMP
            """,
            (rel, body.mode, body.convergence, body.mode, body.convergence),
        )
        row = conn.execute(
            "SELECT mode, convergence FROM vr_modes WHERE path = ?", (rel,)
        ).fetchone()
        conn.commit()
    return {"path": rel, "mode": row["mode"], "convergence": row["convergence"]}


def _purge_paths(conn, rel: str) -> None:
    """Drop every metadata row attached to a path: the entry itself and, when it is a
    folder, everything below it (prefix match). Uses substr equality (not LIKE) so
    '_' / '%' in names are not treated as wildcards. Table names are literal (no string
    interpolation) to keep the queries parameterised and injection-safe."""
    tail_start = len(rel) + 1
    prefix = rel + "/"
    conn.execute("DELETE FROM progress WHERE path = ?", (rel,))
    conn.execute("DELETE FROM progress WHERE substr(path, 1, ?) = ?", (tail_start, prefix))
    conn.execute("DELETE FROM segments WHERE path = ?", (rel,))
    conn.execute("DELETE FROM segments WHERE substr(path, 1, ?) = ?", (tail_start, prefix))
    conn.execute("DELETE FROM file_tags WHERE path = ?", (rel,))
    conn.execute("DELETE FROM file_tags WHERE substr(path, 1, ?) = ?", (tail_start, prefix))
    conn.execute("DELETE FROM vr_modes WHERE path = ?", (rel,))
    conn.execute("DELETE FROM vr_modes WHERE substr(path, 1, ?) = ?", (tail_start, prefix))


@app.delete("/api/files")
def delete_file(path: str, request: Request):
    target = safe_path(path)
    if not target.exists():
        raise HTTPException(status_code=404)
    rel = to_rel(target)
    # FEAT-STASH: in the Stash folder, videos are deleted through Stash so it drops
    # their scenes and generated media too; refused if Stash cannot be reached.
    stash_cfg = _stash_config()
    if _stash_plan(stash_cfg, rel, None) == "within":
        _stash_require(stash_cfg)
        _stash_delete_videos(stash_cfg, _videos_under(target))
    # DB-first atomicity: stage the metadata deletion, perform the filesystem
    # delete, and only commit if it succeeds. If the FS op fails, roll back so
    # we never leave stale progress/segments rows for a file that still exists.
    with get_db() as conn:
        _purge_paths(conn, rel)
        try:
            if target.is_dir():
                shutil.rmtree(target)
            elif target.exists():  # Stash may already have deleted it
                target.unlink()
        except PermissionError:
            conn.rollback()
            raise HTTPException(
                status_code=423, detail="File is locked by another process"
            ) from None
        except OSError as e:
            conn.rollback()
            raise HTTPException(status_code=500, detail="Failed to delete file") from e
        conn.commit()
    logger.info("file deleted: path=%s ip=%s", rel, _client_ip(request))
    return {"ok": True}


@app.post("/api/files/move")
def move_file(path: str, body: MoveRequest, request: Request):
    source = safe_path(path)
    destination = safe_path(body.destination)
    if not source.exists():
        raise HTTPException(status_code=404)
    final_dest = move_target(source, destination)
    if final_dest.resolve() == source.resolve():
        raise HTTPException(status_code=409, detail={"code": "same_location"})
    # A taken destination is refused here rather than in the job: the client needs the
    # answer synchronously to offer the choice between replacing and cancelling.
    if final_dest.exists() and not body.overwrite:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "destination_exists",
                "name": final_dest.name,
                # Only a file can be replaced — see _run_move().
                "overwritable": source.is_file() and final_dest.is_file(),
            },
        )
    # FEAT-STASH: what the move means to the Stash folder, decided now so a refusal
    # (Stash unreachable, the folder itself) reaches David before anything moves.
    stash_cfg = _stash_config()
    plan = _stash_plan(stash_cfg, to_rel(source), to_rel(final_dest))
    if body.stash_edit and plan not in ("arrive", "within"):
        raise HTTPException(
            status_code=409,
            detail={
                "code": "stash_not_here",
                "message": "Garder pour éditer : la destination doit être le dossier de Stash",
            },
        )
    old_videos: list[str] = []
    if plan in ("leave", "within"):
        if plan == "within" and body.overwrite and final_dest.exists():
            raise HTTPException(
                status_code=409,
                detail={
                    "code": "stash_folder",
                    "message": (
                        "Remplacer un fichier dans le dossier de Stash : supprimez-le d'abord"
                    ),
                },
            )
        _stash_require(stash_cfg)
        old_videos = _videos_under(source)
    logger.info(
        "file move requested: src=%s dest=%s overwrite=%s stash=%s ip=%s",
        to_rel(source),
        body.destination,
        body.overwrite,
        plan,
        _client_ip(request),
    )
    job_id = str(uuid.uuid4())
    _jobs[job_id] = {
        "id": job_id,
        "source_name": source.name,
        "output_name": destination.name,
        "status": "pending",
        "progress": 0,
        "error": None,
    }
    threading.Thread(
        target=_run_move,
        args=(job_id, source, destination, body.overwrite, plan, old_videos, body.stash_edit),
        daemon=True,
    ).start()
    return {"job_id": job_id}


def _is_valid_entry_name(name: str) -> bool:
    """A single path component with no control character.

    Separators would escape the parent folder. Control characters, line breaks
    above all, have no business in a file name and break the line-based formats
    a name is later written into, such as ffmpeg's concat list."""
    return (
        bool(name)
        and name not in (".", "..")
        and not any(c in name for c in ("/", "\\"))
        and not any(ord(c) < 0x20 or ord(c) == 0x7F for c in name)
    )


@app.post("/api/files/mkdir")
def make_directory(path: str, body: MkdirRequest):
    parent = safe_path(path)
    if not parent.is_dir():
        raise HTTPException(status_code=404, detail="Parent folder not found")
    name = body.name.strip()
    if not _is_valid_entry_name(name):
        raise HTTPException(status_code=400, detail="Invalid folder name")
    new_dir = parent / name
    if new_dir.exists():
        raise HTTPException(status_code=409, detail="Already exists")
    new_dir.mkdir()
    return {"ok": True}


def _migrate_renamed_paths(conn, old_rel: str, new_rel: str) -> None:
    """Rewrite stored paths after a rename: the entry itself and, when it is a
    folder, every descendant (prefix match). Uses substr equality (not LIKE) so
    '_' / '%' in names are not treated as wildcards. Table names are literal
    (no string interpolation) to keep the queries parameterised and injection-safe."""
    tail_start = len(old_rel) + 1
    prefix = old_rel + "/"
    conn.execute("UPDATE progress SET path = ? WHERE path = ?", (new_rel, old_rel))
    conn.execute(
        "UPDATE progress SET path = ? || substr(path, ?) WHERE substr(path, 1, ?) = ?",
        (new_rel, tail_start, tail_start, prefix),
    )
    conn.execute("UPDATE segments SET path = ? WHERE path = ?", (new_rel, old_rel))
    conn.execute(
        "UPDATE segments SET path = ? || substr(path, ?) WHERE substr(path, 1, ?) = ?",
        (new_rel, tail_start, tail_start, prefix),
    )
    conn.execute("UPDATE file_tags SET path = ? WHERE path = ?", (new_rel, old_rel))
    conn.execute(
        "UPDATE file_tags SET path = ? || substr(path, ?) WHERE substr(path, 1, ?) = ?",
        (new_rel, tail_start, tail_start, prefix),
    )
    conn.execute("UPDATE vr_modes SET path = ? WHERE path = ?", (new_rel, old_rel))
    conn.execute(
        "UPDATE vr_modes SET path = ? || substr(path, ?) WHERE substr(path, 1, ?) = ?",
        (new_rel, tail_start, tail_start, prefix),
    )


@app.post("/api/files/rename")
def rename_path(path: str, body: RenameRequest, request: Request):
    source = safe_path(path)
    if not source.exists():
        raise HTTPException(status_code=404)
    new_name = body.new_name.strip()
    if not _is_valid_entry_name(new_name):
        raise HTTPException(status_code=400, detail="Invalid name")
    dest = safe_path(to_rel(source.parent / new_name))  # defense-in-depth re-check
    if dest.exists():
        raise HTTPException(status_code=409, detail="A file with that name already exists")
    old_rel = to_rel(source)
    new_rel = to_rel(dest)
    # FEAT-STASH: a video renamed inside the Stash folder is renamed by Stash, so
    # its scene follows; anything else is renamed on disk and Stash told after.
    stash_cfg = _stash_config()
    plan = _stash_plan(stash_cfg, old_rel, new_rel)
    old_videos: list[str] = []
    if plan in ("leave", "within"):
        _stash_require(stash_cfg)
        old_videos = _videos_under(source)
    if plan == "within" and source.is_file() and is_video(source):
        try:
            moved = _stash_move_file(stash_cfg, source, dest)
        except StashError as exc:
            _stash_warn(stash_cfg, f"renaming {old_rel}", exc)
            raise HTTPException(
                status_code=502,
                detail={"code": "stash_refused", "message": f"Stash a refusé : {exc}"},
            ) from None
        if moved:
            with get_db() as conn:
                _purge_paths(conn, new_rel)
                _migrate_renamed_paths(conn, old_rel, new_rel)
                conn.commit()
            logger.info(
                "renamed through Stash: %s -> %s ip=%s", old_rel, new_rel, _client_ip(request)
            )
            return {"ok": True, "path": new_rel}
    # DB-first atomicity (BL-034 pattern): migrate metadata, then rename on disk,
    # rolling back the DB if the filesystem op fails.
    with get_db() as conn:
        # dest.exists() being false does not mean the destination is free in the DB:
        # metadata outlives a file removed outside Hoard, and progress.path and
        # file_tags(path, tag) are unique. Purge it first, as the move does.
        _purge_paths(conn, new_rel)
        _migrate_renamed_paths(conn, old_rel, new_rel)
        try:
            source.rename(dest)
        except OSError as e:
            conn.rollback()
            raise HTTPException(status_code=500, detail="Rename failed") from e
        conn.commit()
    _stash_after_move(plan, old_rel, dest, old_videos)
    logger.info("renamed: %s -> %s ip=%s", old_rel, new_rel, _client_ip(request))
    return {"ok": True, "path": new_rel}


# ── Subtitles ───────────────────────────────────────────────────────────────
# Browsers' <track> element only accepts WebVTT, so sidecar .srt/.ass files are
# converted to VTT on the fly. .ass styling is dropped (plain text), which is the
# pragmatic dependency-free option (full ASS rendering would need a WASM library).


def _srt_to_vtt(text: str) -> str:
    # SRT differs from VTT only by the ',' millisecond separator and the header.
    body = re.sub(r"(\d{2}:\d{2}:\d{2}),(\d{3})", r"\1.\2", text.strip())
    return "WEBVTT\n\n" + body


def _ass_time_to_vtt(t: str) -> str:
    # ASS time is H:MM:SS.cc (centiseconds) → VTT HH:MM:SS.mmm.
    h, m, rest = t.strip().split(":")
    s, _, cs = rest.partition(".")
    ms = int((cs + "00")[:2]) * 10
    return f"{int(h):02d}:{int(m):02d}:{int(s):02d}.{ms:03d}"


def _ass_to_vtt(text: str) -> str:
    fmt: list[str] | None = None
    cues: list[str] = ["WEBVTT", ""]
    in_events = False
    for line in text.splitlines():
        s = line.strip()
        if s.startswith("[") and s.endswith("]"):
            in_events = s.lower() == "[events]"
            continue
        if not in_events:
            continue
        key, _, value = s.partition(":")
        key = key.strip().lower()
        if key == "format":
            fmt = [f.strip().lower() for f in value.split(",")]
        elif key == "dialogue" and fmt:
            parts = value.split(",", len(fmt) - 1)
            row = {fmt[i]: (parts[i] if i < len(parts) else "") for i in range(len(fmt))}
            start, end, txt = row.get("start"), row.get("end"), row.get("text", "")
            if not start or not end:
                continue
            txt = re.sub(r"\{[^}]*\}", "", txt)  # strip override tags
            txt = txt.replace("\\N", "\n").replace("\\n", "\n").replace("\\h", " ").strip()
            if not txt:
                continue
            try:
                cues.append(f"{_ass_time_to_vtt(start)} --> {_ass_time_to_vtt(end)}")
            except (ValueError, IndexError):
                continue
            cues.append(txt)
            cues.append("")
    return "\n".join(cues)


@app.get("/api/subtitles")
def list_subtitles(path: str):
    """List sidecar subtitle files for a video (same folder, sharing its stem)."""
    video = safe_path(path)
    if not video.exists():
        raise HTTPException(status_code=404)
    stem = video.stem
    subs = []
    for item in sorted(video.parent.iterdir()):
        if not item.is_file() or item.suffix.lower() not in SUBTITLE_EXTENSIONS:
            continue
        if item.stem != stem and not item.name.startswith(stem + "."):
            continue
        mid = item.name[len(stem) :].rsplit(".", 1)[0].strip(". ")
        subs.append({"label": mid or item.suffix.lstrip(".").upper(), "path": to_rel(item)})
    return subs


@app.get("/api/subtitle")
def serve_subtitle(path: str):
    """Serve a sidecar subtitle converted to WebVTT (so <track> can use it)."""
    f = safe_path(path)
    if not f.is_file() or f.suffix.lower() not in SUBTITLE_EXTENSIONS:
        raise HTTPException(status_code=404)
    raw = f.read_text(encoding="utf-8", errors="replace")
    ext = f.suffix.lower()
    if ext == ".vtt":
        vtt = raw if raw.lstrip().startswith("WEBVTT") else "WEBVTT\n\n" + raw
    elif ext == ".srt":
        vtt = _srt_to_vtt(raw)
    else:  # .ass / .ssa
        vtt = _ass_to_vtt(raw)
    return Response(content=vtt, media_type="text/vtt")


# ── Cut / Jobs ────────────────────────────────────────────────────────────────


@app.post("/api/files/cut")
def cut_video(path: str, body: CutRequest):
    source = safe_path(path)
    if not source.exists() or not is_video(source):
        raise HTTPException(status_code=404, detail="Video not found")
    if body.end <= body.start:
        raise HTTPException(status_code=400, detail="end must be after start")
    dest_dir = safe_path(body.destination)
    if not dest_dir.is_dir():
        raise HTTPException(status_code=404, detail="Destination folder not found")
    out_name = f"{source.stem} [cut {_fmt_hms(body.start)}-{_fmt_hms(body.end)}]{source.suffix}"
    output = dest_dir / out_name
    # The original follows the cut into dest_dir: leaving the Stash folder needs Stash.
    _stash_check_source_move(source, dest_dir)
    job_id = str(uuid.uuid4())
    _jobs[job_id] = {
        "id": job_id,
        "source_name": source.name,
        "output_name": out_name,
        "status": "pending",
        "progress": 0,
        "error": None,
    }
    threading.Thread(
        target=_run_cut,
        args=(job_id, source, output, body.start, body.end, dest_dir),
        daemon=True,
    ).start()
    return {"job_id": job_id}


# ── Segments ──────────────────────────────────────────────────────────────────


@app.get("/api/segments")
def list_segments(path: str):
    rel = to_rel(safe_path(path))
    with get_db() as conn:
        rows = conn.execute(
            "SELECT id, seg_in, seg_out FROM segments WHERE path = ? ORDER BY id ASC",
            (rel,),
        ).fetchall()
    return [{"id": r["id"], "seg_in": r["seg_in"], "seg_out": r["seg_out"]} for r in rows]


@app.post("/api/segments")
def create_segment(path: str, body: SegmentCreate):
    if body.seg_out <= body.seg_in:
        raise HTTPException(status_code=400, detail="seg_out must be after seg_in")
    rel = to_rel(safe_path(path))
    with get_db() as conn:
        cur = conn.execute(
            "INSERT INTO segments (path, seg_in, seg_out) VALUES (?, ?, ?)",
            (rel, body.seg_in, body.seg_out),
        )
        conn.commit()
    return {"id": cur.lastrowid}


@app.delete("/api/segments/{seg_id}")
def delete_segment(seg_id: int):
    with get_db() as conn:
        n = conn.execute("DELETE FROM segments WHERE id = ?", (seg_id,)).rowcount
        conn.commit()
    if n == 0:
        raise HTTPException(status_code=404, detail="Segment not found")
    return {"ok": True}


@app.post("/api/files/export-segments")
def export_segments(path: str, body: ExportSegmentsRequest):
    source = safe_path(path)
    if not source.exists() or not is_video(source):
        raise HTTPException(status_code=404, detail="Video not found")
    if body.mode not in ("individual", "merged"):
        raise HTTPException(status_code=400, detail="mode must be 'individual' or 'merged'")
    dest_dir = safe_path(body.destination)
    if not dest_dir.is_dir():
        raise HTTPException(status_code=404, detail="Destination folder not found")
    rel_path = to_rel(source)
    with get_db() as conn:
        rows = conn.execute(
            "SELECT id, seg_in, seg_out FROM segments WHERE path = ? ORDER BY id ASC",
            (rel_path,),
        ).fetchall()
    segments = [{"seg_in": r["seg_in"], "seg_out": r["seg_out"]} for r in rows]
    if not segments:
        raise HTTPException(status_code=400, detail="No segments defined for this file")
    # BL-153: with Stash set, the original goes to the edited folder, never into
    # the Stash folder (it would be declared as a kept video). Stash must answer
    # when the cut lands in its folder or the original leaves it: refused before
    # anything is written rather than half done.
    original_dir = dest_dir
    cfg = _stash_config()
    if cfg is not None:
        original_dir = safe_path(cfg["edited"])
        if _stash_in_folder(cfg["edited"], cfg["folder"]) or _stash_contains_folder(
            cfg["edited"], cfg["folder"]
        ):
            raise HTTPException(
                status_code=409,
                detail={
                    "code": "stash_folder",
                    "message": (
                        "Le dossier des originaux édités ne peut pas être dans le dossier de Stash"
                    ),
                },
            )
        src_rel = to_rel(source)
        lands = _stash_in_folder(to_rel(dest_dir), cfg["folder"])
        leaves = not body.keep_original and _stash_in_folder(src_rel, cfg["folder"])
        if lands or leaves:
            _stash_require(cfg)
    elif not body.keep_original:
        _stash_check_source_move(source, dest_dir)
    n = len(segments)
    label = f"{n} segment{'s' if n > 1 else ''}" if body.mode == "merged" else f"seg1…{n}"
    job_id = str(uuid.uuid4())
    _jobs[job_id] = {
        "id": job_id,
        "source_name": source.name,
        "output_name": label,
        "status": "pending",
        "progress": 0,
        "error": None,
    }
    threading.Thread(
        target=_run_export_segments,
        args=(job_id, source, segments, body.mode, dest_dir, body.keep_original, original_dir),
        daemon=True,
    ).start()
    return {"job_id": job_id}


@app.get("/api/jobs")
def list_jobs():
    _purge_old_jobs()
    return [_job_for_api(j) for j in _jobs.values()]


@app.delete("/api/jobs/{job_id}")
def delete_job(job_id: str):
    """Remove a job from the in-memory store (e.g. to dismiss a completed download)."""
    if job_id not in _jobs:
        raise HTTPException(status_code=404, detail="Job not found")
    del _jobs[job_id]
    return {"ok": True}


@app.post("/api/jobs/{job_id}/cancel")
def cancel_job(job_id: str):
    """Cancel a pending or running download job."""
    if job_id not in _jobs:
        raise HTTPException(status_code=404, detail="Job not found")
    job = _jobs[job_id]
    if job.get("type") != "download":
        raise HTTPException(status_code=400, detail="Only download jobs can be cancelled")
    # Already finished — no-op (idempotent)
    if job["status"] in ("done", "error", "cancelled"):
        return {"ok": True}
    # Signal the cancel event; the worker / progress hook will pick it up
    job["_cancel_event"].set()
    job["status"] = "cancelled"
    _persist_download(job)
    return {"ok": True}


# ── Download history ──────────────────────────────────────────────────────────


@app.get("/api/downloads")
def list_downloads(
    limit: int = Query(100, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    status: str | None = None,
):
    """Persistent download history, most recent first.

    `total` counts the rows matching the same filter as `items`, so a paginating
    client can trust it to know whether more pages exist.
    """
    # Both branches are spelled out as whole literal statements: no SQL string is
    # ever assembled at runtime (project rule, and it keeps scanners quiet).
    with get_db() as conn:
        if status:
            rows = conn.execute(
                "SELECT * FROM downloads WHERE status = ? "
                "ORDER BY created_at DESC, rowid DESC LIMIT ? OFFSET ?",
                (status, limit, offset),
            ).fetchall()
            total = conn.execute(
                "SELECT COUNT(*) AS n FROM downloads WHERE status = ?", (status,)
            ).fetchone()["n"]
        else:
            rows = conn.execute(
                "SELECT * FROM downloads ORDER BY created_at DESC, rowid DESC LIMIT ? OFFSET ?",
                (limit, offset),
            ).fetchall()
            total = conn.execute("SELECT COUNT(*) AS n FROM downloads").fetchone()["n"]
    return {"total": total, "items": [dict(r) for r in rows]}


@app.delete("/api/downloads")
def clear_download_history():
    """Wipe the whole history. Live jobs in _jobs are untouched."""
    with get_db() as conn:
        cur = conn.execute("DELETE FROM downloads")
        conn.commit()
    return {"ok": True, "deleted": cur.rowcount}


@app.post("/api/downloads/{download_id}/retry")
def retry_download(download_id: str, request: Request):
    """Queue the same URL again from a history entry.

    The history keeps the URL, the title hint, the Referer and the bookmarklet's
    manifest candidates, which is enough to reproduce the original request.
    Cookies captured by the bookmarklet are deliberately **not** stored — they
    are session credentials — so a site that needs authentication relies on the
    persistent cookies.txt setting instead.
    """
    with get_db() as conn:
        row = conn.execute(
            "SELECT url, title, referer, candidates FROM downloads WHERE id = ?",
            (download_id,),
        ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="History entry not found")

    logger.info(
        "download retried: from=%s url=%s ip=%s", download_id, row["url"], _client_ip(request)
    )
    try:
        candidates = json.loads(row["candidates"]) if row["candidates"] else None
    except ValueError:
        candidates = None
    if not isinstance(candidates, list):
        candidates = None
    job_id = _queue_download(
        row["url"], title=row["title"], referer=row["referer"], candidates=candidates
    )
    return {"job_id": job_id}


@app.delete("/api/downloads/{download_id}")
def delete_download_entry(download_id: str):
    """Remove a single history entry (the file itself is never touched)."""
    with get_db() as conn:
        cur = conn.execute("DELETE FROM downloads WHERE id = ?", (download_id,))
        conn.commit()
    if cur.rowcount == 0:
        raise HTTPException(status_code=404, detail="History entry not found")
    return {"ok": True}


# ── Download ──────────────────────────────────────────────────────────────────

# Private / reserved IP ranges used for SSRF protection (RFC1918, loopback, link-local, CGN)
_PRIVATE_NETWORKS = (
    ipaddress.ip_network("127.0.0.0/8"),  # loopback
    ipaddress.ip_network("10.0.0.0/8"),  # RFC 1918
    ipaddress.ip_network("172.16.0.0/12"),  # RFC 1918 (not the full 172.x block)
    ipaddress.ip_network("192.168.0.0/16"),  # RFC 1918
    ipaddress.ip_network("169.254.0.0/16"),  # link-local
    ipaddress.ip_network("100.64.0.0/10"),  # carrier-grade NAT
    ipaddress.ip_network("::1/128"),  # IPv6 loopback
    ipaddress.ip_network("fc00::/7"),  # IPv6 unique local
    ipaddress.ip_network("fe80::/10"),  # IPv6 link-local
)


def _resolve_host(host: str) -> list[str]:
    """Every address *host* resolves to. Raises OSError when it does not resolve.

    Its own function so the test suite can answer without a network."""
    return [info[4][0] for info in socket.getaddrinfo(host, None)]


def _is_local_address(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_reserved
        or ip.is_unspecified
        or ip.is_multicast
        or any(ip in net for net in _PRIVATE_NETWORKS)
    )


def _check_public_url(url: str) -> None:
    """Raise ValueError unless *url* is http(s) and reaches only public addresses.

    A host name is resolved and every address it returns is checked: a public name
    pointing at 192.168.x.x is as local as the literal address. Resolving here and
    connecting later remain two moments (DNS rebinding); closing that gap needs
    control of the socket, which yt-dlp does not give.
    """
    if not url or not url.strip():
        raise ValueError("URL is required")
    try:
        parsed = urlparse(url)
    except Exception:
        raise ValueError("Invalid URL") from None
    if parsed.scheme not in ("http", "https"):
        raise ValueError("Only http/https URLs are allowed")
    host = (parsed.hostname or "").lower()
    if not host:
        raise ValueError("URL has no host")
    if host == "localhost" or host.endswith(".localhost"):
        raise ValueError("Local network URLs are not allowed")
    try:
        addresses = [ipaddress.ip_address(host)]
    except ValueError:
        try:
            addresses = [ipaddress.ip_address(a.split("%")[0]) for a in _resolve_host(host)]
        except (OSError, ValueError):
            raise ValueError("URL host does not resolve") from None
    if not addresses or any(_is_local_address(ip) for ip in addresses):
        raise ValueError("Local network URLs are not allowed")


class _PublicOnlyRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Re-check every redirect target: a public page may answer with a 302 to the LAN."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        try:
            _check_public_url(newurl)
        except ValueError as e:
            raise urllib.error.URLError(f"redirect refused: {e}") from None
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_public_only_opener = urllib.request.build_opener(_PublicOnlyRedirectHandler)


def _open_public_url(req, timeout: float):
    """urlopen() that refuses to follow a redirect towards a local address.
    The first URL is the caller's to check (see _check_public_url)."""
    return _public_only_opener.open(req, timeout=timeout)


def _validate_download_url(url: str) -> None:
    """Raise HTTPException 400 for clearly invalid or dangerous URLs."""
    try:
        _check_public_url(url)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from None


def _queue_download(
    url: str,
    *,
    title: str | None = None,
    referer: str | None = None,
    cookies: str | None = None,
    candidates: list[str] | None = None,
) -> str:
    """Create a download job and hand it to the sequential queue.

    Shared by the download endpoint and by retry, so a relaunched download goes
    through exactly the same validation, destination and queue as the original.
    """
    _validate_download_url(url)

    with get_db() as conn:
        s = _read_all_settings(conn)

    download_folder_rel = s.get("download_folder", "Downloads")
    cookies_file_path = s.get("download_cookies_path", "")

    # Resolve (and create if needed) the download destination. Creating it in
    # silence is how a mistyped setting produced a folder the user could not
    # find, so the event is logged (BL-080).
    output_dir = safe_path(download_folder_rel)
    if not output_dir.is_dir():
        output_dir.mkdir(parents=True, exist_ok=True)
        logger.info("created download folder: %s", output_dir)

    job_id = str(uuid.uuid4())
    _jobs[job_id] = {
        "id": job_id,
        "type": "download",
        "url": url,
        "source_name": url,
        "output_name": "",
        "status": "pending",
        "progress": 0,
        "error": None,
        # Private fields: not exposed via the API (stripped by _job_for_api)
        "_cancel_event": threading.Event(),
        "_params": {
            "url": url,
            "output_dir": output_dir,
            "cookies": cookies,
            "cookies_file_path": cookies_file_path,
            "referer": referer,
            "title": title,
            "candidates": (candidates or [])[:HLS_MAX_CANDIDATES],
        },
    }
    # Record the attempt right away: a download that never gets off the ground
    # must still leave a trace in the history.
    _persist_download(_jobs[job_id])
    _purge_download_history()
    # Phase 1: immediately resolve filename preview and transition to 'resolving'
    # then 'pending', so the bookmarklet toast shows meaningful states even when
    # another download is already running.
    threading.Thread(target=_prepare_download, args=(job_id,), daemon=True).start()
    return job_id


@app.post("/api/download")
def start_download(body: DownloadRequest, request: Request):
    """Start a yt-dlp download in the background and return a job_id."""
    _require_download_auth(request, body.token)
    logger.info("download started: url=%s ip=%s", body.url, _client_ip(request))
    job_id = _queue_download(
        body.url,
        title=body.title,
        referer=body.referer,
        cookies=body.cookies,
        candidates=body.candidates,
    )
    return {"job_id": job_id}


@app.post("/api/download/status")
def download_status(body: DownloadStatusRequest, request: Request):
    """Progress of ONE job, for the bookmarklet's status dialog.

    Deliberately not a widened /api/jobs: the token lives in a bookmark that is
    clicked on arbitrary sites, and the full job list would hand any such site the
    titles, source URLs and destination paths of every download.
    """
    _require_download_auth(request, body.token)
    job = _jobs.get(body.job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found")
    return {
        "status": job.get("status"),
        "progress": job.get("progress", 0),
        "error": job.get("error"),
    }


class LoginRequest(BaseModel):
    user: str
    password: str


@app.post(LOGIN_PATH)
def login(body: LoginRequest):
    """Exchange credentials for a session cookie.

    Both fields are compared in constant time, and both are always evaluated, so
    the response time says nothing about which one was wrong. The failure is a bare
    401: telling the caller whether the user exists would be a gift to a guesser.
    """
    if not _AUTH_ENABLED:
        # Nothing to log into. Say so plainly rather than handing out a cookie that
        # would protect nothing.
        return {"ok": True, "auth_enabled": False}
    user_ok = hmac.compare_digest(body.user, HOARD_AUTH_USER)
    pass_ok = hmac.compare_digest(body.password, HOARD_AUTH_PASS)
    if not (user_ok and pass_ok):
        raise HTTPException(status_code=401, detail="Invalid credentials")
    response = JSONResponse({"ok": True, "auth_enabled": True})
    _set_session_cookie(response, body.user)
    return response


@app.post(LOGOUT_PATH)
def logout():
    """Clear the session cookie.

    A cookie that cannot be cleared is a defect, so this exists — but logging out
    is not a goal of this lot and the UI does not advertise it.
    """
    response = JSONResponse({"ok": True})
    response.delete_cookie(SESSION_COOKIE, path="/")
    return response


@app.post("/api/download/token/regenerate")
def regenerate_download_token():
    """Mint a new bookmarklet token; the previous one stops working immediately."""
    return {"download_token": _regenerate_download_token()}


# ── Quick folders ─────────────────────────────────────────────────────────────


@app.get("/api/quick-folders")
def list_quick_folders():
    with get_db() as conn:
        rows = conn.execute("SELECT path FROM quick_folders ORDER BY created_at").fetchall()
    result = []
    for row in rows:
        p = MEDIA_ROOT / row["path"]
        if _is_dir(p):
            result.append({"path": row["path"], "name": p.name})
    return result


@app.post("/api/quick-folders")
def add_quick_folder(body: QuickFolderRequest):
    target = safe_path(body.path)
    if not target.exists() or not target.is_dir():
        raise HTTPException(status_code=404, detail="Folder not found")
    rel = to_rel(target)
    with get_db() as conn:
        conn.execute("INSERT OR IGNORE INTO quick_folders (path) VALUES (?)", (rel,))
        conn.commit()
    return {"ok": True}


@app.delete("/api/quick-folders")
def remove_quick_folder(path: str):
    safe_path(path)  # validate path stays within MEDIA_ROOT
    rel = path.replace("\\", "/")
    with get_db() as conn:
        conn.execute("DELETE FROM quick_folders WHERE path = ?", (rel,))
        conn.commit()
    return {"ok": True}


# ── Home roots ────────────────────────────────────────────────────────────────


@app.get("/api/home-roots")
def list_home_roots():
    with get_db() as conn:
        rows = conn.execute(
            "SELECT id, name, path, is_default FROM home_roots ORDER BY sort_order, created_at"
        ).fetchall()
    result = []
    for row in rows:
        p = MEDIA_ROOT / row["path"]
        if _is_dir(p):
            result.append(
                {
                    "id": row["id"],
                    "name": row["name"],
                    "path": row["path"],
                    "is_default": bool(row["is_default"]),
                }
            )
    return result


@app.post("/api/home-roots")
def add_home_root(body: HomeRootRequest):
    name = body.name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="Name is required")
    # Accept both absolute paths (from browse modal) and relative paths
    path = body.path
    logger.info("add_home_root: name=%r raw_path=%r MEDIA_ROOT=%s", name, path, MEDIA_ROOT)
    try:
        path = str(Path(path).relative_to(MEDIA_ROOT))
        logger.debug("add_home_root: converted to relative path=%r", path)
    except ValueError:
        logger.debug("add_home_root: path not under MEDIA_ROOT, passing as-is: %r", path)
    target = safe_path(path)
    if not target.is_dir():
        raise HTTPException(status_code=404, detail="Folder not found")
    rel = to_rel(target)
    if rel == ".":
        rel = ""
    with get_db() as conn:
        # First root added becomes the default automatically
        count = conn.execute("SELECT COUNT(*) FROM home_roots").fetchone()[0]
        is_default = 1 if count == 0 else 0
        try:
            conn.execute(
                "INSERT INTO home_roots (name, path, is_default) VALUES (?, ?, ?)",
                (name, rel, is_default),
            )
            conn.commit()
        except sqlite3.IntegrityError:
            raise HTTPException(status_code=409, detail="Root already exists") from None
    return {"ok": True}


@app.post("/api/home-roots/{root_id}/set-default")
def set_default_home_root(root_id: int):
    with get_db() as conn:
        row = conn.execute("SELECT id FROM home_roots WHERE id = ?", (root_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Root not found")
        conn.execute("UPDATE home_roots SET is_default = 0")
        conn.execute("UPDATE home_roots SET is_default = 1 WHERE id = ?", (root_id,))
        conn.commit()
    return {"ok": True}


@app.delete("/api/home-roots/{root_id}")
def remove_home_root(root_id: int):
    with get_db() as conn:
        row = conn.execute("SELECT is_default FROM home_roots WHERE id = ?", (root_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Root not found")
        conn.execute("DELETE FROM home_roots WHERE id = ?", (root_id,))
        conn.commit()
        # If the deleted root was the default, promote the first remaining root
        if row["is_default"]:
            first = conn.execute(
                "SELECT id FROM home_roots ORDER BY sort_order, created_at LIMIT 1"
            ).fetchone()
            if first:
                conn.execute("UPDATE home_roots SET is_default = 1 WHERE id = ?", (first["id"],))
                conn.commit()
    return {"ok": True}


class TagRequest(BaseModel):
    tag: str


@app.get("/api/tags")
def get_file_tags(path: str):
    rel = to_rel(safe_path(path))
    with get_db() as conn:
        rows = conn.execute(
            "SELECT tag FROM file_tags WHERE path = ? ORDER BY tag", (rel,)
        ).fetchall()
    return {"tags": [r["tag"] for r in rows]}


@app.post("/api/tags")
def add_file_tag(path: str, body: TagRequest):
    rel = to_rel(safe_path(path))
    tag = body.tag.strip().lower()
    if not tag:
        raise HTTPException(status_code=400, detail="Tag must not be empty")
    with get_db() as conn:
        conn.execute("INSERT OR IGNORE INTO file_tags (path, tag) VALUES (?, ?)", (rel, tag))
        conn.commit()
    return {"ok": True}


@app.delete("/api/tags")
def remove_file_tag(path: str, tag: str):
    rel = to_rel(safe_path(path))
    with get_db() as conn:
        conn.execute("DELETE FROM file_tags WHERE path = ? AND tag = ?", (rel, tag))
        conn.commit()
    return {"ok": True}


@app.get("/api/all-tags")
def list_all_tags():
    with get_db() as conn:
        rows = conn.execute("SELECT DISTINCT tag FROM file_tags ORDER BY tag").fetchall()
    return {"tags": [r["tag"] for r in rows]}


@app.get("/api/initial-sweep")
def get_initial_sweep(path: str = ""):
    return _get_initial_sweep_state(path)


@app.post("/api/initial-sweep")
def set_initial_sweep(body: InitialSweepFolderRequest):
    folder_rel = _validate_folder_setting_path(body.path)
    with get_db() as conn:
        conn.execute(
            """
            INSERT INTO initial_sweep_folders (path, seconds, updated_at)
            VALUES (?, ?, CURRENT_TIMESTAMP)
            ON CONFLICT(path) DO UPDATE SET
                seconds=excluded.seconds,
                updated_at=CURRENT_TIMESTAMP
            """,
            (folder_rel, body.seconds),
        )
        conn.commit()
    return {"ok": True}


@app.delete("/api/initial-sweep")
def clear_initial_sweep(path: str = ""):
    # Use safe_path for traversal protection only — no existence check, so stale
    # overrides can still be cleared even if the folder was deleted/renamed.
    if path in ("", "."):
        folder_rel = ""
    else:
        target = safe_path(path)
        rel = to_rel(target)
        folder_rel = "" if rel == "." else rel
    with get_db() as conn:
        conn.execute("DELETE FROM initial_sweep_folders WHERE path = ?", (folder_rel,))
        conn.commit()
    return {"ok": True}


# ── Filesystem browser (unrestricted, dirs only) ──────────────────────────────


@app.get("/api/browse")
def browse_filesystem(path: str = ""):
    """List subdirectories at any server path. Used by the home-folder picker."""
    if path == "":
        # Return filesystem roots
        if os.name == "nt":
            drives = [
                {"name": f"{d}:\\", "path": f"{d}:\\"}
                for d in _string.ascii_uppercase
                if Path(f"{d}:\\").exists()
            ]
            return {"path": "", "parent": None, "dirs": drives}
        else:
            current = Path("/")
    else:
        current = Path(path)

    if not current.exists() or not current.is_dir():
        raise HTTPException(status_code=404, detail="Path not found")

    dirs = []
    try:
        for d in sorted(current.iterdir()):
            if not d.is_dir() or d.name.startswith("."):
                continue
            try:
                d.stat()
                dirs.append({"name": d.name, "path": str(d).replace("\\", "/")})
            except (PermissionError, OSError):
                continue
    except PermissionError:
        raise HTTPException(status_code=403, detail="Access denied") from None

    # Compute parent
    # On Windows: drive root (e.g. C:\) -> "" (back to drive list)
    # On Linux: "/" -> None (no parent)
    if current.parent == current:
        parent = "" if os.name == "nt" else None
    else:
        parent = str(current.parent).replace("\\", "/")

    return {
        "path": str(current).replace("\\", "/"),
        "parent": parent,
        "dirs": dirs,
    }


# ── Settings ──────────────────────────────────────────────────────────────────

# Keys stored in the settings table (besides media_root which is handled separately)
_SETTINGS_KEYS = {
    "pin_hash",  # SHA-256 hex of PIN, empty string = disabled
    "privacy_timeout",  # minutes (int), 0 = disabled
    "watched_threshold",  # percent (int), default 90
    "home_folder",  # relative path from MEDIA_ROOT
    "sort_by",  # 'date' | 'name' | 'size' | 'state' | 'watched'
    "sort_dir",  # 'asc' | 'desc'
    "gesture_enabled",  # '1' | '0'
    "gesture_seek",  # '1' | '0'
    "gesture_volume",  # '1' | '0'
    "gesture_brightness",  # '1' | '0'
    "gesture_doubletap",  # '1' | '0'
    "gesture_edge_pct",  # int 10-35
    "gesture_swipe_threshold",  # px int, default 15
    "gesture_swipe_sensitivity",  # 'slow'|'medium'|'fast'
    "seek_short",  # seconds int, default 10
    "seek_medium",  # seconds int, default 30
    "seek_long",  # seconds int, default 60
    "seek_xlong",  # seconds int, default 120
    "initial_sweep_seconds",  # seconds int, default 0 = disabled
    "download_folder",  # relative path from MEDIA_ROOT, default 'Downloads'
    "download_cookies_path",  # absolute path to a Netscape cookies.txt file, optional
    "download_history_days",  # int, 0 = keep history forever (default)
    "transcode_enabled",  # '1' | '0', default '1'
    "transcode_audio_only",  # '1' | '0', default '0' — copy video, transcode audio only (lighter)
    "gamepad_enabled",  # '1' | '0', default '1'
    "gamepad_deadzone",  # float 0.0–0.5, default '0.20'
    "gamepad_haptic",  # '1' | '0', default '1'
    "gamepad_swap_sticks",  # '1' | '0', default '0' — swap left/right stick assignments
    "gamepad_mapping",  # JSON string, default '{}' (use built-in defaults)
    "fs_progress_zoom",  # int 5-50, zoom window % for fullscreen progress bar, default 20
    "gestures_overlay_seen",  # '1' | '0', one-shot touch-gesture discovery overlay flag
    "fpx_host",  # headset host name or IP, '' = handoff off (BL-144)
    "fpx_steam_gameid",  # FramePlayerX's 64-bit id for steam://rungameid/, '' = none
    "remote_player",  # 'fpx' (FramePlayerX, default) | 'deovr' (VideoFrameVR)
    "deovr_steam_gameid",  # VideoFrameVR's 64-bit id for steam://rungameid/, '' = none
    "stash_url",  # Stash base URL, '' = Stash integration off (FEAT-STASH)
    "stash_api_key",  # Stash API key, write-only: never returned (SECRET_SETTINGS)
    "stash_folder",  # folder Stash manages, relative to MEDIA_ROOT, default '[[_keep'
    "stash_path_prefix",  # that same folder as Stash sees it (path in Stash's container)
    "stash_identify",  # '1' | '0', identify videos on arrival in Stash, default '0'
    "stash_tag_identify",  # tag put on every arrival until David validates it (BL-153)
    "stash_tag_edit",  # tag of the videos kept to be edited (BL-153)
    "edited_folder",  # where an exported original goes, '' = `[[_edited` beside the Stash folder
}

_SETTINGS_DEFAULTS: dict[str, str] = {
    "pin_hash": "",
    "privacy_timeout": "10",
    "watched_threshold": "90",
    "home_folder": "",
    "sort_by": "date",
    "sort_dir": "desc",
    "gesture_enabled": "1",
    "gesture_seek": "1",
    "gesture_volume": "1",
    "gesture_brightness": "1",
    "gesture_doubletap": "1",
    "gesture_edge_pct": "20",
    "gesture_swipe_threshold": "15",
    "gesture_swipe_sensitivity": "medium",
    "seek_short": "10",
    "seek_medium": "30",
    "seek_long": "60",
    "seek_xlong": "120",
    "initial_sweep_seconds": "0",
    "download_folder": "Downloads",
    "download_cookies_path": "",
    "download_history_days": "0",
    "transcode_enabled": "1",
    "transcode_audio_only": "0",
    "gamepad_enabled": "1",
    "gamepad_deadzone": "0.20",
    "gamepad_haptic": "1",
    "gamepad_swap_sticks": "0",
    "gamepad_mapping": "{}",
    "fs_progress_zoom": "20",
    "gestures_overlay_seen": "0",
    # Installation flag, not a setting the user picks — declared here so it leaves
    # GET /api/settings as a decision rather than an oversight, the way BL-123 made
    # the secret exclusion explicit. Goes away with the BL-125 migration below.
    "vr_sbs_layout_reset_done": "0",
    "vr_fov_default_45_done": "0",
    # 45° and not 90°: this is the angle the display actually presents to each
    # eye, and it is what makes the depth of a 180° file correct. Measured by
    # David on 2026-09-22 against his XR glasses — at 90° the world looked giant
    # and distant, at 45° it looked right. See the setting's own description.
    "vr_fov": "45",
    "vr_convergence": "0",
    # BL-135: 0 is off. A trade, not an improvement — the centre keeps its true
    # depth and the edges buy width with theirs — so nobody gets it unasked.
    "vr_widen": "0",
    "vr_look_speed": "90",
    "vr_sbs_layout": "auto",
    "fpx_host": "",
    "fpx_steam_gameid": "",
    "remote_player": "fpx",
    "deovr_steam_gameid": "",
    "stash_url": "",
    "stash_api_key": "",
    "stash_folder": "[[_keep",  # STASH_DEFAULT_FOLDER, defined with the Stash code
    "stash_path_prefix": "",
    "stash_identify": "0",
    "stash_tag_identify": "Identify",
    "stash_tag_edit": "Edit",
    "edited_folder": "",
}


def _read_all_settings(conn: sqlite3.Connection) -> dict[str, str]:
    rows = conn.execute("SELECT key, value FROM settings").fetchall()
    result = dict(_SETTINGS_DEFAULTS)
    for row in rows:
        result[row["key"]] = row["value"]
    return result


def _write_setting(conn: sqlite3.Connection, key: str, value: str) -> None:
    conn.execute(
        "INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)",
        (key, value),
    )


class SettingsPayload(BaseModel):
    """All writeable settings in one payload. Fields absent from the request are left unchanged."""

    media_root: str | None = None
    pin: str | None = None  # raw PIN to hash; empty string = disable
    privacy_timeout: int | None = None
    watched_threshold: int | None = None
    home_folder: str | None = None
    sort_by: str | None = None
    sort_dir: str | None = None
    gesture_enabled: bool | None = None
    gesture_seek: bool | None = None
    gesture_volume: bool | None = None
    gesture_brightness: bool | None = None
    gesture_doubletap: bool | None = None
    gestures_overlay_seen: bool | None = None
    gesture_edge_pct: int | None = None
    gesture_swipe_threshold: int | None = None
    gesture_swipe_sensitivity: str | None = None
    seek_short: int | None = None
    seek_medium: int | None = None
    seek_long: int | None = None
    seek_xlong: int | None = None
    initial_sweep_seconds: int | None = Field(default=None, ge=0, le=7200)
    download_folder: str | None = None
    download_cookies_path: str | None = None
    download_history_days: int | None = Field(default=None, ge=0, le=3650)
    transcode_enabled: bool | None = None
    transcode_audio_only: bool | None = None
    gamepad_enabled: bool | None = None
    gamepad_deadzone: float | None = Field(default=None, ge=0.0, le=0.5)
    gamepad_haptic: bool | None = None
    gamepad_swap_sticks: bool | None = None
    gamepad_mapping: str | None = None  # raw JSON string
    fs_progress_zoom: int | None = Field(default=None, ge=5, le=50)
    vr_fov: int | None = Field(default=None, ge=30, le=120)
    vr_widen: int | None = Field(default=None, ge=0, le=100)
    vr_convergence: float | None = Field(default=None, ge=-3.0, le=3.0)
    vr_look_speed: int | None = Field(default=None, ge=10, le=360)
    vr_sbs_layout: str | None = None
    fpx_host: str | None = Field(default=None, max_length=253)
    fpx_steam_gameid: str | None = Field(default=None, max_length=20)
    remote_player: str | None = None
    deovr_steam_gameid: str | None = Field(default=None, max_length=20)
    stash_url: str | None = Field(default=None, max_length=2048)
    # Write-only: None leaves the stored key alone, "" clears it.
    stash_api_key: str | None = Field(default=None, max_length=512)
    stash_folder: str | None = Field(default=None, max_length=1024)
    stash_path_prefix: str | None = Field(default=None, max_length=2048)
    stash_identify: bool | None = None
    stash_tag_identify: str | None = Field(default=None, max_length=200)
    stash_tag_edit: str | None = Field(default=None, max_length=200)
    edited_folder: str | None = Field(default=None, max_length=1024)


# Settings rows that must never leave the server. `settings` is a generic key/value
# table and GET /api/settings returns it wholesale, so any secret parked there would
# ship to the frontend by default. Listing them here makes the exclusion a decision
# rather than an oversight — the download token is NOT among them, it is meant to be
# displayed so the bookmarklet can embed it.
SECRET_SETTINGS = frozenset({"pin_hash", SESSION_SECRET_SETTING, "stash_api_key"})


@app.get("/api/settings")
def get_settings():
    # Minted on first read so the frontend can always build a working bookmarklet.
    _get_or_create_download_token()
    with get_db() as conn:
        s = _read_all_settings(conn)
    result = {k: v for k, v in s.items() if k not in SECRET_SETTINGS}
    result["pin_set"] = bool(s.get("pin_hash"))
    # The Stash key is write-only: the page only learns whether one is stored.
    result["stash_api_key_set"] = bool(s.get("stash_api_key"))
    result["media_root"] = str(MEDIA_ROOT).replace("\\", "/")
    result["app_version"] = VERSION
    # Lets the UI word the restart confirmation correctly before calling /api/restart
    result["restart_supervised"] = _is_supervised()
    # Where downloads actually land. The setting is a free-text relative path and
    # the folder is created on demand, so a typo used to silently produce a folder
    # nobody could locate — the UI now shows the resolved path (BL-080).
    try:
        dl_dir = safe_path(s.get("download_folder", "Downloads"))
        result["download_folder_abs"] = str(dl_dir).replace("\\", "/")
        result["download_folder_exists"] = _is_dir(dl_dir)
    except HTTPException:
        result["download_folder_abs"] = ""
        result["download_folder_exists"] = False
    return result


# PIN hashing — scrypt with a random per-PIN salt. Parameters tuned for NAS
# hardware (N=2^14 ≈ 16 MiB working memory per check, fast enough for an
# occasional PIN entry). Stored format: "scrypt$<salt_hex>$<key_hex>".
_SCRYPT_N = 2**14
_SCRYPT_R = 8
_SCRYPT_P = 1
_SCRYPT_MAXMEM = 64 * 1024 * 1024


def _hash_pin(pin: str) -> str:
    salt = os.urandom(16)
    key = hashlib.scrypt(
        pin.encode(),
        salt=salt,
        n=_SCRYPT_N,
        r=_SCRYPT_R,
        p=_SCRYPT_P,
        dklen=32,
        maxmem=_SCRYPT_MAXMEM,
    )
    return f"scrypt${salt.hex()}${key.hex()}"


def _verify_pin(pin: str, stored: str) -> bool:
    """Verify a PIN against the stored hash. Supports the legacy unsalted
    SHA-256 format for transparent migration to scrypt."""
    if stored.startswith("scrypt$"):
        try:
            _, salt_hex, key_hex = stored.split("$", 2)
            salt = bytes.fromhex(salt_hex)
            expected = bytes.fromhex(key_hex)
        except (ValueError, IndexError):
            return False
        key = hashlib.scrypt(
            pin.encode(),
            salt=salt,
            n=_SCRYPT_N,
            r=_SCRYPT_R,
            p=_SCRYPT_P,
            dklen=len(expected),
            maxmem=_SCRYPT_MAXMEM,
        )
        return hmac.compare_digest(key, expected)
    # Legacy SHA-256 (no salt) — accepted only so the next successful login can
    # transparently upgrade it to scrypt.
    return hmac.compare_digest(hashlib.sha256(pin.encode()).hexdigest(), stored)


def _validate_cookies_path(path: str) -> None:
    """Validate a user-supplied cookies file path before it is stored.

    The path is later handed to yt-dlp as a ``cookiefile``; without validation any
    readable file (e.g. ``/etc/passwd``) could be pointed at the downloader. The
    path must be absolute, carry a ``.txt`` extension, exist as a file, and be
    readable. Raises HTTP 422 with an explicit message otherwise.
    """
    p = Path(path)
    if not p.is_absolute():
        raise HTTPException(status_code=422, detail="Cookies path must be absolute")
    if p.suffix.lower() != ".txt":
        raise HTTPException(status_code=422, detail="Cookies file must have a .txt extension")
    if not p.is_file():
        raise HTTPException(status_code=422, detail="Cookies file does not exist")
    if not os.access(p, os.R_OK):
        raise HTTPException(status_code=422, detail="Cookies file is not readable")


@app.post("/api/settings")
def update_settings(body: SettingsPayload, request: Request):
    fpx_host_to_check = ""
    with get_db() as conn:
        if body.media_root is not None:
            new_root = Path(body.media_root)
            if not new_root.is_dir():
                raise HTTPException(
                    status_code=404, detail="Path does not exist or is not a directory"
                )
            set_media_root(new_root)
            _write_setting(conn, "media_root", str(new_root))

        if body.pin is not None:
            if body.pin == "":
                _write_setting(conn, "pin_hash", "")
            else:
                _write_setting(conn, "pin_hash", _hash_pin(body.pin))

        if body.gamepad_mapping is not None:
            try:
                json.loads(body.gamepad_mapping)
            except (ValueError, TypeError) as exc:
                raise HTTPException(
                    status_code=422, detail="gamepad_mapping must be valid JSON"
                ) from exc

        # Empty string clears the setting; only validate a non-empty path.
        if body.download_cookies_path:
            _validate_cookies_path(body.download_cookies_path)

        _simple: list[tuple[str, object]] = [
            ("privacy_timeout", body.privacy_timeout),
            ("watched_threshold", body.watched_threshold),
            ("home_folder", body.home_folder),
            ("sort_by", body.sort_by),
            ("sort_dir", body.sort_dir),
            ("gesture_swipe_threshold", body.gesture_swipe_threshold),
            ("gesture_edge_pct", body.gesture_edge_pct),
            ("gesture_swipe_sensitivity", body.gesture_swipe_sensitivity),
            ("seek_short", body.seek_short),
            ("seek_medium", body.seek_medium),
            ("seek_long", body.seek_long),
            ("seek_xlong", body.seek_xlong),
            ("initial_sweep_seconds", body.initial_sweep_seconds),
            ("download_folder", body.download_folder),
            ("download_cookies_path", body.download_cookies_path),
            ("download_history_days", body.download_history_days),
            ("gamepad_deadzone", body.gamepad_deadzone),
            ("gamepad_mapping", body.gamepad_mapping),
            ("fs_progress_zoom", body.fs_progress_zoom),
            ("vr_fov", body.vr_fov),
            ("vr_widen", body.vr_widen),
            ("vr_convergence", body.vr_convergence),
            ("vr_look_speed", body.vr_look_speed),
        ]
        for key, val in _simple:
            if val is not None:
                _write_setting(conn, key, str(val))

        _bools: list[tuple[str, bool | None]] = [
            ("gesture_enabled", body.gesture_enabled),
            ("gesture_seek", body.gesture_seek),
            ("gesture_volume", body.gesture_volume),
            ("gesture_brightness", body.gesture_brightness),
            ("gesture_doubletap", body.gesture_doubletap),
            ("gestures_overlay_seen", body.gestures_overlay_seen),
            ("transcode_enabled", body.transcode_enabled),
            ("transcode_audio_only", body.transcode_audio_only),
            ("gamepad_enabled", body.gamepad_enabled),
            ("gamepad_haptic", body.gamepad_haptic),
            ("gamepad_swap_sticks", body.gamepad_swap_sticks),
        ]
        for key, val in _bools:
            if val is not None:
                _write_setting(conn, key, "1" if val else "0")

        # Validated separately: this one is an enum, and an unknown value would
        # leave the player computing the wrong aspect with no way to notice.
        if body.vr_sbs_layout is not None:
            if body.vr_sbs_layout not in ("auto", "half", "full"):
                raise HTTPException(status_code=422, detail="Invalid vr_sbs_layout")
            _write_setting(conn, "vr_sbs_layout", body.vr_sbs_layout)

        if body.fpx_host is not None:
            fpx_host = _validate_fpx_host_setting(body.fpx_host)
            # Checked only when it changes: the page sends the field on every
            # save, and a name that does not resolve can take seconds to fail.
            if fpx_host != _read_all_settings(conn).get("fpx_host", ""):
                fpx_host_to_check = fpx_host
            _write_setting(conn, "fpx_host", fpx_host)
        for key in ("fpx_steam_gameid", "deovr_steam_gameid"):
            gameid = getattr(body, key)
            if gameid is None:
                continue
            gameid = gameid.strip()
            if gameid and not gameid.isdigit():
                raise HTTPException(status_code=422, detail=f"{key} must be digits")
            _write_setting(conn, key, gameid)
        # An enum: an unknown value would silently pick the wrong close signal.
        if body.remote_player is not None:
            if body.remote_player not in REMOTE_PLAYERS:
                raise HTTPException(status_code=422, detail="remote_player must be fpx or deovr")
            _write_setting(conn, "remote_player", body.remote_player)

        stash_changed = False
        if body.stash_url is not None:
            new_url = _validate_stash_url(body.stash_url)
            old_url = (_read_all_settings(conn).get("stash_url") or "").strip().rstrip("/")
            # The key goes to stash_url and nowhere else: a new address without a
            # key typed with it would carry the stored key to it. Clear it instead.
            if new_url != old_url and body.stash_api_key is None:
                _write_setting(conn, "stash_api_key", "")
            _write_setting(conn, "stash_url", new_url)
            stash_changed = True
        if body.stash_api_key is not None:
            _write_setting(conn, "stash_api_key", body.stash_api_key.strip())
            stash_changed = True
        if body.stash_folder is not None:
            folder = _stash_norm_folder(body.stash_folder)
            if any(part in ("", ".", "..") for part in folder.split("/")):
                raise HTTPException(status_code=422, detail="stash_folder must be a relative path")
            _write_setting(conn, "stash_folder", folder)
            stash_changed = True
        if body.stash_path_prefix is not None:
            _write_setting(conn, "stash_path_prefix", body.stash_path_prefix.strip())
            stash_changed = True
        if body.stash_identify is not None:
            _write_setting(conn, "stash_identify", "1" if body.stash_identify else "0")
        for key, default in (("stash_tag_identify", "Identify"), ("stash_tag_edit", "Edit")):
            value = getattr(body, key)
            if value is not None:
                _write_setting(conn, key, " ".join(value.split()) or default)
        if body.edited_folder is not None:
            edited = _stash_norm_folder(body.edited_folder) if body.edited_folder.strip() else ""
            if edited and any(part in ("", ".", "..") for part in edited.split("/")):
                raise HTTPException(status_code=422, detail="edited_folder must be a relative path")
            _write_setting(conn, "edited_folder", edited)

        conn.commit()
    if stash_changed:
        _stash_invalidate()

    logger.info("settings updated: ip=%s", _client_ip(request))
    # Saved anyway, but worth telling the user: a setting the server will not be
    # able to use when it is needed. Resolved after the commit, so a slow DNS
    # answer never holds the database's write lock.
    warning = _fpx_host_warning(fpx_host_to_check)
    return {"ok": True, "warnings": [warning] if warning else []}


@app.post("/api/settings/check-pin")
def check_pin(body: dict, request: Request):
    """Returns {ok: true} if the supplied PIN matches, 401 otherwise."""
    pin = str(body.get("pin", ""))
    with get_db() as conn:
        s = _read_all_settings(conn)
    stored_hash = s.get("pin_hash", "")
    if not stored_hash:
        # No PIN set — always OK
        return {"ok": True}
    if _verify_pin(pin, stored_hash):
        # Transparently upgrade a legacy unsalted SHA-256 hash to scrypt.
        if not stored_hash.startswith("scrypt$"):
            with get_db() as conn:
                _write_setting(conn, "pin_hash", _hash_pin(pin))
                conn.commit()
        return {"ok": True}
    logger.warning("PIN check failed: ip=%s", _client_ip(request))
    raise HTTPException(status_code=401, detail="Wrong PIN")


@app.get("/api/media-info")
def media_info(path: str):
    file = safe_path(path)
    if not file.exists() or not is_video(file):
        raise HTTPException(status_code=404)
    return _read_media_info(file)


# Concurrent transcodes, capped like thumbnails (see THUMBNAIL_MAX_CONCURRENCY) and for
# the same reason, heavier here: a full transcode is a libx264 encode that lasts as long
# as playback. Two lets two devices play at once and absorbs the overlap of switching
# videos, before the previous stream has noticed its client left.
TRANSCODE_MAX_CONCURRENCY = int(os.environ.get("TRANSCODE_MAX_CONCURRENCY", "2"))
_transcode_slots = threading.BoundedSemaphore(TRANSCODE_MAX_CONCURRENCY)


class _TranscodeSlot:
    """One acquired transcode slot, released exactly once whichever path gets there first."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._held = True

    def release(self) -> None:
        with self._lock:
            if not self._held:
                return
            self._held = False
        _transcode_slots.release()


@app.get("/api/transcode")
def transcode_video(path: str, audio_only: bool = Query(False)):
    """Transcode to H.264/AAC on-the-fly for unsupported codecs (e.g. H.265).

    When audio_only=True, the video stream is copied as-is (no re-encode) and
    only audio is transcoded to AAC.  This is much lighter on the CPU but
    requires the browser to support the original video codec (e.g. HEVC on
    Chrome/Edge with hardware decoding).
    """
    file = safe_path(path)
    if not file.exists() or not is_video(file):
        raise HTTPException(status_code=404)
    if not FFMPEG_BIN:
        raise HTTPException(status_code=503, detail="FFmpeg not available")

    if audio_only:
        cmd = [
            FFMPEG_BIN,
            "-i",
            str(file),
            "-c:v",
            "copy",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-movflags",
            "frag_keyframe+empty_moov+faststart",
            "-f",
            "mp4",
            "pipe:1",
        ]
    else:
        cmd = [
            FFMPEG_BIN,
            "-i",
            str(file),
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-crf",
            "23",
            "-c:a",
            "aac",
            "-b:a",
            "128k",
            "-movflags",
            "frag_keyframe+empty_moov+faststart",
            "-f",
            "mp4",
            "pipe:1",
        ]

    if not _transcode_slots.acquire(blocking=False):
        raise HTTPException(status_code=503, detail="Transcoding service busy")
    slot = _TranscodeSlot()

    def iter_transcode():
        try:
            proc = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
            )
        except BaseException:
            slot.release()
            raise
        try:
            while True:
                chunk = proc.stdout.read(65536)
                if not chunk:
                    break
                yield chunk
        finally:
            # The client may be gone: closing stdout only stops ffmpeg if it is
            # writing at that moment, so stop it explicitly and never wait forever.
            proc.stdout.close()
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
            slot.release()

    stream = iter_transcode()
    # A client that disconnects before the first chunk leaves the generator unstarted,
    # and an unstarted generator never runs its finally: release the slot when the
    # generator itself is dropped.
    weakref.finalize(stream, slot.release)
    return StreamingResponse(
        stream,
        media_type="video/mp4",
        headers={"Cache-Control": "no-cache"},
    )


@app.get("/api/file")
def serve_file(path: str, request: Request):
    """Serve any media file (image, audio, PDF, video) with Range support."""
    file = safe_path(path)
    if not file.exists() or not file.is_file():
        raise HTTPException(status_code=404)

    file_size = file.stat().st_size
    mime_type = mimetypes.guess_type(str(file))[0] or "application/octet-stream"

    range_header = request.headers.get("range")
    if range_header:
        raw = range_header.strip()
        if not raw.lower().startswith("bytes="):
            raise HTTPException(status_code=416, detail="Range unit not supported")
        range_spec = raw[6:]  # strip "bytes="
        if "," in range_spec:
            raise HTTPException(status_code=416, detail="Multi-range not supported")
        try:
            lo, hi = range_spec.split("-", 1)
            if lo == "":
                # suffix range: bytes=-N  →  last N bytes
                suffix = int(hi)
                start = max(0, file_size - suffix)
                end = file_size - 1
            elif hi == "":
                # open-ended range: bytes=N-
                start = int(lo)
                end = file_size - 1
            else:
                start = int(lo)
                end = int(hi)
        except (ValueError, AttributeError):
            raise HTTPException(status_code=416, detail="Invalid Range header") from None
        if start < 0 or end >= file_size or start > end:
            raise HTTPException(status_code=416, detail="Range not satisfiable")
        chunk_size = end - start + 1

        def iter_range():
            with open(file, "rb") as f:
                f.seek(start)
                remaining = chunk_size
                while remaining > 0:
                    chunk = f.read(min(65536, remaining))
                    if not chunk:
                        break
                    yield chunk
                    remaining -= len(chunk)

        headers = {
            "Content-Range": f"bytes {start}-{end}/{file_size}",
            "Accept-Ranges": "bytes",
            "Content-Length": str(chunk_size),
            "Content-Type": mime_type,
        }
        return StreamingResponse(iter_range(), status_code=206, headers=headers)

    def iter_full_file():
        with open(file, "rb") as f:
            while chunk := f.read(65536):
                yield chunk

    return StreamingResponse(
        iter_full_file(),
        media_type=mime_type,
        headers={"Accept-Ranges": "bytes", "Content-Length": str(file_size)},
    )


@app.get("/api/gallery/list")
def gallery_list(path: str):
    """Return the ordered sequence of a gallery folder (own level only).

    Items are served by ``/api/file`` and shaped as ``{"path", "type"}``. The sequence
    contains images plus non-image *passengers* (``pdf``/``audio``/``archive``/``text``)
    at their ordered position; unsupported files are skipped.
    """
    folder = safe_path(path)
    if not folder.exists() or not folder.is_dir():
        raise HTTPException(status_code=404)
    items = [{"path": to_rel(p), "type": t} for p, t in gallery_sequence(folder)]
    return {"count": len(items), "items": items}


THUMBNAIL_WIDTH = 320
THUMBNAIL_TIMEOUT_SECONDS = 15
THUMBNAIL_MAX_BYTES = 50 * 1024 * 1024  # 50 MiB — reject oversized inputs for thumbnailing
# Hard cap on concurrent ffmpeg thumbnail processes. Spawning one ffmpeg per thumbnail
# could saturate a low-power NAS (and exhaust the threadpool); requests beyond the cap
# fail fast with 503 instead of piling up. The frontend serves browser-downscaled full
# images for the strip, so these endpoints are a lightweight fallback, not the hot path.
THUMBNAIL_MAX_CONCURRENCY = 2
_thumbnail_slots = threading.BoundedSemaphore(THUMBNAIL_MAX_CONCURRENCY)


def _ffmpeg_thumbnail(*, file: Path | None = None, data: bytes | None = None) -> bytes:
    """Generate a downscaled JPEG thumbnail via ffmpeg, from a file path or raw bytes
    (stdin). Shared by image and archive-image thumbnails. No cache.

    Guarded against resource exhaustion: oversized inputs are rejected (413) and the
    ffmpeg call is bounded by a timeout (504).
    """
    if not FFMPEG_BIN:
        raise HTTPException(status_code=503, detail="ffmpeg not available")
    if data is not None:
        if len(data) > THUMBNAIL_MAX_BYTES:
            raise HTTPException(status_code=413, detail="Input too large for thumbnailing")
    elif file is not None:
        try:
            if file.stat().st_size > THUMBNAIL_MAX_BYTES:
                raise HTTPException(status_code=413, detail="File too large for thumbnailing")
        except OSError:
            pass
    input_arg = str(file) if file is not None else "pipe:0"
    cmd = [FFMPEG_BIN, "-v", "error", "-i", input_arg]
    if file is not None:
        cmd.insert(1, "-nostdin")
    cmd += ["-vf", f"scale={THUMBNAIL_WIDTH}:-2", "-frames:v", "1", "-f", "mjpeg", "pipe:1"]
    if not _thumbnail_slots.acquire(blocking=False):
        raise HTTPException(status_code=503, detail="Thumbnail service busy")
    try:
        # cmd is a fixed flag list; only FFMPEG_BIN (resolved binary) and a safe_path-
        # validated file path / "pipe:0" vary. shell=False, no user-controlled tokens.
        completed = subprocess.run(  # nosemgrep: dangerous-subprocess-use-audit
            cmd,
            check=True,
            capture_output=True,
            shell=False,
            input=data,
            timeout=THUMBNAIL_TIMEOUT_SECONDS,
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=503, detail="ffmpeg not available") from exc
    except subprocess.TimeoutExpired as exc:
        raise HTTPException(status_code=504, detail="Thumbnail generation timed out") from exc
    except subprocess.CalledProcessError as exc:
        raise HTTPException(status_code=422, detail="Could not generate thumbnail") from exc
    finally:
        _thumbnail_slots.release()
    if not completed.stdout:
        raise HTTPException(status_code=422, detail="Empty thumbnail")
    return completed.stdout


@app.get("/api/thumbnail")
def thumbnail(path: str):
    """Return a small downscaled JPEG thumbnail for an image, generated on the fly
    via ffmpeg. No cache: the first gallery image is served full-size by /api/file
    immediately, and thumbnails are requested lazily by the client.
    """
    file = safe_path(path)
    if not file.exists() or not file.is_file():
        raise HTTPException(status_code=404)
    if not is_image(file):
        raise HTTPException(status_code=415, detail="Not an image")
    return Response(content=_ffmpeg_thumbnail(file=file), media_type="image/jpeg")


@app.get("/api/archive/list")
def archive_list(path: str):
    """Return ordered list of image names inside a ZIP/CBZ/CBR archive."""
    file = safe_path(path)
    if not file.exists() or not file.is_file():
        raise HTTPException(status_code=404)
    ext = file.suffix.lower()
    if ext in {".zip", ".cbz"}:
        try:
            with zipfile.ZipFile(file) as zf:
                names = sorted(
                    n
                    for n in zf.namelist()
                    if not n.endswith("/") and Path(n).suffix.lower() in IMAGE_EXTENSIONS
                )
        except zipfile.BadZipFile:
            if ext != ".cbz":
                raise HTTPException(
                    status_code=422, detail="Cannot read archive: File is not a zip file"
                ) from None
            ext = ".cbr"  # some CBZ files are RAR-encoded; fall through to RAR handler
        else:
            return {"count": len(names), "images": names}
    if ext == ".cbr":
        try:
            import rarfile  # noqa: PLC0415
        except ImportError:
            raise HTTPException(status_code=501, detail="rarfile not installed") from None
        try:
            with rarfile.RarFile(file) as rf:
                names = sorted(
                    n for n in rf.namelist() if Path(n).suffix.lower() in IMAGE_EXTENSIONS
                )
            return {"count": len(names), "images": names}
        except Exception as exc:
            raise HTTPException(status_code=422, detail=f"Cannot read CBR: {exc}") from exc
    raise HTTPException(status_code=415, detail="Unsupported archive format")


def _archive_image_bytes(file: Path, index: int) -> tuple[bytes, str]:
    """Return (bytes, mime) for the Nth image inside a ZIP/CBZ/CBR archive."""
    ext = file.suffix.lower()
    if ext in {".zip", ".cbz"}:
        try:
            with zipfile.ZipFile(file) as zf:
                names = sorted(
                    n
                    for n in zf.namelist()
                    if not n.endswith("/") and Path(n).suffix.lower() in IMAGE_EXTENSIONS
                )
                if index < 0 or index >= len(names):
                    raise HTTPException(status_code=404, detail="Image index out of range")
                name = names[index]
                return zf.read(name), (mimetypes.guess_type(name)[0] or "image/jpeg")
        except zipfile.BadZipFile:
            if ext != ".cbz":
                raise HTTPException(
                    status_code=422, detail="Cannot read archive: File is not a zip file"
                ) from None
            ext = ".cbr"  # some CBZ files are RAR-encoded; fall through to RAR handler
    if ext == ".cbr":
        try:
            import rarfile  # noqa: PLC0415
        except ImportError:
            raise HTTPException(status_code=501, detail="rarfile not installed") from None
        try:
            with rarfile.RarFile(file) as rf:
                names = sorted(
                    n for n in rf.namelist() if Path(n).suffix.lower() in IMAGE_EXTENSIONS
                )
                if index < 0 or index >= len(names):
                    raise HTTPException(status_code=404, detail="Image index out of range")
                name = names[index]
                return rf.read(name), (mimetypes.guess_type(name)[0] or "image/jpeg")
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(status_code=422, detail=f"Cannot read CBR: {exc}") from exc
    raise HTTPException(status_code=415, detail="Unsupported archive format")


@app.get("/api/archive/image")
def archive_image(path: str, index: int):
    """Extract and serve the Nth image from a ZIP/CBZ/CBR archive."""
    file = safe_path(path)
    if not file.exists() or not file.is_file():
        raise HTTPException(status_code=404)
    data, mime = _archive_image_bytes(file, index)
    return Response(content=data, media_type=mime)


@app.get("/api/archive/thumbnail")
def archive_thumbnail(path: str, index: int):
    """Return a downscaled thumbnail for the Nth image inside an archive (galleries
    and archives share one viewer with a thumbnail strip)."""
    file = safe_path(path)
    if not file.exists() or not file.is_file():
        raise HTTPException(status_code=404)
    data, _ = _archive_image_bytes(file, index)
    return Response(content=_ffmpeg_thumbnail(data=data), media_type="image/jpeg")


# ── Maintenance (logs & restart) ──────────────────────────────────────────────

_LOG_LEVEL_ORDER = {"DEBUG": 10, "INFO": 20, "WARNING": 30, "ERROR": 40, "CRITICAL": 50}
# Bytes read from the tail of the log file — enough for a few thousand lines
# without ever loading a full day of logs into memory.
_LOG_TAIL_BYTES = 1_000_000


def _line_level(line: str) -> str | None:
    """Level of a log line, or None for continuation lines (tracebacks)."""
    start = line.find("[")
    if start == -1:
        return None
    end = line.find("]", start)
    if end == -1:
        return None
    candidate = line[start + 1 : end]
    return candidate if candidate in _LOG_LEVEL_ORDER else None


def _read_log_tail(path: Path, lines: int, min_level: str | None) -> list[str]:
    """Last `lines` log lines, optionally filtered from `min_level` upwards.

    Continuation lines (stack traces) inherit the level of the line they
    follow, so a filtered ERROR keeps its traceback attached.
    """
    with open(path, "rb") as fh:
        fh.seek(0, os.SEEK_END)
        size = fh.tell()
        fh.seek(max(0, size - _LOG_TAIL_BYTES))
        raw = fh.read().decode("utf-8", errors="replace")
    all_lines = raw.splitlines()
    # A partial first line is likely truncated mid-record — drop it.
    if size > _LOG_TAIL_BYTES and all_lines:
        all_lines = all_lines[1:]

    if min_level:
        threshold = _LOG_LEVEL_ORDER.get(min_level.upper())
        if threshold is not None:
            kept: list[str] = []
            current = 0
            for line in all_lines:
                level = _line_level(line)
                if level is not None:
                    current = _LOG_LEVEL_ORDER[level]
                if current >= threshold:
                    kept.append(line)
            all_lines = kept

    return all_lines[-lines:]


@app.get("/api/logs")
def get_logs(
    lines: int = Query(500, ge=1, le=5000),
    level: str | None = None,
):
    """Tail of the application log file (most recent last).

    Returns `enabled: false` when file logging is off (LOG_DIR empty or the
    directory could not be created) — the frontend says so instead of showing
    an empty log.
    """
    if LOG_FILE is None or not LOG_FILE.exists():
        return {
            "enabled": False,
            "path": str(LOG_FILE) if LOG_FILE else "",
            "retention_days": LOG_RETENTION_DAYS,
            "lines": [],
        }
    try:
        tail = _read_log_tail(LOG_FILE, lines, level)
    except OSError as exc:
        raise HTTPException(status_code=500, detail=f"Could not read log file: {exc}") from exc
    return {
        "enabled": True,
        "path": str(LOG_FILE),
        "retention_days": LOG_RETENTION_DAYS,
        "lines": tail,
    }


class RestartRequest(BaseModel):
    force: bool = False  # restart even while a download is running


def _active_download_count() -> int:
    return sum(
        1
        for j in _jobs.values()
        if j.get("type") == "download" and j.get("status") not in _TERMINAL_DOWNLOAD_STATES
    )


def _is_supervised() -> bool:
    """Whether something will restart the process once it exits.

    Defaults to true inside a container (docker-compose sets
    `restart: unless-stopped`); override with RESTART_SUPERVISED=0/1.
    """
    override = os.environ.get("RESTART_SUPERVISED", "")
    if override:
        return override not in ("0", "false", "False")
    return Path("/.dockerenv").exists()


def _terminate_process() -> None:
    """Terminate the process so the supervisor can start a fresh one.

    Isolated in its own function so tests can replace it — calling it for real
    would kill the test runner.
    """
    os.kill(os.getpid(), signal.SIGTERM)


def _delayed_terminate(delay: float = 0.5) -> None:
    time.sleep(delay)
    _terminate_process()


@app.post("/api/restart")
def restart_app(request: Request, body: RestartRequest | None = None):
    """Stop the process; the container supervisor brings it back up.

    Answers *before* terminating so the client can start polling for the new
    instance. Hoard never restarts itself — outside a supervised container this
    endpoint simply shuts the application down.
    """
    force = bool(body and body.force)
    active = _active_download_count()
    if active and not force:
        raise HTTPException(
            status_code=409,
            detail=f"{active} download(s) in progress — pass force=true to restart anyway",
        )
    logger.info(
        "restart requested: ip=%s active_downloads=%d forced=%s",
        _client_ip(request),
        active,
        force,
    )
    threading.Thread(target=_delayed_terminate, daemon=True, name="restart").start()
    return {"ok": True, "supervised": _is_supervised()}


# ── HereSphere API (FEAT-HERESPHERE, BL-142 / BL-143) ─────────────────────────
# FramePlayerX on the Steam Frame plays VR video natively and already speaks the
# HereSphere JSON API. Exposing that API lets it browse Hoard's groups and report
# playback back into `progress`, with nothing to change on the player's side.
#
# The contract, as read in FramePlayerX's sources (v0.18):
#   - every request is a POST with a JSON body; credentials ride in the body AND as
#     HTTP Basic on every request to the source's origin, so require_basic_auth
#     needs no exception. No Sec-Fetch-* is sent, so reject_cross_site_writes lets
#     it through like curl.
#   - URLs in the documents are resolved against the URL the user typed. They are
#     emitted root-relative on purpose: behind the Synology reverse proxy the
#     backend is spoken to in plain HTTP and cannot tell which scheme and host the
#     client used, so an absolute URL built here could point the headset at the
#     wrong one.
#   - playback events carry the position in milliseconds and no duration.
HERESPHERE_PREFIX = "/heresphere"
HERESPHERE_SCENE_PREFIX = f"{HERESPHERE_PREFIX}/scene/"
HERESPHERE_EVENTS_PATH = f"{HERESPHERE_PREFIX}/events"

# Event codes, as FramePlayerX sends them.
HERESPHERE_EVENT_OPEN = 0
HERESPHERE_EVENT_PLAY = 1
HERESPHERE_EVENT_PAUSE = 2
HERESPHERE_EVENT_CLOSE = 3

# Bounds on what one library request may cost the NAS. The quick folders are
# walked on every library and scan request; a folder deep enough to hit the cap
# still lists, just not exhaustively.
HERESPHERE_GROUP_LIMIT = 200
HERESPHERE_RECENT_LIMIT = 50
HERESPHERE_FOLDER_SCAN_LIMIT = 1000


class HereSphereRequest(BaseModel):
    # FramePlayerX sends username/password in the body as well as in Basic auth.
    # Basic is what Hoard checks; the body fields are accepted and ignored.
    username: str | None = None
    password: str | None = None
    needsMediaSource: bool | None = None  # HereSphere field names are camelCase
    isFavorite: bool | None = None


class HereSphereEvent(BaseModel):
    id: str
    event: int
    time: float = 0.0  # milliseconds
    title: str | None = None
    username: str | None = None
    speed: float | None = None
    utc: float | None = None
    connectionKey: str | None = None


def _heresphere_id(rel: str) -> str:
    """Scene id: the relative path, base64url-encoded without padding.

    Stable and table-free, like `progress`, which is keyed by path: a file that is
    renamed or moved changes id, exactly as it changes progress row.
    """
    return base64.urlsafe_b64encode(rel.encode("utf-8")).decode("ascii").rstrip("=")


def _heresphere_file(scene_id: str) -> Path:
    """Resolve a scene id to a video under MEDIA_ROOT, or raise 404.

    Out-of-root, undecodable and non-video ids all give the same 404: to a
    HereSphere client they are one case, "no such scene".
    """
    try:
        rel = base64.urlsafe_b64decode(scene_id + "=" * (-len(scene_id) % 4)).decode("utf-8")
    except (ValueError, UnicodeDecodeError):
        raise HTTPException(status_code=404) from None
    if not rel or "\x00" in rel:
        raise HTTPException(status_code=404)
    try:
        file = safe_path(rel)
    except HTTPException:
        raise HTTPException(status_code=404) from None
    if not is_video(file) or not file.is_file():
        raise HTTPException(status_code=404)
    return file


def _heresphere_scene_url(rel: str) -> str:
    return f"{HERESPHERE_SCENE_PREFIX}{_heresphere_id(rel)}"


# ffprobe results, keyed by path and invalidated by size + mtime. A scene document
# needs the duration, and sometimes the dimensions, of a file nobody has played
# yet; probing it again every time the headset reopens the scene would cost one
# subprocess per request on a deliberately weak NAS.
_HERESPHERE_PROBE_MAX = 2048
_heresphere_probe_cache: dict[str, tuple[tuple[int, int], dict]] = {}
_heresphere_probe_lock = threading.Lock()


def _heresphere_probe(file: Path) -> dict:
    """Duration and dimensions of a video, or an empty dict when unreadable."""
    try:
        st = file.stat()
    except OSError:
        return {}
    key = to_rel(file)
    stamp = (st.st_size, st.st_mtime_ns)
    with _heresphere_probe_lock:
        cached = _heresphere_probe_cache.get(key)
    if cached and cached[0] == stamp:
        return cached[1]
    try:
        info = _read_media_info(file)
    except (HTTPException, OSError, ValueError) as exc:
        logger.info("heresphere: could not probe %s: %s", key, exc)
        info = {}
    video = info.get("video") or {}
    result = {
        "duration": info.get("duration"),
        "width": video.get("width"),
        "height": video.get("height"),
    }
    with _heresphere_probe_lock:
        if len(_heresphere_probe_cache) >= _HERESPHERE_PROBE_MAX:
            _heresphere_probe_cache.clear()
        _heresphere_probe_cache[key] = (stamp, result)
    return result


def _ratio_says_sbs180(width, height) -> bool:
    """Same rule as the web player's _vrRatioSaysSbs180: two square eyes side by
    side give exactly 2:1, at a width no flat video reaches."""
    if not width or not height:
        return False
    return abs(width / height - 2) < 0.02 and width >= 2048


def _heresphere_format(mode: str | None, name: str, probe) -> dict:
    """HereSphere projection fields for a file.

    The mode set for the file wins ('off' = not VR, 'flat' = 180° mono, 'sbs' =
    180° side-by-side), then the name, then the 2:1 shape — the same three clues,
    in the same order, as the web player. `probe` is called only when the first
    two say nothing, since it may cost an ffprobe.
    """
    if mode is None:
        if guess_vr_from_name(name):
            mode = "sbs"
        else:
            info = probe()
            mode = "sbs" if _ratio_says_sbs180(info.get("width"), info.get("height")) else "off"
    if mode == "sbs":
        return {"projection": "equirectangular", "stereo": "sbs", "fov": 180.0, "lens": "Linear"}
    if mode == "flat":
        return {"projection": "equirectangular", "stereo": "mono", "fov": 180.0, "lens": "Linear"}
    return {"projection": "perspective", "stereo": "mono"}


def _heresphere_threshold(conn) -> float:
    try:
        return float(_read_all_settings(conn).get("watched_threshold", "90"))
    except ValueError:
        return 90.0


def _walk_videos(folder: Path, limit: int) -> list[Path]:
    """Videos under `folder`, recursively, at most `limit` of them.

    Unreadable directories are skipped rather than failing the whole library:
    one locked folder must not empty the headset's view.
    """
    found: list[Path] = []

    def _onerror(exc: OSError) -> None:
        _warn_unreadable(Path(getattr(exc, "filename", "") or folder), exc)

    for dirpath, dirnames, filenames in os.walk(folder, onerror=_onerror):
        dirnames[:] = [d for d in dirnames if not d.startswith(".")]
        for name in filenames:
            if name.startswith("."):
                continue
            p = Path(dirpath) / name
            if is_video(p):
                found.append(p)
                if len(found) >= limit:
                    return found
    return found


def _heresphere_groups() -> list[tuple[str, list[str]]]:
    """The library as (group name, [relative paths]), empty groups dropped.

    Groups (PRD decision 3): in progress, recently watched, unwatched from the
    quick folders, then one group per quick folder. No "whole NAS" group: walking
    all of MEDIA_ROOT on every open would cost the NAS too much.
    """
    root = get_media_root()
    with get_db() as conn:
        threshold = _heresphere_threshold(conn)
        rows = conn.execute(
            "SELECT path, position, duration, watched FROM progress ORDER BY updated_at DESC"
        ).fetchall()
        folder_rows = conn.execute("SELECT path FROM quick_folders ORDER BY created_at").fetchall()

    def _exists(rel: str) -> bool:
        p = root / rel
        try:
            return is_video(p) and p.is_file()
        except OSError:
            return False

    progress_by_path = {row["path"]: row for row in rows}
    in_progress: list[str] = []
    recent: list[str] = []
    for row in rows:
        rel = row["path"]
        if not _exists(rel):
            continue
        pct = _watch_percent(row)
        # A row at 0 that is not watched is a file someone unmarked, not watched.
        if len(recent) < HERESPHERE_RECENT_LIMIT and (row["position"] > 0 or row["watched"]):
            recent.append(rel)
        if row["position"] > 0 and pct < threshold and len(in_progress) < HERESPHERE_GROUP_LIMIT:
            in_progress.append(rel)

    folder_groups: list[tuple[str, list[str]]] = []
    unwatched: list[tuple[float, str]] = []
    seen_unwatched: set[str] = set()
    for frow in folder_rows:
        folder = root / frow["path"]
        if not _is_dir(folder):
            continue
        rels = []
        for p in _walk_videos(folder, HERESPHERE_FOLDER_SCAN_LIMIT):
            try:
                rel = str(p.relative_to(root)).replace("\\", "/")
            except ValueError:
                continue
            rels.append(rel)
            row = progress_by_path.get(rel)
            if rel not in seen_unwatched and (
                row is None or (not row["watched"] and row["position"] <= 0)
            ):
                seen_unwatched.add(rel)
                try:
                    mtime = p.stat().st_mtime
                except OSError:
                    mtime = 0.0
                unwatched.append((mtime, rel))
        rels.sort(key=_natural_key)
        if rels:
            folder_groups.append((folder.name or frow["path"], rels))

    unwatched.sort(key=lambda t: t[0], reverse=True)
    groups = [
        ("En cours", in_progress),
        ("Récemment vus", recent),
        ("Non vus", [rel for _, rel in unwatched[:HERESPHERE_GROUP_LIMIT]]),
        *folder_groups,
    ]
    return [(name, rels) for name, rels in groups if rels]


@app.post(HERESPHERE_PREFIX)
def heresphere_library(body: HereSphereRequest | None = None):
    """HereSphere library: the URL the user enters in FramePlayerX."""
    return {
        "access": 1,
        "library": [
            {"name": name, "list": [_heresphere_scene_url(rel) for rel in rels]}
            for name, rels in _heresphere_groups()
        ],
    }


@app.post(f"{HERESPHERE_PREFIX}/scan")
def heresphere_scan(body: HereSphereRequest | None = None):
    """Details of every listed scene in one request, so the player does not have
    to open each scene document to draw its cards.

    No ffprobe here: the duration is given only when `progress` already knows it.
    """
    root = get_media_root()
    seen: set[str] = set()
    ordered: list[str] = []
    for _, rels in _heresphere_groups():
        for rel in rels:
            if rel not in seen:
                seen.add(rel)
                ordered.append(rel)
    with get_db() as conn:
        durations = {
            row["path"]: row["duration"]
            for row in conn.execute("SELECT path, duration FROM progress WHERE duration > 0")
        }
    scan = []
    for rel in ordered:
        p = root / rel
        entry = {
            "link": _heresphere_scene_url(rel),
            "title": p.stem,
            "isFavorite": False,
            "tags": [],
        }
        if durations.get(rel):
            entry["duration"] = durations[rel]  # seconds; FPX reads < 86400 as seconds
        try:
            entry["dateAdded"] = int(p.stat().st_mtime)
        except OSError:
            pass
        # FEAT-STASH: Stash's tags and rating for the videos it describes.
        extras = _stash_heresphere_extras(rel)
        for key in ("tags", "rating"):
            if key in extras:
                entry[key] = extras[key]
        scan.append(entry)
    return {"scanData": scan}


@app.post(f"{HERESPHERE_SCENE_PREFIX}{{scene_id}}")
def heresphere_scene(scene_id: str, body: HereSphereRequest | None = None):
    """One scene: title, duration, VR format and the media source.

    The media is the original file through /api/file, which already handles Range
    requests: FramePlayerX decodes HEVC and H.264 itself, so nothing is transcoded.
    """
    file = _heresphere_file(scene_id)
    rel = to_rel(file)
    with get_db() as conn:
        prow = conn.execute("SELECT duration FROM progress WHERE path = ?", (rel,)).fetchone()
        vrow = conn.execute("SELECT mode FROM vr_modes WHERE path = ?", (rel,)).fetchone()

    probed: dict | None = None

    def probe() -> dict:
        nonlocal probed
        if probed is None:
            probed = _heresphere_probe(file)
        return probed

    duration = prow["duration"] if prow and prow["duration"] else None
    if not duration:
        duration = probe().get("duration")
    fmt = _heresphere_format(vrow["mode"] if vrow else None, file.name, probe)

    try:
        st = file.stat()
        size, added = st.st_size, int(st.st_mtime)
    except OSError:
        size, added = None, None
    source: dict = {"url": f"/api/file?path={quote(rel, safe='')}"}
    if size:
        source["size"] = size
    if probed and probed.get("height"):
        source["height"] = source["resolution"] = probed["height"]
        if probed.get("width"):
            source["width"] = probed["width"]

    scene = {
        "access": 1,
        "title": file.stem,
        "media": [{"name": "Original", "sources": [source]}],
        "tags": [],
        "isFavorite": False,
        "eventServer": HERESPHERE_EVENTS_PATH,
        **fmt,
    }
    if duration:
        scene["duration"] = duration * 1000.0
    if added:
        scene["dateAdded"] = added
    # FEAT-STASH: thumbnails, tags, markers, rating and funscript from Stash.
    scene.update(_stash_heresphere_extras(rel))
    return scene


def _heresphere_event_rel(scene_url: str) -> Path:
    """The file an event's `id` (the scene URL, absolute as the player resolved
    it) designates, or 404."""
    path = unquote(urlparse(scene_url).path or "")
    marker = path.find(HERESPHERE_SCENE_PREFIX)
    if marker < 0:
        raise HTTPException(status_code=404)
    scene_id = path[marker + len(HERESPHERE_SCENE_PREFIX) :].strip("/")
    return _heresphere_file(scene_id)


@app.post(HERESPHERE_EVENTS_PATH)
def heresphere_event(body: HereSphereEvent):
    """Playback report: play, pause and close write the position to `progress`.

    The player sends no periodic tick, so the position arrives on pause, resume,
    seek and close. Open (0) carries nothing worth keeping. The "watched" rule is
    the web player's: past `watched_threshold` percent of the duration. The event
    has no duration, so it comes from `progress`, else from ffprobe.
    """
    file = _heresphere_event_rel(body.id)
    if body.event not in (
        HERESPHERE_EVENT_OPEN,
        HERESPHERE_EVENT_PLAY,
        HERESPHERE_EVENT_PAUSE,
        HERESPHERE_EVENT_CLOSE,
    ):
        raise HTTPException(status_code=400, detail="Unknown event")
    if body.event == HERESPHERE_EVENT_OPEN:
        return {"ok": True}
    rel = to_rel(file)
    position = max(0.0, body.time / 1000.0)

    def write(conn):
        row = conn.execute("SELECT duration FROM progress WHERE path = ?", (rel,)).fetchone()
        duration = row["duration"] if row and row["duration"] else None
        if not duration:
            duration = _heresphere_probe(file).get("duration") or 0.0
        _store_position(conn, rel, min(position, duration) if duration else position, duration)

    _record_progress(
        rel,
        write,
        final=body.event in (HERESPHERE_EVENT_PAUSE, HERESPHERE_EVENT_CLOSE),
    )
    return {"ok": True}


def _store_position(conn, rel: str, position: float, duration: float) -> None:
    """Write a position reported by an external player into `progress`.

    Shared by HereSphere events and the FramePlayerX handoff, both through
    _record_progress. The "watched" rule is the web player's: past
    `watched_threshold` percent of the duration.
    """
    threshold = _heresphere_threshold(conn)
    watched = 1 if duration and position / duration * 100 >= threshold else 0
    conn.execute(
        """
        INSERT INTO progress (path, position, duration, watched, updated_at)
        VALUES (?, ?, ?, ?, CURRENT_TIMESTAMP)
        ON CONFLICT(path) DO UPDATE SET
            position=excluded.position,
            duration=excluded.duration,
            watched=excluded.watched,
            updated_at=CURRENT_TIMESTAMP
        """,
        (rel, position, duration, watched),
    )


# ── Headset player handoff (FEAT-FPX-HANDOFF, BL-144) ────────────────────────
# Browse in Hoard, play in a native player on the Steam Frame: FramePlayerX (FPX)
# or VideoFrameVR, picked by the `remote_player` setting ('fpx' | 'deovr'). Both
# expose a DeoVR remote on TCP 23554, open to the LAN, no pairing:
#   - each message is a 4-byte little-endian length then UTF-8 JSON;
#   - the player sends {"path", "duration", "currentTime", "playbackSpeed",
#     "playerState"} (0 = playing, 1 = paused) on every change and at least every
#     second while playing;
#   - a client message with a `path` different from the open one opens it, then
#     the speed, the seek (`currentTime`) and play/pause are applied, in that
#     order — so one message opens a video at its resume point and plays it;
#   - the client sends a zero-length frame about every second (FPX_HEARTBEAT):
#     DeoVR drops a client after 3 s of silence. FPX ignores it.
# The two players disagree on how "nothing is open" is said:
#   - FPX ('fpx') sends a zero-length ping every second whatever its state, and
#     {} when nothing is open. Read in FPX's sources
#     (remotesojourner/frameplayerx, crates/fp-remote/src/deovr.rs, broadcast
#     loop) and measured against the headset on 2026-11-14.
#   - DeoVR, which VideoFrameVR follows ('deovr'), sends JSON while a video is
#     open and a zero-length frame when nothing is: it never sends {}. Per
#     DeoVR's remote-control documentation and its sample client
#     DeoVRRemoteControl.cs; reported by VideoFrameVR's author in
#     seaweeduk/VideoFrameVR#109.
# No traffic cue tells the two apart (an empty frame means "alive" to one and
# "closed" to the other), hence the setting. The backend holds the connection,
# not the page: the page is in Chromium, which the player has just pushed to the
# background. Internal names keep the `fpx` prefix of the first player.
REMOTE_PLAYERS = {"fpx": "FramePlayerX", "deovr": "VideoFrameVR"}
FPX_PORT = 23554
FPX_FILE_PATH = "/api/file"
# FPX may not be running yet: the page launches it through steam:// right before
# asking for the open, and it takes a few seconds to listen.
FPX_CONNECT_WINDOW = 20.0
FPX_CONNECT_ATTEMPT_TIMEOUT = 2.0
FPX_CONNECT_RETRY_DELAY = 0.5
# The page first asks without waiting (BL-146): if FPX already listens, it plays
# and no steam:// link is opened (SteamOS would answer "already running"). The
# whole probe stays under this budget, because the steam:// link that follows a
# miss must still be inside the click's user activation (a few seconds).
FPX_PROBE_TIMEOUT = 1.0
FPX_SAVE_INTERVAL = 10.0
FPX_READ_POLL = 0.5
# DeoVR drops a client after 3 s without a frame from it; one a second leaves room.
FPX_HEARTBEAT = 1.0
# The player sends at least a frame a second; this much silence means the headset
# is gone (asleep, off the network) without the connection having been closed.
FPX_SILENCE_TIMEOUT = 15.0
# How long FPX may take to report the video it was asked to open. Past this, the
# open failed (unreachable URL, unreadable file) and nothing is being played.
FPX_OPEN_TIMEOUT = 60.0
# A seek sent along with the open may land before the file is loaded; when the
# first report is still this far short of the resume point, the seek is sent again.
# Only short of it: past it means the seek held and playback has already moved on.
FPX_RESEEK_TOLERANCE = 5.0
FPX_MAX_FRAME = 1 << 20
# Long enough for a film paused overnight in the headset to still load its next
# range in the morning, short enough that a URL lifted from a log soon dies.
FPX_URL_TTL = 12 * 3600


def _fpx_file_key() -> bytes:
    """Key for the signed /api/file URLs, distinct from the session cookie's.

    Derived from the same secret and the same credentials, so rotating
    HOARD_SECRET_KEY or changing the password kills every URL handed to FPX too.
    """
    material = json.dumps(["fpx-file", HOARD_AUTH_USER, HOARD_AUTH_PASS], separators=(",", ":"))
    return hmac.new(_session_secret().encode("utf-8"), material.encode(), hashlib.sha256).digest()


def _fpx_file_signature(rel: str, exp: int) -> str:
    payload = json.dumps([rel, exp], separators=(",", ":")).encode("utf-8")
    digest = hmac.new(_fpx_file_key(), payload, hashlib.sha256).digest()
    return base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")


def _check_fpx_file_signature(params) -> bool:
    """Whether the query carries a valid, unexpired signature for its `path`.

    Each parameter must appear exactly once: with two `path` values, the one
    checked here and the one the route serves could differ.
    """
    values = {}
    for name in ("path", "exp", "sig"):
        got = params.getlist(name)
        if len(got) != 1:
            return False
        values[name] = got[0]
    try:
        exp = int(values["exp"])
    except ValueError:
        return False
    if exp <= int(time.time()):
        return False
    return hmac.compare_digest(values["sig"], _fpx_file_signature(values["path"], exp))


def _fpx_signed_url(origin: str, rel: str) -> tuple[str, str]:
    """Absolute URL FPX can fetch the file from without credentials, and its sig."""
    exp = int(time.time()) + FPX_URL_TTL
    sig = _fpx_file_signature(rel, exp)
    query = f"path={quote(rel, safe='')}&exp={exp}&sig={sig}"
    return f"{origin}{FPX_FILE_PATH}?{query}", sig


_FPX_HOST_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9.\-]*[A-Za-z0-9])?$|^[0-9A-Fa-f:]+$")


def _is_lan_address(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    """RFC 1918, link-local, loopback, CGN, IPv6 ULA — never a public address."""
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    if ip.is_multicast or ip.is_unspecified:
        return False
    return ip.is_loopback or ip.is_link_local or any(ip in net for net in _PRIVATE_NETWORKS)


def _validate_fpx_host_setting(value: str) -> str:
    """A bare host name or IP — no scheme, no port, no path. '' turns the handoff off.

    A literal IP is checked for privacy here; a name can only be checked once
    resolved, which _fpx_addresses does at every play.
    """
    host = value.strip()
    if not host:
        return ""
    if not _FPX_HOST_RE.match(host):
        raise HTTPException(status_code=422, detail="fpx_host must be a bare host name or IP")
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return host
    if not _is_lan_address(ip):
        raise HTTPException(status_code=422, detail="fpx_host must be on the local network")
    return host


def _fpx_host_warning(host: str) -> str | None:
    """Why the server will not be able to reach *host*, checked at save time.

    The setting is saved anyway: the name may resolve later, or the headset may
    be off. But a NAS that resolves names through a public DNS never knows the
    router's local names (.lan, .local), and the handoff then fails at every
    play with nothing on screen to say why.
    """
    if not host:
        return None
    try:
        ipaddress.ip_address(host)
        return None  # a literal IP, already checked by _validate_fpx_host_setting
    except ValueError:
        pass
    try:
        addrs = _resolve_host(host)
    except OSError as exc:
        logger.warning("fpx: saved fpx_host %s does not resolve (%s)", host, _fpx_error(exc))
        return f"le serveur ne résout pas {host}, mets l'adresse IP du casque"
    if not addrs or not all(_is_lan_address(ipaddress.ip_address(a)) for a in addrs):
        logger.warning("fpx: saved fpx_host %s resolves off the local network", host)
        return f"{host} ne pointe pas sur le réseau local, mets l'adresse IP du casque"
    return None


def _fpx_addresses(host: str, player: str) -> list[str]:
    """Resolve the headset and refuse anything off the local network.

    Every resolved address must be local, and the connection then goes to those
    addresses, not to the name: resolving again at connect time would let a
    name that changed in between point the NAS somewhere else.
    """
    try:
        addrs = _resolve_host(host)
    except OSError as exc:
        logger.warning("fpx: %s does not resolve from the server (%s)", host, _fpx_error(exc))
        raise HTTPException(
            status_code=502, detail=f"{player} introuvable : {host} ne se résout pas"
        ) from None
    if not addrs or not all(_is_lan_address(ipaddress.ip_address(a)) for a in addrs):
        logger.warning("fpx: %s resolves off the local network (%s)", host, ", ".join(addrs))
        raise HTTPException(
            status_code=400,
            detail=f"{player} refusé : {host} n'est pas sur le réseau local",
        )
    return addrs


def _fpx_error(exc: BaseException) -> str:
    """The class and message of a network error, for the log: the class is what
    tells a refused port (nothing listens) from a timeout (nothing answers)."""
    return f"{type(exc).__name__}: {exc}"


def _fpx_probe(host: str, player: str) -> socket.socket:
    """One connection attempt, bounded by FPX_PROBE_TIMEOUT over all addresses.

    A miss is the expected answer when FPX is not running, not a fault: it is
    logged at info level and answered 503, which the page reads as "launch FPX,
    then ask again with the retry window". Resolution and LAN errors keep their
    own codes (502, 400), so the page never launches FPX on a bad setting.
    """
    addrs = _fpx_addresses(host, player)
    deadline = time.monotonic() + FPX_PROBE_TIMEOUT
    last_error: OSError | None = None
    for addr in addrs:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        try:
            sock = socket.create_connection((addr, FPX_PORT), timeout=remaining)
        except OSError as exc:
            last_error = exc
            continue
        # What is left of the probe budget may be milliseconds: the open command
        # that follows gets the same timeout as after a waiting connect.
        sock.settimeout(FPX_CONNECT_ATTEMPT_TIMEOUT)
        return sock
    logger.info(
        "fpx: not running on %s:%d (probe of %s, %s)",
        host,
        FPX_PORT,
        ", ".join(addrs),
        _fpx_error(last_error) if last_error else "out of time",
    )
    raise HTTPException(status_code=503, detail=f"{player} ne tourne pas sur {host}:{FPX_PORT}")


def _fpx_connect(host: str, player: str) -> socket.socket:
    addrs = _fpx_addresses(host, player)
    deadline = time.monotonic() + FPX_CONNECT_WINDOW
    last_error: OSError | None = None
    while True:
        for addr in addrs:
            try:
                return socket.create_connection(
                    (addr, FPX_PORT), timeout=FPX_CONNECT_ATTEMPT_TIMEOUT
                )
            except OSError as exc:
                last_error = exc
                continue
        if time.monotonic() >= deadline:
            logger.warning(
                "fpx: cannot connect to %s:%d (tried %s for %.1fs, last error %s)",
                host,
                FPX_PORT,
                ", ".join(addrs),
                FPX_CONNECT_WINDOW,
                _fpx_error(last_error) if last_error else "none",
            )
            raise HTTPException(
                status_code=502, detail=f"{player} injoignable sur {host}:{FPX_PORT}"
            )
        time.sleep(FPX_CONNECT_RETRY_DELAY)


def _fpx_frame(message: dict) -> bytes:
    payload = json.dumps(message, separators=(",", ":")).encode("utf-8")
    return len(payload).to_bytes(4, "little") + payload


def _fpx_resume_position(rel: str) -> float:
    """Where the web player would resume: the saved position, unless watched."""
    with get_db() as conn:
        row = conn.execute(
            "SELECT position, duration, watched FROM progress WHERE path = ?", (rel,)
        ).fetchone()
        if not row:
            return 0.0
        if _watch_percent(row) >= _heresphere_threshold(conn):
            return 0.0
    return max(0.0, float(row["position"] or 0.0))


class _FpxSession:
    """One playback handed to the headset player: the connection, and its reports.

    A reader thread follows the player's reports, writes the position to
    `progress` every FPX_SAVE_INTERVAL seconds, on pause and when the session
    ends, and sends the heartbeat. It ends when the player reports nothing open
    ({} for FPX, an empty frame for DeoVR), another video, or drops the
    connection; when the page abandons it ("Reprendre ici"); or when a new play
    replaces it.
    """

    def __init__(
        self,
        rel: str,
        url: str,
        sig: str,
        resume: float,
        sock: socket.socket,
        player: str = "fpx",
    ):
        self.id = uuid.uuid4().hex[:12]
        self.rel = rel
        self.url = url
        self.sig = sig
        self.resume = resume
        self.sock = sock
        self.player = player  # a REMOTE_PLAYERS key: which dialect closes the session
        self.lock = threading.Lock()
        self.state = "opening"  # opening | playing | paused | ended
        self.reason: str | None = None
        self.position = resume
        self.duration = 0.0
        self.opened = False
        self._reseeked = False
        now = time.monotonic()
        self._last_save = now
        self._started = now
        self._last_frame = now
        self._last_heartbeat = now  # the open has just been sent
        self.thread = threading.Thread(target=self._run, name=f"fpx-{self.id}", daemon=True)

    def start(self) -> None:
        self.thread.start()

    def snapshot(self) -> dict:
        with self.lock:
            return {
                "active": self.state != "ended",
                "id": self.id,
                "path": self.rel,
                "name": Path(self.rel).name,
                "state": self.state,
                "reason": self.reason,
                "position": round(self.position, 1),
                "duration": round(self.duration, 1),
            }

    def stop(self, reason: str) -> None:
        self._finish(reason)

    def _save(self, final: bool = False) -> None:
        """Write the last reported position. Caller holds self.lock.

        `final` on pause and at the end: Stash gets the position at once."""
        self._last_save = time.monotonic()
        if not self.opened or self.duration <= 0:
            return
        position = min(max(0.0, self.position), self.duration)
        duration = self.duration
        try:
            _record_progress(
                self.rel,
                lambda conn: _store_position(conn, self.rel, position, duration),
                final=final,
            )
        except sqlite3.Error:
            logger.exception("fpx: could not save the position of %s", self.rel)

    def _finish(self, reason: str) -> None:
        with self.lock:
            if self.state == "ended":
                return
            self._save(final=True)
            self.state = "ended"
            self.reason = reason
        logger.info("fpx: session %s for %s ended (%s)", self.id, self.rel, reason)
        try:
            self.sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        self.sock.close()

    def _on_message(self, message: dict) -> None:
        path = message.get("path")
        ours = isinstance(path, str) and self.sig in path
        reseek = None
        with self.lock:
            if self.state == "ended":
                return
            if not ours:
                # Until the player reports our video, "nothing open" or another
                # path is its state from before the open, not an answer to it.
                if not self.opened:
                    return
                end_reason = "replaced" if path else "closed"
            else:
                end_reason = None
                self.opened = True
                duration = _safe_float(message.get("duration"))
                if duration and duration > 0:
                    self.duration = duration
                current = _safe_float(message.get("currentTime"))
                if current is not None and current >= 0:
                    self.position = current
                was_playing = self.state == "playing"
                self.state = "paused" if message.get("playerState") == 1 else "playing"
                if not self._reseeked and self.duration > 0:
                    self._reseeked = True
                    if self.position < self.resume - FPX_RESEEK_TOLERANCE:
                        reseek = self.resume
                        self.position = self.resume
                paused_now = was_playing and self.state == "paused"
                if paused_now or time.monotonic() - self._last_save >= FPX_SAVE_INTERVAL:
                    self._save(final=paused_now)
        if end_reason:
            self._finish(end_reason)
        elif reseek is not None:
            # No `path`: a path FPX normalised differently would reopen the file.
            try:
                self.sock.sendall(_fpx_frame({"currentTime": reseek}))
            except OSError:
                self._finish("disconnected")

    def _read_frames(self, buf: bytes) -> tuple[bytes, bool]:
        """Handle every complete frame in buf; return the rest and False on a bad frame."""
        while len(buf) >= 4:
            size = int.from_bytes(buf[:4], "little")
            if size > FPX_MAX_FRAME:
                return b"", False
            if len(buf) < 4 + size:
                break
            payload, buf = buf[4 : 4 + size], buf[4 + size :]
            if not payload:
                # FPX: a keep-alive ping, sent whatever its state. DeoVR: nothing
                # is open, the same news as FPX's {} (see the section's header).
                if self.player == "deovr":
                    self._on_message({})
                continue
            try:
                message = json.loads(payload)
            except (ValueError, UnicodeDecodeError):
                continue
            if isinstance(message, dict):
                self._on_message(message)
        return buf, True

    def _run(self) -> None:
        buf = b""
        self.sock.settimeout(FPX_READ_POLL)
        while self.state != "ended":
            try:
                chunk = self.sock.recv(65536)
            except TimeoutError:
                chunk = None
            except OSError:
                self._finish("disconnected")
                return
            now = time.monotonic()
            if chunk == b"":
                self._finish("disconnected")
                return
            if chunk:
                self._last_frame = now
                buf, ok = self._read_frames(buf + chunk)
                if not ok:
                    self._finish("disconnected")
                    return
            if now - self._last_frame > FPX_SILENCE_TIMEOUT:
                self._finish("disconnected")
                return
            if not self.opened and now - self._started > FPX_OPEN_TIMEOUT:
                self._finish("not_opened")
                return
            if now - self._last_heartbeat >= FPX_HEARTBEAT:
                self._last_heartbeat = now
                try:
                    self.sock.sendall(b"\x00\x00\x00\x00")
                except OSError:
                    self._finish("disconnected")
                    return
            with self.lock:
                if (
                    self.state != "ended"
                    and self.opened
                    and now - self._last_save >= FPX_SAVE_INTERVAL
                ):
                    self._save()


_fpx_lock = threading.Lock()
_fpx_session: _FpxSession | None = None


class FpxPlayRequest(BaseModel):
    path: str
    # The page's own origin. The backend is spoken to in plain HTTP behind the
    # reverse proxy and cannot tell which scheme and host the headset uses to
    # reach it; the page in the headset's browser can.
    origin: str = Field(max_length=300)
    # False: a single bounded attempt (FPX_PROBE_TIMEOUT), 503 if FPX is not
    # listening. True: retry for FPX_CONNECT_WINDOW while FPX starts (BL-146).
    wait: bool = True


def _fpx_origin(origin: str) -> str:
    parsed = urlparse(origin)
    if (
        parsed.scheme not in ("http", "https")
        or not parsed.netloc
        or "@" in parsed.netloc
        or parsed.path not in ("", "/")
        or parsed.query
        or parsed.fragment
    ):
        raise HTTPException(status_code=422, detail="origin must be http(s)://host[:port]")
    return f"{parsed.scheme}://{parsed.netloc}"


@app.post("/api/fpx/play")
def fpx_play(body: FpxPlayRequest):
    """Open a video in the headset player at its resume point and follow the playback."""
    global _fpx_session
    file = safe_path(body.path)
    if not is_video(file) or not file.is_file():
        raise HTTPException(status_code=404)
    origin = _fpx_origin(body.origin)
    with get_db() as conn:
        settings = _read_all_settings(conn)
    host = settings.get("fpx_host", "").strip()
    player_key = settings.get("remote_player", "fpx")
    if player_key not in REMOTE_PLAYERS:
        player_key = "fpx"
    player = REMOTE_PLAYERS[player_key]
    if not host:
        logger.warning("fpx: play requested but fpx_host is not set")
        raise HTTPException(status_code=409, detail=f"{player} n'est pas configuré (fpx_host)")
    rel = to_rel(file)
    resume = _fpx_resume_position(rel)
    url, sig = _fpx_signed_url(origin, rel)
    sock = _fpx_connect(host, player) if body.wait else _fpx_probe(host, player)
    try:
        sock.sendall(_fpx_frame({"path": url, "currentTime": resume, "playerState": 0}))
    except OSError as exc:
        sock.close()
        # The frame carries the signed URL: log the failure, never the frame.
        logger.warning(
            "fpx: connected to %s:%d but the open command failed (%s)",
            host,
            FPX_PORT,
            _fpx_error(exc),
        )
        raise HTTPException(
            status_code=502, detail=f"{player} injoignable sur {host}:{FPX_PORT}"
        ) from None
    session = _FpxSession(rel, url, sig, resume, sock, player_key)
    with _fpx_lock:
        previous, _fpx_session = _fpx_session, session
    if previous is not None:
        previous.stop("replaced")
    session.start()
    logger.info(
        "fpx: opening %s in %s on %s at %.1fs (session %s)",
        rel,
        player,
        host,
        resume,
        session.id,
    )
    return session.snapshot()


@app.get("/api/fpx/status")
def fpx_status():
    with _fpx_lock:
        session = _fpx_session
    if session is None:
        return {"active": False, "id": None, "state": None}
    return session.snapshot()


@app.post("/api/fpx/stop")
def fpx_stop():
    """Abandon the follow-up ("Reprendre ici"): save the position, drop the link.

    FPX is left as it is: the page has come back to the front, and what the
    headset shows behind it is not the page's to decide.
    """
    with _fpx_lock:
        session = _fpx_session
    if session is None:
        return {"active": False, "id": None, "state": None}
    session.stop("stopped")
    return session.snapshot()


# ── Stash (FEAT-STASH, BL-147 to BL-150) ─────────────────────────────────────
# Hoard sorts and plays; Stash keeps and describes. David sorts his downloads
# with the quick folders, and everything Hoard puts into the Stash folder
# (`[[_keep` by default) is declared to Stash, which describes it; Hoard shows
# what Stash knows about those videos and copies its playback progress there.
#
# Stash is spoken to through its GraphQL API (`/graphql`), the key in the
# `ApiKey` header. The browser never talks to Stash: the backend makes every
# request and serves Stash's generated media through a proxy, so the key never
# leaves the server.
#
# Paths: Stash and Hoard run in different containers and see the same folder
# under different names. `stash_folder` is the folder relative to MEDIA_ROOT,
# `stash_path_prefix` the same folder as Stash sees it; a path is translated by
# swapping one prefix for the other.
#
# The folder name starts with `[[`. `[` opens a character class in a regular
# expression, so every path sent to Stash as a regex is escaped
# (_stash_regex_escape), and every scene Stash returns is checked against the
# exact path before it is believed.
STASH_TIMEOUT = 5.0
STASH_MEDIA_TIMEOUT = 15.0
STASH_SCAN_TIMEOUT = 600.0
STASH_JOB_POLL = 1.0
STASH_SYNC_INTERVAL = 30.0
STASH_FOLDER_CACHE_TTL = 180.0
# After a failed read, list and HereSphere decorations skip Stash for this long:
# a Stash that is down must not cost every folder opening a timeout.
STASH_DOWN_BACKOFF = 30.0
STASH_MAX_RESPONSE = 32 * 1024 * 1024
STASH_DEFAULT_FOLDER = "[[_keep"
STASH_MEDIA_PREFIX = "/api/stash/scene/"
STASH_MEDIA_KINDS = frozenset(
    {"screenshot", "preview", "webp", "vtt/thumbs", "vtt/sprite", "vtt/chapter", "funscript"}
)
_STASH_SCENE_ID_RE = re.compile(r"^[0-9]{1,18}$")
# Mirrors HereSphere's own prefixes, so the headset groups them in its tag list.
_STASH_MARKER_SPAN = 20.0  # seconds a marker lasts when the next one does not end it

_STASH_SCENE_FIELDS = """
  id title rating100 interactive play_count o_counter resume_time
  files { id path duration }
  studio { name }
  performers { name }
  tags { id name }
  scene_markers { id title seconds primary_tag { name } }
"""


class StashError(Exception):
    """Stash could not answer: unreachable, refused, or not a GraphQL answer."""


class _StashNoRedirect(urllib.request.HTTPRedirectHandler):
    """Refuse redirects: urllib would carry the ApiKey header to wherever the
    redirect points, and the key goes to `stash_url` and nowhere else."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise StashError(f"redirected to {newurl}; refused, the API key only goes to stash_url")


_stash_opener = urllib.request.build_opener(_StashNoRedirect)


def _stash_norm_folder(value: str | None) -> str:
    folder = (value or "").strip().replace("\\", "/").strip("/")
    return folder or STASH_DEFAULT_FOLDER


def _stash_config() -> dict | None:
    """Stash settings, or None while `stash_url` is empty (the feature is off)."""
    with get_db() as conn:
        s = _read_all_settings(conn)
    url = (s.get("stash_url") or "").strip().rstrip("/")
    if not url:
        return None
    prefix = (s.get("stash_path_prefix") or "").strip()
    if len(prefix) > 1:
        prefix = prefix.rstrip("/\\")
    return {
        "url": url,
        "key": s.get("stash_api_key") or "",
        "folder": _stash_norm_folder(s.get("stash_folder")),
        "prefix": prefix,
        "identify": s.get("stash_identify") == "1",
        "tag_identify": (s.get("stash_tag_identify") or "").strip() or "Identify",
        "tag_edit": (s.get("stash_tag_edit") or "").strip() or "Edit",
        "edited": _edited_folder(s),
    }


def _edited_folder(s: dict) -> str:
    """Where an exported original goes (BL-153): the `edited_folder` setting, or
    `[[_edited` beside the Stash folder (`downloads/[[_edited` for `downloads/[[_keep`)."""
    edited = (s.get("edited_folder") or "").strip().strip("/")
    if edited:
        return edited
    folder = _stash_norm_folder(s.get("stash_folder"))
    parent = folder.rsplit("/", 1)[0] if "/" in folder else ""
    return f"{parent}/[[_edited" if parent else "[[_edited"


def _stash_in_folder(rel: str, folder: str) -> bool:
    return rel == folder or rel.startswith(folder + "/")


def _stash_contains_folder(rel: str, folder: str) -> bool:
    """Whether `rel` is the Stash folder itself or one of its ancestors."""
    rel = "" if rel in ("", ".") else rel
    return rel == "" or folder == rel or folder.startswith(rel + "/")


def _stash_sep(cfg: dict) -> str:
    """Stash's path separator, read off the prefix: a Stash on Windows writes `\\`."""
    prefix = cfg["prefix"]
    return "\\" if "\\" in prefix and "/" not in prefix else "/"


def _stash_path_for(rel: str, cfg: dict) -> str | None:
    """Hoard relative path -> the same file as Stash sees it, or None."""
    if not cfg["prefix"] or not _stash_in_folder(rel, cfg["folder"]):
        return None
    tail = rel[len(cfg["folder"]) :]
    return cfg["prefix"] + tail.replace("/", _stash_sep(cfg))


def _hoard_rel_for(stash_path: str, cfg: dict) -> str | None:
    """A path as Stash reports it -> Hoard relative path, or None outside the folder."""
    prefix = cfg["prefix"]
    if not prefix:
        return None
    sep = _stash_sep(cfg)
    if stash_path == prefix:
        return cfg["folder"]
    if not stash_path.startswith(prefix + sep):
        return None
    return cfg["folder"] + stash_path[len(prefix) :].replace(sep, "/")


def _stash_regex_escape(text: str) -> str:
    """Escape every ASCII punctuation character, `[` above all.

    Stash matches path filters with Go's RE2, where a backslash before any
    non-alphanumeric ASCII character means that character literally — so this
    is safe for every character a path may hold, and the folder `[[_keep` stops
    being a character class.
    """
    return "".join("\\" + c if c.isascii() and not c.isalnum() else c for c in text)


def _stash_warn(cfg: dict | None, what: str, exc: BaseException) -> None:
    url = cfg["url"] if cfg else "?"
    logger.warning("stash: %s failed (%s): %s", what, url, exc)


def _stash_request(cfg: dict, url: str, *, data: bytes | None = None, headers=None, timeout):
    req = urllib.request.Request(url, data=data, method="POST" if data is not None else "GET")
    for name, value in (headers or {}).items():
        req.add_header(name, value)
    if cfg["key"]:
        req.add_header("ApiKey", cfg["key"])
    return _stash_opener.open(req, timeout=timeout)


def _stash_gql(cfg: dict, query: str, variables: dict | None = None, timeout=STASH_TIMEOUT):
    """Run one GraphQL request against Stash; return its `data`, or raise StashError."""
    body = json.dumps({"query": query, "variables": variables or {}}).encode("utf-8")
    try:
        with _stash_request(
            cfg,
            cfg["url"] + "/graphql",
            data=body,
            headers={"Content-Type": "application/json", "Accept": "application/json"},
            timeout=timeout,
        ) as resp:
            raw = resp.read(STASH_MAX_RESPONSE)
    except StashError:
        raise
    except urllib.error.HTTPError as exc:
        if exc.code in (401, 403):
            raise StashError(f"HTTP {exc.code}: Stash refused the API key") from None
        raise StashError(f"HTTP {exc.code} from {cfg['url']}/graphql") from None
    except (urllib.error.URLError, OSError, ValueError) as exc:
        reason = getattr(exc, "reason", None) or exc
        raise StashError(f"unreachable: {reason}") from None
    try:
        data = json.loads(raw)
    except ValueError:
        raise StashError("the answer is not GraphQL (not JSON): is stash_url right?") from None
    if not isinstance(data, dict) or ("data" not in data and "errors" not in data):
        raise StashError("the answer is not GraphQL: is stash_url right?")
    if data.get("errors"):
        messages = "; ".join(
            str(e.get("message", e)) if isinstance(e, dict) else str(e) for e in data["errors"]
        )
        raise StashError(f"GraphQL error: {messages}")
    return data.get("data") or {}


def _stash_version(cfg: dict) -> str:
    data = _stash_gql(cfg, "query { version { version } }")
    return ((data.get("version") or {}).get("version")) or "?"


def _stash_require(cfg: dict) -> None:
    """Refuse a file operation in the Stash folder unless Stash can take part.

    Moving or deleting there goes through Stash so it keeps its metadata; if
    Stash cannot be reached, nothing moves rather than half of it.
    """
    if not cfg["prefix"]:
        raise HTTPException(
            status_code=503,
            detail={
                "code": "stash_unavailable",
                "message": "Stash : le chemin du dossier vu par Stash n'est pas réglé",
            },
        )
    try:
        _stash_version(cfg)
    except StashError as exc:
        _stash_warn(cfg, "check before a file operation", exc)
        raise HTTPException(
            status_code=503,
            detail={"code": "stash_unavailable", "message": f"Stash injoignable : {exc}"},
        ) from None


# ── Reads ────────────────────────────────────────────────────────────────────
_stash_lock = threading.Lock()
_stash_down_until = 0.0
# folder key -> (monotonic time, {rel: scene})
_stash_folder_cache: dict[str, tuple[float, dict[str, dict]]] = {}
# rel -> scene id, so a progress copy does not look the scene up every time
_stash_scene_ids: dict[str, str] = {}
_stash_last_sync: dict[str, float] = {}


def _stash_invalidate() -> None:
    """Forget every cached scene: files moved, settings changed, scenes arrived."""
    global _stash_down_until
    with _stash_lock:
        _stash_folder_cache.clear()
        _stash_scene_ids.clear()
        _stash_down_until = 0.0


def _stash_find_scenes(cfg: dict, regex: str, timeout=STASH_TIMEOUT) -> list[dict]:
    query = (
        "query($f: SceneFilterType, $p: FindFilterType) {"
        " findScenes(scene_filter: $f, filter: $p) { count scenes {" + _STASH_SCENE_FIELDS + "} } }"
    )
    data = _stash_gql(
        cfg,
        query,
        {"f": {"path": {"value": regex, "modifier": "MATCHES_REGEX"}}, "p": {"per_page": -1}},
        timeout=timeout,
    )
    return ((data.get("findScenes") or {}).get("scenes")) or []


def _stash_index(cfg: dict, scenes: list[dict]) -> dict[str, dict]:
    """{Hoard rel: scene} for the files of these scenes that map back to Hoard."""
    out: dict[str, dict] = {}
    for scene in scenes:
        for f in scene.get("files") or []:
            rel = _hoard_rel_for(f.get("path") or "", cfg)
            if rel is not None:
                out[rel] = scene
    with _stash_lock:
        for rel, scene in out.items():
            _stash_scene_ids[rel] = str(scene.get("id"))
    return out


def _stash_scene_by_rel(cfg: dict, rel: str) -> dict | None:
    """The scene holding this exact file, or None. Raises StashError."""
    spath = _stash_path_for(rel, cfg)
    if spath is None:
        return None
    scenes = _stash_find_scenes(cfg, "^" + _stash_regex_escape(spath) + "$")
    return _stash_index(cfg, scenes).get(rel)


def _stash_file_id(scene: dict, rel: str, cfg: dict) -> str | None:
    for f in scene.get("files") or []:
        if _hoard_rel_for(f.get("path") or "", cfg) == rel:
            return str(f.get("id"))
    return None


def _stash_scenes_under(cfg: dict, folder_rel: str, direct: bool) -> dict[str, dict] | None:
    """{rel: scene} under a folder of the Stash folder, cached; None if Stash failed.

    `direct` keeps the folder's own files (the list); otherwise everything
    below it (HereSphere's scan). One findScenes either way.
    """
    global _stash_down_until
    key = f"{'1' if direct else '*'}:{folder_rel}"
    now = time.monotonic()
    with _stash_lock:
        cached = _stash_folder_cache.get(key)
        if cached and now - cached[0] < STASH_FOLDER_CACHE_TTL:
            return cached[1]
        if now < _stash_down_until:
            return None
    spath = _stash_path_for(folder_rel, cfg)
    if spath is None:
        return {}
    sep = _stash_regex_escape(_stash_sep(cfg))
    tail = f"[^{sep}]+$" if direct else ""
    try:
        scenes = _stash_find_scenes(cfg, "^" + _stash_regex_escape(spath) + sep + tail)
    except StashError as exc:
        _stash_warn(cfg, f"reading the scenes of {folder_rel}", exc)
        with _stash_lock:
            _stash_down_until = time.monotonic() + STASH_DOWN_BACKOFF
        return None
    index = _stash_index(cfg, scenes)
    prefix = "" if folder_rel == "" else folder_rel + "/"
    if direct:
        index = {
            r: s for r, s in index.items() if r.startswith(prefix) and "/" not in r[len(prefix) :]
        }
    else:
        index = {r: s for r, s in index.items() if r.startswith(prefix)}
    with _stash_lock:
        _stash_folder_cache[key] = (time.monotonic(), index)
    return index


def _stash_scene_for_display(cfg: dict, rel: str) -> dict | None:
    """The scene of one file for the player and HereSphere, from the folder cache
    when it is there; None when unknown or when Stash fails (logged)."""
    parent = rel.rsplit("/", 1)[0] if "/" in rel else ""
    if not _stash_in_folder(parent, cfg["folder"]):
        return None
    scenes = _stash_scenes_under(cfg, parent, direct=True)
    return scenes.get(rel) if scenes else None


def _stash_summary(scene: dict) -> dict:
    """What the page shows of a scene. Never carries a Stash URL."""
    markers = sorted(
        (
            {
                "title": m.get("title") or ((m.get("primary_tag") or {}).get("name")) or "",
                "tag": (m.get("primary_tag") or {}).get("name") or "",
                "seconds": float(m.get("seconds") or 0),
            }
            for m in scene.get("scene_markers") or []
        ),
        key=lambda m: m["seconds"],
    )
    return {
        "id": str(scene.get("id")),
        "title": scene.get("title") or "",
        "rating": scene.get("rating100"),
        "studio": (scene.get("studio") or {}).get("name") or "",
        "performers": [p.get("name") for p in scene.get("performers") or [] if p.get("name")],
        "tags": [t.get("name") for t in scene.get("tags") or [] if t.get("name")],
        "markers": markers,
        "interactive": bool(scene.get("interactive")),
        "play_count": scene.get("play_count") or 0,
    }


# ── Media proxy and its signed URLs ──────────────────────────────────────────
def _stash_media_signature(scene_id: str, kind: str, exp: int) -> str:
    # Same key as the FramePlayerX file URLs, in a namespace no relative path can
    # collide with: a path never starts with "stash:" once safe_path resolved it,
    # and the two checks never read each other's parameters anyway.
    return _fpx_file_signature(f"stash:{scene_id}/{kind}", exp)


def _stash_media_url(scene_id: str, kind: str) -> str:
    """Relative, signed URL of one Stash medium, for HereSphere and FPX.

    The expiry is rounded up to the next 6 h boundary, so the URL stays the same
    across scans for hours and the headset's image cache keeps working; it
    still lives at least FPX_URL_TTL."""
    window = 6 * 3600
    exp = (int(time.time()) // window + 1) * window + FPX_URL_TTL
    sig = _stash_media_signature(scene_id, kind, exp)
    return f"{STASH_MEDIA_PREFIX}{scene_id}/{kind}?exp={exp}&sig={sig}"


def _check_stash_media_signature(path: str, params) -> bool:
    if not path.startswith(STASH_MEDIA_PREFIX):
        return False
    scene_id, _, kind = path[len(STASH_MEDIA_PREFIX) :].partition("/")
    if not _STASH_SCENE_ID_RE.match(scene_id) or kind not in STASH_MEDIA_KINDS:
        return False
    values = {}
    for name in ("exp", "sig"):
        got = params.getlist(name)
        if len(got) != 1:
            return False
        values[name] = got[0]
    try:
        exp = int(values["exp"])
    except ValueError:
        return False
    if exp <= int(time.time()):
        return False
    return hmac.compare_digest(values["sig"], _stash_media_signature(scene_id, kind, exp))


@app.get(STASH_MEDIA_PREFIX + "{scene_id}/{kind:path}")
def stash_media(scene_id: str, kind: str, request: Request):
    """Stash's generated media for one scene (thumbnail, preview, sprites, chapters,
    funscript), fetched by the backend with the key. Range is passed through for
    the preview video."""
    if not _STASH_SCENE_ID_RE.match(scene_id) or kind not in STASH_MEDIA_KINDS:
        raise HTTPException(status_code=404)
    cfg = _stash_config()
    if cfg is None:
        raise HTTPException(status_code=404)
    headers = {}
    if request.headers.get("range"):
        headers["Range"] = request.headers["range"]
    try:
        resp = _stash_request(
            cfg,
            f"{cfg['url']}/scene/{scene_id}/{kind}",
            headers=headers,
            timeout=STASH_MEDIA_TIMEOUT,
        )
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            raise HTTPException(status_code=404) from None
        _stash_warn(cfg, f"media {scene_id}/{kind}", exc)
        raise HTTPException(status_code=502, detail="Stash refused the media") from None
    except (StashError, urllib.error.URLError, OSError, ValueError) as exc:
        _stash_warn(cfg, f"media {scene_id}/{kind}", exc)
        raise HTTPException(status_code=502, detail="Stash unreachable") from None
    out_headers = {"Cache-Control": "private, max-age=300"}
    for name in ("Content-Length", "Content-Range", "Accept-Ranges"):
        if resp.headers.get(name):
            out_headers[name] = resp.headers[name]

    def body():
        try:
            while chunk := resp.read(65536):
                yield chunk
        finally:
            resp.close()

    return StreamingResponse(
        body(),
        status_code=resp.status,
        media_type=resp.headers.get("Content-Type") or "application/octet-stream",
        headers=out_headers,
    )


# ── Background work: arrivals and progress copies ────────────────────────────
# Two single-thread workers, each keeping its own order: "files" for arrivals and
# departures, whose scan can run for minutes while Stash generates previews and
# sprites, and "progress" for the position copies, which must not wait behind a
# scan — a pause is copied at once even while ten videos are being declared.
_stash_executors: dict[str, ThreadPoolExecutor] = {}
_stash_executor_lock = threading.Lock()


def _stash_submit(fn, *args, worker: str = "files") -> None:
    with _stash_executor_lock:
        executor = _stash_executors.get(worker)
        if executor is None:
            executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix=f"stash-{worker}")
            _stash_executors[worker] = executor

    def run():
        try:
            fn(*args)
        except Exception:
            # Nothing here may ever surface to David: Stash is a guest.
            logger.exception("stash: background task %s failed", getattr(fn, "__name__", fn))

    executor.submit(run)


def _stash_wait_idle(timeout: float = 10.0) -> None:
    """Wait until the queued background work is done (tests, shutdown)."""
    with _stash_executor_lock:
        executors = list(_stash_executors.values())
    for executor in executors:
        executor.submit(lambda: None).result(timeout=timeout)


def _progress_row(rel: str):
    with get_db() as conn:
        return conn.execute(
            "SELECT position, duration, watched FROM progress WHERE path = ?", (rel,)
        ).fetchone()


def _stash_push_progress(cfg: dict, scene_id: str, rel: str, add_play: bool) -> None:
    row = _progress_row(rel)
    if row is not None:
        _stash_gql(
            cfg,
            "mutation($id: ID!, $t: Float) { sceneSaveActivity(id: $id, resume_time: $t) }",
            {"id": scene_id, "t": float(row["position"] or 0)},
        )
    if add_play:
        _stash_gql(cfg, "mutation($id: ID!) { sceneAddPlay(id: $id) { count } }", {"id": scene_id})


def _stash_wait_job(cfg: dict, job_id: str) -> None:
    """Wait for a scan job. Past STASH_SCAN_TIMEOUT it stops waiting without failing:
    the job also generates previews and sprites, which can outlast the deadline on
    a weak NAS long after the scenes themselves exist."""
    deadline = time.monotonic() + STASH_SCAN_TIMEOUT
    while True:
        data = _stash_gql(
            cfg, "query($id: ID!) { findJob(input: {id: $id}) { status error } }", {"id": job_id}
        )
        job = data.get("findJob")
        # A finished job leaves Stash's queue after a while: gone means done.
        if job is None or job.get("status") == "FINISHED":
            return
        if job.get("status") in ("FAILED", "CANCELLED"):
            raise StashError(f"scan job {job_id} {job['status'].lower()}: {job.get('error') or ''}")
        if time.monotonic() > deadline:
            logger.warning(
                "stash: scan job %s still running after %.0f s, looking the scenes up anyway",
                job_id,
                STASH_SCAN_TIMEOUT,
            )
            return
        time.sleep(STASH_JOB_POLL)


def _stash_identify_sources(cfg: dict) -> list[dict]:
    """Identification sources Stash has: its stash-box endpoints, then the scene
    scrapers that can identify from a scene's data. Raises StashError."""
    data = _stash_gql(
        cfg,
        "query { configuration { general { stashBoxes { endpoint } } }"
        " listScrapers(types: [SCENE]) { id scene { supported_scrapes } } }",
    )
    boxes = ((data.get("configuration") or {}).get("general") or {}).get("stashBoxes") or []
    sources = [
        {"source": {"stash_box_endpoint": b["endpoint"]}} for b in boxes if b.get("endpoint")
    ]
    for scraper in data.get("listScrapers") or []:
        if "FRAGMENT" in ((scraper.get("scene") or {}).get("supported_scrapes") or []):
            sources.append({"source": {"scraper_id": scraper["id"]}})
    return sources


# ── The keep / keep-to-edit flow (BL-153) ────────────────────────────────────
# Every arrival gets the "Identify" tag, and "Edit" too when David kept it to be
# edited. Hoard never removes "Identify": David does, in Stash, once he has
# checked the scene — an automatic identification can be wrong, and Stash's
# "Identify" list is his review queue. A cut written from a video that has a
# scene inherits that scene (title, date, studio, performers, tags, URLs,
# details, rating), without "Edit" and without the stash_ids.
_STASH_INHERIT_FIELDS = """
  id title date details urls rating100
  files { id path }
  studio { id }
  performers { id }
  tags { id name }
"""


def _stash_get_tag(cfg: dict, name: str, known: list[dict]) -> dict:
    """The tag of that name, matched case-insensitively, created when Stash has
    none. `known` is Stash's tag list, kept up to date. Raises StashError."""
    for tag in known:
        if (tag.get("name") or "").casefold() == name.casefold():
            return tag
    data = _stash_gql(
        cfg,
        "mutation($in: TagCreateInput!) { tagCreate(input: $in) { id name } }",
        {"in": {"name": name}},
    )
    tag = data.get("tagCreate") or {}
    if not tag.get("id"):
        raise StashError(f"Stash did not create the tag {name!r}")
    known.append(tag)
    logger.info("stash: tag %r created", name)
    return tag


def _stash_add_tags(cfg: dict, rel: str, names: list[str], known: list[dict]) -> None:
    """Add tags to the scene of one file, read fresh: what an identification just
    wrote is kept, and nothing is ever taken away. Raises StashError."""
    scene = _stash_scene_by_rel(cfg, rel)
    if scene is None:
        return
    current = [t for t in scene.get("tags") or [] if t.get("id")]
    have = {(t.get("name") or "").casefold() for t in current}
    missing = [n for n in names if n.casefold() not in have]
    if not missing:
        return
    added = [_stash_get_tag(cfg, n, known) for n in missing]
    _stash_gql(
        cfg,
        "mutation($in: SceneUpdateInput!) { sceneUpdate(input: $in) { id } }",
        {"in": {"id": str(scene["id"]), "tag_ids": [str(t["id"]) for t in current + added]}},
    )
    logger.info("stash: %s tagged %s", rel, ", ".join(missing))


def _stash_source_scene(cfg: dict, rel: str) -> dict | None:
    """The scene of a cut's source, with the fields a cut inherits. Raises StashError."""
    spath = _stash_path_for(rel, cfg)
    if spath is None:
        return None
    query = (
        "query($f: SceneFilterType, $p: FindFilterType) {"
        " findScenes(scene_filter: $f, filter: $p) { scenes {" + _STASH_INHERIT_FIELDS + "} } }"
    )
    data = _stash_gql(
        cfg,
        query,
        {
            "f": {
                "path": {
                    "value": "^" + _stash_regex_escape(spath) + "$",
                    "modifier": "MATCHES_REGEX",
                }
            },
            "p": {"per_page": -1},
        },
    )
    for scene in ((data.get("findScenes") or {}).get("scenes")) or []:
        if any(_hoard_rel_for(f.get("path") or "", cfg) == rel for f in scene.get("files") or []):
            return scene
    return None


def _stash_inherit(cfg: dict, rel: str, scene_id: str, source: dict, known: list[dict]) -> None:
    """Give a cut's new scene what its source's scene says (BL-153, decisions 5-6)."""
    edit = cfg["tag_edit"].casefold()
    tags = [
        t
        for t in source.get("tags") or []
        if t.get("id") and (t.get("name") or "").casefold() != edit
    ]
    update: dict = {
        "id": scene_id,
        "tag_ids": [str(t["id"]) for t in tags],
        "performer_ids": [str(p["id"]) for p in source.get("performers") or [] if p.get("id")],
        "studio_id": str((source.get("studio") or {}).get("id")) if source.get("studio") else None,
        "urls": list(source.get("urls") or []),
        "rating100": source.get("rating100"),
    }
    for key in ("title", "date", "details"):
        if source.get(key):
            update[key] = source[key]
    _stash_gql(
        cfg, "mutation($in: SceneUpdateInput!) { sceneUpdate(input: $in) { id } }", {"in": update}
    )
    logger.info("stash: %s inherits scene %s", rel, source.get("id"))


def _stash_declare(
    entries: list[tuple[str, list[str]]],
    arrival: bool = True,
    edit: bool = False,
    source: dict | None = None,
) -> None:
    """Declare what Hoard just put in the Stash folder (BL-148). Background only.

    `entries` holds (moved path, [videos under it]): the moved path is what Stash
    scans — a file, or a whole folder in one go — and each video is then found,
    gets its progress, and is identified when asked. A file moved inside the
    folder is declared the same way: Stash's scan recognises a known file at a
    new path by its fingerprint and keeps its metadata. That is not an arrival
    (`arrival=False`): no play is added and nothing is identified again, or every
    rename of a sub-folder would count its videos watched once more.
    """
    cfg = _stash_config()
    if cfg is None:
        return
    videos = [rel for _, rels in entries for rel in rels]
    if not videos:
        return
    # BL-153: what every arrival is tagged with; a cut inherits its source instead.
    arrival_tags = [cfg["tag_identify"]] + ([cfg["tag_edit"]] if edit else [])
    known: list[dict] | None = None
    tagged: list[str] = []
    if not cfg["prefix"]:
        logger.warning(
            "stash: %d video(s) arrived in %s but stash_path_prefix is empty: not declared",
            len(videos),
            cfg["folder"],
        )
        return
    scan_paths = [p for p in (_stash_path_for(path, cfg) for path, _ in entries) if p]
    _stash_invalidate()
    try:
        data = _stash_gql(
            cfg,
            "mutation($in: ScanMetadataInput!) { metadataScan(input: $in) }",
            {
                "in": {
                    "paths": scan_paths,
                    "scanGenerateCovers": True,
                    "scanGeneratePreviews": True,
                    "scanGenerateSprites": True,
                    "scanGeneratePhashes": True,
                }
            },
        )
        _stash_wait_job(cfg, str(data.get("metadataScan")))
    except StashError as exc:
        for rel in videos:
            _stash_warn(cfg, f"declaring {rel}", exc)
        return
    _stash_invalidate()
    scene_ids = []
    for rel in videos:
        try:
            scene = _stash_scene_by_rel(cfg, rel)
            if scene is None:
                logger.warning("stash: %s not found in Stash after its scan", rel)
                continue
            row = _progress_row(rel)
            seen = row is not None and _watch_percent(row) >= _watched_threshold()
            _stash_push_progress(cfg, str(scene["id"]), rel, add_play=seen and arrival)
            logger.info("stash: %s declared (scene %s)", rel, scene["id"])
            if not arrival:
                continue
            if known is None:
                known = _stash_all_tags(cfg)
            if source is not None:
                # Already described by its source: not identified again either.
                _stash_inherit(cfg, rel, str(scene["id"]), source, known)
            else:
                _stash_add_tags(cfg, rel, arrival_tags, known)
                tagged.append(rel)
                scene_ids.append(str(scene["id"]))
        except StashError as exc:
            _stash_warn(cfg, f"declaring {rel}", exc)
    if arrival and cfg["identify"] and scene_ids:
        try:
            sources = _stash_identify_sources(cfg)
            if not sources:
                logger.info("stash: identify skipped, Stash has no identification source")
                return
            data = _stash_gql(
                cfg,
                "mutation($in: IdentifyMetadataInput!) { metadataIdentify(input: $in) }",
                {"in": {"sources": sources, "sceneIDs": scene_ids}},
            )
            # The list may have read these scenes between the scan and now, and
            # would keep them without title, studio or performers for minutes:
            # wait for the identification, then make it read them again (BL-152).
            _stash_wait_job(cfg, str(data.get("metadataIdentify")))
            # Whatever the identification did with the tags, "Identify" (and "Edit")
            # stay: Hoard never takes them away (BL-153, decision 3).
            known = _stash_all_tags(cfg)
            for rel in tagged:
                _stash_add_tags(cfg, rel, arrival_tags, known)
        except StashError as exc:
            _stash_warn(cfg, f"identifying {len(scene_ids)} scene(s)", exc)
        finally:
            _stash_invalidate()


def _stash_forget(rels: list[str]) -> None:
    """Videos that left the Stash folder: remove their scenes, not their files
    (BL-150). A scene holding other files as well is left for Stash's clean task.
    Background only; the move already happened."""
    cfg = _stash_config()
    if cfg is None or not cfg["prefix"]:
        return
    _stash_invalidate()
    for rel in rels:
        try:
            scene = _stash_scene_by_rel(cfg, rel)
            if scene is None:
                continue
            if len(scene.get("files") or []) > 1:
                logger.info("stash: %s left, scene %s keeps other files", rel, scene["id"])
                continue
            _stash_gql(
                cfg,
                "mutation($in: SceneDestroyInput!) { sceneDestroy(input: $in) }",
                {"in": {"id": str(scene["id"]), "delete_file": False, "delete_generated": True}},
            )
            logger.info("stash: %s left the Stash folder, scene %s removed", rel, scene["id"])
        except StashError as exc:
            _stash_warn(cfg, f"removing the scene of {rel}", exc)
    _stash_invalidate()


def _watched_threshold() -> float:
    with get_db() as conn:
        return _heresphere_threshold(conn)


def _stash_sync_progress(rel: str, add_play: bool) -> None:
    cfg = _stash_config()
    if cfg is None or not cfg["prefix"]:
        return
    with _stash_lock:
        scene_id = _stash_scene_ids.get(rel)
    try:
        if scene_id is None:
            scene = _stash_scene_by_rel(cfg, rel)
            if scene is None:
                logger.info("stash: no scene for %s yet, progress not copied", rel)
                return
            scene_id = str(scene["id"])
        _stash_push_progress(cfg, scene_id, rel, add_play)
    except StashError as exc:
        _stash_warn(cfg, f"copying the progress of {rel}", exc)


def _stash_progress_written(rel: str, *, became_seen: bool, final: bool) -> None:
    """Called after every playback write to `progress` (_record_progress).

    Outside the Stash folder: nothing, not even a request. Inside: the position
    goes to Stash at most every STASH_SYNC_INTERVAL seconds per video, at once on
    pause and close (`final`), and the passage to "watched" adds a play. All of
    it in the background; nothing here can fail the write it follows.
    """
    try:
        cfg = _stash_config()
        if cfg is None or not _stash_in_folder(rel, cfg["folder"]):
            return
        now = time.monotonic()
        with _stash_lock:
            last = _stash_last_sync.get(rel)
            if not (final or became_seen) and last is not None and now - last < STASH_SYNC_INTERVAL:
                return
            _stash_last_sync[rel] = now
        _stash_submit(_stash_sync_progress, rel, became_seen, worker="progress")
    except Exception:
        logger.exception("stash: could not queue the progress of %s", rel)


# ── File operations in the Stash folder (BL-150) ─────────────────────────────
def _videos_under(path: Path) -> list[str]:
    """Relative paths of the videos a file operation on `path` concerns."""
    if path.is_file():
        return [to_rel(path)] if is_video(path) else []
    if path.is_dir():
        return [to_rel(p) for p in _walk_videos(path, 1_000_000)]
    return []


def _stash_plan(cfg: dict | None, src_rel: str, dst_rel: str | None) -> str:
    """How a move (dst_rel) or a delete (dst_rel None) relates to the Stash folder:
    "none", "arrive", "leave", "within" — or a refusal for the folder itself."""
    if cfg is None:
        return "none"
    folder = cfg["folder"]
    if _stash_contains_folder(src_rel, folder):
        raise HTTPException(
            status_code=409,
            detail={
                "code": "stash_folder",
                "message": "C'est le dossier de Stash (ou il le contient) : Hoard n'y touche pas",
            },
        )
    inside_src = _stash_in_folder(src_rel, folder)
    if dst_rel is None:
        return "within" if inside_src else "none"
    inside_dst = _stash_in_folder(dst_rel, folder)
    if inside_src and inside_dst:
        return "within"
    if inside_src:
        return "leave"
    if inside_dst:
        return "arrive"
    return "none"


def _stash_tag_videos(rels: list[str], names: list[str]) -> None:
    """Background: add tags to the scenes of these videos (keep-to-edit within)."""
    cfg = _stash_config()
    if cfg is None or not cfg["prefix"]:
        return
    try:
        known = _stash_all_tags(cfg)
        for rel in rels:
            _stash_add_tags(cfg, rel, names, known)
    except StashError as exc:
        _stash_warn(cfg, f"tagging {len(rels)} video(s)", exc)
    finally:
        _stash_invalidate()


def _stash_after_move(
    plan: str, old_rel: str, new_path: Path, old_videos: list[str], edit: bool = False
) -> None:
    """Queue what Stash must hear after a disk move has succeeded."""
    if plan in ("arrive", "within"):
        new_rel = to_rel(new_path)
        _stash_submit(_stash_declare, [(new_rel, _videos_under(new_path))], plan == "arrive", edit)
    elif plan == "leave":
        _stash_submit(_stash_forget, old_videos)
    if plan == "within" and edit:
        # After the rescan, queued above on the same worker: until it has run,
        # Stash still knows these videos at their old paths.
        cfg = _stash_config()
        if cfg is not None:
            _stash_submit(
                _stash_tag_videos, _videos_under(new_path), [cfg["tag_identify"], cfg["tag_edit"]]
            )


def _stash_check_source_move(source: Path, dest_dir: Path) -> None:
    """Before a cut or an export moves the original into dest_dir: refuse if that
    takes it out of the Stash folder while Stash is unreachable."""
    cfg = _stash_config()
    if cfg is None or dest_dir.resolve() == source.parent.resolve():
        return
    if _stash_plan(cfg, to_rel(source), to_rel(dest_dir / source.name)) == "leave":
        _stash_require(cfg)


def _stash_after_export(
    outputs: list[Path], moved_source: tuple[str, Path] | None, source_rel: str | None = None
) -> None:
    """After a cut (✂) or a segment export: queue, as one ordered task, what Stash
    must hear. Never raises: the export itself has succeeded."""
    try:
        if _stash_config() is None:
            return
        out_rels = [to_rel(out) for out in outputs if out.is_file()]
        moved = (moved_source[0], to_rel(moved_source[1])) if moved_source else None
        _stash_submit(_stash_export_followup, out_rels, moved, source_rel)
    except Exception:
        logger.exception("stash: could not queue the declaration of an export")


def _stash_export_followup(
    out_rels: list[str], moved: tuple[str, str] | None, source_rel: str | None
) -> None:
    """Background, in this order (BL-153): read the source's scene, declare the cuts
    that landed in the Stash folder (inheriting that scene when there is one), then
    tell Stash where the original went — forgetting its scene last, once the cuts
    have taken what they needed from it."""
    cfg = _stash_config()
    if cfg is None:
        return
    source = None
    if source_rel and cfg["prefix"] and _stash_in_folder(source_rel, cfg["folder"]):
        try:
            source = _stash_source_scene(cfg, source_rel)
        except StashError as exc:
            _stash_warn(cfg, f"reading the scene of {source_rel}", exc)
    declare = [(rel, [rel]) for rel in out_rels if _stash_in_folder(rel, cfg["folder"])]
    if declare:
        _stash_declare(declare, True, False, source)
    if moved is not None:
        old_rel, new_rel = moved
        plan = _stash_plan(cfg, old_rel, new_rel)
        if plan == "arrive":
            _stash_declare([(new_rel, [new_rel])])
        elif plan == "within":
            _stash_declare([(new_rel, [new_rel])], False)
        elif plan == "leave":
            _stash_forget([old_rel])


def _stash_move_file(cfg: dict, source: Path, final_dest: Path) -> bool:
    """Move a video within the Stash folder through Stash (`moveFiles`), which
    moves the file on disk and keeps its scene. Returns False when Stash does not
    know the file yet (the caller then moves it on disk and declares it).
    Raises StashError."""
    old_rel = to_rel(source)
    scene = _stash_scene_by_rel(cfg, old_rel)
    file_id = _stash_file_id(scene, old_rel, cfg) if scene else None
    if file_id is None:
        return False
    dest_folder = _stash_path_for(to_rel(final_dest.parent), cfg)
    _stash_gql(
        cfg,
        "mutation($in: MoveFilesInput!) { moveFiles(input: $in) }",
        {
            "in": {
                "ids": [file_id],
                "destination_folder": dest_folder,
                "destination_basename": final_dest.name,
            }
        },
        timeout=STASH_MEDIA_TIMEOUT,
    )
    _stash_invalidate()
    if not final_dest.exists() or source.exists():
        raise StashError(
            f"Stash reported the move of {old_rel} but the file is not at "
            f"{to_rel(final_dest)}: check stash_path_prefix"
        )
    return True


def _stash_delete_videos(cfg: dict, rels: list[str]) -> None:
    """Delete videos of the Stash folder through Stash, files and generated media
    included. A video Stash does not know is left to the caller's disk delete.
    Raises HTTPException 502 on the first refusal."""
    _stash_invalidate()
    for rel in rels:
        try:
            scene = _stash_scene_by_rel(cfg, rel)
            if scene is None:
                continue
            if len(scene.get("files") or []) > 1:
                # sceneDestroy(delete_file) would delete the scene's other copies
                # too: delete this file only, the scene keeps the others.
                file_id = _stash_file_id(scene, rel, cfg)
                _stash_gql(
                    cfg, "mutation($ids: [ID!]!) { deleteFiles(ids: $ids) }", {"ids": [file_id]}
                )
            else:
                _stash_gql(
                    cfg,
                    "mutation($in: SceneDestroyInput!) { sceneDestroy(input: $in) }",
                    {"in": {"id": str(scene["id"]), "delete_file": True, "delete_generated": True}},
                )
            # Gone now, whatever happens to the next one: its rows go with it, so a
            # refusal further down the folder leaves no row for a deleted file.
            with get_db() as conn:
                _purge_paths(conn, rel)
                conn.commit()
            logger.info("stash: %s deleted through Stash (scene %s)", rel, scene["id"])
        except StashError as exc:
            _stash_warn(cfg, f"deleting {rel}", exc)
            raise HTTPException(
                status_code=502,
                detail={"code": "stash_refused", "message": f"Stash a refusé : {exc}"},
            ) from None
    _stash_invalidate()


# ── Routes for the page ──────────────────────────────────────────────────────
class StashTestRequest(BaseModel):
    url: str | None = Field(default=None, max_length=2048)
    api_key: str | None = Field(default=None, max_length=512)


def _validate_stash_url(value: str) -> str:
    url = value.strip().rstrip("/")
    if not url:
        return ""
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise HTTPException(status_code=422, detail="stash_url must be an http(s) URL")
    if parsed.query or parsed.fragment or parsed.username or parsed.password:
        raise HTTPException(status_code=422, detail="stash_url must be a plain http(s) URL")
    return url


@app.get("/api/stash/status")
def stash_status():
    """Whether Stash is set up and answering, and whether it can identify
    (the "identify on arrival" setting is only offered when it can)."""
    cfg = _stash_config()
    if cfg is None:
        return {"enabled": False}
    result = {"enabled": True, "folder": cfg["folder"], "prefix_set": bool(cfg["prefix"])}
    try:
        result["version"] = _stash_version(cfg)
        result["identify_sources"] = len(_stash_identify_sources(cfg))
        result["ok"] = True
    except StashError as exc:
        _stash_warn(cfg, "status", exc)
        result.update(ok=False, error=str(exc))
    return result


@app.post("/api/stash/test")
def stash_test(body: StashTestRequest | None = None):
    """ "Tester la connexion": Stash's version, or the exact error.

    The URL and key typed in the page are tested before they are saved. The saved
    key is only ever sent to the saved URL: testing another URL uses the key
    typed with it, never the stored one.
    """
    body = body or StashTestRequest()
    saved = _stash_config()
    url = _validate_stash_url(body.url) if body.url is not None else (saved or {}).get("url", "")
    if not url:
        return {"ok": False, "error": "Adresse de Stash vide"}
    key = body.api_key or ""
    if not key and saved and saved["url"] == url:
        key = saved["key"]
    cfg = {"url": url, "key": key, "folder": STASH_DEFAULT_FOLDER, "prefix": "", "identify": False}
    try:
        version = _stash_version(cfg)
    except StashError as exc:
        _stash_warn(cfg, "connection test", exc)
        return {"ok": False, "error": str(exc)}
    try:
        sources = len(_stash_identify_sources(cfg))
    except StashError:
        sources = 0
    return {"ok": True, "version": version, "identify_sources": sources}


@app.get("/api/stash/folder")
def stash_folder_scenes(path: str = ""):
    """What Stash knows about the videos of one folder of the Stash folder.

    Called by the page after the list is drawn, so a slow or absent Stash never
    delays the list. Empty outside the Stash folder, and when Stash fails.
    """
    folder = safe_path(path)
    rel = "" if path in ("", ".") else to_rel(folder)
    cfg = _stash_config()
    if cfg is None or not _stash_in_folder(rel, cfg["folder"]):
        return {"scenes": {}}
    scenes = _stash_scenes_under(cfg, rel, direct=True)
    if scenes is None:
        return {"scenes": {}, "error": "Stash injoignable"}
    return {"scenes": {r: _stash_summary(s) for r, s in scenes.items()}}


@app.get("/api/stash/scene")
def stash_scene(path: str):
    """What Stash knows about one video, for the player: markers, and the scene
    id the thumbnails of the seek bar are fetched with."""
    file = safe_path(path)
    rel = to_rel(file)
    cfg = _stash_config()
    if cfg is None or not _stash_in_folder(rel, cfg["folder"]):
        return {"scene": None}
    scene = _stash_scene_for_display(cfg, rel)
    return {"scene": _stash_summary(scene) if scene else None}


# ── Tags and rating written from Hoard (BL-152) ──────────────────────────────
# For the videos of the Stash folder, the Tags window and the tag filter bar
# work on Stash's tags, not on Hoard's `file_tags`: David tags in Hoard, and the
# tags live in Stash with the rest of what Stash knows. Tag names keep Stash's
# case; a name is matched case-insensitively so a tag is never created twice.
class StashTagRequest(BaseModel):
    tag: str = Field(min_length=1, max_length=200)


class StashRatingRequest(BaseModel):
    rating: int | None = Field(default=None, ge=1, le=5)  # stars; None clears it


def _stash_edit_target(path: str) -> tuple[dict, str, dict]:
    """(cfg, rel, scene) for a write to the scene of one video of the Stash folder.

    Read fresh, not from the folder cache: a write starts from what Stash holds
    now. Refusals carry a code the page shows as it is."""
    file = safe_path(path)
    rel = to_rel(file)
    cfg = _stash_config()
    if cfg is None or not _stash_in_folder(rel, cfg["folder"]) or not is_video(file):
        raise HTTPException(
            status_code=409,
            detail={"code": "stash_not_here", "message": "Cette vidéo n'est pas gérée par Stash"},
        )
    if not cfg["prefix"]:
        raise HTTPException(
            status_code=503,
            detail={
                "code": "stash_unavailable",
                "message": "Stash : le chemin du dossier vu par Stash n'est pas réglé",
            },
        )
    try:
        scene = _stash_scene_by_rel(cfg, rel)
    except StashError as exc:
        _stash_warn(cfg, f"reading the scene of {rel}", exc)
        raise HTTPException(
            status_code=502,
            detail={"code": "stash_unavailable", "message": f"Stash injoignable : {exc}"},
        ) from None
    if scene is None:
        raise HTTPException(
            status_code=404,
            detail={
                "code": "stash_no_scene",
                "message": "Stash ne connaît pas encore cette vidéo : son scan n'est pas passé",
            },
        )
    return cfg, rel, scene


def _stash_write(cfg: dict, what: str, query: str, variables: dict) -> dict:
    """One write to Stash for the page; a refusal becomes a 502 the page shows."""
    try:
        return _stash_gql(cfg, query, variables)
    except StashError as exc:
        _stash_warn(cfg, what, exc)
        raise HTTPException(
            status_code=502,
            detail={"code": "stash_refused", "message": f"Stash a refusé : {exc}"},
        ) from None
    finally:
        # Even a refused write may have half-landed: the list reads Stash again.
        _stash_invalidate()


def _stash_all_tags(cfg: dict) -> list[dict]:
    """Every tag of Stash with its scene count. Raises StashError."""
    data = _stash_gql(
        cfg,
        "query($p: FindFilterType) { findTags(filter: $p) { tags { id name scene_count } } }",
        {"p": {"per_page": -1}},
    )
    return ((data.get("findTags") or {}).get("tags")) or []


def _scene_tags(scene: dict) -> list[dict]:
    return [t for t in scene.get("tags") or [] if t.get("id") and t.get("name")]


def _stash_set_scene_tags(cfg: dict, rel: str, scene: dict, tags: list[dict]) -> list[str]:
    _stash_write(
        cfg,
        f"tagging {rel}",
        "mutation($in: SceneUpdateInput!) { sceneUpdate(input: $in) { id } }",
        {"in": {"id": str(scene["id"]), "tag_ids": [str(t["id"]) for t in tags]}},
    )
    return [t["name"] for t in tags]


@app.get("/api/stash/tags")
def stash_tags():
    """Stash's tags for the suggestions, the most used first."""
    cfg = _stash_config()
    if cfg is None:
        return {"tags": []}
    try:
        tags = _stash_all_tags(cfg)
    except StashError as exc:
        _stash_warn(cfg, "listing the tags", exc)
        raise HTTPException(
            status_code=502,
            detail={"code": "stash_unavailable", "message": f"Stash injoignable : {exc}"},
        ) from None
    tags.sort(key=lambda t: (-(t.get("scene_count") or 0), (t.get("name") or "").casefold()))
    return {"tags": [t["name"] for t in tags if t.get("name")]}


@app.get("/api/stash/scene-tags")
def stash_scene_tags(path: str):
    """The Stash tags and rating (rating100) of one video of the Stash folder."""
    _, _, scene = _stash_edit_target(path)
    return {"tags": [t["name"] for t in _scene_tags(scene)], "rating": scene.get("rating100")}


@app.post("/api/stash/scene-tags")
def stash_add_scene_tag(path: str, body: StashTagRequest):
    """Add a tag to the scene; a tag Stash does not have yet is created, once."""
    cfg, rel, scene = _stash_edit_target(path)
    name = " ".join(body.tag.split())
    if not name:
        raise HTTPException(status_code=422, detail="empty tag")
    current = _scene_tags(scene)
    if any(t["name"].casefold() == name.casefold() for t in current):
        return {"tags": [t["name"] for t in current]}
    try:
        known = _stash_all_tags(cfg)
    except StashError as exc:
        _stash_warn(cfg, "listing the tags", exc)
        raise HTTPException(
            status_code=502,
            detail={"code": "stash_unavailable", "message": f"Stash injoignable : {exc}"},
        ) from None
    tag = next((t for t in known if (t.get("name") or "").casefold() == name.casefold()), None)
    if tag is None:
        data = _stash_write(
            cfg,
            f"creating the tag {name!r}",
            "mutation($in: TagCreateInput!) { tagCreate(input: $in) { id name } }",
            {"in": {"name": name}},
        )
        tag = data.get("tagCreate") or {}
        if not tag.get("id"):
            raise HTTPException(
                status_code=502,
                detail={"code": "stash_refused", "message": "Stash n'a pas créé le tag"},
            )
        logger.info("stash: tag %r created", name)
    tags = _stash_set_scene_tags(cfg, rel, scene, [*current, tag])
    logger.info("stash: %s tagged %r", rel, tag["name"])
    return {"tags": tags}


@app.delete("/api/stash/scene-tags")
def stash_remove_scene_tag(path: str, tag: str):
    """Remove a tag from the scene. The tag itself stays in Stash."""
    cfg, rel, scene = _stash_edit_target(path)
    current = _scene_tags(scene)
    kept = [t for t in current if t["name"].casefold() != tag.strip().casefold()]
    if len(kept) == len(current):
        return {"tags": [t["name"] for t in current]}
    tags = _stash_set_scene_tags(cfg, rel, scene, kept)
    logger.info("stash: tag %r removed from %s", tag, rel)
    return {"tags": tags}


@app.post("/api/stash/rating")
def stash_set_rating(path: str, body: StashRatingRequest):
    """Rate the scene in stars (1 star = 20 in Stash's rating100), or clear it."""
    cfg, rel, scene = _stash_edit_target(path)
    rating100 = body.rating * 20 if body.rating is not None else None
    _stash_write(
        cfg,
        f"rating {rel}",
        "mutation($in: SceneUpdateInput!) { sceneUpdate(input: $in) { id } }",
        {"in": {"id": str(scene["id"]), "rating100": rating100}},
    )
    logger.info("stash: %s rated %s", rel, rating100)
    return {"rating": rating100}


def _stash_heresphere_extras(rel: str) -> dict:
    """HereSphere fields for a video of the Stash folder: thumbnails, tags,
    markers, rating and the funscript. Empty when Stash knows nothing."""
    cfg = _stash_config()
    if cfg is None or not _stash_in_folder(rel, cfg["folder"]):
        return {}
    scene = _stash_scene_for_display(cfg, rel)
    if scene is None:
        return {}
    summary = _stash_summary(scene)
    sid = summary["id"]
    tags = [{"name": f"Performer:{p}"} for p in summary["performers"]]
    if summary["studio"]:
        tags.append({"name": f"Studio:{summary['studio']}"})
    tags += [{"name": f"Tag:{t}"} for t in summary["tags"]]
    markers = summary["markers"]
    for i, marker in enumerate(markers):
        end = markers[i + 1]["seconds"] if i + 1 < len(markers) else None
        if end is None or end <= marker["seconds"]:
            end = marker["seconds"] + _STASH_MARKER_SPAN
        tags.append(
            {
                "name": f"Marker:{marker['title'] or marker['tag']}",
                "start": marker["seconds"] * 1000.0,
                "end": end * 1000.0,
            }
        )
    extras: dict = {
        "thumbnailImage": _stash_media_url(sid, "screenshot"),
        "thumbnailVideo": _stash_media_url(sid, "preview"),
        "tags": tags,
    }
    if summary["rating"] is not None:
        extras["rating"] = round(summary["rating"] / 20.0, 1)
    if summary["interactive"]:
        extras["scripts"] = [{"name": "Stash", "url": _stash_media_url(sid, "funscript")}]
    return extras


# Serve frontend
frontend_path = Path(__file__).parent.parent / "frontend"
if frontend_path.exists():

    @app.get("/")
    def serve_index():
        from fastapi.responses import FileResponse

        return FileResponse(
            frontend_path / "index.html",
            headers={"Cache-Control": "no-store"},
        )

    app.mount("/", StaticFiles(directory=str(frontend_path), html=True), name="frontend")
