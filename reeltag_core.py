#!/usr/bin/env python3
"""Shared backend for the Qt ReelTag application."""

import base64
import hashlib
import json
import math
import os
import random
import re
import secrets
import shutil
import socketserver
import sqlite3
import stat
import subprocess
import sys
import threading
from collections.abc import Callable, Iterable
from contextlib import closing
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path, PureWindowsPath
from urllib.error import HTTPError, URLError
from urllib.parse import quote, unquote, urlencode, urlsplit
from urllib.request import Request, urlopen


def application_directory() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def portable_directory() -> Path | None:
    configured = os.environ.get("REELTAG_PORTABLE_ROOT")
    if configured:
        return Path(configured).expanduser().resolve()

    if os.environ.get("REELTAG_PORTABLE") == "1":
        return application_directory()

    executable_directory = application_directory()
    for directory in (executable_directory, *executable_directory.parents):
        if (directory / ".ReelTag-portable").is_file() or (
            directory / ".reeltag-portable"
        ).is_file():
            return directory
    return None


PORTABLE_DIR = portable_directory()

VIDEO_TAGS_DATABASE_FILE = ".video-tags.sqlite3"
DATA_DIRECTORY_METADATA_NAMES = {".ds_store", "desktop.ini", "thumbs.db"}


def _data_directory_priority(path: Path) -> int:
    try:
        if not path.is_dir():
            return 0
        priority = 1
        for entry in path.iterdir():
            lowered_name = entry.name.casefold()
            if lowered_name in DATA_DIRECTORY_METADATA_NAMES or lowered_name.startswith(
                "._"
            ):
                continue
            return 2
    except OSError:
        return 0
    return priority


def prefer_data_directory(current: Path, legacy: Path) -> Path:
    if _data_directory_priority(legacy) > _data_directory_priority(current):
        return legacy
    return current


def default_data_directory() -> Path:
    configured = os.environ.get("REELTAG_DATA_DIR")
    if configured:
        return Path(configured).expanduser()
    if PORTABLE_DIR is not None:
        return prefer_data_directory(
            PORTABLE_DIR / "ReelTagData", PORTABLE_DIR / "ReeltagData"
        )
    if sys.platform == "darwin":
        root = Path.home() / "Library" / "Application Support"
        return prefer_data_directory(root / "ReelTag", root / "Reeltag")
    if os.name == "nt":
        root = Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming"))
        return prefer_data_directory(root / "ReelTag", root / "Reeltag")
    return (
        Path(
            os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")
        ).expanduser()
        / "reeltag"
    )


DATA_DIR = default_data_directory()
DB_DIR = DATA_DIR
DB_PATH = DB_DIR / VIDEO_TAGS_DATABASE_FILE
THEME_PREFERENCES_FILE = ".reeltag-theme.json"
TAG_BRIDGE_HOST = "127.0.0.1"
TAG_BRIDGE_PORT = 47653
VLC_HTTP_PORTS = {"VLC": 42153, "VLC (Flatpak)": 42154}
MEDIA_PLAYER_COMMANDS = (
    ("VLC", "vlc"),
    ("VLC", "/Applications/VLC.app/Contents/MacOS/VLC"),
    ("Celluloid", "celluloid"),
    ("GNOME Videos", "totem"),
    ("Haruna", "haruna"),
    ("SMPlayer", "smplayer"),
    ("Parole", "parole"),
    ("Dragon Player", "dragon"),
    ("Clapper", "clapper"),
    ("MPlayer", "mplayer"),
)
VIDEO_EXTENSIONS = {
    ".3g2",
    ".3gp",
    ".avi",
    ".flv",
    ".m2ts",
    ".m4v",
    ".mkv",
    ".mov",
    ".mp4",
    ".mpeg",
    ".mpg",
    ".mts",
    ".ogv",
    ".ts",
    ".vob",
    ".webm",
    ".wmv",
}
SCAN_VIDEO_EXTENSIONS = {".mp4", ".mov", ".mkv"}
MAIN_WINDOW_SIZE = (1347, 748)
APPLICATION_VERSION = "0.1.4"
DATABASE_BACKUP_DIRECTORY = "backups"


def _database_quick_check(connection: sqlite3.Connection) -> None:
    rows = connection.execute("PRAGMA quick_check").fetchall()
    if rows != [("ok",)]:
        details = "; ".join(str(row[0]) for row in rows[:3])
        raise sqlite3.DatabaseError(
            f"Database integrity check failed: {details or 'unknown corruption'}"
        )


def database_backup_directory(db_path: Path) -> Path:
    return db_path.parent / DATABASE_BACKUP_DIRECTORY


def create_database_backup(db_path: Path, reason: str = "manual") -> Path:
    db_path = Path(db_path)
    if not db_path.is_file():
        raise FileNotFoundError(f"Database file not found: {db_path}")
    backup_directory = database_backup_directory(db_path)
    backup_directory.mkdir(parents=True, exist_ok=True)
    safe_reason = re.sub(r"[^a-z0-9-]+", "-", reason.casefold()).strip("-")
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    destination = backup_directory / (
        f"{db_path.name}.{timestamp}.{safe_reason or 'backup'}.sqlite3"
    )
    counter = 1
    while destination.exists():
        destination = backup_directory / (
            f"{db_path.name}.{timestamp}.{safe_reason or 'backup'}-{counter}.sqlite3"
        )
        counter += 1
    temporary = destination.with_suffix(destination.suffix + ".tmp")
    try:
        with (
            closing(connect_database(db_path)) as source,
            closing(sqlite3.connect(temporary)) as target,
        ):
            _database_quick_check(source)
            source.backup(target)
            _database_quick_check(target)
        temporary.replace(destination)
    except Exception:
        temporary.unlink(missing_ok=True)
        raise
    return destination


def list_database_backups(db_path: Path) -> list[Path]:
    directory = database_backup_directory(db_path)
    if not directory.is_dir():
        return []
    prefix = f"{Path(db_path).name}."
    return sorted(
        (
            path
            for path in directory.iterdir()
            if path.is_file() and path.name.startswith(prefix)
        ),
        reverse=True,
    )


