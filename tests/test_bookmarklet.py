"""Video-source selection of the download bookmarklet.

The bookmarklet is JavaScript embedded in frontend/index.html; the project has no
JS test framework. Its selection logic lives in a plain function between two
markers, which these tests extract and run under Node with a fake DOM. They run
the exact one-line source the bookmarklet embeds (_bookmarkletInline), so a
'//' comment or a missing ';' that would break it inside a javascript: URL fails
here too. Skipped when Node is not installed (it is on GitHub's ubuntu runners).
"""

import base64
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(NODE is None, reason="Node.js not installed")

INDEX = Path(__file__).resolve().parent.parent / "frontend" / "index.html"
PAGE = "https://example.com/videos/some-title-123"

# Builds a fake document from a JSON spec and calls the embedded picker.
HARNESS = r"""
const spec = JSON.parse(require('fs').readFileSync(0, 'utf8'));
const src = _bookmarkletInline(_bookmarkletPickVideo);
if (/%[0-9a-fA-F]{2}/.test(src)) throw new Error('percent escape in embedded code');
// eval is the point: run the very string the bookmarklet embeds (test-only, own code).
const pick = eval('(' + src + ')');
function video(v) {
  return {
    currentSrc: v.currentSrc || '',
    src: v.src || '',
    getBoundingClientRect: () => ({ width: v.w, height: v.h }),
    querySelectorAll: () => (v.sources || []).map((s) => ({ src: s })),
  };
}
const nodes = {
  video: (spec.videos || []).map(video),
  'iframe[src]': (spec.iframes || []).map((s) => ({ src: s })),
};
const doc = { querySelectorAll: (sel) => nodes[sel] || [] };
const perf = { getEntriesByType: () => spec.resources || [] };
const out = [];
const v = pick(doc, perf, out);
process.stdout.write(JSON.stringify({ v, out }));
"""


def _picker_source():
    html = INDEX.read_text(encoding="utf-8")
    m = re.search(r"// BEGIN bookmarklet-pick.*?\n(.*?)// END bookmarklet-pick", html, re.S)
    assert m, "bookmarklet-pick markers not found in index.html"
    return m.group(1)


def _pick(spec):
    """What the bookmarklet sends as url ('' = the page URL)."""
    return _pick_full(spec)["v"]


def _candidates(spec):
    """The manifests the bookmarklet sends as `candidates`."""
    return _pick_full(spec)["out"]


