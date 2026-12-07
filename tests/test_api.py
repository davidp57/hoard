"""Unit tests for MediaBrowser API endpoints."""

import json
import os
import sys
import threading
import time
from pathlib import Path
from unittest.mock import DEFAULT, MagicMock

import pytest
from starlette.testclient import TestClient  # bundled with fastapi

# Env vars are already set by conftest.py before this import
import backend.main as main_mod
from backend.main import MEDIA_ROOT, app

client = TestClient(app)


# ── Frontend shell ────────────────────────────────────────────────────────────


class TestFrontendShell:
    def test_manifest_is_served(self):
        resp = client.get("/manifest.webmanifest")
        assert resp.status_code == 200
        data = resp.json()
        assert data["name"] == "Hoard"
        assert data["display"] == "standalone"

    def test_service_worker_is_served(self):
        resp = client.get("/service-worker.js")
        assert resp.status_code == 200
        assert "self.addEventListener" in resp.text
        assert "CACHE_NAME" in resp.text

    def test_everything_visible_lives_inside_app_root(self):
        """BL-130 copies #app-root, and only #app-root, into the second eye.

        A panel added as a direct child of <body> after it would simply never be
        mirrored — and nothing would say so: the interface would look right on an
        ordinary screen and lose one window in XR glasses. This is the kind of
        hole the lot was written to avoid, so it is guarded here rather than left
        to whoever next opens the file.
        """
        shell = client.get("/").text
        tail = shell.split("</div><!-- /#app-root -->", 1)
        assert len(tail) == 2, "the #app-root wrapper is gone or its marker was renamed"
        # Stop at the first <script>: past that it is JavaScript, where a `<`
        # is a comparison and not a tag.
        after = tail[1].split("<script", 1)[0]
        for chunk in after.split("<")[1:]:
            tag = chunk.split(">", 1)[0].strip().lower()
            if not tag or tag.startswith(("!--", "/")):
                continue
            assert tag.startswith('div id="sbs-mirror"'), (
                f"<{tag}> sits outside #app-root and will never reach the second eye"
            )


# ── /api/quick-folders ──────────────────────────────────────────────────────────────────


class TestQuickFolders:
    def test_empty_initially(self):
        resp = client.get("/api/quick-folders")
        assert resp.status_code == 200
        assert resp.json() == []

    def test_add_and_list(self, subdir_with_video):
        client.post("/api/quick-folders", json={"path": subdir_with_video})
        resp = client.get("/api/quick-folders")
        data = resp.json()
        assert len(data) == 1
        assert data[0]["path"] == subdir_with_video
        assert data[0]["name"] == "series"

    def test_add_idempotent(self, subdir_with_video):
        client.post("/api/quick-folders", json={"path": subdir_with_video})
        client.post("/api/quick-folders", json={"path": subdir_with_video})
        assert len(client.get("/api/quick-folders").json()) == 1

    def test_remove(self, subdir_with_video):
        client.post("/api/quick-folders", json={"path": subdir_with_video})
        resp = client.delete(f"/api/quick-folders?path={subdir_with_video}")
        assert resp.status_code == 200
        assert client.get("/api/quick-folders").json() == []

    def test_add_file_rejected(self, video_file):
        resp = client.post("/api/quick-folders", json={"path": video_file})
        assert resp.status_code == 404

    def test_add_nonexistent_rejected(self):
        resp = client.post("/api/quick-folders", json={"path": "ghost_dir"})
        assert resp.status_code == 404

    def test_path_traversal_blocked(self):
        resp = client.post("/api/quick-folders", json={"path": "../../etc"})
        assert resp.status_code == 403

    def test_is_quick_folder_marked_in_file_list(self, subdir_with_video):
        client.post("/api/quick-folders", json={"path": subdir_with_video})
        entries = client.get("/api/files").json()["entries"]
        entry = next(e for e in entries if e["name"] == "series")
        assert entry["is_quick_folder"] is True

    def test_is_quick_folder_false_by_default(self, subdir_with_video):
        entries = client.get("/api/files").json()["entries"]
        entry = next(e for e in entries if e["name"] == "series")
        assert entry["is_quick_folder"] is False


# ── /api/home-roots ────────────────────────────────────────────────────────────


class TestHomeRoots:
    def test_empty_initially(self):
        resp = client.get("/api/home-roots")
        assert resp.status_code == 200
        assert resp.json() == []

    def test_add_and_list(self, subdir_with_video):
        resp = client.post("/api/home-roots", json={"name": "Séries", "path": subdir_with_video})
        assert resp.status_code == 200
        data = client.get("/api/home-roots").json()
        assert len(data) == 1
        assert data[0]["name"] == "Séries"
        assert data[0]["path"] == subdir_with_video
        assert "id" in data[0]

    def test_add_nonexistent_rejected(self):
        resp = client.post("/api/home-roots", json={"name": "Ghost", "path": "ghost_dir"})
        assert resp.status_code == 404

    def test_add_file_rejected(self, video_file):
        resp = client.post("/api/home-roots", json={"name": "Video", "path": video_file})
        assert resp.status_code == 404

    def test_add_empty_name_rejected(self, subdir_with_video):
        resp = client.post("/api/home-roots", json={"name": "", "path": subdir_with_video})
        assert resp.status_code == 400

    def test_add_whitespace_name_rejected(self, subdir_with_video):
        resp = client.post("/api/home-roots", json={"name": "   ", "path": subdir_with_video})
        assert resp.status_code == 400

    def test_add_duplicate_rejected(self, subdir_with_video):
        client.post("/api/home-roots", json={"name": "A", "path": subdir_with_video})
        resp = client.post("/api/home-roots", json={"name": "B", "path": subdir_with_video})
        assert resp.status_code == 409

    def test_remove(self, subdir_with_video):
        client.post("/api/home-roots", json={"name": "Séries", "path": subdir_with_video})
        root_id = client.get("/api/home-roots").json()[0]["id"]
        resp = client.delete(f"/api/home-roots/{root_id}")
        assert resp.status_code == 200
        assert client.get("/api/home-roots").json() == []

    def test_remove_nonexistent(self):
        resp = client.delete("/api/home-roots/9999")
        assert resp.status_code == 404

    def test_path_traversal_blocked(self):
        resp = client.post("/api/home-roots", json={"name": "Escape", "path": "../../../etc"})
        assert resp.status_code == 403

    def test_first_root_is_default(self, subdir_with_video):
        client.post("/api/home-roots", json={"name": "First", "path": subdir_with_video})
        data = client.get("/api/home-roots").json()
        assert data[0]["is_default"] is True

    def test_second_root_not_default(self, subdir_with_video, subdir_without_video):
        client.post("/api/home-roots", json={"name": "First", "path": subdir_with_video})
        client.post("/api/home-roots", json={"name": "Second", "path": subdir_without_video})
        data = client.get("/api/home-roots").json()
        defaults = [r for r in data if r["is_default"]]
        assert len(defaults) == 1
        assert defaults[0]["name"] == "First"

    def test_set_default(self, subdir_with_video, subdir_without_video):
        client.post("/api/home-roots", json={"name": "First", "path": subdir_with_video})
        client.post("/api/home-roots", json={"name": "Second", "path": subdir_without_video})
        data = client.get("/api/home-roots").json()
        second_id = next(r["id"] for r in data if r["name"] == "Second")
        resp = client.post(f"/api/home-roots/{second_id}/set-default")
        assert resp.status_code == 200
        data = client.get("/api/home-roots").json()
        assert next(r for r in data if r["name"] == "Second")["is_default"] is True
        assert next(r for r in data if r["name"] == "First")["is_default"] is False

    def test_set_default_nonexistent(self):
        resp = client.post("/api/home-roots/9999/set-default")
        assert resp.status_code == 404

    def test_delete_default_promotes_next(self, subdir_with_video, subdir_without_video):
        client.post("/api/home-roots", json={"name": "First", "path": subdir_with_video})
        client.post("/api/home-roots", json={"name": "Second", "path": subdir_without_video})
        data = client.get("/api/home-roots").json()
        first_id = next(r["id"] for r in data if r["name"] == "First")
        client.delete(f"/api/home-roots/{first_id}")
        data = client.get("/api/home-roots").json()
        assert len(data) == 1
        assert data[0]["is_default"] is True
        assert data[0]["name"] == "Second"


# ── /api/files ────────────────────────────────────────────────────────────────


class TestListFiles:
    def test_root_empty(self):
        resp = client.get("/api/files")
        assert resp.status_code == 200
        data = resp.json()
        assert data["path"] == ""
        assert data["entries"] == []
        assert data["breadcrumb"] == []

    def test_root_lists_video(self, video_file):
        resp = client.get("/api/files")
        assert resp.status_code == 200
        names = [e["name"] for e in resp.json()["entries"]]
        assert "sample.mp4" in names

    def test_video_entry_has_progress(self, video_file):
        resp = client.get("/api/files")
        entry = next(e for e in resp.json()["entries"] if e["name"] == "sample.mp4")
        assert entry["is_video"] is True
        assert "progress" in entry
        assert entry["progress"]["percent"] == 0

    def test_directory_entry_has_no_progress(self, subdir_with_video):
        resp = client.get("/api/files")
        entry = next(e for e in resp.json()["entries"] if e["name"] == "series")
        assert entry["is_dir"] is True
        assert "progress" not in entry

    def test_subdir_listing(self, subdir_with_video):
        resp = client.get("/api/files?path=series")
        assert resp.status_code == 200
        data = resp.json()
        assert len(data["breadcrumb"]) == 1
        assert data["breadcrumb"][0]["name"] == "series"
        names = [e["name"] for e in data["entries"]]
        assert "episode01.mp4" in names

    def test_not_found(self):
        resp = client.get("/api/files?path=does_not_exist")
        assert resp.status_code == 404

    def test_path_traversal_blocked(self):
        resp = client.get("/api/files?path=../../etc/passwd")
        assert resp.status_code == 403

    def test_hidden_files_excluded(self):
        hidden = MEDIA_ROOT / ".hidden.mp4"
        hidden.write_bytes(b"\x00" * 64)
        resp = client.get("/api/files")
        names = [e["name"] for e in resp.json()["entries"]]
        assert ".hidden.mp4" not in names

    def test_entries_sorted_by_mtime_desc(self, subdir_with_video, video_file):
        """Entries should be sorted newest-first regardless of type."""
        resp = client.get("/api/files")
        entries = resp.json()["entries"]
        mtimes = [e["mtime"] for e in entries]
        assert mtimes == sorted(mtimes, reverse=True)

    def test_has_progress_false_on_new_dir(self, subdir_with_video):
        resp = client.get("/api/files")
        entry = next(e for e in resp.json()["entries"] if e["name"] == "series")
        assert entry["folder_state"] == "new"

    def test_has_progress_true_when_child_watched(self, subdir_with_video):
        # Save progress for the episode inside the subdir
        client.post(
            "/api/progress?path=series/episode01.mp4",
            json={"position": 300.0, "duration": 600.0},
        )
        resp = client.get("/api/files")
        entry = next(e for e in resp.json()["entries"] if e["name"] == "series")
        assert entry["folder_state"] == "inprogress"

    def test_folder_state_seen_when_all_watched(self, subdir_with_video):
        client.post(
            "/api/progress?path=series/episode01.mp4",
            json={"position": 580.0, "duration": 600.0},
        )
        resp = client.get("/api/files")
        entry = next(e for e in resp.json()["entries"] if e["name"] == "series")
        assert entry["folder_state"] == "seen"


class TestLastWatched:
    """`last_watched` answers "when did I last watch something in here?".

    The filesystem cannot answer it: playing a media writes nothing to disk, so a
    folder never inherits the watch date of a media buried below it.
    """

    def test_unwatched_entries_report_zero(self, subdir_with_video, video_file):
        entries = client.get("/api/files").json()["entries"]
        assert all(e["last_watched"] == 0 for e in entries)

    def test_file_carries_its_own_watch_date(self, video_file):
        client.post(
            "/api/progress?path=sample.mp4",
            json={"position": 30.0, "duration": 600.0},
        )
        entry = next(
            e for e in client.get("/api/files").json()["entries"] if e["name"] == "sample.mp4"
        )
        assert entry["last_watched"] > 0

    def test_folder_inherits_a_nested_watch_date(self):
        """A media two levels down must bubble its date up to the top folder."""
        deep = MEDIA_ROOT / "pack" / "season" / "ep.mp4"
        deep.parent.mkdir(parents=True)
        deep.write_bytes(bytes(64))
        client.post(
            "/api/progress?path=pack/season/ep.mp4",
            json={"position": 42.0, "duration": 600.0},
        )
        top = next(e for e in client.get("/api/files").json()["entries"] if e["name"] == "pack")
        mid = next(
            e for e in client.get("/api/files?path=pack").json()["entries"] if e["name"] == "season"
        )
        assert top["last_watched"] > 0
        assert top["last_watched"] == mid["last_watched"]

    def test_sibling_folder_stays_at_zero(self):
        for rel in ("seen/ep.mp4", "untouched/ep.mp4"):
            f = MEDIA_ROOT / rel
            f.parent.mkdir(parents=True)
            f.write_bytes(bytes(64))
        client.post(
            "/api/progress?path=seen/ep.mp4",
            json={"position": 42.0, "duration": 600.0},
        )
        entries = {e["name"]: e for e in client.get("/api/files").json()["entries"]}
        assert entries["seen"]["last_watched"] > 0
        assert entries["untouched"]["last_watched"] == 0

    def test_search_entries_expose_last_watched(self):
        deep = MEDIA_ROOT / "pack" / "season" / "ep.mp4"
        deep.parent.mkdir(parents=True)
        deep.write_bytes(bytes(64))
        client.post(
            "/api/progress?path=pack/season/ep.mp4",
            json={"position": 42.0, "duration": 600.0},
        )
        entries = {e["name"]: e for e in client.get("/api/search?q=ep").json()["entries"]}
        assert entries["ep.mp4"]["last_watched"] > 0


class TestMarkWatched:
    """`watched` is an explicit state, not a percentage (BL-003).

    A file that was never opened has no known duration, so its watched state cannot
    be expressed as a position.
    """

    def _mark(self, rel, watched):
        return client.post(f"/api/progress/watched?path={rel}", json={"watched": watched})

    def test_mark_watched_without_any_progress_row(self, video_file):
        resp = self._mark("sample.mp4", True)
        assert resp.status_code == 200
        assert resp.json()["percent"] == 100
        entry = next(
            e for e in client.get("/api/files").json()["entries"] if e["name"] == "sample.mp4"
        )
        assert entry["progress"]["percent"] == 100
        assert entry["progress"]["watched"] is True

    def test_unmark_a_fully_watched_file(self, video_file):
        client.post(
            "/api/progress?path=sample.mp4",
            json={"position": 600.0, "duration": 600.0},
        )
        self._mark("sample.mp4", False)
        entry = next(
            e for e in client.get("/api/files").json()["entries"] if e["name"] == "sample.mp4"
        )
        assert entry["progress"]["percent"] == 0
        # Unmarking rewinds: an entry shown as unwatched must not resume mid-way.
        assert entry["progress"]["position"] == 0

    def test_folder_is_seen_when_every_child_is_marked(self, subdir_with_video):
        self._mark("series/episode01.mp4", True)
        entry = next(e for e in client.get("/api/files").json()["entries"] if e["name"] == "series")
        assert entry["folder_state"] == "seen"

    def test_saving_a_position_clears_the_explicit_flag(self, video_file):
        self._mark("sample.mp4", True)
        client.post(
            "/api/progress?path=sample.mp4",
            json={"position": 30.0, "duration": 600.0},
        )
        prog = client.get("/api/progress?path=sample.mp4").json()
        assert prog["watched"] is False
        assert prog["percent"] == 5.0

    def test_marking_counts_as_an_access_for_the_watched_sort(self, video_file):
        self._mark("sample.mp4", True)
        entry = next(
            e for e in client.get("/api/files").json()["entries"] if e["name"] == "sample.mp4"
        )
        assert entry["last_watched"] > 0

    def test_unknown_path_is_404(self):
        assert self._mark("nope.mp4", True).status_code == 404

    def test_migration_adds_the_column_to_an_old_database(self, tmp_path, monkeypatch):
        """A database created before BL-003 must gain the column on startup."""
        import sqlite3

        db = tmp_path / "old.db"
        conn = sqlite3.connect(db)
        conn.execute(
            "CREATE TABLE progress (path TEXT PRIMARY KEY, position REAL DEFAULT 0, "
            "duration REAL DEFAULT 0, updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)"
        )
        conn.execute("INSERT INTO progress (path, position, duration) VALUES ('a.mp4', 5, 10)")
        conn.commit()
        conn.close()

        monkeypatch.setattr(main_mod, "DB_PATH", db)
        main_mod.init_db()

        conn = sqlite3.connect(db)
        try:
            cols = [r[1] for r in conn.execute("PRAGMA table_info(progress)").fetchall()]
            assert "watched" in cols
            row = conn.execute("SELECT watched FROM progress WHERE path = 'a.mp4'").fetchone()
            assert row[0] == 0
        finally:
            conn.close()


# ── Galleries (image folder as a single media) ──────────────────────────────────


def _make_image(rel_path: str) -> None:
    """Create a dummy image file (content irrelevant for detection/listing)."""
    p = MEDIA_ROOT / rel_path
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(b"\xff\xd8\xff\xe0" + b"\x00" * 32)


class TestGallery:
    def test_folder_with_images_is_gallery(self):
        for i in range(4):
            _make_image(f"album/p{i}.jpg")
        entry = next(e for e in client.get("/api/files").json()["entries"] if e["name"] == "album")
        assert entry["is_dir"] is True
        assert entry["media_type"] == "gallery"
        assert "progress" in entry

    def test_three_images_is_not_gallery(self):
        for i in range(3):
            _make_image(f"few/p{i}.jpg")
        entry = next(e for e in client.get("/api/files").json()["entries"] if e["name"] == "few")
        assert entry["media_type"] == "other"
        assert entry["folder_state"] == "new"

    def test_folder_with_video_is_not_gallery(self):
        for i in range(4):
            _make_image(f"mixed/p{i}.jpg")
        (MEDIA_ROOT / "mixed" / "clip.mp4").write_bytes(b"\x00" * 16)
        entry = next(e for e in client.get("/api/files").json()["entries"] if e["name"] == "mixed")
        assert entry["media_type"] == "other"

    def test_is_gallery_handles_permission_error(self):
        folder = MagicMock()
        folder.iterdir.side_effect = PermissionError
        assert main_mod.is_gallery(folder) is False

    def test_folder_with_image_subdir_is_container(self):
        # A folder that contains sub-folders is a browsable container, not a gallery;
        # each leaf sub-folder is its own gallery (no recursive flattening).
        for name in ("a", "b", "c", "d"):
            _make_image(f"library/Album-01/{name}.jpg")
        for name in ("a", "b", "c", "d"):
            _make_image(f"library/Album-02/{name}.jpg")
        root = client.get("/api/files").json()["entries"]
        assert next(e for e in root if e["name"] == "library")["media_type"] == "other"
        albums = client.get("/api/files?path=library").json()["entries"]
        assert {e["name"]: e["media_type"] for e in albums} == {
            "Album-01": "gallery",
            "Album-02": "gallery",
        }

    def test_gallery_list_is_own_level_only(self):
        # Galleries are leaf folders; the sequence never descends into sub-folders.
        for name in ("couverture", "01", "02", "03"):
            _make_image(f"book/{name}.jpg")
        _make_image("book/extra/should-be-ignored.jpg")
        paths = [it["path"] for it in client.get("/api/gallery/list?path=book").json()["items"]]
        assert paths == [
            "book/01.jpg",
            "book/02.jpg",
            "book/03.jpg",
            "book/couverture.jpg",
        ]

    def test_gallery_list_natural_sort(self):
        for n in (1, 2, 10):
            _make_image(f"pages/page-{n}.jpg")
        _make_image("pages/page-3.jpg")
        paths = [it["path"] for it in client.get("/api/gallery/list?path=pages").json()["items"]]
        assert paths == [
            "pages/page-1.jpg",
            "pages/page-2.jpg",
            "pages/page-3.jpg",
            "pages/page-10.jpg",
        ]

    def test_gallery_progress_anchored_on_folder(self):
        for i in range(4):
            _make_image(f"g/p{i}.jpg")
        client.post("/api/progress?path=g", json={"position": 2.0, "duration": 4.0})
        entry = next(e for e in client.get("/api/files").json()["entries"] if e["name"] == "g")
        assert entry["progress"]["position"] == 2.0
        assert entry["progress"]["duration"] == 4.0
        assert entry["progress"]["percent"] == 50.0

    def test_folder_with_pdf_is_still_gallery(self):
        for i in range(4):
            _make_image(f"gp/p{i}.jpg")
        (MEDIA_ROOT / "gp" / "doc.pdf").write_bytes(b"%PDF-1.4")
        entry = next(e for e in client.get("/api/files").json()["entries"] if e["name"] == "gp")
        assert entry["media_type"] == "gallery"

    def test_passengers_with_few_images_is_not_gallery(self):
        # Passenger count must not influence detection: it relies on image_count > 3.
        for i in range(2):
            _make_image(f"gp_mixed/p{i}.jpg")
        (MEDIA_ROOT / "gp_mixed" / "doc.pdf").write_bytes(b"%PDF-1.4")
        (MEDIA_ROOT / "gp_mixed" / "notes.txt").write_text("notes")
        (MEDIA_ROOT / "gp_mixed" / "audio.mp3").write_bytes(b"ID3")
        entry = next(
            e for e in client.get("/api/files").json()["entries"] if e["name"] == "gp_mixed"
        )
        assert entry["media_type"] == "other"

    def test_gallery_list_includes_passengers_in_order(self):
        _make_image("mix/01.jpg")
        _make_image("mix/03.jpg")
        (MEDIA_ROOT / "mix" / "02.pdf").write_bytes(b"%PDF-1.4")
        (MEDIA_ROOT / "mix" / "04.txt").write_text("hello")
        (MEDIA_ROOT / "mix" / "ignore.bin").write_bytes(b"\x00")  # not a passenger → skipped
        items = client.get("/api/gallery/list?path=mix").json()["items"]
        assert [(it["path"].split("/")[-1], it["type"]) for it in items] == [
            ("01.jpg", "image"),
            ("02.pdf", "pdf"),
            ("03.jpg", "image"),
            ("04.txt", "text"),
        ]

    def test_gallery_list_not_found(self):
        resp = client.get("/api/gallery/list?path=nope")
        assert resp.status_code == 404

    def test_gallery_list_path_traversal_blocked(self):
        resp = client.get("/api/gallery/list?path=../../etc")
        assert resp.status_code == 403


class TestThumbnail:
    def test_thumbnail_returns_jpeg(self, monkeypatch):
        _make_image("g/p0.jpg")
        monkeypatch.setattr(main_mod, "FFMPEG_BIN", "ffmpeg")
        monkeypatch.setattr(
            main_mod.subprocess,
            "run",
            lambda *args, **kwargs: MagicMock(stdout=b"\xff\xd8\xff\xe0fakejpeg"),
        )
        resp = client.get("/api/thumbnail?path=g/p0.jpg")
        assert resp.status_code == 200
        assert resp.headers["content-type"].startswith("image/")
        assert resp.content.startswith(b"\xff\xd8")

    def test_thumbnail_404_missing(self):
        resp = client.get("/api/thumbnail?path=nope.jpg")
        assert resp.status_code == 404

    def test_thumbnail_415_not_image(self):
        (MEDIA_ROOT / "note.txt").write_text("hello")
        resp = client.get("/api/thumbnail?path=note.txt")
        assert resp.status_code == 415

    def test_thumbnail_503_without_ffmpeg(self, monkeypatch):
        _make_image("g/p0.jpg")
        monkeypatch.setattr(main_mod, "FFMPEG_BIN", "")
        resp = client.get("/api/thumbnail?path=g/p0.jpg")
        assert resp.status_code == 503

    def test_thumbnail_path_traversal_blocked(self):
        resp = client.get("/api/thumbnail?path=../../etc/passwd")
        assert resp.status_code == 403

    def test_archive_thumbnail_returns_jpeg(self, monkeypatch):
        import zipfile

        with zipfile.ZipFile(MEDIA_ROOT / "book.cbz", "w") as zf:
            zf.writestr("01.jpg", b"\xff\xd8\xff\xe0dummy")
        monkeypatch.setattr(main_mod, "FFMPEG_BIN", "ffmpeg")
        monkeypatch.setattr(
            main_mod.subprocess,
            "run",
            lambda *args, **kwargs: MagicMock(stdout=b"\xff\xd8thumb"),
        )
        resp = client.get("/api/archive/thumbnail?path=book.cbz&index=0")
        assert resp.status_code == 200
        assert resp.headers["content-type"].startswith("image/")

    def test_archive_thumbnail_index_out_of_range(self, monkeypatch):
        import zipfile

        with zipfile.ZipFile(MEDIA_ROOT / "book.cbz", "w") as zf:
            zf.writestr("01.jpg", b"x")
        monkeypatch.setattr(main_mod, "FFMPEG_BIN", "ffmpeg")
        resp = client.get("/api/archive/thumbnail?path=book.cbz&index=5")
        assert resp.status_code == 404


# ── /api/progress ─────────────────────────────────────────────────────────────


class TestProgress:
    def test_no_record_returns_zero(self, video_file):
        resp = client.get(f"/api/progress?path={video_file}")
        assert resp.status_code == 200
        data = resp.json()
        assert data["position"] == 0
        assert data["duration"] == 0
        assert data["percent"] == 0
        assert data["has_saved_progress"] is False

    def test_save_and_read(self, video_file):
        # Save
        resp = client.post(
            f"/api/progress?path={video_file}",
            json={"position": 120.5, "duration": 600.0},
        )
        assert resp.status_code == 200
        assert resp.json()["ok"] is True

        # Read back
        resp = client.get(f"/api/progress?path={video_file}")
        data = resp.json()
        assert data["position"] == 120.5
        assert data["duration"] == 600.0
        assert data["percent"] == pytest.approx(20.1, abs=0.1)
        assert data["has_saved_progress"] is True

    def test_update_overwrites(self, video_file):
        client.post(f"/api/progress?path={video_file}", json={"position": 10, "duration": 100})
        client.post(f"/api/progress?path={video_file}", json={"position": 50, "duration": 100})
        resp = client.get(f"/api/progress?path={video_file}")
        assert resp.json()["position"] == 50

    def test_progress_not_found(self):
        resp = client.get("/api/progress?path=ghost.mp4")
        assert resp.status_code == 404

    def test_path_traversal_on_progress(self):
        resp = client.get("/api/progress?path=../../etc/passwd")
        assert resp.status_code == 403


# ── /api/files DELETE ─────────────────────────────────────────────────────────


