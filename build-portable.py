#!/usr/bin/env python3
"""Build a native, USB-friendly ReelTag distribution."""

import argparse
import os
import platform
import shutil
import struct
import subprocess
import sys
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent


def validate_static_linux_tool(path: Path) -> None:
    with path.open("rb") as executable:
        header = executable.read(64)
        if len(header) < 52 or header[:4] != b"\x7fELF":
            raise RuntimeError(f"{path} is not a Linux ELF executable.")
        elf_class, encoding = header[4], header[5]
        if elf_class not in (1, 2) or encoding not in (1, 2):
            raise RuntimeError(f"{path} has an unsupported ELF format.")
        byte_order = "<" if encoding == 1 else ">"
        if elf_class == 1:
            program_offset = struct.unpack_from(byte_order + "I", header, 28)[0]
            entry_size, count = struct.unpack_from(byte_order + "HH", header, 42)
        else:
            if len(header) < 64:
                raise RuntimeError(f"{path} has an incomplete ELF header.")
            program_offset = struct.unpack_from(byte_order + "Q", header, 32)[0]
            entry_size, count = struct.unpack_from(byte_order + "HH", header, 54)
        if not program_offset or not count or entry_size < 4:
            raise RuntimeError(f"{path} has an invalid ELF program header.")
        for index in range(count):
            executable.seek(program_offset + index * entry_size)
            entry = executable.read(4)
            if len(entry) != 4:
                raise RuntimeError(f"{path} has an incomplete ELF program header.")
            if struct.unpack(byte_order + "I", entry)[0] in (2, 3):
                raise RuntimeError(
                    f"{path} is dynamically linked; provide static Linux FFmpeg "
                    "and ffprobe binaries with --ffmpeg-dir."
                )


def copy_portable_tools(tool_directory: Path | None, destination: Path) -> list[str]:
    copied: list[str] = []
    executable_suffix = ".exe" if os.name == "nt" else ""
    for tool_name in ("ffmpeg", "ffprobe"):
        source = None
        if tool_directory is not None:
            candidate = tool_directory / f"{tool_name}{executable_suffix}"
            if candidate.is_file():
                source = candidate
        if source is None:
            located = shutil.which(tool_name)
            if located:
                source = Path(located)
        if source is None:
            continue

        if sys.platform.startswith("linux"):
            validate_static_linux_tool(source)
        destination.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, destination / source.name)
        copied.append(tool_name)
        for pattern in ("*.dll", "*.dylib"):
            for library in source.parent.glob(pattern):
                target = destination / library.name
                if not target.exists():
                    shutil.copy2(library, target)
    return copied


def bundle_macos_libraries(tools_directory: Path, tool_names: list[str]) -> None:
    if sys.platform != "darwin" or not tool_names:
        return

    bundler = shutil.which("dylibbundler")
    if bundler is None:
        raise RuntimeError(
            "dylibbundler is required to make macOS FFmpeg packages portable."
        )
    libraries_directory = tools_directory / "libraries"
    for tool_name in tool_names:
        subprocess.run(
            [
                bundler,
                "-od",
                "-b",
                "-x",
                str(tools_directory / tool_name),
                "-d",
                str(libraries_directory),
                "-p",
                "@executable_path/libraries",
            ],
            check=True,
        )


