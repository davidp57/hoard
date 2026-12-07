"""Best-quality probe for HLS playlists named `..._<N>p.m3u8` (_hls_upgrade_url).

The HTTP layer is _open_public_url, replaced here by a fake server that answers
by URL; nothing reaches the network.
"""

import sys
import threading
import time
import urllib.error

import pytest

import backend.main as main_mod
from backend.main import (
    HLS_ONLY_LIVE_MESSAGE,
    DownloadRefused,
    _hls_upgrade_url,
    _HlsContext,
    _manifest_is_live,
    _select_manifest,
)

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


# ── Live streams left out (_manifest_is_live, _select_manifest) ─────────────────

LIVE = b"#EXTM3U\n#EXT-X-TARGETDURATION:2\n#EXTINF:2,\nseg1.ts\n#EXTINF:2,\nseg2.ts\n"
VOD = LIVE + b"#EXT-X-ENDLIST\n"
CAM = "https://edge-hls.example.com/hls/251503909/251503909_240p.m3u8"
MAIN = url(240)
PAGE = "https://xhamster.example/videos/title-xh123"


def _live(u):
    return _manifest_is_live(u, _HlsContext(None, None, ""), time.monotonic() + 5)


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        (VOD, False),
        (LIVE, True),
        (b"#EXTM3U\n#EXT-X-PLAYLIST-TYPE:EVENT\n#EXTINF:2,\na.ts\n", True),
        (b'<?xml version="1.0"?><MPD type="dynamic" profiles="x"></MPD>', True),
        (b'<?xml version="1.0"?><MPD type="static"></MPD>', False),
        (b"<html>age verification</html>", None),
    ],
)
def test_manifest_is_live_reads_the_playlist(server, body, expected):
    routes, _ = server
    routes[MAIN] = body
    assert _live(MAIN) is expected


def test_master_playlist_is_judged_by_its_first_variant(server):
    routes, seen = server
    master = "https://cdn.example.com/v/master.m3u8"
    routes[master] = (
        b"#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=1\nlow/index.m3u8\n#EXT-X-STREAM-INF:BANDWIDTH=2\nhi.m3u8\n"
    )
    routes["https://cdn.example.com/v/low/index.m3u8"] = LIVE
    assert _live(master) is True
    routes["https://cdn.example.com/v/low/index.m3u8"] = VOD
    assert _live(master) is False
    assert seen[-1].full_url == "https://cdn.example.com/v/low/index.m3u8"


def test_unreachable_manifest_is_unknown(server):
    assert _live(MAIN) is None


def test_select_skips_a_live_cam_for_the_players_vod(server):
    routes, _ = server
    routes[CAM] = LIVE
    routes[MAIN] = VOD
    assert _select_manifest([CAM, MAIN]) == MAIN


def test_select_refuses_when_every_candidate_is_live(server):
    routes, _ = server
    routes[CAM] = LIVE
    with pytest.raises(DownloadRefused, match="flux en direct"):
        _select_manifest([CAM])


def test_select_keeps_an_unknown_candidate_rather_than_refusing(server):
    routes, _ = server
    routes[CAM] = LIVE
    assert _select_manifest([CAM, MAIN]) == MAIN


def test_select_ignores_what_is_not_a_manifest(server):
    _, seen = server
    assert _select_manifest(["https://cdn.example.com/a.mp4", "ftp://x/a.m3u8", 3]) is None
    assert seen == []


# ── Wiring in _run_download ──────────────────────────────────────────────────


def _run(monkeypatch, tmp_path, url_, *, page_fails=False, **kw):
    """Run _run_download with a fake yt-dlp; return (urls yt-dlp got, job, opts)."""
    from tests.test_api import _make_yt_dlp_mock

    mock = _make_yt_dlp_mock()
    ydl = mock.YoutubeDL.return_value
    landed = ydl.extract_info.side_effect
    got = []

    def extract(u, download=False):
        got.append(u)
        if page_fails and len(got) == 1:
            raise mock.utils.DownloadError("ERROR: [XHamster] No video formats found!")
        return landed(u, download)

    ydl.extract_info.side_effect = extract
    monkeypatch.setitem(sys.modules, "yt_dlp", mock)
    monkeypatch.setattr(main_mod, "_persist_download", lambda job: None)
    domains = []
    real_netscape = main_mod._cookies_to_netscape
    monkeypatch.setattr(
        main_mod,
        "_cookies_to_netscape",
        lambda c, d: domains.append(d) or real_netscape(c, d),
    )
    job_id = "hls-job"
    main_mod._jobs[job_id] = {
        "id": job_id,
        "url": url_,
        "source_name": url_,
        "status": "pending",
        "progress": 0,
        "error": None,
        "_cancel_event": threading.Event(),
    }
    try:
        main_mod._run_download(job_id, url_, tmp_path, "a=1", "", title="t", **kw)
        return got, main_mod._jobs[job_id], ydl._hoard_opts, domains
    finally:
        main_mod._jobs.pop(job_id, None)


