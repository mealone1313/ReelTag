"""Verify that a freshly built portable package starts on its target platform."""

import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path


def smoke_test(package: Path) -> None:
    suffix = ".exe" if os.name == "nt" else ""
    executable = package / f"Reeltag{suffix}"
    required = (
        executable,
        package / ".reeltag-portable",
        package / "VLC-extension" / "reeltag.lua",
        package / "_internal" / "assets" / "reeltag.png",
        package / "tools" / f"ffmpeg{suffix}",
        package / "tools" / f"ffprobe{suffix}",
    )
    missing = [str(path) for path in required if not path.is_file()]
    if missing:
        raise RuntimeError(f"Portable package is missing files: {', '.join(missing)}")

    for tool in ("ffmpeg", "ffprobe"):
        subprocess.run(
            [str(package / "tools" / f"{tool}{suffix}"), "-version"],
            check=True,
            capture_output=True,
            timeout=30,
        )

    with tempfile.TemporaryDirectory() as temporary_directory:
        root = Path(temporary_directory)
        environment = os.environ.copy()
        for inherited_name in (
            "REELTAG_DATA_DIR",
            "LD_LIBRARY_PATH",
            "DYLD_LIBRARY_PATH",
        ):
            environment.pop(inherited_name, None)
        environment.update(
            {
                "QT_QPA_PLATFORM": "offscreen",
                "REELTAG_PORTABLE_ROOT": str(root),
                "XDG_CONFIG_HOME": str(root / "config"),
                "XDG_CACHE_HOME": str(root / "cache"),
            }
        )
        database = root / "ReeltagData" / ".video-tags.sqlite3"
        log_path = root / "startup.log"
        with log_path.open("w+", encoding="utf-8") as log:
            process = subprocess.Popen(
                [str(executable)],
                cwd=package,
                env=environment,
                stdout=log,
                stderr=subprocess.STDOUT,
            )
            try:
                deadline = time.monotonic() + 30
                ready_since = None
                while time.monotonic() < deadline:
                    if process.poll() is not None:
                        raise RuntimeError(
                            f"Portable application exited during startup ({process.returncode})"
                        )
                    if database.is_file():
                        if ready_since is None:
                            ready_since = time.monotonic()
                        elif time.monotonic() - ready_since >= 3:
                            return
                    time.sleep(0.1)
                raise RuntimeError(
                    "Portable application did not initialize its library"
                )
            except RuntimeError as error:
                log.flush()
                log.seek(0)
                raise RuntimeError(f"{error}\n{log.read()}") from error
            finally:
                if process.poll() is None:
                    process.terminate()
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=10)


def main() -> None:
    if len(sys.argv) != 2:
        raise SystemExit("Usage: python tests/smoke_portable.py DIST_DIRECTORY")
    packages = list(Path(sys.argv[1]).resolve().glob("Reeltag-Portable-*"))
    if len(packages) != 1 or not packages[0].is_dir():
        raise SystemExit("Expected exactly one portable package in the dist directory")
    smoke_test(packages[0])
    print(f"Portable smoke test passed: {packages[0]}")


if __name__ == "__main__":
    main()
