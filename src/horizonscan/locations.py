"""Where profiles and run data live: a per-user app folder outside the project.

  macOS    ~/Library/Application Support/horizonscan
  Linux    $XDG_DATA_HOME/horizonscan (default ~/.local/share/horizonscan)
  Windows  %LOCALAPPDATA%\\horizonscan

with `profiles/` (one YAML per topic profile) and `data/` (SQLite, the vector index, digests, logs)
inside it. Living outside the project folder, they survive a new version, a re-clone or a re-install,
like the keys in secret_store.py.

Overrides: HORIZONSCAN_HOME moves the whole app folder; HORIZONSCAN_DATA and HORIZONSCAN_PROFILES move
one folder each (tests use these).

Older versions kept both folders inside the project. The first start copies them here (see
migrate_legacy), leaves the originals in place as a backup, and records that it ran, so it runs once.
"""
from __future__ import annotations

import json
import logging
import os
import shutil
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

log = logging.getLogger("horizonscan.locations")

MARKER = ".migrated-from-project-folder"
MOVED_NOTE = "MOVED.txt"
EXAMPLE_PROFILE = "example.yaml"


def app_home() -> Path:
    if os.environ.get("HORIZONSCAN_HOME"):
        return Path(os.environ["HORIZONSCAN_HOME"])
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "horizonscan"
    if sys.platform == "win32":
        return Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local")) / "horizonscan"
    return Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")) / "horizonscan"


def default_data_dir() -> Path:
    return app_home() / "data"


def default_profiles_dir() -> Path:
    return app_home() / "profiles"


# ---------------------------------------------------------------- migration


def _copy_missing(src: Path, dst: Path, skip: set[str] = frozenset()) -> int:
    """Copy every file under src into dst that dst does not already have. Returns the count copied."""
    copied = 0
    for path in src.rglob("*"):
        rel = path.relative_to(src)
        if not path.is_file() or rel.parts[0] in skip or path.name == MOVED_NOTE:
            continue
        target = dst / rel
        if target.exists():
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, target)
        copied += 1
    return copied


def _rewrite_digest_paths(db: Path, old: Path, new: Path) -> int:
    """Digests store absolute file paths; point the copied ones at the new data folder."""
    if not db.exists():
        return 0
    old_s, new_s = str(old), str(new)
    conn = sqlite3.connect(db, timeout=30)
    try:
        exists = conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='Digest'").fetchone()
        if not exists:
            return 0
        changed = 0
        for pk, data in conn.execute("SELECT digest_id, data FROM Digest").fetchall():
            record = json.loads(data)
            touched = False
            for field in ("markdown_path", "report_path"):
                value = record.get(field)
                if value and value.startswith(old_s):
                    record[field] = new_s + value[len(old_s):]
                    touched = True
            if touched:
                conn.execute("UPDATE Digest SET data=? WHERE digest_id=?", (json.dumps(record), pk))
                changed += 1
        conn.commit()
        return changed
    finally:
        conn.close()


def _has_content(path: Path, ignore: set[str] = frozenset()) -> bool:
    return path.is_dir() and any(p.name not in ignore and p.name != MOVED_NOTE for p in path.iterdir())


def migrate_legacy(project_root: Path, data: Path, profiles: Path) -> dict[str, int]:
    """Copy data/ and user profiles from the project folder to the app folder, once.

    Files already in the new place are never overwritten. The originals stay as a backup, with a
    MOVED.txt note saying where things went. A marker in the new data folder stops later reruns.
    """
    old_data, old_profiles = project_root / "data", project_root / "profiles"
    result = {"data_files": 0, "profiles": 0, "digests_repointed": 0}
    if (data / MARKER).exists():
        return result
    if old_data.resolve() == data.resolve() or old_profiles.resolve() == profiles.resolve():
        return result  # the user pointed the new location at the old folder: nothing to move
    has_data = _has_content(old_data)
    has_profiles = _has_content(old_profiles, ignore={EXAMPLE_PROFILE})
    if not (has_data or has_profiles):
        data.mkdir(parents=True, exist_ok=True)
        (data / MARKER).write_text("nothing to migrate\n", encoding="utf-8")
        return result

    from filelock import FileLock  # the web app and scheduler may start together

    data.mkdir(parents=True, exist_ok=True)
    with FileLock(str(data / ".migrate.lock"), timeout=600):
        if (data / MARKER).exists():
            return result
        if has_data:
            # locks/ holds machine-local lock files for the old folder; nothing in it is worth copying.
            result["data_files"] = _copy_missing(old_data, data, skip={"locks"})
            result["digests_repointed"] = _rewrite_digest_paths(data / "horizonscan.sqlite", old_data, data)
            (old_data / MOVED_NOTE).write_text(
                f"HorizonScan now keeps its data in:\n  {data}\nThis folder is an old copy; you can delete it.\n",
                encoding="utf-8")
        if has_profiles:
            profiles.mkdir(parents=True, exist_ok=True)
            for path in sorted(old_profiles.glob("*.yaml")):
                if path.name == EXAMPLE_PROFILE or (profiles / path.name).exists():
                    continue
                shutil.copy2(path, profiles / path.name)
                result["profiles"] += 1
            (old_profiles / MOVED_NOTE).write_text(
                f"HorizonScan now keeps your topic profiles in:\n  {profiles}\n"
                f"The YAML files here (other than {EXAMPLE_PROFILE}) are old copies; you can delete them.\n",
                encoding="utf-8")
        stamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
        (data / MARKER).write_text(
            f"migrated {stamp} from {project_root}: {json.dumps(result)}\n", encoding="utf-8")
    log.warning("moved HorizonScan data out of the project folder to %s (%s)", app_home(), result)
    return result