class TestDeleteFile:
    def test_delete_file(self, video_file):
        resp = client.delete(f"/api/files?path={video_file}")
        assert resp.status_code == 200
        assert not (MEDIA_ROOT / video_file).exists()

    def test_delete_also_clears_progress(self, video_file):
        client.post(f"/api/progress?path={video_file}", json={"position": 10, "duration": 100})
        client.delete(f"/api/files?path={video_file}")
        # File gone, progress should return 404 (file does not exist)
        resp = client.get(f"/api/progress?path={video_file}")
        assert resp.status_code == 404

    def test_delete_directory(self, subdir_with_video):
        resp = client.delete(f"/api/files?path={subdir_with_video}")
        assert resp.status_code == 200
        assert not (MEDIA_ROOT / subdir_with_video).exists()

    def test_delete_not_found(self):
        resp = client.delete("/api/files?path=ghost.mp4")
        assert resp.status_code == 404

    def test_delete_path_traversal_blocked(self):
        resp = client.delete("/api/files?path=../../important")
        assert resp.status_code == 403


# ── /api/files/move ───────────────────────────────────────────────────────────


class TestMoveFile:
    def _sync_thread(self, monkeypatch):
        """Patch threading.Thread to run the target synchronously (no background thread)."""
        import threading as _threading

        class SyncThread:
            def __init__(self, target, args, daemon=True):
                self._target = target
                self._args = args

            def start(self):
                self._target(*self._args)

        monkeypatch.setattr(_threading, "Thread", SyncThread)

    def test_move_to_subdir(self, video_file, subdir_with_video, monkeypatch):
        self._sync_thread(monkeypatch)
        resp = client.post(
            f"/api/files/move?path={video_file}",
            json={"destination": subdir_with_video},
        )
        assert resp.status_code == 200
        assert "job_id" in resp.json()
        assert (MEDIA_ROOT / subdir_with_video / "sample.mp4").exists()
        assert not (MEDIA_ROOT / video_file).exists()

    def test_move_not_found(self):
        resp = client.post(
            "/api/files/move?path=ghost.mp4",
            json={"destination": "series"},
        )
        assert resp.status_code == 404

    def test_move_updates_progress_key(self, video_file, subdir_with_video, monkeypatch):
        self._sync_thread(monkeypatch)
        client.post(f"/api/progress?path={video_file}", json={"position": 30, "duration": 200})
        client.post(f"/api/files/move?path={video_file}", json={"destination": subdir_with_video})
        resp = client.get("/api/progress?path=series/sample.mp4")
        assert resp.status_code == 200
        assert resp.json()["position"] == 30


# ── Move collisions: a taken destination (BL-090) ─────────────────────────────


def _rows(table, rel):
    import backend.main as m

    with m.get_db() as conn:
        if table == "progress":
            q = "SELECT COUNT(*) AS n FROM progress WHERE path = ?"
        elif table == "segments":
            q = "SELECT COUNT(*) AS n FROM segments WHERE path = ?"
        else:
            q = "SELECT COUNT(*) AS n FROM file_tags WHERE path = ?"
        return conn.execute(q, (rel,)).fetchone()["n"]


class TestMoveDestinationTaken:
    def _sync_thread(self, monkeypatch):
        import threading as _threading

        class SyncThread:
            def __init__(self, target, args, daemon=True):
                self._target = target
                self._args = args

            def start(self):
                self._target(*self._args)

        monkeypatch.setattr(_threading, "Thread", SyncThread)

    def test_same_name_at_destination_is_refused(self, video_file, subdir_with_video):
        (MEDIA_ROOT / subdir_with_video / "sample.mp4").write_bytes(b"VICTIM!!")
        resp = client.post(
            f"/api/files/move?path={video_file}",
            json={"destination": subdir_with_video},
        )
        assert resp.status_code == 409
        detail = resp.json()["detail"]
        assert detail["code"] == "destination_exists"
        assert detail["name"] == "sample.mp4"
        assert detail["overwritable"] is True
        # Nothing moved, nothing clobbered.
        assert (MEDIA_ROOT / video_file).exists()
        assert (MEDIA_ROOT / subdir_with_video / "sample.mp4").read_bytes() == b"VICTIM!!"

    def test_overwrite_replaces_file_and_metadata(self, video_file, subdir_with_video, monkeypatch):
        self._sync_thread(monkeypatch)
        victim = MEDIA_ROOT / subdir_with_video / "sample.mp4"
        victim.write_bytes(b"VICTIM!!")
        client.post("/api/progress?path=series/sample.mp4", json={"position": 99, "duration": 100})
        client.post("/api/tags?path=series/sample.mp4", json={"tag": "old"})
        client.post(f"/api/progress?path={video_file}", json={"position": 12, "duration": 200})
        resp = client.post(
            f"/api/files/move?path={video_file}",
            json={"destination": subdir_with_video, "overwrite": True},
        )
        assert resp.status_code == 200
        assert not (MEDIA_ROOT / video_file).exists()
        assert victim.read_bytes() == bytes(1024)  # the moved file won
        # The victim's metadata is gone, the mover's followed it.
        assert client.get("/api/progress?path=series/sample.mp4").json()["position"] == 12
        assert _rows("file_tags", "series/sample.mp4") == 0
        # No leftover of the aside copy kept during the swap.
        assert not any(p.name.startswith(".") for p in (MEDIA_ROOT / subdir_with_video).iterdir())

    def test_orphan_row_at_destination_does_not_break_the_move(
        self, video_file, subdir_with_video, monkeypatch
    ):
        """The reported crash: a progress row sits at the destination path while no file
        does — the previous occupant was removed outside Hoard."""
        self._sync_thread(monkeypatch)
        import backend.main as m

        with m.get_db() as conn:
            conn.execute(
                "INSERT INTO progress (path, position, duration) VALUES (?, ?, ?)",
                ("series/sample.mp4", 42, 100),
            )
            conn.commit()
        client.post(f"/api/progress?path={video_file}", json={"position": 7, "duration": 200})
        resp = client.post(
            f"/api/files/move?path={video_file}",
            json={"destination": subdir_with_video},
        )
        assert resp.status_code == 200
        assert (MEDIA_ROOT / subdir_with_video / "sample.mp4").exists()
        assert client.get("/api/progress?path=series/sample.mp4").json()["position"] == 7

    def test_move_onto_itself_is_refused(self, video_file):
        resp = client.post(f"/api/files/move?path={video_file}", json={"destination": ""})
        assert resp.status_code == 409
        assert resp.json()["detail"]["code"] == "same_location"

    def test_folder_destination_is_not_overwritable(self, subdir_with_video, tmp_path):
        (MEDIA_ROOT / "box").mkdir()
        (MEDIA_ROOT / "box" / "series").mkdir()
        resp = client.post(
            f"/api/files/move?path={subdir_with_video}",
            json={"destination": "box"},
        )
        assert resp.status_code == 409
        assert resp.json()["detail"]["overwritable"] is False

    def test_moving_a_folder_carries_its_children_metadata(self, subdir_with_video, monkeypatch):
        self._sync_thread(monkeypatch)
        client.post(
            "/api/progress?path=series/episode01.mp4", json={"position": 55, "duration": 100}
        )
        client.post("/api/tags?path=series/episode01.mp4", json={"tag": "keep"})
        (MEDIA_ROOT / "box").mkdir()
        resp = client.post(f"/api/files/move?path={subdir_with_video}", json={"destination": "box"})
        assert resp.status_code == 200
        assert (MEDIA_ROOT / "box" / "series" / "episode01.mp4").exists()
        assert client.get("/api/progress?path=box/series/episode01.mp4").json()["position"] == 55
        assert client.get("/api/tags?path=box/series/episode01.mp4").json()["tags"] == ["keep"]
        assert _rows("progress", "series/episode01.mp4") == 0

    def test_job_reports_an_error_instead_of_hanging(self, video_file, monkeypatch):
        """A failure inside the job thread must surface as an errored job, never as a
        job stuck on 'running' for ever."""
        self._sync_thread(monkeypatch)
        import backend.main as m

        def boom(*a, **k):
            raise OSError("disk on fire")

        monkeypatch.setattr(m, "_move_with_retry", boom)
        (MEDIA_ROOT / "box").mkdir()
        resp = client.post(f"/api/files/move?path={video_file}", json={"destination": "box"})
        job_id = resp.json()["job_id"]
        job = next(j for j in client.get("/api/jobs").json() if j["id"] == job_id)
        assert job["status"] == "error"
        assert "disk on fire" in job["error"]
        # Rolled back: the source keeps its path in the DB.
        assert (MEDIA_ROOT / video_file).exists()


class TestRenameOverOrphanRows:
    """Rename migrates onto the destination path too, so a row left there by a file
    removed outside Hoard breaks it the same way it broke the move."""

    def test_rename_over_an_orphan_tag_row(self):
        f = MEDIA_ROOT / "orig.mp4"
        f.write_bytes(bytes(16))
        client.post("/api/tags?path=orig.mp4", json={"tag": "keep"})
        import backend.main as m

        with m.get_db() as conn:
            conn.execute("INSERT INTO file_tags (path, tag) VALUES (?, ?)", ("renamed.mp4", "keep"))
            conn.commit()
        resp = client.post("/api/files/rename?path=orig.mp4", json={"new_name": "renamed.mp4"})
        assert resp.status_code == 200
        assert client.get("/api/tags?path=renamed.mp4").json()["tags"] == ["keep"]

    def test_rename_over_an_orphan_progress_row(self):
        f = MEDIA_ROOT / "orig2.mp4"
        f.write_bytes(bytes(16))
        client.post("/api/progress?path=orig2.mp4", json={"position": 8, "duration": 100})
        import backend.main as m

        with m.get_db() as conn:
            conn.execute(
                "INSERT INTO progress (path, position, duration) VALUES (?, ?, ?)",
                ("renamed2.mp4", 77, 100),
            )
            conn.commit()
        resp = client.post("/api/files/rename?path=orig2.mp4", json={"new_name": "renamed2.mp4"})
        assert resp.status_code == 200
        assert client.get("/api/progress?path=renamed2.mp4").json()["position"] == 8


class TestDeletePurgesDescendants:
    def test_deleting_a_folder_clears_children_metadata(self, subdir_with_video):
        client.post("/api/progress?path=series/episode01.mp4", json={"position": 5, "duration": 10})
        client.post("/api/tags?path=series/episode01.mp4", json={"tag": "gone"})
        assert client.delete(f"/api/files?path={subdir_with_video}").status_code == 200
        assert _rows("progress", "series/episode01.mp4") == 0
        assert _rows("file_tags", "series/episode01.mp4") == 0


# Note: the legacy /api/stream endpoint was removed (BL-067). Playback of any
# media file now goes through /api/file — see TestFile (range, multi-range,
# 404 and path-traversal coverage).


class TestMediaInfo:
    def test_media_info_returns_baseline_strategy_for_mp4_h264_aac(self, video_file, monkeypatch):
        ffprobe_payload = {
            "streams": [
                {
                    "codec_type": "video",
                    "codec_name": "h264",
                    "codec_tag_string": "avc1",
                    "width": 1920,
                    "height": 1080,
                    "bit_rate": "1500000",
                    "r_frame_rate": "30000/1001",
                    "bits_per_raw_sample": "8",
                },
                {
                    "codec_type": "audio",
                    "codec_name": "aac",
                    "codec_tag_string": "mp4a",
                    "channels": 2,
                    "sample_rate": "48000",
                    "bit_rate": "128000",
                },
            ],
            "format": {
                "format_name": "mov,mp4,m4a,3gp,3g2,mj2",
                "bit_rate": "1628000",
                "duration": "60.0",
            },
        }

        monkeypatch.setattr(main_mod, "FFPROBE_BIN", "ffprobe")
        monkeypatch.setattr(
            main_mod.subprocess,
            "run",
            lambda *args, **kwargs: MagicMock(stdout=json.dumps(ffprobe_payload)),
        )

        resp = client.get(f"/api/media-info?path={video_file}")

        assert resp.status_code == 200
        data = resp.json()
        assert data["path"] == video_file
        assert data["mime_type"] == "video/mp4"
        assert data["strategy"] == "baseline"
        assert data["content_type"] == 'video/mp4; codecs="avc1, mp4a.40.2"'
        assert data["video"]["codec"] == "h264"
        assert data["video"]["content_type"] == 'video/mp4; codecs="avc1"'
        assert data["audio"]["codec"] == "aac"
        assert data["audio"]["content_type"] == 'audio/mp4; codecs="mp4a.40.2"'

    def test_media_info_returns_probe_strategy_for_mp4_hevc(self, video_file, monkeypatch):
        ffprobe_payload = {
            "streams": [
                {
                    "codec_type": "video",
                    "codec_name": "hevc",
                    "codec_tag_string": "hvc1",
                    "width": 3840,
                    "height": 2160,
                    "bit_rate": "9000000",
                    "avg_frame_rate": "24/1",
                    "bits_per_raw_sample": "10",
                },
                {
                    "codec_type": "audio",
                    "codec_name": "aac",
                    "codec_tag_string": "mp4a",
                    "channels": 6,
                    "sample_rate": "48000",
                    "bit_rate": "384000",
                },
            ],
            "format": {
                "format_name": "mov,mp4,m4a,3gp,3g2,mj2",
                "bit_rate": "9384000",
                "duration": "120.0",
            },
        }

        monkeypatch.setattr(main_mod, "FFPROBE_BIN", "ffprobe")
        monkeypatch.setattr(
            main_mod.subprocess,
            "run",
            lambda *args, **kwargs: MagicMock(stdout=json.dumps(ffprobe_payload)),
        )

        resp = client.get(f"/api/media-info?path={video_file}")

        assert resp.status_code == 200
        data = resp.json()
        assert data["strategy"] == "probe"
        assert data["content_type"] == 'video/mp4; codecs="hvc1, mp4a.40.2"'
        assert data["video"]["codec"] == "hevc"
        assert data["video"]["bit_depth"] == 10
        assert data["audio_native"] is True

    def test_media_info_returns_fallback_strategy_for_ac3_audio(self, video_file, monkeypatch):
        ffprobe_payload = {
            "streams": [
                {
                    "codec_type": "video",
                    "codec_name": "h264",
                    "codec_tag_string": "avc1",
                    "width": 1920,
                    "height": 1080,
                    "bit_rate": "3000000",
                    "avg_frame_rate": "24/1",
                    "bits_per_raw_sample": "8",
                },
                {
                    "codec_type": "audio",
                    "codec_name": "ac3",
                    "codec_tag_string": "ac-3",
                    "channels": 6,
                    "sample_rate": "48000",
                    "bit_rate": "384000",
                },
            ],
            "format": {
                "format_name": "mov,mp4,m4a,3gp,3g2,mj2",
                "bit_rate": "3384000",
                "duration": "90.0",
            },
        }

        monkeypatch.setattr(main_mod, "FFPROBE_BIN", "ffprobe")
        monkeypatch.setattr(
            main_mod.subprocess,
            "run",
            lambda *args, **kwargs: MagicMock(stdout=json.dumps(ffprobe_payload)),
        )

        resp = client.get(f"/api/media-info?path={video_file}")

        assert resp.status_code == 200
        data = resp.json()
        assert data["strategy"] == "fallback"
        assert data["audio_native"] is False
        assert data["audio"]["codec"] == "ac3"
        assert data["content_type"] == 'video/mp4; codecs="avc1, ac-3"'
        assert data["audio"]["content_type"] == 'audio/mp4; codecs="ac-3"'

    def test_media_info_returns_fallback_strategy_for_eac3_audio(self, video_file, monkeypatch):
        ffprobe_payload = {
            "streams": [
                {
                    "codec_type": "video",
                    "codec_name": "h264",
                    "codec_tag_string": "avc1",
                    "width": 1920,
                    "height": 1080,
                    "bit_rate": "3000000",
                    "avg_frame_rate": "24/1",
                },
                {
                    "codec_type": "audio",
                    "codec_name": "eac3",
                    "codec_tag_string": "ec-3",
                    "channels": 6,
                    "sample_rate": "48000",
                    "bit_rate": "256000",
                },
            ],
            "format": {
                "format_name": "mov,mp4,m4a,3gp,3g2,mj2",
                "bit_rate": "3256000",
                "duration": "90.0",
            },
        }

        monkeypatch.setattr(main_mod, "FFPROBE_BIN", "ffprobe")
        monkeypatch.setattr(
            main_mod.subprocess,
            "run",
            lambda *args, **kwargs: MagicMock(stdout=json.dumps(ffprobe_payload)),
        )

        resp = client.get(f"/api/media-info?path={video_file}")

        assert resp.status_code == 200
        data = resp.json()
        assert data["strategy"] == "fallback"
        assert data["audio_native"] is False
        assert data["content_type"] == 'video/mp4; codecs="avc1, ec-3"'

    def test_media_info_returns_fallback_strategy_for_dts_audio(self, video_file, monkeypatch):
        ffprobe_payload = {
            "streams": [
                {
                    "codec_type": "video",
                    "codec_name": "h264",
                    "codec_tag_string": "avc1",
                    "width": 1920,
                    "height": 1080,
                    "bit_rate": "3000000",
                    "avg_frame_rate": "24/1",
                },
                {
                    "codec_type": "audio",
                    "codec_name": "dts",
                    "codec_tag_string": "DTS ",
                    "channels": 6,
                    "sample_rate": "48000",
                    "bit_rate": "1509000",
                },
            ],
            "format": {
                "format_name": "matroska,webm",
                "bit_rate": "4509000",
                "duration": "90.0",
            },
        }

        monkeypatch.setattr(main_mod, "FFPROBE_BIN", "ffprobe")
        monkeypatch.setattr(
            main_mod.subprocess,
            "run",
            lambda *args, **kwargs: MagicMock(stdout=json.dumps(ffprobe_payload)),
        )

        resp = client.get(f"/api/media-info?path={video_file}")

        assert resp.status_code == 200
        data = resp.json()
        assert data["strategy"] == "fallback"
        assert data["audio_native"] is False
        assert data["audio"]["codec"] == "dts"

    def test_media_info_audio_native_true_for_baseline(self, video_file, monkeypatch):
        ffprobe_payload = {
            "streams": [
                {
                    "codec_type": "video",
                    "codec_name": "h264",
                    "codec_tag_string": "avc1",
                    "width": 1280,
                    "height": 720,
                    "bit_rate": "1500000",
                    "avg_frame_rate": "30/1",
                },
                {
                    "codec_type": "audio",
                    "codec_name": "aac",
                    "codec_tag_string": "mp4a",
                    "channels": 2,
                    "sample_rate": "44100",
                    "bit_rate": "128000",
                },
            ],
            "format": {
                "format_name": "mov,mp4,m4a,3gp,3g2,mj2",
                "bit_rate": "1628000",
                "duration": "30.0",
            },
        }

        monkeypatch.setattr(main_mod, "FFPROBE_BIN", "ffprobe")
        monkeypatch.setattr(
            main_mod.subprocess,
            "run",
            lambda *args, **kwargs: MagicMock(stdout=json.dumps(ffprobe_payload)),
        )

        resp = client.get(f"/api/media-info?path={video_file}")

        assert resp.status_code == 200
        data = resp.json()
        assert data["strategy"] == "baseline"
        assert data["audio_native"] is True

    def test_media_info_returns_503_without_ffprobe(self, video_file, monkeypatch):
        monkeypatch.setattr(main_mod, "FFPROBE_BIN", "")

        resp = client.get(f"/api/media-info?path={video_file}")

        assert resp.status_code == 503

    def test_media_info_not_found(self):
        resp = client.get("/api/media-info?path=ghost.mp4")
        assert resp.status_code == 404

    def test_media_info_path_traversal_blocked(self):
        resp = client.get("/api/media-info?path=../../etc/passwd")
        assert resp.status_code == 403


# ── /api/browse ───────────────────────────────────────────────────────────────


class TestBrowse:
    def test_browse_root_returns_dirs(self):
        resp = client.get("/api/browse?path=")
        assert resp.status_code == 200
        data = resp.json()
        assert "dirs" in data
        # Every entry must have name and path
        for d in data["dirs"]:
            assert "name" in d
            assert "path" in d

    def test_browse_subdir(self, subdir_with_video):
        resp = client.get(f"/api/browse?path={MEDIA_ROOT}")
        assert resp.status_code == 200
        names = [d["name"] for d in resp.json()["dirs"]]
        assert "series" in names

    def test_browse_not_found(self):
        resp = client.get("/api/browse?path=/does/not/exist/anywhere")
        assert resp.status_code == 404

    def test_browse_parent_is_none_at_root(self):
        resp = client.get("/api/browse?path=")
        assert resp.json()["parent"] is None


# ── /api/settings ─────────────────────────────────────────────────────────────


class TestSettings:
    def test_get_settings_returns_media_root(self):
        resp = client.get("/api/settings")
        assert resp.status_code == 200
        assert "media_root" in resp.json()

    def test_get_settings_returns_default_initial_sweep_seconds(self):
        resp = client.get("/api/settings")
        assert resp.status_code == 200
        assert resp.json()["initial_sweep_seconds"] == "0"

    def test_update_media_root(self, tmp_path):
        new_root = tmp_path / "new_media"
        new_root.mkdir()
        resp = client.post("/api/settings", json={"media_root": str(new_root)})
        assert resp.status_code == 200
        assert resp.json()["ok"] is True
        # Restore original for subsequent tests
        client.post("/api/settings", json={"media_root": str(MEDIA_ROOT)})

    def test_update_media_root_not_found(self):
        resp = client.post("/api/settings", json={"media_root": "/does/not/exist"})
        assert resp.status_code == 404

    def test_update_initial_sweep_seconds(self):
        resp = client.post("/api/settings", json={"initial_sweep_seconds": 600})
        assert resp.status_code == 200
        assert resp.json()["ok"] is True

        resp = client.get("/api/settings")
        assert resp.status_code == 200
        assert resp.json()["initial_sweep_seconds"] == "600"

    def test_update_initial_sweep_seconds_rejects_large_value(self):
        resp = client.post("/api/settings", json={"initial_sweep_seconds": 7201})
        assert resp.status_code == 422

    def test_sort_persists_without_touching_other_settings(self):
        """The sort bar posts sort_by/sort_dir alone on every click (BL-118)."""
        before = client.get("/api/settings").json()["watched_threshold"]
        resp = client.post("/api/settings", json={"sort_by": "watched", "sort_dir": "asc"})
        assert resp.status_code == 200

        s = client.get("/api/settings").json()
        assert s["sort_by"] == "watched"
        assert s["sort_dir"] == "asc"
        assert s["watched_threshold"] == before

        client.post("/api/settings", json={"sort_by": "date", "sort_dir": "desc"})

    def test_gestures_overlay_seen_persists(self):
        client.post("/api/settings", json={"gestures_overlay_seen": True})
        assert client.get("/api/settings").json()["gestures_overlay_seen"] == "1"
        client.post("/api/settings", json={"gestures_overlay_seen": False})
        assert client.get("/api/settings").json()["gestures_overlay_seen"] == "0"

    def test_cookies_path_accepts_valid_txt_file(self, tmp_path):
        cookies = tmp_path / "cookies.txt"
        cookies.write_text("# Netscape HTTP Cookie File\n")
        resp = client.post("/api/settings", json={"download_cookies_path": str(cookies)})
        assert resp.status_code == 200
        assert resp.json()["ok"] is True
        # Clear it again so it does not leak into other tests.
        client.post("/api/settings", json={"download_cookies_path": ""})

    def test_cookies_path_empty_clears_setting(self):
        resp = client.post("/api/settings", json={"download_cookies_path": ""})
        assert resp.status_code == 200
        assert resp.json()["ok"] is True

    def test_cookies_path_rejects_relative_path(self):
        resp = client.post("/api/settings", json={"download_cookies_path": "cookies.txt"})
        assert resp.status_code == 422

    def test_cookies_path_rejects_non_txt_extension(self, tmp_path):
        secret = tmp_path / "secret"
        secret.write_text("sensitive")
        resp = client.post("/api/settings", json={"download_cookies_path": str(secret)})
        assert resp.status_code == 422

    def test_cookies_path_rejects_missing_file(self, tmp_path):
        missing = tmp_path / "nope.txt"
        resp = client.post("/api/settings", json={"download_cookies_path": str(missing)})
        assert resp.status_code == 422

    def test_seek_settings_defaults(self):
        resp = client.get("/api/settings")
        assert resp.status_code == 200
        data = resp.json()
        assert data["seek_short"] == "10"
        assert data["seek_medium"] == "30"
        assert data["seek_long"] == "60"
        assert data["seek_xlong"] == "120"

    def test_seek_settings_can_be_updated(self):
        resp = client.post(
            "/api/settings",
            json={
                "seek_short": 5,
                "seek_medium": 15,
                "seek_long": 45,
                "seek_xlong": 90,
            },
        )
        assert resp.status_code == 200
        assert resp.json()["ok"] is True

        resp = client.get("/api/settings")
        data = resp.json()
        assert data["seek_short"] == "5"
        assert data["seek_medium"] == "15"
        assert data["seek_long"] == "45"
        assert data["seek_xlong"] == "90"

    def test_doubletap_settings_removed(self):
        resp = client.get("/api/settings")
        assert resp.status_code == 200
        data = resp.json()
        assert "doubletap_left" not in data
        assert "doubletap_right_bottom" not in data
        assert "doubletap_right_mid" not in data
        assert "doubletap_right_top" not in data

    def test_transcode_enabled_default_is_true(self):
        resp = client.get("/api/settings")
        assert resp.status_code == 200
        assert resp.json()["transcode_enabled"] == "1"

    def test_transcode_enabled_can_be_disabled(self):
        resp = client.post("/api/settings", json={"transcode_enabled": False})
        assert resp.status_code == 200
        assert resp.json()["ok"] is True

        resp = client.get("/api/settings")
        assert resp.json()["transcode_enabled"] == "0"

    def test_transcode_enabled_can_be_re_enabled(self):
        client.post("/api/settings", json={"transcode_enabled": False})
        resp = client.post("/api/settings", json={"transcode_enabled": True})
        assert resp.status_code == 200

        resp = client.get("/api/settings")
        assert resp.json()["transcode_enabled"] == "1"

    def test_transcode_audio_only_default_is_false(self):
        resp = client.get("/api/settings")
        assert resp.status_code == 200
        assert resp.json()["transcode_audio_only"] == "0"

    def test_transcode_audio_only_can_be_enabled(self):
        resp = client.post("/api/settings", json={"transcode_audio_only": True})
        assert resp.status_code == 200

        resp = client.get("/api/settings")
        assert resp.json()["transcode_audio_only"] == "1"

    def test_transcode_audio_only_can_be_disabled(self):
        client.post("/api/settings", json={"transcode_audio_only": True})
        resp = client.post("/api/settings", json={"transcode_audio_only": False})
        assert resp.status_code == 200

        resp = client.get("/api/settings")
        assert resp.json()["transcode_audio_only"] == "0"

    def test_gamepad_enabled_default_is_true(self):
        resp = client.get("/api/settings")
        assert resp.status_code == 200
        assert resp.json()["gamepad_enabled"] == "1"

    def test_gamepad_enabled_can_be_toggled(self):
        resp = client.post("/api/settings", json={"gamepad_enabled": False})
        assert resp.status_code == 200
        resp = client.get("/api/settings")
        assert resp.json()["gamepad_enabled"] == "0"
        client.post("/api/settings", json={"gamepad_enabled": True})

    def test_gamepad_haptic_default_is_true(self):
        resp = client.get("/api/settings")
        assert resp.json()["gamepad_haptic"] == "1"

    def test_gamepad_deadzone_default(self):
        resp = client.get("/api/settings")
        assert resp.json()["gamepad_deadzone"] == "0.20"

    def test_gamepad_deadzone_can_be_set(self):
        resp = client.post("/api/settings", json={"gamepad_deadzone": 0.30})
        assert resp.status_code == 200
        resp = client.get("/api/settings")
        assert resp.json()["gamepad_deadzone"] == "0.3"

    def test_gamepad_deadzone_clamped(self):
        resp = client.post("/api/settings", json={"gamepad_deadzone": 0.99})
        assert resp.status_code == 422

    def test_gamepad_mapping_default(self):
        resp = client.get("/api/settings")
        assert resp.json()["gamepad_mapping"] == "{}"

    def test_gamepad_mapping_can_be_set(self):
        mapping = '{"0":"play_pause","1":"close_player"}'
        resp = client.post("/api/settings", json={"gamepad_mapping": mapping})
        assert resp.status_code == 200
        resp = client.get("/api/settings")
        assert resp.json()["gamepad_mapping"] == mapping

    def test_gamepad_mapping_invalid_json_rejected(self):
        resp = client.post("/api/settings", json={"gamepad_mapping": "{not valid json}"})
        assert resp.status_code == 422

    def test_fs_progress_zoom_default(self):
        resp = client.get("/api/settings")
        assert resp.status_code == 200
        assert resp.json()["fs_progress_zoom"] == "20"

    def test_fs_progress_zoom_can_be_updated(self):
        resp = client.post("/api/settings", json={"fs_progress_zoom": 30})
        assert resp.status_code == 200
        assert resp.json()["ok"] is True

        resp = client.get("/api/settings")
        assert resp.json()["fs_progress_zoom"] == "30"

    def test_fs_progress_zoom_rejects_too_small(self):
        resp = client.post("/api/settings", json={"fs_progress_zoom": 4})
        assert resp.status_code == 422

    def test_fs_progress_zoom_rejects_too_large(self):
        resp = client.post("/api/settings", json={"fs_progress_zoom": 51})
        assert resp.status_code == 422


