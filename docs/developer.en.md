# Hoard — Developer Guide

## Overview

Hoard is a minimal web application with no frontend framework, backed by Python/FastAPI. The design principle is simplicity: all backend logic lives in `main.py`, all UI lives in `index.html`.

---

## Tech Stack

| Component | Technology |
|-----------|-----------|
| Backend | Python 3.12, FastAPI, uvicorn |
| Database | SQLite (native `sqlite3` module, no ORM) |
| Frontend | Vanilla HTML/CSS/JS (single file) |
| Video processing | ffmpeg (via subprocess) |
| Video download | yt-dlp (Python library, lazy import) |
| Tests | pytest + httpx |
| Lint / format | ruff |
| CI/CD | GitHub Actions |
| Deployment | Docker, docker-compose |

---

## Project Structure

```
hoard/
├── backend/
│   ├── main.py              # FastAPI application (all logic)
│   └── requirements.txt     # Production dependencies
├── frontend/
│   └── index.html           # Full UI (inline CSS + JS)
├── tests/
│   ├── conftest.py          # Pytest fixtures + env isolation
│   └── test_api.py          # API endpoint tests
├── .github/workflows/
│   ├── ci.yml               # Lint + tests on every push / PR
│   └── docker-build.yml     # Docker image build on main and tags
├── docker-compose.yml       # Production (Synology)
├── docker-compose.dev.yml   # Dev override (hot-reload)
├── Dockerfile               # Non-root image + HEALTHCHECK + ffmpeg
├── pyproject.toml           # pytest + ruff config
├── requirements-dev.txt     # Dev dependencies (tests + lint)
└── docs/                    # Documentation
```

---

## Backend Architecture (`backend/main.py`)

### Environment Variables

| Variable | Default | Description |
|----------|---------|-------------|
| `MEDIA_ROOT` | `/media` | Media root path inside the container |
| `DB_PATH` | `/data/progress.db` | SQLite database path |
| `SSL_CERTFILE` | *(unset)* | Path to a PEM certificate file. When set (together with `SSL_KEYFILE`), uvicorn serves HTTPS natively. |
| `SSL_KEYFILE` | *(unset)* | Path to the matching PEM private key file. |
| `JOB_TTL_SECONDS` | `3600` | Seconds a terminal download/export job is kept in memory before being purged. |
| `DOWNLOAD_SOCKET_TIMEOUT` | `30` | Seconds of socket silence before yt-dlp aborts a download. Without it, a server that goes quiet hangs the sequential worker indefinitely. |
| `LOG_LEVEL` | `INFO` | Logging level for the `hoard` logger (audit trail). |
| `LOG_DIR` | `<DB_PATH dir>/logs` | Directory for the rotating log file. Empty string disables file logging (stdout only) — the test suite sets it empty. |
| `LOG_RETENTION_DAYS` | `30` | `backupCount` of the `TimedRotatingFileHandler` (daily rotation at midnight). |
| `RESTART_SUPERVISED` | *(auto)* | `0`/`1`. Overrides the container auto-detection (`/.dockerenv`) used to word the restart confirmation in the UI. |
| `HOARD_AUTH_USER` | *(unset)* | Username for optional HTTP Basic auth. Auth is enabled only when both this and `HOARD_AUTH_PASS` are set. |
| `HOARD_AUTH_PASS` | *(unset)* | Password for optional HTTP Basic auth. |
| `HOARD_SECRET_KEY` | *(generated)* | HMAC key signing the session cookie. Falls back to a `session_secret` row minted on first use. Rotating it revokes every session. |
| `HOARD_COOKIE_SECURE` | `1` | Whether the session cookie carries `Secure`. A setting rather than introspection: behind the Synology reverse proxy the backend only ever sees plain HTTP. |

### Path Safety

Every file access goes through `safe_path(rel_path)`, which verifies the resolved path stays under `MEDIA_ROOT`. Any path traversal attempt returns a 400 error.

```python
def safe_path(rel: str) -> Path:
    resolved = (MEDIA_ROOT / rel).resolve()
    if not str(resolved).startswith(str(MEDIA_ROOT.resolve())):
        raise HTTPException(400, "Invalid path")
    return resolved
```

### Inaccessible Paths

