#!/usr/bin/env python3
"""Desktop video tag manager using a per-user SQLite database."""

import base64
import hashlib
import json
import math
import os
import queue
import random
import re
import secrets
import socket
import socketserver
import stat
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import closing
from dataclasses import dataclass, field
from urllib.error import HTTPError, URLError
from urllib.parse import quote, unquote, urlencode, urlsplit
from urllib.request import Request, urlopen
from pathlib import Path
from collections.abc import Callable, Iterable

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
        if (directory / ".reeltag-portable").is_file():
            return directory
    return None


PORTABLE_DIR = portable_directory()


def default_data_directory() -> Path:
    configured = os.environ.get("REELTAG_DATA_DIR")
    if configured:
        return Path(configured).expanduser()
    if PORTABLE_DIR is not None:
        return PORTABLE_DIR / "ReeltagData"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "Reeltag"
    if os.name == "nt":
        return Path(
            os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming")
        ) / "Reeltag"
    return Path(
        os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")
    ).expanduser() / "reeltag"


DATA_DIR = default_data_directory()
DB_DIR = DATA_DIR
DB_PATH = DB_DIR / ".video-tags.sqlite3"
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
    ".3g2", ".3gp", ".avi", ".flv", ".m2ts", ".m4v", ".mkv", ".mov",
    ".mp4", ".mpeg", ".mpg", ".mts", ".ogv", ".ts", ".vob", ".webm", ".wmv",
}
SCAN_VIDEO_EXTENSIONS = {".mp4", ".mov", ".mkv"}
MAIN_WINDOW_SIZE = (1347, 748)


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


