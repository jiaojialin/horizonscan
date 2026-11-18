"""Profiles and data live in the per-user app folder; older project-folder copies are moved there once."""
from __future__ import annotations

import json
import sqlite3
import sys

import pytest

from horizonscan import config, locations
from horizonscan.locations import MARKER, MOVED_NOTE, migrate_legacy


def _legacy_project(root):
    """An older install: data/ with a database, a digest and a lock, and profiles/ with a user profile."""
    data, profiles = root / "data", root / "profiles"
    digest_dir = data / "digests" / "agents" / "2026-11-01-r1"
    digest_dir.mkdir(parents=True)
    (digest_dir / "digest.md").write_text("# digest\n")
    (digest_dir / "report.html").write_text("<html></html>")
    (data / "chroma").mkdir()
    (data / "chroma" / "index.bin").write_bytes(b"\x00\x01")
    (data / "locks").mkdir()
    (data / "locks" / "agents.lock").write_text("")
    db = sqlite3.connect(data / "horizonscan.sqlite")
    db.execute("CREATE TABLE Digest (digest_id TEXT PRIMARY KEY, data TEXT NOT NULL)")
    record = {"digest_id": "d1", "markdown_path": str(digest_dir / "digest.md"),
              "report_path": str(digest_dir / "report.html"), "summary": "s"}
    db.execute("INSERT INTO Digest VALUES (?, ?)", ("d1", json.dumps(record)))
    db.commit()
    db.close()
    profiles.mkdir()
    (profiles / "example.yaml").write_text("id: example\n")
    (profiles / "agents.yaml").write_text("id: agents\n")
    return data, profiles


def test_migration_copies_data_and_profiles_and_repoints_digests(tmp_path):
    root, home = tmp_path / "project", tmp_path / "home"
    old_data, old_profiles = _legacy_project(root)
    new_data, new_profiles = home / "data", home / "profiles"

    result = migrate_legacy(root, new_data, new_profiles)

    assert result == {"data_files": 4, "profiles": 1, "digests_repointed": 1}
    assert (new_data / "digests/agents/2026-11-01-r1/digest.md").read_text() == "# digest\n"
    assert (new_data / "chroma/index.bin").read_bytes() == b"\x00\x01"
    assert not (new_data / "locks").exists()  # machine-local lock files are not copied
    assert (new_profiles / "agents.yaml").read_text() == "id: agents\n"
    assert not (new_profiles / "example.yaml").exists()  # the starter profile stays with the code
    row = sqlite3.connect(new_data / "horizonscan.sqlite").execute("SELECT data FROM Digest").fetchone()
    digest = json.loads(row[0])
    assert digest["markdown_path"] == str(new_data / "digests/agents/2026-11-01-r1/digest.md")
    assert digest["report_path"] == str(new_data / "digests/agents/2026-11-01-r1/report.html")
    # The originals stay as a backup, untouched, with a note saying where things went.
    assert (old_data / "horizonscan.sqlite").exists() and (old_profiles / "agents.yaml").exists()
    assert str(new_data) in (old_data / MOVED_NOTE).read_text()
    assert str(old_data) in json.loads(sqlite3.connect(old_data / "horizonscan.sqlite")
                                       .execute("SELECT data FROM Digest").fetchone()[0])["markdown_path"]
    assert (new_data / MARKER).exists()


def test_migration_runs_once_and_never_overwrites(tmp_path):
    root, home = tmp_path / "project", tmp_path / "home"
    _, old_profiles = _legacy_project(root)
    new_profiles = home / "profiles"
    new_profiles.mkdir(parents=True)
    (new_profiles / "agents.yaml").write_text("id: agents\n# newer\n")

    first = migrate_legacy(root, home / "data", new_profiles)
    assert first["profiles"] == 0
    assert (new_profiles / "agents.yaml").read_text().endswith("# newer\n")

    (old_profiles / "later.yaml").write_text("id: later\n")
    assert migrate_legacy(root, home / "data", new_profiles) == {"data_files": 0, "profiles": 0,
                                                                  "digests_repointed": 0}
    assert not (new_profiles / "later.yaml").exists()


def test_fresh_install_has_nothing_to_migrate(tmp_path):
    root = tmp_path / "project"
    (root / "profiles").mkdir(parents=True)
    (root / "profiles" / "example.yaml").write_text("id: example\n")
    result = migrate_legacy(root, tmp_path / "home" / "data", tmp_path / "home" / "profiles")
    assert result["data_files"] == 0 and result["profiles"] == 0
    assert (tmp_path / "home" / "data" / MARKER).exists()
    assert not (root / "profiles" / MOVED_NOTE).exists()


def test_data_dir_defaults_to_app_folder_and_migrates(tmp_path, monkeypatch):
    root = tmp_path / "project"
    _legacy_project(root)
    monkeypatch.delenv("HORIZONSCAN_DATA")
    monkeypatch.delenv("HORIZONSCAN_PROFILES")
    monkeypatch.setenv("HORIZONSCAN_HOME", str(tmp_path / "home"))
    monkeypatch.setattr(config, "ROOT", root)
    monkeypatch.setattr(config, "_migrated", False)

    assert config.data_dir() == tmp_path / "home" / "data"
    assert config.profiles_dir() == tmp_path / "home" / "profiles"
    assert (tmp_path / "home" / "profiles" / "agents.yaml").exists()
    assert (tmp_path / "home" / "data" / "horizonscan.sqlite").exists()


def test_explicit_locations_skip_migration(tmp_path, monkeypatch):
    root = tmp_path / "project"
    _legacy_project(root)
    monkeypatch.setattr(config, "ROOT", root)
    monkeypatch.setattr(config, "_migrated", False)
    assert config.data_dir() == tmp_path / "data"  # HORIZONSCAN_DATA from the test fixture
    assert not (tmp_path / "data" / "horizonscan.sqlite").exists()


@pytest.mark.parametrize("platform,env,expected", [
    ("darwin", {}, "Library/Application Support/horizonscan"),
    ("linux", {"XDG_DATA_HOME": "/xdg"}, "/xdg/horizonscan"),
    ("linux", {}, ".local/share/horizonscan"),
    ("win32", {"LOCALAPPDATA": "C:/Users/u/AppData/Local"}, "C:/Users/u/AppData/Local/horizonscan"),
])
def test_app_home_per_platform(monkeypatch, platform, env, expected):
    monkeypatch.delenv("HORIZONSCAN_HOME", raising=False)
    monkeypatch.delenv("XDG_DATA_HOME", raising=False)
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setattr(sys, "platform", platform)
    assert locations.app_home().as_posix().endswith(expected)