def main() -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Build ReelTag for the current operating system. Run this script "
            "on Windows, Linux, or macOS to create native USB bundles."
        )
    )
    parser.add_argument(
        "--ffmpeg-dir",
        type=Path,
        help=(
            "Directory containing portable ffmpeg/ffprobe binaries. "
            "Libraries in that directory are copied as well."
        ),
    )
    parser.add_argument(
        "--require-ffmpeg",
        action="store_true",
        help="Fail instead of producing a bundle without ffmpeg and ffprobe.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=PROJECT_DIR / "dist",
        help="Output directory (default: dist).",
    )
    args = parser.parse_args()

    system = platform.system().lower()
    if system not in ("windows", "linux", "darwin"):
        parser.error("Portable builds must be run on Windows, Linux, or macOS.")
    if not shutil.which("pyinstaller"):
        parser.error(
            "PyInstaller is missing; run: python -m pip install -r requirements-build.txt"
        )

    output = args.output.expanduser().resolve()
    build_root = PROJECT_DIR / "build" / "portable"
    pyinstaller_dist = build_root / "pyinstaller-dist"
    work_path = build_root / "work"
    shutil.rmtree(build_root, ignore_errors=True)
    pyinstaller_dist.mkdir(parents=True)
    work_path.mkdir(parents=True)

    command = [
        shutil.which("pyinstaller"),
        "--noconfirm",
        "--clean",
        "--windowed",
        "--onedir",
        "--name",
        "ReelTag",
        "--distpath",
        str(pyinstaller_dist),
        "--workpath",
        str(work_path),
        "--specpath",
        str(work_path),
        "--add-data",
        os.pathsep.join((str(PROJECT_DIR / "assets" / "ReelTag.png"), "assets")),
    ]
    if system == "windows":
        command += ["--icon", str(PROJECT_DIR / "assets" / "ReelTag.ico")]
    elif system == "darwin":
        command += ["--icon", str(PROJECT_DIR / "assets" / "ReelTag.icns")]
    command.append(str(PROJECT_DIR / "ReelTagQt.py"))
    subprocess.run(command, cwd=PROJECT_DIR, check=True)

    machine = platform.machine().lower() or "native"
    package_name = f"ReelTag-Portable-{platform.system()}-{machine}"
    package_dir = output / package_name
    shutil.rmtree(package_dir, ignore_errors=True)
    package_dir.mkdir(parents=True)

    if system in ("windows", "linux"):
        built_application = pyinstaller_dist / "ReelTag"
        for item in built_application.iterdir():
            target = package_dir / item.name
            if item.is_dir():
                shutil.copytree(item, target)
            else:
                shutil.copy2(item, target)
    else:
        shutil.copytree(
            pyinstaller_dist / "ReelTag.app",
            package_dir / "ReelTag.app",
            symlinks=True,
        )

    (package_dir / ".ReelTag-portable").write_text(
        "Native ReelTag USB distribution\n", encoding="utf-8"
    )
    (package_dir / "ReelTagData").mkdir()
    integration_dir = package_dir / "VLC-extension"
    integration_dir.mkdir()
    shutil.copy2(
        PROJECT_DIR / "integrations" / "vlc" / "ReelTag_vlc.lua",
        integration_dir / "ReelTag.lua",
    )

    tools_directory = package_dir / "tools"
    try:
        copied_tools = copy_portable_tools(args.ffmpeg_dir, tools_directory)
    except (OSError, RuntimeError) as error:
        parser.error(str(error))
    if args.require_ffmpeg and set(copied_tools) != {"ffmpeg", "ffprobe"}:
        parser.error(
            "Portable ffmpeg and ffprobe were not both found; use --ffmpeg-dir."
        )
    if system == "darwin" and copied_tools:
        try:
            bundle_macos_libraries(tools_directory, copied_tools)
        except (OSError, RuntimeError, subprocess.SubprocessError) as error:
            parser.error(str(error))

    if system == "windows":
        launch_instruction = "Run ReelTag.exe."
    elif system == "linux":
        launch_instruction = "Run ./ReelTag from this folder."
    else:
        launch_instruction = "Open ReelTag.app (Control-click > Open on first launch)."
    ffmpeg_instruction = (
        "Bundled FFmpeg enables thumbnails and runtime totals."
        if copied_tools == ["ffmpeg", "ffprobe"]
        else "FFmpeg is not bundled; place portable ffmpeg and ffprobe in the tools folder."
    )
    (package_dir / "START-HERE.txt").write_text(
        "\n".join(
            (
                "ReelTag portable package",
                "",
                launch_instruction,
                "Keep the entire folder together on the USB drive; do not copy only "
                "the executable or application bundle.",
                "The on-USB library database is stored in ReelTagData.",
                ffmpeg_instruction,
                "",
                "To use live tagging, remove any old reeltag.lua from VLC's Lua "
                "extensions directory on this computer, then copy "
                "VLC-extension/ReelTag.lua there.",
                "Build a separate package on the other operating system; this package "
                "is native to the operating system on which it was built.",
            )
        )
        + "\n",
        encoding="utf-8",
    )

    print(f"Portable package created: {package_dir}")
    if copied_tools != ["ffmpeg", "ffprobe"]:
        print(
            "Warning: ffmpeg/ffprobe are missing. The app will run, but thumbnails "
            "and runtime totals will be unavailable."
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