# ── /api/initial-sweep ───────────────────────────────────────────────────────


class TestInitialSweep:
    def test_get_initial_sweep_uses_global_default(self, subdir_with_video):
        client.post("/api/settings", json={"initial_sweep_seconds": 600})

        resp = client.get("/api/initial-sweep?path=series")
        assert resp.status_code == 200
        data = resp.json()
        assert data == {
            "path": "series",
            "default_seconds": 600,
            "override_seconds": None,
            "effective_seconds": 600,
            "source": "default",
        }

    def test_post_override_and_read_back(self, subdir_with_video):
        client.post("/api/settings", json={"initial_sweep_seconds": 600})

        resp = client.post("/api/initial-sweep", json={"path": "series", "seconds": 120})
        assert resp.status_code == 200
        assert resp.json()["ok"] is True

        resp = client.get("/api/initial-sweep?path=series")
        assert resp.status_code == 200
        data = resp.json()
        assert data == {
            "path": "series",
            "default_seconds": 600,
            "override_seconds": 120,
            "effective_seconds": 120,
            "source": "override",
        }

    def test_override_zero_disables_folder_even_with_global_default(self, subdir_with_video):
        client.post("/api/settings", json={"initial_sweep_seconds": 600})
        client.post("/api/initial-sweep", json={"path": "series", "seconds": 0})

        resp = client.get("/api/initial-sweep?path=series")
        assert resp.status_code == 200
        data = resp.json()
        assert data == {
            "path": "series",
            "default_seconds": 600,
            "override_seconds": 0,
            "effective_seconds": 0,
            "source": "override",
        }

    def test_delete_override_reverts_to_global_default(self, subdir_with_video):
        client.post("/api/settings", json={"initial_sweep_seconds": 600})
        client.post("/api/initial-sweep", json={"path": "series", "seconds": 90})

        resp = client.delete("/api/initial-sweep?path=series")
        assert resp.status_code == 200
        assert resp.json()["ok"] is True

        resp = client.get("/api/initial-sweep?path=series")
        assert resp.status_code == 200
        data = resp.json()
        assert data == {
            "path": "series",
            "default_seconds": 600,
            "override_seconds": None,
            "effective_seconds": 600,
            "source": "default",
        }

    def test_override_rejects_file_path(self, video_file):
        resp = client.post("/api/initial-sweep", json={"path": video_file, "seconds": 90})
        assert resp.status_code == 404

    def test_override_rejects_large_value(self, subdir_with_video):
        resp = client.post("/api/initial-sweep", json={"path": "series", "seconds": 7201})
        assert resp.status_code == 422

    def test_get_initial_sweep_rejects_path_traversal(self):
        resp = client.get("/api/initial-sweep?path=../../etc")
        assert resp.status_code == 403

    def test_delete_override_for_nonexistent_folder_succeeds(self):
        # Clearing a stale override (folder deleted/renamed on disk) must not 404
        resp = client.delete("/api/initial-sweep?path=no_such_folder")
        assert resp.status_code == 200
        assert resp.json()["ok"] is True

    def test_delete_override_still_rejects_path_traversal(self):
        resp = client.delete("/api/initial-sweep?path=../../etc")
        assert resp.status_code == 403


# ── /api/files/mkdir ──────────────────────────────────────────────────────────


class TestMkdir:
    def test_mkdir_creates_folder(self):
        resp = client.post("/api/files/mkdir?path=", json={"name": "new_folder"})
        assert resp.status_code == 200
        assert (MEDIA_ROOT / "new_folder").is_dir()
        (MEDIA_ROOT / "new_folder").rmdir()

    def test_mkdir_in_subdir(self, subdir_with_video):
        resp = client.post(f"/api/files/mkdir?path={subdir_with_video}", json={"name": "sub"})
        assert resp.status_code == 200
        assert (MEDIA_ROOT / subdir_with_video / "sub").is_dir()

    def test_mkdir_conflict(self):
        (MEDIA_ROOT / "existing").mkdir(exist_ok=True)
        resp = client.post("/api/files/mkdir?path=", json={"name": "existing"})
        assert resp.status_code == 409
        (MEDIA_ROOT / "existing").rmdir()

    def test_mkdir_invalid_name(self):
        resp = client.post("/api/files/mkdir?path=", json={"name": "../escape"})
        assert resp.status_code == 400

    def test_mkdir_parent_not_found(self):
        resp = client.post("/api/files/mkdir?path=ghost_dir", json={"name": "sub"})
        assert resp.status_code == 404


# ── /api/files/cut + /api/jobs ───────────────────────────────────────────────


class TestCut:
    def _noop_thread(self, monkeypatch):
        import threading as _threading

        monkeypatch.setattr(
            _threading,
            "Thread",
            lambda target, args, daemon: type("T", (), {"start": lambda self: None})(),
        )

    def test_cut_returns_job_id(self, video_file, monkeypatch):
        self._noop_thread(monkeypatch)
        (MEDIA_ROOT / "dest").mkdir(exist_ok=True)
        resp = client.post(
            f"/api/files/cut?path={video_file}",
            json={"start": 0.0, "end": 10.0, "destination": "dest"},
        )
        assert resp.status_code == 200
        assert "job_id" in resp.json()

    def test_cut_invalid_range(self, video_file):
        (MEDIA_ROOT / "dest").mkdir(exist_ok=True)
        resp = client.post(
            f"/api/files/cut?path={video_file}",
            json={"start": 20.0, "end": 10.0, "destination": "dest"},
        )
        assert resp.status_code == 400

    def test_cut_dest_not_found(self, video_file):
        resp = client.post(
            f"/api/files/cut?path={video_file}",
            json={"start": 0.0, "end": 10.0, "destination": "no_such_dir"},
        )
        assert resp.status_code == 404

    def test_cut_source_not_found(self):
        (MEDIA_ROOT / "dest").mkdir(exist_ok=True)
        resp = client.post(
            "/api/files/cut?path=ghost.mp4",
            json={"start": 0.0, "end": 10.0, "destination": "dest"},
        )
        assert resp.status_code == 404

    def test_jobs_list(self, video_file, monkeypatch):
        self._noop_thread(monkeypatch)
        (MEDIA_ROOT / "dest").mkdir(exist_ok=True)
        client.post(
            f"/api/files/cut?path={video_file}",
            json={"start": 0.0, "end": 5.0, "destination": "dest"},
        )
        resp = client.get("/api/jobs")
        assert resp.status_code == 200
        assert isinstance(resp.json(), list)
        assert len(resp.json()) >= 1


# ── /api/segments ─────────────────────────────────────────────────────────────


class TestSegments:
    def _noop_thread(self, monkeypatch):
        import threading as _threading

        monkeypatch.setattr(
            _threading,
            "Thread",
            lambda target, args, daemon: type("T", (), {"start": lambda self: None})(),
        )

    def test_empty_initially(self, video_file):
        resp = client.get(f"/api/segments?path={video_file}")
        assert resp.status_code == 200
        assert resp.json() == []

    def test_create_and_list(self, video_file):
        resp = client.post(
            f"/api/segments?path={video_file}",
            json={"seg_in": 5.0, "seg_out": 15.0},
        )
        assert resp.status_code == 200
        seg_id = resp.json()["id"]
        assert isinstance(seg_id, int)

        resp = client.get(f"/api/segments?path={video_file}")
        assert resp.status_code == 200
        segs = resp.json()
        assert len(segs) == 1
        assert segs[0]["id"] == seg_id
        assert segs[0]["seg_in"] == 5.0
        assert segs[0]["seg_out"] == 15.0

    def test_multiple_segments_ordered(self, video_file):
        client.post(f"/api/segments?path={video_file}", json={"seg_in": 30.0, "seg_out": 40.0})
        client.post(f"/api/segments?path={video_file}", json={"seg_in": 10.0, "seg_out": 20.0})
        resp = client.get(f"/api/segments?path={video_file}")
        segs = resp.json()
        assert len(segs) >= 2
        # Ordered by insertion (id ASC)
        ids = [s["id"] for s in segs]
        assert ids == sorted(ids)

    def test_delete_segment(self, video_file):
        r = client.post(f"/api/segments?path={video_file}", json={"seg_in": 1.0, "seg_out": 2.0})
        seg_id = r.json()["id"]
        resp = client.delete(f"/api/segments/{seg_id}")
        assert resp.status_code == 200
        assert resp.json() == {"ok": True}

        segs = client.get(f"/api/segments?path={video_file}").json()
        assert all(s["id"] != seg_id for s in segs)

    def test_delete_nonexistent_segment(self):
        resp = client.delete("/api/segments/999999")
        assert resp.status_code == 404

    def test_invalid_range_rejected(self, video_file):
        resp = client.post(
            f"/api/segments?path={video_file}",
            json={"seg_in": 20.0, "seg_out": 10.0},
        )
        assert resp.status_code == 400

    def test_equal_range_rejected(self, video_file):
        resp = client.post(
            f"/api/segments?path={video_file}",
            json={"seg_in": 10.0, "seg_out": 10.0},
        )
        assert resp.status_code == 400

    def test_export_no_segments_rejected(self, video_file):
        (MEDIA_ROOT / "dest").mkdir(exist_ok=True)
        resp = client.post(
            f"/api/files/export-segments?path={video_file}",
            json={"mode": "merged", "destination": "dest"},
        )
        assert resp.status_code == 400

    def test_export_dest_not_found(self, video_file):
        client.post(f"/api/segments?path={video_file}", json={"seg_in": 0.0, "seg_out": 5.0})
        resp = client.post(
            f"/api/files/export-segments?path={video_file}",
            json={"mode": "merged", "destination": "no_such_dir"},
        )
        assert resp.status_code == 404

    def test_export_source_not_found(self):
        (MEDIA_ROOT / "dest").mkdir(exist_ok=True)
        resp = client.post(
            "/api/files/export-segments?path=ghost.mp4",
            json={"mode": "merged", "destination": "dest"},
        )
        assert resp.status_code == 404

    def test_export_invalid_mode(self, video_file):
        client.post(f"/api/segments?path={video_file}", json={"seg_in": 0.0, "seg_out": 5.0})
        (MEDIA_ROOT / "dest").mkdir(exist_ok=True)
        resp = client.post(
            f"/api/files/export-segments?path={video_file}",
            json={"mode": "badmode", "destination": "dest"},
        )
        assert resp.status_code == 400

    def test_export_individual_returns_job_id(self, video_file, monkeypatch):
        self._noop_thread(monkeypatch)
        client.post(f"/api/segments?path={video_file}", json={"seg_in": 0.0, "seg_out": 5.0})
        client.post(f"/api/segments?path={video_file}", json={"seg_in": 10.0, "seg_out": 15.0})
        (MEDIA_ROOT / "dest").mkdir(exist_ok=True)
        resp = client.post(
            f"/api/files/export-segments?path={video_file}",
            json={"mode": "individual", "destination": "dest"},
        )
        assert resp.status_code == 200
        assert "job_id" in resp.json()

    def test_export_merged_returns_job_id(self, video_file, monkeypatch):
        self._noop_thread(monkeypatch)
        client.post(f"/api/segments?path={video_file}", json={"seg_in": 0.0, "seg_out": 5.0})
        client.post(f"/api/segments?path={video_file}", json={"seg_in": 10.0, "seg_out": 15.0})
        (MEDIA_ROOT / "dest").mkdir(exist_ok=True)
        resp = client.post(
            f"/api/files/export-segments?path={video_file}",
            json={"mode": "merged", "destination": "dest"},
        )
        assert resp.status_code == 200
        assert "job_id" in resp.json()

    def test_path_traversal_rejected(self):
        resp = client.get("/api/segments?path=../../etc/passwd")
        assert resp.status_code in (400, 403)

    def test_segments_isolated_per_path(self, video_file, tmp_path):
        other = "other_video.mp4"
        (MEDIA_ROOT / other).touch()
        client.post(f"/api/segments?path={video_file}", json={"seg_in": 0.0, "seg_out": 5.0})
        resp = client.get(f"/api/segments?path={other}")
        assert resp.json() == []


# ── /api/download ─────────────────────────────────────────────────────────────


def _make_yt_dlp_mock(output_name: str = "video.mp4", *, transfers: bool = True) -> MagicMock:
    """Return a sys.modules-compatible yt_dlp mock.

    It mimics what the real yt-dlp does on a successful run: it fires a
    'downloading' progress event, writes the file, and reports the path it
    wrote in `requested_downloads`. Hoard relies on all three to tell a real
    download from a silently skipped one (BL-079).

    `transfers=False` reproduces a skip: yt-dlp writes nothing and fires only
    'finished', without raising.
    """
    ydl_instance = MagicMock()
    ydl_instance.__enter__ = MagicMock(return_value=ydl_instance)
    ydl_instance.__exit__ = MagicMock(return_value=False)

    def _extract_info(url, download=False):
        opts = ydl_instance._hoard_opts or {}
        outtmpl = opts.get("outtmpl") or f"/tmp/{output_name}"
        # Mirror yt-dlp: resolve the ext field, then unescape doubled percents
        target = Path(str(outtmpl).replace("%(ext)s", "mp4").replace("%%", "%"))
        for hook in opts.get("progress_hooks") or []:
            if transfers:
                hook(
                    {
                        "status": "downloading",
                        "downloaded_bytes": 512,
                        "total_bytes": 512,
                        "filename": str(target),
                    }
                )
            hook({"status": "finished", "filename": str(target)})
        if transfers:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(bytes(512))
        return {"title": "test", "ext": "mp4", "requested_downloads": [{"filepath": str(target)}]}

    ydl_instance._hoard_opts = None
    ydl_instance.extract_info = MagicMock(side_effect=_extract_info)
    ydl_instance.prepare_filename = MagicMock(return_value=f"/tmp/{output_name}")

    def _capture_opts(opts=None, *a, **kw):
        # Returning DEFAULT keeps `YoutubeDL.return_value` as the instance, so
        # tests can still swap `mock.YoutubeDL.return_value.extract_info`.
        ydl_instance._hoard_opts = opts or {}
        return DEFAULT

    class _FakeDownloadError(Exception):
        pass

    mock_module = MagicMock()
    mock_module.YoutubeDL = MagicMock(return_value=ydl_instance, side_effect=_capture_opts)
    mock_module.utils = MagicMock()
    mock_module.utils.DownloadError = _FakeDownloadError
    return mock_module


def _sync_thread_patch(monkeypatch):
    """Run threading.Thread targets and queued download jobs synchronously."""
    import backend.main as main_mod

    class SyncThread:
        def __init__(self, target, args=(), daemon=True, **kwargs):
            self._target = target
            self._args = args

        def start(self):
            self._target(*self._args)

    monkeypatch.setattr(threading, "Thread", SyncThread)

    # Patch the download queue dispatcher to run the job inline instead of
    # enqueuing, so download tests complete synchronously without a worker.
    def sync_enqueue(job_id: str) -> None:
        job = main_mod._jobs[job_id]
        p = job["_params"]
        main_mod._run_download(
            job_id,
            p["url"],
            p["output_dir"],
            p["cookies"],
            p["cookies_file_path"],
            p.get("referer"),
            p.get("title"),
            p.get("candidates"),
        )

    monkeypatch.setattr(main_mod, "_enqueue_download", sync_enqueue)


