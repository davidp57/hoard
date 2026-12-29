"""Random pick (BL-156): the draw favours the videos seen the longest ago.

The draw is JavaScript in frontend/index.html; these tests extract it and run it
under Node, as test_bookmarklet.py does. Skipped when Node is not installed.
"""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(NODE is None, reason="Node.js not installed")

INDEX = Path(__file__).resolve().parent.parent / "frontend" / "index.html"
START = "const _playedHere = new Map();"
END = "// What the draw covers"

# Seeded generator (mulberry32): the frequencies below are the same on every run.
SEEDED = """
let _s = 12345;
const rnd = () => {
  _s = (_s + 0x6D2B79F5) | 0;
  let t = Math.imul(_s ^ (_s >>> 15), 1 | _s);
  t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
  return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
};
"""


def _run(script):
    html = INDEX.read_text(encoding="utf-8")
    source = html[html.index(START) : html.index(END)]
    out = subprocess.run(
        [NODE, "-"],
        input=source + SEEDED + script,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=30,
    )
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def _draw(seen, draws=20000):
    """Draw `draws` times from videos with these last-seen dates; count per index."""
    return _run(
        f"""
const seen = {json.dumps(seen)};
const counts = seen.map(() => 0);
for (let i = 0; i < {draws}; i++) {{
  counts[pickLeastRecent(seen.map((_, k) => k), k => seen[k], rnd)]++;
}}
process.stdout.write(JSON.stringify(counts));
"""
    )


def test_recently_seen_videos_come_out_far_less():
    """69 videos, the size of the folder this was asked for; index 0 = oldest."""
    counts = _draw([1000 + i for i in range(69)])
    total = sum(counts)
    assert sum(counts[:35]) / total > 0.92  # older half
    assert sum(counts[-17:]) / total < 0.01  # most recent quarter
    assert max(counts) / total < 0.08  # still a draw, not always the oldest


def test_input_order_does_not_matter():
    counts = _draw([3000, 1000, 2000])
    assert counts[1] > counts[2] > counts[0] > 0


def test_never_seen_videos_come_first_and_are_equal():
    counts = _draw([0, 5000, 0, 6000, 0])
    never = [counts[0], counts[2], counts[4]]
    assert min(never) > 4 * max(counts[1], counts[3])
    assert max(never) / min(never) < 1.15


def test_one_video_or_none():
    assert _draw([42], draws=10) == [10]
    assert _run("process.stdout.write(JSON.stringify(pickLeastRecent([], () => 0)))") is None


def test_last_seen_of_an_entry():
    """The date in the list, unless played since; unwatched means never seen."""
    assert _run(
        """
_playedHere.set('played', 900);
_playedHere.set('played-elsewhere-since', 300);
const seen = (path, position, percent) =>
  _entryLastSeen({ path, last_watched: 500, progress: { position, percent } });
process.stdout.write(JSON.stringify([
  seen('partly', 12, 3),
  seen('marked-watched', 0, 100),
  seen('marked-unwatched', 0, 0),
  seen('barely-opened', 2, 0),
  seen('played', 0, 0),
  seen('played-elsewhere-since', 12, 3),
  _entryLastSeen({ path: 'no-row' }),
]));
"""
    ) == [500, 500, 0, 500, 900, 500, 0]