def preserve_database_files(db_path: Path, reason: str) -> Path | None:
    db_path = Path(db_path)
    if not db_path.is_file():
        return None
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    safe_reason = re.sub(r"[^a-z0-9-]+", "-", reason.casefold()).strip("-")
    preserved = db_path.with_name(
        f"{db_path.name}.{timestamp}.{safe_reason or 'preserved'}"
    )
    counter = 1
    while preserved.exists():
        preserved = db_path.with_name(
            f"{db_path.name}.{timestamp}.{safe_reason or 'preserved'}-{counter}"
        )
        counter += 1
    db_path.replace(preserved)
    for suffix in ("-journal", "-wal", "-shm"):
        sidecar = Path(f"{db_path}{suffix}")
        if sidecar.is_file():
            sidecar.replace(Path(f"{preserved}{suffix}"))
    return preserved


def _validate_reeltag_database(db_path: Path) -> None:
    with closing(sqlite3.connect(db_path)) as connection:
        _database_quick_check(connection)
        tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
        if not {"videos", "video_tags"} <= tables:
            raise sqlite3.DatabaseError(
                "Selected backup is not a ReelTag library database."
            )
        video_columns = {
            row[1] for row in connection.execute("PRAGMA table_info(videos)")
        }
        tag_columns = {
            row[1] for row in connection.execute("PRAGMA table_info(video_tags)")
        }
        if (
            "path" not in video_columns
            or not {
                "video_path",
                "tag",
            }
            <= tag_columns
        ):
            raise sqlite3.DatabaseError(
                "Selected backup uses an incompatible ReelTag schema."
            )


def restore_database_backup(db_path: Path, backup_path: Path) -> None:
    db_path = Path(db_path)
    backup_path = Path(backup_path)
    if not backup_path.is_file():
        raise FileNotFoundError(f"Backup file not found: {backup_path}")
    db_path.parent.mkdir(parents=True, exist_ok=True)
    temporary = db_path.with_name(f"{db_path.name}.restore-tmp")
    try:
        temporary.unlink(missing_ok=True)
        with (
            closing(sqlite3.connect(backup_path)) as source,
            closing(sqlite3.connect(temporary)) as target,
        ):
            _database_quick_check(source)
            source.backup(target)
            _database_quick_check(target)
        _validate_reeltag_database(temporary)
        _migrate_database(temporary)
        _validate_reeltag_database(temporary)
        preserve_database_files(db_path, "pre-restore")
        temporary.replace(db_path)
    except Exception:
        temporary.unlink(missing_ok=True)
        raise


def reset_database_preserving_original(db_path: Path) -> Path | None:
    preserved = preserve_database_files(db_path, "preserved-before-reset")
    initialize_database(db_path)
    return preserved


def load_dark_mode_preference() -> bool:
    preferences_path = DB_DIR / THEME_PREFERENCES_FILE
    try:
        preferences = json.loads(preferences_path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return False
    except (OSError, json.JSONDecodeError, UnicodeError) as error:
        raise RuntimeError(
            f"Could not read the saved appearance preference: {error}"
        ) from error
    if not isinstance(preferences, dict):
        raise RuntimeError(
            "Could not read the saved appearance preference: expected a JSON object."
        )
    return preferences.get("dark_mode") is True


def save_dark_mode_preference(enabled: bool) -> None:
    DB_DIR.mkdir(parents=True, exist_ok=True)
    preferences_path = DB_DIR / THEME_PREFERENCES_FILE
    temporary_path = preferences_path.with_suffix(".tmp")
    try:
        temporary_path.write_text(
            json.dumps({"dark_mode": enabled}, indent=2) + "\n",
            encoding="utf-8",
        )
        temporary_path.replace(preferences_path)
    except OSError as error:
        try:
            temporary_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise RuntimeError(
            f"Could not save the appearance preference: {error}"
        ) from error


def connect_database(db_path: Path = DB_PATH) -> sqlite3.Connection:
    connection = sqlite3.connect(db_path)
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


def initialize_database(
    db_path: Path = DB_PATH, backup_before_schema: bool = True
) -> None:
    if db_path == DB_PATH:
        DB_DIR.mkdir(parents=True, exist_ok=True)
    else:
        db_path.parent.mkdir(parents=True, exist_ok=True)
    if db_path.is_file():
        with closing(connect_database(db_path)) as existing:
            _database_quick_check(existing)
            tables = {
                row[0]
                for row in existing.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'table'"
                )
            }
            columns = (
                {row[1] for row in existing.execute("PRAGMA table_info(videos)")}
                if "videos" in tables
                else set()
            )
            needs_data_backfill = False
            if "file_hash" in columns:
                needs_data_backfill = any(
                    file_hash is None and Path(video_path).is_file()
                    for video_path, file_hash in existing.execute(
                        "SELECT path, file_hash FROM videos"
                    )
                )
            needs_schema_update = not {"videos", "video_tags"} <= tables or (
                "file_hash" not in columns
            )
        if backup_before_schema and (needs_schema_update or needs_data_backfill):
            create_database_backup(db_path, "pre-schema")
    _migrate_database(db_path)