On Python 3.12 (the Docker image's version, measured), `Path.exists()`, `is_dir()`, `is_file()` and `is_symlink()` only swallow ENOENT, ENOTDIR, EBADF and ELOOP: when a parent folder is not traversable by the container's user (a Synology shared folder whose ACL does not admit `PGID`), they raise `PermissionError` instead of answering `False`. One such folder must never take a whole route down:

- `_is_dir(path)` probes a path that comes from the settings or the DB (download folder, quick folders, home roots, saved `media_root`, `/healthz`) and counts an inaccessible one as absent.
- Listings (`/api/files`, `get_folder_state`, `is_gallery`) and `/api/search` guard each entry: one that can be stat-ed stays listed without computed state, one that cannot is skipped. A folder that cannot be listed at all answers 403.
- Any other route that hits a `PermissionError` answers **403** `{"detail": "Access denied"}` through an app-level exception handler, not 500.
- `_warn_unreadable()` logs each inaccessible path once at WARNING (`Cannot access <path>: <error>`), with a bounded dedup set.

### Security Headers

An HTTP middleware (`add_security_headers`) injects on every response:
`X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`,
`Referrer-Policy: no-referrer`, and a `Content-Security-Policy`. The CSP allows
`'unsafe-inline'` (required by the single-file inline CSS/JS frontend), the
Google Fonts import (`fonts.googleapis.com` / `fonts.gstatic.com`), and
`blob:`/`data:` sources used by the media and PDF.js viewers. Headers are set
with `setdefault`, so an endpoint may override them if needed.

### Optional Authentication

Set both `HOARD_AUTH_USER` and `HOARD_AUTH_PASS` to require authentication on
every request (`require_basic_auth` middleware). When either is unset, auth is
disabled and behavior is unchanged. Credentials are compared in constant time.
This is meant for exposing Hoard behind a reverse proxy or direct HTTPS without a
full account system — use HTTPS so the Basic credentials are not sent in clear text.

Since BL-123 the middleware accepts **either** a signed session cookie **or**
Basic. See *Authentication (BL-011, BL-123)* below for the cookie, the withheld
`WWW-Authenticate` header and the exempt shell paths.

**One route is exempt: `/healthz`.** The container's `HEALTHCHECK` has no
credentials to offer, and before the exemption existed, enabling auth marked
every deployment `unhealthy`. The exemption is an **exact path match** — a
prefix test would let `/healthz-anything` past the guard — and the route
discloses nothing (see below).

Startup prints the auth state either way, so an open instance is visible in the
container log rather than indistinguishable from a protected one:

```
Auth: HTTP Basic enabled for user 'david'
Auth: DISABLED — every endpoint is open, including file deletion and moves. …
```

Auth stays **off by default**: turning it on unconditionally would cut off every
LAN instance at its next restart.

### VR 180° detection (BL-121)

None of the sampled VR files carry spherical metadata (no `st3d`/`sv3d`), so the
server has only the file name to go on — `guess_vr_from_name()` matches `vr180`,
`180x180`, `3dh`, `sbs`, a standalone `lr`, and `oculus(-|_| )?rift`. A bare
`180` was tried and removed: it flagged ordinary files such as
"Episode 180 - The Long Goodbye.mkv" and recognised nothing the other patterns
had missed.

The second clue, a 2:1 aspect ratio, is checked **in the player**, not here: the
listing has no pixel dimensions, and obtaining them would mean one `ffprobe`
subprocess per entry on every folder open. The `<video>` element already knows
them by the time it matters.

Measured on a 24-file sample: the name alone recognises 15, the ratio covers the
rest. `vr_hint` (the guess) and `vr_mode` (the explicit choice) are both exposed
on video entries of `/api/files` and `/api/search`; the explicit choice always
wins, including `"off"` on a file the guess got wrong.

### API Endpoints

| Method | Route | Description |
|--------|-------|-------------|
| GET | `/api/files?path=` | List folder contents. An entry the server cannot stat is skipped; a folder it can stat but not read or traverse is listed with `folder_state: "new"` and no gallery detection. Each unreadable path is logged once at WARNING. **403** when the folder itself cannot be listed |
| GET | `/api/progress?path=` | Read watch progress for a file |
| POST | `/api/progress?path=` | Save `{position, duration, final?}` (clears the explicit watched flag; `final` on pause/close copies it to Stash at once) |
| POST | `/api/progress/watched?path=` | Set `{watched}` without playing the media; unmarking rewinds the position |
| DELETE | `/api/files?path=` | Delete a file or folder (drops progress/segments/tags of the entry and, for a folder, of everything below it) |
| POST | `/api/files/move?path=` | Move to `{destination}` (relative path), optional `{overwrite}` — starts a background job; **409** with `{code: "destination_exists", name, overwritable}` when the target is taken, `{code: "same_location"}` when it is the file's own place |
| POST | `/api/files/mkdir` | Create a folder `{path}` |
| POST | `/api/files/rename?path=` | Rename to `{new_name}` (base name only); migrates progress/segments/tags, including folder descendants |
| GET | `/api/subtitles?path=` | List sidecar subtitles for a video (same folder, sharing its stem) |
| GET | `/api/subtitle?path=` | Serve a sidecar subtitle converted to WebVTT (.srt/.ass → VTT, .vtt passthrough) |
| POST | `/api/files/cut` | Cut video via ffmpeg `{path, start, end, output}` |
| GET | `/api/segments?path=` | List segments for a file (ordered by creation) |
| POST | `/api/segments?path=` | Add a segment `{seg_in, seg_out}` → `{id}` |
| DELETE | `/api/segments/{id}` | Delete a segment by id |
| POST | `/api/files/export-segments?path=` | Export segments `{mode, destination, keep_original}` — starts a background job |
| GET | `/api/jobs` | Status of ongoing background jobs (ffmpeg cuts, downloads) |
| GET | `/api/quick-folders` | List pinned folders |
| POST | `/api/quick-folders` | Pin a folder `{path}` |
| DELETE | `/api/quick-folders?path=` | Unpin a folder |
| GET | `/api/initial-sweep?path=` | Read the effective initial-sweep config for a folder |
| POST | `/api/initial-sweep` | Set a folder override `{path, seconds}` |
| DELETE | `/api/initial-sweep?path=` | Remove a folder override and fall back to the global default |
| GET | `/api/browse?path=` | Browse the directory tree (used by the move modal) |
| GET | `/healthz` | Liveness probe for the container `HEALTHCHECK`. **The only route reachable without credentials.** Checks the database and the media root; answers `{"status": "ok"}`, or `503` and `{"status": "error"}`. Says nothing else — no version, no paths, no counts. |
| GET | `/api/settings` | Read user settings |
| POST | `/api/settings` | Save user settings |
| POST | `/api/vr-mode?path=` | Remember how a file is rendered: `{mode: "off"\|"flat"\|"sbs"}` |
| GET | `/api/media-info?path=` | Read on-demand playback metadata via ffprobe |
| GET | `/api/file?path=` | Serve any media file (video/image/audio/PDF) with `Range` support (native seeking) |
| GET | `/api/transcode?path=` | Transcoded stream via ffmpeg |
| GET | `/api/gallery/list?path=` | Ordered sequence of a gallery folder (own level): `{count, items:[{path, type}]}` |
| GET | `/api/thumbnail?path=` | On-the-fly downscaled JPEG thumbnail of an image (ffmpeg, no cache) |
| GET | `/api/archive/list?path=` | Ordered image names inside a ZIP/CBZ/CBR archive |
| GET | `/api/archive/image?path=&index=` | Serve the Nth image from an archive |
| GET | `/api/archive/thumbnail?path=&index=` | Downscaled thumbnail of the Nth archive image (ffmpeg) |
| POST | `/api/download` | Download a web video via yt-dlp `{url, cookies?, referer?, title?}` |
| POST | `/api/jobs/{job_id}/cancel` | Cancel a pending or running download job |
| DELETE | `/api/jobs/{job_id}` | Remove a completed/failed/cancelled job from the in-memory store |
| GET | `/api/downloads` | Persistent download history `?limit=&offset=&status=` → `{total, items}` |
| DELETE | `/api/downloads` | Clear the whole history (files untouched) |
| DELETE | `/api/downloads/{id}` | Remove one history entry |
| POST | `/api/downloads/{id}/retry` | Queue the same URL again from a history entry → `{job_id}` |
| GET | `/api/logs` | Tail of the log file `?lines=&level=` → `{enabled, path, retention_days, lines}` |
| POST | `/api/restart` | Terminate the process so the supervisor restarts it `{force?}` → `{ok, supervised}` |
| POST | `/heresphere` | HereSphere library for FramePlayerX: `{access: 1, library: [{name, list: [scene URLs]}]}` — see [HereSphere API](#heresphere-api-feat-heresphere) |
| POST | `/heresphere/scan` | HereSphere scan: `{scanData: [{link, title, duration?, dateAdded, isFavorite, tags}]}` for every listed scene |
| POST | `/heresphere/scene/{id}` | HereSphere scene: title, duration (ms), projection/stereo/fov, one media source on `/api/file`, `eventServer`. **404** for an id outside `MEDIA_ROOT`, undecodable, or not a video |
| POST | `/heresphere/events` | Playback event `{id, event, time}` (event 0 open · 1 play · 2 pause · 3 close, time in ms) → writes `progress` |
| POST | `/api/fpx/play` | Open a video in FramePlayerX `{path, origin, wait}` → session snapshot. **409** without `fpx_host`, **400** host off the LAN, **502** unreachable, **503** FPX not running (`wait: false` only) — see [FramePlayerX handoff](#frameplayerx-handoff-feat-fpx-handoff) |
| GET | `/api/fpx/status` | Current handoff session `{active, id, path, name, state, reason, position, duration}` |
| POST | `/api/fpx/stop` | Abandon the follow-up ("Reprendre ici"): save the position, close the connection |
| GET | `/api/stash/status` | Stash set up and answering: `{enabled, folder?, prefix_set?, ok?, version?, identify_sources?, error?}` — see [Stash](#stash-feat-stash) |
| POST | `/api/stash/test` | "Tester la connexion" `{url?, api_key?}` → `{ok, version, identify_sources}` or `{ok: false, error}`; the stored key only goes to the stored URL |
| GET | `/api/stash/folder?path=` | Stash's scenes for the files of one folder of the Stash folder: `{scenes: {rel: {id, title, rating, studio, performers, tags, markers, interactive, play_count}}, error?}` |
| GET | `/api/stash/scene?path=` | Stash's scene for one video: `{scene: {...} \| null}` |
| GET | `/api/stash/scene/{id}/{kind}` | Proxy of Stash's generated media (`screenshot`, `preview`, `webp`, `vtt/thumbs`, `vtt/sprite`, `vtt/chapter`, `funscript`); accepts a signed URL |

### HereSphere API (FEAT-HERESPHERE)

FramePlayerX, the native VR player on the Steam Frame, speaks the HereSphere JSON API; Hoard exposes it under `/heresphere` so the headset can browse Hoard's groups and report playback into `progress`.
The contract was read from FramePlayerX's sources (v0.18): see `.backlog/FEAT-HERESPHERE/PRD.md`.

- **Every route is a `POST` with a JSON body.** FramePlayerX puts `username`/`password` in the body *and* sends them as HTTP Basic to the source's origin. Hoard checks Basic only, through `require_basic_auth`, like any other route; the body fields are ignored. It sends no `Sec-Fetch-*`, so `reject_cross_site_writes` lets it through, while a cross-site browser request is still refused.
- **Scene id** = the relative path, base64url without padding (`_heresphere_id`). Decoding goes through `safe_path()`; out-of-root, undecodable and non-video ids all answer 404 (`_heresphere_file`). Like `progress`, a renamed or moved file changes id.
- **URLs are root-relative** (`/heresphere/scene/<id>`, `/api/file?path=…`, `/heresphere/events`). FramePlayerX resolves them against the URL the user typed. Behind the Synology reverse proxy the backend sees plain HTTP and cannot know the client's scheme and host, so an absolute URL built server-side could be wrong.
- **Groups** (`_heresphere_groups`): *En cours* (position > 0, below `watched_threshold`), *Récemment vus* (by `progress.updated_at`, 50 at most), *Non vus* (videos of the quick folders with no progress, newest first), then one group per quick folder (walked recursively, 1000 videos at most). Empty groups are dropped. No whole-NAS group: walking `MEDIA_ROOT` on every open would cost the NAS too much.
- **Format**, in the web player's order: the file's `vr_modes` row (`off` → `perspective`/`mono`, `flat` → `equirectangular`/`mono`/180°, `sbs` → `equirectangular`/`sbs`/180°), then `guess_vr_from_name`, then the 2:1 shape (`_ratio_says_sbs180`, same rule as `_vrRatioSaysSbs180`).
- **ffprobe** is used only by the scene document and by events, when `progress` has no duration or the format needs the shape. Results are cached in memory by path, size and mtime (`_heresphere_probe`). The scan never probes: it gives the duration only when `progress` knows it.
- **Events**: 1, 2 and 3 write `time / 1000` as the position, with `updated_at`; 0 writes nothing. The event has no duration, so it is taken from `progress`, else from ffprobe. The file is marked watched past `watched_threshold`, as in the web player. FramePlayerX sends no periodic tick and reads no resume position from the server: it keeps its own on the headset.
- **Not done yet**: favourites (`writeFavorite` absent) and thumbnails (`thumbnailImage` absent — FramePlayerX makes its own).

### FramePlayerX handoff (FEAT-FPX-HANDOFF)

The reverse of the HereSphere API: browse in Hoard, play in a native headset player, FramePlayerX (FPX) or VideoFrameVR (BL-155), picked by `remote_player`. The backend drives the player's **DeoVR remote** on TCP **23554** (open to the LAN, no pairing), read in FPX's sources (`crates/fp-remote/src/deovr.rs`) and in DeoVR's remote-control documentation and sample client (`DeoVRRemoteControl.cs`) — see `.backlog/FEAT-FPX-HANDOFF/PRD.md`.

- **Framing**: 4-byte little-endian length, then UTF-8 JSON. The player reports `{path, duration, currentTime, playbackSpeed, playerState}` (`playerState` 0 playing, 1 paused) on every change and at least every second while playing. A client message whose `path` differs from the open one opens it, then speed, seek (`currentTime`) and play/pause apply in that order.
- **Heartbeat**: the session sends a zero-length frame every `FPX_HEARTBEAT` (1 s) from its reader thread. DeoVR drops a client after 3 s without one; FPX ignores it. A failed send ends the session as `disconnected`.
- **Two dialects for "nothing open"** (`remote_player`): **`fpx`** sends a zero-length ping every second whatever its state, and `{}` when nothing is open; **`deovr`** (DeoVR, VideoFrameVR) sends JSON only while a video is open and a zero-length frame when nothing is, never `{}`. No traffic cue tells them apart, hence the setting. In `deovr` mode an empty frame goes through the same path as FPX's `{}`.
- **Settings** (server-wide, in `settings`): `fpx_host` (bare name or IP; a literal IP must be on the LAN at save time; `''` = off) `remote_player` (`fpx`, the default, or `deovr`; anything else is refused with 422), and one Steam id per player, `fpx_steam_gameid` and `deovr_steam_gameid` (digits; the 64-bit id of `steam://rungameid/`, `(AppId << 32) | 0x02000000` for a non-Steam shortcut). VideoFrameVR's installer adds a non-Steam shortcut whose AppId is per account (Steam's, or `crc32(exe + name) | 0x80000000` when it edits `shortcuts.vdf`), so there is no fixed id to ship. The port is fixed (`FPX_PORT`). Error `detail`s name the selected player (`REMOTE_PLAYERS`).
- **Host check** (`_fpx_addresses`): the name is resolved and **every** address must be on the LAN (`_is_lan_address`: RFC 1918, loopback, link-local, CGN, IPv6 ULA); the connection then goes to those addresses, not to the name.
- **Save-time warning** (`_fpx_host_warning`): when `fpx_host` changes to a name, `POST /api/settings` resolves it after the commit and returns `{"ok": true, "warnings": [...]}` if it does not resolve or resolves off the LAN. The value is saved anyway; the page shows the warning for 8 s. A NAS that resolves through a public DNS never knows `.lan` / `.local` names.
- **Failure log**: every 409/400/502 of the handoff also writes a `WARNING` line prefixed `fpx:` with the host, the port and the error class (`gaierror`, `ConnectionRefusedError`, `TimeoutError`, `BrokenPipeError`…). The signed URL and the frame are never logged.
- **Open** (`POST /api/fpx/play {path, origin}`): `origin` is the page's `location.origin`, since behind the reverse proxy the backend cannot tell which scheme and host the headset uses. With `wait: true` (the default), connection attempts are retried for `FPX_CONNECT_WINDOW` (20 s) while FPX starts. With `wait: false` (`_fpx_probe`, BL-146), there is one attempt per address, all within `FPX_PROBE_TIMEOUT` (1 s); a miss answers **503** and logs at INFO, since it only means FPX is closed. The page probes first: on 503 it opens `steam://rungameid/…` and asks again with `wait: true`; otherwise it never opens the link, because SteamOS answers it with "already running" when FPX runs, and the overlay tells the user FPX is behind Chromium. The probe stays short so the `steam://` link that follows is still within the click's user activation. One message is sent: `{"path": <signed URL>, "currentTime": <resume>, "playerState": 0}`. The resume position is the web player's: the saved position unless the file is past `watched_threshold`.
- **Signed URL**: `/api/file?path=<rel>&exp=<unix>&sig=<HMAC>` with a 12 h lifetime (`FPX_URL_TTL`). The key derives from the session secret and the current credentials (`_fpx_file_key`), so rotating `HOARD_SECRET_KEY` or changing the password revokes it. `require_basic_auth` accepts it **only** on `/api/file`, each of `path`/`exp`/`sig` present exactly once; every other route ignores it.
- **Follow-up** (`_FpxSession`, one daemon thread per playback, one session at a time): until the player reports our URL (matched on the signature), "nothing open" and other paths are its state from before the open and are ignored (`FPX_OPEN_TIMEOUT`, 60 s, ends the session as `not_opened`). Then the position is written to `progress` every `FPX_SAVE_INTERVAL` (10 s), on pause and at the end, through `_store_position` (shared with HereSphere events, same watched rule). The session ends on "nothing open" (`closed`: `{}`, or an empty frame in `deovr` mode), another path (`replaced`), a dropped connection or 15 s without any frame (`disconnected`), `POST /api/fpx/stop` (`stopped`) or a new play (`replaced`). If the first report is more than 5 s short of the resume point, the seek is sent again once, without `path`.
- **Frontend**: `openMedia` hands a video to `playInFpx` when the device toggle is on and `fpx_host` is set. The request goes out, then `steam://rungameid/<id>` is opened with the selected player's id (`remotePlayerGameid`), both inside the user gesture; without an id the overlay says to start the player, and the backend still waits `FPX_CONNECT_WINDOW`. Every label names the selected player (`remotePlayerName`). On a failed open the overlay stays, turned into the error (`_fpxSetError`: the server's `detail`, button "↩ Retour"), because the steam:// link has usually put FPX in front and a toast would be gone by the time the user is back. The overlay `#fpx-overlay` (a `gp-modal`, B = "Reprendre ici" / "Retour") polls `/api/fpx/status` every 1.5 s and once more when the page becomes visible; at the end it refreshes the folder and puts the pad cursor back on the video (`_gpCursorToPath`).
- **Device-local toggle**: `localStorage['fpx_handoff']`, the fourth `localStorage` key after `volume`, `sbs_global` and `gamepad_profile`. Only the headset hands off: the PC and the Deck keep playing in Hoard. Set in *Settings → 🥽 Lecteur du casque* or from the pad menu, where a video also gets the other way to play it (*Lire ici* / *Lire dans FramePlayerX*).

### Stash (FEAT-STASH)

Hoard sorts and plays; [Stash](https://stashapp.cc) (v0.32, GraphQL on `/graphql`) keeps and describes the videos of one folder, `[[_keep` by default. See `.backlog/FEAT-STASH/PRD.md` for the decisions.

- **Settings** (server-wide, in `settings`): `stash_url` (`''` = feature off: no request, nothing changes), `stash_api_key` (in `SECRET_SETTINGS`, write-only: `GET /api/settings` returns `stash_api_key_set` only; omitted = unchanged, `''` = cleared), `stash_folder` (relative to `MEDIA_ROOT`), `stash_path_prefix` (the same folder as Stash's container sees it), `stash_identify`. Changing `stash_url` without sending a key in the same request clears the stored key, so the key never reaches an address it was not entered for.
- **Client** (`_stash_gql`): `urllib`, key in the `ApiKey` header, 5 s timeout (`STASH_TIMEOUT`), redirects **refused** (`_StashNoRedirect`: urllib would carry the header along). Errors become `StashError` with a readable cause (unreachable, 401/403, non-JSON or non-GraphQL answer, GraphQL `errors`) and are logged as `WARNING stash: <what> failed (<url>): <cause>`. The browser never talks to Stash.
- **Paths**: `_stash_path_for` / `_hoard_rel_for` swap the `stash_folder` prefix for `stash_path_prefix` and back (Stash's separator read off the prefix). Scenes are looked up with `findScenes(scene_filter: {path: {modifier: MATCHES_REGEX}})`; every path is escaped by `_stash_regex_escape` (a backslash before each ASCII punctuation character, which Go's RE2 reads literally) because the folder name starts with `[[`, and each returned file is matched back to the exact path.
- **Media proxy**: `GET /api/stash/scene/{id}/{kind}`, `kind` in `STASH_MEDIA_KINDS` (`screenshot`, `preview`, `webp`, `vtt/thumbs`, `vtt/sprite`, `vtt/chapter`, `funscript`), numeric id; anything else is 404 before any request. Range is passed through. For HereSphere, `_stash_media_url` signs `stash:{id}/{kind}` with the FPX file key (12 h); `require_basic_auth` accepts that signature on this route only.
- **Background workers** (`_stash_submit`): two single threads, each keeping its order — `files` for arrivals and departures, `progress` for position copies, so a scan that runs for minutes while Stash generates previews never holds a pause back. Nothing they do reaches the user; failures are logged.
- **Arrivals** (BL-148, `_stash_declare`): queued after every job that writes a video into the folder — `_run_move`, `rename_path`, `_run_cut`, `_run_export_segments` (`_stash_after_move`, `_stash_after_export`). `metadataScan` on the moved path (a file, or a whole folder at once) with covers, previews, sprites and phashes, `findJob` polled until `FINISHED` (a job gone from the queue counts as done; past `STASH_SCAN_TIMEOUT`, 10 min, Hoard stops waiting and looks the scenes up anyway), then per video: scene by path, `sceneSaveActivity(resume_time)`, `sceneAddPlay` when watched, and `metadataIdentify` when `stash_identify` is on and Stash has sources (stash-box endpoints, then scene scrapers supporting `FRAGMENT`).
- **Progress** (BL-149): `_record_progress` is the one place playback writes `progress` — web player, list "mark watched", HereSphere events, FPX follow-up. After the commit it calls `_stash_progress_written`, which does nothing outside the folder and otherwise queues a copy at most every 30 s per video (`STASH_SYNC_INTERVAL`), at once when `final` (web player pause/close, HereSphere pause/close, FPX pause/end) or on the passage to watched (which also adds a play). `POST /api/progress` takes `final`.
- **Display** (BL-149): `GET /api/stash/folder?path=` (one `findScenes` for the folder's own files, cached 3 min; a failure is cached 30 s so a dead Stash does not cost every listing a timeout) and `GET /api/stash/scene?path=`. The page calls them after drawing the list or opening the player. HereSphere scenes and scan entries get `thumbnailImage`, `thumbnailVideo`, tags `Performer:`, `Studio:`, `Tag:`, markers as timed `Marker:` tags (ending at the next marker, else after 20 s), `rating` (`rating100 / 20`) and `scripts` when the scene is interactive.
- **File operations** (BL-150, `_stash_plan`): a move, rename or delete is classified against the folder — `arrive`, `leave`, `within`, `none` — and the folder itself or an ancestor is refused (409 `stash_folder`). `leave` and `within` first check Stash (`_stash_require`: version query; 503 `stash_unavailable` when unreachable or `stash_path_prefix` is empty) so a refusal comes before anything moves. A video moved or renamed within goes through `moveFiles` (Stash moves the file; Hoard checks it landed, then migrates its rows); a video Stash does not know yet is moved on disk and declared. A folder moved within is moved on disk and rescanned: Stash's scan recognises known files at new paths by fingerprint. That rescan is not an arrival (`_stash_declare(arrival=False)`): no play is added and nothing is identified again. A delete within goes through `sceneDestroy(delete_file, delete_generated)`, or `deleteFiles` for that file alone when the scene holds several; a refusal is 502 `stash_refused` and the file stays. `leave` moves on disk, then `sceneDestroy` without `delete_file` in the background. Error `detail`s are `{code, message}`; the page shows `message`.
- **Tags and rating** (BL-152): for a video of the folder, the Tags window, the tag filter bar and the gamepad menus work on Stash, never on `file_tags`. `GET /api/stash/tags` lists Stash's tags (`findTags`) most used first (`scene_count`); `GET/POST/DELETE /api/stash/scene-tags?path=` read, add and remove a scene's tags (`sceneUpdate` with the full `tag_ids`); `POST /api/stash/rating?path=` `{rating: 1..5 | null}` writes `rating100 = stars × 20`, `null` clears it. A tag is matched case-insensitively against Stash's names and created (`tagCreate`) only when absent; Stash's case is kept. `_stash_edit_target` reads the scene fresh (no cache) and refuses with a `{code, message}` detail: 409 `stash_not_here` (not a video of the folder, or Stash off), 503 `stash_unavailable` (no prefix), 502 `stash_unavailable` (unreachable), 404 `stash_no_scene` (not scanned yet). A refused write is 502 `stash_refused`. Every write drops the server's scene cache (`_stash_invalidate`); the page patches its own entry and folder cache (`_stashApplyScene`) and redraws. In the list, `decorateStashEntries` copies each scene's tags, rating and title onto the entries (`stashTags`, `stashRating`, `stashTitle`); `entryTags(e)` returns the Stash tags for videos of the folder (badges, filter bar, gamepad filter list) instead of `e.tags`, and `displayName(e)` the title when there is one (name column, sort by name; search stays server-side on file names). After `metadataIdentify`, `_stash_declare` waits for the identify job and drops the scene cache, so a list read between the scan and the end of the identification does not keep a scene without title, studio or performers.
- **Keep / keep to edit** (BL-153): settings `stash_tag_identify` (default `Identify`), `stash_tag_edit` (`Edit`), `edited_folder` (`''` = `[[_edited` beside `stash_folder`, `_edited_folder`). Every arrival (`_stash_declare(arrival=True)`) gets the Identify tag, plus Edit when the move carried `stash_edit: true` (`POST /api/files/move`; 409 `stash_not_here` unless the move arrives in or stays within the folder; within, `_stash_tag_videos`). Tags are matched case-insensitively and created once (`_stash_get_tag`); `_stash_add_tags` reads the scene fresh and only ever adds. After `metadataIdentify`, the tags are added again, so an identification that rewrote them cannot drop Identify. **No code path removes Identify**; the only removal is the Tags window's ✕. Exports: `_stash_after_export` queues one ordered task (`_stash_export_followup`): read the source's scene with `_STASH_INHERIT_FIELDS`, declare the cuts that landed in the folder and give each the source's title, date, details, URLs, rating, studio, performers and tags minus Edit (`_stash_inherit`; no `stash_ids`, not identified again), then forget the source's scene if the original left the folder. With Stash set, `POST /api/files/export-segments` sends the original to the edited folder (created if missing; a same-named file there leaves it in place with a `move_error` the job card shows), refuses 409 an edited folder inside the Stash folder, and requires Stash (503) when the cut lands in the folder or the original leaves it. Without Stash, the original follows the cut as before.
- **Special tags** (BL-154, page only): the Identify and Edit tags (names from the settings, matched case-insensitively by `_isStashTechTag`) are Hoard's state, not ordinary tags. `entryTags()` drops them for a video of the folder, so the filter bar, the row badges, the gamepad tag list and the Tags window's list never show them; the suggestions skip them too. The filter bar starts with two special chips (`stashSpecialFilter`: `null`, `'edit'`, `'identify'`, one at a time, ANDed with `activeTagFilter`; `_stashSpecialFilterKeeps` reads the raw `stashTags`), then Stash's tags. The Tags window shows two switches (`#tag-modal-special`, `toggleStashSpecialTag`) that add or remove the technical tag through `POST/DELETE /api/stash/scene-tags`. The API still returns every tag as Stash has it, and the HereSphere tags (`_stash_heresphere_extras`) are unchanged. `_setMediaActive(active, video)` also sets `#main.video-active` while a video plays beside the list (desktop width): CSS then hides each row's `.entry-tags`, everywhere, not only in the Stash folder.
- **Frontend**: *Settings → 🗄 Stash* (the identify toggle shows once `/api/stash/status` or the test reports sources); `decorateStashEntries` after every `renderFiles` (thumbnail in `.entry-icon`, `.stash-meta` line); `loadStashPlayer` on `playVideo` (markers in `#stash-markers`, sprite cues parsed from `vtt/thumbs` and shown in `#stash-hover` on mouse hover, never on touch).

### Galleries

A folder is treated as a **gallery** — a single media read page by page — when it is a
**leaf** folder: more than 3 images, no video, and **no sub-folders** (own-level scan
only, natural sort). A folder that contains sub-folders is a browsable container, so a
folder of galleries shows each sub-folder as its own gallery instead of flattening
everything into one huge sequence. `/api/files` reports a gallery with
`media_type: "gallery"` plus its own `progress` (resume is anchored on the folder path:
`position` = page index, `duration` = page count). Archives (`.cbz`/`.cbr`/`.zip`) are
the other gallery support and share the same viewer.

Non-image files inside a gallery are **passengers** (PDF/audio/archive/text): they
keep their position in the sequence and are previewed (PDF first page and text are
rendered client-side; others show an icon). Unsupported files are skipped. The
thumbnail strip serves the **full images, downscaled by the browser** (`/api/file` /
`/api/archive/image`), lazily (only when scrolled into view) — this keeps thumbnailing
off the NAS CPU. The ffmpeg thumbnail endpoints (`/api/thumbnail`,
`/api/archive/thumbnail`) remain as a lightweight fallback, hard-capped at
`THUMBNAIL_MAX_CONCURRENCY` concurrent processes (excess requests get 503), but are not
on the gallery hot path.

### Native Playback Versus Transcode

Hoard now fetches `/api/media-info` before playback when possible, then uses the returned container and codec metadata to decide whether native playback is likely safe.

The frontend applies a layered decision ladder:

1. `video.canPlayType()` against the combined container/codecs MIME string.
2. `navigator.mediaCapabilities.decodingInfo()` when the browser exposes it and the metadata is complete enough.
3. `/api/file` by default for the safe baseline and for `probe` formats such as HEVC-in-MP4, even if browser capability APIs stay conservative.
4. `/api/transcode` immediately only for explicit `fallback` formats, or later when native playback still fails at load time.

See `docs/native-playback.en.md` for the compatibility matrix and the implemented strategy.

### SQLite Schema

```sql
CREATE TABLE progress (
    path TEXT PRIMARY KEY,
    position REAL DEFAULT 0,
    duration REAL DEFAULT 0,
    cut_in REAL DEFAULT NULL,
    cut_out REAL DEFAULT NULL,
    watched INTEGER DEFAULT 0,   -- explicit state, wins over the position percentage
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE quick_folders (
    path TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE initial_sweep_folders (
    path TEXT PRIMARY KEY,
    seconds INTEGER NOT NULL,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE vr_modes (
    path       TEXT PRIMARY KEY,
    mode       TEXT NOT NULL,          -- "off" | "flat" | "sbs"
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE segments (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    path    TEXT NOT NULL,
    seg_in  REAL NOT NULL,
    seg_out REAL NOT NULL
);
-- index: idx_segments_path ON segments(path)

CREATE TABLE downloads (
    id          TEXT PRIMARY KEY,   -- job uuid
    url         TEXT NOT NULL,
    title       TEXT,               -- bookmarklet page-title hint
    output_name TEXT,               -- final filename
    output_path TEXT,               -- path relative to MEDIA_ROOT
    status      TEXT NOT NULL,      -- pending|resolving|running|done|error|cancelled|interrupted
    error       TEXT,
    created_at  TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    finished_at TIMESTAMP,
    referer     TEXT                -- needed to replay a direct CDN URL
);
-- index: idx_downloads_created ON downloads(created_at DESC)
```

### Initial Sweep

Initial sweep lets Hoard start a **brand-new video** at a configured offset instead of `0`.

- Global default: stored in the regular `settings` table as `initial_sweep_seconds`
- Folder override: stored in `initial_sweep_folders`, keyed by relative folder path
- Player action: the current playback position can be saved directly as the folder override from a single compact control in the player
- Folder override wins over the global default
- `0` means disabled
- Saved playback progress always wins over any initial-sweep rule

### Background Jobs

Video cuts (`/api/files/cut`) run in individual daemon threads. Web downloads use a sequential queue:

- **Phase 1 (immediate thread)**: when `POST /api/download` is called, a dedicated thread starts immediately, sets the job to `resolving`, fills in a filename preview from the `title` hint, then transitions to `pending` and adds the job to `queue.Queue`.
- **Phase 2 (queue worker)**: a single daemon thread (`dl-worker`) dequeues jobs one at a time and runs the yt-dlp download, preventing bandwidth overload.

**Job status lifecycle:** `pending` → `resolving` → `pending` (with filename) → `running` → `done` / `error` / `cancelled`. History rows can additionally carry `interrupted`, set at startup for jobs the process never finished.

All job state is held in memory in `_jobs: dict[str, dict]`. Fields prefixed with `_` are private and stripped before JSON serialization by `_job_for_api()`. The `/api/jobs` endpoint lets the frontend poll for progress.

**Download persistence.** `_jobs` is the hot store only — entries are purged `JOB_TTL_SECONDS` after reaching a terminal state and vanish on restart. Every meaningful transition of a `download` job is therefore mirrored into the `downloads` table by `_persist_download()`, which the `/api/downloads` history reads back. A DB failure there is logged and swallowed: persistence must never break a download.

At startup, `mark_interrupted_downloads()` flips any row still in a non-terminal state to `interrupted` — the process died mid-download, and without this the history would show jobs stuck `running` forever. Retention is driven by the `download_history_days` setting (`0` = keep forever, the default) and applied by `_purge_download_history()`.

**Retry (BL-084).** `_queue_download()` is shared by `/api/download` and the retry endpoint, so a relaunched download goes through the same SSRF validation, destination and sequential queue — a history row is not a free pass, the URL is revalidated. The `referer` is persisted precisely so a retry of a direct CDN URL survives origin checks; cookies are deliberately not stored (session credentials), so authenticated sites depend on the `download_cookies_path` setting.

**Worker resilience (BL-078).** `_download_worker_loop` catches every exception escaping `_run_download`. Before that fix, any unexpected error (a broken yt-dlp import, a job removed mid-flight) propagated out of the `while True` loop and killed the `dl-worker` thread permanently: all later downloads then sat in `pending` forever with no error surfaced anywhere. The handler now logs the traceback, marks the job `error`, and keeps the thread alive.

**Silent skip (BL-079).** yt-dlp does **not** overwrite an existing target and does **not** raise when it skips: `extract_info(download=True)` returns normally and the progress hook still fires `finished`. Hoard used to read that as success, so a download whose filename was already taken was reported `done` with no file written — the bookmarklet sends `document.title`, and one site often gives many videos the same title, so this lost files in bulk. Three guards now apply:

1. `_unique_output_stem()` frees the name up front (`Video.mp4` → `Video (2).mp4`), testing the `stem + "."` prefix via `iterdir()` — not `glob()`, since a stem may contain `[`.
2. The progress hook counts `downloading` events. Zero events means no bytes moved, i.e. a skip; the job becomes an `error` explaining the collision. This is the net for downloads started without a title, where the name cannot be reserved in advance.
3. `_confirm_download_landed()` refuses to mark a job `done` unless the file is actually on disk, and logs the absolute path and size.

The stored filename comes from `info["requested_downloads"][0]["filepath"]` — what yt-dlp actually wrote. The old code rebuilt it from `prepare_filename()` and forced `merge_output_format` onto the suffix, so a single-stream download written as `.webm` was recorded as a `.mp4` that never existed.

Titles are escaped with `_outtmpl_literal()` before entering the output template: `%` starts a field reference, so `Best of 50%(off) deal` produced the file `Best of 50NAeal.mp4`.

### Download Endpoint (`POST /api/download`)

**Request body** (`DownloadRequest`):

```json
{ "url": "https://cdn.example.com/video.mp4", "cookies": "name=value; other=foo", "referer": "https://example.com/posts/123" }
```

- `url` — required. The web page or direct video URL.
- `cookies` — optional. Raw `document.cookie` string captured by the bookmarklet. Converted to Netscape format and passed to yt-dlp.
- `referer` — optional. The original page URL. When provided, it is sent as the `Referer` HTTP header so CDNs that check the origin accept the request. The bookmarklet sets this automatically when a direct `<video>` source is detected.
- `token` — optional. The bookmarklet download token (see below). Ignored when the caller already authenticates normally, which is the case for the Hoard UI itself.

**Response:**

```json
{ "job_id": "abc123" }
```

### Authentication (BL-011, BL-123)

Two mechanisms, both accepted by `require_basic_auth`, for two different callers.

**HTTP Basic** — opt-in via `HOARD_AUTH_USER` / `HOARD_AUTH_PASS`. Kept, not
replaced: dropping it would break `curl -u`, a future native client and any
external reader.

**Signed session cookie** — what a browser uses after the login screen.

| Aspect | Choice | Why |
|---|---|---|
| Contents | `{u, exp}` + HMAC-SHA256, base64url | Signed, not encrypted: neither field is a secret; what matters is that it cannot be forged. The signature is verified **before** the payload is parsed. |
| Key | `HOARD_SECRET_KEY`, else a `session_secret` row minted on first use | Explicit key ⇒ revocation by rotation. No key ⇒ a fresh install works with no configuration. |
| Lifetime | 30 days, reissued once less than half remains | Without sliding renewal, "30 days" means "30 days after the first login", which brings back the retyping the feature removes. |
| `SameSite` | `Lax` | **Not optional.** Basic credentials are never sent cross-site, so a third-party page could not trigger anything. A cookie would be — against an API exposing `DELETE /api/files` and `POST /api/files/move`. Lax is what closes that door. |
| `Secure` | `HOARD_COOKIE_SECURE`, default on | The backend is spoken to in plain HTTP behind the Synology reverse proxy, so it cannot detect HTTPS. A setting, not introspection. |
| `HttpOnly` | always | Keeps the cookie out of reach of any script on the page. |

**`WWW-Authenticate` is withheld from browsers**, in every request mode. While it
is sent, the browser opens its own credentials dialog and the in-app login screen
never appears.

`_looks_like_a_browser()` decides, on three signals of which any one is enough: a
`Sec-Fetch-*` header, `text/html` in `Accept`, or `Mozilla` in the `User-Agent`.
Testing `Accept: text/html` alone — the first version of this — was wrong in
exactly the case that mattered. Measured, per client:

| Client | `Accept` | `Sec-Fetch-Mode` |
|---|---|---|
| navigation | `text/html,…` | `navigate` |
| `fetch()` | `*/*` | `cors` |
| curl | `*/*` | *(absent)* |

A page's first act is `fetch('/api/settings')`, which is indistinguishable from
curl by `Accept` alone — so it got the challenge, and **Firefox pops its native
dialog on a fetch**. Chrome suppresses that dialog for fetch/XHR, which is why a
Chrome-only check missed it and the defect reached production.

The challenge is kept for non-browsers, though **no client here needs it**:
`curl -u` sends `Authorization` on the *first* request, without waiting to be
challenged. Waiting for a challenge is Digest behaviour, not Basic. An earlier
version of this document claimed the opposite and used it to justify the
`Accept`-based split.

**The app shell is served without credentials** (`SHELL_PATHS`: `/`,
`/index.html`, `/service-worker.js`, `/manifest.webmanifest`). This follows from
the line above: with no native dialog and the page behind the guard, an
unauthenticated browser would get a blank 401 and no way in at all. Every
`/api/*` route stays guarded, so no file, setting or listing is reachable — what
the shell exposes is the app's structure, which is already public (the repository
is public and `frontend/index.html` can be read there).

**Middleware order**: `/healthz`, `/api/login`, `/api/logout` and the shell pass
straight through; then the download-token routes; then a valid cookie; then valid
Basic; otherwise 401.

**Frontend.** `#login-screen` carries `gp-modal` and deliberately no
`data-gp-close`, so the pad drives it and **B** cannot dismiss it — the same rule
as the PIN lock. Two entry points raise it: `init()` treats the first
`GET /api/settings` as the session probe, and `apiFetch()` raises it on any 401.
On success the caller is resumed rather than the page reloaded, so the open folder
and the playing file survive. Note `#login-form input:focus:not(.gp-cursor)` in the
CSS: an id rule outranks `.gp-modal .gp-cursor`, so a plain `outline: none` on
focus would erase the pad cursor exactly when the pad lands on a field.

**The PIN is a separate thing** and stays that way: it is a screen lock on an
already-authenticated session, this decides whether the server answers at all.

### Bookmarklet Video Detection

The bookmarklet decides what to send with `_bookmarkletPickVideo(doc, perf)` in `frontend/index.html`: a direct video URL, or `''` to send the page URL (no `Referer`). The main video is the largest `<video>` on screen, at least 400×225 rendered; smaller ones are previews, thumbnails and ad widgets. Its direct source wins. With a `blob:` source (MSE player) or no source, the page URL is sent, and the streaming manifests (`.m3u8` / `.mpd`) of the Performance API go along in the optional `candidates` field of `POST /api/download`: most recent first, no duplicates, at most 8, without the small videos' sources and preview names. That is what an MSE player loads (xHamster, 2026-12: its own `<id>_240p.m3u8`, fetched by XHR). Nothing else from the Performance API counts then (no `.mp4`, no largest resource), because its resource list holds the previews and ads around the player. Without a main video: known-host `<iframe>`, then the Performance API (initiator `video`, video extensions, largest resource), skipping the small videos' sources and URLs named `preview` / `thumb` / `sprite`.

Before that generic picker, `_bookmarkletSiteStream(loc, win)` handles sites whose page URL cannot work server-side. Today only xHamster (and its mirrors, yt-dlp's `_DOMAINS`): under French law it serves an age-verification page to anonymous requests from French IPs (yt-dlp/yt-dlp#15497), and the browser's proof of age is an HttpOnly cookie that `document.cookie` cannot forward. The function reads `window.initials.xplayerSettings.sources` like yt-dlp's `XHamsterIE`: the HLS master (`hls.url`, then `hls.fallback`) first, else the `standard` lists (h264 first; first `.m3u8`, else the highest-quality MP4). Obfuscated URLs (a hex ciphertext, whole or as the first path segment) are deciphered with a JS port of yt-dlp's seven `_ByteGenerator` algorithms. The stream URL goes out with the page as `Referer`; the backend hands it to yt-dlp's generic extractor, which sends the Referer and the cookie file on the playlist and segment requests. Not verified on a live page: anonymous fetches from France get the age page. Around 2026-12-07 xHamster changed the format: `hls` is keyed by codec (`hls.h264 = {url, fallback}`, `hls.av1`), and every URL is an opaque base64url-like string that neither this reader nor yt-dlp deciphers (yt-dlp/yt-dlp#18209). Since 2.9.17 the function takes `(loc, win, perf, out)` and, when the player data gives nothing, reads xHamster's CDN instead: the most recent `.m3u8` of the Performance API whose host is `*.xhpingcdn.com` or `*.xhcdn.com`. If its path holds `multi=` (the qualities on offer) and ends in `/<quality>.<codec>.mp4.m3u8`, the last segment becomes `_TPL_.h264.mp4.m3u8`, the master playlist with every quality (H.264: Hoard plays it without transcoding), and the player's own URL goes into `candidates` as its fallback. Nothing else counts on xHamster, neither the main `<video>`'s src nor another host: on 2026-12-07, during the pre-roll ad, the page held only the ad's playlists (`media-hls.saawsedge.com`) and the `<video>` played the ad's mp4 (`tsvideo.sacdnssedge.com`), and Hoard downloaded the ad. With no such playlist, the function returns `null`: the bookmarklet shows ❌ « Pub en cours ou vidéo pas encore lancée : relance l'envoi une fois la vidéo en lecture. » and calls nothing. This is a stopgap until yt-dlp/yt-dlp#18209 is fixed and its decipher can be ported. Return values: `''` (not a known site: generic picker), a URL (sent with the page as `Referer`), `null` (known site, nothing to send). Another site gets its own hostname test and reader in the same function.

The function is embedded as source text (`_bookmarkletInline`, newlines collapsed), so it may contain only `/* */` comments, must end every statement with `;`, and must not contain `%` followed by two hex digits. `tests/test_bookmarklet.py` extracts it between the `BEGIN/END bookmarklet-pick` markers and runs the embedded one-line form under Node with a fake DOM; the tests skip when Node is missing.

`candidates` (optional list of strings in the `/api/download` body; an older backend ignores it) is used by `_run_download` only when yt-dlp fails on the URL. Without a `Referer`, the URL is the page, and the candidates are what its MSE player loaded. With one, the URL is a source the bookmarklet resolved and the candidates are its fallbacks (xHamster's rebuilt master, then the player's own playlist; since 2.9.17), and the page is the `Referer`; the URL itself is never retried, and a source is never sniffed as a page. A site yt-dlp knows (X, Reddit, Vimeo...) keeps its extractor, with separate audio and every quality, instead of one raw playlist. `_select_manifest` then reads each candidate in order (same SSRF checks, `Referer` and cookies as below, 6 s in all) and drops live streams: an HLS media playlist without `#EXT-X-ENDLIST`, a master whose first variant is one, an MPD of `type="dynamic"`. The first video on demand wins; when every candidate that answered is live (a cam ad beside the player, the 2026-11-23 case), the job fails with "Seul un flux en direct a été trouvé (publicité ?) : rien à télécharger" (`DownloadRefused`), never a recording of the ad. A candidate that could not be read is no evidence of live: with no video on demand found, the first such one goes on to yt-dlp. Each candidate passes `_check_public_url` before it is read (a local one is dropped, never counted as unknown), and the chosen one again before yt-dlp. It is downloaded with the page as `Referer`. The bookmarklet's cookies are the page's `document.cookie`, so they go only to hosts of the page's site (the page's host, `www.` set aside, or one of its subdomains: `_same_site`, no public-suffix guess), as the browser would send them: never to a CDN or an ad host, neither in the probes nor in yt-dlp's cookie file. The history stores the candidates (`downloads.candidates`, JSON), so a retry gets the same second chance. Without `candidates`, a manifest URL sent directly gets the same live check before yt-dlp. The log line `download: manifest <url> is live, skipped / on demand / unknown` shows each verdict.

Before yt-dlp starts on a playlist (sent directly, or the candidate chosen), `_run_download` calls `_hls_upgrade_url`: an HLS playlist whose file name ends in `_<N>p.m3u8` (the player often starts with its lowest quality) is tried at 2160, 1440, 1080, 720, 480 and 360, highest first and only above N, query string kept. Each probe is a GET with the same `Referer` and cookies as yt-dlp (the persistent cookies file first, else the bookmarklet's cookies, never forwarded across a redirect), reads 512 bytes, and must answer 200 with a body starting `#EXTM3U`; the URL after redirects is kept. Every probe passes `_check_public_url`, and redirects go through the public-only opener. All probes share a 5 s budget (`HLS_UPGRADE_BUDGET`), 2 s each at most. The log says `download: upgraded 240p -> 480p` or `download: no higher quality than 240p`. It is a file-name convention, not a host list.

### Bookmarklet Download Token (BL-124)

The bookmarklet POSTs to Hoard from whatever third-party page the user is on. That
request is cross-origin, so the browser attaches **neither** the Basic credentials
**nor** the session cookie — `SameSite` withholds the latter deliberately, and
widening it would reopen exactly the door the attribute exists to close. The
bookmarklet therefore carries a token of its own.

- **Storage**: a `download_token` row in `settings`, minted by
  `_get_or_create_download_token()` on first read of `GET /api/settings`.
  `POST /api/download/token/regenerate` mints a new one and the previous one stops
  working at once — that is the revocation mechanism.
- **Transport**: in the request **body**, never in the URL or query string. A
  credential in a URL ends up in the reverse proxy's access log and in the browser
  history.
- **Scope**: `POST /api/download` and `POST /api/download/status`, nothing else.
  It travels inside a bookmark clicked on arbitrary sites, so it must not be able
  to list, move or delete anything. Comparison is constant-time
  (`hmac.compare_digest`).

**Why these two routes bypass the blanket middleware.** `require_basic_auth` runs
*outside* `CORSMiddleware` (Starlette's `add_middleware` stacks last-added
outermost), so a 401 raised there carries no CORS headers whatsoever. The browser
discards such a response, and the caller only ever sees an opaque `TypeError:
Failed to fetch`. Worse, the **preflight** `OPTIONS` was answered the same way, so
the real POST was never even sent. The bookmarklet's `.catch` branch reported this
as a CSP problem — which is why the failure looked like a site incompatibility
rather than an authentication one. These two paths are listed in
`DOWNLOAD_TOKEN_PATHS` and authenticate themselves via `_require_download_auth()`,
so their 401 travels back out through `CORSMiddleware` and is readable by the
caller.

**CORS exists for these two routes only.** `BookmarkletCORSMiddleware` applies `CORSMiddleware` (`allow_origins=["*"]`, `POST`, `Content-Type`) to the paths in `DOWNLOAD_TOKEN_PATHS` and to nothing else.
The UI is served by the same process and needs no CORS header; a wildcard on the whole API would let any page the user visits read and drive Hoard whenever authentication is off.

**Writes from another site.** Without CORS a third-party page can no longer read responses, but it can still send a request that needs no preflight — a `POST` with no body, such as `/api/restart` or retrying a download.
`reject_cross_site_writes` refuses (403) any `POST` / `PUT` / `PATCH` / `DELETE` whose `Sec-Fetch-Site` is `cross-site` or `same-site`, outside `DOWNLOAD_TOKEN_PATHS`.
A request without `Sec-Fetch-*` (curl, a native client) goes through: it is not a browser a third-party page can drive.

### Bookmarklet Progress (`POST /api/download/status`)

```json
{ "job_id": "abc123", "token": "…" }   →   { "status": "running", "progress": 42, "error": null }
```

A route of its own rather than a widened `GET /api/jobs`: the full job list would
hand any site the bookmark is clicked on the title, source URL and destination path
of every download. POST rather than GET so the token stays out of the URL.
Answers `404` for an unknown job id.

**Secrets in `settings`.** `GET /api/settings` returns the `settings` table
wholesale, so anything secret parked there ships to the frontend by default. The
`SECRET_SETTINGS` frozenset is the exclusion list; `pin_hash` is in it. The
download token is deliberately **not** — the frontend must read it to build a
working bookmarklet.

**Security (SSRF protection):** The endpoint rejects `file://` URLs and any host that resolves to localhost or RFC-1918 private addresses (`127.*`, `::1`, `192.168.*`, `10.*`, `172.*`).

**Cookie resolution order:**
1. Persistent `cookies.txt` file (path from `download_cookies_path` setting), if it exists.
2. Inline cookies from the request body, written to a temporary file.

The `download_cookies_path` setting is validated when saved via `POST /api/settings` (`_validate_cookies_path()`): the path must be absolute, end with `.txt`, exist as a readable file, otherwise the save is rejected with HTTP 422. An empty string clears the setting. This prevents pointing yt-dlp at an arbitrary file.

**yt-dlp options used:** `bestvideo+bestaudio/best`, `merge_output_format: mp4`. Output is saved to the `download_folder` setting (relative to `MEDIA_ROOT`, created if needed).

---

## Frontend Architecture (`frontend/index.html`)

The frontend is a single HTML file with inline CSS and JS. No framework, no bundler.

### JS Organisation

The JS is organised into commented functional sections:

- **Config & state** — constants, global variables
- **API helpers** — reusable `fetch` wrappers
- **Navigation** — folder loading, breadcrumb, LRU cache
- **File list rendering** — file list DOM rendering
- **Player** — controls, seekbar, position saving
- **Touch gestures** — touch event handling
- **Keyboard shortcuts** — `keydown` handler
- **Modals** — move, browse, cut
- **Quick folders** — pin management

### CSS Variables

All colour tokens are defined in `:root`:

```css
:root {
  --bg: #0e0e0f;
  --surface: #161618;
  --accent: #e8ff47;
  --seen: #3a5a3a;
  --inprogress: #5a4a1a;
  /* ... */
}
```

### Whole-interface side-by-side (PAD-SBS-UI)

XR glasses in 3D mode split the picture permanently, so the whole interface —
not just the player — has to be drawn once per eye. A toggle wraps everything
visible in `#app-root` and copies it into `#sbs-mirror`.

**Off costs nothing.** `#app-root { display: contents }` generates no box at
all, so the layout is byte-for-byte the one it had before the wrapper existed
(checked against the previous revision: every element's rect identical to the
hundredth of a pixel). `#sbs-mirror` is `display: none` and its shadow root is
emptied.

**The copy lives in a shadow root**, and that is load-bearing. Document-level
queries do not cross a shadow boundary, so `document.querySelectorAll('#filelist
.entry')` — which the pad cursor counts — and `.gp-modal` — which
`_gpOpenModal()` reads — keep answering with the originals alone. It also means
the ids can be kept inside the copy, which is what lets the page's own id-based
rules style it: the stylesheet is cloned into the shadow as is.

**A MutationObserver drives it, never a call at each render point.** BL-127
copied three windows from their three render functions because the three were
known; at the scale of the application a list filters, sorts and refreshes
itself during a download, and anything that requires each render point to be
declared will eventually miss one. A mirror frozen on a stale state is worse
than no mirror.

**Full copies are the fallback, patching is the routine.** A batch of mutations
is applied in place through a `WeakMap` from original element to copy;
`sbsCopy()` runs only on the first copy or when a batch cannot be applied.
Measured on a 2 000-entry folder (24 758 nodes):

| operation | cost |
|---|---|
| full copy (clone + insert) | ~50 ms |
| pad cursor step (patch) | 0.1 ms |
| sort / folder change (graft of the whole list) | ~70 ms, against ~26 ms without the mirror |
| scroll sync | ~20 ms, dominated by the copy's layout |

Two measurements shaped the design and are worth keeping in mind before
changing it. Reading `scrollTop` over every node cost **171 ms** on that folder —
each read makes the engine settle the layout again — so scroll containers are
found from the stylesheet (`sbsScrollSelector()`) instead of by walking.
And re-running the element queries every frame cost **30 ms per pad step**,
because the scroll selector ends in `[style*="overflow"]`, which no index can
answer; the pairs are therefore cached and rebuilt only when the copy is.

**What a clone does not carry** is transferred explicitly (BL-131): `value`,
`checked`, `selectedIndex`, a `<dialog>`'s open state and scroll positions.
Typing, ticking and scrolling produce no mutation at all, so `input`, `change`
and `scroll` are listened for in the capture phase. A password field's value is
never copied — only its length, as bullets.

**Pictures are repainted, not cloned** (BL-132). A cloned `<video>` plays
nothing and would mean a second download and a second decode; a cloned
`<canvas>` is blank, since a canvas's content is not in the DOM. Each `<video>`
becomes a `<canvas class="sbs-picture">` in the copy, and a rAF loop blits the
original into it — one download, one decode, one extra blit per frame. `<audio>`
and `<iframe>` are dropped. Verified in the network inspector: opening a video
or an image produces exactly one request.

**The VR canvas is the exception, and it is blitted from `_vrRender`.** A WebGL
canvas can only be read in the same task that drew it: once composited its buffer
is gone, unless the context is created with `preserveDrawingBuffer`, which costs
something on every frame whether the mirror is on or not. Copied from the generic
painter, the VR view came out as a black rectangle over the video — found by
review, not by the suite. `sbsBlitVr()` is therefore called at the end of
`_vrRender`, and the generic painter skips that pair.

**Real fullscreen is refused while the mode is on.** The fullscreen element goes
to the top layer, which ignores the transform that keeps each half's overlays
inside its half — the video would fill the whole screen, astride the split. Not a
corner case: the Deck has a touch screen, so `pointer: coarse` matches and the
pad's fullscreen button asks for the real one. `toggleFullscreen()` falls back to
the in-window kind.

**A 180° video is the one exception to "both eyes see the same picture".** That
rule is what makes the interface readable, and it holds for every screen and for
a flat video — but a 180° file *holds* two different pictures, one per eye, and
that difference is the relief. A first version coerced `setVrMode('sbs')` to
`'flat'` while the global mode was on, which showed the same eye twice and threw
the depth away; David reported it (relief with the screen mode off, none with it
on). `_vrRender` now detects `sbs && sbsIsOn()` and gives **a whole canvas to
each eye** instead of half a canvas to each: the right eye is drawn first and
blitted to the copy — a WebGL canvas is only readable in the task that drew it,
so the eye that goes to the copy must be the one in the buffer at that instant —
then the left eye is drawn over it and stays on screen. With one canvas per eye
nothing is stretched back, so `vr.sbsLayout` (auto/half/full) has nothing to act
on: the line leaves the pad menu and `cycleVrSbsLayout()` says so rather than
sitting inert. BL-127's per-window copies stay switched off, since the global
mirror already duplicates those windows.

**The toggle is device-local** — `localStorage['sbs_global']` — because the Deck
with the glasses wants it and the iPad must not inherit it, and because the PIN
screen is drawn before the settings are loaded.

### Which pad is read (PV-39)

`getGamepads()` lists every gaming device: joysticks, wheels and pedals too. `_gpPoll` reads **one** of them per frame, picked by `_gpPickPad()` with PadView's rule (PV-39):

1. a pad with `mapping === 'standard'` before the others;
2. among the best ranked, the most recently used — a button that went down, or an axis that moved more than 0.25 from where it last counted (`_gpAxisRef`). A button held does not count, nor does an axis at rest: a HOTAS can report a toggle switch as a button held for good, and a throttle can rest at full;
3. otherwise the first listed.

The choice is sticky: another pad takes over only when it is active and the chosen one is idle or worse ranked. With no standard pad listed (the Steam Frame's Chromium may report `''`), the non-standard pads are the best ranked, so a lone Frame pad, or two of them, still work. On a change, `_gpSwitchPad()` clears both pads' nav repeat, nav accumulator and stick-as-D-pad state; the held speed falls back because only the chosen pad feeds it; `_gpPrevButtons` is refreshed for every pad every frame, so a button already held on the new pad is not a press. The choice is exposed as `window.hoardPadChosen` (`{index, id, mapping}`) and shown as *Manette lue* in the *Settings → Gamepad* diagnostic. Connection toasts and the loop restart in `_gpScanConnected()` stay per pad.

### Random pick (FEAT-RANDOM, BL-156)

Page only, no backend change. `playRandomVideo()` draws from `_randomPool()` (the videos of `_gpRenderedList`, minus the open one) with `pickLeastRecent()`: videos ranked by last viewing, weight = cube of the distance to the end of the ranking, ties shuffled. The date is `last_watched` from `/api/files`; a video with no progress counts as never seen, since marking it unwatched stamps the row. `_playedHere` holds what this page has just played or drawn, because the list only learns it when the folder is fetched again.

### Gamepad profiles (PAD-PROFILES, BL-141)

Two profiles, picked in *Settings → Gamepad* or from the context menu, stored device-local in `localStorage['gamepad_profile']`: a Frame used one-handed must not change the Deck's pad.

- **`standard`** — `GP_DEFAULT_MAPPING`, `GP_BROWSER_MAPPING`, `GP_BROWSER_L1` and the stick roles in `_gpPoll`, unchanged. The user's `gamepad_mapping` overrides apply here only.
- **`frame_right`** — the Steam Frame's right controller alone: A, B, X, Y, R1, R2, right stick, R3. Buttons come from `GP_RIGHT_MAPPING` (`browser`, `player`, and `shift` for both contexts), resolved in `_gpDispatch` after the view layers and before the user overrides.

The two modifiers are named by role, once per frame in `_gpPoll`, and passed down to `_gpStickPadStep` and `_gpDispatch`: `shift` (jumps, delete, move; the standard profile's R1 layers) and `view` (the VR and flat-framing layers). The standard profile maps them to R1 (5) and R2 (7); `frame_right` swaps them — the trigger is the easier one to hold one-handed (David, 2026-12-02). The HUD keeps the physical button names.

In `frame_right` the right stick has three roles, decided per frame in `_gpPoll`:

| Context | Stick |
|---|---|
| List, or any window open (`_gpPadOwner()`, the same routing `_gpDispatch` uses: pad help, menu, modal, settings — including over the image viewer), or the shift (R2) held in the player | D-pad: `_gpStickPadStep()` dispatches 12..15 on the dominant axis past half-tilt, with the real D-pad's repeat timing (no repeat for player jumps); its state is kept per pad index and cleared when the loop changes pad (`_gpSwitchPad`) |
| Player, the view (R1) held | pan / look around, zoom (↕) with the shift (R2) too |
| Player otherwise | ↔ speed while held (`_gpApplySpeedStick`), ↕ volume — dominant axis only, so a push for speed does not drift the volume |

Windows need no code of their own: they already answer the D-pad buttons, and the stick sends those. The pad help (`openGpOverlay`) renders a separate map for this profile.

Both maps open with a profile group: the current profile, and A leading to the next one (`_gpNextProfile`). While the help is open, `_gpDispatch` gives A to `cycleGpProfile()` and redraws the help, so either hand alone can switch both ways — the standard profile's only other pad route, the context menu, opens with Select on the left controller. The help opens with Start in the standard profile and from the menu's *Aide manette* line in `frame_right`.

### Immersive VR through WebXR (BL-136)

The 180° modes draw both eyes into the page. A headset such as the Steam Frame
shows that page as a flat window, so the side-by-side picture arrives side by
side and there is no relief. The **XR** button opens a WebXR `immersive-vr`
session instead, and the page draws one picture per eye into the headset.

- **Same context, same texture, second program.** `_xrInitProgram()` links
  `VR_VERT` with `XR_FRAG` on `vr.gl`, after `makeXRCompatible()`. The vertex
  array is shared with the flat program, so `aPos` is bound to the slot the flat
  program uses. The flat renderer assumes its program is current, so it is
  restored when the session ends.
- **The ray comes from the headset.** `XR_FRAG` builds the ray on the near
  plane from four terms of the eye's projection (`P[0]`, `P[5]`, `P[8]`,
  `P[9]`, as a headset projection is off-centre but has no skew), turns it with
  the 3×3 orientation of `view.transform`, and samples the hemisphere exactly
  like `VR_FRAG`. `view.eye` picks the half of the frame.
- **Orientation only, never position.** A 180° film is shot from one point, so
  its scene sits at infinity; translation is dropped, and so is the headset's
  own eye separation — the relief is in the two recorded pictures.
- **Recentring and convergence** are one yaw each, premultiplied:
  `Y(eyeYaw − yaw0) · R_view`. `yaw0` is the head azimuth at the last stick
  click (`xrRecenter()`); `eyeYaw` is ±half the file's convergence, with the
  same sign as the flat side-by-side. Field of view, widening and the
  half/full layout do not apply: the headset knows its own optics.
- **Texture uploads** follow `requestVideoFrameCallback`. Whether it keeps
  firing behind an immersive session is up to the browser, so when it has been
  silent for 250 ms the upload falls back to a change of `currentTime`.
- **Controls** are read from `session.inputSources` (xr-standard mapping), not
  from the page's gamepad loop: `select` and A/X play/pause, stick sideways
  seeks by `cfg.seek_medium` (the pad D-pad's step) with a repeat, stick click recentres, B/Y ends the session.
- **Entry needs a click.** `requestSession()` is the first `await` of
  `enterXr()`, since browsers only grant an immersive session inside the user
  gesture; a gamepad press is not one, so there is no pad or menu entry.
- **Visibility.** `xrProbe()` runs `isSessionSupported('immersive-vr')` at load
  and on `devicechange`; `#xr-btn` stays hidden otherwise. `navigator.xr` does
  not exist outside a secure context, so over plain `http://` the button never
  shows.
- **Lifetime.** Leaving restores the flat mode that was on when the session
  started, unless the file changed meanwhile. Closing the player (`emptied`
  with no `src`), a transcoded source and a lost context all end the session;
  moving to the next file does not.

Tested in Chrome with a mocked `navigator.xr` (two views, a scripted head pose
and a scripted controller): each eye draws its own half, a 30° head turn moves
the centre by the expected 115 px at 90° per eye, recentring puts it back, the
convergence sign matches the flat mode, and the controls and restore behave as
above. **Not yet tried on real hardware.**

### Responsive

- Breakpoint at **700 px**: above, split view (list + player). Below, full-screen list with player as overlay.
- `dvh` used throughout to avoid mobile viewport unit issues.

### Interface scale (BL-137)

- **Write every size in `rem`**, never in `px`. `html` carries the one scale of
  the interface: `font-size: max(10px, min(100vw / 192, 100dvh / 108))`, so
  `1rem` is 10px up to a 1920×1080 viewport and grows with the smaller of the two
  ratios past it. A headset browser going fullscreen reports many more CSS pixels
  on the same virtual screen; fixed pixels made the interface shrink.
- `body` is `1.6rem`, the 16px browser default the page was designed on.
- Exceptions that stay in `px`: hairlines of 1-2px (they are meant to stay thin),
  media query breakpoints (a `rem` there ignores the root font size), the
  bookmarklet (it runs on someone else's page) and `IntersectionObserver`
  margins.
- The pad windows (BL-126) keep their own width-based growth on top of the root
  scale — `max(1.3rem, clamp(...vw...))` — because a 3840×1080 side-by-side
  display is twice as wide but no taller, which the root scale ignores.
- CSS `zoom` was measured and rejected: in Chromium it also multiplies `vw`/`dvh`
  (`100dvh` came out at 1800px in a 900px window at `zoom: 2`).

### PWA Shell

- `frontend/manifest.webmanifest` provides install metadata for supported browsers and home-screen launchers.
- `frontend/service-worker.js` caches only the app shell (`/`, favicon, manifest) and explicitly avoids `/api/*` requests, so installability does not imply offline NAS browsing or playback.
- The frontend registers the service worker only in secure contexts and applies safe-area padding so the standalone shell behaves better on tablets and iOS home-screen launch.

---

## Local Development

### Quick setup

```bash
git clone https://github.com/davidp57/hoard.git
cd hoard
python -m venv .venv
.venv\Scripts\activate          # or: source .venv/bin/activate
pip install -r requirements-dev.txt

$env:MEDIA_ROOT = "$(pwd)\dev-media"
$env:DB_PATH    = "$env:TEMP\hoard-dev.db"
uvicorn backend.main:app --reload --port 8000
```

### Development script

```powershell
# dev.ps1 — starts the server with the right variables
.\dev.ps1
```

---

## Tests

```bash
python -m pytest tests/ -v
```

Tests use `httpx.AsyncClient` with FastAPI's `TestClient`. Each test runs in an isolated temporary directory (`tmp_path`). Ruff and pytest configuration is in `pyproject.toml`.

Coverage report is written to `coverage.xml`.

---

## Lint and Format

```bash
ruff check .          # lint
ruff format --check . # format check
ruff format .         # auto-format
```

---

## CI/CD

### ci.yml

Triggered on every push and PR:
1. `ruff check .`
2. `ruff format --check .`
3. `python -m pytest tests/ -v --cov`

### docker-build.yml

Triggered on push to `main` and `v*.*.*` tags:
- Multi-platform build (`linux/amd64`, `linux/arm64`)
- Push to `ghcr.io/davidp57/hoard`
- Tag `main` for the main branch, semver tags for releases

---

## Conventions

- **No ORM**: all SQLite queries are hand-written with bound parameters (`?`).
- **No breaking API changes** without updating this file and `docs/installation.*.md`.
- **Pydantic typing** only for POST request bodies.
- **Paths** are always stored and transmitted **relative to `MEDIA_ROOT`**.
- CSS variables for all colour tokens — no hardcoded colours in HTML.
- One single `index.html`: do not split the frontend into multiple files.

---

## Adding an Endpoint

1. Add the function in `backend/main.py` with its `@app.<method>` decorator.
2. Add the test case in `tests/test_api.py`.
3. Update the endpoint table in this file and in `CLAUDE.md`.
4. Implement the client-side call in `frontend/index.html`.