class TestDownload:
    def test_valid_url_returns_job_id(self, monkeypatch):
        monkeypatch.setitem(sys.modules, "yt_dlp", _make_yt_dlp_mock())
        # No background thread needed — just check the response
        resp = client.post("/api/download", json={"url": "https://example.com/video"})
        assert resp.status_code == 200
        data = resp.json()
        assert "job_id" in data

    def test_empty_url_rejected(self):
        resp = client.post("/api/download", json={"url": ""})
        assert resp.status_code == 400

    def test_file_scheme_rejected(self):
        resp = client.post("/api/download", json={"url": "file:///etc/passwd"})
        assert resp.status_code == 400

    def test_localhost_url_rejected(self):
        resp = client.post("/api/download", json={"url": "http://localhost/video"})
        assert resp.status_code == 400

    def test_private_ip_rejected(self):
        resp = client.post("/api/download", json={"url": "http://192.168.1.1/video"})
        assert resp.status_code == 400

    def test_download_creates_output_dir(self, monkeypatch):
        monkeypatch.setitem(sys.modules, "yt_dlp", _make_yt_dlp_mock())
        _sync_thread_patch(monkeypatch)
        # Set a custom download folder that does not exist yet
        client.post("/api/settings", json={"download_folder": "MyDownloads"})
        resp = client.post("/api/download", json={"url": "https://example.com/video"})
        assert resp.status_code == 200
        from backend.main import MEDIA_ROOT

        assert (MEDIA_ROOT / "MyDownloads").is_dir()

    def test_download_job_appears_in_jobs_list(self, monkeypatch):
        import backend.main as main_mod

        monkeypatch.setitem(sys.modules, "yt_dlp", _make_yt_dlp_mock())
        # Prevent the worker from actually running the download
        monkeypatch.setattr(main_mod, "_enqueue_download", lambda job_id: None)
        client.post("/api/download", json={"url": "https://example.com/video"})
        jobs = client.get("/api/jobs").json()
        download_jobs = [j for j in jobs if j.get("type") == "download"]
        assert len(download_jobs) >= 1
        assert download_jobs[-1]["url"] == "https://example.com/video"

    def test_download_done_after_sync_thread(self, monkeypatch):
        monkeypatch.setitem(sys.modules, "yt_dlp", _make_yt_dlp_mock())
        _sync_thread_patch(monkeypatch)
        resp = client.post("/api/download", json={"url": "https://example.com/video"})
        job_id = resp.json()["job_id"]
        jobs = {j["id"]: j for j in client.get("/api/jobs").json()}
        assert jobs[job_id]["status"] == "done"
        assert jobs[job_id]["progress"] == 100

    def test_download_error_on_yt_dlp_failure(self, monkeypatch):
        mock_yt_dlp = _make_yt_dlp_mock()
        mock_yt_dlp.YoutubeDL.return_value.extract_info.side_effect = Exception("network error")
        monkeypatch.setitem(sys.modules, "yt_dlp", mock_yt_dlp)
        _sync_thread_patch(monkeypatch)
        resp = client.post("/api/download", json={"url": "https://example.com/video"})
        job_id = resp.json()["job_id"]
        jobs = {j["id"]: j for j in client.get("/api/jobs").json()}
        assert jobs[job_id]["status"] == "error"
        assert "network error" in jobs[job_id]["error"]

    def test_download_with_cookies_str(self, monkeypatch):
        """Cookies string should be passed to yt-dlp via a temp file."""
        captured_opts = {}

        def mock_ytdl_init(opts):
            captured_opts.update(opts)
            return _make_yt_dlp_mock().YoutubeDL.return_value

        mock_module = MagicMock()
        mock_module.YoutubeDL = MagicMock(side_effect=mock_ytdl_init)
        monkeypatch.setitem(sys.modules, "yt_dlp", mock_module)
        _sync_thread_patch(monkeypatch)
        client.post(
            "/api/download",
            json={"url": "https://example.com/video", "cookies": "session=abc; token=xyz"},
        )
        assert "cookiefile" in captured_opts

    def test_download_cookies_persistent_file_takes_precedence(self, monkeypatch, tmp_path):
        """When the configured cookies file exists it takes precedence over the inline string."""
        cookies_file = tmp_path / "cookies.txt"
        cookies_file.write_text("persisted=1", encoding="utf-8")

        client.post(
            "/api/settings",
            json={"download_cookies_path": str(cookies_file)},
        )

        captured_opts = {}

        def mock_ytdl_init(opts):
            captured_opts.update(opts)
            return _make_yt_dlp_mock().YoutubeDL.return_value

        mock_module = MagicMock()
        mock_module.YoutubeDL = MagicMock(side_effect=mock_ytdl_init)
        monkeypatch.setitem(sys.modules, "yt_dlp", mock_module)
        _sync_thread_patch(monkeypatch)
        client.post(
            "/api/download",
            json={"url": "https://example.com/video", "cookies": "session=abc"},
        )
        assert captured_opts.get("cookiefile") == str(cookies_file)

        # Reset setting so other tests are unaffected
        client.post("/api/settings", json={"download_cookies_path": ""})

    def test_download_cookies_fallback_when_persistent_file_missing(self, monkeypatch, tmp_path):
        """When the configured cookies file does not exist, fall back to the inline cookies."""
        missing = tmp_path / "missing_cookies.txt"
        assert not missing.exists()

        client.post(
            "/api/settings",
            json={"download_cookies_path": str(missing)},
        )

        captured_opts = {}

        def mock_ytdl_init(opts):
            captured_opts.update(opts)
            return _make_yt_dlp_mock().YoutubeDL.return_value

        mock_module = MagicMock()
        mock_module.YoutubeDL = MagicMock(side_effect=mock_ytdl_init)
        monkeypatch.setitem(sys.modules, "yt_dlp", mock_module)
        _sync_thread_patch(monkeypatch)
        client.post(
            "/api/download",
            json={"url": "https://example.com/video", "cookies": "session=abc"},
        )
        # A temp file should be used — not the missing configured path
        assert "cookiefile" in captured_opts
        assert captured_opts["cookiefile"] != str(missing)

        # Reset setting so other tests are unaffected
        client.post("/api/settings", json={"download_cookies_path": ""})

    def test_download_settings_persisted(self, tmp_path):
        cookies = tmp_path / "cookies.txt"
        cookies.write_text("# Netscape HTTP Cookie File\n")
        resp = client.post(
            "/api/settings",
            json={
                "download_folder": "WebVideos",
                "download_cookies_path": str(cookies),
            },
        )
        assert resp.status_code == 200
        settings = client.get("/api/settings").json()
        assert settings["download_folder"] == "WebVideos"
        assert settings["download_cookies_path"] == str(cookies)
        # Reset so other tests are unaffected
        client.post("/api/settings", json={"download_cookies_path": ""})

    def test_download_referer_sets_http_headers(self, monkeypatch):
        """When referer is provided, yt-dlp should receive an http_headers dict."""
        captured_opts = {}

        def mock_ytdl_init(opts):
            captured_opts.update(opts)
            return _make_yt_dlp_mock().YoutubeDL.return_value

        mock_module = MagicMock()
        mock_module.YoutubeDL = MagicMock(side_effect=mock_ytdl_init)
        monkeypatch.setitem(sys.modules, "yt_dlp", mock_module)
        _sync_thread_patch(monkeypatch)
        client.post(
            "/api/download",
            json={
                "url": "https://cdn.example.com/video.mp4",
                "referer": "https://example.com/posts/123",
            },
        )
        assert (
            captured_opts.get("http_headers", {}).get("Referer") == "https://example.com/posts/123"
        )

    def test_download_no_referer_no_http_headers(self, monkeypatch):
        """When referer is not provided, http_headers should not be set."""
        captured_opts = {}

        def mock_ytdl_init(opts):
            captured_opts.update(opts)
            return _make_yt_dlp_mock().YoutubeDL.return_value

        mock_module = MagicMock()
        mock_module.YoutubeDL = MagicMock(side_effect=mock_ytdl_init)
        monkeypatch.setitem(sys.modules, "yt_dlp", mock_module)
        _sync_thread_patch(monkeypatch)
        client.post(
            "/api/download",
            json={"url": "https://example.com/video"},
        )
        assert "http_headers" not in captured_opts

    def test_download_title_overrides_outtmpl(self, monkeypatch):
        """When title is provided, outtmpl should use the sanitized title instead of %(title)s."""
        captured_opts = {}

        def mock_ytdl_init(opts):
            captured_opts.update(opts)
            return _make_yt_dlp_mock().YoutubeDL.return_value

        mock_module = MagicMock()
        mock_module.YoutubeDL = MagicMock(side_effect=mock_ytdl_init)
        monkeypatch.setitem(sys.modules, "yt_dlp", mock_module)
        _sync_thread_patch(monkeypatch)
        client.post(
            "/api/download",
            json={"url": "https://example.com/video", "title": "My Great Video"},
        )
        outtmpl = captured_opts.get("outtmpl", "")
        assert "My Great Video" in outtmpl
        assert "%(title)s" not in outtmpl

    def test_download_no_title_uses_yt_dlp_title(self, monkeypatch):
        """When title is not provided, outtmpl should use %(title)s (yt-dlp default)."""
        captured_opts = {}

        def mock_ytdl_init(opts):
            captured_opts.update(opts)
            return _make_yt_dlp_mock().YoutubeDL.return_value

        mock_module = MagicMock()
        mock_module.YoutubeDL = MagicMock(side_effect=mock_ytdl_init)
        monkeypatch.setitem(sys.modules, "yt_dlp", mock_module)
        _sync_thread_patch(monkeypatch)
        client.post(
            "/api/download",
            json={"url": "https://example.com/video"},
        )
        outtmpl = captured_opts.get("outtmpl", "")
        assert "%(title)s" in outtmpl

    def test_download_sniffs_html_on_unsupported_url(self, monkeypatch):
        """When yt-dlp returns 'Unsupported URL', backend sniffs HTML and retries."""
        mock_yt_dlp = _make_yt_dlp_mock()
        call_count = [0]
        original_extract = mock_yt_dlp.YoutubeDL.return_value.extract_info

        def _extract_with_fallback(url, download):
            call_count[0] += 1
            if call_count[0] == 1:
                raise mock_yt_dlp.utils.DownloadError(
                    "ERROR: Unsupported URL: https://example.com/page"
                )
            return original_extract(url, download)

        mock_yt_dlp.YoutubeDL.return_value.extract_info = MagicMock(
            side_effect=_extract_with_fallback
        )
        monkeypatch.setitem(sys.modules, "yt_dlp", mock_yt_dlp)
        monkeypatch.setattr(
            "backend.main._sniff_video_source",
            lambda url, cookies: "https://iframe.mediadelivery.net/embed/123/abc",
        )
        _sync_thread_patch(monkeypatch)
        resp = client.post("/api/download", json={"url": "https://example.com/page"})
        job_id = resp.json()["job_id"]
        jobs = {j["id"]: j for j in client.get("/api/jobs").json()}
        assert jobs[job_id]["status"] == "done"
        assert call_count[0] == 2  # first attempt + retry with sniffed URL

    def test_download_sniff_fails_reports_error(self, monkeypatch):
        """When yt-dlp fails + sniffing finds nothing, the job status is 'error'."""
        mock_yt_dlp = _make_yt_dlp_mock()
        mock_yt_dlp.YoutubeDL.return_value.extract_info = MagicMock(
            side_effect=mock_yt_dlp.utils.DownloadError(
                "ERROR: Unsupported URL: https://example.com/page"
            )
        )
        monkeypatch.setitem(sys.modules, "yt_dlp", mock_yt_dlp)
        monkeypatch.setattr("backend.main._sniff_video_source", lambda url, cookies: None)
        _sync_thread_patch(monkeypatch)
        resp = client.post("/api/download", json={"url": "https://example.com/page"})
        job_id = resp.json()["job_id"]
        jobs = {j["id"]: j for j in client.get("/api/jobs").json()}
        assert jobs[job_id]["status"] == "error"
        assert "Unsupported URL" in jobs[job_id]["error"]

    def test_cancel_pending_job(self, monkeypatch):
        """Cancelling a pending job marks it as cancelled before it runs."""
        import backend.main as main_mod

        monkeypatch.setitem(sys.modules, "yt_dlp", _make_yt_dlp_mock())
        monkeypatch.setattr(main_mod, "_enqueue_download", lambda job_id: None)
        resp = client.post("/api/download", json={"url": "https://example.com/video"})
        job_id = resp.json()["job_id"]
        cancel_resp = client.post(f"/api/jobs/{job_id}/cancel")
        assert cancel_resp.status_code == 200
        jobs = {j["id"]: j for j in client.get("/api/jobs").json()}
        assert jobs[job_id]["status"] == "cancelled"

    def test_cancel_unknown_job_returns_404(self):
        resp = client.post("/api/jobs/nonexistent-id/cancel")
        assert resp.status_code == 404

    def test_cancel_already_done_is_noop(self, monkeypatch):
        """Cancelling a finished job returns 200 and leaves status as 'done'."""
        monkeypatch.setitem(sys.modules, "yt_dlp", _make_yt_dlp_mock())
        _sync_thread_patch(monkeypatch)
        resp = client.post("/api/download", json={"url": "https://example.com/video"})
        job_id = resp.json()["job_id"]
        assert client.get("/api/jobs").json()
        # Force done
        jobs_by_id = {j["id"]: j for j in client.get("/api/jobs").json()}
        assert jobs_by_id[job_id]["status"] == "done"
        cancel_resp = client.post(f"/api/jobs/{job_id}/cancel")
        assert cancel_resp.status_code == 200
        jobs_by_id2 = {j["id"]: j for j in client.get("/api/jobs").json()}
        assert jobs_by_id2[job_id]["status"] == "done"

    def test_cancel_running_job_sets_cancelled(self, monkeypatch):
        """When the cancel event fires mid-download, the job ends as 'cancelled'."""
        import backend.main as main_mod

        trigger = {"called": False}

        def intercepted_run(job_id, *a, **kw):
            # Cancel the job the first time progress hook would fire
            main_mod._jobs[job_id]["_cancel_event"].set()
            main_mod._jobs[job_id]["status"] = "cancelled"
            # Don't call original_run — simulates mid-run cancellation
            trigger["called"] = True

        monkeypatch.setitem(sys.modules, "yt_dlp", _make_yt_dlp_mock())
        # Run the preparation thread inline: without this the assertion below
        # races the daemon thread started by /api/download.
        _sync_thread_patch(monkeypatch)
        monkeypatch.setattr(main_mod, "_run_download", intercepted_run)
        monkeypatch.setattr(main_mod, "_enqueue_download", lambda job_id: intercepted_run(job_id))
        resp = client.post("/api/download", json={"url": "https://example.com/video"})
        job_id = resp.json()["job_id"]
        assert trigger["called"]
        jobs = {j["id"]: j for j in client.get("/api/jobs").json()}
        assert jobs[job_id]["status"] == "cancelled"

    def test_jobs_api_does_not_expose_private_fields(self, monkeypatch):
        """The /api/jobs response must not contain _cancel_event or _params."""
        import backend.main as main_mod

        monkeypatch.setitem(sys.modules, "yt_dlp", _make_yt_dlp_mock())
        monkeypatch.setattr(main_mod, "_enqueue_download", lambda job_id: None)
        resp = client.post("/api/download", json={"url": "https://example.com/video"})
        job_id = resp.json()["job_id"]
        jobs = {j["id"]: j for j in client.get("/api/jobs").json()}
        assert "_cancel_event" not in jobs[job_id]
        assert "_params" not in jobs[job_id]

    def test_sequential_queue_runs_one_at_a_time(self, monkeypatch):
        """Two jobs enqueued: second stays pending until first finishes."""
        import backend.main as main_mod

        execution_order = []
        barrier = threading.Event()

        def slow_run(job_id, *a, **kw):
            execution_order.append(("start", job_id))
            barrier.wait(timeout=5)
            main_mod._jobs[job_id]["status"] = "done"
            main_mod._jobs[job_id]["progress"] = 100
            execution_order.append(("end", job_id))

        monkeypatch.setitem(sys.modules, "yt_dlp", _make_yt_dlp_mock())

        # Patch _enqueue_download to use a local queue + worker so we test
        # sequencing without touching the global singleton queue.
        import queue as q

        local_q: q.Queue = q.Queue()

        def local_enqueue(job_id: str) -> None:
            local_q.put(job_id)

        def local_worker() -> None:
            while True:
                jid = local_q.get()
                job = main_mod._jobs.get(jid)
                if job:
                    p = job["_params"]
                    slow_run(jid, p["url"], p["output_dir"], p["cookies"], p["cookies_file_path"])
                local_q.task_done()

        monkeypatch.setattr(main_mod, "_enqueue_download", local_enqueue)
        worker_t = threading.Thread(target=local_worker, daemon=True)
        worker_t.start()

        resp1 = client.post("/api/download", json={"url": "https://example.com/video1"})
        resp2 = client.post("/api/download", json={"url": "https://example.com/video2"})
        job1 = resp1.json()["job_id"]
        job2 = resp2.json()["job_id"]

        # Give the worker time to start job1 before releasing the barrier
        import time as _time

        _time.sleep(0.05)
        # job2 must still be pending while job1 is running
        jobs = {j["id"]: j for j in client.get("/api/jobs").json()}
        assert jobs[job2]["status"] == "pending"

        barrier.set()  # let job1 finish → worker picks up job2
        local_q.join()

        jobs = {j["id"]: j for j in client.get("/api/jobs").json()}
        assert jobs[job1]["status"] == "done"
        # Verify execution order: job1 fully completed before job2 started
        job1_end = next(
            i for i, (ev, jid) in enumerate(execution_order) if ev == "end" and jid == job1
        )
        job2_start = next(
            i for i, (ev, jid) in enumerate(execution_order) if ev == "start" and jid == job2
        )
        assert job1_end < job2_start

    """Unit tests for _sniff_video_source HTML parsing strategies."""

    def _make_urlopen(self, html: str):
        """Return a mock for urllib.request.urlopen that serves *html*."""
        mock_resp = MagicMock()
        mock_resp.read.return_value = html.encode("utf-8")
        mock_resp.__enter__ = lambda s: s
        mock_resp.__exit__ = MagicMock(return_value=False)
        return lambda req, timeout: mock_resp

    def test_detects_iframe_from_known_host(self, monkeypatch):
        """Detects <iframe src> pointing to a known video host in static HTML."""
        from backend.main import _sniff_video_source

        html = '<html><body><iframe src="https://iframe.mediadelivery.net/embed/99/xyz"></iframe></body></html>'
        monkeypatch.setattr("backend.main._open_public_url", self._make_urlopen(html))
        assert (
            _sniff_video_source("https://example.com/page", None)
            == "https://iframe.mediadelivery.net/embed/99/xyz"
        )

    def test_detects_video_src_tag(self, monkeypatch):
        """Detects <video src> in static HTML."""
        from backend.main import _sniff_video_source

        html = '<html><body><video src="https://cdn.example.com/video.mp4"></video></body></html>'
        monkeypatch.setattr("backend.main._open_public_url", self._make_urlopen(html))
        assert (
            _sniff_video_source("https://example.com/page", None)
            == "https://cdn.example.com/video.mp4"
        )

    def test_skips_blob_video_src(self, monkeypatch):
        """Ignores blob: URLs in <video src> and falls back to other strategies."""
        from backend.main import _sniff_video_source

        html = """<html><body>
            <video src="blob:https://example.com/fake"></video>
            <meta property="og:video" content="https://cdn.example.com/video.mp4">
        </body></html>"""
        monkeypatch.setattr("backend.main._open_public_url", self._make_urlopen(html))
        assert (
            _sniff_video_source("https://example.com/page", None)
            == "https://cdn.example.com/video.mp4"
        )

    def test_detects_og_video_meta(self, monkeypatch):
        """Detects <meta property="og:video" content="..."> (OpenGraph)."""
        from backend.main import _sniff_video_source

        html = '<html><head><meta property="og:video" content="https://iframe.mediadelivery.net/embed/1/abc"></head></html>'
        monkeypatch.setattr("backend.main._open_public_url", self._make_urlopen(html))
        assert (
            _sniff_video_source("https://example.com/page", None)
            == "https://iframe.mediadelivery.net/embed/1/abc"
        )

    def test_detects_og_video_url_meta(self, monkeypatch):
        """Detects <meta property="og:video:url" content="...">."""
        from backend.main import _sniff_video_source

        html = '<html><head><meta property="og:video:url" content="https://cdn.example.com/clip.mp4"></head></html>'
        monkeypatch.setattr("backend.main._open_public_url", self._make_urlopen(html))
        assert (
            _sniff_video_source("https://example.com/page", None)
            == "https://cdn.example.com/clip.mp4"
        )

    def test_detects_og_video_secure_url_meta(self, monkeypatch):
        """Detects <meta property="og:video:secure_url" content="...">."""
        from backend.main import _sniff_video_source

        html = '<html><head><meta property="og:video:secure_url" content="https://cdn.example.com/secure.mp4"></head></html>'
        monkeypatch.setattr("backend.main._open_public_url", self._make_urlopen(html))
        assert (
            _sniff_video_source("https://example.com/page", None)
            == "https://cdn.example.com/secure.mp4"
        )

    def test_detects_known_host_url_in_inline_script(self, monkeypatch):
        """Detects BunnyCDN embed URL in an inline <script> block."""
        from backend.main import _sniff_video_source

        html = '<html><head><script>var p={src:"https://iframe.mediadelivery.net/embed/42/vid-id"};</script></head></html>'
        monkeypatch.setattr("backend.main._open_public_url", self._make_urlopen(html))
        assert (
            _sniff_video_source("https://example.com/page", None)
            == "https://iframe.mediadelivery.net/embed/42/vid-id"
        )

    def test_detects_direct_mp4_in_inline_script(self, monkeypatch):
        """Detects a direct .mp4 URL in an inline <script> block."""
        from backend.main import _sniff_video_source

        html = '<html><head><script>var src="https://cdn.example.com/video.mp4?token=abc";</script></head></html>'
        monkeypatch.setattr("backend.main._open_public_url", self._make_urlopen(html))
        assert (
            _sniff_video_source("https://example.com/page", None)
            == "https://cdn.example.com/video.mp4?token=abc"
        )

    def test_detects_m3u8_in_inline_script(self, monkeypatch):
        """Detects an HLS .m3u8 manifest URL in an inline <script> block."""
        from backend.main import _sniff_video_source

        html = '<html><head><script>var hls="https://stream.example.com/live.m3u8";</script></head></html>'
        monkeypatch.setattr("backend.main._open_public_url", self._make_urlopen(html))
        assert (
            _sniff_video_source("https://example.com/page", None)
            == "https://stream.example.com/live.m3u8"
        )

    def test_detects_data_attribute_known_host(self, monkeypatch):
        """Detects a known-host URL in a data-* attribute."""
        from backend.main import _sniff_video_source

        html = '<html><body><div data-video-src="https://iframe.mediadelivery.net/embed/5/abc123"></div></body></html>'
        monkeypatch.setattr("backend.main._open_public_url", self._make_urlopen(html))
        assert (
            _sniff_video_source("https://example.com/page", None)
            == "https://iframe.mediadelivery.net/embed/5/abc123"
        )

    def test_detects_data_attribute_direct_mp4(self, monkeypatch):
        """Detects a direct .mp4 URL in a data-* attribute."""
        from backend.main import _sniff_video_source

        html = '<html><body><div data-src="https://cdn.example.com/clip.mp4"></div></body></html>'
        monkeypatch.setattr("backend.main._open_public_url", self._make_urlopen(html))
        assert (
            _sniff_video_source("https://example.com/page", None)
            == "https://cdn.example.com/clip.mp4"
        )

    def test_priority_iframe_over_video_tag(self, monkeypatch):
        """iframe from known host takes priority over <video src>."""
        from backend.main import _sniff_video_source

        html = """<html><body>
            <video src="https://cdn.example.com/video.mp4"></video>
            <iframe src="https://iframe.mediadelivery.net/embed/99/xyz"></iframe>
        </body></html>"""
        monkeypatch.setattr("backend.main._open_public_url", self._make_urlopen(html))
        assert (
            _sniff_video_source("https://example.com/page", None)
            == "https://iframe.mediadelivery.net/embed/99/xyz"
        )

    def test_priority_video_tag_over_meta(self, monkeypatch):
        """<video src> takes priority over og:video meta."""
        from backend.main import _sniff_video_source

        html = """<html><head>
            <meta property="og:video" content="https://cdn.example.com/meta.mp4">
        </head><body>
            <video src="https://cdn.example.com/direct.mp4"></video>
        </body></html>"""
        monkeypatch.setattr("backend.main._open_public_url", self._make_urlopen(html))
        assert (
            _sniff_video_source("https://example.com/page", None)
            == "https://cdn.example.com/direct.mp4"
        )

    def test_priority_meta_over_script(self, monkeypatch):
        """og:video meta takes priority over URLs found in inline scripts."""
        from backend.main import _sniff_video_source

        html = """<html><head>
            <meta property="og:video" content="https://cdn.example.com/meta.mp4">
            <script>var src="https://cdn.example.com/script.mp4";</script>
        </head></html>"""
        monkeypatch.setattr("backend.main._open_public_url", self._make_urlopen(html))
        assert (
            _sniff_video_source("https://example.com/page", None)
            == "https://cdn.example.com/meta.mp4"
        )

    def test_returns_none_on_no_video(self, monkeypatch):
        """Returns None when no video source is found anywhere."""
        from backend.main import _sniff_video_source

        html = "<html><body><p>No video here, just text.</p></body></html>"
        monkeypatch.setattr("backend.main._open_public_url", self._make_urlopen(html))
        assert _sniff_video_source("https://example.com/page", None) is None

    def test_returns_none_on_network_error(self, monkeypatch):
        """Returns None if the HTTP request fails."""
        from backend.main import _sniff_video_source

        def _fail(req, timeout):
            raise OSError("connection refused")

        monkeypatch.setattr("backend.main._open_public_url", _fail)
        assert _sniff_video_source("https://example.com/page", None) is None


class TestSanitizeFilename:
    def test_removes_invalid_chars(self):
        from backend.main import _sanitize_filename

        assert _sanitize_filename('My Video: "Best" <2024>') == "My Video Best 2024"

    def test_limits_length(self):
        from backend.main import _sanitize_filename

        long_name = "a" * 300
        assert len(_sanitize_filename(long_name)) == 180

    def test_strips_leading_trailing_dots_and_spaces(self):
        from backend.main import _sanitize_filename

        assert _sanitize_filename("  .hidden.  ") == "hidden"

    def test_empty_string_returns_video(self):
        from backend.main import _sanitize_filename

        assert _sanitize_filename("") == "video"

    def test_only_invalid_chars_returns_video(self):
        from backend.main import _sanitize_filename

        assert _sanitize_filename('<>:"/\\|?*') == "video"


class TestDeleteJob:
    def test_delete_existing_done_job(self, monkeypatch):
        """DELETE /api/jobs/{id} removes a done job from the store."""
        from backend.main import _jobs

        job_id = "test-del-job-1"
        _jobs[job_id] = {"id": job_id, "status": "done", "type": "download"}
        resp = client.delete(f"/api/jobs/{job_id}")
        assert resp.status_code == 200
        assert job_id not in _jobs

    def test_delete_nonexistent_job_returns_404(self):
        """DELETE /api/jobs/{id} returns 404 for unknown job."""
        resp = client.delete("/api/jobs/does-not-exist")
        assert resp.status_code == 404

    def test_delete_running_job_allowed(self, monkeypatch):
        """DELETE /api/jobs/{id} is allowed even for active jobs (download continues)."""
        from backend.main import _jobs

        job_id = "test-del-job-2"
        _jobs[job_id] = {"id": job_id, "status": "running", "type": "download"}
        resp = client.delete(f"/api/jobs/{job_id}")
        assert resp.status_code == 200
        assert job_id not in _jobs

    def test_delete_job_removed_from_list(self, monkeypatch):
        """After deletion, job no longer appears in GET /api/jobs."""
        from backend.main import _jobs

        job_id = "test-del-job-3"
        _jobs[job_id] = {"id": job_id, "status": "done", "type": "download"}
        client.delete(f"/api/jobs/{job_id}")
        jobs = client.get("/api/jobs").json()
        assert all(j["id"] != job_id for j in jobs)


class TestCookiesToNetscape:
    def test_basic_conversion(self):
        from backend.main import _cookies_to_netscape

        result = _cookies_to_netscape("foo=bar; baz=qux", "example.com")
        assert "# Netscape HTTP Cookie File" in result
        assert "example.com" in result
        assert "foo\tbar" in result
        assert "baz\tqux" in result

    def test_empty_string(self):
        from backend.main import _cookies_to_netscape

        result = _cookies_to_netscape("", "example.com")
        assert result.strip() == "# Netscape HTTP Cookie File"

    def test_pair_without_value(self):
        from backend.main import _cookies_to_netscape

        result = _cookies_to_netscape("key=; other=val", "example.com")
        lines = result.strip().splitlines()
        # key= should produce an entry with empty value
        assert any("key" in line for line in lines[1:])

    def test_value_with_equals(self):
        from backend.main import _cookies_to_netscape

        # Values containing '=' should be preserved (partition only splits on first =)
        result = _cookies_to_netscape("token=abc=def", "example.com")
        assert "token\tabc=def" in result


# ── Security headers ──────────────────────────────────────────────────────────


class TestSecurityHeaders:
    def test_headers_present_on_api_response(self):
        resp = client.get("/api/settings")
        assert resp.headers["x-content-type-options"] == "nosniff"
        assert resp.headers["x-frame-options"] == "DENY"
        assert "default-src 'self'" in resp.headers["content-security-policy"]

    def test_csp_allows_google_fonts_and_blob(self):
        csp = client.get("/api/settings").headers["content-security-policy"]
        assert "https://fonts.googleapis.com" in csp
        assert "https://fonts.gstatic.com" in csp
        assert "worker-src 'self' blob:" in csp


# ── Database schema ─────────────────────────────────────────────────────────


class TestSchema:
    def _index_names(self):
        import sqlite3

        from backend.main import DB_PATH

        conn = sqlite3.connect(str(DB_PATH))
        try:
            return {
                r[0]
                for r in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'index'"
                ).fetchall()
            }
        finally:
            conn.close()

    def test_progress_active_index_exists(self):
        # Covering index supporting the /api/files progress-map scan (BL-035).
        assert "idx_progress_active" in self._index_names()

    def test_segments_path_index_exists(self):
        assert "idx_segments_path" in self._index_names()


# ── Delete / move DB-first atomicity (BL-034) ──────────────────────────────────


def _progress_position(rel):
    import backend.main as m

    with m.get_db() as conn:
        row = conn.execute("SELECT position FROM progress WHERE path = ?", (rel,)).fetchone()
    return None if row is None else row["position"]


class TestDeleteMoveAtomicity:
    def test_delete_removes_file_and_progress_row(self):
        f = MEDIA_ROOT / "todel.mp4"
        f.write_bytes(b"\x00" * 16)
        client.post("/api/progress?path=todel.mp4", json={"position": 1, "duration": 2})
        assert _progress_position("todel.mp4") == 1
        resp = client.delete("/api/files?path=todel.mp4")
        assert resp.status_code == 200
        assert not f.exists()
        assert _progress_position("todel.mp4") is None

    def test_delete_rolls_back_db_when_fs_fails(self, monkeypatch):
        import pathlib

        f = MEDIA_ROOT / "locked.mp4"
        f.write_bytes(b"\x00" * 16)
        client.post("/api/progress?path=locked.mp4", json={"position": 3, "duration": 6})

        def boom(self):
            raise PermissionError("locked")

        monkeypatch.setattr(pathlib.Path, "unlink", boom)
        resp = client.delete("/api/files?path=locked.mp4")
        assert resp.status_code == 423
        # FS delete failed → DB must be rolled back, row preserved, file intact.
        assert f.exists()
        assert _progress_position("locked.mp4") == 3


# ── Optional HTTP Basic auth (BL-011) ──────────────────────────────────────────


class TestBasicAuth:
    def test_disabled_by_default(self):
        # No HOARD_AUTH_* env in tests → auth off, normal access.
        assert client.get("/api/settings").status_code == 200

    def test_check_basic_auth_helper(self, monkeypatch):
        import base64

        import backend.main as m

        monkeypatch.setattr(m, "HOARD_AUTH_USER", "alice")
        monkeypatch.setattr(m, "HOARD_AUTH_PASS", "secret")
        good = "Basic " + base64.b64encode(b"alice:secret").decode()
        bad = "Basic " + base64.b64encode(b"alice:wrong").decode()
        assert m._check_basic_auth(good) is True
        assert m._check_basic_auth(bad) is False
        assert m._check_basic_auth("") is False

    def test_middleware_challenges_and_allows(self, monkeypatch):
        import base64

        import backend.main as m

        monkeypatch.setattr(m, "HOARD_AUTH_USER", "alice")
        monkeypatch.setattr(m, "HOARD_AUTH_PASS", "secret")
        monkeypatch.setattr(m, "_AUTH_ENABLED", True)
        resp = client.get("/api/settings")
        assert resp.status_code == 401
        assert resp.headers["www-authenticate"].startswith("Basic")
        token = base64.b64encode(b"alice:secret").decode()
        resp = client.get("/api/settings", headers={"Authorization": f"Basic {token}"})
        assert resp.status_code == 200


# ── Health probe reachable without credentials (BL-105) ───────────────────────


class TestHealthz:
    def test_open_while_everything_else_is_locked(self, monkeypatch):
        """The container's HEALTHCHECK has no credentials to offer.

        Before this, the probe hit /api/files: turning auth on made every
        deployment report unhealthy, forever.
        """
        import backend.main as m

        monkeypatch.setattr(m, "HOARD_AUTH_USER", "alice")
        monkeypatch.setattr(m, "HOARD_AUTH_PASS", "secret")
        monkeypatch.setattr(m, "_AUTH_ENABLED", True)

        assert client.get("/api/settings").status_code == 401
        assert client.get("/healthz").status_code == 200

    def test_says_nothing_useful_to_a_stranger(self, monkeypatch):
        """It is the one route an unauthenticated caller can reach, so it must
        not hand out the version, the media path, or any count."""
        import backend.main as m

        monkeypatch.setattr(m, "_AUTH_ENABLED", True)
        assert client.get("/healthz").json() == {"status": "ok"}

    def test_exemption_is_an_exact_match(self, monkeypatch):
        """A prefix test would have let /healthz-anything through the guard."""
        import backend.main as m

        monkeypatch.setattr(m, "HOARD_AUTH_USER", "alice")
        monkeypatch.setattr(m, "HOARD_AUTH_PASS", "secret")
        monkeypatch.setattr(m, "_AUTH_ENABLED", True)

        for path in ("/healthzz", "/healthz-oops", "/healthz/sub"):
            # 401 from the middleware, not 404 from the router: the request
            # must never reach routing.
            assert client.get(path).status_code == 401, path

    def test_reports_unhealthy_when_media_root_is_gone(self, monkeypatch):
        """Still a real probe, not a constant: the old one caught a vanished
        mount, and this one has to keep doing that."""
        import backend.main as m

        monkeypatch.setattr(m, "get_media_root", lambda: Path("/nonexistent-media-root"))
        resp = client.get("/healthz")
        assert resp.status_code == 503
        assert resp.json() == {"status": "error"}