def _migrate_database(db_path: Path) -> None:
    with closing(connect_database(db_path)) as connection:
        try:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS videos (
                    path TEXT PRIMARY KEY,
                    file_hash TEXT
                )
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS video_tags (
                    video_path TEXT NOT NULL REFERENCES videos(path)
                        ON DELETE CASCADE,
                    tag TEXT NOT NULL COLLATE NOCASE,
                    PRIMARY KEY (video_path, tag)
                )
                """
            )
            columns = {
                row[1] for row in connection.execute("PRAGMA table_info(videos)")
            }
            if "file_hash" not in columns:
                connection.execute("ALTER TABLE videos ADD COLUMN file_hash TEXT")
            for video_path, file_hash in connection.execute(
                "SELECT path, file_hash FROM videos"
            ).fetchall():
                if file_hash is not None or not Path(video_path).is_file():
                    continue
                new_hash = hash_video_file(video_path)
                existing = connection.execute(
                    "SELECT path FROM videos WHERE file_hash = ?",
                    (new_hash,),
                ).fetchone()
                if existing:
                    existing_path = existing[0]
                    connection.execute(
                        """
                        INSERT INTO video_tags(video_path, tag)
                        SELECT ?, tag FROM video_tags WHERE video_path = ?
                        ON CONFLICT(video_path, tag) DO NOTHING
                        """,
                        (existing_path, video_path),
                    )
                    connection.execute(
                        "DELETE FROM videos WHERE path = ?", (video_path,)
                    )
                else:
                    connection.execute(
                        "UPDATE videos SET file_hash = ? WHERE path = ?",
                        (new_hash, video_path),
                    )
            connection.execute(
                "CREATE UNIQUE INDEX IF NOT EXISTS videos_file_hash_idx "
                "ON videos(file_hash) WHERE file_hash IS NOT NULL"
            )
            connection.commit()
        except (OSError, RuntimeError, sqlite3.Error):
            connection.rollback()
            raise


class ImportCancelled(RuntimeError):
    """Raised when a user cancels a video import."""


def hash_video_file(video_path: str, stop: threading.Event | None = None) -> str:
    digest = hashlib.sha256()
    with Path(video_path).expanduser().open("rb") as video_file:
        for chunk in iter(lambda: video_file.read(1024 * 1024), b""):
            if stop is not None and stop.is_set():
                raise ImportCancelled("Video import cancelled.")
            digest.update(chunk)
    return digest.hexdigest()


def find_bundled_executable(name: str) -> str | None:
    executable_names = (f"{name}.exe", name) if os.name == "nt" else (name,)
    roots = [
        application_directory(),
        PORTABLE_DIR,
        getattr(sys, "_MEIPASS", None),
    ]
    for root in roots:
        if root is None:
            continue
        root = Path(root)
        for subdirectory in ("", "tools", "bin"):
            for executable_name in executable_names:
                candidate = root / subdirectory / executable_name
                if candidate.is_file():
                    return str(candidate)
    return shutil.which(name)


def rebase_portable_library(db_path: Path) -> int:
    if PORTABLE_DIR is None or not db_path.is_file():
        return 0

    with closing(connect_database(db_path)) as connection:
        saved_videos = connection.execute(
            "SELECT path, file_hash FROM videos"
        ).fetchall()

    candidates: dict[str, None] = {}
    for saved_path, file_hash in saved_videos:
        if Path(saved_path).is_file() or not file_hash:
            continue
        parts = [part for part in re.split(r"[\\/]+", saved_path) if part]
        for length in range(len(parts), 0, -1):
            candidate = PORTABLE_DIR.joinpath(*parts[-length:])
            if candidate.is_file():
                candidates[str(candidate.resolve())] = None
                break
    if not candidates:
        return 0
    return len(
        relink_selected_videos(
            db_path,
            candidates,
            threading.Event(),
            add_unmatched=False,
        ).relinked
    )


def _prepare_video(
    video_path: str, stop: threading.Event | None = None
) -> tuple[str, str]:
    path = Path(video_path).expanduser().resolve()
    if stop is not None and stop.is_set():
        raise ImportCancelled("Video import cancelled.")
    if not path.is_file():
        raise FileNotFoundError(f"Video file not found: {path}")
    try:
        return str(path), hash_video_file(str(path), stop)
    except (OSError, ImportCancelled, RuntimeError) as error:
        raise type(error)(f"{path}: {error}") from error


def _register_prepared_video(
    connection: sqlite3.Connection, resolved_path: str, file_hash: str
) -> str:
    existing = connection.execute(
        "SELECT path FROM videos WHERE file_hash = ?",
        (file_hash,),
    ).fetchone()
    if existing:
        previous_path = existing[0]
        if previous_path != resolved_path:
            connection.execute(
                """
                DELETE FROM videos
                WHERE path = ? AND (file_hash IS NULL OR file_hash != ?)
                """,
                (resolved_path, file_hash),
            )
            connection.execute(
                """
                INSERT INTO videos(path, file_hash) VALUES (?, NULL)
                ON CONFLICT(path) DO NOTHING
                """,
                (resolved_path,),
            )
            connection.execute(
                """
                INSERT INTO video_tags(video_path, tag)
                SELECT ?, tag FROM video_tags WHERE video_path = ?
                ON CONFLICT(video_path, tag) DO NOTHING
                """,
                (resolved_path, previous_path),
            )
            connection.execute("DELETE FROM videos WHERE path = ?", (previous_path,))
            connection.execute(
                "UPDATE videos SET file_hash = ? WHERE path = ?",
                (file_hash, resolved_path),
            )
        return resolved_path

    connection.execute(
        """
        INSERT INTO videos(path, file_hash) VALUES (?, ?)
        ON CONFLICT(path) DO UPDATE SET file_hash = excluded.file_hash
        """,
        (resolved_path, file_hash),
    )
    return resolved_path


def register_video(db_path: Path, video_path: str) -> str:
    resolved_path, file_hash = _prepare_video(video_path)
    with closing(connect_database(db_path)) as connection, connection:
        return _register_prepared_video(connection, resolved_path, file_hash)


def register_videos(
    db_path: Path,
    video_paths: list[str],
    stop: threading.Event | None = None,
) -> list[str]:
    prepared = []
    seen = set()
    for video_path in video_paths:
        resolved_path, file_hash = _prepare_video(video_path, stop)
        if resolved_path not in seen:
            seen.add(resolved_path)
            prepared.append((resolved_path, file_hash))

    if stop is not None and stop.is_set():
        raise ImportCancelled("Video import cancelled; no files were added.")
    with closing(connect_database(db_path)) as connection, connection:
        registered = []
        for resolved_path, file_hash in prepared:
            if stop is not None and stop.is_set():
                raise ImportCancelled("Video import cancelled; no files were added.")
            registered.append(
                _register_prepared_video(connection, resolved_path, file_hash)
            )
        if stop is not None and stop.is_set():
            raise ImportCancelled("Video import cancelled; no files were added.")
        return registered


@dataclass
class RelinkResult:
    relinked: dict[str, str] = field(default_factory=dict)
    added: list[str] = field(default_factory=list)
    unmatched: int = 0
    skipped: int = 0
    errors: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class ScanProgress:
    phase: str
    completed: int
    total: int
    path: str = ""


def relink_selected_videos(
    db_path: Path,
    video_paths: Iterable[str],
    stop: threading.Event,
    add_unmatched: bool = False,
    atomic: bool = False,
) -> RelinkResult:
    result = RelinkResult()
    seen: set[str] = set()

    def apply_candidate(
        connection: sqlite3.Connection, path: Path, file_hash: str
    ) -> None:
        existing = connection.execute(
            "SELECT path FROM videos WHERE file_hash = ?", (file_hash,)
        ).fetchone()
        if existing is None:
            if add_unmatched:
                if connection.execute(
                    "SELECT 1 FROM videos WHERE path = ?", (str(path),)
                ).fetchone():
                    result.skipped += 1
                    return
                connection.execute(
                    "INSERT INTO videos(path, file_hash) VALUES (?, ?)",
                    (str(path), file_hash),
                )
                result.added.append(str(path))
            else:
                result.unmatched += 1
            return
        old_path = existing[0]
        if old_path == str(path):
            result.skipped += 1
            return
        try:
            Path(old_path).stat()
        except (FileNotFoundError, NotADirectoryError):
            pass
        else:
            result.skipped += 1
            return
        if connection.execute(
            "SELECT 1 FROM videos WHERE path = ?", (str(path),)
        ).fetchone():
            result.skipped += 1
            return
        connection.execute(
            "INSERT INTO videos(path, file_hash) VALUES (?, NULL)",
            (str(path),),
        )
        connection.execute(
            "INSERT INTO video_tags(video_path, tag) "
            "SELECT ?, tag FROM video_tags WHERE video_path = ?",
            (str(path), old_path),
        )
        connection.execute("DELETE FROM videos WHERE path = ?", (old_path,))
        connection.execute(
            "UPDATE videos SET file_hash = ? WHERE path = ?",
            (file_hash, str(path)),
        )
        result.relinked[old_path] = str(path)

    def prepare_candidate(selected_path: str) -> tuple[Path, str]:
        path = Path(selected_path).expanduser().resolve()
        before = path.stat()
        file_hash = (
            hash_video_file(str(path), stop) if atomic else hash_video_file(str(path))
        )
        after = path.stat()
        if (before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns) != (
            after.st_dev,
            after.st_ino,
            after.st_size,
            after.st_mtime_ns,
        ):
            raise RuntimeError("The file changed while it was being scanned.")
        return path, file_hash

    if atomic:
        prepared = []
        for selected_path in video_paths:
            if stop.is_set():
                break
            if selected_path in seen:
                continue
            seen.add(selected_path)
            try:
                prepared.append((selected_path, *prepare_candidate(selected_path)))
            except (OSError, sqlite3.Error, RuntimeError, ValueError) as error:
                result.errors.append(f"{selected_path}: {error}")
                break
        if stop.is_set() or result.errors:
            return RelinkResult(errors=result.errors)
        if not prepared:
            return result
        with closing(connect_database(db_path)) as connection:
            try:
                selected_path = str(db_path)
                connection.execute("BEGIN IMMEDIATE")
                for selected_path, path, file_hash in prepared:
                    if stop.is_set():
                        raise ImportCancelled(
                            "Folder import cancelled; no files were added."
                        )
                    apply_candidate(connection, path, file_hash)
                if stop.is_set():
                    raise ImportCancelled(
                        "Folder import cancelled; no files were added."
                    )
                connection.commit()
            except (OSError, sqlite3.Error, RuntimeError, ValueError) as error:
                connection.rollback()
                return RelinkResult(errors=[f"{selected_path}: {error}"])
        return result

    for selected_path in video_paths:
        if stop.is_set():
            break
        if selected_path in seen:
            continue
        seen.add(selected_path)
        try:
            path, file_hash = prepare_candidate(selected_path)
            if stop.is_set():
                break
            with closing(connect_database(db_path)) as connection, connection:
                connection.execute("BEGIN IMMEDIATE")
                apply_candidate(connection, path, file_hash)
        except (OSError, sqlite3.Error, RuntimeError, ValueError) as error:
            result.errors.append(f"{selected_path}: {error}")
    return result


def scan_folder_for_displaced_videos(
    db_path: Path,
    folder: Path,
    stop: threading.Event,
    progress: Callable[[ScanProgress], None] | None = None,
) -> RelinkResult:
    if not folder.is_dir():
        raise NotADirectoryError(f"Scan folder is unavailable: {folder}")
    return scan_folders_for_displaced_videos(db_path, [folder], stop, progress)


def scan_folders_for_displaced_videos(
    db_path: Path,
    folders: list[Path],
    stop: threading.Event,
    progress: Callable[[ScanProgress], None] | None = None,
    files: Iterable[Path] = (),
    atomic: bool = False,
) -> RelinkResult:
    errors: list[str] = []
    if progress:
        progress(ScanProgress("checking", 0, 0))
    with closing(connect_database(db_path)) as connection:
        rows = connection.execute("SELECT path FROM videos").fetchall()
    known_paths = {path for (path,) in rows}
    candidates: list[str] = []
    seen_candidates: set[str] = set()
    if progress:
        progress(ScanProgress("discovering", 0, 0))

    def report_error(error: OSError) -> None:
        errors.append(f"{error.filename}: {error.strerror or error}")

    for path in files:
        if stop.is_set():
            break
        if path.suffix.lower() not in SCAN_VIDEO_EXTENSIONS:
            errors.append(f"Only MP4, MOV, and MKV files can be scanned: {path}")
            continue
        try:
            resolved = str(path.expanduser().resolve())
            if not Path(resolved).is_file():
                errors.append(f"Scan file is unavailable: {path}")
                continue
        except OSError as error:
            errors.append(f"{path}: {error}")
            continue
        if resolved not in known_paths and resolved not in seen_candidates:
            seen_candidates.add(resolved)
            candidates.append(resolved)

    for folder in dict.fromkeys(folders):
        if stop.is_set():
            break
        if not folder.is_dir():
            errors.append(f"Scan folder is unavailable: {folder}")
            continue
        for directory, _, filenames in os.walk(folder, onerror=report_error):
            if stop.is_set():
                break
            for name in filenames:
                if stop.is_set():
                    break
                path = Path(directory) / name
                if path.suffix.lower() not in SCAN_VIDEO_EXTENSIONS:
                    continue
                try:
                    if path.is_symlink():
                        continue
                    resolved = str(path.resolve())
                except OSError as error:
                    errors.append(f"{path}: {error}")
                    continue
                if resolved not in known_paths and resolved not in seen_candidates:
                    seen_candidates.add(resolved)
                    candidates.append(resolved)
            if progress:
                progress(ScanProgress("discovering", len(candidates), 0, directory))

    def report_candidates() -> Iterable[str]:
        total = len(candidates)
        if progress:
            progress(ScanProgress("hashing", 0, total))
        for index, path in enumerate(candidates):
            if stop.is_set():
                break
            if progress:
                progress(ScanProgress("hashing", index, total, path))
            yield path
            if progress and not stop.is_set():
                progress(ScanProgress("hashing", index + 1, total, path))

    if atomic and errors:
        return RelinkResult(errors=errors)
    result = relink_selected_videos(
        db_path, report_candidates(), stop, add_unmatched=True, atomic=atomic
    )
    result.errors.extend(errors)
    return result


def generate_video_thumbnail(video_path: str) -> bytes:
    ffmpeg = find_bundled_executable("ffmpeg")
    if not ffmpeg:
        raise FileNotFoundError(
            "Video previews need ffmpeg. On Fedora, install it with: "
            "sudo dnf install ffmpeg-free"
        )

    source = Path(video_path).expanduser().resolve()
    if not source.is_file():
        raise FileNotFoundError(f"Video file not found: {source}")

    try:
        result = subprocess.run(
            [
                ffmpeg,
                "-hide_banner",
                "-loglevel",
                "error",
                "-nostdin",
                "-ss",
                "1",
                "-i",
                str(source),
                "-frames:v",
                "1",
                "-vf",
                "scale=320:180:force_original_aspect_ratio=decrease,"
                "pad=320:180:(ow-iw)/2:(oh-ih)/2",
                "-f",
                "image2pipe",
                "-vcodec",
                "png",
                "pipe:1",
            ],
            check=True,
            capture_output=True,
            timeout=20,
        )
        if not result.stdout:
            raise RuntimeError(f"ffmpeg did not create a thumbnail for {source.name}.")
    except subprocess.TimeoutExpired as error:
        raise RuntimeError(
            f"Thumbnail generation timed out for {source.name}."
        ) from error
    except subprocess.CalledProcessError as error:
        detail = error.stderr.decode("utf-8", errors="replace").strip()
        raise RuntimeError(
            f"Could not create a thumbnail for {source.name}: "
            f"{detail or 'ffmpeg failed'}"
        ) from error
    return result.stdout


def probe_video_duration(video_path: str) -> float:
    ffprobe = find_bundled_executable("ffprobe")
    if not ffprobe:
        raise FileNotFoundError(
            "Video runtime summaries need ffprobe. Install ffmpeg to provide it."
        )

    try:
        result = subprocess.run(
            [
                ffprobe,
                "-v",
                "error",
                "-show_entries",
                "format=duration",
                "-of",
                "json",
                video_path,
            ],
            check=True,
            capture_output=True,
            text=True,
            timeout=20,
        )
        duration = float(json.loads(result.stdout)["format"]["duration"])
    except subprocess.TimeoutExpired as error:
        raise RuntimeError(
            f"Reading the runtime timed out for {Path(video_path).name}."
        ) from error
    except (subprocess.CalledProcessError, KeyError, TypeError, ValueError) as error:
        raise RuntimeError(
            f"Could not read the runtime for {Path(video_path).name}."
        ) from error

    if not math.isfinite(duration) or duration < 0:
        raise RuntimeError(f"Invalid runtime for {Path(video_path).name}.")
    return duration


def format_video_runtime(seconds: float) -> str:
    total_seconds = max(0, round(seconds))
    hours, remainder = divmod(total_seconds, 3600)
    minutes, seconds = divmod(remainder, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{seconds:02d}"
    return f"{minutes}:{seconds:02d}"


@dataclass(frozen=True)
class CombinedRuntime:
    seconds: float
    measured: int
    unavailable: int


def combined_video_runtime(
    video_paths: list[str], stop: threading.Event | None = None
) -> CombinedRuntime:
    total = 0.0
    measured = 0
    unavailable = 0
    for path in dict.fromkeys(video_paths):
        if stop is not None and stop.is_set():
            raise ImportCancelled("Runtime calculation cancelled.")
        try:
            total += probe_video_duration(path)
            measured += 1
        except (OSError, RuntimeError):
            unavailable += 1
    return CombinedRuntime(total, measured, unavailable)


def add_tags_to_videos(db_path: Path, video_paths: list[str], tags: list[str]) -> None:
    normalized_tags = [tag.strip() for tag in tags if tag.strip()]
    if not normalized_tags:
        raise ValueError("Enter at least one tag.")

    normalized_paths = list(
        dict.fromkeys(str(Path(path).expanduser().resolve()) for path in video_paths)
    )
    with closing(connect_database(db_path)) as connection:
        placeholders = ", ".join("?" for _ in normalized_paths)
        known_paths = {
            row[0]
            for row in connection.execute(
                f"SELECT path FROM videos WHERE path IN ({placeholders})",
                normalized_paths,
            )
        }
    prepared = [
        _prepare_video(path)
        for path in normalized_paths
        if path not in known_paths or Path(path).is_file()
    ]
    with closing(connect_database(db_path)) as connection, connection:
        for path, file_hash in prepared:
            _register_prepared_video(connection, path, file_hash)
        connection.executemany(
            "INSERT INTO videos(path) VALUES (?) ON CONFLICT(path) DO NOTHING",
            [(video_path,) for video_path in normalized_paths],
        )
        connection.executemany(
            """
            INSERT INTO video_tags(video_path, tag) VALUES (?, ?)
            ON CONFLICT(video_path, tag) DO NOTHING
            """,
            [
                (video_path, tag)
                for video_path in normalized_paths
                for tag in normalized_tags
            ],
        )


def add_video_tags(db_path: Path, video_path: str, tags: list[str]) -> None:
    add_tags_to_videos(db_path, [video_path], tags)


def remove_video_tags(db_path: Path, video_paths: list[str], tags: list[str]) -> int:
    normalized_tags = [tag.strip() for tag in tags if tag.strip()]
    if not normalized_tags:
        raise ValueError("Enter one or more tags to remove.")

    normalized_paths = [
        str(Path(video_path).expanduser().resolve()) for video_path in video_paths
    ]
    with closing(connect_database(db_path)) as connection, connection:
        cursor = connection.executemany(
            """
            DELETE FROM video_tags
            WHERE video_path = ? AND tag = ? COLLATE NOCASE
            """,
            [
                (video_path, tag)
                for video_path in normalized_paths
                for tag in normalized_tags
            ],
        )
        return cursor.rowcount


def get_video_tags(db_path: Path, video_path: str) -> list[str]:
    path = str(Path(video_path).expanduser().resolve())
    with closing(connect_database(db_path)) as connection:
        if not connection.execute(
            "SELECT 1 FROM videos WHERE path = ?", (path,)
        ).fetchone():
            raise ValueError(f"Video is not in the library: {path}")
        return [
            row[0]
            for row in connection.execute(
                "SELECT tag FROM video_tags WHERE video_path = ? ORDER BY tag",
                (path,),
            )
        ]


def replace_video_tags(db_path: Path, video_path: str, tags: list[str]) -> None:
    path = str(Path(video_path).expanduser().resolve())
    normalized_tags = [tag.strip() for tag in tags if tag.strip()]
    with closing(connect_database(db_path)) as connection, connection:
        if not connection.execute(
            "SELECT 1 FROM videos WHERE path = ?", (path,)
        ).fetchone():
            raise ValueError(f"Video is not in the library: {path}")
        connection.execute("DELETE FROM video_tags WHERE video_path = ?", (path,))
        connection.executemany(
            "INSERT INTO video_tags(video_path, tag) VALUES (?, ?) "
            "ON CONFLICT(video_path, tag) DO NOTHING",
            [(path, tag) for tag in normalized_tags],
        )


def remove_videos_from_library(db_path: Path, video_paths: list[str]) -> int:
    normalized_paths = [
        str(Path(video_path).expanduser().resolve()) for video_path in video_paths
    ]
    with closing(connect_database(db_path)) as connection, connection:
        cursor = connection.executemany(
            "DELETE FROM videos WHERE path = ?",
            [(video_path,) for video_path in normalized_paths],
        )
        return cursor.rowcount


def _is_windows_absolute_path(value: str) -> bool:
    return bool(re.match(r"^[A-Za-z]:[\\/]", value))


def file_uri_to_path(uri: str) -> str:
    parsed_uri = urlsplit(uri)
    if parsed_uri.scheme != "file" or parsed_uri.netloc not in ("", "localhost"):
        raise ValueError("Live tagging supports local video files only.")
    decoded_path = unquote(parsed_uri.path)
    if re.match(r"^/[A-Za-z]:[/\\]", decoded_path):
        decoded_path = decoded_path[1:]
    if _is_windows_absolute_path(decoded_path):
        return str(PureWindowsPath(decoded_path))
    return str(Path(decoded_path).expanduser().resolve())


def video_path_from_media_uri(uri: str) -> str:
    path = file_uri_to_path(uri)
    if not Path(path).is_file():
        raise FileNotFoundError(f"Video file not found: {path}")
    return path


def add_tags_from_media_uri(uri: str, tag_text: str) -> str:
    video_path = video_path_from_media_uri(uri)
    tags = [tag.strip() for tag in tag_text.split(",") if tag.strip()]
    if not tags:
        raise ValueError("Enter one or more comma-separated tags.")

    initialize_database(DB_PATH)
    add_video_tags(DB_PATH, video_path, tags)
    return video_path


def get_tags_from_media_uri(uri: str) -> list[str]:
    video_path = video_path_from_media_uri(uri)
    initialize_database(DB_PATH)
    file_hash = hash_video_file(video_path)
    with closing(connect_database(DB_PATH)) as connection:
        row = connection.execute(
            "SELECT path FROM videos WHERE file_hash = ?", (file_hash,)
        ).fetchone()
    return get_video_tags(DB_PATH, row[0]) if row else []


def replace_tags_from_media_uri(uri: str, tag_text: str) -> str:
    video_path = video_path_from_media_uri(uri)
    initialize_database(DB_PATH)
    registered_path = register_video(DB_PATH, video_path)
    replace_video_tags(DB_PATH, registered_path, tag_text.split(","))
    return registered_path


def parse_search_query(query: str) -> list[list[str]]:
    groups = []
    for group in query.split(","):
        terms = [
            term.strip()
            for term in re.split(r"\s+and\s+", group, flags=re.IGNORECASE)
            if term.strip()
        ]
        if terms:
            groups.append(terms)
    return groups


def get_video_category(video_path: str) -> str:
    parent = Path(video_path).expanduser().parent
    return parent.name or parent.anchor or str(parent)


class LiveTagRequestHandler(socketserver.StreamRequestHandler):
    timeout = 5

    def handle(self) -> None:
        try:
            request = self.rfile.readline(1_048_577)
            if not request.endswith(b"\n") or len(request) > 1_048_576:
                raise ValueError("Invalid request.")
            fields = request[:-1].decode("ascii").split("\t")
            if len(fields) == 2 and fields[0] == "GET":
                tags = get_tags_from_media_uri(unquote(fields[1]))
                self.wfile.write(
                    f"OK\t{quote(', '.join(tags), safe='')}\n".encode("ascii")
                )
                return
            if len(fields) == 3 and fields[0] == "SET":
                video_path = replace_tags_from_media_uri(
                    unquote(fields[1]), unquote(fields[2])
                )
            elif len(fields) == 2:
                video_path = add_tags_from_media_uri(
                    unquote(fields[0]), unquote(fields[1])
                )
            else:
                raise ValueError("Invalid request.")
        except (
            OSError,
            RuntimeError,
            sqlite3.Error,
            UnicodeError,
            ValueError,
        ) as error:
            response = (
                f"ERROR\t{str(error).replace(chr(10), ' ').replace(chr(13), ' ')}\n"
            )
            self.wfile.write(response.encode("utf-8", errors="replace"))
            return

        self.wfile.write(b"OK\n")
        callback = getattr(self.server, "tagged_callback", None)
        if callback is not None:
            callback(video_path)


class LiveTagBridge(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = False
    block_on_close = True

    def __init__(self) -> None:
        super().__init__((TAG_BRIDGE_HOST, TAG_BRIDGE_PORT), LiveTagRequestHandler)
        self.tagged_callback: Callable[[str], None] | None = None


def filter_videos_by_category(
    videos: list[tuple[str, str]], category: str = ""
) -> list[tuple[str, str]]:
    normalized_category = category.strip().casefold()
    if not normalized_category:
        return videos
    return [
        (path, tags)
        for path, tags in videos
        if normalized_category in get_video_category(path).casefold()
    ]


def search_videos(
    db_path: Path, query: str = "", category: str = ""
) -> list[tuple[str, str]]:
    search_groups = parse_search_query(query)
    match_conditions = []
    parameters = []
    for terms in search_groups:
        term_conditions = []
        for term in terms:
            term_conditions.append(
                """
                EXISTS (
                    SELECT 1
                    FROM video_tags AS matching
                    WHERE matching.video_path = v.path
                      AND instr(lower(matching.tag), lower(?)) > 0
                )
                """
            )
            parameters.append(term)
        match_conditions.append("(" + " AND ".join(term_conditions) + ")")
    where_clause = " OR ".join(match_conditions) or "1"
    with closing(connect_database(db_path)) as connection:
        rows = connection.execute(
            f"""
            SELECT v.path, (
                SELECT group_concat(ordered.tag, ', ')
                FROM (
                    SELECT tag
                    FROM video_tags
                    WHERE video_path = v.path
                    ORDER BY tag COLLATE NOCASE
                ) AS ordered
            )
            FROM videos AS v
            WHERE {where_clause}
            ORDER BY v.path COLLATE NOCASE
            """,
            parameters,
        )
        videos = [(path, tags or "") for path, tags in rows.fetchall()]
        return filter_videos_by_category(videos, category)


def get_video_categories(db_path: Path) -> list[str]:
    with closing(connect_database(db_path)) as connection:
        categories_by_name = {}
        for (path,) in connection.execute("SELECT path FROM videos"):
            category = get_video_category(path)
            categories_by_name.setdefault(category.casefold(), category)
    return sorted(categories_by_name.values(), key=str.casefold)


def get_category_tags(db_path: Path, category: str = "") -> list[str]:
    normalized_category = category.strip().casefold()
    tags_by_name = {}
    with closing(connect_database(db_path)) as connection:
        rows = connection.execute(
            "SELECT videos.path, video_tags.tag "
            "FROM videos JOIN video_tags ON video_tags.video_path = videos.path"
        )
        for path, tag in rows:
            if (
                normalized_category
                and normalized_category not in get_video_category(path).casefold()
            ):
                continue
            tags_by_name.setdefault(tag.casefold(), tag)
    return sorted(tags_by_name.values(), key=str.casefold)


def get_library_video_count(db_path: Path) -> int:
    with closing(connect_database(db_path)) as connection:
        (count,) = connection.execute("SELECT COUNT(*) FROM videos").fetchone()
        return count


def get_unavailable_videos(db_path: Path) -> list[tuple[str, str, str]]:
    videos = search_videos(db_path)
    with closing(connect_database(db_path)) as connection:
        hashes = dict(connection.execute("SELECT path, file_hash FROM videos"))

    unavailable = []
    for path, tags in videos:
        try:
            mode = Path(path).stat().st_mode
        except (FileNotFoundError, NotADirectoryError):
            status = "Missing" if hashes.get(path) else "Missing; no hash"
        except OSError as error:
            status = f"Cannot access: {error.strerror or error}"
        else:
            if stat.S_ISREG(mode):
                continue
            status = "Not a regular file"
        unavailable.append((path, tags, status))
    return unavailable


def shuffle_video_rows(videos: list[tuple[str, str]]) -> list[tuple[str, str]]:
    shuffled = videos.copy()
    random.shuffle(shuffled)
    return shuffled


def get_videos_by_paths(db_path: Path, video_paths: list[str]) -> list[tuple[str, str]]:
    normalized_paths = list(
        dict.fromkeys(str(Path(path).expanduser().resolve()) for path in video_paths)
    )
    if not normalized_paths:
        return []

    with closing(connect_database(db_path)) as connection, connection:
        connection.execute(
            "CREATE TEMP TABLE selected_video_paths "
            "(path TEXT PRIMARY KEY, position INTEGER NOT NULL)"
        )
        connection.executemany(
            "INSERT INTO selected_video_paths(path, position) VALUES (?, ?)",
            [(path, index) for index, path in enumerate(normalized_paths)],
        )
        rows = connection.execute(
            """
            SELECT v.path, (
                SELECT group_concat(ordered.tag, ', ')
                FROM (
                    SELECT tag
                    FROM video_tags
                    WHERE video_path = v.path
                    ORDER BY tag COLLATE NOCASE
                ) AS ordered
            )
            FROM selected_video_paths AS selected
            JOIN videos AS v ON v.path = selected.path
            ORDER BY selected.position
            """
        )
        return [(path, tags or "") for path, tags in rows.fetchall()]


def available_media_players() -> list[tuple[str, tuple[str, ...]]]:
    players = []
    seen_commands = set()
    for label, command in MEDIA_PLAYER_COMMANDS:
        executable = command if os.path.isfile(command) else shutil.which(command)
        if executable and executable not in seen_commands:
            players.append((label, (executable,)))
            seen_commands.add(executable)

    if os.name == "nt":
        program_directories = (
            os.environ.get("PROGRAMFILES"),
            os.environ.get("PROGRAMFILES(X86)"),
            os.environ.get("LOCALAPPDATA"),
        )
        for program_directory in program_directories:
            if not program_directory:
                continue
            executable = Path(program_directory) / "VideoLAN" / "VLC" / "vlc.exe"
            executable_path = str(executable)
            if executable.is_file() and executable_path not in seen_commands:
                players.append(("VLC", (executable_path,)))
                seen_commands.add(executable_path)

    flatpak = shutil.which("flatpak")
    if flatpak:
        try:
            installed_apps = subprocess.run(
                [flatpak, "list", "--app", "--columns=application"],
                check=True,
                capture_output=True,
                text=True,
                timeout=10,
            ).stdout.splitlines()
        except (OSError, subprocess.SubprocessError):
            installed_apps = []
        if "org.videolan.VLC" in installed_apps:
            players.append(
                (
                    "VLC (Flatpak)",
                    (
                        flatpak,
                        "run",
                        "org.videolan.VLC",
                    ),
                )
            )
    return players


def build_player_argv(
    command: tuple[str, ...] | None,
    video_paths: list[str],
    player_args: list[str] | None = None,
) -> list[str]:
    if not video_paths:
        raise ValueError("Select at least one video.")
    extra_args = player_args or []
    if command is None:
        if len(video_paths) != 1:
            raise ValueError(
                "Choose a specific media player to play multiple videos as a playlist."
            )
        if sys.platform == "darwin":
            return ["open", video_paths[0]]
        if os.name == "nt":
            return ["explorer.exe", video_paths[0]]
        return ["xdg-open", video_paths[0]]
    if "@@u" in command:
        uris = [media_path_to_uri(path) for path in video_paths]
        marker_index = command.index("@@u")
        return [
            *command[:marker_index],
            *extra_args,
            "@@u",
            *uris,
            "@@",
        ]
    return [*command, *extra_args, *video_paths]


def normalize_media_path(value: str) -> str | None:
    if _is_windows_absolute_path(value):
        return str(PureWindowsPath(value))
    parsed = urlsplit(value)
    if parsed.scheme and parsed.scheme != "file":
        return None
    if parsed.scheme == "file":
        try:
            return file_uri_to_path(value)
        except ValueError:
            return None
    return str(Path(value).expanduser().resolve())


def media_path_to_uri(path: str) -> str:
    if _is_windows_absolute_path(path):
        normalized = str(PureWindowsPath(path)).replace("\\", "/")
        return f"file:///{quote(normalized, safe='/:')}"
    return Path(path).expanduser().resolve().as_uri()


def unique_media_paths(video_paths: list[str]) -> list[str]:
    unique_paths = []
    seen = set()
    for path in video_paths:
        normalized = normalize_media_path(path)
        if normalized is not None and normalized not in seen:
            unique_paths.append(normalized)
            seen.add(normalized)
    return unique_paths


def get_vlc_http_password() -> str:
    password_path = vlc_http_password_path()
    state_directory = password_path.parent
    state_directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    state_directory.chmod(0o700)
    try:
        descriptor = os.open(
            password_path,
            os.O_CREAT | os.O_EXCL | os.O_WRONLY,
            0o600,
        )
    except FileExistsError:
        password = password_path.read_text(encoding="ascii").strip()
        if not password:
            raise RuntimeError("The saved VLC playlist password is empty.")
        password_path.chmod(0o600)
        return password

    password = secrets.token_urlsafe(32)
    with os.fdopen(descriptor, "w", encoding="ascii") as password_file:
        password_file.write(password + "\n")
    return password


def vlc_http_password_path() -> Path:
    return (
        Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local" / "state"))
        / "reeltag"
        / "vlc-http-password"
    )


def read_vlc_http_password() -> str | None:
    password_path = vlc_http_password_path()
    if not password_path.is_file():
        return None
    password = password_path.read_text(encoding="ascii").strip()
    if not password:
        raise RuntimeError("The saved VLC playlist password is empty.")
    return password


def vlc_http_request(
    port: int,
    password: str,
    endpoint: str,
    parameters: dict[str, str] | None = None,
) -> dict[str, object]:
    query = "?" + urlencode(parameters) if parameters else ""
    request = Request(f"http://127.0.0.1:{port}{endpoint}{query}")
    credentials = base64.b64encode(f":{password}".encode("utf-8")).decode("ascii")
    request.add_header("Authorization", f"Basic {credentials}")
    try:
        with urlopen(request, timeout=3) as response:
            result = json.loads(response.read().decode("utf-8"))
    except HTTPError as error:
        raise RuntimeError(
            f"VLC playlist interface returned HTTP {error.code}."
        ) from error
    except (URLError, OSError, TimeoutError) as error:
        raise ConnectionError("VLC playlist interface is not available.") from error
    except (UnicodeError, json.JSONDecodeError) as error:
        raise RuntimeError("VLC returned an invalid playlist response.") from error
    if not isinstance(result, dict):
        raise RuntimeError("VLC returned an invalid playlist response.")
    return result


def vlc_playlist_paths(port: int, password: str) -> set[str]:
    playlist = vlc_http_request(port, password, "/requests/playlist.json")
    paths = set()
    children = playlist.get("children", [])
    pending = children if isinstance(children, list) else []
    while pending:
        item = pending.pop()
        if not isinstance(item, dict):
            continue
        children = item.get("children", [])
        if isinstance(children, list):
            pending.extend(children)
        uri = item.get("uri")
        if isinstance(uri, str):
            normalized = normalize_media_path(uri)
            if normalized is not None:
                paths.add(normalized)
    return paths


def append_paths_to_vlc_playlist(
    port: int, password: str, video_paths: list[str]
) -> tuple[int, int]:
    existing_paths = vlc_playlist_paths(port, password)
    queued_paths = unique_media_paths(video_paths)
    added = 0
    for path in queued_paths:
        if path in existing_paths:
            continue
        vlc_http_request(
            port,
            password,
            "/requests/status.json",
            {"command": "in_enqueue", "input": media_path_to_uri(path)},
        )
        existing_paths.add(path)
        added += 1
    return added, len(video_paths) - added


def append_paths_to_vlc_mpris_playlist(
    video_paths: list[str],
) -> tuple[int, int]:
    try:
        import dbus
    except ImportError as error:
        raise RuntimeError(
            "VLC is running without ReelTag playlist control. Install the "
            "python3-dbus package or start playback from ReelTag first."
        ) from error

    try:
        bus = dbus.SessionBus()
        bus_names = bus.list_names() or []
        destinations = sorted(
            name
            for name in bus_names
            if name == "org.mpris.MediaPlayer2.vlc"
            or name.startswith("org.mpris.MediaPlayer2.vlc.")
        )
    except dbus.DBusException as error:
        raise RuntimeError(
            f"Could not connect to the running VLC playlist: {error}"
        ) from error
    if not destinations:
        raise ConnectionError("No running VLC playlist is available.")

    last_error: Exception | None = None
    for destination in destinations:
        try:
            player = bus.get_object(destination, "/org/mpris/MediaPlayer2")
            properties = dbus.Interface(
                player, dbus_interface="org.freedesktop.DBus.Properties"
            )
            identity = str(properties.Get("org.mpris.MediaPlayer2", "Identity"))
            if identity != "VLC media player":
                continue

            track_list = dbus.Interface(
                player, dbus_interface="org.mpris.MediaPlayer2.TrackList"
            )
            tracks = properties.Get("org.mpris.MediaPlayer2.TrackList", "Tracks")
            metadata = track_list.GetTracksMetadata(tracks)
            existing_paths = set()
            for item in metadata:
                uri = item.get("xesam:url")
                if uri is not None:
                    normalized = normalize_media_path(str(uri))
                    if normalized is not None:
                        existing_paths.add(normalized)

            queued_paths = unique_media_paths(video_paths)
            added = 0
            for path in queued_paths:
                if path in existing_paths:
                    continue
                dbus.Interface(
                    player, dbus_interface="org.mpris.MediaPlayer2.Player"
                ).OpenUri(media_path_to_uri(path))
                existing_paths.add(path)
                added += 1
            return added, len(video_paths) - added
        except dbus.DBusException as error:
            last_error = error

    if last_error is not None:
        raise RuntimeError(
            f"Could not add videos to the running VLC playlist: {last_error}"
        ) from last_error
    raise ConnectionError(
        "No accessible running VLC playlist. Start playback from ReelTag first; "
        "Add results will then append without opening another instance."
    )


def replace_vlc_playlist(
    port: int, password: str, video_paths: list[str]
) -> tuple[int, int]:
    paths = unique_media_paths(video_paths)
    if not paths:
        raise ValueError("There are no videos to play.")
    vlc_http_request(port, password, "/requests/status.json", {"command": "pl_empty"})
    added, _ = append_paths_to_vlc_playlist(port, password, paths)
    vlc_http_request(port, password, "/requests/status.json", {"command": "pl_play"})
    return added, len(video_paths) - added