def initialize_database(db_path: Path = DB_PATH) -> None:
    if db_path == DB_PATH:
        DB_DIR.mkdir(parents=True, exist_ok=True)
    else:
        db_path.parent.mkdir(parents=True, exist_ok=True)
    with closing(connect_database(db_path)) as connection, connection:
        connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS videos (
                path TEXT PRIMARY KEY,
                file_hash TEXT
            );
            CREATE TABLE IF NOT EXISTS video_tags (
                video_path TEXT NOT NULL REFERENCES videos(path) ON DELETE CASCADE,
                tag TEXT NOT NULL COLLATE NOCASE,
                PRIMARY KEY (video_path, tag)
            );
            """
        )
        columns = {
            row[1] for row in connection.execute("PRAGMA table_info(videos)")
        }
        if "file_hash" not in columns:
            connection.execute("ALTER TABLE videos ADD COLUMN file_hash TEXT")
            for (video_path,) in connection.execute("SELECT path FROM videos").fetchall():
                if not Path(video_path).is_file():
                    continue
                file_hash = hash_video_file(video_path)
                existing = connection.execute(
                    "SELECT path FROM videos WHERE file_hash = ?",
                    (file_hash,),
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
                        (file_hash, video_path),
                    )
        connection.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS videos_file_hash_idx "
            "ON videos(file_hash) WHERE file_hash IS NOT NULL"
        )


def hash_video_file(video_path: str) -> str:
    digest = hashlib.sha256()
    with Path(video_path).expanduser().open("rb") as video_file:
        for chunk in iter(lambda: video_file.read(1024 * 1024), b""):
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


def register_video(db_path: Path, video_path: str) -> str:
    resolved_path = str(Path(video_path).expanduser().resolve())
    if not Path(resolved_path).is_file():
        raise FileNotFoundError(f"Video file not found: {resolved_path}")
    file_hash = hash_video_file(resolved_path)

    with closing(connect_database(db_path)) as connection, connection:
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
                connection.execute(
                    "DELETE FROM videos WHERE path = ?", (previous_path,)
                )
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


def register_videos(db_path: Path, video_paths: list[str]) -> list[str]:
    return [register_video(db_path, video_path) for video_path in video_paths]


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
    db_path: Path, video_paths: Iterable[str], stop: threading.Event,
    add_unmatched: bool = False,
) -> RelinkResult:
    result = RelinkResult()
    seen: set[str] = set()
    for selected_path in video_paths:
        if stop.is_set():
            break
        if selected_path in seen:
            continue
        seen.add(selected_path)
        try:
            path = Path(selected_path).expanduser().resolve()
            before = path.stat()
            file_hash = hash_video_file(str(path))
            after = path.stat()
            if (before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns) != (
                after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns
            ):
                raise RuntimeError("The file changed while it was being scanned.")
            if stop.is_set():
                break
            with closing(connect_database(db_path)) as connection, connection:
                connection.execute("BEGIN IMMEDIATE")
                existing = connection.execute(
                    "SELECT path FROM videos WHERE file_hash = ?", (file_hash,)
                ).fetchone()
                if existing is None:
                    if add_unmatched:
                        if connection.execute(
                            "SELECT 1 FROM videos WHERE path = ?", (str(path),)
                        ).fetchone():
                            result.skipped += 1
                            continue
                        connection.execute(
                            "INSERT INTO videos(path, file_hash) VALUES (?, ?)",
                            (str(path), file_hash),
                        )
                        connection.commit()
                        result.added.append(str(path))
                    else:
                        result.unmatched += 1
                    continue
                old_path = existing[0]
                if old_path == str(path):
                    result.skipped += 1
                    continue
                try:
                    Path(old_path).stat()
                except (FileNotFoundError, NotADirectoryError):
                    pass
                else:
                    result.skipped += 1
                    continue
                if connection.execute(
                    "SELECT 1 FROM videos WHERE path = ?", (str(path),)
                ).fetchone():
                    result.skipped += 1
                    continue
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
        except (OSError, sqlite3.Error, RuntimeError, ValueError) as error:
            result.errors.append(f"{selected_path}: {error}")
    return result


def scan_folder_for_displaced_videos(
    db_path: Path, folder: Path, stop: threading.Event,
    progress: Callable[[ScanProgress], None] | None = None,
) -> RelinkResult:
    if not folder.is_dir():
        raise NotADirectoryError(f"Scan folder is unavailable: {folder}")
    return scan_folders_for_displaced_videos(db_path, [folder], stop, progress)


def scan_folders_for_displaced_videos(
    db_path: Path, folders: list[Path], stop: threading.Event,
    progress: Callable[[ScanProgress], None] | None = None,
    files: Iterable[Path] = (),
) -> RelinkResult:
    errors: list[str] = []
    if progress:
        progress(ScanProgress("checking", 0, 0))
    with closing(connect_database(db_path)) as connection:
        rows = connection.execute(
            "SELECT path FROM videos"
        ).fetchall()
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

    result = relink_selected_videos(
        db_path, report_candidates(), stop, add_unmatched=True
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
        raise RuntimeError(f"Thumbnail generation timed out for {source.name}.") from error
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


def add_tags_to_videos(
    db_path: Path, video_paths: list[str], tags: list[str]
) -> None:
    normalized_tags = [tag.strip() for tag in tags if tag.strip()]
    if not normalized_tags:
        raise ValueError("Enter at least one tag.")

    normalized_paths = [register_video(db_path, path) for path in video_paths]
    with closing(connect_database(db_path)) as connection, connection:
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


def video_path_from_media_uri(uri: str) -> str:
    parsed_uri = urlsplit(uri)
    if parsed_uri.scheme != "file" or parsed_uri.netloc not in ("", "localhost"):
        raise ValueError("Live tagging supports local video files only.")

    video_path = Path(unquote(parsed_uri.path)).resolve()
    if not video_path.is_file():
        raise FileNotFoundError(f"Video file not found: {video_path}")
    return str(video_path)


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
    def handle(self) -> None:
        try:
            request = self.rfile.readline(1_048_577)
            if not request.endswith(b"\n") or len(request) > 1_048_576:
                raise ValueError("Invalid request.")
            fields = request[:-1].decode("ascii").split("\t")
            if len(fields) == 2 and fields[0] == "GET":
                tags = get_tags_from_media_uri(unquote(fields[1]))
                self.wfile.write(f"OK\t{quote(', '.join(tags), safe='')}\n".encode("ascii"))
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
            response = f"ERROR\t{str(error).replace(chr(10), ' ').replace(chr(13), ' ')}\n"
            self.wfile.write(response.encode("utf-8", errors="replace"))
            return

        self.wfile.write(b"OK\n")
        callback = getattr(self.server, "tagged_callback", None)
        if callback is not None:
            callback(video_path)


class LiveTagBridge(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(self) -> None:
        super().__init__(
            (TAG_BRIDGE_HOST, TAG_BRIDGE_PORT), LiveTagRequestHandler
        )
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


def get_videos_by_paths(
    db_path: Path, video_paths: list[str]
) -> list[tuple[str, str]]:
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
        uris = [Path(path).resolve().as_uri() for path in video_paths]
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
    parsed = urlsplit(value)
    if parsed.scheme and parsed.scheme != "file":
        return None
    if parsed.scheme == "file":
        if parsed.netloc not in ("", "localhost"):
            return None
        value = unquote(parsed.path)
    return str(Path(value).expanduser().resolve())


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
            {"command": "in_enqueue", "input": Path(path).as_uri()},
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
            "VLC is running without Reeltag playlist control. Install the "
            "python3-dbus package or start playback from Reeltag first."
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
            identity = str(
                properties.Get("org.mpris.MediaPlayer2", "Identity")
            )
            if identity != "VLC media player":
                continue

            track_list = dbus.Interface(
                player, dbus_interface="org.mpris.MediaPlayer2.TrackList"
            )
            tracks = properties.Get(
                "org.mpris.MediaPlayer2.TrackList", "Tracks"
            )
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
                ).OpenUri(Path(path).as_uri())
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
        "No accessible running VLC playlist. Start playback from Reeltag first; "
        "Add results will then append without opening another instance."
    )


def replace_vlc_playlist(
    port: int, password: str, video_paths: list[str]
) -> tuple[int, int]:
    paths = unique_media_paths(video_paths)
    if not paths:
        raise ValueError("There are no videos to play.")
    vlc_http_request(
        port, password, "/requests/status.json", {"command": "pl_empty"}
    )
    added, _ = append_paths_to_vlc_playlist(port, password, paths)
    vlc_http_request(
        port, password, "/requests/status.json", {"command": "pl_play"}
    )
    return added, len(video_paths) - added


def main() -> None:
    import tkinter as tk
    from tkinter import filedialog, messagebox, simpledialog, ttk

    light_palette = {
        "background": "#2F040E",
        "surface": "#4E1B1D",
        "surface_active": "#6B3338",
        "field": "#120305",
        "foreground": "#FFFFD3",
        "muted": "#FFFFD3",
        "accent": "#FFB800",
        "accent_active": "#E69A3E",
        "accent_hover": "#FFC426",
        "secondary": "#FF69B4",
        "highlight": "#FFD700",
        "button_hover": "#5E2722",
        "border": "#6B3338",
        "selection": "#FF69B4",
        "success": "#FFD800",
        "success_surface": "#442C19",
        "warning": "#FFDA7F",
        "warning_surface": "#3A0F17",
        "primary_foreground": "#120305",
        "selection_foreground": "#120305",
    }
    dark_palette = {
        "background": "#000510",
        "surface": "#1F1F2E",
        "surface_active": "#263A4E",
        "field": "#0A0A0A",
        "foreground": "#ADD8E6",
        "muted": "#ADD8E6",
        "accent": "#00FFFF",
        "accent_active": "#00BFFF",
        "accent_hover": "#59FFFF",
        "secondary": "#FF1493",
        "highlight": "#FF1493",
        "button_hover": "#2A3448",
        "border": "#31516B",
        "selection": "#00BFFF",
        "success": "#00FFFF",
        "success_surface": "#102B3A",
        "warning": "#FF69B4",
        "warning_surface": "#301526",
        "primary_foreground": "#000510",
        "selection_foreground": "#000510",
    }
    try:
        dark_mode_enabled = load_dark_mode_preference()
        appearance_error = ""
    except RuntimeError as error:
        dark_mode_enabled = False
        appearance_error = str(error)
    palette = dict(dark_palette if dark_mode_enabled else light_palette)

    def configure_app_styles(style: ttk.Style, scale: float = 1.0) -> None:
        def point_size(size: int) -> int:
            return max(1, round((size - 2) * scale))

        def pixels(size: int) -> int:
            return max(1, round(size * scale))

        def padding(horizontal: int, vertical: int) -> tuple[int, int]:
            return pixels(horizontal), pixels(vertical)

        style.configure(
            ".",
            background=palette["background"],
            foreground=palette["foreground"],
            font=("Sans", point_size(10)),
        )
        style.configure("TFrame", background=palette["background"])
        style.configure(
            "Surface.TFrame", background=palette["surface"], relief="flat"
        )
        style.configure(
            "Sidebar.TFrame", background=palette["surface"], relief="flat"
        )
        style.configure(
            "Card.TFrame",
            background=palette["surface"],
            bordercolor=palette["border"],
            borderwidth=1,
            relief="solid",
        )
        style.configure("CardInner.TFrame", background=palette["surface"])
        style.configure(
            "TLabel",
            background=palette["background"],
            foreground=palette["foreground"],
        )
        style.configure(
            "Muted.TLabel",
            background=palette["background"],
            foreground=palette["muted"],
        )
        style.configure(
            "Title.TLabel",
            background=palette["background"],
            foreground=palette["foreground"],
            font=("Sans", point_size(24), "bold"),
        )
        style.configure(
            "PageTitle.TLabel",
            background=palette["background"],
            foreground=palette["foreground"],
            font=("Sans", point_size(23), "bold"),
        )
        style.configure(
            "CardTitle.TLabel",
            background=palette["surface"],
            foreground=palette["foreground"],
            font=("Sans", point_size(11), "bold"),
        )
        style.configure(
            "CardMuted.TLabel",
            background=palette["surface"],
            foreground=palette["muted"],
        )
        style.configure(
            "Brand.TLabel",
            background=palette["surface"],
            foreground=palette["foreground"],
            font=("Sans", point_size(18), "bold"),
        )
        style.configure(
            "BrandMark.TLabel",
            background=palette["accent"],
            foreground=palette["primary_foreground"],
            font=("Sans", point_size(10), "bold"),
            anchor="center",
            padding=padding(7, 5),
        )
        style.configure(
            "LibraryBadge.TLabel",
            background=palette["field"],
            foreground=palette["muted"],
            bordercolor=palette["border"],
            borderwidth=1,
            relief="solid",
            padding=padding(10, 7),
            font=("Sans", point_size(10), "bold"),
        )
        style.configure(
            "StatusBadge.TLabel",
            background=palette["success_surface"],
            foreground=palette["success"],
            padding=padding(8, 4),
            font=("Sans", point_size(10), "bold"),
        )
        style.configure(
            "WarningBadge.TLabel",
            background=palette["warning_surface"],
            foreground=palette["warning"],
            padding=padding(8, 4),
            font=("Sans", point_size(10), "bold"),
        )
        style.configure(
            "TButton",
            background=palette["surface_active"],
            foreground=palette["foreground"],
            bordercolor=palette["border"],
            padding=padding(12, 6),
            relief="flat",
            borderwidth=1,
            focusthickness=1,
            focuscolor=palette["accent"],
            font=("Sans", point_size(10), "bold"),
        )
        style.map(
            "TButton",
            background=[
                ("disabled", palette["field"]),
                ("pressed", palette["accent_active"]),
                ("active", palette["button_hover"]),
            ],
            foreground=[
                ("disabled", palette["muted"]),
                ("pressed", palette["primary_foreground"]),
                ("active", palette["foreground"]),
            ],
            bordercolor=[
                ("focus", palette["accent"]),
                ("disabled", palette["border"]),
            ],
        )
        style.configure(
            "Primary.TButton",
            background=palette["accent"],
            foreground=palette["primary_foreground"],
            bordercolor=palette["accent"],
            font=("Sans", point_size(10), "bold"),
        )
        style.map(
            "Primary.TButton",
            background=[
                ("disabled", palette["surface_active"]),
                ("pressed", palette["accent_active"]),
                ("active", palette["accent_hover"]),
            ],
            foreground=[
                ("disabled", palette["muted"]),
                ("active", palette["primary_foreground"]),
            ],
        )
        style.configure(
            "Compact.TButton",
            padding=padding(8, 4),
            font=("Sans", point_size(10)),
        )
        style.configure(
            "Nav.TButton",
            background=palette["surface"],
            foreground=palette["muted"],
            bordercolor=palette["surface"],
            font=("Sans", point_size(10), "bold"),
            padding=padding(12, 9),
            anchor="w",
        )
        style.map(
            "Nav.TButton",
            background=[
                ("pressed", palette["selection"]),
                ("active", palette["surface_active"]),
            ],
            foreground=[
                ("pressed", palette["foreground"]),
                ("active", palette["foreground"]),
            ],
        )
        style.configure(
            "NavSelected.TButton",
            background=palette["surface_active"],
            foreground=palette["foreground"],
            bordercolor=palette["border"],
            borderwidth=1,
            relief="solid",
            font=("Sans", point_size(10), "bold"),
            padding=padding(12, 9),
            anchor="w",
        )
        style.map(
            "NavSelected.TButton",
            background=[
                ("pressed", palette["selection"]),
                ("active", palette["selection"]),
            ],
        )
        style.configure(
            "TEntry",
            fieldbackground=palette["field"],
            foreground=palette["foreground"],
            insertcolor=palette["foreground"],
            bordercolor=palette["border"],
            borderwidth=1,
            lightcolor=palette["border"],
            darkcolor=palette["border"],
            padding=pixels(8),
        )
        style.map(
            "TEntry",
            bordercolor=[
                ("focus", palette["accent"]),
                ("disabled", palette["border"]),
            ],
        )
        style.configure(
            "TCombobox",
            fieldbackground=palette["field"],
            background=palette["surface_active"],
            foreground=palette["foreground"],
            arrowcolor=palette["accent"],
            bordercolor=palette["border"],
            borderwidth=1,
            padding=pixels(6),
        )
        style.map(
            "TCombobox",
            fieldbackground=[("readonly", palette["field"])],
            foreground=[("readonly", palette["foreground"])],
            selectbackground=[("readonly", palette["field"])],
            selectforeground=[("readonly", palette["foreground"])],
            bordercolor=[("focus", palette["accent"])],
        )
        style.configure(
            "Treeview",
            background=palette["surface"],
            fieldbackground=palette["surface"],
            foreground=palette["foreground"],
            bordercolor=palette["border"],
            rowheight=pixels(58),
            relief="flat",
        )
        style.configure(
            "Picker.Treeview",
            background=palette["surface"],
            fieldbackground=palette["surface"],
            foreground=palette["foreground"],
            bordercolor=palette["border"],
            rowheight=pixels(58),
            relief="flat",
        )
        style.map(
            "Treeview",
            background=[("selected", palette["selection"])],
            foreground=[("selected", palette["selection_foreground"])],
        )
        style.map(
            "Picker.Treeview",
            background=[("selected", palette["selection"])],
            foreground=[("selected", palette["selection_foreground"])],
        )
        style.configure(
            "Treeview.Heading",
            background=palette["field"],
            foreground=palette["muted"],
            bordercolor=palette["border"],
            padding=padding(10, 9),
            font=("Sans", point_size(9), "bold"),
        )
        style.map(
            "Treeview.Heading",
            background=[("active", palette["surface_active"])],
            foreground=[("active", palette["foreground"])],
        )
        style.configure(
            "Vertical.TScrollbar",
            background=palette["surface_active"],
            troughcolor=palette["background"],
            bordercolor=palette["background"],
            arrowcolor=palette["muted"],
        )
        style.configure(
            "Horizontal.TScrollbar",
            background=palette["surface_active"],
            troughcolor=palette["background"],
            bordercolor=palette["background"],
            arrowcolor=palette["muted"],
        )
        style.configure(
            "TCheckbutton",
            background=palette["background"],
            foreground=palette["foreground"],
            indicatorcolor=palette["surface"],
            indicatorbackground=palette["surface"],
            padding=padding(8, 5),
        )
        style.map(
            "TCheckbutton",
            background=[("active", palette["surface_active"])],
            foreground=[("active", palette["foreground"])],
            indicatorbackground=[
                ("selected", palette["accent"]),
                ("active", palette["surface_active"]),
            ],
            indicatorcolor=[("selected", palette["primary_foreground"])],
        )

    def size_window(
        window: tk.Tk | tk.Toplevel,
        preferred: tuple[int, int],
        minimum: tuple[int, int],
        content_size: tuple[int, int] | None = None,
        screen_margin: int = 80,
        fit_content: bool = True,
    ) -> None:
        window.update_idletasks()
        available_width = max(1, window.winfo_screenwidth() - screen_margin)
        available_height = max(1, window.winfo_screenheight() - screen_margin)
        if fit_content:
            requested_width, requested_height = content_size or (
                window.winfo_reqwidth(), window.winfo_reqheight()
            )
        else:
            requested_width, requested_height = preferred
        width = min(max(preferred[0], requested_width), available_width)
        height = min(max(preferred[1], requested_height), available_height)
        window.minsize(min(minimum[0], width), min(minimum[1], height))
        window.geometry(f"{width}x{height}")

    def scrollable_dialog(window: tk.Toplevel) -> tuple[ttk.Frame, ttk.Scrollbar, ttk.Scrollbar]:
        viewport = tk.Canvas(
            window, background=palette["background"], highlightthickness=0
        )
        vertical = ttk.Scrollbar(window, orient="vertical", command=viewport.yview)
        horizontal = ttk.Scrollbar(window, orient="horizontal", command=viewport.xview)
        viewport.configure(yscrollcommand=vertical.set, xscrollcommand=horizontal.set)
        vertical.pack(side="right", fill="y")
        horizontal.pack(side="bottom", fill="x")
        viewport.pack(side="left", fill="both", expand=True)
        content = ttk.Frame(viewport)
        content_window = viewport.create_window((0, 0), window=content, anchor="nw")

        def resize_content(_event: object = None) -> None:
            width = max(viewport.winfo_width(), content.winfo_reqwidth())
            height = max(viewport.winfo_height(), content.winfo_reqheight())
            viewport.itemconfigure(content_window, width=width, height=height)
            viewport.configure(scrollregion=(0, 0, width, height))

        viewport.bind("<Configure>", resize_content)
        content.bind("<Configure>", resize_content)
        return content, vertical, horizontal

    def size_dialog(
        window: tk.Toplevel, content: ttk.Frame,
        vertical: ttk.Scrollbar, horizontal: ttk.Scrollbar,
        preferred: tuple[int, int], minimum: tuple[int, int],
    ) -> None:
        window.update_idletasks()
        size_window(
            window, preferred, minimum,
            (
                content.winfo_reqwidth() + vertical.winfo_reqwidth(),
                content.winfo_reqheight() + horizontal.winfo_reqheight(),
            ),
        )

    class MultiFolderPicker:
        def __init__(self, parent: tk.Toplevel, initial_directory: Path) -> None:
            self.selected_folders: list[Path] = []
            self.directory = initial_directory
            self.entries: list[Path] = []
            self.window = tk.Toplevel(parent)
            self.window.title("Browse folders")
            self.window.transient(parent)
            self.window.protocol("WM_DELETE_WINDOW", self.cancel)
            content, vertical, horizontal = scrollable_dialog(self.window)
            frame = ttk.Frame(content, padding=16)
            frame.pack(fill="both", expand=True)
            self.location = tk.StringVar(value=str(initial_directory))
            location = ttk.Frame(frame)
            location.pack(fill="x")
            entry = ttk.Entry(location, textvariable=self.location)
            entry.pack(side="left", fill="x", expand=True)
            entry.bind("<Return>", lambda _event: self.load_directory())
            ttk.Button(location, text="Go", command=self.load_directory).pack(side="left")
            ttk.Button(location, text="Up", command=self.go_up).pack(side="left")
            ttk.Label(
                frame, text="Select multiple folders with Ctrl or Shift; double-click to open."
            ).pack(anchor="w", pady=8)
            list_frame = ttk.Frame(frame)
            list_frame.pack(fill="both", expand=True)
            scrollbar = ttk.Scrollbar(list_frame, orient="vertical")
            scrollbar.pack(side="right", fill="y")
            self.listbox = tk.Listbox(
                list_frame, selectmode="extended", exportselection=False,
                yscrollcommand=scrollbar.set,
            )
            self.listbox.pack(fill="both", expand=True)
            scrollbar.configure(command=self.listbox.yview)
            self.listbox.bind("<Double-Button-1>", self.open_selected)
            controls = ttk.Frame(frame)
            controls.pack(fill="x", pady=(8, 0))
            ttk.Button(controls, text="Add current folder", command=self.add_current).pack(side="left")
            ttk.Button(controls, text="Cancel", command=self.cancel).pack(side="right")
            ttk.Button(
                controls, text="Add selected folders", command=self.accept
            ).pack(side="right", padx=(0, 8))
            self.load_directory()
            size_dialog(self.window, content, vertical, horizontal, (600, 400), (420, 260))
            self.window.grab_set()
            parent.wait_window(self.window)
            parent.grab_set()

        def load_directory(self) -> None:
            directory = Path(self.location.get()).expanduser()
            try:
                entries = sorted(
                    (path for path in directory.iterdir() if path.is_dir()),
                    key=lambda path: path.name.casefold(),
                )
                directory = directory.resolve()
            except OSError as error:
                messagebox.showerror("Could not read folder", str(error), parent=self.window)
                return
            self.directory = directory
            self.location.set(str(directory))
            self.entries = entries
            self.listbox.delete(0, "end")
            for path in entries:
                self.listbox.insert("end", path.name)

        def go_up(self) -> None:
            self.location.set(str(self.directory.parent))
            self.load_directory()

        def open_selected(self, _event: object) -> None:
            selection = self.listbox.curselection()
            if selection:
                self.location.set(str(self.entries[selection[0]]))
                self.load_directory()

        def accept(self) -> None:
            selection = self.listbox.curselection()
            if not selection:
                messagebox.showinfo(
                    "Choose folders", "Select one or more folders, or choose Add current folder.",
                    parent=self.window,
                )
                return
            self.selected_folders = [self.entries[index].resolve() for index in selection]
            self.window.destroy()

        def add_current(self) -> None:
            self.selected_folders = [self.directory]
            self.window.destroy()

        def cancel(self) -> None:
            self.window.destroy()

    class VideoFolderPicker:
        def __init__(self, parent: tk.Toplevel, initial_directory: Path) -> None:
            self.selected_directory: Path | None = None
            self.chosen_files: list[Path] = []
            self.directory = initial_directory.expanduser()
            self.entries: list[Path] = []
            self.window = tk.Toplevel(parent)
            self.window.title("Browse for videos")
            self.window.transient(parent)
            self.window.protocol("WM_DELETE_WINDOW", self.cancel)
            content, vertical, horizontal = scrollable_dialog(self.window)
            frame = ttk.Frame(content, padding=16)
            frame.pack(fill="both", expand=True)
            location = ttk.Frame(frame)
            location.pack(fill="x")
            ttk.Label(location, text="Folder").pack(side="left", padx=(0, 8))
            self.location = tk.StringVar(value=str(self.directory))
            entry = ttk.Entry(location, textvariable=self.location)
            entry.pack(side="left", fill="x", expand=True)
            entry.bind("<Return>", lambda _event: self.load_directory())
            ttk.Button(location, text="Go", command=self.load_directory).pack(
                side="left", padx=(8, 0)
            )
            ttk.Button(location, text="Up", command=self.go_up).pack(
                side="left", padx=(8, 0)
            )
            self.status = tk.StringVar()
            self.appearance_error = appearance_error
            ttk.Label(frame, textvariable=self.status, style="Muted.TLabel").pack(
                anchor="w", pady=(8, 4)
            )
            list_frame = ttk.Frame(frame)
            list_frame.pack(fill="both", expand=True)
            scrollbar = ttk.Scrollbar(list_frame, orient="vertical")
            scrollbar.pack(side="right", fill="y")
            self.listbox = tk.Listbox(
                list_frame,
                selectmode="extended",
                exportselection=False,
                yscrollcommand=scrollbar.set,
            )
            self.listbox.pack(fill="both", expand=True)
            scrollbar.configure(command=self.listbox.yview)
            self.listbox.bind("<Double-Button-1>", self.open_selected)
            controls = ttk.Frame(frame)
            controls.pack(fill="x", pady=(8, 0))
            ttk.Button(controls, text="Cancel", command=self.cancel).pack(
                side="right"
            )
            ttk.Button(
                controls, text="Choose this folder", command=self.accept
            ).pack(side="right", padx=(0, 8))
            ttk.Button(
                controls, text="Choose this file", command=self.accept_files
            ).pack(side="right", padx=(0, 8))
            self.load_directory()
            size_dialog(self.window, content, vertical, horizontal, (600, 400), (420, 260))
            self.window.grab_set()
            parent.wait_window(self.window)
            parent.grab_set()

        def load_directory(self) -> None:
            directory = Path(self.location.get()).expanduser()
            if not directory.is_dir():
                messagebox.showerror(
                    "Folder not found",
                    f"That folder does not exist:\n{directory}",
                    parent=self.window,
                )
                return

            try:
                entries = list(directory.iterdir())
                directories = sorted(
                    (path for path in entries if path.is_dir()),
                    key=lambda path: path.name.casefold(),
                )
                videos = sorted(
                    (
                        path for path in entries
                        if path.is_file() and path.suffix.lower() in VIDEO_EXTENSIONS
                    ),
                    key=lambda path: path.name.casefold(),
                )
                directory = directory.resolve()
            except OSError as error:
                messagebox.showerror(
                    "Could not read folder", str(error), parent=self.window
                )
                return

            self.directory = directory
            self.location.set(str(directory))
            self.entries = [*directories, *videos]
            self.listbox.delete(0, "end")
            for path in directories:
                self.listbox.insert("end", f"[Folder] {path.name}")
            for path in videos:
                self.listbox.insert("end", path.name)
            self.status.set(
                f"{len(videos)} video(s) in this folder."
                if videos
                else "No supported video files in this folder."
            )

        def go_up(self) -> None:
            if self.directory.parent != self.directory:
                self.location.set(str(self.directory.parent))
                self.load_directory()

        def open_selected(self, _event: object) -> None:
            selection = self.listbox.curselection()
            if selection and self.entries[selection[0]].is_dir():
                self.location.set(str(self.entries[selection[0]]))
                self.load_directory()

        def accept(self) -> None:
            self.selected_directory = self.directory
            self.window.destroy()

        def accept_files(self) -> None:
            self.chosen_files = [
                self.entries[index]
                for index in self.listbox.curselection()
                if self.entries[index].is_file()
            ]
            if not self.chosen_files:
                messagebox.showinfo(
                    "Choose videos",
                    "Select one or more video files first.",
                    parent=self.window,
                )
                return
            self.window.destroy()

        def cancel(self) -> None:
            self.window.destroy()

    class ScanFolderPicker:
        def __init__(self, parent: tk.Tk, initial_directory: Path) -> None:
            self.initial_directory = initial_directory
            self.selected_folders: list[Path] = []
            self.selected_files: list[Path] = []
            self.items: dict[str, str] = {}
            self.window = tk.Toplevel(parent)
            self.window.title("Choose folders to scan")
            self.window.transient(parent)
            self.window.protocol("WM_DELETE_WINDOW", self.cancel)
            self.window.grab_set()
            content, vertical, horizontal = scrollable_dialog(self.window)
            frame = ttk.Frame(content, padding=16)
            frame.pack(fill="both", expand=True)
            frame.columnconfigure(0, weight=1)
            frame.rowconfigure(1, weight=1)
            ttk.Label(
                frame, text="Browse for videos or add folders and their subfolders."
            ).grid(row=0, column=0, sticky="w", pady=(0, 8))
            list_frame = ttk.Frame(frame)
            list_frame.grid(row=1, column=0, sticky="nsew")
            scrollbar = ttk.Scrollbar(list_frame, orient="vertical")
            scrollbar.pack(side="right", fill="y")
            self.folders = tk.Listbox(
                list_frame, selectmode="extended", exportselection=False,
                yscrollcommand=scrollbar.set,
            )
            self.folders.pack(fill="both", expand=True)
            scrollbar.configure(command=self.folders.yview)
            controls = ttk.Frame(frame)
            controls.grid(row=2, column=0, sticky="ew", pady=(10, 0))
            ttk.Button(controls, text="Add folder…", command=self.add_folder).pack(side="left")
            ttk.Button(controls, text="Browse files…", command=self.add_files).pack(
                side="left", padx=(8, 0)
            )
            ttk.Button(
                controls, text="Remove selected", command=self.remove_selected
            ).pack(side="left", padx=(8, 0))
            actions = ttk.Frame(frame)
            actions.grid(row=3, column=0, sticky="ew", pady=(8, 0))
            ttk.Button(actions, text="Cancel", command=self.cancel).pack(side="right")
            ttk.Button(actions, text="Scan folders", command=self.accept).pack(
                side="right", padx=(0, 8)
            )
            size_dialog(self.window, content, vertical, horizontal, (600, 350), (420, 260))
            parent.wait_window(self.window)

        def add_folder(self) -> None:
            picker = MultiFolderPicker(self.window, self.initial_directory)
            for path in picker.selected_folders:
                self.add_item(path, "folder")
            if picker.selected_folders:
                self.initial_directory = picker.selected_folders[-1].parent

        def add_files(self) -> None:
            files = filedialog.askopenfilenames(
                parent=self.window, title="Browse for videos to scan",
                initialdir=self.initial_directory,
                filetypes=[
                    ("MP4, MOV, and MKV video files",
                     "*.[mM][pP]4 *.[mM][oO][vV] *.[mM][kK][vV]")
                ],
            )
            invalid = [
                name for name in files
                if Path(name).suffix.lower() not in SCAN_VIDEO_EXTENSIONS
            ]
            if invalid:
                messagebox.showwarning(
                    "Only MP4, MOV, and MKV files",
                    "Only MP4, MOV, and MKV files can be added to this scan.",
                    parent=self.window,
                )
            for filename in files:
                path = Path(filename).expanduser().resolve()
                if path.suffix.lower() not in SCAN_VIDEO_EXTENSIONS:
                    continue
                self.initial_directory = path.parent
                self.add_item(path, "file")

        def add_item(self, path: Path, kind: str) -> None:
            value = str(path)
            if value not in self.items:
                self.items[value] = kind
                self.folders.insert("end", value)

        def remove_selected(self) -> None:
            for index in reversed(self.folders.curselection()):
                self.items.pop(self.folders.get(index))
                self.folders.delete(index)

        def accept(self) -> None:
            if not self.items:
                messagebox.showinfo(
                    "Choose videos or folders", "Add at least one video or folder to scan.",
                    parent=self.window,
                )
                return
            self.selected_folders = [
                Path(path) for path, kind in self.items.items() if kind == "folder"
            ]
            self.selected_files = [
                Path(path) for path, kind in self.items.items() if kind == "file"
            ]
            self.window.destroy()

        def cancel(self) -> None:
            self.window.destroy()

    class VideoPicker:
        def __init__(
            self, parent: tk.Tk, title: str, initial_directory: Path
        ) -> None:
            self.selected_paths: list[str] = []
            self.items: dict[str, Path] = {}
            self.selected_items: set[str] = set()
            self.selected_file_paths: list[Path] = []
            self.thumbnail_errors: dict[Path, str] = {}
            self.thumbnail_photos: dict[str, tk.PhotoImage] = {}
            self.preview_photo: tk.PhotoImage | None = None
            self.preview_path: Path | None = None
            self.preview_selected_count = 0
            self.directory_generation = 0
            self.thumbnail_results: queue.Queue[
                tuple[int, str, Future[bytes]]
            ] = queue.Queue()
            self.thumbnail_futures: set[Future[bytes]] = set()
            self.thumbnail_executor = ThreadPoolExecutor(
                max_workers=2, thread_name_prefix="reeltag-thumbnails"
            )
            self.thumbnail_poll_id: str | None = None
            self.is_open = True

            self.window = tk.Toplevel(parent)
            self.window.title(title)
            self.window.transient(parent)
            self.window.configure(background=palette["background"])
            self.window.grab_set()
            self.window.protocol("WM_DELETE_WINDOW", self.cancel)

            content, vertical, horizontal = scrollable_dialog(self.window)
            location = ttk.Frame(content, padding=(16, 16, 16, 10))
            location.pack(fill="x")
            ttk.Label(location, text="Folder").pack(side="left", padx=(0, 8))
            self.directory = tk.StringVar(value=str(initial_directory))
            self.directory_entry = ttk.Entry(location, textvariable=self.directory)
            self.directory_entry.pack(side="left", fill="x", expand=True, padx=(0, 8))
            self.directory_entry.bind("<Return>", lambda _event: self.load_directory())
            ttk.Button(location, text="Go", command=self.load_directory).pack(
                side="left"
            )
            ttk.Button(
                location, text="Browse…", command=self.browse_directory
            ).pack(side="left", padx=(8, 0))
            ttk.Button(location, text="Up", command=self.go_up).pack(
                side="left", padx=(8, 0)
            )

            search = ttk.Frame(content, padding=(16, 0, 16, 10))
            search.pack(fill="x")
            ttk.Label(search, text="File name").pack(side="left", padx=(0, 8))
            self.filename_search = tk.StringVar()
            ttk.Entry(search, textvariable=self.filename_search).pack(
                side="left", fill="x", expand=True
            )
            self.filename_search.trace_add("write", self.filter_files)

            body = ttk.Frame(content, padding=(16, 0, 16, 10))
            body.pack(fill="both", expand=True)
            list_frame = ttk.Frame(body)
            list_frame.pack(side="left", fill="both", expand=True)
            list_controls = ttk.Frame(list_frame)
            list_controls.pack(fill="x", pady=(0, 6))
            ttk.Label(
                list_controls,
                text="Click a row or circle to select",
                style="Muted.TLabel",
            ).pack(side="left")
            self.select_all_text = tk.StringVar(value="Select all")
            ttk.Button(
                list_controls,
                textvariable=self.select_all_text,
                command=self.toggle_select_all,
            ).pack(side="right")
            ttk.Button(
                list_controls, text="Clear", command=self.clear_videos
            ).pack(side="right", padx=(0, 8))
            ttk.Button(
                list_controls,
                text="Remove selected videos",
                command=self.remove_selected_videos,
            ).pack(side="right", padx=(0, 8))

            self.placeholder_photo = tk.PhotoImage(
                master=self.window, width=80, height=45
            )
            self.placeholder_photo.put(
                palette["surface_active"], to=(0, 0, 80, 45)
            )
            self.files = ttk.Treeview(
                list_frame,
                columns=("selected", "kind"),
                show=("tree", "headings"),
                selectmode="none",
                style="Picker.Treeview",
            )
            self.files.heading("#0", text="Video files")
            self.files.heading("selected", text="Select")
            self.files.heading("kind", text="Type")
            self.files.column("#0", width=300, minwidth=180)
            self.files.column("selected", width=58, minwidth=58, anchor="center")
            self.files.column("kind", width=90, minwidth=70, anchor="center")
            self.files.tag_configure("picked", background=palette["selection"])
            file_scrollbar = ttk.Scrollbar(
                list_frame, orient="vertical", command=self.files.yview
            )
            self.files.configure(yscrollcommand=file_scrollbar.set)
            file_scrollbar.pack(side="right", fill="y")
            self.files.pack(side="left", fill="both", expand=True)
            self.files.bind("<Button-1>", self.toggle_clicked_item)

            preview = ttk.Frame(body, padding=(16, 8), style="Surface.TFrame")
            preview.pack(side="right", fill="y", padx=(14, 0))
            ttk.Label(preview, text="Preview").pack(anchor="w", pady=(0, 8))
            self.preview_image = ttk.Label(
                preview,
                text="Select a video",
                anchor="center",
                justify="center",
                width=38,
            )
            self.preview_image.pack(fill="x")
            self.preview_details = ttk.Label(
                preview, text="", style="Muted.TLabel", wraplength=250
            )
            self.preview_details.pack(anchor="w", fill="x", pady=(10, 0))
            ttk.Label(
                preview, text="Selected videos", style="Muted.TLabel"
            ).pack(anchor="w", pady=(18, 6))
            selected_frame = ttk.Frame(preview)
            selected_frame.pack(fill="both", expand=True)
            self.selected_files = tk.Listbox(
                selected_frame,
                height=8,
                width=34,
                selectmode="browse",
                exportselection=False,
                background=palette["field"],
                foreground=palette["foreground"],
                selectbackground=palette["selection"],
                selectforeground=palette["selection_foreground"],
                highlightbackground=palette["border"],
                highlightcolor=palette["accent"],
                relief="flat",
                activestyle="none",
            )
            selected_scrollbar = ttk.Scrollbar(
                selected_frame, orient="vertical", command=self.selected_files.yview
            )
            self.selected_files.configure(yscrollcommand=selected_scrollbar.set)
            self.selected_files.pack(side="left", fill="both", expand=True)
            selected_scrollbar.pack(side="right", fill="y")
            self.selected_files.bind(
                "<<ListboxSelect>>", self.show_highlighted_preview
            )

            footer = ttk.Frame(content, padding=(16, 8, 16, 16))
            footer.pack(fill="x")
            self.selection_status = tk.StringVar(value="Select one or more videos.")
            ttk.Label(
                footer, textvariable=self.selection_status, style="Muted.TLabel"
            ).pack(side="left", fill="x", expand=True)
            ttk.Button(footer, text="Cancel", command=self.cancel).pack(
                side="right", padx=(8, 0)
            )
            ttk.Button(
                footer,
                text="Choose selected",
                command=self.accept,
                style="Primary.TButton",
            ).pack(side="right")

            self.load_directory()
            size_dialog(self.window, content, vertical, horizontal, (900, 560), (700, 420))
            self.schedule_thumbnail_poll()
            parent.wait_window(self.window)

        def load_directory(self, paths: list[Path] | None = None) -> None:
            directory = Path(self.directory.get()).expanduser()
            if not directory.is_dir():
                messagebox.showerror(
                    "Folder not found",
                    f"That folder does not exist:\n{directory}",
                    parent=self.window,
                )
                return

            try:
                paths = sorted(
                    (
                        path for path in (
                            paths if paths is not None else directory.iterdir()
                        )
                        if path.is_file() and path.suffix.lower() in VIDEO_EXTENSIONS
                    ),
                    key=lambda path: path.name.casefold(),
                )
            except OSError as error:
                messagebox.showerror(
                    "Could not read folder", str(error), parent=self.window
                )
                return

            self.directory_generation += 1
            generation = self.directory_generation
            for future in self.thumbnail_futures:
                future.cancel()
            self.thumbnail_futures.clear()
            self.files.delete(*self.files.get_children())
            self.items.clear()
            self.selected_items.clear()
            self.selected_file_paths = []
            self.thumbnail_errors.clear()
            self.thumbnail_photos.clear()
            self.selected_files.delete(0, "end")
            self.clear_preview("Select a video")
            self.select_all_text.set("Select all")
            self.directory.set(str(directory.resolve()))
            for index, path in enumerate(paths):
                item_id = f"video-{generation}-{index}"
                self.items[item_id] = path
                self.files.insert(
                    "",
                    "end",
                    iid=item_id,
                    text=path.name,
                    image=self.placeholder_photo,
                    values=("○", path.suffix.lower().lstrip(".").upper()),
                )
                future = self.thumbnail_executor.submit(
                    generate_video_thumbnail, str(path)
                )
                self.thumbnail_futures.add(future)
                future.add_done_callback(
                    lambda completed, item=item_id, current=generation: (
                        self.thumbnail_results.put((current, item, completed))
                    )
                )
            self.filter_files()
            self.schedule_thumbnail_poll()

        def filter_files(self, *_args: object) -> None:
            query = self.filename_search.get().strip().casefold()
            for item_id, path in self.items.items():
                if query in path.name.casefold():
                    self.files.move(item_id, "", "end")
                else:
                    self.files.detach(item_id)
            self.update_selection_status()

        def update_selection_status(self) -> None:
            visible = self.files.get_children()
            all_visible_selected = bool(visible) and all(
                item_id in self.selected_items for item_id in visible
            )
            self.select_all_text.set(
                "Deselect all" if all_visible_selected else "Select all"
            )
            self.selection_status.set(
                f"{len(visible)} video(s) shown; "
                f"{len(self.selected_items)} selected."
            )

        def browse_directory(self) -> None:
            picker = VideoFolderPicker(
                self.window, Path(self.directory.get()).expanduser()
            )
            if picker.chosen_files:
                self.directory.set(str(picker.directory))
                self.load_directory(picker.chosen_files)
            elif picker.selected_directory:
                self.directory.set(str(picker.selected_directory))
                self.load_directory()

        def go_up(self) -> None:
            current = Path(self.directory.get())
            if current.parent != current:
                self.directory.set(str(current.parent))
                self.load_directory()

        def clear_preview(self, message: str) -> None:
            self.preview_photo = None
            self.preview_path = None
            self.preview_selected_count = 0
            self.preview_image.configure(image="", text=message)
            self.preview_details.configure(text="")

        def toggle_clicked_item(self, event: tk.Event[tk.Misc]) -> str:
            item_id = self.files.identify_row(event.y)
            if item_id in self.items:
                if item_id in self.selected_items:
                    self.selected_items.remove(item_id)
                    preferred_item = None
                else:
                    self.selected_items.add(item_id)
                    preferred_item = item_id
                self.refresh_selection(preferred_item)
            return "break"

        def toggle_select_all(self) -> None:
            visible = set(self.files.get_children())
            if visible and visible.issubset(self.selected_items):
                self.selected_items.difference_update(visible)
            else:
                self.selected_items.update(visible)
            self.refresh_selection()

        def remove_selected_videos(self) -> None:
            self.remove_videos(set(self.selected_items))

        def clear_videos(self) -> None:
            self.remove_videos(set(self.items))

        def remove_videos(self, item_ids: set[str]) -> None:
            for item_id in item_ids:
                path = self.items.pop(item_id, None)
                if path is None:
                    continue
                self.files.delete(item_id)
                self.selected_items.discard(item_id)
                self.thumbnail_photos.pop(item_id, None)
                self.thumbnail_errors.pop(path, None)
            self.refresh_selection()

        def refresh_selection(self, preferred_item: str | None = None) -> None:
            for item_id in self.items:
                selected = item_id in self.selected_items
                self.files.set(item_id, "selected", "●" if selected else "○")
                self.files.item(item_id, tags=("picked",) if selected else ())

            selected_item_ids = [
                item_id for item_id in self.items if item_id in self.selected_items
            ]
            selected = [self.items[item_id] for item_id in selected_item_ids]
            self.selected_file_paths = selected
            self.selected_files.delete(0, "end")
            for path in selected:
                self.selected_files.insert("end", path.name)

            self.update_selection_status()
            if not selected:
                self.clear_preview("Select a video")
                return

            preview_index = (
                selected_item_ids.index(preferred_item)
                if preferred_item in selected_item_ids
                else 0
            )
            self.selected_files.selection_set(preview_index)
            self.selected_files.see(preview_index)
            self.show_preview_for_path(selected[preview_index], len(selected))

        def show_highlighted_preview(self, _event: object = None) -> None:
            selection = self.selected_files.curselection()
            if not selection:
                return
            path = self.selected_file_paths[selection[0]]
            self.show_preview_for_path(path, len(self.selected_file_paths))

        def show_preview_for_path(self, path: Path, selected_count: int) -> None:
            self.preview_path = path
            self.preview_selected_count = selected_count
            self.update_preview()

        def update_preview(self) -> None:
            path = self.preview_path
            if path is None:
                self.clear_preview("Select a video")
                return

            details = (
                f"{path.name}\n{path.parent}\n\n"
                f"{self.preview_selected_count} video(s) selected."
            )
            item_id = next(
                (item for item, item_path in self.items.items() if item_path == path),
                None,
            )
            photo = self.thumbnail_photos.get(item_id) if item_id else None
            if photo is None:
                error = self.thumbnail_errors.get(path)
                self.preview_photo = None
                self.preview_image.configure(
                    image="",
                    text=(
                        f"Thumbnail unavailable\n{error}"
                        if error
                        else "Loading thumbnail…"
                    ),
                )
                self.preview_details.configure(text=details)
                return

            try:
                self.preview_photo = photo
                self.preview_image.configure(image=photo, text="")
                self.preview_details.configure(text=details)
            except tk.TclError as error:
                self.thumbnail_errors[path] = str(error)
                self.preview_photo = None
                self.preview_image.configure(
                    image="", text=f"Thumbnail unavailable\n{error}"
                )
                self.preview_details.configure(text=details)

        def schedule_thumbnail_poll(self) -> None:
            if (
                self.is_open
                and self.thumbnail_futures
                and self.thumbnail_poll_id is None
            ):
                self.thumbnail_poll_id = self.window.after(
                    100, self.poll_thumbnail_results
                )

        def poll_thumbnail_results(self) -> None:
            self.thumbnail_poll_id = None
            if not self.is_open:
                return
            while True:
                try:
                    generation, item_id, future = self.thumbnail_results.get_nowait()
                except queue.Empty:
                    break
                self.thumbnail_futures.discard(future)
                if generation != self.directory_generation or item_id not in self.items:
                    continue
                path = self.items[item_id]
                try:
                    thumbnail_data = future.result()
                    photo = tk.PhotoImage(
                        master=self.window,
                        data=base64.b64encode(thumbnail_data).decode("ascii"),
                    )
                    photo = photo.subsample(4, 4)
                except (OSError, RuntimeError, tk.TclError) as error:
                    self.thumbnail_errors[path] = str(error)
                    if path == self.preview_path:
                        self.update_preview()
                    continue
                self.thumbnail_photos[item_id] = photo
                self.files.item(item_id, image=photo)
                if path == self.preview_path:
                    self.update_preview()
            self.schedule_thumbnail_poll()

        def accept(self) -> None:
            self.selected_paths = [
                str(self.items[item])
                for item in self.items
                if item in self.selected_items
            ]
            if not self.selected_paths:
                messagebox.showinfo(
                    "Select videos",
                    "Select one or more video files first.",
                    parent=self.window,
                )
                return
            self.close()
            self.window.destroy()

        def cancel(self) -> None:
            self.selected_paths = []
            self.close()
            self.window.destroy()

        def close(self) -> None:
            self.is_open = False
            if self.thumbnail_poll_id is not None:
                self.window.after_cancel(self.thumbnail_poll_id)
                self.thumbnail_poll_id = None
            for future in self.thumbnail_futures:
                future.cancel()
            self.thumbnail_executor.shutdown(wait=False, cancel_futures=True)

    class VideoTagsApp:
        def __init__(self, root: tk.Tk) -> None:
            self.root = root
            self.appearance_error = appearance_error
            self.current_video: str | None = None
            self.last_video_directory = Path.home()
            self.relink_stop = threading.Event()
            self.relink_executor = ThreadPoolExecutor(
                max_workers=1, thread_name_prefix="reeltag-relink"
            )
            self.relink_future: Future[RelinkResult] | None = None
            self.relink_poll_id: str | None = None
            self.relink_progress: queue.Queue[ScanProgress] = queue.Queue()
            self.relink_window: tk.Toplevel | None = None
            self.imported_paths: list[str] = []
            self.showing_unavailable = False
            self.result_thumbnail_generation = 0
            self.result_thumbnail_futures: set[Future[bytes]] = set()
            self.result_thumbnail_results: queue.Queue[
                tuple[int, str, str, Future[bytes]]
            ] = queue.Queue()
            self.result_thumbnail_poll_id: str | None = None
            self.result_thumbnail_executor = ThreadPoolExecutor(
                max_workers=2, thread_name_prefix="reeltag-result-thumbnails"
            )
            self.result_thumbnail_photos: dict[str, tk.PhotoImage] = {}
            self.result_duration_generation = 0
            self.result_duration_futures: set[Future[float]] = set()
            self.result_duration_results: queue.Queue[
                tuple[int, str, str, tuple[int, int], Future[float]]
            ] = queue.Queue()
            self.result_duration_poll_id: str | None = None
            self.result_duration_executor = ThreadPoolExecutor(
                max_workers=2, thread_name_prefix="reeltag-result-durations"
            )
            self.result_duration_cache: dict[str, tuple[int, int, float]] = {}
            self.result_durations: dict[str, float] = {}
            self.result_duration_errors: dict[str, str] = {}
            self.result_duration_pending = 0
            self.results_context_selection: tuple[str, ...] = ()
            self.player_processes: dict[str, subprocess.Popen[bytes]] = {}
            self._vlc_http_password: str | None = None
            self.player_by_label: dict[str, tuple[str, ...] | None] = {
                "System default": None
            }
            self.player_by_label.update(available_media_players())
            self.player_var = tk.StringVar(value="System default")
            root.title("Reeltag")
            root.configure(background=palette["background"])

            style = ttk.Style(root)
            if "clam" in style.theme_names():
                style.theme_use("clam")
            configure_app_styles(style)
            self.style = style
            self.interface_scale = 1.0
            self.scale_after_id: str | None = None
            self.resize_after_id: str | None = None
            self.scaled_padding_widgets: dict[
                tk.Misc, tuple[int, int, int, int] | tuple[int, int]
            ] = {}
            self.scaled_pack_widgets: dict[
                tk.Misc, dict[str, float | tuple[float, float]]
            ] = {}
            self.scaled_grid_widgets: dict[
                tk.Misc, dict[str, float | tuple[float, float]]
            ] = {}
            self.scaled_tree_columns: dict[
                ttk.Treeview, dict[str, tuple[int, int]]
            ] = {}

            viewport = tk.Canvas(
                root,
                background=palette["background"],
                highlightthickness=0,
                borderwidth=0,
            )
            horizontal_scrollbar = ttk.Scrollbar(
                root,
                orient="horizontal",
                command=viewport.xview,
            )
            horizontal_scrollbar.pack(side="bottom", fill="x")
            viewport.pack(side="left", fill="both", expand=True)
            vertical_scrollbar = ttk.Scrollbar(
                root,
                orient="vertical",
                command=viewport.yview,
            )
            vertical_scrollbar.pack(side="right", fill="y")
            viewport.configure(
                xscrollcommand=horizontal_scrollbar.set,
                yscrollcommand=vertical_scrollbar.set,
            )
            self.viewport = viewport
            page = ttk.Frame(viewport)
            page_window = viewport.create_window((0, 0), window=page, anchor="nw")

            def resize_page(_event: object = None) -> None:
                width = viewport.winfo_width()
                height = viewport.winfo_height()
                required_width = page.winfo_reqwidth()
                required_height = page.winfo_reqheight()
                viewport.itemconfigure(
                    page_window,
                    width=max(width, required_width),
                    height=max(height, required_height),
                )
                viewport.configure(
                    scrollregion=(
                        0,
                        0,
                        max(width, required_width),
                        max(height, required_height),
                    )
                )

            self.resize_page = resize_page
            viewport.bind("<Configure>", resize_page)
            page.bind("<Configure>", resize_page)
            viewport.bind(
                "<MouseWheel>",
                lambda event: viewport.yview_scroll(
                    -1 if event.delta > 0 else 1, "units"
                ),
            )
            viewport.bind(
                "<Button-4>",
                lambda _event: viewport.yview_scroll(-1, "units"),
            )
            viewport.bind(
                "<Button-5>",
                lambda _event: viewport.yview_scroll(1, "units"),
            )
            viewport.bind(
                "<Shift-MouseWheel>",
                lambda event: viewport.xview_scroll(
                    -1 if event.delta > 0 else 1, "units"
                ),
            )

            self.status = tk.StringVar()
            self.library_count = tk.StringVar(value="Library: 0 videos")
            shell = ttk.Frame(page)
            shell.pack(fill="both", expand=True)
            shell.grid_columnconfigure(0, minsize=178)
            shell.grid_columnconfigure(1, weight=1)
            shell.grid_rowconfigure(0, weight=1)

            sidebar = ttk.Frame(shell, padding=(14, 24), style="Sidebar.TFrame")
            sidebar.grid(row=0, column=0, sticky="ns")
            brand = ttk.Frame(sidebar, style="Sidebar.TFrame", padding=(8, 0, 8, 22))
            brand.pack(fill="x")
            ttk.Label(brand, text="RT", style="BrandMark.TLabel").pack(side="left")
            ttk.Label(brand, text=" Reeltag", style="Brand.TLabel").pack(side="left")

            navigation = ttk.Frame(sidebar, style="Sidebar.TFrame")
            navigation.pack(fill="x")
            ttk.Button(
                navigation,
                text="▦   Library",
                style="NavSelected.TButton",
                command=self.clear_search,
            ).pack(fill="x", pady=3)
            ttk.Button(
                navigation,
                text="+   Add videos",
                style="Nav.TButton",
                command=self.add_new_video,
            ).pack(fill="x", pady=3)
            ttk.Button(
                navigation,
                text="#   Tags",
                style="Nav.TButton",
                command=lambda: self.tag_entry.focus_set(),
            ).pack(fill="x", pady=3)
            ttk.Button(
                navigation,
                text="▶   Playlists",
                style="Nav.TButton",
                command=self.play_search_results,
            ).pack(fill="x", pady=3)
            ttk.Separator(navigation).pack(fill="x", padx=8, pady=18)
            ttk.Button(
                navigation,
                text="↻   Relink videos",
                style="Nav.TButton",
                command=self.scan_selected_videos,
            ).pack(fill="x", pady=3)
            ttk.Label(
                sidebar,
                textvariable=self.library_count,
                style="LibraryBadge.TLabel",
                anchor="center",
            ).pack(side="bottom", fill="x")

            main_area = ttk.Frame(shell, padding=(28, 24))
            main_area.grid(row=0, column=1, sticky="nsew")

            header = ttk.Frame(main_area)
            header.pack(fill="x", pady=(0, 20))
            heading = ttk.Frame(header)
            heading.pack(side="left", fill="x", expand=True)
            ttk.Label(
                heading,
                text="Your video library",
                style="PageTitle.TLabel",
            ).pack(anchor="w")
            ttk.Label(
                heading,
                text="Search, organize, and play your tagged videos.",
                style="Muted.TLabel",
            ).pack(anchor="w", pady=(6, 0))
            ttk.Button(
                header,
                text="+ Add videos",
                command=self.add_new_video,
                style="Primary.TButton",
            ).pack(side="right")

            search_card = ttk.Frame(main_area, padding=16, style="Card.TFrame")
            search_card.pack(fill="x", pady=(0, 12))
            search_title = ttk.Frame(search_card, style="CardInner.TFrame")
            search_title.pack(fill="x", pady=(0, 12))
            ttk.Label(
                search_title,
                text="Find videos",
                style="CardTitle.TLabel",
            ).pack(side="left")
            ttk.Label(
                search_title,
                text="Local library",
                style="StatusBadge.TLabel",
            ).pack(side="right")
            search_controls = ttk.Frame(search_card, style="CardInner.TFrame")
            search_controls.pack(fill="x")
            search_controls.grid_columnconfigure(1, weight=1)
            ttk.Label(
                search_controls,
                text="Search category",
                style="CardTitle.TLabel",
            ).grid(row=0, column=0, sticky="w", padx=(0, 8))
            self.category_var = tk.StringVar(value="All categories")
            self.category_picker = ttk.Combobox(
                search_controls,
                textvariable=self.category_var,
                values=["All categories"],
                width=20,
            )
            self.category_picker.grid(row=1, column=0, sticky="ew", padx=(0, 10))
            self.category_picker.bind("<<ComboboxSelected>>", self.on_category_changed)
            self.category_picker.bind("<Return>", lambda _event: self.refresh())
            ttk.Label(
                search_controls,
                text="Search tags",
                style="CardTitle.TLabel",
            ).grid(row=0, column=1, sticky="w")
            self.query = tk.StringVar()
            self.search_entry = ttk.Combobox(
                search_controls,
                textvariable=self.query,
                width=32,
            )
            self.search_entry.grid(row=1, column=1, sticky="ew", padx=(0, 10))
            self.search_entry.bind("<Return>", lambda _event: self.refresh())
            self.search_entry.bind(
                "<<ComboboxSelected>>", lambda _event: self.refresh()
            )
            ttk.Button(
                search_controls,
                text="Search",
                command=self.refresh,
                style="Primary.TButton",
            ).grid(row=1, column=2, padx=(0, 8))
            ttk.Button(
                search_controls, text="Clear", command=self.clear_search
            ).grid(row=1, column=3)
            ttk.Label(
                search_card,
                text=(
                    "Search category names from video parent folders, "
                    "for example boy or teen. "
                    "Separate tags with commas for any match; use AND to require all tags."
                ),
                style="CardMuted.TLabel",
                anchor="w",
                justify="left",
            ).pack(fill="x", pady=(10, 0))

            actions = ttk.Frame(main_area)
            actions.pack(fill="x", pady=(0, 12))
            ttk.Label(
                actions,
                text="Library actions",
                style="Muted.TLabel",
            ).pack(anchor="w", pady=(0, 8))
            action_controls = ttk.Frame(actions)
            action_controls.pack(fill="x")
            ttk.Button(
                action_controls,
                text="Shuffle",
                command=self.shuffle_search_results,
                style="Compact.TButton",
            ).pack(side="left")
            ttk.Button(
                action_controls,
                text="Play all",
                command=self.play_search_results,
                style="Compact.TButton",
            ).pack(side="left", padx=8)
            ttk.Button(
                action_controls,
                text="Add to playlist",
                command=self.add_results_to_playlist,
                style="Compact.TButton",
            ).pack(side="left")
            ttk.Button(
                action_controls,
                text="Relink videos",
                command=self.scan_selected_videos,
                style="Compact.TButton",
            ).pack(side="left", padx=8)
            ttk.Button(
                action_controls,
                text="Clear selection",
                command=self.clear_video_selection,
                style="Compact.TButton",
            ).pack(side="left")

            player_controls = ttk.Frame(actions)
            player_controls.pack(anchor="w", pady=(12, 0))
            ttk.Label(
                player_controls,
                text="Media player:",
            ).pack(side="left")
            player_choices = list(self.player_by_label)
            self.player_picker = ttk.Combobox(
                player_controls,
                textvariable=self.player_var,
                values=player_choices,
                state="readonly",
                width=20,
            )
            self.player_picker.pack(side="left", padx=(6, 8))
            self.player_picker.bind("<<ComboboxSelected>>", self.on_player_changed)
            ttk.Button(
                player_controls,
                text="Choose other…",
                command=self.choose_player,
                style="Compact.TButton",
            ).pack(side="left")
            if len(player_choices) == 1:
                ttk.Label(
                    player_controls,
                    text="Install a media player to select it here.",
                    style="Muted.TLabel",
                ).pack(side="left", padx=8)

            tagging = ttk.Frame(main_area, padding=16, style="Card.TFrame")
            tagging.pack(fill="x", pady=(0, 12))
            tagging_title = ttk.Frame(tagging, style="CardInner.TFrame")
            tagging_title.pack(fill="x")
            ttk.Label(
                tagging_title,
                text="Quick tagging",
                style="CardTitle.TLabel",
            ).pack(side="left")
            self.selection_badge = tk.StringVar(value="No selection")
            ttk.Label(
                tagging_title,
                textvariable=self.selection_badge,
                style="WarningBadge.TLabel",
            ).pack(side="right")
            self.current_video_label = tk.StringVar(value="Current video: none")
            ttk.Label(
                tagging,
                textvariable=self.current_video_label,
                style="CardMuted.TLabel",
            ).pack(anchor="w", pady=(4, 10))
            tag_controls = ttk.Frame(tagging, style="CardInner.TFrame")
            tag_controls.pack(fill="x")
            self.new_tags = tk.StringVar()
            self.tag_entry = ttk.Entry(
                tag_controls,
                textvariable=self.new_tags,
                width=36,
            )
            self.tag_entry.pack(side="left", fill="x", expand=True, padx=(0, 8))
            self.tag_entry.bind("<Return>", lambda _event: self.add_tags_to_current())
            self.tag_actions_button = ttk.Button(
                tag_controls,
                text="Tag actions ▾",
                command=self.show_tag_actions_menu,
            )
            self.tag_actions_button.pack(side="left")
            self.tag_actions_menu = tk.Menu(
                self.root,
                tearoff=False,
                background=palette["surface"],
                foreground=palette["foreground"],
                activebackground=palette["selection"],
                activeforeground=palette["selection_foreground"],
                borderwidth=0,
                font=("Sans", 8),
            )
            self.tag_actions_menu.add_command(
                label="Add tag to video", command=self.add_tags_to_target
            )
            self.tag_actions_menu.add_command(
                label="Remove tag from video", command=self.remove_tags_from_target
            )
            self.tag_actions_menu.add_command(
                label="Edit video tags", command=self.edit_video_tags
            )

            content = ttk.Frame(main_area)
            content.pack(fill="both", expand=True)
            self.results_frame = ttk.Frame(content, padding=16, style="Card.TFrame")
            self.results_summary = tk.StringVar(value="Results: 0 videos")
            results_title = ttk.Frame(self.results_frame, style="CardInner.TFrame")
            results_title.pack(fill="x", pady=(0, 10))
            ttk.Label(
                results_title,
                text="Search results",
                style="CardTitle.TLabel",
            ).pack(side="left")
            ttk.Label(
                results_title,
                textvariable=self.results_summary,
                style="CardMuted.TLabel",
            ).pack(side="right")
            results_table = ttk.Frame(self.results_frame, style="CardInner.TFrame")
            results_table.pack(fill="both", expand=True)
            self.results = ttk.Treeview(
                results_table,
                columns=("video", "tags", "location"),
                show=("tree", "headings"),
                selectmode="extended",
                height=3,
            )
            self.results.heading("#0", text="Preview", anchor="center")
            self.results.heading("video", text="Video")
            self.results.heading("tags", text="Tags")
            self.results.heading("location", text="Location status")
            self.results.column("#0", width=92, minwidth=88, stretch=False, anchor="center")
            self.results.heading("video", anchor="w")
            self.results.heading("tags", anchor="w")
            self.results.heading("location", anchor="w")
            self.results.column("video", width=420, minwidth=180, anchor="w")
            self.results.column("tags", width=220, minwidth=120, anchor="w")
            self.results.column("location", width=140, minwidth=100, anchor="w")
            self.results.tag_configure(
                "unavailable", background=palette["warning_surface"]
            )
            scrollbar = ttk.Scrollbar(
                results_table, orient="vertical", command=self.results.yview
            )
            self.results_scrollbar = scrollbar
            self.results.configure(yscrollcommand=scrollbar.set)
            self.results_scrollbar.pack(side="right", fill="y")
            self.results.pack(side="left", fill="both", expand=True)
            self.results.bind("<Double-1>", lambda _event: self.open_selected())
            self.results.bind("<<TreeviewSelect>>", self.on_video_selected)
            self.results.bind("<ButtonRelease-3>", self.show_results_context_menu)

            self.results_menu = tk.Menu(
                self.root,
                tearoff=False,
                background=palette["surface"],
                foreground=palette["foreground"],
                activebackground=palette["selection"],
                activeforeground=palette["selection_foreground"],
                borderwidth=0,
                font=("Sans", 8),
            )
            self.results_menu.add_command(
                label="Add selected to playlist",
                command=self.add_context_selected_to_playlist,
            )
            self.results_menu.add_separator()
            self.results_menu.add_command(
                label="Remove from playlist",
                command=self.remove_context_video_from_playlist,
            )
            self.results_menu.add_command(
                label="Cancel",
                command=self.cancel_results_context_menu,
            )
            self.results_menu.add_command(
                label="Remove from library",
                command=self.remove_context_video_from_library,
            )

            status_bar = ttk.Frame(main_area)
            status_bar.pack(fill="x")
            ttk.Label(
                status_bar,
                textvariable=self.status,
                style="Muted.TLabel",
            ).pack(side="left", fill="x", expand=True, pady=(14, 0))
            self.bridge_badge_text = tk.StringVar(value="Starting bridge")
            self.bridge_badge = ttk.Label(
                status_bar,
                textvariable=self.bridge_badge_text,
                style="WarningBadge.TLabel",
            )
            self.bridge_badge.pack(side="right", padx=(12, 0), pady=(9, 0))
            self.dark_mode = tk.BooleanVar(value=dark_mode_enabled)
            self.dark_mode_label = tk.StringVar(
                value=f"Dark mode: {'On' if dark_mode_enabled else 'Off'}"
            )
            ttk.Checkbutton(
                status_bar,
                textvariable=self.dark_mode_label,
                variable=self.dark_mode,
                command=self.toggle_dark_mode,
            ).pack(side="right", padx=(16, 0), pady=(8, 0))
            self.bridge_error: str | None = None
            try:
                self.bridge = LiveTagBridge()

                def refresh_after_live_tag(_path: str) -> None:
                    root.after(0, self.refresh)

                self.bridge.tagged_callback = refresh_after_live_tag
                threading.Thread(
                    target=self.bridge.serve_forever,
                    name="live-tag-bridge",
                    daemon=True,
                ).start()
                self.bridge_badge_text.set("Bridge ready")
                self.bridge_badge.configure(style="StatusBadge.TLabel")
            except OSError as error:
                self.bridge = None
                self.bridge_error = f"Live tag bridge unavailable: {error}"
                self.bridge_badge_text.set("Bridge offline")
                self.bridge_badge.configure(style="WarningBadge.TLabel")
            root.protocol("WM_DELETE_WINDOW", self.close)
            self.results_frame.pack(fill="both", expand=True)
            root.update_idletasks()
            size_window(
                root, MAIN_WINDOW_SIZE, (600, 400),
                (
                    page.winfo_reqwidth() + vertical_scrollbar.winfo_reqwidth() + 16,
                    page.winfo_reqheight() + horizontal_scrollbar.winfo_reqheight() + 32,
                ),
                screen_margin=20,
                fit_content=False,
            )
            self.initialize_interface_scaling()
            self.refresh()

        @staticmethod
        def scaled_value(value: object, scale: float) -> float | tuple[float, float]:
            raw = str(value)
            parts = raw.split()
            if len(parts) > 1:
                return tuple(max(0, float(part) * scale) for part in parts)
            return max(0, float(raw) * scale)

        @staticmethod
        def padding_values(value: object) -> tuple[int, int, int, int] | tuple[int, int]:
            parts = [int(part) for part in str(value).split()]
            if len(parts) == 1:
                return (parts[0], parts[0])
            if len(parts) == 2:
                return (parts[0], parts[1])
            if len(parts) == 3:
                return (parts[0], parts[1], parts[2], parts[1])
            if len(parts) >= 4:
                return (parts[0], parts[1], parts[2], parts[3])
            return (0, 0)

        def initialize_interface_scaling(self) -> None:
            def inspect(widget: tk.Misc) -> None:
                try:
                    padding = self.padding_values(widget.cget("padding"))
                    if any(padding):
                        self.scaled_padding_widgets[widget] = padding
                except (tk.TclError, ValueError):
                    pass

                try:
                    manager = widget.winfo_manager()
                    if manager == "pack":
                        info = widget.pack_info()
                        self.scaled_pack_widgets[widget] = {
                            option: self.scaled_value(info[option], 1.0)
                            for option in ("padx", "pady", "ipadx", "ipady")
                        }
                    elif manager == "grid":
                        info = widget.grid_info()
                        self.scaled_grid_widgets[widget] = {
                            option: self.scaled_value(info[option], 1.0)
                            for option in ("padx", "pady", "ipadx", "ipady")
                        }
                except (KeyError, tk.TclError, ValueError):
                    pass

                if isinstance(widget, ttk.Treeview):
                    columns: dict[str, tuple[int, int]] = {}
                    for column in ("#0", *widget.cget("columns")):
                        width = int(widget.column(column, "width"))
                        minwidth = int(widget.column(column, "minwidth"))
                        columns[column] = (width, minwidth)
                    self.scaled_tree_columns[widget] = columns

                for child in widget.winfo_children():
                    inspect(child)

            inspect(self.root)
            self.root.bind("<Configure>", self.schedule_interface_scaling, add="+")
            self.apply_interface_scale()

        def schedule_interface_scaling(self, _event: object = None) -> None:
            if self.scale_after_id is not None:
                self.root.after_cancel(self.scale_after_id)
            self.scale_after_id = self.root.after(60, self.apply_interface_scale)

        def schedule_page_resize(self) -> None:
            if self.resize_after_id is not None:
                self.root.after_cancel(self.resize_after_id)

            def resize() -> None:
                self.resize_after_id = None
                self.resize_page()

            self.resize_after_id = self.root.after_idle(resize)

        def apply_interface_scale(self) -> None:
            self.scale_after_id = None
            width = max(1, self.root.winfo_width())
            height = max(1, self.root.winfo_height())
            scale = max(
                0.35,
                min(
                    2.0,
                    min(width / MAIN_WINDOW_SIZE[0], height / MAIN_WINDOW_SIZE[1]),
                ),
            )
            if abs(scale - self.interface_scale) < 0.015:
                return
            self.interface_scale = scale
            configure_app_styles(self.style, scale)

            for widget, base_padding in self.scaled_padding_widgets.items():
                try:
                    widget.configure(
                        padding=tuple(max(0, round(value * scale)) for value in base_padding)
                    )
                except tk.TclError:
                    continue
            for widget, options in self.scaled_pack_widgets.items():
                try:
                    widget.pack_configure(
                        **{
                            option: (
                                tuple(round(item * scale) for item in value)
                                if isinstance(value, tuple)
                                else round(value * scale)
                            )
                            for option, value in options.items()
                        }
                    )
                except tk.TclError:
                    continue
            for widget, options in self.scaled_grid_widgets.items():
                try:
                    widget.grid_configure(
                        **{
                            option: (
                                tuple(round(item * scale) for item in value)
                                if isinstance(value, tuple)
                                else round(value * scale)
                            )
                            for option, value in options.items()
                        }
                    )
                except tk.TclError:
                    continue
            for tree, columns in self.scaled_tree_columns.items():
                for column, (width, minwidth) in columns.items():
                    try:
                        tree.column(
                            column,
                            width=max(1, round(width * scale)),
                            minwidth=max(1, round(minwidth * scale)),
                        )
                    except tk.TclError:
                        break
            font_size = max(1, round(8 * scale))
            self.tag_actions_menu.configure(font=("Sans", font_size))
            self.results_menu.configure(font=("Sans", font_size))

        def on_player_changed(self, _event: object = None) -> None:
            self.player_picker.selection_clear()

        def toggle_dark_mode(self) -> None:
            enabled = self.dark_mode.get()
            palette.clear()
            palette.update(dark_palette if enabled else light_palette)
            configure_app_styles(self.style, self.interface_scale)
            self.root.configure(background=palette["background"])
            self.dark_mode_label.set(f"Dark mode: {'On' if enabled else 'Off'}")
            self.results.tag_configure(
                "unavailable", background=palette["warning_surface"]
            )

            def refresh_widgets(widget: tk.Misc) -> None:
                for child in widget.winfo_children():
                    if isinstance(child, tk.Canvas):
                        child.configure(background=palette["background"])
                    elif isinstance(child, tk.Listbox):
                        child.configure(
                            background=palette["field"],
                            foreground=palette["foreground"],
                            selectbackground=palette["selection"],
                            selectforeground=palette["selection_foreground"],
                            highlightbackground=palette["border"],
                            highlightcolor=palette["accent"],
                        )
                    elif isinstance(child, tk.Label):
                        child.configure(
                            background=palette["background"],
                            foreground=palette["foreground"],
                        )
                    refresh_widgets(child)

            refresh_widgets(self.root)
            for menu in (self.tag_actions_menu, self.results_menu):
                menu.configure(
                    background=palette["surface"],
                    foreground=palette["foreground"],
                    activebackground=palette["selection"],
                    activeforeground=palette["selection_foreground"],
                )
            if self.relink_window is not None:
                self.relink_window.configure(background=palette["background"])
            try:
                save_dark_mode_preference(enabled)
                self.appearance_error = ""
                self.status.set(
                    f"Dark mode {'enabled' if enabled else 'disabled'}; "
                    "preference saved."
                )
            except RuntimeError as error:
                self.appearance_error = str(error)
                self.status.set(self.appearance_error)
                messagebox.showwarning(
                    "Appearance preference not saved",
                    self.appearance_error,
                    parent=self.root,
                )

        def show_tag_actions_menu(self) -> None:
            button = self.tag_actions_button
            try:
                self.tag_actions_menu.tk_popup(
                    button.winfo_rootx(), button.winfo_rooty() + button.winfo_height()
                )
            finally:
                self.tag_actions_menu.grab_release()

        def choose_player(self) -> None:
            path = filedialog.askopenfilename(
                parent=self.root,
                title="Choose a media player executable",
                filetypes=[("Applications", "*"), ("All files", "*")],
            )
            if not path:
                return
            if not os.access(path, os.X_OK):
                messagebox.showerror(
                    "Not an executable", "Choose an executable media player file."
                )
                return
            label = f"Custom: {Path(path).name}"
            self.player_by_label[label] = (path,)
            self.player_picker.configure(
                values=[*self.player_by_label]
            )
            self.player_var.set(label)
            self.status.set(f"Using media player: {path}")

        def refresh(self) -> None:
            search_term = self.query.get().strip()
            selected_category = self.category_var.get().strip()
            category = (
                ""
                if selected_category.casefold() == "all categories"
                else selected_category
            )
            if search_term or category:
                self.showing_unavailable = False
            self.result_thumbnail_generation += 1
            generation = self.result_thumbnail_generation
            for future in self.result_thumbnail_futures:
                future.cancel()
            self.result_thumbnail_futures.clear()
            self.result_thumbnail_photos.clear()
            self.result_duration_generation += 1
            duration_generation = self.result_duration_generation
            for future in self.result_duration_futures:
                future.cancel()
            self.result_duration_futures.clear()
            self.result_durations.clear()
            self.result_duration_errors.clear()
            self.result_duration_pending = 0
            self.results.delete(*self.results.get_children())
            self.results_frame.pack(fill="both", expand=True)
            self.schedule_page_resize()

            try:
                initialize_database()
                library_count = get_library_video_count(DB_PATH)
                categories = get_video_categories(DB_PATH)
                self.category_picker.configure(
                    values=["All categories", *categories]
                )
                self.search_entry.configure(values=get_category_tags(DB_PATH, category))
                if self.showing_unavailable:
                    unavailable = get_unavailable_videos(DB_PATH)
                    videos = filter_videos_by_category(
                        [(path, tags) for path, tags, _ in unavailable], category
                    )
                    location_status = {path: status for path, _, status in unavailable}
                elif search_term or category:
                    videos = search_videos(DB_PATH, search_term, category)
                elif self.imported_paths:
                    videos = filter_videos_by_category(
                        get_videos_by_paths(DB_PATH, self.imported_paths), category
                    )
                else:
                    videos = []
                if not self.showing_unavailable:
                    location_status = {}
            except (OSError, sqlite3.Error, RuntimeError) as error:
                self.status.set(str(error))
                return

            self.library_count.set(
                f"Library: {library_count} video"
                f"{'' if library_count == 1 else 's'}"
            )

            for path, tags in videos:
                item_id = self.results.insert(
                    "",
                    "end",
                    values=(path, tags, location_status.get(path, "Available")),
                    tags=("unavailable",) if path in location_status else (),
                )
                if path in location_status:
                    self.result_duration_errors[item_id] = location_status[path]
                    continue
                future = self.result_thumbnail_executor.submit(
                    generate_video_thumbnail, path
                )
                self.result_thumbnail_futures.add(future)
                future.add_done_callback(
                    lambda completed, item=item_id, video_path=path, current=generation: (
                        self.result_thumbnail_results.put(
                            (current, item, video_path, completed)
                        )
                    )
                )
                try:
                    stat = Path(path).stat()
                    signature = (stat.st_mtime_ns, stat.st_size)
                except OSError as error:
                    self.result_duration_errors[item_id] = str(error)
                    continue

                cached_duration = self.result_duration_cache.get(path)
                if cached_duration and cached_duration[:2] == signature:
                    self.result_durations[item_id] = cached_duration[2]
                    continue

                self.result_duration_pending += 1
                duration_future = self.result_duration_executor.submit(
                    probe_video_duration, path
                )
                self.result_duration_futures.add(duration_future)
                duration_future.add_done_callback(
                    lambda completed, item=item_id, video_path=path,
                    file_signature=signature, current=duration_generation: (
                        self.result_duration_results.put(
                            (
                                current,
                                item,
                                video_path,
                                file_signature,
                                completed,
                            )
                        )
                    )
                )
            self.update_results_summary(len(videos))
            self.schedule_result_thumbnail_poll()
            self.schedule_result_duration_poll()
            if self.showing_unavailable:
                status = f"{len(videos)} video(s) missing or inaccessible."
            elif search_term or category:
                search_description = (
                    f"'{search_term}'" if search_term else "all tags"
                )
                category_description = (
                    f" in category '{category}'" if category else ""
                )
                status = (
                    f"{len(videos)} video(s) found for {search_description}"
                    f"{category_description}."
                )
            else:
                status = "Ready."
            if self.bridge_error:
                status += f" {self.bridge_error}"
            else:
                status += " Live tag bridge is ready."
            if self.appearance_error:
                status += f" {self.appearance_error}"
            self.status.set(status)

        def show_imported_videos(self, video_paths: list[str]) -> None:
            self.showing_unavailable = False
            self.imported_paths = video_paths
            self.query.set("")
            self.category_var.set("All categories")
            self.refresh()
            items_by_path = {
                self.results.item(item, "values")[0]: item
                for item in self.results.get_children()
            }
            selected_items = [
                items_by_path[path]
                for path in video_paths
                if path in items_by_path
            ]
            if selected_items:
                self.results.selection_set(*selected_items)
                self.results.focus(selected_items[0])
                self.results.see(selected_items[0])
                self.on_video_selected()
                self.status.set(
                    f"Added and selected {len(selected_items)} video(s). "
                    "The selected filename and thumbnail are shown above."
                )
            elif video_paths:
                self.status.set(
                    "The videos were added, but none could be displayed in the library."
                )

        def close(self) -> None:
            self.relink_stop.set()
            if self.relink_poll_id is not None:
                self.root.after_cancel(self.relink_poll_id)
                self.relink_poll_id = None
            self.relink_executor.shutdown(wait=False, cancel_futures=True)
            if self.bridge is not None:
                self.bridge.shutdown()
                self.bridge.server_close()
            if self.result_thumbnail_poll_id is not None:
                self.root.after_cancel(self.result_thumbnail_poll_id)
                self.result_thumbnail_poll_id = None
            for future in self.result_thumbnail_futures:
                future.cancel()
            self.result_thumbnail_executor.shutdown(
                wait=False, cancel_futures=True
            )
            if self.result_duration_poll_id is not None:
                self.root.after_cancel(self.result_duration_poll_id)
                self.result_duration_poll_id = None
            if self.scale_after_id is not None:
                self.root.after_cancel(self.scale_after_id)
                self.scale_after_id = None
            if self.resize_after_id is not None:
                self.root.after_cancel(self.resize_after_id)
                self.resize_after_id = None
            for future in self.result_duration_futures:
                future.cancel()
            self.result_duration_executor.shutdown(
                wait=False, cancel_futures=True
            )
            self.root.destroy()

        def schedule_result_thumbnail_poll(self) -> None:
            if (
                self.result_thumbnail_futures
                and self.result_thumbnail_poll_id is None
            ):
                self.result_thumbnail_poll_id = self.root.after(
                    100, self.poll_result_thumbnail_results
                )

        def poll_result_thumbnail_results(self) -> None:
            self.result_thumbnail_poll_id = None
            visible_items = set(self.results.get_children())
            while True:
                try:
                    generation, item_id, path, future = (
                        self.result_thumbnail_results.get_nowait()
                    )
                except queue.Empty:
                    break
                self.result_thumbnail_futures.discard(future)
                if (
                    generation != self.result_thumbnail_generation
                    or item_id not in visible_items
                    or self.results.item(item_id, "values")[0] != path
                ):
                    continue
                try:
                    thumbnail_data = future.result()
                    photo = tk.PhotoImage(
                        master=self.root,
                        data=base64.b64encode(thumbnail_data).decode("ascii"),
                    )
                    photo = photo.subsample(4, 4)
                except (OSError, RuntimeError, tk.TclError):
                    self.results.item(item_id, text="Unavailable")
                    continue
                self.result_thumbnail_photos[item_id] = photo
                self.results.item(item_id, image=photo, text="")
            self.schedule_result_thumbnail_poll()

        def update_results_summary(self, result_count: int) -> None:
            count_label = (
                f"{result_count} video"
                f"{'' if result_count == 1 else 's'}"
            )
            completed = len(self.result_durations) + len(self.result_duration_errors)
            runtime = format_video_runtime(sum(self.result_durations.values()))
            summary = f"Results: {count_label} | Total runtime: {runtime}"
            if self.result_duration_pending:
                summary += (
                    f" | Checking runtime: {completed}/"
                    f"{completed + self.result_duration_pending}"
                )
            if self.result_duration_errors:
                summary += (
                    f" | {len(self.result_duration_errors)} runtime(s) unavailable: "
                    f"{next(iter(self.result_duration_errors.values()))}"
                )
            self.results_summary.set(summary)

        def schedule_result_duration_poll(self) -> None:
            if (
                self.result_duration_futures
                and self.result_duration_poll_id is None
            ):
                self.result_duration_poll_id = self.root.after(
                    100, self.poll_result_duration_results
                )

        def poll_result_duration_results(self) -> None:
            self.result_duration_poll_id = None
            visible_items = set(self.results.get_children())
            result_count = len(visible_items)
            while True:
                try:
                    (
                        generation,
                        item_id,
                        path,
                        signature,
                        future,
                    ) = self.result_duration_results.get_nowait()
                except queue.Empty:
                    break
                self.result_duration_futures.discard(future)
                if (
                    generation != self.result_duration_generation
                    or item_id not in visible_items
                    or self.results.item(item_id, "values")[0] != path
                ):
                    continue
                self.result_duration_pending -= 1
                try:
                    duration = future.result()
                except (OSError, RuntimeError, subprocess.SubprocessError, ValueError) as error:
                    self.result_duration_errors[item_id] = str(error)
                    continue
                self.result_durations[item_id] = duration
                self.result_duration_cache[path] = (
                    signature[0],
                    signature[1],
                    duration,
                )
            self.update_results_summary(result_count)
            self.schedule_result_duration_poll()

        def on_video_selected(self, _event: object = None) -> None:
            selection = self.results.selection()
            if not selection:
                self.selection_badge.set("No selection")
                return
            self.selection_badge.set(
                f"{len(selection)} selected"
                if len(selection) != 1
                else "1 selected"
            )
            self.results_frame.pack(fill="both", expand=True)
            path = self.results.item(selection[0], "values")[0]
            self.set_current_video(path)

        def show_results_context_menu(self, event: tk.Event[tk.Widget]) -> str | None:
            item = self.results.identify_row(event.y)
            selection = self.results.selection()
            if not item or not selection or item not in selection:
                self.status.set(
                    "Left-click to select video(s) first, then right-click the selection."
                )
                return None
            self.show_results_context_menu_for_selection(
                selection,
                event.x_root,
                event.y_root,
            )
            return "break"

        def show_results_context_menu_for_selection(
            self, selection: tuple[str, ...], x_root: int, y_root: int
        ) -> None:
            self.results_context_selection = selection
            self.results.focus(selection[0])
            self.on_video_selected()
            try:
                self.results_menu.tk_popup(x_root, y_root)
            finally:
                self.results_menu.grab_release()

        def remove_context_video_from_playlist(self) -> None:
            item_ids = [
                item
                for item in self.results_context_selection
                if item in self.results.get_children()
            ]
            if not item_ids:
                return
            removed = self.remove_result_items(item_ids)
            if not removed:
                return
            if len(removed) == 1:
                self.status.set(f"Removed {Path(removed[0]).name} from The Playlist.")
            else:
                self.status.set(f"Removed {len(removed)} videos from The Playlist.")

        def add_context_selected_to_playlist(self) -> None:
            paths = [
                self.results.item(item, "values")[0]
                for item in self.results_context_selection
                if item in self.results.get_children()
            ]
            if not paths:
                return
            self.add_paths_to_playlist(paths)

        def cancel_results_context_menu(self) -> None:
            self.status.set("Canceled action menu.")

        def remove_context_video_from_library(self) -> None:
            item_ids = [
                item
                for item in self.results_context_selection
                if item in self.results.get_children()
            ]
            if not item_ids:
                return
            paths = [self.results.item(item, "values")[0] for item in item_ids]
            if not paths:
                return
            confirmed = messagebox.askyesno(
                "Remove video(s) from library",
                f"Remove {len(paths)} selected video(s) and their tags from the "
                "library?\n\n"
                "The video file on disk will not be deleted.",
                icon="warning",
            )
            if not confirmed:
                return
            try:
                initialize_database()
                remove_videos_from_library(DB_PATH, paths)
                library_count = get_library_video_count(DB_PATH)
            except (OSError, sqlite3.Error, RuntimeError) as error:
                messagebox.showerror("Could not remove video(s)", str(error))
                return

            self.library_count.set(
                f"Library: {library_count} video"
                f"{'' if library_count == 1 else 's'}"
            )
            removed = self.remove_result_items(item_ids)
            if len(removed) == 1:
                self.status.set(
                    f"Removed {Path(removed[0]).name} from the library and The Playlist."
                )
            else:
                self.status.set(
                    f"Removed {len(removed)} videos from the library and The Playlist."
                )

        def remove_result_items(self, item_ids: list[str]) -> list[str]:
            removed_paths: list[str] = []
            for item_id in item_ids:
                values = self.results.item(item_id, "values")
                if not values:
                    continue
                path = values[0]
                removed_paths.append(path)
                self.result_thumbnail_photos.pop(item_id, None)
                had_duration = item_id in self.result_durations
                had_error = item_id in self.result_duration_errors
                self.result_durations.pop(item_id, None)
                self.result_duration_errors.pop(item_id, None)
                if (
                    not had_duration
                    and not had_error
                    and self.result_duration_pending > 0
                ):
                    self.result_duration_pending -= 1
                self.results.delete(item_id)

            removed_paths_set = set(removed_paths)
            if removed_paths_set:
                self.imported_paths = [
                    entry for entry in self.imported_paths if entry not in removed_paths_set
                ]

            remaining_items = self.results.get_children()
            if remaining_items:
                next_item = remaining_items[0]
                self.results.selection_set(next_item)
                self.results.focus(next_item)
                self.results.see(next_item)
            else:
                self.current_video = None
                self.current_video_label.set("Current video: none")
            self.update_results_summary(len(remaining_items))
            self.on_video_selected()
            return removed_paths

        def set_current_video(self, path: str) -> None:
            self.current_video = path
            self.current_video_label.set(f"Current video: {Path(path).name}")

        def clear_search(self) -> None:
            self.query.set("")
            self.category_var.set("All categories")
            self.imported_paths = []
            self.showing_unavailable = False
            self.refresh()

        def on_category_changed(self, _event: object = None) -> None:
            self.category_picker.selection_clear()
            self.refresh()

        def show_missing_videos(self) -> None:
            self.query.set("")
            self.category_var.set("All categories")
            self.imported_paths = []
            self.showing_unavailable = True
            self.refresh()

        def shuffle_search_results(self) -> None:
            children = self.results.get_children()
            if not children:
                messagebox.showinfo(
                    "No search results",
                    "Search for videos before shuffling the results.",
                )
                return

            videos: list[tuple[str, str]] = []
            for item in children:
                values = self.results.item(item, "values")
                videos.append((values[0], values[1]))
            shuffled_videos = shuffle_video_rows(videos)
            items_by_path = {
                self.results.item(item, "values")[0]: item
                for item in children
            }
            for position, (path, _tags) in enumerate(shuffled_videos):
                self.results.move(items_by_path[path], "", position)

            self.status.set(f"Shuffled {len(shuffled_videos)} search result(s).")

        def request_tags(self) -> list[str] | None:
            value = simpledialog.askstring(
                "Video tags",
                "Enter tags separated by commas:",
                parent=self.root,
            )
            if value is None:
                return None
            tags = [tag.strip() for tag in value.split(",") if tag.strip()]
            if not tags:
                messagebox.showwarning(
                    "No tags entered", "Enter one or more comma-separated tags."
                )
                return None
            return tags

        def save_tags(self, path: str, tags: list[str]) -> bool:
            try:
                initialize_database()
                add_video_tags(DB_PATH, path, tags)
            except (OSError, sqlite3.Error, RuntimeError, ValueError) as error:
                messagebox.showerror("Could not save tags", str(error))
                return False
            self.refresh()
            return True

        def add_tags_to_current(self) -> None:
            if not self.current_video:
                messagebox.showinfo(
                    "Choose a video", "Choose or select a video before adding tags."
                )
                return
            tags = self.get_entered_tags()
            if tags and self.save_tags(self.current_video, tags):
                self.new_tags.set("")

        def add_tags_to_target(self) -> None:
            if self.results.selection():
                self.add_tags_to_selected()
            else:
                self.add_tags_to_current()

        def get_entered_tags(self) -> list[str] | None:
            tags = [tag.strip() for tag in self.new_tags.get().split(",") if tag.strip()]
            if not tags:
                messagebox.showwarning(
                    "No tags entered", "Enter one or more comma-separated tags."
                )
                return None
            return tags

        def add_tags_to_selected(self) -> None:
            selection = self.results.selection()
            if not selection:
                messagebox.showinfo(
                    "Select videos", "Select one or more videos from the list first."
                )
                return
            tags = self.get_entered_tags()
            if not tags:
                return
            paths = [self.results.item(item, "values")[0] for item in selection]
            try:
                initialize_database()
                add_tags_to_videos(DB_PATH, paths, tags)
            except (OSError, sqlite3.Error, RuntimeError, ValueError) as error:
                messagebox.showerror("Could not save tags", str(error))
                return
            self.new_tags.set("")
            self.refresh()
            self.status.set(f"Added tags to {len(paths)} video(s).")

        def clear_video_selection(self) -> None:
            selection = self.results.selection()
            if selection:
                self.results.selection_remove(*selection)
            self.selection_badge.set("No selection")
            self.status.set("Video selection cleared.")

        def remove_selected_videos(self) -> None:
            selection = self.results.selection()
            if not selection:
                messagebox.showinfo(
                    "Select videos",
                    "Select one or more videos to remove from the library.",
                )
                return

            paths = [self.results.item(item, "values")[0] for item in selection]
            confirmed = messagebox.askyesno(
                "Remove videos from library",
                f"Remove {len(paths)} selected video(s) and their tags from the "
                "library?\n\nThe video files on disk will not be deleted.",
                icon="warning",
            )
            if not confirmed:
                return

            try:
                initialize_database()
                remove_videos_from_library(DB_PATH, paths)
            except (OSError, sqlite3.Error, RuntimeError) as error:
                messagebox.showerror("Could not remove videos", str(error))
                return

            if self.current_video in paths:
                self.current_video = None
                self.current_video_label.set("Current video: none")
            self.refresh()
            self.status.set(
                f"Removed {len(paths)} video(s) from the library. Files were kept."
            )

        def remove_tags_from_paths(self, paths: list[str]) -> None:
            tags = self.get_entered_tags()
            if not tags:
                return
            try:
                initialize_database()
                removed_count = remove_video_tags(DB_PATH, paths, tags)
            except (OSError, sqlite3.Error, RuntimeError, ValueError) as error:
                messagebox.showerror("Could not remove tags", str(error))
                return

            self.new_tags.set("")
            self.refresh()
            self.status.set(
                f"Removed {removed_count} tag assignment(s) from "
                f"{len(paths)} video(s)."
            )

        def remove_tags_from_selected(self) -> None:
            selection = self.results.selection()
            if not selection:
                messagebox.showinfo(
                    "Select videos",
                    "Select one or more videos to remove tags from.",
                )
                return
            paths = [self.results.item(item, "values")[0] for item in selection]
            self.remove_tags_from_paths(paths)

        def remove_tags_from_current(self) -> None:
            if not self.current_video:
                messagebox.showinfo(
                    "Choose a video", "Choose or select a video first."
                )
                return
            self.remove_tags_from_paths([self.current_video])

        def remove_tags_from_target(self) -> None:
            if self.results.selection():
                self.remove_tags_from_selected()
            else:
                self.remove_tags_from_current()

        def edit_video_tags(self) -> None:
            selection = self.results.selection()
            if len(selection) > 1:
                messagebox.showinfo(
                    "Select a video", "Select only one video to edit its tags."
                )
                return
            path = (
                self.results.item(selection[0], "values")[0]
                if selection else self.current_video
            )
            if not path:
                messagebox.showinfo(
                    "Choose a video", "Choose or select a video first."
                )
                return
            try:
                initialize_database()
                tags = get_video_tags(DB_PATH, path)
            except (OSError, sqlite3.Error, RuntimeError, ValueError) as error:
                messagebox.showerror("Could not load tags", str(error))
                return
            value = simpledialog.askstring(
                "Edit video tags",
                "Edit comma-separated tags (leave empty to remove all tags):",
                initialvalue=", ".join(tags),
                parent=self.root,
            )
            if value is None:
                return
            try:
                replace_video_tags(DB_PATH, path, value.split(","))
            except (OSError, sqlite3.Error, RuntimeError, ValueError) as error:
                messagebox.showerror("Could not save tags", str(error))
                return
            self.refresh()
            self.status.set(f"Updated tags for {Path(path).name}.")

        def choose_video_files(self, title: str) -> list[str]:
            try:
                initialize_database()
            except (OSError, sqlite3.Error, RuntimeError) as error:
                messagebox.showerror("Video library unavailable", str(error))
                return []

            picker = VideoPicker(
                self.root,
                title,
                self.last_video_directory,
            )
            self.last_video_directory = Path(picker.directory.get()).expanduser()
            return picker.selected_paths

        def add_new_video(self) -> None:
            paths = self.choose_video_files("Choose videos to add to your library")
            if not paths:
                return
            try:
                initialize_database()
                self.status.set(
                    f"Adding {len(paths)} video(s). Hashing files may take a while..."
                )
                self.root.update_idletasks()
                registered_paths = register_videos(DB_PATH, list(paths))
            except (OSError, sqlite3.Error, RuntimeError, ValueError) as error:
                messagebox.showerror("Could not add videos", str(error))
                return
            self.show_imported_videos(registered_paths)

        def scan_selected_videos(self) -> None:
            if self.relink_future is not None:
                messagebox.showinfo("Scan in progress", "Wait for the current scan to finish.")
                return
            self.show_missing_videos()
            picker = ScanFolderPicker(self.root, self.last_video_directory)
            folders = picker.selected_folders
            files = picker.selected_files
            if not folders and not files:
                return
            self.last_video_directory = picker.initial_directory
            self.relink_stop.clear()
            self.relink_progress = queue.Queue()
            self.relink_window = tk.Toplevel(self.root)
            self.relink_window.title("Scanning for displaced videos")
            self.relink_window.transient(self.root)
            self.relink_window.resizable(False, False)
            scan_frame = ttk.Frame(self.relink_window, padding=18)
            scan_frame.pack(fill="both", expand=True)
            self.relink_progress_text = tk.StringVar(value="Checking library…")
            ttk.Label(
                scan_frame, textvariable=self.relink_progress_text,
                wraplength=480, justify="left", anchor="w",
                style="Muted.TLabel",
            ).pack(fill="x", pady=(0, 10))
            self.relink_progress_bar = ttk.Progressbar(
                scan_frame, mode="indeterminate", length=420
            )
            self.relink_progress_bar.pack(fill="x")
            self.relink_progress_bar.start(50)
            self.relink_cancel_button = ttk.Button(
                scan_frame, text="Cancel scan", command=self.cancel_relink_scan
            )
            self.relink_cancel_button.pack(pady=(10, 0))
            self.relink_window.protocol("WM_DELETE_WINDOW", self.cancel_relink_scan)
            size_window(self.relink_window, (0, 0), (0, 0))
            self.status.set(
                f"Searching {len(folders)} folder(s) and {len(files)} selected video(s)..."
            )
            self.relink_future = self.relink_executor.submit(
                scan_folders_for_displaced_videos, DB_PATH, folders,
                self.relink_stop, self.relink_progress.put, files,
            )
            self.relink_poll_id = self.root.after(100, self.poll_relink_results)

        def cancel_relink_scan(self) -> None:
            self.relink_stop.set()
            self.relink_progress_text.set("Cancelling after the current file finishes…")
            self.relink_cancel_button.state(["disabled"])

        def poll_relink_results(self) -> None:
            self.relink_poll_id = None
            future = self.relink_future
            if future is None:
                return
            latest = None
            while True:
                try:
                    latest = self.relink_progress.get_nowait()
                except queue.Empty:
                    break
            if latest is not None and not self.relink_stop.is_set():
                if latest.phase == "hashing":
                    if str(self.relink_progress_bar.cget("mode")) != "determinate":
                        self.relink_progress_bar.stop()
                        self.relink_progress_bar.configure(mode="determinate")
                    self.relink_progress_bar.configure(
                        maximum=max(latest.total, 1), value=latest.completed
                    )
                    self.relink_progress_text.set(
                        f"Checking videos: {latest.completed} / {latest.total}"
                        + (f"\n{latest.path}" if latest.path else "")
                    )
                elif latest.phase == "discovering":
                    self.relink_progress_text.set(
                        f"Finding videos: {latest.completed} found\n{latest.path}"
                    )
            if not future.done():
                self.relink_poll_id = self.root.after(100, self.poll_relink_results)
                return
            self.relink_future = None
            self.relink_progress_bar.stop()
            if self.relink_window is not None:
                self.relink_window.destroy()
                self.relink_window = None
            try:
                result = future.result()
            except (OSError, sqlite3.Error, RuntimeError, ValueError) as error:
                messagebox.showerror("Scan failed", str(error))
                self.status.set(f"Scan failed: {error}")
                return
            self.imported_paths = [
                result.relinked.get(path, path) for path in self.imported_paths
            ]
            if self.current_video in result.relinked:
                self.set_current_video(result.relinked[self.current_video])
            self.show_missing_videos()
            outcome = "Scan cancelled" if self.relink_stop.is_set() else "Scan complete"
            summary = (
                f"{outcome}: {len(result.relinked)} relinked, "
                f"{len(result.added)} added, {result.skipped} already present or conflicting, "
                f"{len(result.errors)} error(s)."
            )
            self.status.set(summary)
            if result.errors:
                messagebox.showwarning(
                    "Scan completed with errors",
                    summary + "\n\n" + "\n".join(result.errors),
                )
            else:
                messagebox.showinfo(outcome, summary)

        def choose_video_to_play(self) -> None:
            paths = self.choose_video_files("Choose videos to play")
            if not paths:
                return
            try:
                initialize_database()
                self.status.set(
                    f"Preparing {len(paths)} video(s). "
                    "Hashing files may take a while..."
                )
                self.root.update_idletasks()
                registered_paths = register_videos(DB_PATH, list(paths))
            except (OSError, sqlite3.Error, RuntimeError) as error:
                messagebox.showerror("Could not open video", str(error))
                return
            if len(registered_paths) == 1:
                self.set_current_video(registered_paths[0])
            self.refresh()
            self.play_videos(registered_paths)

        def play_selected(self) -> None:
            selection = self.results.selection()
            if not selection:
                messagebox.showinfo("Select a video", "Select a video first.")
                return
            path = self.results.item(selection[0], "values")[0]
            self.set_current_video(path)
            self.play_videos([path])

        def play_search_results(self) -> None:
            items = self.results.get_children()
            if not items:
                messagebox.showinfo(
                    "No search results", "There are no videos to add to a playlist."
                )
                return
            paths = [self.results.item(item, "values")[0] for item in items]
            self.play_videos(paths)

        def start_vlc_playlist_interface(
            self, label: str, initial_paths: list[str]
        ) -> tuple[bool, int, str]:
            port = VLC_HTTP_PORTS[label]
            if self._vlc_http_password is None:
                self._vlc_http_password = get_vlc_http_password()
            password = self._vlc_http_password
            try:
                vlc_playlist_paths(port, password)
                return False, port, password
            except ConnectionError:
                pass

            command = self.player_by_label[label]
            if command is None:
                raise ValueError(f"{label} is not configured.")
            player_args = [
                "--no-one-instance",
                "--extraintf=http",
                "--http-host=127.0.0.1",
                f"--http-port={port}",
                f"--http-password={password}",
            ]
            argv = build_player_argv(
                command,
                unique_media_paths(initial_paths),
                player_args,
            )
            process = subprocess.Popen(argv, start_new_session=True)
            self.player_processes[label] = process

            deadline = time.monotonic() + 15
            while time.monotonic() < deadline:
                if process.poll() is not None:
                    raise RuntimeError(f"{label} exited before its playlist was ready.")
                try:
                    vlc_playlist_paths(port, password)
                    return True, port, password
                except ConnectionError:
                    time.sleep(0.1)
            raise RuntimeError(f"{label} did not start its playlist interface.")

        def add_results_to_playlist(self) -> None:
            items = self.results.get_children()
            if not items:
                messagebox.showinfo(
                    "No search results",
                    "Search for videos before adding results to a playlist.",
                )
                return

            paths = [self.results.item(item, "values")[0] for item in items]
            self.add_paths_to_playlist(paths)

        def add_paths_to_playlist(self, paths: list[str]) -> None:
            label = self.player_var.get()
            try:
                if label in VLC_HTTP_PORTS:
                    port = VLC_HTTP_PORTS[label]
                    password = (
                        self._vlc_http_password or read_vlc_http_password()
                    )
                    if password is None:
                        added, skipped = append_paths_to_vlc_mpris_playlist(paths)
                    else:
                        try:
                            added, skipped = append_paths_to_vlc_playlist(
                                port, password, paths
                            )
                        except (ConnectionError, RuntimeError):
                            added, skipped = append_paths_to_vlc_mpris_playlist(
                                paths
                            )
                else:
                    raise ValueError(
                        "Adding results to a running playlist is supported for "
                        "VLC. Choose it in Media player."
                    )
            except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
                messagebox.showerror("Could not add results to playlist", str(error))
                return

            self.status.set(
                f"Added {added} video(s) to {label}; skipped {skipped} "
                "duplicate video(s)."
            )

        def play_videos(self, paths: list[str]) -> None:
            if len(paths) == 1:
                self.set_current_video(paths[0])
            label = self.player_var.get()
            command = self.player_by_label.get(label)
            try:
                if label in VLC_HTTP_PORTS:
                    started, port, password = self.start_vlc_playlist_interface(
                        label, paths
                    )
                    if not started:
                        replace_vlc_playlist(port, password, paths)
                else:
                    argv = build_player_argv(command, paths)
                    subprocess.Popen(argv, start_new_session=True)
            except (
                OSError,
                RuntimeError,
                ValueError,
                subprocess.SubprocessError,
            ) as error:
                messagebox.showerror("Could not start media player", str(error))
                return
            if len(paths) == 1:
                self.status.set(
                    f"Playing {Path(paths[0]).name} — you can add tags here while it plays."
                )
            else:
                self.status.set(
                    f"Sent {len(paths)} videos to {self.player_var.get()} as a playlist."
                )

        def open_selected(self) -> None:
            self.play_selected()

    initialize_database()
    rebase_portable_library(DB_PATH)

    root = tk.Tk()
    VideoTagsApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