class TestDockerfileProbe:
    """The HEALTHCHECK URL lives in the Dockerfile, where no test looked.

    It has already been wrong once — commit c4cd7cf, "healthcheck uses
    /api/files instead of non-existent /api/config" — and nothing caught it.
    Then /api/files turned out to need credentials, which nothing caught
    either. Both failures are the same shape: a URL in a Dockerfile that no
    test reads. This reads it.
    """

    def _probe_path(self):
        import re

        dockerfile = Path(__file__).resolve().parent.parent / "Dockerfile"
        text = dockerfile.read_text(encoding="utf-8")
        match = re.search(r"://localhost:8000([^'\"\s]*)", text)
        assert match, "no HEALTHCHECK URL found in the Dockerfile"
        return match.group(1)

    def test_probe_hits_a_route_that_exists(self):
        path = self._probe_path()
        assert client.get(path).status_code != 404, (
            f"the Dockerfile HEALTHCHECK probes {path}, which is not a route"
        )

    def test_probe_needs_no_credentials(self, monkeypatch):
        import backend.main as m

        monkeypatch.setattr(m, "HOARD_AUTH_USER", "alice")
        monkeypatch.setattr(m, "HOARD_AUTH_PASS", "secret")
        monkeypatch.setattr(m, "_AUTH_ENABLED", True)

        path = self._probe_path()
        assert client.get(path).status_code == 200, (
            f"the Dockerfile HEALTHCHECK probes {path}, which is behind auth: "
            "enabling credentials would mark every deployment unhealthy"
        )


# ── PIN hashing: scrypt (BL-030) ───────────────────────────────────────────────


class TestPinHashing:
    def test_pin_stored_as_scrypt_and_verifies(self):
        import backend.main as m

        client.post("/api/settings", json={"pin": "4321"})
        with m.get_db() as conn:
            row = conn.execute("SELECT value FROM settings WHERE key='pin_hash'").fetchone()
        assert row["value"].startswith("scrypt$")
        assert client.post("/api/settings/check-pin", json={"pin": "4321"}).status_code == 200
        assert client.post("/api/settings/check-pin", json={"pin": "0000"}).status_code == 401
        client.post("/api/settings", json={"pin": ""})  # cleanup

    def test_legacy_sha256_pin_migrated_on_login(self):
        import hashlib

        import backend.main as m

        legacy = hashlib.sha256(b"1357").hexdigest()
        with m.get_db() as conn:
            m._write_setting(conn, "pin_hash", legacy)
            conn.commit()
        # Legacy PIN still verifies and is transparently upgraded.
        assert client.post("/api/settings/check-pin", json={"pin": "1357"}).status_code == 200
        with m.get_db() as conn:
            row = conn.execute("SELECT value FROM settings WHERE key='pin_hash'").fetchone()
        assert row["value"].startswith("scrypt$")
        client.post("/api/settings", json={"pin": ""})  # cleanup


# ── Rename (BL-006) ────────────────────────────────────────────────────────────


class TestRename:
    def test_rename_file_migrates_progress(self):
        f = MEDIA_ROOT / "old.mp4"
        f.write_bytes(b"\x00" * 16)
        client.post("/api/progress?path=old.mp4", json={"position": 4, "duration": 8})
        resp = client.post("/api/files/rename?path=old.mp4", json={"new_name": "new.mp4"})
        assert resp.status_code == 200
        assert not f.exists()
        assert (MEDIA_ROOT / "new.mp4").exists()
        assert _progress_position("old.mp4") is None
        assert _progress_position("new.mp4") == 4

    def test_rename_folder_migrates_children(self):
        d = MEDIA_ROOT / "season"
        d.mkdir()
        (d / "ep1.mp4").write_bytes(b"\x00" * 16)
        client.post("/api/progress?path=season/ep1.mp4", json={"position": 2, "duration": 10})
        resp = client.post("/api/files/rename?path=season", json={"new_name": "saison"})
        assert resp.status_code == 200
        assert (MEDIA_ROOT / "saison" / "ep1.mp4").exists()
        assert _progress_position("season/ep1.mp4") is None
        assert _progress_position("saison/ep1.mp4") == 2

    def test_rename_collision_409(self):
        (MEDIA_ROOT / "a.mp4").write_bytes(b"\x00" * 8)
        (MEDIA_ROOT / "b.mp4").write_bytes(b"\x00" * 8)
        resp = client.post("/api/files/rename?path=a.mp4", json={"new_name": "b.mp4"})
        assert resp.status_code == 409

    @pytest.mark.parametrize("new_name", ["sub/d.mp4", "a\\b.mp4", ".", "..", "   ", ""])
    def test_rename_invalid_name_400(self, new_name):
        (MEDIA_ROOT / "c.mp4").write_bytes(b"\x00" * 8)
        resp = client.post("/api/files/rename?path=c.mp4", json={"new_name": new_name})
        assert resp.status_code == 400

    def test_rename_not_found_404(self):
        resp = client.post("/api/files/rename?path=ghost.mp4", json={"new_name": "x.mp4"})
        assert resp.status_code == 404

    def test_rename_path_traversal_blocked(self):
        resp = client.post("/api/files/rename?path=../../etc/passwd", json={"new_name": "x"})
        assert resp.status_code == 403


# ── Subtitles (BL-008) ─────────────────────────────────────────────────────────


class TestSubtitles:
    def test_list_matches_sidecars_by_stem(self):
        (MEDIA_ROOT / "movie.mp4").write_bytes(b"\x00" * 16)
        (MEDIA_ROOT / "movie.srt").write_text("1\n00:00:01,000 --> 00:00:02,000\nHi\n")
        (MEDIA_ROOT / "movie.en.srt").write_text("1\n00:00:01,000 --> 00:00:02,000\nHi\n")
        (MEDIA_ROOT / "other.srt").write_text("x")  # different stem → excluded
        subs = client.get("/api/subtitles?path=movie.mp4").json()
        paths = {s["path"] for s in subs}
        assert "movie.srt" in paths
        assert "movie.en.srt" in paths
        assert "other.srt" not in paths
        labels = {s["label"] for s in subs}
        assert "en" in labels  # middle segment becomes the label

    def test_serve_srt_converted_to_vtt(self):
        (MEDIA_ROOT / "s.srt").write_text("1\n00:00:01,000 --> 00:00:04,000\nBonjour\n")
        resp = client.get("/api/subtitle?path=s.srt")
        assert resp.status_code == 200
        assert resp.headers["content-type"].startswith("text/vtt")
        assert resp.text.startswith("WEBVTT")
        assert "00:00:01.000 --> 00:00:04.000" in resp.text  # comma → dot

    def test_serve_ass_converted_to_vtt_plaintext(self):
        ass = (
            "[Events]\n"
            "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
            "Dialogue: 0,0:00:01.00,0:00:03.00,Default,,0,0,0,,{\\i1}Hello{\\i0}\\Nworld\n"
        )
        (MEDIA_ROOT / "a.ass").write_text(ass)
        resp = client.get("/api/subtitle?path=a.ass")
        assert resp.status_code == 200
        assert resp.text.startswith("WEBVTT")
        assert "00:00:01.000 --> 00:00:03.000" in resp.text
        assert "Hello" in resp.text and "world" in resp.text
        assert "{" not in resp.text  # override tags stripped

    def test_serve_vtt_passthrough(self):
        (MEDIA_ROOT / "v.vtt").write_text("WEBVTT\n\n00:00:01.000 --> 00:00:02.000\nHey\n")
        resp = client.get("/api/subtitle?path=v.vtt")
        assert resp.status_code == 200
        assert resp.text.startswith("WEBVTT")

    def test_serve_rejects_non_subtitle(self):
        (MEDIA_ROOT / "note.txt").write_text("hello")
        assert client.get("/api/subtitle?path=note.txt").status_code == 404

    def test_serve_path_traversal_blocked(self):
        assert client.get("/api/subtitle?path=../../etc/passwd").status_code == 403


# ── Audit logging (BL-036) ─────────────────────────────────────────────────────


class TestAuditLogging:
    def test_delete_logs_audit_line(self, caplog):
        import logging

        f = MEDIA_ROOT / "audit.mp4"
        f.write_bytes(b"\x00" * 8)
        with caplog.at_level(logging.INFO, logger="hoard"):
            client.delete("/api/files?path=audit.mp4")
        assert any("file deleted" in r.getMessage() for r in caplog.records)

    def test_settings_update_logs_audit_line(self, caplog):
        import logging

        with caplog.at_level(logging.INFO, logger="hoard"):
            client.post("/api/settings", json={"sort_by": "name"})
        assert any("settings updated" in r.getMessage() for r in caplog.records)

    def test_wrong_pin_logs_warning(self, caplog):
        import logging

        client.post("/api/settings", json={"pin": "1234"})
        with caplog.at_level(logging.WARNING, logger="hoard"):
            resp = client.post("/api/settings/check-pin", json={"pin": "0000"})
        assert resp.status_code == 401
        assert any("PIN check failed" in r.getMessage() for r in caplog.records)
        client.post("/api/settings", json={"pin": ""})  # cleanup


# ── Job store TTL purge (BL-033) ───────────────────────────────────────────────


class TestJobPurge:
    def test_terminal_job_purged_after_ttl(self):
        import time

        import backend.main as m

        m._jobs.clear()
        m._jobs["old"] = {
            "id": "old",
            "status": "done",
            "_finished_at": time.monotonic() - m.JOB_TTL_SECONDS - 1,
        }
        m._purge_old_jobs()
        assert "old" not in m._jobs

    def test_terminal_job_gets_ttl_clock_then_survives(self):
        import backend.main as m

        m._jobs.clear()
        m._jobs["fresh"] = {"id": "fresh", "status": "done"}
        m._purge_old_jobs()  # first sighting: stamps the clock, keeps the job
        assert "fresh" in m._jobs
        assert "_finished_at" in m._jobs["fresh"]

    def test_active_job_never_purged(self):
        import time

        import backend.main as m

        m._jobs.clear()
        m._jobs["run"] = {
            "id": "run",
            "status": "running",
            "_finished_at": time.monotonic() - m.JOB_TTL_SECONDS - 1,
        }
        m._purge_old_jobs()
        assert "run" in m._jobs


# ── MEDIA_ROOT thread-safety (BL-032) ──────────────────────────────────────────


class TestMediaRootThreadSafety:
    def test_get_set_media_root_roundtrip(self, tmp_path):
        import backend.main as m

        original = m.get_media_root()
        try:
            newdir = tmp_path / "mr"
            newdir.mkdir()
            m.set_media_root(newdir)
            assert m.get_media_root() == newdir
        finally:
            m.set_media_root(original)

    def test_safe_path_resolves_against_current_root(self, tmp_path):
        import backend.main as m

        original = m.get_media_root()
        try:
            newdir = tmp_path / "mr2"
            newdir.mkdir()
            (newdir / "a.txt").write_text("x")
            m.set_media_root(newdir)
            assert m.safe_path("a.txt") == (newdir / "a.txt").resolve()
        finally:
            m.set_media_root(original)


# ── /api/search ──────────────────────────────────────────────────────────────


class TestSearch:
    def test_empty_query_rejected(self):
        resp = client.get("/api/search?q=")
        assert resp.status_code == 400

    def test_no_query_param_rejected(self):
        resp = client.get("/api/search")
        assert resp.status_code == 422  # FastAPI validation

    def test_search_finds_file(self):
        from tests.conftest import MEDIA_DIR

        (MEDIA_DIR / "holiday_2024.mp4").write_bytes(b"\x00" * 8)
        (MEDIA_DIR / "work_report.mp4").write_bytes(b"\x00" * 8)
        resp = client.get("/api/search?q=holiday")
        assert resp.status_code == 200
        data = resp.json()
        names = [e["name"] for e in data["entries"]]
        assert "holiday_2024.mp4" in names
        assert "work_report.mp4" not in names

    def test_search_case_insensitive(self):
        from tests.conftest import MEDIA_DIR

        (MEDIA_DIR / "MyMovie.mp4").write_bytes(b"\x00" * 8)
        resp = client.get("/api/search?q=mymovie")
        assert resp.status_code == 200
        names = [e["name"] for e in resp.json()["entries"]]
        assert "MyMovie.mp4" in names

    def test_search_recursive(self):
        from tests.conftest import MEDIA_DIR

        subdir = MEDIA_DIR / "shows"
        subdir.mkdir()
        (subdir / "episode01.mp4").write_bytes(b"\x00" * 8)
        resp = client.get("/api/search?q=episode")
        assert resp.status_code == 200
        names = [e["name"] for e in resp.json()["entries"]]
        assert "episode01.mp4" in names

    def test_search_path_traversal_blocked(self):
        resp = client.get("/api/search?q=test&path=../../../etc")
        assert resp.status_code == 403

    def test_search_scoped_to_subfolder(self):
        from tests.conftest import MEDIA_DIR

        subdir = MEDIA_DIR / "shows"
        subdir.mkdir(exist_ok=True)
        (subdir / "episode_sub.mp4").write_bytes(b"\x00" * 8)
        (MEDIA_DIR / "episode_root.mp4").write_bytes(b"\x00" * 8)
        resp = client.get("/api/search?q=episode&path=shows")
        assert resp.status_code == 200
        names = [e["name"] for e in resp.json()["entries"]]
        assert "episode_sub.mp4" in names
        assert "episode_root.mp4" not in names

    def test_search_nonexistent_path_returns_404(self):
        resp = client.get("/api/search?q=test&path=nonexistent_folder_xyz")
        assert resp.status_code == 404


class TestFileTags:
    def test_get_tags_empty(self):
        from tests.conftest import MEDIA_DIR

        f = MEDIA_DIR / "tagged.mp4"
        f.write_bytes(b"\x00" * 8)
        resp = client.get("/api/tags?path=tagged.mp4")
        assert resp.status_code == 200
        assert resp.json() == {"tags": []}

    def test_add_tag(self):
        from tests.conftest import MEDIA_DIR

        (MEDIA_DIR / "tagged.mp4").write_bytes(b"\x00" * 8)
        resp = client.post("/api/tags?path=tagged.mp4", json={"tag": "Excellent"})
        assert resp.status_code == 200
        assert resp.json()["ok"] is True
        # Tag is lowercased and returned
        tags_resp = client.get("/api/tags?path=tagged.mp4")
        assert "excellent" in tags_resp.json()["tags"]

    def test_add_empty_tag_rejected(self):
        from tests.conftest import MEDIA_DIR

        (MEDIA_DIR / "tagged.mp4").write_bytes(b"\x00" * 8)
        resp = client.post("/api/tags?path=tagged.mp4", json={"tag": "  "})
        assert resp.status_code == 400

    def test_add_duplicate_tag_idempotent(self):
        from tests.conftest import MEDIA_DIR

        (MEDIA_DIR / "tagged.mp4").write_bytes(b"\x00" * 8)
        client.post("/api/tags?path=tagged.mp4", json={"tag": "fav"})
        client.post("/api/tags?path=tagged.mp4", json={"tag": "fav"})
        tags = client.get("/api/tags?path=tagged.mp4").json()["tags"]
        assert tags.count("fav") == 1

    def test_remove_tag(self):
        from tests.conftest import MEDIA_DIR

        (MEDIA_DIR / "tagged.mp4").write_bytes(b"\x00" * 8)
        client.post("/api/tags?path=tagged.mp4", json={"tag": "toremove"})
        resp = client.delete("/api/tags?path=tagged.mp4&tag=toremove")
        assert resp.status_code == 200
        tags = client.get("/api/tags?path=tagged.mp4").json()["tags"]
        assert "toremove" not in tags

    def test_all_tags(self):
        from tests.conftest import MEDIA_DIR

        (MEDIA_DIR / "a.mp4").write_bytes(b"\x00" * 8)
        (MEDIA_DIR / "b.mp4").write_bytes(b"\x00" * 8)
        client.post("/api/tags?path=a.mp4", json={"tag": "alpha"})
        client.post("/api/tags?path=b.mp4", json={"tag": "beta"})
        resp = client.get("/api/all-tags")
        assert resp.status_code == 200
        tags = resp.json()["tags"]
        assert "alpha" in tags
        assert "beta" in tags

    def test_tags_included_in_files_list(self):
        from tests.conftest import MEDIA_DIR

        (MEDIA_DIR / "c.mp4").write_bytes(b"\x00" * 8)
        client.post("/api/tags?path=c.mp4", json={"tag": "mytag"})
        resp = client.get("/api/files")
        assert resp.status_code == 200
        entry = next((e for e in resp.json()["entries"] if e["name"] == "c.mp4"), None)
        assert entry is not None
        assert "mytag" in entry["tags"]

    def test_path_traversal_blocked_get(self):
        resp = client.get("/api/tags?path=../../../etc/passwd")
        assert resp.status_code == 403

    def test_path_traversal_blocked_post(self):
        resp = client.post("/api/tags?path=../../../etc/passwd", json={"tag": "x"})
        assert resp.status_code == 403


# ── /api/file ─────────────────────────────────────────────────────────────────


class TestFileEndpoint:
    def test_serve_image_returns_200(self):
        img = MEDIA_ROOT / "photo.jpg"
        img.write_bytes(b"\xff\xd8\xff\xe0" + b"\x00" * 100)
        resp = client.get("/api/file?path=photo.jpg")
        assert resp.status_code == 200
        assert "image" in resp.headers["content-type"]

    def test_serve_video_via_file_returns_200(self):
        vid = MEDIA_ROOT / "clip.mp4"
        vid.write_bytes(b"\x00" * 200)
        resp = client.get("/api/file?path=clip.mp4")
        assert resp.status_code == 200

    def test_file_range_returns_206(self):
        f = MEDIA_ROOT / "data.bin"
        f.write_bytes(b"A" * 500)
        resp = client.get("/api/file?path=data.bin", headers={"Range": "bytes=0-99"})
        assert resp.status_code == 206
        assert resp.headers["content-range"].startswith("bytes 0-99/")
        assert len(resp.content) == 100

    def test_file_not_found(self):
        resp = client.get("/api/file?path=ghost.jpg")
        assert resp.status_code == 404

    def test_file_path_traversal_blocked(self):
        resp = client.get("/api/file?path=../../etc/passwd")
        assert resp.status_code == 403

    def test_file_multi_range_rejected(self):
        f = MEDIA_ROOT / "multi.bin"
        f.write_bytes(b"B" * 500)
        resp = client.get("/api/file?path=multi.bin", headers={"Range": "bytes=0-9,20-29"})
        assert resp.status_code == 416


# ── /api/files list — media_type field ────────────────────────────────────────


class TestMediaType:
    def test_video_has_media_type_video(self, video_file):
        resp = client.get("/api/files?path=")
        assert resp.status_code == 200
        entries = resp.json()["entries"]
        vids = [e for e in entries if e["name"] == "sample.mp4"]
        assert vids, "video entry not found"
        assert vids[0]["media_type"] == "video"

    def test_image_has_media_type_image(self):
        img = MEDIA_ROOT / "cover.jpg"
        img.write_bytes(b"\xff\xd8\xff\xe0" + b"\x00" * 50)
        resp = client.get("/api/files?path=")
        entries = resp.json()["entries"]
        imgs = [e for e in entries if e["name"] == "cover.jpg"]
        assert imgs, "image entry not found"
        assert imgs[0]["media_type"] == "image"
        assert "progress" in imgs[0]

    def test_audio_has_media_type_audio(self):
        mp3 = MEDIA_ROOT / "track.mp3"
        mp3.write_bytes(b"\xff\xfb" + b"\x00" * 100)
        resp = client.get("/api/files?path=")
        entries = resp.json()["entries"]
        audios = [e for e in entries if e["name"] == "track.mp3"]
        assert audios, "audio entry not found"
        assert audios[0]["media_type"] == "audio"

    def test_pdf_has_media_type_pdf(self):
        pdf = MEDIA_ROOT / "doc.pdf"
        pdf.write_bytes(b"%PDF-1.4\n" + b"\x00" * 50)
        resp = client.get("/api/files?path=")
        entries = resp.json()["entries"]
        pdfs = [e for e in entries if e["name"] == "doc.pdf"]
        assert pdfs, "pdf entry not found"
        assert pdfs[0]["media_type"] == "pdf"

    def test_unknown_file_has_media_type_other_and_no_progress(self):
        txt = MEDIA_ROOT / "notes.txt"
        txt.write_text("hello")
        resp = client.get("/api/files?path=")
        entries = resp.json()["entries"]
        txts = [e for e in entries if e["name"] == "notes.txt"]
        assert txts, "txt entry not found"
        assert txts[0]["media_type"] == "other"
        assert "progress" not in txts[0]


# ── /api/archive ───────────────────────────────────────────────────────────────


class TestArchive:
    def _make_cbz(self, path, image_names):
        import zipfile as zf

        with zf.ZipFile(path, "w") as z:
            for name in image_names:
                z.writestr(name, b"\xff\xd8\xff\xe0" + b"\x00" * 50)

    def test_archive_list_cbz(self):
        cbz = MEDIA_ROOT / "comic.cbz"
        self._make_cbz(cbz, ["page1.jpg", "page2.jpg", "page3.jpg"])
        resp = client.get("/api/archive/list?path=comic.cbz")
        assert resp.status_code == 200
        data = resp.json()
        assert data["count"] == 3
        assert "page1.jpg" in data["images"]

    def test_archive_list_zip(self):
        zp = MEDIA_ROOT / "images.zip"
        self._make_cbz(zp, ["a.png", "b.png"])
        resp = client.get("/api/archive/list?path=images.zip")
        assert resp.status_code == 200
        assert resp.json()["count"] == 2

    def test_archive_image_returns_bytes(self):
        cbz = MEDIA_ROOT / "pages.cbz"
        self._make_cbz(cbz, ["img0.jpg", "img1.jpg"])
        resp = client.get("/api/archive/image?path=pages.cbz&index=0")
        assert resp.status_code == 200
        assert "image" in resp.headers["content-type"]

    def test_archive_image_index_out_of_range(self):
        cbz = MEDIA_ROOT / "single.cbz"
        self._make_cbz(cbz, ["only.jpg"])
        resp = client.get("/api/archive/image?path=single.cbz&index=5")
        assert resp.status_code == 404

    def test_archive_list_not_found(self):
        resp = client.get("/api/archive/list?path=ghost.cbz")
        assert resp.status_code == 404

    def test_archive_unsupported_format(self):
        bad = MEDIA_ROOT / "file.tar"
        bad.write_bytes(b"x" * 10)
        resp = client.get("/api/archive/list?path=file.tar")
        assert resp.status_code == 415

    def test_archive_path_traversal_blocked(self):
        resp = client.get("/api/archive/list?path=../../etc/passwd")
        assert resp.status_code == 403

    def test_archive_image_path_traversal_blocked(self):
        resp = client.get("/api/archive/image?path=../../etc/passwd&index=0")
        assert resp.status_code == 403


# ── Progress for non-video media ───────────────────────────────────────────────


class TestProgressNonVideo:
    def test_save_and_read_progress_for_image(self):
        img = MEDIA_ROOT / "scene.jpg"
        img.write_bytes(b"\xff\xd8\xff\xe0" + b"\x00" * 50)
        resp = client.post("/api/progress?path=scene.jpg", json={"position": 2, "duration": 10})
        assert resp.status_code == 200
        resp = client.get("/api/progress?path=scene.jpg")
        assert resp.status_code == 200
        data = resp.json()
        assert data["position"] == 2
        assert data["duration"] == 10
        assert data["percent"] == 20.0

    def test_save_and_read_progress_for_pdf(self):
        pdf = MEDIA_ROOT / "manual.pdf"
        pdf.write_bytes(b"%PDF-1.4\n" + b"\x00" * 50)
        resp = client.post("/api/progress?path=manual.pdf", json={"position": 5, "duration": 20})
        assert resp.status_code == 200
        data = client.get("/api/progress?path=manual.pdf").json()
        assert data["position"] == 5
        assert data["duration"] == 20


class TestVersion:
    def test_app_version_matches_pyproject(self):
        import tomllib
        from pathlib import Path as _P

        pyproject = _P(main_mod.__file__).resolve().parent.parent / "pyproject.toml"
        with pyproject.open("rb") as fh:
            expected = tomllib.load(fh)["project"]["version"]
        assert main_mod.VERSION == expected != "0.0.0"
        assert client.get("/api/settings").json()["app_version"] == expected


# ── Download history (BL-075) ─────────────────────────────────────────────────


class TestDownloadHistory:
    def _run_one(self, monkeypatch, url="https://example.com/video"):
        monkeypatch.setitem(sys.modules, "yt_dlp", _make_yt_dlp_mock())
        _sync_thread_patch(monkeypatch)
        return client.post("/api/download", json={"url": url}).json()["job_id"]

    def test_history_empty_initially(self):
        data = client.get("/api/downloads").json()
        assert data == {"total": 0, "items": []}

    def test_successful_download_is_recorded(self, monkeypatch):
        job_id = self._run_one(monkeypatch)
        data = client.get("/api/downloads").json()
        assert data["total"] == 1
        entry = data["items"][0]
        assert entry["id"] == job_id
        assert entry["url"] == "https://example.com/video"
        assert entry["status"] == "done"
        assert entry["error"] is None
        assert entry["finished_at"] is not None

    def test_failed_download_records_the_error(self, monkeypatch):
        mock = _make_yt_dlp_mock()

        class _Boom:
            def __init__(self, *a, **kw):
                pass

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def extract_info(self, *a, **kw):
                raise RuntimeError("network unreachable")

        mock.YoutubeDL = _Boom
        monkeypatch.setitem(sys.modules, "yt_dlp", mock)
        _sync_thread_patch(monkeypatch)
        client.post("/api/download", json={"url": "https://example.com/broken"})
        entry = client.get("/api/downloads").json()["items"][0]
        assert entry["status"] == "error"
        assert "network unreachable" in entry["error"]

    def test_history_survives_job_store_purge(self, monkeypatch):
        """The whole point: the entry outlives the in-memory job."""
        self._run_one(monkeypatch)
        main_mod._jobs.clear()
        assert client.get("/api/jobs").json() == []
        assert client.get("/api/downloads").json()["total"] == 1

    def test_non_terminal_rows_become_interrupted_at_startup(self):
        with main_mod.get_db() as conn:
            conn.execute(
                "INSERT INTO downloads (id, url, status) VALUES (?, ?, ?)",
                ("stuck-job", "https://example.com/x", "running"),
            )
            conn.execute(
                "INSERT INTO downloads (id, url, status) VALUES (?, ?, ?)",
                ("finished-job", "https://example.com/y", "done"),
            )
            conn.commit()
        main_mod.mark_interrupted_downloads()
        by_id = {e["id"]: e for e in client.get("/api/downloads").json()["items"]}
        assert by_id["stuck-job"]["status"] == "interrupted"
        assert by_id["stuck-job"]["finished_at"] is not None
        assert by_id["finished-job"]["status"] == "done"

    def test_status_filter_and_pagination(self, monkeypatch):
        self._run_one(monkeypatch, "https://example.com/a")
        self._run_one(monkeypatch, "https://example.com/b")
        assert client.get("/api/downloads").json()["total"] == 2
        assert len(client.get("/api/downloads?limit=1").json()["items"]) == 1
        page2 = client.get("/api/downloads?limit=1&offset=1").json()
        assert page2["total"] == 2 and len(page2["items"]) == 1
        assert client.get("/api/downloads?status=error").json()["items"] == []
        assert len(client.get("/api/downloads?status=done").json()["items"]) == 2

    def test_delete_single_entry(self, monkeypatch):
        job_id = self._run_one(monkeypatch)
        assert client.delete(f"/api/downloads/{job_id}").status_code == 200
        assert client.get("/api/downloads").json()["total"] == 0
        assert client.delete(f"/api/downloads/{job_id}").status_code == 404

    def test_clear_history(self, monkeypatch):
        self._run_one(monkeypatch, "https://example.com/a")
        self._run_one(monkeypatch, "https://example.com/b")
        resp = client.delete("/api/downloads")
        assert resp.status_code == 200 and resp.json()["deleted"] == 2
        assert client.get("/api/downloads").json()["total"] == 0

    def test_retention_purges_old_entries(self):
        with main_mod.get_db() as conn:
            conn.execute(
                "INSERT INTO downloads (id, url, status, created_at) "
                "VALUES (?, ?, ?, datetime('now', '-40 days'))",
                ("old-job", "https://example.com/old", "done"),
            )
            conn.commit()
        # Default retention (0) keeps everything
        main_mod._purge_download_history()
        assert client.get("/api/downloads").json()["total"] == 1
        client.post("/api/settings", json={"download_history_days": 30})
        main_mod._purge_download_history()
        assert client.get("/api/downloads").json()["total"] == 0

    def test_retention_setting_roundtrip(self):
        assert client.get("/api/settings").json()["download_history_days"] == "0"
        client.post("/api/settings", json={"download_history_days": 15})
        assert client.get("/api/settings").json()["download_history_days"] == "15"