def _pick_full(spec):
    script = _picker_source() + HARNESS
    out = subprocess.run(
        [NODE, "-e", script],
        input=json.dumps(spec),
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


BIG_MP4 = "https://cdn.example.com/full/movie_1080p.mp4"
SMALL_MP4 = "https://thumb-ah.flixcdn.com/xc/19/heat-preview/fh_heatmap_preview_v6_a-352x220.mp4"
CAM_M3U8 = "https://edge-hls.saawsedge.com/hls/251503909/251503909_240p.m3u8"


def test_large_blob_video_sends_page_url():
    """xHamster, 2026-11-23: the main player is MSE (blob:), a seek-bar preview mp4
    and a cam widget are also on the page and in the network list. The page URL
    is sent, as before; since 2026-12-07 the cam's m3u8 goes along as a
    candidate, and the backend drops it as a live stream (test_hls_upgrade.py)."""
    spec = {
        "videos": [
            {"w": 352, "h": 220, "currentSrc": SMALL_MP4},
            {"w": 1280, "h": 720, "currentSrc": "blob:https://example.com/abc"},
        ],
        "resources": [
            {"name": CAM_M3U8, "initiatorType": "xmlhttprequest"},
            {"name": SMALL_MP4, "initiatorType": "video"},
        ],
    }
    assert _pick_full(spec) == {"v": "", "out": [CAM_M3U8]}


def test_largest_direct_video_wins_over_a_smaller_one_first_in_dom():
    spec = {
        "videos": [
            {"w": 352, "h": 220, "currentSrc": SMALL_MP4},
            {"w": 960, "h": 540, "currentSrc": BIG_MP4},
        ]
    }
    assert _pick(spec) == BIG_MP4


def test_two_large_videos_pick_the_larger():
    other = "https://cdn.example.com/ad/promo.mp4"
    spec = {
        "videos": [
            {"w": 480, "h": 270, "currentSrc": other},
            {"w": 1280, "h": 720, "currentSrc": BIG_MP4},
        ]
    }
    assert _pick(spec) == BIG_MP4


def test_main_video_source_element_used_when_no_current_src():
    spec = {"videos": [{"w": 800, "h": 450, "sources": [BIG_MP4]}]}
    assert _pick(spec) == BIG_MP4


def test_main_video_without_any_source_sends_page_url():
    spec = {
        "videos": [{"w": 800, "h": 450}],
        "resources": [{"name": BIG_MP4, "initiatorType": "video"}],
    }
    assert _pick(spec) == ""


def test_only_small_videos_are_ignored_even_in_performance_entries():
    spec = {
        "videos": [{"w": 352, "h": 220, "currentSrc": SMALL_MP4}],
        "resources": [{"name": SMALL_MP4, "initiatorType": "video"}],
    }
    assert _pick(spec) == ""


def test_preview_urls_skipped_by_performance_strategies():
    spec = {
        "resources": [
            {"name": BIG_MP4, "initiatorType": "xmlhttprequest"},
            {"name": "https://cdn.example.com/thumbs/clip_preview.mp4", "initiatorType": "video"},
        ]
    }
    assert _pick(spec) == BIG_MP4


def test_known_host_iframe_when_no_main_video():
    embed = "https://iframe.mediadelivery.net/embed/123/abc"
    spec = {"iframes": ["https://ads.example.com/x", embed]}
    assert _pick(spec) == embed


def test_nothing_found_sends_page_url():
    assert _pick({}) == ""


def test_largest_resource_fallback():
    spec = {
        "resources": [
            {"name": "https://cdn.example.com/app.js", "transferSize": 2_000_000},
            {"name": "https://cdn.example.com/stream/chunk", "transferSize": 900_000},
        ]
    }
    assert _pick(spec) == "https://cdn.example.com/stream/chunk"


# --- Site-specific step: xHamster (_bookmarkletSiteStream) -------------------

SITE_HARNESS = r"""
const spec = JSON.parse(require('fs').readFileSync(0, 'utf8'));
const src = _bookmarkletInline(_bookmarkletSiteStream);
if (/%[0-9a-fA-F]{2}/.test(src)) throw new Error('percent escape in embedded code');
const site = eval('(' + src + ')');
const win = spec.initials === undefined ? {} : { initials: spec.initials };
const perf = { getEntriesByType: () => spec.resources || [] };
const out = [];
const v = site({ hostname: spec.host }, win, perf, out);
process.stdout.write(JSON.stringify({ v, out }));
"""

XH = "xhamster.com"
HLS = "https://video-nss.xhcdn.com/key=abc/media=hls4/multi=256x144:144p/001/024/807/_TPL_.av1.mp4.m3u8"
MP4_720 = "https://video-nss.xhcdn.com/key=abc/001/024/807/720p.h264.mp4"
MP4_480 = "https://video-nss.xhcdn.com/key=abc/001/024/807/480p.h264.mp4"


def _site(host, initials=None, resources=None):
    """What the site step returns: '' (not a known site), a URL, or None
    (a known site with nothing usable: the bookmarklet sends nothing)."""
    return _site_full(host, initials, resources)["v"]


def _site_full(host, initials=None, resources=None):
    script = _picker_source() + SITE_HARNESS
    spec = {"host": host, "resources": resources or []}
    if initials is not None:
        spec["initials"] = initials
    out = subprocess.run(
        [NODE, "-e", script],
        input=json.dumps(spec),
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


# Ciphertexts in xHamster's format, one per byte generator (1-7), made with the
# real yt-dlp 2026.08.19 (_ByteGenerator, XOR is its own inverse) and checked
# with its _decipher_hex_string. Frozen here because conftest replaces yt_dlp
# with a stub for the whole session. Each pair: (whole URL, path segment).
# URL seeds: 0x9E3779B9 as a negative int32 (odd algos), 0x1234ABCD (even).
# Segment seed: -123456789.
CIPHER_PLAIN_URL = "https://cdn.xhcdn.com/a/b.m3u8"
CIPHER_PLAIN_SEG = "key=abc,end=1700000000"
CIPHERS = {
    1: (
        "01b979379eac27e28d4b0d05ae8f3f906b98d7712d7a4d05e2e5689b3e5e45a3e645f7",
        "01eb32a4f82530c972033b87dfd3f33cea7b163ccb2ed5306f02d9",
    ),
    2: (
        "02cdab3412637dfa9c3f2c607d06f4f8be2212d19aa4f15f2aa3852db9a451f9caf25a",
        "02eb32a4f81c4ffe58670e67291cefa7c11c2a3c4c1ed6c3740674",
    ),
    3: (
        "03b979379e98d394f589318b1a69fcc5f06f31137d0cf31e71ab56f8e7df1a55dcaf6f",
        "03eb32a4f85977b68c70ad264848dbc774155e4695719e36c5cac5",
    ),
    4: (
        "04cdab34121f5588a1ccecd4bf2beaa8240c4472a614557e5040391030dea51fc9a008",
        "04eb32a4f875c383b92d636126ee6e7b8007f60fac2b62fac530b8",
    ),
    5: (
        "05b979379ef865d8a6bcca1cfaa8ab57d50faa28d3684da869f4a5ca1d4bac90b1e408",
        "05eb32a4f806575a9be56da6a77680855731d86248c6afaaa5f071",
    ),
    6: (
        "06cdab34126c6f1d16350fbc73da065ba37f6f19a1aeb7786476eeca6d0de85a3f159d",
        "06eb32a4f86605b3276f1e6086b6259d3301e0d245c264ca2b575c",
    ),
    7: (
        "07b979379ed93a997aefdd4a9ffcadad40b641361c0eeaaa39ffca702fbe57f14027ab",
        "07eb32a4f83ddc00f62a0f23c200c1651af03acd5cfe491412e371",
    ),
}


def _xplayer(sources):
    return {"xplayerSettings": {"sources": sources}}


def test_site_stream_ignores_other_sites():
    assert _site("example.com", _xplayer({"hls": {"url": HLS}})) == ""


@pytest.mark.parametrize(
    "host",
    ["xhamster.com", "fra.xhamster.com", "xhamster19.com", "m.xhamster.desi", "xhday.com"],
)
def test_site_stream_xhamster_mirrors_send_hls_master(host):
    assert _site(host, _xplayer({"hls": {"url": HLS}})) == HLS


def test_site_stream_hls_fallback_when_url_missing():
    assert _site(XH, _xplayer({"hls": {"url": "", "fallback": HLS}})) == HLS


def test_site_stream_hls_wins_over_standard():
    sources = {"standard": {"h264": [{"quality": "720p", "url": MP4_720}]}, "hls": {"url": HLS}}
    assert _site(XH, _xplayer(sources)) == HLS


def test_site_stream_standard_best_mp4_when_no_hls():
    sources = {
        "standard": {
            "h264": [
                {"quality": "480p", "url": MP4_480},
                {"quality": "720p", "url": MP4_720},
                {"quality": "240p", "url": "https://video-nss.xhcdn.com/240p.h264.mp4"},
            ]
        }
    }
    assert _site(XH, _xplayer(sources)) == MP4_720


def test_site_stream_standard_m3u8_wins_over_mp4_and_h264_over_av1():
    av1 = "https://video-nss.xhcdn.com/key=abc/_TPL_.av1.mp4.m3u8"
    h264 = "https://video-nss.xhcdn.com/key=abc/_TPL_.h264.mp4.m3u8"
    sources = {
        "standard": {
            "av1": [{"quality": "auto", "url": av1}],
            "h264": [{"quality": "1080p", "url": MP4_720}, {"quality": "auto", "url": h264}],
        }
    }
    assert _site(XH, _xplayer(sources)) == h264


@pytest.mark.parametrize("algo", range(1, 8))
def test_site_stream_deciphers_whole_hex_url(algo):
    """Every one of yt-dlp's seven generators, ported to JS int32 arithmetic."""
    cipher = CIPHERS[algo][0]
    assert _site(XH, _xplayer({"hls": {"url": cipher}})) == CIPHER_PLAIN_URL


@pytest.mark.parametrize("algo", range(1, 8))
def test_site_stream_deciphers_hex_path_segment(algo):
    rest = "/media=hls4/multi=256x144:144p/_TPL_.mp4.m3u8"
    url = f"https://video-nss.xhcdn.com/{CIPHERS[algo][1]}{rest}"
    expected = f"https://video-nss.xhcdn.com/{CIPHER_PLAIN_SEG}{rest}"
    assert _site(XH, _xplayer({"hls": {"url": url}})) == expected


def test_site_stream_scheme_relative_url_gets_https():
    seg = f"//video-nss.xhcdn.com/{CIPHERS[3][1]}/_TPL_.mp4.m3u8"
    expected = f"https://video-nss.xhcdn.com/{CIPHER_PLAIN_SEG}/_TPL_.mp4.m3u8"
    assert _site(XH, _xplayer({"hls": {"url": seg}})) == expected


def test_site_stream_skips_unknown_algorithm_and_dummy_ciphertext():
    bad = "09" + "00" * 20  # algorithm 9 does not exist
    sources = {
        "hls": {"url": bad, "fallback": "abcdef"},
        "standard": {"h264": [{"quality": "480p", "url": MP4_480}]},
    }
    assert _site(XH, _xplayer(sources)) == MP4_480


@pytest.mark.parametrize(
    "initials",
    [
        None,
        {},
        {"xplayerSettings": {}},
        _xplayer(None),
        _xplayer({}),
        _xplayer({"hls": {"url": ""}}),
    ],
)
def test_site_stream_missing_data_and_no_cdn_playlist_sends_nothing(initials):
    assert _site(XH, initials) is None


# xHamster, 2026-12-07 (measured in David's console): the main player is MSE, and
# its playlist shows in the Performance API as an XHR, requested again and again.
XH_PLAYLIST = (
    "https://media-hls.saawsedge.com/b-hls-27/44985172/44985172_240p.m3u8"
    "?playlistType=standard&preferredVideoCodec=h264"
)
HEAT_PREVIEW = "https://thumb-ah.flixcdn.com/xc/19/heat-preview/fh_heatmap_preview_v6_a-352x220.mp4"
BLOB_MAIN = {"w": 1280, "h": 720, "currentSrc": "blob:https://xhamster.com/abc"}


def test_blob_main_video_sends_page_url_with_the_players_manifest():
    spec = {
        "videos": [BLOB_MAIN],
        "resources": [
            {"name": XH_PLAYLIST, "initiatorType": "xmlhttprequest"},
            {"name": HEAT_PREVIEW, "initiatorType": "video"},
            {"name": XH_PLAYLIST, "initiatorType": "xmlhttprequest"},
        ],
    }
    assert _pick_full(spec) == {"v": "", "out": [XH_PLAYLIST]}


def test_blob_main_video_with_only_a_heat_preview_sends_no_candidate():
    spec = {
        "videos": [BLOB_MAIN],
        "resources": [{"name": HEAT_PREVIEW, "initiatorType": "video"}],
    }
    assert _pick_full(spec) == {"v": "", "out": []}


def test_blob_main_video_never_falls_back_to_mp4_or_largest_resource():
    """PR #94's protection: with a blob main video, only manifests count."""
    spec = {
        "videos": [BLOB_MAIN],
        "resources": [
            {"name": BIG_MP4, "initiatorType": "video"},
            {"name": "https://cdn.example.com/seg/chunk_001.ts", "initiatorType": "xmlhttprequest"},
            {"name": "https://cdn.example.com/blob.bin", "transferSize": 9000000},
        ],
    }
    assert _pick_full(spec) == {"v": "", "out": []}


def test_blob_main_video_candidates_most_recent_first_deduplicated_capped():
    cam = CAM_M3U8
    dash = "https://cdn.example.com/dash/manifest.mpd"
    extra = [f"https://cdn.example.com/x/{i}.m3u8" for i in range(10)]
    resources = [{"name": u, "initiatorType": "xmlhttprequest"} for u in extra]
    resources += [
        {"name": dash, "initiatorType": "xmlhttprequest"},
        {"name": XH_PLAYLIST, "initiatorType": "xmlhttprequest"},
        {"name": cam, "initiatorType": "xmlhttprequest"},
        {"name": XH_PLAYLIST, "initiatorType": "xmlhttprequest"},
    ]
    out = _candidates({"videos": [BLOB_MAIN], "resources": resources})
    assert out[:3] == [XH_PLAYLIST, cam, dash]
    assert len(out) == 8
    assert len(set(out)) == 8


def test_blob_main_video_skips_a_small_videos_manifest_and_previews():
    small_m3u8 = "https://cdn.example.com/widget/live_240p.m3u8"
    spec = {
        "videos": [BLOB_MAIN, {"w": 320, "h": 180, "currentSrc": small_m3u8}],
        "resources": [
            {"name": XH_PLAYLIST, "initiatorType": "xmlhttprequest"},
            {"name": "https://cdn.example.com/preview/a.m3u8", "initiatorType": "xmlhttprequest"},
            {"name": small_m3u8, "initiatorType": "xmlhttprequest"},
        ],
    }
    assert _candidates(spec) == [XH_PLAYLIST]


def test_blob_main_video_ignores_iframes():
    spec = {
        "videos": [BLOB_MAIN],
        "iframes": ["https://iframe.mediadelivery.net/embed/1/abc"],
    }
    assert _pick(spec) == ""


def test_direct_main_video_sends_no_candidate():
    spec = {
        "videos": [{"w": 960, "h": 540, "currentSrc": BIG_MP4}],
        "resources": [{"name": XH_PLAYLIST, "initiatorType": "xmlhttprequest"}],
    }
    assert _pick_full(spec) == {"v": BIG_MP4, "out": []}


def test_picker_without_an_out_array_still_works():
    """An older caller passing two arguments: blob main video, page URL."""
    script = (
        _picker_source()
        + r"""
const pick = eval('(' + _bookmarkletInline(_bookmarkletPickVideo) + ')');
const v = { currentSrc: 'blob:x', src: '', querySelectorAll: () => [],
  getBoundingClientRect: () => ({ width: 1280, height: 720 }) };
const doc = { querySelectorAll: (sel) => (sel === 'video' ? [v] : []) };
const perf = { getEntriesByType: () => [{ name: 'https://a.example/x.m3u8' }] };
process.stdout.write(JSON.stringify(pick(doc, perf)));
"""
    )
    out = subprocess.run([NODE, "-e", script], capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    assert json.loads(out.stdout) == ""


# 2026-12 player data: hls keyed by codec, URLs opaque base64url strings.
def _opaque(tag):
    """A 64-char base64url string, the shape of the 2026-12 URLs."""
    raw = (tag + "-opaque-abcdefghijklmnopqrstuvwxyz0123456789").encode()[:48]
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


XH_2026_12 = {
    "hls": {
        "h264": {"url": _opaque("hls-h264"), "fallback": _opaque("hls-h264-fb")},
        "av1": {"url": _opaque("hls-av1")},
    },
    "standard": {
        "h264": [{"quality": q, "url": _opaque("std-" + q)} for q in ("240p", "480p", "720p")],
        "av1": [{"quality": "720p", "url": _opaque("std-av1")}],
    },
}


def test_site_stream_2026_12_opaque_format_falls_through_to_the_cdn():
    """Not deciphered yet (yt-dlp/yt-dlp#18209): step 2 runs, without throwing."""
    assert _site(XH, _xplayer(XH_2026_12)) is None
    res = [{"name": XHP_240_AV1, "initiatorType": "xmlhttprequest"}]
    assert _site(XH, _xplayer(XH_2026_12), res) == XHP_MASTER


def test_site_stream_codec_keyed_hls_with_a_plain_url():
    plain = "https://cdn.xhcdn.com/hls/master.m3u8"
    assert _site(XH, _xplayer({"hls": {"av1": {"url": "x"}, "h264": {"url": plain}}})) == plain


# xHamster's CDN step, from Hoard's log of 2026-12-07 (three sends, one page).
XH_AD_M3U8 = [
    f"https://media-hls.saawsedge.com/b-hls-27/44985172/44985172_{h}p.m3u8?playlistType=standard"
    for h in (1080, 720, 480, 360, 240)
]
XH_AD_MP4 = "https://tsvideo.sacdnssedge.com/video/ol5_0123456789abcdef.mp4"
XHP_DIR = (
    "https://video-nss.xhpingcdn.com/AbC-dEf_123==,1765140000/media=hls4/"
    "multi=256x144:144p:,426x240:240p:,854x480:480p:,1280x720:720p:/031/758/831/"
)
XHP_240_AV1 = XHP_DIR + "240p.av1.mp4.m3u8"
XHP_MASTER = XHP_DIR + "_TPL_.h264.mp4.m3u8"
AD_RESOURCES = [{"name": u, "initiatorType": "xmlhttprequest"} for u in XH_AD_M3U8] + [
    {"name": XH_AD_MP4, "initiatorType": "video"}
]


def test_xhamster_during_the_ad_sends_nothing():
    """(a) Only the ad's playlists and mp4 on the page: no URL, no candidate."""
    assert _site_full(XH, resources=AD_RESOURCES) == {"v": None, "out": []}


def test_xhamster_after_the_ad_sends_the_h264_master_with_the_original_as_fallback():
    """(b) The player's 240p AV1 playlist on xhpingcdn, with multi=."""
    res = AD_RESOURCES + [{"name": XHP_240_AV1, "initiatorType": "xmlhttprequest"}]
    assert _site_full(XH, resources=res) == {"v": XHP_MASTER, "out": [XHP_240_AV1]}


def test_xhamster_cdn_query_string_is_kept():
    q = "?validfrom=1&hash=x"
    res = [{"name": XHP_240_AV1 + q, "initiatorType": "xmlhttprequest"}]
    assert _site_full(XH, resources=res) == {"v": XHP_MASTER + q, "out": [XHP_240_AV1 + q]}


def test_xhamster_cdn_playlist_without_multi_is_sent_as_is():
    """(c) Nothing tells which qualities exist: no guess."""
    plain_ = "https://video-nss.xhpingcdn.com/key=abc/031/758/831/240p.av1.mp4.m3u8"
    res = [{"name": plain_, "initiatorType": "xmlhttprequest"}]
    assert _site_full(XH, resources=res) == {"v": plain_, "out": []}


def test_xhamster_cdn_h264_master_already_is_sent_as_is():
    res = [{"name": XHP_MASTER, "initiatorType": "xmlhttprequest"}]
    assert _site_full(XH, resources=res) == {"v": XHP_MASTER, "out": []}


def test_xhamster_cdn_most_recent_playlist_wins_and_xhcdn_counts():
    older = XHP_DIR.replace("xhpingcdn", "xhcdn") + "480p.h264.mp4.m3u8"
    newer = "https://video-nss.xhcdn.com/k/a/b/360p.h264.mp4.m3u8"
    res = [{"name": older}, {"name": newer}, {"name": XH_AD_M3U8[0]}]
    assert _site(XH, resources=res) == newer


@pytest.mark.parametrize(
    "name",
    [
        "https://video-nss.xhpingcdn.com.evil.example/x/240p.av1.mp4.m3u8",
        "https://xhpingcdn.com@evil.example/x/240p.av1.mp4.m3u8",
        "https://evil-xhpingcdn.com/x/240p.av1.mp4.m3u8",
        "https://video-nss.xhpingcdn.com/x/240p.av1.mp4",
        "https://video-nss.xhpingcdn.com/x/seg-1.ts?f=a.m3u8",
    ],
)
def test_xhamster_cdn_rejects_other_hosts_and_non_playlists(name):
    assert _site(XH, resources=[{"name": name}]) is None


def test_xhamster_player_data_still_wins_over_the_cdn():
    res = [{"name": XHP_240_AV1}]
    assert _site(XH, _xplayer({"hls": {"url": HLS}}), res) == HLS


def test_other_site_with_xhpingcdn_entries_is_untouched():
    """(d) Not an xHamster host: '' and the generic picker runs as before."""
    res = [{"name": XHP_240_AV1}]
    assert _site_full("example.com", resources=res) == {"v": "", "out": []}


# The whole bookmarklet, built by _buildBookmarkletCode: what it POSTs to
# Hoard, and the texts its dialog shows. fetch never resolves: only the send
# itself is under test.
FULL_HARNESS = r"""
const spec = JSON.parse(require('fs').readFileSync(0, 'utf8'));
global.window = { location: { href: 'https://hoard.example/' } };
global.cfg = { download_token: 'tok' };
// No '%XX' in it (see the picker's embedding rules): no decoding needed.
const code = _buildBookmarkletCode().slice('javascript:'.length);
function el() {
  return { style: {}, children: [], appendChild(c) { this.children.push(c); } };
}
const made = [];
const doc = {
  getElementById: () => null,
  createElement: () => { const e = el(); made.push(e); return e; },
  querySelectorAll: () => [],
  body: el(), cookie: '', title: 'T',
};
const loc = { hostname: spec.host, href: 'https://' + spec.host + '/videos/x' };
const posts = [];
const fakeFetch = (url, opts) => {
  posts.push({ url, body: JSON.parse(opts.body) });
  return new Promise(() => {});
};
const win = { performance: { getEntriesByType: () => spec.resources || [] }, open: () => {} };
const run = new Function(
  'document', 'location', 'window', 'fetch', 'setTimeout', 'setInterval', 'clearInterval', code);
run(doc, loc, win, fakeFetch, () => 0, () => 0, () => {});
const texts = made.map((e) => e.textContent).filter((t) => t);
process.stdout.write(JSON.stringify({ posts, texts }));
"""


def _bookmarklet_run(host, resources):
    html = INDEX.read_text(encoding="utf-8")
    build = re.search(r"\nfunction _buildBookmarkletCode\(\) \{.*?\n\}\n", html, re.S)
    assert build, "_buildBookmarkletCode not found in index.html"
    out = subprocess.run(
        [NODE, "-e", _picker_source() + build.group(0) + FULL_HARNESS],
        input=json.dumps({"host": host, "resources": resources}),
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=30,
        check=False,
    )
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def test_bookmarklet_on_xhamster_during_the_ad_shows_the_error_and_posts_nothing():
    got = _bookmarklet_run(XH, AD_RESOURCES)
    assert got["posts"] == []
    assert "\u274c" in got["texts"]
    assert "Pub en cours ou vid\u00e9o pas encore lanc\u00e9e\u00a0: relance l\u2019envoi" in (
        " ".join(got["texts"])
    )


def test_bookmarklet_on_xhamster_after_the_ad_posts_the_master():
    got = _bookmarklet_run(XH, AD_RESOURCES + [{"name": XHP_240_AV1}])
    (post,) = got["posts"]
    assert post["url"] == "https://hoard.example/api/download"
    assert post["body"]["url"] == XHP_MASTER
    assert post["body"]["candidates"] == [XHP_240_AV1]
    assert post["body"]["referer"] == "https://xhamster.com/videos/x"


def test_bookmarklet_elsewhere_still_sends_the_page():
    got = _bookmarklet_run("example.com", [{"name": XHP_240_AV1}])
    (post,) = got["posts"]
    # The generic picker: no main <video>, a playlist in the network list, sent
    # as it is (no rewrite to a master), with no candidates.
    assert post["body"]["url"] == XHP_240_AV1
    assert post["body"]["referer"] == "https://example.com/videos/x"
    assert post["body"]["candidates"] is None