def test_run_download_hands_the_upgraded_url_to_yt_dlp(server, monkeypatch, tmp_path):
    """A playlist sent directly: probed, then yt-dlp gets the better one, with
    its cookies file written for the upgraded URL's host."""
    routes, _ = server
    final = "https://media-hls2.example.com/b-hls-10/44985172/44985172_480p.m3u8?pkey=x"
    routes[url(480)] = ("redirect", final, PLAYLIST)
    got, job, _, domains = _run(monkeypatch, tmp_path, url(240), referer=PAGE)
    assert got == [final]
    assert job["source_name"] == final
    assert domains == ["media-hls2.example.com"]


def test_run_download_refuses_a_live_playlist_sent_directly(server, monkeypatch, tmp_path):
    routes, _ = server
    routes[CAM] = LIVE
    got, job, _, _ = _run(monkeypatch, tmp_path, CAM, referer=PAGE)
    assert got == []
    assert job["status"] == "error"
    assert job["error"] == HLS_ONLY_LIVE_MESSAGE


def test_run_download_2026_11_23_only_a_cam_is_a_clean_error(server, monkeypatch, tmp_path):
    """Blob main player, the only manifest is a cam ad's live m3u8: the page
    fails in yt-dlp, the cam is refused, nothing is recorded."""
    routes, _ = server
    routes[CAM] = LIVE
    got, job, _, _ = _run(monkeypatch, tmp_path, PAGE, page_fails=True, candidates=[CAM])
    assert got == [PAGE]
    assert job["status"] == "error"
    assert job["error"] == HLS_ONLY_LIVE_MESSAGE


def test_run_download_picks_the_players_vod_upgraded_over_a_newer_cam(
    server, monkeypatch, tmp_path
):
    routes, _ = server
    routes[CAM] = LIVE
    routes[MAIN] = VOD
    routes[url(480)] = PLAYLIST
    got, job, opts, domains = _run(
        monkeypatch, tmp_path, PAGE, page_fails=True, candidates=[CAM, MAIN]
    )
    assert got == [PAGE, url(480)]
    assert job["status"] == "done"
    assert job["source_name"] == url(480)
    assert opts["http_headers"] == {"Referer": PAGE}
    # Written for the page only: the CDN is another site, and the browser would
    # not send it the page's cookies either.
    assert domains == ["xhamster.example"]


def test_run_download_same_site_candidate_gets_the_cookies(server, monkeypatch, tmp_path):
    routes, _ = server
    page = "https://www.example.com/videos/x"
    routes[MAIN] = VOD
    got, _, _, domains = _run(monkeypatch, tmp_path, page, page_fails=True, candidates=[MAIN])
    assert got == [page, MAIN]
    assert domains == ["www.example.com", "media-hls.example.com"]


def test_probes_send_no_cookies_to_another_site(server):
    routes, seen = server
    routes[CAM] = LIVE
    routes[MAIN] = VOD
    _select_manifest([CAM, MAIN], referer=PAGE, cookies_str="sess=1")
    assert all(r.unredirected_hdrs.get("Cookie") is None for r in seen)
    seen.clear()
    _select_manifest([MAIN], referer="https://www.example.com/v", cookies_str="sess=1")
    assert seen[0].unredirected_hdrs.get("Cookie") == "sess=1"


def test_select_drops_a_local_candidate_instead_of_passing_it_on(server, monkeypatch):
    """A candidate comes from the page: one pointing at the LAN is never
    'unknown' and handed to yt-dlp."""
    _, seen = server
    monkeypatch.setattr(
        main_mod,
        "_resolve_host",
        lambda host: ["192.168.1.10"] if host.startswith("nas.") else ["1.1.1.1"],
    )
    lan = "https://nas.example.com/x/a.m3u8"
    assert _select_manifest([lan]) is None
    assert _select_manifest([lan, MAIN]) == MAIN  # MAIN unreachable: unknown
    assert all(not r.full_url.startswith("https://nas.") for r in seen)