# ── Logs (BL-076) ─────────────────────────────────────────────────────────────


class TestLogs:
    def test_reports_disabled_when_no_log_file(self):
        """The suite runs with an empty LOG_DIR — the endpoint must say so."""
        data = client.get("/api/logs").json()
        assert data["enabled"] is False
        assert data["lines"] == []
        assert data["retention_days"] == main_mod.LOG_RETENTION_DAYS

    def test_reads_tail_of_log_file(self, monkeypatch, tmp_path):
        log_file = tmp_path / "hoard.log"
        log_file.write_text(
            "\n".join(f"2026-01-01 00:00:0{i % 10} [INFO] hoard: line {i}" for i in range(50)),
            encoding="utf-8",
        )
        monkeypatch.setattr(main_mod, "LOG_FILE", log_file)
        data = client.get("/api/logs?lines=5").json()
        assert data["enabled"] is True
        assert len(data["lines"]) == 5
        assert data["lines"][-1].endswith("line 49")

    def test_level_filter_keeps_traceback_continuations(self, monkeypatch, tmp_path):
        log_file = tmp_path / "hoard.log"
        log_file.write_text(
            "2026-01-01 00:00:00 [INFO] hoard: routine\n"
            "2026-01-01 00:00:01 [ERROR] hoard: boom\n"
            "    File nowhere.py, line 1\n"
            "2026-01-01 00:00:02 [INFO] hoard: routine again\n",
            encoding="utf-8",
        )
        monkeypatch.setattr(main_mod, "LOG_FILE", log_file)
        lines = client.get("/api/logs?level=ERROR").json()["lines"]
        assert len(lines) == 2
        assert "boom" in lines[0]
        assert "File nowhere.py" in lines[1]

    def test_invalid_line_count_is_rejected(self):
        assert client.get("/api/logs?lines=0").status_code == 422
        assert client.get("/api/logs?lines=99999").status_code == 422


# ── Restart (BL-077) ──────────────────────────────────────────────────────────


class TestRestart:
    def _capture_terminate(self, monkeypatch):
        """Capture the restart without ever arming the real kill.

        Patching `_delayed_terminate` (not `_terminate_process`) means no thread
        is left sleeping with a reference that could outlive the patch — the
        race that could take pytest down with it. See BL-081.
        """
        fired = threading.Event()
        monkeypatch.setattr(main_mod, "_delayed_terminate", lambda *a, **kw: fired.set())
        return fired

    def test_restart_answers_then_terminates(self, monkeypatch):
        fired = self._capture_terminate(monkeypatch)
        resp = client.post("/api/restart")
        assert resp.status_code == 200
        assert resp.json()["ok"] is True
        assert isinstance(resp.json()["supervised"], bool)
        assert fired.wait(timeout=5), "process termination was never triggered"

    def test_refuses_while_a_download_is_active(self, monkeypatch):
        fired = self._capture_terminate(monkeypatch)
        main_mod._jobs["live"] = {
            "id": "live",
            "type": "download",
            "status": "running",
            "url": "https://example.com/v",
        }
        resp = client.post("/api/restart")
        assert resp.status_code == 409
        assert "force=true" in resp.json()["detail"]
        assert not fired.is_set()

    def test_force_restarts_despite_active_download(self, monkeypatch):
        fired = self._capture_terminate(monkeypatch)
        main_mod._jobs["live"] = {
            "id": "live",
            "type": "download",
            "status": "running",
            "url": "https://example.com/v",
        }
        resp = client.post("/api/restart", json={"force": True})
        assert resp.status_code == 200
        assert fired.wait(timeout=5)

    def test_finished_downloads_do_not_block(self, monkeypatch):
        fired = self._capture_terminate(monkeypatch)
        main_mod._jobs["old"] = {
            "id": "old",
            "type": "download",
            "status": "done",
            "url": "https://example.com/v",
        }
        assert client.post("/api/restart").status_code == 200
        assert fired.wait(timeout=5)

    def test_delayed_terminate_calls_the_real_terminator(self, monkeypatch):
        """The indirection itself, exercised synchronously — no thread, no race."""
        called = []
        monkeypatch.setattr(main_mod, "_terminate_process", lambda: called.append(True))
        main_mod._delayed_terminate(0)
        assert called == [True]

    def test_supervised_flag_follows_env_override(self, monkeypatch):
        monkeypatch.setenv("RESTART_SUPERVISED", "0")
        assert main_mod._is_supervised() is False
        monkeypatch.setenv("RESTART_SUPERVISED", "1")
        assert main_mod._is_supervised() is True


# ── Download worker resilience (BL-078) ───────────────────────────────────────


class TestDownloadWorkerResilience:
    """A crashing job must not kill the worker thread for the whole process."""

    def _wait_for_terminal(self, job_id, timeout=5.0):
        """Wait until the real worker thread has settled this job.

        Polling the queue would race the preparation thread, which enqueues the
        job slightly after /api/download returns.
        """
        deadline = time.time() + timeout
        while time.time() < deadline:
            job = main_mod._jobs.get(job_id)
            if job and job.get("status") in main_mod._TERMINAL_DOWNLOAD_STATES:
                return True
            time.sleep(0.02)
        return False

    def test_worker_survives_a_crashing_job(self, monkeypatch):
        calls = []

        def exploding_run(job_id, *a, **kw):
            calls.append(job_id)
            if len(calls) == 1:
                raise RuntimeError("yt-dlp exploded")
            job = main_mod._jobs[job_id]
            job["status"] = "done"
            main_mod._persist_download(job)  # the real _run_download does this

        monkeypatch.setitem(sys.modules, "yt_dlp", _make_yt_dlp_mock())
        monkeypatch.setattr(main_mod, "_run_download", exploding_run)

        first = client.post("/api/download", json={"url": "https://example.com/one"})
        assert first.status_code == 200
        first_id = first.json()["job_id"]
        assert self._wait_for_terminal(first_id), "worker never picked up the first job"

        # The crashing job is reported as an error instead of vanishing
        entry = {e["id"]: e for e in client.get("/api/downloads").json()["items"]}[first_id]
        assert entry["status"] == "error"
        assert "yt-dlp exploded" in entry["error"]

        # ...and the worker is still alive to process the next one
        second = client.post("/api/download", json={"url": "https://example.com/two"})
        second_id = second.json()["job_id"]
        assert self._wait_for_terminal(second_id), "worker died after the first job crashed"
        assert len(calls) == 2
        entry2 = {e["id"]: e for e in client.get("/api/downloads").json()["items"]}[second_id]
        assert entry2["status"] == "done"

    def test_worker_thread_is_still_running(self):
        alive = [t for t in threading.enumerate() if t.name == "dl-worker" and t.is_alive()]
        assert alive, "the download worker thread is gone"


# ── Sourcery review follow-ups on PR #39 ──────────────────────────────────────


class TestDownloadHistoryReviewFixes:
    def _seed(self, rows):
        with main_mod.get_db() as conn:
            for i, (status, age_days) in enumerate(rows):
                conn.execute(
                    "INSERT INTO downloads (id, url, status, created_at) "
                    "VALUES (?, ?, ?, datetime('now', ?))",
                    (f"job-{i}", f"https://example.com/{i}", status, f"-{age_days} days"),
                )
            conn.commit()

    def test_total_respects_the_status_filter(self):
        """A filtered listing must report the filtered count, not the grand total."""
        self._seed([("done", 0), ("done", 0), ("error", 0), ("cancelled", 0)])
        assert client.get("/api/downloads").json()["total"] == 4
        done = client.get("/api/downloads?status=done").json()
        assert done["total"] == 2 and len(done["items"]) == 2
        error = client.get("/api/downloads?status=error").json()
        assert error["total"] == 1

    def test_filtered_total_survives_pagination(self):
        self._seed([("done", 0)] * 5 + [("error", 0)] * 3)
        page = client.get("/api/downloads?status=done&limit=2").json()
        assert page["total"] == 5, "total must count all matching rows, not the page"
        assert len(page["items"]) == 2

    def test_retention_is_applied_at_startup(self):
        """An instance that never receives a download must still purge old rows."""
        client.post("/api/settings", json={"download_history_days": 30})
        self._seed([("done", 40), ("done", 1)])
        assert client.get("/api/downloads").json()["total"] == 2
        # Simulates the module-level call made right after init_db()
        main_mod._purge_download_history()
        items = client.get("/api/downloads").json()["items"]
        assert len(items) == 1, "the 40-day-old entry should have been purged"

    def test_unknown_status_is_treated_as_unfinished(self):
        """The interrupted sweep lists terminal states literally in SQL.

        It must stay in sync with _TERMINAL_DOWNLOAD_STATES: anything not in
        that tuple is unfinished and gets swept, anything in it is left alone.
        """
        with main_mod.get_db() as conn:
            conn.execute(
                "INSERT INTO downloads (id, url, status) VALUES (?, ?, ?)",
                ("weird", "https://example.com/w", "some-future-state"),
            )
            for state in main_mod._TERMINAL_DOWNLOAD_STATES:
                conn.execute(
                    "INSERT INTO downloads (id, url, status) VALUES (?, ?, ?)",
                    (f"term-{state}", "https://example.com/t", state),
                )
            conn.commit()
        main_mod.mark_interrupted_downloads()
        by_id = {e["id"]: e for e in client.get("/api/downloads?limit=1000").json()["items"]}
        assert by_id["weird"]["status"] == "interrupted"
        for state in main_mod._TERMINAL_DOWNLOAD_STATES:
            assert by_id[f"term-{state}"]["status"] == state


# ── Download integrity (BL-079) ───────────────────────────────────────────────


class TestDownloadIntegrity:
    """The bug that lost videos: yt-dlp skips a download whose target name is
    already taken, raises nothing, still emits 'finished' — and Hoard reported
    success for a file it never wrote."""

    def _dl_dir(self):
        return MEDIA_ROOT / "Downloads"

    def test_same_title_twice_produces_two_files(self, monkeypatch):
        monkeypatch.setitem(sys.modules, "yt_dlp", _make_yt_dlp_mock())
        _sync_thread_patch(monkeypatch)
        for url in ("https://example.com/a", "https://example.com/b"):
            resp = client.post("/api/download", json={"url": url, "title": "Meme titre"})
            assert resp.status_code == 200
        names = sorted(p.name for p in self._dl_dir().iterdir())
        assert names == ["Meme titre (2).mp4", "Meme titre.mp4"], names
        statuses = [i["status"] for i in client.get("/api/downloads").json()["items"]]
        assert statuses == ["done", "done"]

    def test_skipped_download_is_an_error_not_a_success(self, monkeypatch):
        """A transfer that moves zero bytes must never be reported as done."""
        monkeypatch.setitem(sys.modules, "yt_dlp", _make_yt_dlp_mock(transfers=False))
        _sync_thread_patch(monkeypatch)
        client.post("/api/download", json={"url": "https://example.com/x", "title": "Rien"})
        entry = client.get("/api/downloads").json()["items"][0]
        assert entry["status"] == "error"
        assert "existait déjà" in entry["error"]

    def test_missing_final_file_is_an_error(self, monkeypatch):
        """Bytes moved but nothing on disk afterwards is still a failure."""
        mock = _make_yt_dlp_mock()
        inst = mock.YoutubeDL.return_value
        real_extract = inst.extract_info.side_effect

        def extract_then_delete(url, download=False):
            info = real_extract(url, download=download)
            Path(info["requested_downloads"][0]["filepath"]).unlink(missing_ok=True)
            return info

        inst.extract_info = MagicMock(side_effect=extract_then_delete)
        monkeypatch.setitem(sys.modules, "yt_dlp", mock)
        _sync_thread_patch(monkeypatch)
        client.post("/api/download", json={"url": "https://example.com/y", "title": "Evapore"})
        entry = client.get("/api/downloads").json()["items"][0]
        assert entry["status"] == "error"
        assert "aucun fichier" in entry["error"]

    def test_stored_name_matches_the_file_on_disk(self, monkeypatch):
        """The history must not claim a .mp4 that yt-dlp never produced."""
        monkeypatch.setitem(sys.modules, "yt_dlp", _make_yt_dlp_mock())
        _sync_thread_patch(monkeypatch)
        client.post("/api/download", json={"url": "https://example.com/z", "title": "Reel"})
        entry = client.get("/api/downloads").json()["items"][0]
        assert entry["status"] == "done"
        assert (MEDIA_ROOT / entry["output_path"]).is_file()
        assert entry["output_name"] == Path(entry["output_path"]).name

    def test_percent_in_title_survives(self, monkeypatch):
        """'%' starts a field reference in a yt-dlp template: it must be escaped."""
        monkeypatch.setitem(sys.modules, "yt_dlp", _make_yt_dlp_mock())
        _sync_thread_patch(monkeypatch)
        client.post(
            "/api/download",
            json={"url": "https://example.com/p", "title": "Best of 50%(off) deal"},
        )
        names = [p.name for p in self._dl_dir().iterdir()]
        assert names == ["Best of 50%(off) deal.mp4"], names


class TestUniqueOutputStem:
    def test_returns_the_stem_when_free(self, tmp_path):
        assert main_mod._unique_output_stem(tmp_path, "Video") == "Video"

    def test_suffixes_until_free(self, tmp_path):
        (tmp_path / "Video.mp4").write_bytes(b"x")
        assert main_mod._unique_output_stem(tmp_path, "Video") == "Video (2)"
        (tmp_path / "Video (2).webm").write_bytes(b"x")
        assert main_mod._unique_output_stem(tmp_path, "Video") == "Video (3)"

    def test_any_extension_counts_as_taken(self, tmp_path):
        (tmp_path / "Video.webm").write_bytes(b"x")
        assert main_mod._unique_output_stem(tmp_path, "Video") == "Video (2)"

    def test_glob_metacharacters_in_stem(self, tmp_path):
        """A '[' in the stem must not be read as a glob pattern — the real
        `[[_downloads` folder is exactly that case."""
        (tmp_path / "[[Video].mp4").write_bytes(b"x")
        assert main_mod._unique_output_stem(tmp_path, "[[Video]") == "[[Video] (2)"
        assert main_mod._unique_output_stem(tmp_path, "[[Other]") == "[[Other]"

    def test_missing_directory_is_not_an_error(self, tmp_path):
        assert main_mod._unique_output_stem(tmp_path / "nope", "Video") == "Video"


# ── Download destination visibility (BL-080) ──────────────────────────────────


class TestDownloadDestination:
    def test_settings_expose_the_resolved_path(self):
        data = client.get("/api/settings").json()
        assert data["download_folder_abs"].endswith("/Downloads")
        assert data["download_folder_exists"] is False  # not created yet

    def test_exists_flag_follows_reality(self):
        (MEDIA_ROOT / "Downloads").mkdir(exist_ok=True)
        assert client.get("/api/settings").json()["download_folder_exists"] is True

    def test_resolved_path_follows_the_setting(self):
        client.post("/api/settings", json={"download_folder": "Ailleurs/Sous-dossier"})
        data = client.get("/api/settings").json()
        assert data["download_folder_abs"].endswith("/Ailleurs/Sous-dossier")
        assert data["download_folder_exists"] is False


# ── Network isolation & timeouts (BL-083) ─────────────────────────────────────


class TestNoRealNetwork:
    def test_the_real_yt_dlp_is_unreachable(self):
        """The session fixture must keep the genuine module out of reach.

        yt-dlp is a real dependency, so it is importable in the test env. A
        download thread outliving its test would otherwise import it and issue a
        real HTTP request with no timeout, hanging the whole suite.
        """
        import yt_dlp

        with pytest.raises(RuntimeError, match="real yt-dlp"):
            yt_dlp.YoutubeDL({})

    def test_late_thread_fails_loudly_instead_of_hanging(self, monkeypatch):
        """Simulate the exact race: the patch is gone when the job runs."""
        _sync_thread_patch(monkeypatch)  # no yt_dlp mock on purpose
        resp = client.post("/api/download", json={"url": "https://example.com/late"})
        assert resp.status_code == 200
        entry = client.get("/api/downloads").json()["items"][0]
        assert entry["status"] == "error"
        assert "yt-dlp" in entry["error"]


class TestDownloadSocketTimeout:
    def test_socket_timeout_is_passed_to_yt_dlp(self, monkeypatch):
        """A silent server must not pin the sequential queue forever."""
        mock = _make_yt_dlp_mock()
        monkeypatch.setitem(sys.modules, "yt_dlp", mock)
        _sync_thread_patch(monkeypatch)
        client.post("/api/download", json={"url": "https://example.com/v", "title": "T"})
        opts = mock.YoutubeDL.call_args[0][0]
        assert opts["socket_timeout"] == main_mod.DOWNLOAD_SOCKET_TIMEOUT
        assert main_mod.DOWNLOAD_SOCKET_TIMEOUT > 0


# ── Retry from history (BL-084) ───────────────────────────────────────────────


class TestRetryDownload:
    def _history(self):
        return client.get("/api/downloads").json()["items"]

    def test_retry_queues_the_same_url(self, monkeypatch):
        monkeypatch.setitem(sys.modules, "yt_dlp", _make_yt_dlp_mock())
        _sync_thread_patch(monkeypatch)
        client.post("/api/download", json={"url": "https://example.com/v", "title": "Sujet"})
        first = self._history()[0]

        resp = client.post(f"/api/downloads/{first['id']}/retry")
        assert resp.status_code == 200
        assert "job_id" in resp.json()

        entries = self._history()
        assert len(entries) == 2, "the retry must leave its own history entry"
        assert entries[0]["url"] == first["url"]
        assert entries[0]["id"] != first["id"]

    def test_retry_preserves_the_referer(self, monkeypatch):
        """The bookmarklet sends a direct CDN URL plus the page as Referer.

        Without carrying it over, a retry is rejected by origin checks — which
        would make the button useless in the very case it exists for.
        """
        mock = _make_yt_dlp_mock()
        monkeypatch.setitem(sys.modules, "yt_dlp", mock)
        _sync_thread_patch(monkeypatch)
        client.post(
            "/api/download",
            json={
                "url": "https://cdn.example.com/stream.mp4",
                "referer": "https://example.com/page",
                "title": "Depuis la page",
            },
        )
        original = self._history()[0]
        assert original["referer"] == "https://example.com/page"

        client.post(f"/api/downloads/{original['id']}/retry")
        retried = self._history()[0]
        assert retried["referer"] == "https://example.com/page"
        assert retried["title"] == "Depuis la page"

    def test_retry_preserves_the_manifest_candidates(self, monkeypatch):
        """A blob player's page goes with its manifests; a retry without them
        would fail on the page again, with no second chance."""
        import backend.main as main_mod

        _sync_thread_patch(monkeypatch)
        seen = []
        monkeypatch.setattr(main_mod, "_run_download", lambda job_id, *a: seen.append(a[-1]))
        manifests = ["https://cdn.example.com/a_240p.m3u8", "https://cdn.example.com/b.mpd"]
        client.post(
            "/api/download",
            json={"url": "https://example.com/page", "candidates": manifests},
        )
        original = self._history()[0]
        client.post(f"/api/downloads/{original['id']}/retry")
        assert seen == [manifests, manifests]

    def test_too_many_candidates_rejected(self):
        resp = client.post(
            "/api/download",
            json={
                "url": "https://example.com/page",
                "candidates": ["https://a.example/x.m3u8"] * 51,
            },
        )
        assert resp.status_code == 422

    def test_retry_of_a_failed_entry(self, monkeypatch):
        """The point of the feature: rescue what was lost."""
        monkeypatch.setitem(sys.modules, "yt_dlp", _make_yt_dlp_mock(transfers=False))
        _sync_thread_patch(monkeypatch)
        client.post("/api/download", json={"url": "https://example.com/ko", "title": "Rate"})
        failed = self._history()[0]
        assert failed["status"] == "error"

        monkeypatch.setitem(sys.modules, "yt_dlp", _make_yt_dlp_mock())
        resp = client.post(f"/api/downloads/{failed['id']}/retry")
        assert resp.status_code == 200
        assert self._history()[0]["status"] == "done"

    def test_retry_of_unknown_entry_is_404(self):
        assert client.post("/api/downloads/nope/retry").status_code == 404

    def test_retry_revalidates_the_url(self, monkeypatch):
        """A history row is not a free pass around the SSRF guard."""
        with main_mod.get_db() as conn:
            conn.execute(
                "INSERT INTO downloads (id, url, status) VALUES (?, ?, ?)",
                ("sneaky", "http://127.0.0.1/admin", "error"),
            )
            conn.commit()
        monkeypatch.setitem(sys.modules, "yt_dlp", _make_yt_dlp_mock())
        assert client.post("/api/downloads/sneaky/retry").status_code == 400


# ── VR 180° detection and per-file mode (BL-121) ──────────────────────────────
class TestVrDetection:
    """The files carry no spherical metadata, so the name is all the server has.

    The aspect-ratio clue lives in the player, where the <video> already knows
    its dimensions — reading it here would mean one ffprobe per entry on every
    folder open.
    """

    @pytest.mark.parametrize(
        "name",
        [
            "wankzvr-omgia-anal-3600p-180_180x180_3dh_LR.mp4",
            "SinsVR_Snowy_Love_7k_8bit_180_180x180_3dh.mp4",
            "MILF_VR_Backdoor_4K_4600x2300_H265_3D_SBS.mp4",
            "Some.Title.XXX.VR180.2700p.mp4",
            "197-casting-3d-5400x2700-60fps-oculusrift_hq_h265.mp4",
            "clip_LR_180.mp4",
        ],
    )
    def test_name_says_vr(self, name):
        assert main_mod.guess_vr_from_name(name) == "sbs180"

    @pytest.mark.parametrize(
        "name",
        [
            "The Matrix (1999) 1080p BluRay x264.mkv",
            # A bare "180" used to trigger this one, and bought nothing: every VR
            # file in the sample was already caught by another pattern.
            "Episode 180 - The Long Goodbye.mkv",
            "concert-1080p-stereo.mp4",
            "180days.mp4",
            "video 1800 seconds.mp4",
            "clr_test.mp4",
        ],
    )
    def test_ordinary_name_is_not_vr(self, name):
        assert main_mod.guess_vr_from_name(name) is None

    def test_hint_exposed_in_file_list(self):
        (MEDIA_ROOT / "trip_180x180_3dh.mp4").write_bytes(b"x")
        (MEDIA_ROOT / "ordinary.mp4").write_bytes(b"x")
        entries = {e["name"]: e for e in client.get("/api/files?path=").json()["entries"]}
        assert entries["trip_180x180_3dh.mp4"]["vr_hint"] == "sbs180"
        assert entries["ordinary.mp4"]["vr_hint"] is None

    def test_hint_exposed_in_search(self):
        (MEDIA_ROOT / "trip_180x180_3dh.mp4").write_bytes(b"x")
        entries = client.get("/api/search?q=trip").json()["entries"]
        assert entries[0]["vr_hint"] == "sbs180"


class TestVrMode:
    def test_mode_is_remembered(self, video_file):
        resp = client.post(f"/api/vr-mode?path={video_file}", json={"mode": "sbs"})
        assert resp.status_code == 200
        entries = {e["name"]: e for e in client.get("/api/files?path=").json()["entries"]}
        assert entries["sample.mp4"]["vr_mode"] == "sbs"

    def test_explicit_off_survives_the_guess(self):
        """Saying "this is not VR" has to stick, or a wrong guess is permanent."""
        (MEDIA_ROOT / "trip_180x180_3dh.mp4").write_bytes(b"x")
        client.post("/api/vr-mode?path=trip_180x180_3dh.mp4", json={"mode": "off"})
        entries = {e["name"]: e for e in client.get("/api/files?path=").json()["entries"]}
        assert entries["trip_180x180_3dh.mp4"]["vr_mode"] == "off"
        assert entries["trip_180x180_3dh.mp4"]["vr_hint"] == "sbs180"

    def test_mode_can_be_changed(self, video_file):
        client.post(f"/api/vr-mode?path={video_file}", json={"mode": "sbs"})
        client.post(f"/api/vr-mode?path={video_file}", json={"mode": "flat"})
        entries = {e["name"]: e for e in client.get("/api/files?path=").json()["entries"]}
        assert entries["sample.mp4"]["vr_mode"] == "flat"

    def test_invalid_mode_rejected(self, video_file):
        resp = client.post(f"/api/vr-mode?path={video_file}", json={"mode": "cube"})
        assert resp.status_code == 400

    def test_unknown_file_is_404(self):
        assert client.post("/api/vr-mode?path=nope.mp4", json={"mode": "flat"}).status_code == 404

    def test_path_traversal_blocked(self):
        resp = client.post("/api/vr-mode?path=../../etc/passwd", json={"mode": "flat"})
        assert resp.status_code in (400, 403, 404)

    def test_mode_does_not_outlive_the_file(self, video_file):
        """Otherwise a new file dropped at the same path inherits a stranger's mode."""
        client.post(f"/api/vr-mode?path={video_file}", json={"mode": "sbs"})
        assert client.request("DELETE", f"/api/files?path={video_file}").status_code == 200
        (MEDIA_ROOT / "sample.mp4").write_bytes(b"new content")
        entries = {e["name"]: e for e in client.get("/api/files?path=").json()["entries"]}
        assert entries["sample.mp4"]["vr_mode"] is None

    def test_mode_follows_a_rename(self, video_file):
        client.post(f"/api/vr-mode?path={video_file}", json={"mode": "sbs"})
        resp = client.post(f"/api/files/rename?path={video_file}", json={"new_name": "renamed.mp4"})
        assert resp.status_code == 200
        entries = {e["name"]: e for e in client.get("/api/files?path=").json()["entries"]}
        assert entries["renamed.mp4"]["vr_mode"] == "sbs"


