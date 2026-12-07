"""Best-quality probe for HLS playlists named `..._<N>p.m3u8` (_hls_upgrade_url).

The HTTP layer is _open_public_url, replaced here by a fake server that answers
by URL; nothing reaches the network.
"""

import urllib.error

import pytest

import backend.main as main_mod
from backend.main import _hls_upgrade_url

BASE = "https://media-hls.example.com/b-hls-27/44985172/44985172_{}p.m3u8"
QUERY = "?playlistType=standard&preferredVideoCodec=h264"
PLAYLIST = b"#EXTM3U\n#EXT-X-VERSION:3\n#EXT-X-TARGETDURATION:6\n"


def url(height, query=QUERY):
    return BASE.format(height) + query


class _Resp:
    def __init__(self, body, final, status=200):
        self._body = body
        self._final = final
        self.status = status

    def read(self, n=-1):
        return self._body if n < 0 else self._body[:n]

    def geturl(self):
        return self._final

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


@pytest.fixture
def server(monkeypatch):
    """routes: url -> body (200), ("redirect", final_url, body), or an int status."""
    routes = {}
    seen = []

    def fake_open(req, timeout):
        seen.append(req)
        u = req.full_url
        r = routes.get(u, 404)
        if isinstance(r, int):
            raise urllib.error.HTTPError(u, r, "nope", {}, None)
        if isinstance(r, tuple):
            _, final, body = r
            return _Resp(body, final)
        return _Resp(r, u)

    monkeypatch.setattr(main_mod, "_open_public_url", fake_open)
    return routes, seen


def test_picks_the_highest_height_that_answers(server):
    routes, seen = server
    routes[url(480)] = PLAYLIST
    routes[url(360)] = PLAYLIST
    assert _hls_upgrade_url(url(240)) == url(480)
    # 2160, 1440, 1080, 720 (404), then 480: stops at the first hit.
    assert [r.full_url for r in seen] == [url(h) for h in (2160, 1440, 1080, 720, 480)]


def test_skips_404_and_keeps_the_original_when_nothing_answers(server):
    _, seen = server
    assert _hls_upgrade_url(url(240)) == url(240)
    assert len(seen) == 6


def test_follows_a_redirect_and_keeps_the_final_url(server):
    routes, _ = server
    final = "https://media-hls.example.com/b-hls-10/44985172/44985172_720p.m3u8?pkey=abc"
    routes[url(720)] = ("redirect", final, PLAYLIST)
    assert _hls_upgrade_url(url(240)) == final


def test_ignores_a_200_that_is_not_a_playlist(server):
    routes, _ = server
    routes[url(1080)] = b"<html>age verification</html>"
    routes[url(360)] = b"\xef\xbb\xbf#EXTM3U\n"
    assert _hls_upgrade_url(url(240)) == url(360)


@pytest.mark.parametrize(
    "other",
    [
        "https://cdn.example.com/full/movie_1080p.mp4",
        "https://cdn.example.com/hls/master.m3u8",
        "https://cdn.example.com/hls/240p/index.m3u8",
        "https://example.com/videos/some-title-123",
        "ftp://cdn.example.com/a_240p.m3u8",
    ],
)
def test_leaves_other_urls_untouched(server, other):
    _, seen = server
    assert _hls_upgrade_url(other) == other
    assert seen == []


def test_never_probes_at_or_below_the_current_height(server):
    routes, seen = server
    routes[url(480)] = PLAYLIST
    assert _hls_upgrade_url(url(720)) == url(720)
    assert [r.full_url for r in seen] == [url(h) for h in (2160, 1440, 1080)]


def test_query_string_is_kept_on_every_probe(server):
    _, seen = server
    _hls_upgrade_url(url(1080))
    assert [r.full_url for r in seen] == [url(2160), url(1440)]


def test_sends_referer_and_bookmarklet_cookies(server):
    routes, seen = server
    routes[url(2160)] = PLAYLIST
    _hls_upgrade_url(url(240), referer="https://example.com/videos/x", cookies_str="a=1; b=2")
    req = seen[0]
    assert req.get_header("Referer") == "https://example.com/videos/x"
    # Unredirected: not carried to another host by a redirect.
    assert req.unredirected_hdrs.get("Cookie") == "a=1; b=2"


def test_cookies_file_wins_over_bookmarklet_cookies(server, tmp_path):
    routes, seen = server
    routes[url(2160)] = PLAYLIST
    jar = tmp_path / "cookies.txt"
    jar.write_text(
        "# Netscape HTTP Cookie File\n.example.com\tTRUE\t/\tTRUE\t0\tsess\tfromfile\n",
        encoding="utf-8",
    )
    _hls_upgrade_url(url(240), cookies_str="a=1", cookies_file_path=str(jar))
    assert seen[0].unredirected_hdrs.get("Cookie") == "sess=fromfile"


def test_probe_to_a_local_address_is_refused(server, monkeypatch):
    routes, seen = server
    routes[url(2160)] = PLAYLIST
    monkeypatch.setattr(main_mod, "_resolve_host", lambda host: ["192.168.1.10"])
    assert _hls_upgrade_url(url(240)) == url(240)
    assert seen == []


def test_stops_when_the_time_budget_is_spent(server, monkeypatch):
    _, seen = server
    clock = iter([0.0, 0.0, 10.0, 10.0, 10.0, 10.0, 10.0])
    monkeypatch.setattr(main_mod.time, "monotonic", lambda: next(clock))
    assert _hls_upgrade_url(url(240)) == url(240)
    assert len(seen) == 1


def test_network_errors_count_as_no_answer(server, monkeypatch):
    def boom(req, timeout):
        raise TimeoutError("slow")

    monkeypatch.setattr(main_mod, "_open_public_url", boom)
    assert _hls_upgrade_url(url(240)) == url(240)


def test_run_download_hands_the_upgraded_url_to_yt_dlp(server, monkeypatch, tmp_path):
    """Wiring: _run_download probes first, then yt-dlp gets the better playlist,
    with its cookies file written for the upgraded URL's host."""
    import sys
    import threading

    from tests.test_api import _make_yt_dlp_mock

    routes, _ = server
    final = "https://media-hls2.example.com/b-hls-10/44985172/44985172_480p.m3u8?pkey=x"
    routes[url(480)] = ("redirect", final, PLAYLIST)
    mock = _make_yt_dlp_mock()
    monkeypatch.setitem(sys.modules, "yt_dlp", mock)
    job_id = "hls-upgrade-job"
    main_mod._jobs[job_id] = {
        "id": job_id,
        "url": url(240),
        "source_name": url(240),
        "status": "pending",
        "progress": 0,
        "error": None,
        "_cancel_event": threading.Event(),
    }
    monkeypatch.setattr(main_mod, "_persist_download", lambda job: None)
    seen_cookie_domain = []
    real_netscape = main_mod._cookies_to_netscape
    monkeypatch.setattr(
        main_mod,
        "_cookies_to_netscape",
        lambda c, d: seen_cookie_domain.append(d) or real_netscape(c, d),
    )
    try:
        main_mod._run_download(
            job_id, url(240), tmp_path, "a=1", "", referer="https://example.com/v", title="t"
        )
        call = mock.YoutubeDL.return_value.extract_info.call_args
        assert call.args[0] == final
        assert main_mod._jobs[job_id]["source_name"] == final
        assert seen_cookie_domain == ["media-hls2.example.com"]
    finally:
        main_mod._jobs.pop(job_id, None)
