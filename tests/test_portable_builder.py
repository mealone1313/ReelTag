import runpy
import struct
import tempfile
import unittest
from pathlib import Path
from unittest import mock

builder = runpy.run_path(str(Path(__file__).resolve().parents[1] / "build-portable.py"))
validate_static_linux_tool = builder["validate_static_linux_tool"]
copy_portable_tools = builder["copy_portable_tools"]


def elf(program_type: int) -> bytes:
    header = bytearray(64)
    header[:6] = b"\x7fELF\x02\x01"
    struct.pack_into("<Q", header, 32, 64)
    struct.pack_into("<HH", header, 54, 56, 1)
    return bytes(header) + struct.pack("<I", program_type) + bytes(52)


class PortableLinuxToolsTests(unittest.TestCase):
    def test_static_tools_are_copied(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "source"
            source.mkdir()
            for name in ("ffmpeg", "ffprobe"):
                (source / name).write_bytes(elf(1))
            with mock.patch.dict(
                copy_portable_tools.__globals__, {"sys": mock.Mock(platform="linux")}
            ):
                copied = copy_portable_tools(source, root / "tools")
            self.assertEqual(copied, ["ffmpeg", "ffprobe"])
            self.assertEqual((root / "tools" / "ffmpeg").read_bytes(), elf(1))

    def test_dynamic_and_invalid_tools_are_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            tool = Path(directory) / "ffmpeg"
            for contents in (elf(2), elf(3)):
                with self.subTest(contents=contents):
                    tool.write_bytes(contents)
                    with self.assertRaisesRegex(RuntimeError, "dynamically linked"):
                        validate_static_linux_tool(tool)
            for contents in (b"not an executable", elf(1)[:64]):
                with self.subTest(contents=contents):
                    tool.write_bytes(contents)
                    with self.assertRaises(RuntimeError):
                        validate_static_linux_tool(tool)