# ── Per-file convergence (BL-129) ─────────────────────────────────────────────
class TestVrConvergencePerFile:
    def test_written_and_read_back(self, video_file):
        resp = client.post(
            f"/api/vr-mode?path={video_file}", json={"mode": "sbs", "convergence": 1.5}
        )
        assert resp.status_code == 200
        entries = {e["name"]: e for e in client.get("/api/files?path=").json()["entries"]}
        assert entries["sample.mp4"]["vr_convergence"] == 1.5
        assert entries["sample.mp4"]["vr_mode"] == "sbs"

    def test_another_file_does_not_inherit_it(self, video_file):
        """The whole point of per-file: a badly shot file must not contaminate the rest."""
        (MEDIA_ROOT / "other.mp4").write_bytes(bytes(64))
        client.post(f"/api/vr-mode?path={video_file}", json={"mode": "sbs", "convergence": 2.0})
        entries = {e["name"]: e for e in client.get("/api/files?path=").json()["entries"]}
        assert entries["sample.mp4"]["vr_convergence"] == 2.0
        assert entries["other.mp4"]["vr_convergence"] is None

    def test_convergence_alone_does_not_clobber_the_mode(self, video_file):
        """The UPDATE branch must not read the INSERT's NOT NULL fallback.

        `mode` cannot be null, so a convergence-only insert supplies 'flat'. If the
        conflict branch coalesced against that proposed row instead of against the
        parameters, it would quietly rewrite a mode nobody asked to change.
        """
        client.post(f"/api/vr-mode?path={video_file}", json={"mode": "sbs"})
        client.post(f"/api/vr-mode?path={video_file}", json={"convergence": -1.0})
        entries = {e["name"]: e for e in client.get("/api/files?path=").json()["entries"]}
        assert entries["sample.mp4"]["vr_mode"] == "sbs", "the mode was overwritten"
        assert entries["sample.mp4"]["vr_convergence"] == -1.0

    def test_mode_alone_leaves_the_convergence(self, video_file):
        client.post(f"/api/vr-mode?path={video_file}", json={"mode": "sbs", "convergence": 0.5})
        client.post(f"/api/vr-mode?path={video_file}", json={"mode": "flat"})
        entries = {e["name"]: e for e in client.get("/api/files?path=").json()["entries"]}
        assert entries["sample.mp4"]["vr_convergence"] == 0.5
        assert entries["sample.mp4"]["vr_mode"] == "flat"

    def test_convergence_on_a_file_with_no_row_yet(self, video_file):
        """It must create the row, not fail silently — the pad can reach this."""
        resp = client.post(f"/api/vr-mode?path={video_file}", json={"convergence": 1.0})
        assert resp.status_code == 200
        entries = {e["name"]: e for e in client.get("/api/files?path=").json()["entries"]}
        assert entries["sample.mp4"]["vr_convergence"] == 1.0
        assert entries["sample.mp4"]["vr_mode"] == "flat", "'off' would kill VR on a VR file"

    @pytest.mark.parametrize("value", [3.5, -3.5, 90])
    def test_out_of_range_rejected(self, video_file, value):
        resp = client.post(f"/api/vr-mode?path={video_file}", json={"convergence": value})
        assert resp.status_code == 422

    def test_an_empty_body_is_rejected(self, video_file):
        assert client.post(f"/api/vr-mode?path={video_file}", json={}).status_code == 400

    def test_convergence_follows_a_rename(self, video_file):
        client.post(f"/api/vr-mode?path={video_file}", json={"mode": "sbs", "convergence": 1.5})
        client.post(f"/api/files/rename?path={video_file}", json={"new_name": "renamed.mp4"})
        entries = {e["name"]: e for e in client.get("/api/files?path=").json()["entries"]}
        assert entries["renamed.mp4"]["vr_convergence"] == 1.5

    def test_both_fields_follow_a_move(self, video_file, subdir_with_video, monkeypatch):
        """The criterion BL-129 claimed was already covered for the mode. It was not:
        renaming and deleting had tests, moving had none for either field. Both are
        carried by the same row, so one test proves it for both.
        """
        import threading as _threading

        class SyncThread:
            def __init__(self, target, args, daemon=True):
                self._target, self._args = target, args

            def start(self):
                self._target(*self._args)

        monkeypatch.setattr(_threading, "Thread", SyncThread)

        client.post(f"/api/vr-mode?path={video_file}", json={"mode": "sbs", "convergence": 1.5})
        resp = client.post(
            f"/api/files/move?path={video_file}", json={"destination": subdir_with_video}
        )
        assert resp.status_code == 200

        entries = {
            e["name"]: e
            for e in client.get(f"/api/files?path={subdir_with_video}").json()["entries"]
        }
        assert entries["sample.mp4"]["vr_convergence"] == 1.5
        assert entries["sample.mp4"]["vr_mode"] == "sbs"

    def test_convergence_does_not_outlive_the_file(self, video_file):
        client.post(f"/api/vr-mode?path={video_file}", json={"mode": "sbs", "convergence": 1.5})
        client.request("DELETE", f"/api/files?path={video_file}")
        (MEDIA_ROOT / "sample.mp4").write_bytes(b"new content")
        entries = {e["name"]: e for e in client.get("/api/files?path=").json()["entries"]}
        assert entries["sample.mp4"]["vr_convergence"] is None


# ── VR settings (BL-122) ──────────────────────────────────────────────────────
class TestVrSettings:
    def test_defaults(self):
        s = client.get("/api/settings").json()
        assert s["vr_fov"] == "45"
        assert s["vr_widen"] == "0", "off unless asked for: it trades edge depth for width"
        assert s["vr_look_speed"] == "90"
        assert s["vr_convergence"] == "0"
        assert s["vr_sbs_layout"] == "auto"

    def test_written_and_read_back(self):
        resp = client.post(
            "/api/settings",
            json={
                "vr_fov": 75,
                "vr_look_speed": 120,
                "vr_convergence": 1.5,
                "vr_sbs_layout": "full",
            },
        )
        assert resp.status_code == 200
        s = client.get("/api/settings").json()
        assert s["vr_fov"] == "75"
        assert s["vr_look_speed"] == "120"
        assert s["vr_convergence"] == "1.5"
        assert s["vr_sbs_layout"] == "full"

    def test_partial_body_leaves_the_others_alone(self):
        """The contract the whole settings page rests on."""
        client.post("/api/settings", json={"vr_fov": 70, "vr_sbs_layout": "full"})
        client.post("/api/settings", json={"watched_threshold": 80})
        s = client.get("/api/settings").json()
        assert s["vr_fov"] == "70"
        assert s["vr_sbs_layout"] == "full"
        assert s["watched_threshold"] == "80"

    @pytest.mark.parametrize(
        "payload",
        [
            {"vr_fov": 10},
            {"vr_fov": 200},
            {"vr_look_speed": 0},
            {"vr_look_speed": 1000},
            {"vr_convergence": 45},
            {"vr_convergence": -45},
        ],
    )
    def test_out_of_range_rejected(self, payload):
        assert client.post("/api/settings", json=payload).status_code == 422

    def test_unknown_layout_rejected(self):
        """An unknown value would silently make the player compute the wrong aspect."""
        assert client.post("/api/settings", json={"vr_sbs_layout": "sideways"}).status_code == 422
        assert client.get("/api/settings").json()["vr_sbs_layout"] == "auto"

    def test_startup_drops_the_stale_half_row(self):
        """The one-shot migration BL-125 rests on.

        'half' was the old default, and the settings form posts every field at
        once — so saving any unrelated setting wrote it into the table. Left
        there, it would read as a deliberate choice and suppress the guess for
        good. init_db() removes exactly that row, and nothing else.
        """
        import backend.main as _main

        with _main.get_db() as conn:
            _main._write_setting(conn, "vr_sbs_layout", "half")
            _main._write_setting(conn, "vr_fov", "75")
            conn.commit()

        _main.init_db()

        s = client.get("/api/settings").json()
        assert s["vr_sbs_layout"] == "auto"
        assert s["vr_fov"] == "75", "the migration must touch nothing else"

    def test_widen_is_written_and_read_back(self):
        assert client.post("/api/settings", json={"vr_widen": 40}).status_code == 200
        assert client.get("/api/settings").json()["vr_widen"] == "40"

    def test_widen_rejects_what_the_shader_cannot_use(self):
        """Negative would narrow the view instead of widening it, and past 100 the
        edges run off the far side of a 180° source into black."""
        for bad in (-10, 101):
            assert client.post("/api/settings", json={"vr_widen": bad}).status_code == 422
        assert client.get("/api/settings").json()["vr_widen"] == "0"

    def test_startup_drops_a_stored_90_field_of_view(self):
        """The one-shot migration behind the 45° default.

        90° was the shipped default, and the settings form posts every field at
        once, so saving any unrelated setting wrote it into the table. Left
        there it would keep the new default from ever being seen — and on XR
        glasses 90° is not a preference, it is twice the angle they present,
        which makes a 180° file look giant and distant.
        """
        import backend.main as _main

        with _main.get_db() as conn:
            _main._write_setting(conn, "vr_fov", "90")
            _main._write_setting(conn, "vr_look_speed", "120")
            conn.commit()

        _main.init_db()

        s = client.get("/api/settings").json()
        assert s["vr_fov"] == "45"
        assert s["vr_look_speed"] == "120", "the migration must touch nothing else"

    def test_startup_keeps_a_field_of_view_that_is_not_the_old_default(self):
        """Only the old default is swept; anything else was typed on purpose."""
        import backend.main as _main

        with _main.get_db() as conn:
            _main._write_setting(conn, "vr_fov", "60")
            conn.commit()

        _main.init_db()

        assert client.get("/api/settings").json()["vr_fov"] == "60"

    def test_a_90_chosen_after_the_migration_survives_a_restart(self):
        """What the marker is for. Without it, init_db() runs on every start and
        would eat a deliberate 90 each time — and 90 has to stay reachable, since
        the setting exists precisely to be matched to whatever display is in use.
        """
        import backend.main as _main

        _main.init_db()  # marker laid down
        assert client.post("/api/settings", json={"vr_fov": 90}).status_code == 200

        _main.init_db()  # a later restart

        assert client.get("/api/settings").json()["vr_fov"] == "90"

    def test_the_field_of_view_marker_is_a_declared_setting(self):
        """Same rule as the BL-125 marker: it leaves through GET /api/settings,
        so it has to be declared rather than appear out of nowhere."""
        assert client.get("/api/settings").json()["vr_fov_default_45_done"] in ("0", "1")

    def test_the_migration_marker_is_a_declared_setting(self):
        """It leaves GET /api/settings, so it has to be declared and not leak.

        BL-123 made the secret exclusion explicit so that the next secret stored
        here would be a decision and not an oversight; the same holds the other
        way for a key that ships to the frontend.
        """
        assert client.get("/api/settings").json()["vr_sbs_layout_reset_done"] in ("0", "1")

    def test_startup_keeps_an_explicit_full(self):
        """Only 'half' was ever written by accident; 'full' is always a choice."""
        import backend.main as _main

        with _main.get_db() as conn:
            _main._write_setting(conn, "vr_sbs_layout", "full")
            conn.commit()

        _main.init_db()

        assert client.get("/api/settings").json()["vr_sbs_layout"] == "full"

    def test_explicit_layouts_are_all_accepted(self):
        """'auto' joins the enum (BL-125) without unseating the two explicit ones."""
        for value in ("auto", "half", "full"):
            assert client.post("/api/settings", json={"vr_sbs_layout": value}).status_code == 200
            assert client.get("/api/settings").json()["vr_sbs_layout"] == value

    def test_an_explicit_half_survives_a_restart(self):
        """The migration is a one-shot, and this is what makes it one.

        init_db() runs on every start. Without a marker the DELETE would fire
        again each time and eat a deliberate 'half' at every restart — the very
        choice the setting exists to allow. So: migrate, then choose 'half', then
        restart, and it must still be there.
        """
        import backend.main as _main

        with _main.get_db() as conn:
            _main._write_setting(conn, "vr_sbs_layout", "half")
            conn.commit()
        _main.init_db()
        assert client.get("/api/settings").json()["vr_sbs_layout"] == "auto"

        assert client.post("/api/settings", json={"vr_sbs_layout": "half"}).status_code == 200
        _main.init_db()
        assert client.get("/api/settings").json()["vr_sbs_layout"] == "half"

    def test_a_rejected_layout_writes_nothing_at_all(self):
        """The enum is checked mid-write, so the rest of the body must not land."""
        before = client.get("/api/settings").json()["watched_threshold"]
        resp = client.post(
            "/api/settings",
            json={"watched_threshold": 81, "vr_sbs_layout": "sideways"},
        )
        assert resp.status_code == 422
        after = client.get("/api/settings").json()
        assert after["watched_threshold"] == before
        assert after["vr_sbs_layout"] == "auto"


# ── Bookmarklet download token (BL-124) ───────────────────────────────────────


class TestDownloadToken:
    """The bookmarklet posts from a third-party page, so it can offer neither the
    Basic credentials nor the session cookie. It carries a narrow token instead.
    """

    @staticmethod
    def _enable_auth(monkeypatch):
        import backend.main as m

        monkeypatch.setattr(m, "HOARD_AUTH_USER", "alice")
        monkeypatch.setattr(m, "HOARD_AUTH_PASS", "secret")
        monkeypatch.setattr(m, "_AUTH_ENABLED", True)
        return m

    @staticmethod
    def _basic_header():
        import base64

        return {"Authorization": "Basic " + base64.b64encode(b"alice:secret").decode()}

    def test_token_is_minted_once_and_is_stable(self):
        first = main_mod._get_or_create_download_token()
        assert len(first) >= 32
        assert main_mod._get_or_create_download_token() == first

    def test_regenerating_invalidates_the_previous_token(self, monkeypatch):
        m = self._enable_auth(monkeypatch)
        old = m._get_or_create_download_token()
        new = m._regenerate_download_token()
        assert new != old
        assert m._check_download_token(old) is False
        assert m._check_download_token(new) is True

    def test_download_rejects_a_missing_or_wrong_token(self, monkeypatch):
        m = self._enable_auth(monkeypatch)
        m._get_or_create_download_token()
        body = {"url": "https://example.invalid/v.mp4"}
        assert client.post("/api/download", json=body).status_code == 401
        assert client.post("/api/download", json={**body, "token": "nope"}).status_code == 401

    def test_download_accepts_the_token(self, monkeypatch):
        m = self._enable_auth(monkeypatch)
        monkeypatch.setattr(m, "_queue_download", lambda *a, **k: "job-1")
        token = m._get_or_create_download_token()
        resp = client.post(
            "/api/download", json={"url": "https://example.invalid/v.mp4", "token": token}
        )
        assert resp.status_code == 200
        assert resp.json() == {"job_id": "job-1"}

    def test_the_hoard_ui_still_works_without_a_token(self, monkeypatch):
        """Same-origin callers authenticate the usual way; the token is only for
        the bookmarklet, and must not become mandatory for everyone."""
        m = self._enable_auth(monkeypatch)
        monkeypatch.setattr(m, "_queue_download", lambda *a, **k: "job-2")
        resp = client.post(
            "/api/download",
            json={"url": "https://example.invalid/v.mp4"},
            headers=self._basic_header(),
        )
        assert resp.status_code == 200

    def test_token_opens_nothing_but_the_two_download_routes(self, monkeypatch):
        """It travels in a bookmark clicked on arbitrary sites. It must not be
        able to list, move or delete anything."""
        m = self._enable_auth(monkeypatch)
        token = m._get_or_create_download_token()
        payload = {"token": token}
        assert client.get(f"/api/files?token={token}").status_code == 401
        assert client.get(f"/api/jobs?token={token}").status_code == 401
        assert client.get(f"/api/settings?token={token}").status_code == 401
        assert client.post("/api/files/move", json=payload).status_code == 401
        assert client.request("DELETE", "/api/files", json=payload).status_code == 401

    def test_preflight_reaches_the_cors_layer(self, monkeypatch):
        """The blanket middleware sits OUTSIDE CORSMiddleware, so it used to answer
        the preflight itself with a bare 401 carrying no CORS headers. The browser
        discarded that response and the bookmarklet only ever saw an opaque
        "Failed to fetch" — which it reported as a CSP problem.
        """
        self._enable_auth(monkeypatch)
        resp = client.options(
            "/api/download",
            headers={
                "Origin": "https://some-video-site.example",
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "content-type",
            },
        )
        assert resp.status_code == 200
        assert resp.headers["access-control-allow-origin"] == "*"

    def test_rejection_is_readable_by_the_caller(self, monkeypatch):
        """A 401 that carries no CORS headers is invisible to a cross-origin
        caller. This one comes from the route, inside CORSMiddleware, so the
        bookmarklet can actually display it."""
        m = self._enable_auth(monkeypatch)
        m._get_or_create_download_token()
        resp = client.post(
            "/api/download",
            json={"url": "https://example.invalid/v.mp4", "token": "wrong"},
            headers={"Origin": "https://some-video-site.example"},
        )
        assert resp.status_code == 401
        assert resp.headers.get("access-control-allow-origin") == "*"
        assert resp.json()["detail"]

    def test_status_route_needs_the_token_and_returns_one_job(self, monkeypatch):
        m = self._enable_auth(monkeypatch)
        token = m._get_or_create_download_token()
        monkeypatch.setitem(
            m._jobs,
            "job-3",
            {"id": "job-3", "status": "running", "progress": 42, "error": None, "url": "secret"},
        )
        assert client.post("/api/download/status", json={"job_id": "job-3"}).status_code == 401
        resp = client.post("/api/download/status", json={"job_id": "job-3", "token": token})
        assert resp.status_code == 200
        assert resp.json() == {"status": "running", "progress": 42, "error": None}

    def test_status_route_hides_every_other_job(self, monkeypatch):
        """It answers about one job id, never the whole queue: the full list would
        hand any site the bookmark is clicked on every download's source URL."""
        m = self._enable_auth(monkeypatch)
        token = m._get_or_create_download_token()
        resp = client.post("/api/download/status", json={"job_id": "no-such-job", "token": token})
        assert resp.status_code == 404

    def test_settings_expose_the_token_but_never_the_pin_hash(self, monkeypatch):
        """The token is meant to be displayed so the bookmarklet can embed it; the
        PIN hash is not. `settings` is a generic key/value table returned wholesale,
        so the exclusion list is what keeps a secret parked there from shipping."""
        resp = client.get("/api/settings")
        assert resp.status_code == 200
        data = resp.json()
        assert data["download_token"] == main_mod._get_or_create_download_token()
        assert "pin_hash" not in data


# ── Signed session cookie and login screen (BL-123) ───────────────────────────


class TestSessionCookie:
    @staticmethod
    def _enable_auth(monkeypatch):
        import backend.main as m

        monkeypatch.setattr(m, "HOARD_AUTH_USER", "alice")
        monkeypatch.setattr(m, "HOARD_AUTH_PASS", "secret")
        monkeypatch.setattr(m, "_AUTH_ENABLED", True)
        return m

    def test_login_sets_the_cookie_and_the_session_works(self, monkeypatch):
        m = self._enable_auth(monkeypatch)
        # Secure off for the round trip: TestClient speaks plain http://testserver
        # and would rightly refuse to send a Secure cookie back over it. Real
        # browsers make an exception for localhost, httpx does not.
        monkeypatch.setattr(m, "HOARD_COOKIE_SECURE", False)
        with TestClient(app) as c:
            resp = c.post("/api/login", json={"user": "alice", "password": "secret"})
            assert resp.status_code == 200
            assert m.SESSION_COOKIE in resp.cookies
            # The cookie alone now opens the API — no Authorization header anywhere.
            assert c.get("/api/settings").status_code == 200

    def test_wrong_credentials_set_no_cookie(self, monkeypatch):
        m = self._enable_auth(monkeypatch)
        with TestClient(app) as c:
            resp = c.post("/api/login", json={"user": "alice", "password": "wrong"})
            assert resp.status_code == 401
            assert m.SESSION_COOKIE not in resp.cookies
            assert c.get("/api/settings").status_code == 401

    def test_cookie_attributes(self, monkeypatch):
        """SameSite is what stops a third-party page from driving DELETE /api/files
        with the visitor's session — Basic could not be used that way, a cookie
        could. HttpOnly keeps it away from any script on the page."""
        m = self._enable_auth(monkeypatch)
        monkeypatch.setattr(m, "HOARD_COOKIE_SECURE", True)
        with TestClient(app) as c:
            resp = c.post("/api/login", json={"user": "alice", "password": "secret"})
        raw = resp.headers["set-cookie"].lower()
        assert "httponly" in raw
        assert "samesite=lax" in raw
        assert "secure" in raw
        assert "path=/" in raw
        assert f"max-age={m.SESSION_MAX_AGE}" in raw

    def test_secure_flag_follows_the_setting(self, monkeypatch):
        """The backend is spoken to in plain HTTP behind the Synology reverse proxy,
        so it cannot detect HTTPS — hence a setting rather than introspection."""
        m = self._enable_auth(monkeypatch)
        monkeypatch.setattr(m, "HOARD_COOKIE_SECURE", False)
        with TestClient(app) as c:
            resp = c.post("/api/login", json={"user": "alice", "password": "secret"})
        assert "secure" not in resp.headers["set-cookie"].lower()

    def test_a_forged_signature_is_rejected(self, monkeypatch):
        m = self._enable_auth(monkeypatch)
        good = m._make_session_cookie("alice")
        payload, _, signature = good.partition(".")
        # Same signature, different payload: the classic forgery attempt.
        other_payload = m._make_session_cookie("intruder").partition(".")[0]
        assert m._read_session_cookie(f"{other_payload}.{signature}") is None
        assert m._read_session_cookie(f"{payload}.AAAAAAAA") is None
        assert m._read_session_cookie("garbage") is None
        assert m._read_session_cookie(None) is None
        with TestClient(app) as c:
            c.cookies.set(m.SESSION_COOKIE, f"{other_payload}.{signature}")
            assert c.get("/api/settings").status_code == 401

    def test_an_expired_cookie_is_rejected(self, monkeypatch):
        m = self._enable_auth(monkeypatch)
        expired = m._make_session_cookie("alice", expires_at=int(time.time()) - 1)
        assert m._read_session_cookie(expired) is None
        with TestClient(app) as c:
            c.cookies.set(m.SESSION_COOKIE, expired)
            assert c.get("/api/settings").status_code == 401

    def test_changing_the_secret_key_revokes_every_session(self, monkeypatch):
        """This is the revocation mechanism: there is no session table to clear."""
        m = self._enable_auth(monkeypatch)
        monkeypatch.setattr(m, "HOARD_SECRET_KEY", "first-key")
        cookie = m._make_session_cookie("alice")
        assert m._read_session_cookie(cookie) is not None
        monkeypatch.setattr(m, "HOARD_SECRET_KEY", "second-key")
        assert m._read_session_cookie(cookie) is None

    def test_sliding_renewal_past_the_halfway_mark(self, monkeypatch):
        """Without it, 30 days would mean 30 days after the FIRST login, which
        brings back the very retyping this ticket removes."""
        m = self._enable_auth(monkeypatch)
        fresh = m._make_session_cookie("alice")
        half_spent = m._make_session_cookie(
            "alice", expires_at=int(time.time()) + m.SESSION_MAX_AGE // 4
        )
        with TestClient(app) as c:
            c.cookies.set(m.SESSION_COOKIE, fresh)
            assert "set-cookie" not in c.get("/api/settings").headers
        with TestClient(app) as c:
            c.cookies.set(m.SESSION_COOKIE, half_spent)
            assert m.SESSION_COOKIE in c.get("/api/settings").headers.get("set-cookie", "")

    def test_logout_clears_the_cookie(self, monkeypatch):
        m = self._enable_auth(monkeypatch)
        monkeypatch.setattr(m, "HOARD_COOKIE_SECURE", False)  # see the test above
        with TestClient(app) as c:
            c.post("/api/login", json={"user": "alice", "password": "secret"})
            assert c.get("/api/settings").status_code == 200
            c.post("/api/logout")
            assert c.get("/api/settings").status_code == 401

    def test_no_challenge_for_a_browser_but_one_for_curl(self, monkeypatch):
        """While WWW-Authenticate is sent, the browser opens its own credentials
        dialog and the in-app login screen never gets a chance to appear.

        This test only ever covered a navigation (`Accept: text/html`) and curl,
        which is why it passed while a browser *fetch* — `Accept: */*`, and so
        indistinguishable from curl here — kept getting the challenge. See
        test_no_challenge_on_a_browser_fetch. The claim this docstring used to
        carry, that curl needs the challenge, is also false: Basic credentials are
        sent preemptively (see test_curl_authenticates_without_ever_being_challenged).
        """
        self._enable_auth(monkeypatch)
        browser = client.get("/api/settings", headers={"Accept": "text/html"})
        assert browser.status_code == 401
        assert "www-authenticate" not in browser.headers
        # No Sec-Fetch-*, no Mozilla, no text/html: nothing says "browser".
        curl = client.get("/api/settings", headers={"Accept": "*/*", "User-Agent": "curl/8.21.0"})
        assert curl.status_code == 401
        assert curl.headers["www-authenticate"].startswith("Basic")

    def test_basic_auth_still_works(self, monkeypatch):
        """Dropping Basic would break curl, a future native client and any external
        reader. The two coexist."""
        import base64

        self._enable_auth(monkeypatch)
        header = {"Authorization": "Basic " + base64.b64encode(b"alice:secret").decode()}
        assert client.get("/api/settings", headers=header).status_code == 200

    def test_the_shell_is_served_without_credentials(self, monkeypatch):
        """Withholding WWW-Authenticate removes the native dialog, so if the page
        were also behind the guard an unauthenticated browser would get a blank 401
        with no way in at all. Only the shell is exempt — every /api/* route stays
        guarded, so no file, setting or listing is reachable."""
        self._enable_auth(monkeypatch)
        assert client.get("/").status_code == 200
        assert client.get("/service-worker.js").status_code == 200
        assert client.get("/manifest.webmanifest").status_code == 200
        # The manifest points at /favicon.svg, so leaving it out left the login
        # screen without an icon and broke installing Hoard as an app.
        assert client.get("/favicon.svg").status_code == 200
        assert client.get("/api/files").status_code == 401
        assert client.get("/api/settings").status_code == 401

    def test_the_shell_exemption_is_an_exact_match(self, monkeypatch):
        """Same rule as /healthz: a prefix test would let anything starting with
        one of these paths past the guard."""
        self._enable_auth(monkeypatch)
        for path in ("/index.htmlx", "/favicon.svg.bak", "/service-worker.js.map"):
            assert client.get(path).status_code == 401, path

    def test_the_session_secret_never_leaves_the_server(self, monkeypatch):
        """`settings` is returned wholesale by GET /api/settings, so a secret parked
        there ships to the frontend unless it is excluded."""
        import backend.main as m

        monkeypatch.setattr(m, "HOARD_SECRET_KEY", "")
        m._session_secret()  # force it into the settings table
        data = client.get("/api/settings").json()
        assert m.SESSION_SECRET_SETTING not in data
        assert "pin_hash" not in data

    def test_login_route_is_reachable_without_credentials(self, monkeypatch):
        """It is the way in; guarding it would be a locked door with its key inside."""
        self._enable_auth(monkeypatch)
        assert client.post("/api/login", json={"user": "x", "password": "y"}).status_code == 401

    def test_the_cookie_authenticated_ui_can_still_download(self, monkeypatch):
        """Found by review, not by the suite: the guard accepted Basic and the
        token but not the session cookie, so once BL-123 landed, a user logged in
        through the login screen got a 401 when starting a download from Hoard
        itself. The existing test used Basic, which is not how a browser is
        authenticated any more.

        Accepting the cookie here is safe against CSRF: it is SameSite=Lax, so a
        third-party page's POST carries no cookie at all.
        """
        m = self._enable_auth(monkeypatch)
        monkeypatch.setattr(m, "HOARD_COOKIE_SECURE", False)
        monkeypatch.setattr(m, "_queue_download", lambda *a, **k: "job-ui")
        monkeypatch.setitem(
            m._jobs, "job-ui", {"id": "job-ui", "status": "running", "progress": 7, "error": None}
        )
        with TestClient(app) as c:
            c.post("/api/login", json={"user": "alice", "password": "secret"})
            started = c.post("/api/download", json={"url": "https://example.invalid/v.mp4"})
            assert started.status_code == 200
            status = c.post("/api/download/status", json={"job_id": "job-ui"})
            assert status.status_code == 200

    def test_changing_the_credentials_revokes_every_session(self, monkeypatch):
        """Found by review. The signature used to depend on the secret alone, so
        changing the password — the reflex move after a suspected leak — revoked
        nothing: a stolen cookie stayed valid for its full 30 days, and only
        rotating HOARD_SECRET_KEY would have helped, which nobody would think to
        do. The credentials are now part of the HMAC key.
        """
        m = self._enable_auth(monkeypatch)
        monkeypatch.setattr(m, "HOARD_SECRET_KEY", "fixed-key")
        stolen = m._make_session_cookie("alice")
        assert m._read_session_cookie(stolen) is not None

        monkeypatch.setattr(m, "HOARD_AUTH_PASS", "a-brand-new-password")
        assert m._read_session_cookie(stolen) is None

        monkeypatch.setattr(m, "HOARD_AUTH_PASS", "secret")  # back to the original
        assert m._read_session_cookie(stolen) is not None

        monkeypatch.setattr(m, "HOARD_AUTH_USER", "bob")
        assert m._read_session_cookie(stolen) is None

    def test_the_secret_is_read_once_not_on_every_request(self, monkeypatch):
        """Verifying a cookie signs a payload, which needs the key, and that runs
        on every authenticated request — while get_db() opens a fresh SQLite
        connection each time. Measured before caching: 4.97 ms against 4.05 ms on
        GET /api/files, 23% slower, to re-read a value that cannot change while
        the process runs.
        """
        import backend.main as m

        monkeypatch.setattr(m, "HOARD_SECRET_KEY", "")
        monkeypatch.setattr(m, "_session_secret_cached", None)
        m._session_secret()  # first call populates the cache

        calls = []
        real_get_db = m.get_db
        monkeypatch.setattr(m, "get_db", lambda: calls.append(1) or real_get_db())
        for _ in range(20):
            m._session_secret()
        assert calls == [], "the session secret hit the database again"

    def test_no_challenge_on_a_browser_fetch(self, monkeypatch):
        """The case the original test missed, and the one that mattered.

        A page's first act is fetch('/api/settings'), which sends `Accept: */*` —
        indistinguishable from curl by that header alone, so it got the challenge
        and Firefox popped its native credentials dialog on a fetch. Chrome
        suppresses that dialog for fetch/XHR, which is why checking only Chrome
        missed it. Reported from production on 2026-09-21.
        """
        self._enable_auth(monkeypatch)
        # Headers measured from a real browser fetch, not invented.
        resp = client.get(
            "/api/settings",
            headers={
                "Accept": "*/*",
                "Sec-Fetch-Mode": "cors",
                "Sec-Fetch-Dest": "empty",
                "Sec-Fetch-Site": "same-origin",
            },
        )
        assert resp.status_code == 401
        assert "www-authenticate" not in resp.headers

    def test_no_challenge_for_any_browser_signal(self, monkeypatch):
        """Three signals, any one of which is enough. Sec-Fetch-* is the reliable
        one; the others cover a browser old enough not to send it."""
        self._enable_auth(monkeypatch)
        browsery = [
            {"Accept": "*/*", "Sec-Fetch-Mode": "cors"},  # modern fetch
            {"Accept": "text/html,application/xhtml+xml", "Sec-Fetch-Mode": "navigate"},
            {"Accept": "text/html"},  # old browser, navigation
            {"Accept": "*/*", "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) Gecko/20100101"},
        ]
        for headers in browsery:
            resp = client.get("/api/settings", headers=headers)
            assert resp.status_code == 401, headers
            assert "www-authenticate" not in resp.headers, headers

    def test_a_non_browser_still_gets_the_challenge(self, monkeypatch):
        """curl does not need it — it sends Authorization on the first request,
        which is Basic behaviour, not Digest. Kept anyway: it costs nothing and
        leaves a client that does wait for a challenge able to authenticate."""
        self._enable_auth(monkeypatch)
        resp = client.get("/api/settings", headers={"Accept": "*/*", "User-Agent": "curl/8.21.0"})
        assert resp.status_code == 401
        assert resp.headers["www-authenticate"].startswith("Basic")

    def test_curl_authenticates_without_ever_being_challenged(self, monkeypatch):
        """The measurement that invalidated the original justification: Basic
        credentials are sent preemptively, so the challenge is not what makes
        curl work."""
        import base64

        self._enable_auth(monkeypatch)
        resp = client.get(
            "/api/settings",
            headers={
                "Authorization": "Basic " + base64.b64encode(b"alice:secret").decode(),
                "User-Agent": "curl/8.21.0",
            },
        )
        assert resp.status_code == 200


