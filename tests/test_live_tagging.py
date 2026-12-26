import os
import shutil
import socket
import socketserver
import subprocess
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import quote, unquote

import reeltag_core as ReelTag


class LiveTagBridgeTests(unittest.TestCase):
    def test_bridge_load_replace_clear_and_legacy_add(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            db_path = root / "tags.sqlite3"
            video = root / "video #1.mp4"
            video.write_bytes(b"video")
            ReelTag.initialize_database(db_path)
            callbacks = []
            callbacks_complete = threading.Event()

            def on_tagged(path: str) -> None:
                callbacks.append(path)
                if len(callbacks) == 3:
                    callbacks_complete.set()

            class TestTagServer(socketserver.ThreadingTCPServer):
                tagged_callback = staticmethod(on_tagged)

            with (
                mock.patch.object(ReelTag, "DB_PATH", db_path),
                mock.patch.object(ReelTag, "DB_DIR", root),
                TestTagServer(
                    ("127.0.0.1", 0), ReelTag.LiveTagRequestHandler
                ) as server,
            ):
                thread = threading.Thread(target=server.serve_forever)
                thread.start()
                try:

                    def send(*fields: str) -> str:
                        with socket.create_connection(
                            ("127.0.0.1", server.server_address[1]), timeout=5
                        ) as client:
                            client.sendall(("\t".join(fields) + "\n").encode("ascii"))
                            with client.makefile("rb") as response:
                                return response.readline().decode("utf-8").rstrip("\n")

                    uri = quote(video.as_uri(), safe="")
                    self.assertEqual(send("GET", uri), "OK\t")
                    self.assertEqual(ReelTag.get_library_video_count(db_path), 0)
                    self.assertEqual(send(uri, quote("first, café", safe="")), "OK")
                    self.assertEqual(unquote(send("GET", uri)), "OK\tcafé, first")
                    self.assertEqual(
                        send("SET", uri, quote("café, new", safe="")), "OK"
                    )
                    self.assertEqual(unquote(send("GET", uri)), "OK\tcafé, new")
                    self.assertEqual(send("SET", uri, ""), "OK")
                    self.assertEqual(send("GET", uri), "OK\t")
                    self.assertTrue(callbacks_complete.wait(5))
                    self.assertEqual(len(callbacks), 3)
                    self.assertTrue(
                        send("GET", quote("https://example.com/v", safe="")).startswith(
                            "ERROR\t"
                        )
                    )
                    self.assertTrue(send("SET", uri).startswith("ERROR\t"))
                finally:
                    server.shutdown()
                    thread.join()

    def test_lookup_matches_video_moved_since_registration(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            db_path = root / "tags.sqlite3"
            original = root / "original.mp4"
            moved = root / "moved.mp4"
            original.write_bytes(b"same content")
            ReelTag.initialize_database(db_path)
            ReelTag.add_video_tags(db_path, str(original), ["old"])
            original.rename(moved)
            with (
                mock.patch.object(ReelTag, "DB_PATH", db_path),
                mock.patch.object(ReelTag, "DB_DIR", root),
            ):
                self.assertEqual(
                    ReelTag.get_tags_from_media_uri(moved.as_uri()), ["old"]
                )
                ReelTag.replace_tags_from_media_uri(moved.as_uri(), "new")
                self.assertEqual(ReelTag.get_video_tags(db_path, str(moved)), ["new"])

    @unittest.skipUnless(shutil.which("vlc"), "VLC unavailable")
    @unittest.skipIf(
        hasattr(os, "geteuid") and os.geteuid() == 0, "VLC refuses to run as root"
    )
    def test_vlc_real_network_waits_for_bridge_responses(self) -> None:
        class DelayedHandler(ReelTag.LiveTagRequestHandler):
            def handle(self) -> None:
                time.sleep(0.15)
                super().handle()

        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            db_path = root / "tags.sqlite3"
            video = root / "video.mp4"
            video.write_bytes(b"video")
            ReelTag.initialize_database(db_path)
            ReelTag.add_video_tags(db_path, str(video), ["old"])
            lua_dir = root / "data" / "vlc" / "lua" / "intf"
            lua_dir.mkdir(parents=True)
            source_dir = Path(__file__).parent
            shutil.copyfile(
                source_dir / "test_vlc_network.lua", lua_dir / "reeltag_test.lua"
            )
            result_path = root / "result"
            extension_path = root / "reeltag.lua"

            with (
                mock.patch.object(ReelTag, "DB_PATH", db_path),
                mock.patch.object(ReelTag, "DB_DIR", root),
                socketserver.ThreadingTCPServer(
                    ("127.0.0.1", 0), DelayedHandler
                ) as server,
            ):
                extension = (
                    source_dir.parent / "integrations" / "vlc" / "ReelTags_vlc.lua"
                ).read_text()
                bridge_marker = "request_service(\n        47653,"
                self.assertIn(bridge_marker, extension)
                extension_path.write_text(
                    extension.replace(
                        bridge_marker,
                        f"request_service(\n        {server.server_address[1]},",
                    )
                )
                thread = threading.Thread(target=server.serve_forever)
                thread.start()
                try:
                    environment = os.environ.copy()
                    environment.update(
                        {
                            "HOME": str(root),
                            "XDG_DATA_HOME": str(root / "data"),
                            "XDG_CONFIG_HOME": str(root / "config"),
                            "XDG_CACHE_HOME": str(root / "cache"),
                            "REELTAG_TEST_RESULT": str(result_path),
                            "REELTAG_TEST_URI": video.as_uri(),
                            "REELTAG_TEST_EXTENSION": str(extension_path),
                        }
                    )
                    process = subprocess.run(
                        [
                            "vlc",
                            "--intf",
                            "luaintf",
                            "--lua-intf",
                            "reeltag_test",
                            "--no-video",
                            "--no-audio",
                            "--ignore-config",
                        ],
                        env=environment,
                        capture_output=True,
                        text=True,
                        timeout=20,
                    )
                    self.assertTrue(result_path.exists(), process.stderr)
                    self.assertEqual(result_path.read_text(), "OK", process.stderr)
                    self.assertEqual(process.returncode, 0, process.stderr)
                    self.assertEqual(
                        ReelTag.get_video_tags(db_path, str(video)), ["café", "new"]
                    )
                finally:
                    server.shutdown()
                    thread.join()

    @unittest.skipUnless(shutil.which("lua"), "Lua interpreter unavailable")
    def test_vlc_extension_dialog(self) -> None:
        subprocess.run(
            [
                "lua",
                str(Path(__file__).with_name("test_vlc_extension.lua")),
                str(
                    Path(__file__).resolve().parent.parent
                    / "integrations"
                    / "vlc"
                    / "ReelTags_vlc.lua"
                ),
            ],
            cwd=Path(__file__).resolve().parent.parent,
            check=True,
        )