# xHamster, 2026-12-07: the bookmarklet sends a master rebuilt from the
# player's playlist as the URL, and the player's own playlist as a candidate.
XH_DIR = "https://video-nss.xhpingcdn.com/tok==,1765140000/media=hls4/multi=256x144:144p:/031/"
XH_MASTER = XH_DIR + "_TPL_.h264.mp4.m3u8"
XH_PLAYER = XH_DIR + "240p.av1.mp4.m3u8"


def test_run_download_failing_direct_source_falls_back_to_its_candidates(
    server, monkeypatch, tmp_path
):
    """The rebuilt master 404s in yt-dlp: the player's playlist is downloaded,
    with the page as Referer; the CDN, another site, gets no page cookies."""
    routes, _ = server
    routes[XH_PLAYER] = VOD
    got, job, opts, domains = _run(
        monkeypatch,
        tmp_path,
        XH_MASTER,
        page_fails=True,
        referer=PAGE,
        candidates=[XH_PLAYER],
    )
    assert got == [XH_MASTER, XH_PLAYER]
    assert job["status"] == "done"
    assert job["source_name"] == XH_PLAYER
    assert opts["http_headers"] == {"Referer": PAGE}
    assert domains == ["video-nss.xhpingcdn.com"]  # the URL's own file, as before


def test_run_download_direct_source_that_works_ignores_its_candidates(
    server, monkeypatch, tmp_path
):
    got, job, _, _ = _run(monkeypatch, tmp_path, XH_MASTER, referer=PAGE, candidates=[XH_PLAYER])
    assert got == [XH_MASTER]
    assert job["source_name"] == XH_MASTER


def test_run_download_failing_direct_source_without_other_candidates_is_an_error(
    server, monkeypatch, tmp_path
):
    """No candidate, or only the URL itself: the error is yt-dlp's, nothing else
    is tried (no sniffing of a source that is not a page)."""
    sniffed = []
    monkeypatch.setattr(main_mod, "_sniff_video_source", lambda *a: sniffed.append(a))
    for cands in (None, [XH_MASTER]):
        got, job, _, _ = _run(
            monkeypatch, tmp_path, XH_MASTER, page_fails=True, referer=PAGE, candidates=cands
        )
        assert got == [XH_MASTER]
        assert job["status"] == "error"
        assert "No video formats found" in job["error"]
    assert sniffed == []


def test_run_download_failing_direct_source_with_only_live_candidates_is_refused(
    server, monkeypatch, tmp_path
):
    routes, _ = server
    routes[CAM] = LIVE
    got, job, _, _ = _run(
        monkeypatch, tmp_path, XH_MASTER, page_fails=True, referer=PAGE, candidates=[CAM]
    )
    assert got == [XH_MASTER]
    assert job["error"] == HLS_ONLY_LIVE_MESSAGE


def test_run_download_page_that_works_ignores_the_candidates(server, monkeypatch, tmp_path):
    """A site yt-dlp knows (X, Reddit...) keeps its extractor."""
    _, seen = server
    got, job, _, _ = _run(monkeypatch, tmp_path, PAGE, candidates=[MAIN])
    assert got == [PAGE]
    assert job["status"] == "done"
    assert seen == []


@pytest.mark.parametrize(
    ("target", "page", "expected"),
    [
        ("www.example.com", "www.example.com", True),
        ("example.com", "www.example.com", True),
        ("media-hls.example.com", "www.example.com", True),
        ("media-hls.example.com", "example.com", True),
        ("evil-example.com", "example.com", False),
        ("cdn.saawsedge.com", "xhamster.com", False),
        ("b.co.uk", "a.co.uk", False),
        ("x.a.co.uk", "a.co.uk", True),
        ("1.2.3.4", "1.2.3.4", True),
        ("5.2.3.4", "1.2.3.4", False),
        ("www.com", "www.com", True),
        ("example.com", "", False),
    ],
)
def test_same_site_never_widens_past_the_page_host(target, page, expected):
    assert main_mod._same_site(target, page) is expected