# ── Hardening: cross-origin access, JS injection, SSRF, concat list, transcode ──


class TestCrossOriginAccess:
    """Only the bookmarklet routes answer cross-origin callers. Everything else is
    same-origin: with a wildcard on every route, any page the user visits could
    read and drive the API whenever authentication is off."""

    EVIL = "https://evil.example"

    def test_api_response_is_not_readable_from_another_origin(self):
        resp = client.get("/api/settings", headers={"Origin": self.EVIL})
        assert resp.status_code == 200
        assert "access-control-allow-origin" not in resp.headers

    def test_preflight_to_the_api_is_not_granted(self):
        resp = client.options(
            "/api/settings",
            headers={
                "Origin": self.EVIL,
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "content-type",
            },
        )
        assert "access-control-allow-origin" not in resp.headers

    def test_bookmarklet_routes_still_answer_any_origin(self):
        for path in main_mod.DOWNLOAD_TOKEN_PATHS:
            resp = client.options(
                path,
                headers={
                    "Origin": "https://some-video-site.example",
                    "Access-Control-Request-Method": "POST",
                    "Access-Control-Request-Headers": "content-type",
                },
            )
            assert resp.status_code == 200, path
            assert resp.headers["access-control-allow-origin"] == "*", path


class TestCrossSiteWrites:
    """Withholding CORS stops reading, not sending: a POST with no body needs no
    preflight. Without auth, Sec-Fetch-Site is what tells the UI from another site."""

    def test_cross_site_post_is_refused(self):
        resp = client.post("/api/restart", headers={"Sec-Fetch-Site": "cross-site"})
        assert resp.status_code == 403

    def test_same_site_but_other_origin_is_refused(self):
        resp = client.post(
            "/api/files/mkdir?path=", json={"name": "x"}, headers={"Sec-Fetch-Site": "same-site"}
        )
        assert resp.status_code == 403
        assert not (MEDIA_ROOT / "x").exists()

    def test_the_ui_itself_is_let_through(self):
        resp = client.post(
            "/api/files/mkdir?path=", json={"name": "x"}, headers={"Sec-Fetch-Site": "same-origin"}
        )
        assert resp.status_code == 200

    def test_cross_site_read_is_not_this_guard_s_business(self):
        resp = client.get("/api/settings", headers={"Sec-Fetch-Site": "cross-site"})
        assert resp.status_code == 200

    def test_bookmarklet_routes_stay_reachable_cross_site(self, monkeypatch):
        monkeypatch.setitem(sys.modules, "yt_dlp", _make_yt_dlp_mock())
        resp = client.post(
            "/api/download",
            json={"url": "https://example.com/video"},
            headers={"Sec-Fetch-Site": "cross-site", "Origin": "https://some-video-site.example"},
        )
        assert resp.status_code == 200


class TestInlineHandlerEscaping:
    """A file name lands in onclick="fn(...)". The browser decodes the attribute's
    entities before the JS parser sees it, so HTML escaping ('&#39;') protects
    nothing there: only jsStr() — JSON, then the attribute escapes — does."""

    def _shell(self):
        return client.get("/").text

    def test_no_inline_handler_quotes_an_interpolated_value_itself(self):
        import re

        for m in re.finditer(r'\bon[a-z]+="([^"]*)"', self._shell()):
            handler = m.group(1)
            assert "'${" not in handler, f"use jsStr(), not a quoted esc(): {handler}"

    def test_js_str_escapes_ampersand_before_quotes(self):
        """Without '&' → '&amp;' first, a name containing the text '&quot;' comes
        out of the attribute as a real quote and closes the string."""
        import re

        body = re.search(r"function jsStr\(val\) \{(.*?)\n\}", self._shell(), re.S).group(1)
        assert body.index("/&/g") < body.index('/"/g')


class TestDownloadUrlGuard:
    def _resolve_to(self, monkeypatch, *addresses):
        monkeypatch.setattr(main_mod, "_resolve_host", lambda host: list(addresses))

    def test_public_host_passes(self):
        main_mod._check_public_url("https://example.com/video")

    def test_host_name_pointing_at_the_lan_is_rejected(self, monkeypatch):
        self._resolve_to(monkeypatch, "192.168.1.20")
        with pytest.raises(ValueError):
            main_mod._check_public_url("https://interne.example.com/x")
        resp = client.post("/api/download", json={"url": "https://interne.example.com/x"})
        assert resp.status_code == 400

    def test_one_local_address_among_several_is_enough_to_reject(self, monkeypatch):
        self._resolve_to(monkeypatch, "1.1.1.1", "10.0.0.5")
        with pytest.raises(ValueError):
            main_mod._check_public_url("https://mixed.example.com/x")

    def test_unresolvable_host_is_rejected(self, monkeypatch):
        def _fail(host):
            raise OSError("no such host")

        monkeypatch.setattr(main_mod, "_resolve_host", _fail)
        with pytest.raises(ValueError):
            main_mod._check_public_url("https://nowhere.invalid/x")

    @pytest.mark.parametrize(
        "url",
        [
            "http://0.0.0.0:5000/",  # reaches the host itself on Linux
            "http://[::ffff:192.168.1.1]/",  # IPv4-mapped IPv6
            "http://100.64.1.1/",  # carrier-grade NAT
            "http://[::1]/",
            "http://nas.localhost/",
        ],
    )
    def test_local_literal_addresses_are_rejected(self, url):
        with pytest.raises(ValueError):
            main_mod._check_public_url(url)

    def test_redirect_to_the_lan_is_refused(self):
        import urllib.error
        import urllib.request

        handler = main_mod._PublicOnlyRedirectHandler()
        req = urllib.request.Request("https://example.com/page")
        with pytest.raises(urllib.error.URLError):
            handler.redirect_request(req, None, 302, "Found", {}, "http://192.168.1.1:5000/")

    def test_sniff_does_not_fetch_a_local_page(self, monkeypatch):
        # Recorded rather than raised: _sniff_video_source swallows every exception.
        fetched = []
        monkeypatch.setattr(main_mod, "_open_public_url", lambda req, timeout: fetched.append(req))
        assert main_mod._sniff_video_source("http://192.168.1.1/page", None) is None
        assert fetched == []

    def test_sniffed_url_pointing_at_the_lan_is_not_downloaded(self, monkeypatch):
        """The sniffed URL comes from the remote page: it goes through the same
        check as the URL the user queued, and the job fails instead of fetching it."""
        mock_yt_dlp = _make_yt_dlp_mock()
        extracted = []

        def _extract(url, download):
            extracted.append(url)
            raise mock_yt_dlp.utils.DownloadError(f"ERROR: Unsupported URL: {url}")

        mock_yt_dlp.YoutubeDL.return_value.extract_info = MagicMock(side_effect=_extract)
        monkeypatch.setitem(sys.modules, "yt_dlp", mock_yt_dlp)
        monkeypatch.setattr(
            main_mod, "_sniff_video_source", lambda url, cookies: "http://192.168.1.1:5000/webapi"
        )
        _sync_thread_patch(monkeypatch)
        resp = client.post("/api/download", json={"url": "https://example.com/page"})
        job = {j["id"]: j for j in client.get("/api/jobs").json()}[resp.json()["job_id"]]
        assert job["status"] == "error"
        assert "Local network" in job["error"]
        assert extracted == ["https://example.com/page"]


class TestControlCharactersInNames:
    @pytest.mark.parametrize("name", ["a\nb.mp4", "a\rb.mp4", "a\tb.mp4", "a\x7fb.mp4"])
    def test_rename_refuses_control_characters(self, video_file, name):
        resp = client.post(f"/api/files/rename?path={video_file}", json={"new_name": name})
        assert resp.status_code == 400
        assert (MEDIA_ROOT / video_file).exists()

    def test_mkdir_refuses_a_line_break(self):
        resp = client.post("/api/files/mkdir?path=", json={"name": "a\nb"})
        assert resp.status_code == 400


class TestMergedExportList:
    """The concat list is line-based and read with -safe 0: a line break in the
    source path would add a `file` directive of the file name's own choosing."""

    SEGMENTS = [{"seg_in": 0.0, "seg_out": 5.0}, {"seg_in": 10.0, "seg_out": 15.0}]

    def _job(self):
        import uuid

        job_id = str(uuid.uuid4())
        main_mod._jobs[job_id] = {"id": job_id, "status": "pending", "error": None}
        return job_id

    def test_line_break_in_source_fails_the_job_without_running_ffmpeg(self, monkeypatch):
        def _never(*a, **k):
            raise AssertionError("ffmpeg was started")

        monkeypatch.setattr(main_mod.subprocess, "Popen", _never)
        job_id = self._job()
        source = MEDIA_ROOT / "film\nfile '/etc/passwd'\n#.mp4"  # never created
        main_mod._run_export_segments(job_id, source, self.SEGMENTS, "merged", MEDIA_ROOT, True)
        assert main_mod._jobs[job_id]["status"] == "error"
        assert "line break" in main_mod._jobs[job_id]["error"]

    def test_apostrophe_is_escaped_the_concat_way(self, monkeypatch):
        written = {}

        class _Proc:
            returncode = 0
            stderr = iter(())

            def __init__(self, cmd, **kwargs):
                written["list"] = Path(cmd[cmd.index("-i") + 1]).read_text(encoding="utf-8")

            def wait(self):
                return 0

        monkeypatch.setattr(main_mod.subprocess, "Popen", _Proc)
        source = MEDIA_ROOT / "it's.mp4"
        source.write_bytes(b"\x00" * 16)
        job_id = self._job()
        main_mod._run_export_segments(job_id, source, self.SEGMENTS, "merged", MEDIA_ROOT, True)
        expected = "file '" + str(source).replace("'", "'\\''") + "'"
        assert written["list"].splitlines().count(expected) == 2
        assert main_mod._jobs[job_id]["status"] == "done"


class TestTranscodeConcurrency:
    """Each transcode is a libx264 encode lasting as long as playback: capped like
    thumbnails, so a few devices cannot saturate a low-power NAS."""

    class _Proc:
        def __init__(self, cmd, **kwargs):
            import io

            self.stdout = io.BytesIO(b"x" * 1000)
            self.terminated = False

        def terminate(self):
            self.terminated = True

        def wait(self, timeout=None):
            return 0

        def kill(self):
            pass

    @staticmethod
    def _free_slots():
        n = 0
        while main_mod._transcode_slots.acquire(blocking=False):
            n += 1
        for _ in range(n):
            main_mod._transcode_slots.release()
        return n

    @pytest.fixture(autouse=True)
    def _fake_ffmpeg(self, monkeypatch):
        monkeypatch.setattr(main_mod, "FFMPEG_BIN", "ffmpeg")
        monkeypatch.setattr(main_mod.subprocess, "Popen", self._Proc)
        # Fresh slots per test: one that fails mid-way must not leave the next at 503.
        monkeypatch.setattr(
            main_mod,
            "_transcode_slots",
            threading.BoundedSemaphore(main_mod.TRANSCODE_MAX_CONCURRENCY),
        )

    def test_busy_server_answers_503(self, video_file):
        cap = main_mod.TRANSCODE_MAX_CONCURRENCY
        for _ in range(cap):
            assert main_mod._transcode_slots.acquire(blocking=False)
        try:
            resp = client.get(f"/api/transcode?path={video_file}")
            assert resp.status_code == 503
        finally:
            for _ in range(cap):
                main_mod._transcode_slots.release()

    def test_slot_is_released_once_the_stream_ends(self, video_file):
        resp = client.get(f"/api/transcode?path={video_file}")
        assert resp.status_code == 200
        assert resp.content == b"x" * 1000
        assert self._free_slots() == main_mod.TRANSCODE_MAX_CONCURRENCY

    def test_slot_is_released_when_the_stream_never_starts(self, video_file):
        """A client gone before the first chunk leaves the generator unstarted, and
        an unstarted generator never runs its finally."""
        import gc

        resp = main_mod.transcode_video(video_file, audio_only=False)
        assert self._free_slots() == main_mod.TRANSCODE_MAX_CONCURRENCY - 1
        del resp
        gc.collect()
        assert self._free_slots() == main_mod.TRANSCODE_MAX_CONCURRENCY

    def test_ffmpeg_is_stopped_explicitly(self, video_file, monkeypatch):
        procs = []

        def _spawn(cmd, **kwargs):
            procs.append(self._Proc(cmd))
            return procs[-1]

        monkeypatch.setattr(main_mod.subprocess, "Popen", _spawn)
        client.get(f"/api/transcode?path={video_file}")
        assert procs and procs[0].terminated


class TestDeploymentExamples:
    REPO = Path(__file__).resolve().parent.parent

    def test_no_example_carries_a_real_looking_password(self):
        """An example that looks like a generated password gets pasted as is, and
        every install that followed the docs then shares it."""
        import re

        files = [*self.REPO.glob("docs/*.md"), self.REPO / "docker-compose.yml"]
        for f in files:
            for value in re.findall(r"HOARD_AUTH_PASS=(\S+)", f.read_text(encoding="utf-8")):
                # The value is not printed: if this fails, it may be a real one.
                assert not re.fullmatch(r"[A-Za-z0-9+/=]{12,}", value), f.name

    def test_production_compose_does_not_run_as_root(self):
        text = (self.REPO / "docker-compose.yml").read_text(encoding="utf-8")
        assert "user: root" not in text


# ── Unreadable filesystem entries ─────────────────────────────────────────────


def _block_children_of(monkeypatch, blocked: Path):
    """Simulate a directory the server can list but not traverse (``r--``, no ``x``):
    its children are visible by name, but stat-ing any of them fails with EACCES —
    the Synology ACL case that took the root listing down in production. Patching the
    Path methods (rather than chmod) keeps the test working on Windows and as root."""
    import pathlib

    def _guard(name):
        original = getattr(pathlib.Path, name)

        def wrapper(self, *args, **kwargs):
            if blocked in self.parents:
                raise PermissionError(13, "Permission denied", str(self))
            return original(self, *args, **kwargs)

        monkeypatch.setattr(pathlib.Path, name, wrapper)

    for name in ("stat", "lstat", "is_file", "is_dir", "is_symlink"):
        _guard(name)


class TestUnreadableEntries:
    @pytest.fixture(autouse=True)
    def _reset_warned(self):
        main_mod._unreadable_warned.clear()
        yield
        main_mod._unreadable_warned.clear()

    def _make_tree(self):
        downloads = MEDIA_ROOT / "downloads"
        bad = downloads / "[[_downloads"
        bad.mkdir(parents=True)
        (bad / "a.mp4").write_bytes(b"\x00")
        (downloads / "b.mp4").write_bytes(b"\x00")
        (MEDIA_ROOT / "ok.mp4").write_bytes(b"\x00")
        return downloads, bad

    def test_root_listing_survives_untraversable_folder(self, monkeypatch):
        downloads, _ = self._make_tree()
        _block_children_of(monkeypatch, downloads)
        resp = client.get("/api/files?path=")
        assert resp.status_code == 200
        entries = {e["name"]: e for e in resp.json()["entries"]}
        # The unreadable folder stays visible, with a neutral state.
        assert entries["downloads"]["is_dir"] is True
        assert entries["downloads"]["media_type"] == "other"
        assert entries["downloads"]["folder_state"] == "new"
        assert "ok.mp4" in entries

    def test_listing_survives_untraversable_subfolder(self, monkeypatch):
        downloads, bad = self._make_tree()
        _block_children_of(monkeypatch, bad)
        resp = client.get("/api/files?path=downloads")
        assert resp.status_code == 200
        entries = {e["name"]: e for e in resp.json()["entries"]}
        assert entries["[[_downloads"]["folder_state"] == "new"
        assert entries["[[_downloads"]["media_type"] == "other"
        assert "b.mp4" in entries

    def test_entries_that_cannot_be_stated_are_skipped(self, monkeypatch):
        downloads, _ = self._make_tree()
        _block_children_of(monkeypatch, downloads)
        resp = client.get("/api/files?path=downloads")
        assert resp.status_code == 200
        assert resp.json()["entries"] == []

    def test_unlistable_folder_returns_403(self, monkeypatch):
        downloads, _ = self._make_tree()
        import pathlib

        original = pathlib.Path.iterdir

        def iterdir(self):
            if self == downloads:
                raise PermissionError(13, "Permission denied", str(self))
            return original(self)

        monkeypatch.setattr(pathlib.Path, "iterdir", iterdir)
        resp = client.get("/api/files?path=downloads")
        assert resp.status_code == 403

    def test_search_survives_untraversable_folder(self, monkeypatch):
        downloads, _ = self._make_tree()
        _block_children_of(monkeypatch, downloads)
        resp = client.get("/api/search?q=.mp4")
        assert resp.status_code == 200
        names = [e["name"] for e in resp.json()["entries"]]
        assert names == ["ok.mp4"]

    def test_unreadable_entry_is_logged_once(self, monkeypatch, caplog):
        downloads, _ = self._make_tree()
        _block_children_of(monkeypatch, downloads)
        with caplog.at_level("WARNING", logger="hoard"):
            client.get("/api/files?path=")
            client.get("/api/files?path=")
        messages = [r.getMessage() for r in caplog.records if "Cannot access" in r.getMessage()]
        # The second listing hits the same unreadable entries and logs nothing new.
        assert messages
        assert len(messages) == len(set(messages))
        assert any(str(downloads) in m for m in messages)

    @pytest.mark.skipif(
        sys.platform == "win32" or os.geteuid() == 0,
        reason="needs POSIX permissions and a non-root user",
    )
    @pytest.mark.parametrize("target,mode", [("downloads", 0o444), ("bad", 0o444), ("bad", 0)])
    def test_real_permissions(self, target, mode):
        downloads, bad = self._make_tree()
        blocked = downloads if target == "downloads" else bad
        with main_mod.get_db() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO settings (key, value) VALUES ('download_folder', ?)",
                ("downloads/[[_downloads/sub",),
            )
            conn.execute("INSERT INTO quick_folders (path) VALUES ('downloads/[[_downloads/sub')")
            conn.commit()
        os.chmod(blocked, mode)
        try:
            for url in (
                "/api/settings",
                "/api/quick-folders",
                "/api/files?path=",
                "/api/files?path=downloads",
                "/api/search?q=a",
            ):
                assert client.get(url).status_code == 200, url
        finally:
            os.chmod(blocked, 0o755)

    # Startup routes: before this guard, /api/settings answered 500 in production
    # (the download folder sat behind an untraversable share), so the frontend never
    # loaded its configuration and the whole app looked dead.

    def test_settings_survive_inaccessible_download_folder(self, monkeypatch):
        downloads, _ = self._make_tree()
        with main_mod.get_db() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO settings (key, value) VALUES ('download_folder', ?)",
                ("downloads/[[_downloads",),
            )
            conn.commit()
        _block_children_of(monkeypatch, downloads)
        resp = client.get("/api/settings")
        assert resp.status_code == 200
        assert resp.json()["download_folder_exists"] is False

    def test_quick_folders_skip_inaccessible_entries(self, monkeypatch):
        downloads, _ = self._make_tree()
        (MEDIA_ROOT / "movies").mkdir()
        with main_mod.get_db() as conn:
            for rel in ("downloads/[[_review", "movies"):
                conn.execute("INSERT INTO quick_folders (path) VALUES (?)", (rel,))
            conn.commit()
        _block_children_of(monkeypatch, downloads)
        resp = client.get("/api/quick-folders")
        assert resp.status_code == 200
        assert [q["path"] for q in resp.json()] == ["movies"]

    def test_home_roots_skip_inaccessible_entries(self, monkeypatch):
        downloads, _ = self._make_tree()
        (MEDIA_ROOT / "movies").mkdir()
        with main_mod.get_db() as conn:
            for rel in ("downloads/[[_downloads", "movies"):
                conn.execute("INSERT INTO home_roots (name, path) VALUES (?, ?)", (rel, rel))
            conn.commit()
        _block_children_of(monkeypatch, downloads)
        resp = client.get("/api/home-roots")
        assert resp.status_code == 200
        assert [r["path"] for r in resp.json()] == ["movies"]

    def test_healthz_reports_inaccessible_media_root(self, monkeypatch):
        import pathlib

        original = pathlib.Path.is_dir
        root = main_mod.get_media_root()

        def is_dir(self, *args, **kwargs):
            if self == root:
                raise PermissionError(13, "Permission denied", str(self))
            return original(self, *args, **kwargs)

        monkeypatch.setattr(pathlib.Path, "is_dir", is_dir)
        assert client.get("/healthz").status_code == 503

    def test_other_routes_answer_403_not_500(self, monkeypatch):
        downloads, _ = self._make_tree()
        _block_children_of(monkeypatch, downloads)
        resp = client.get("/api/file?path=downloads/b.mp4")
        assert resp.status_code == 403
        assert resp.json() == {"detail": "Access denied"}
