import hashlib
import os
import shutil
import subprocess
import tarfile
import tempfile
import textwrap
import unittest
from pathlib import Path


class PortableWorkflowTests(unittest.TestCase):
    def test_windows_build_uses_chocolatey_package_binaries(self) -> None:
        project = Path(__file__).resolve().parents[1]
        workflow = (
            project / ".github" / "workflows" / "portable-builds.yml"
        ).read_text(encoding="utf-8")

        self.assertIn("Join-Path $env:ChocolateyInstall 'lib/ffmpeg/tools'", workflow)
        self.assertIn("-Filter ffmpeg.exe -File -Recurse", workflow)
        self.assertIn("$ffmpeg.Count -ne 1", workflow)
        self.assertIn("Join-Path $ffmpeg[0].DirectoryName 'ffprobe.exe'", workflow)
        self.assertIn(
            "--require-ffmpeg --ffmpeg-dir $ffmpeg[0].DirectoryName", workflow
        )

    def test_windows_package_is_smoke_tested_before_archiving(self) -> None:
        project = Path(__file__).resolve().parents[1]
        workflow = (
            project / ".github" / "workflows" / "portable-builds.yml"
        ).read_text(encoding="utf-8")
        windows_job = workflow.split("  build-windows:\n", 1)[1].split(
            "  build-linux:\n", 1
        )[0]

        smoke_test = "run: python tests/smoke_portable.py dist"
        archive = "- name: Archive portable package"
        self.assertIn(smoke_test, windows_job)
        self.assertLess(windows_job.index(smoke_test), windows_job.index(archive))

    def test_build_jobs_target_windows_and_fedora_linux(self) -> None:
        project = Path(__file__).resolve().parents[1]
        workflow_path = project / ".github" / "workflows" / "portable-builds.yml"
        workflow = workflow_path.read_text(encoding="utf-8")

        self.assertIn("build-windows:", workflow)
        self.assertIn("runs-on: windows-latest", workflow)
        self.assertIn("build-linux:", workflow)
        self.assertIn("runs-on: ubuntu-latest\n    container: fedora:45", workflow)
        self.assertIn("container: fedora:45", workflow)
        self.assertIn("python3.13 -m venv", workflow)
        self.assertNotIn("ubuntu-22.04", workflow)
        self.assertNotIn("macOS", workflow)
        self.assertNotIn("macos", workflow)

    def test_portable_packages_are_archived_with_complete_contents(self) -> None:
        project = Path(__file__).resolve().parents[1]
        workflow = (
            project / ".github" / "workflows" / "portable-builds.yml"
        ).read_text(encoding="utf-8")

        self.assertIn("Compress-Archive", workflow)
        self.assertIn("ReelTag-Linux-x64.tar.gz", workflow)
        self.assertIn("ReelTag-Windows-x64.zip", workflow)
        self.assertIn("glibc-static", workflow)
        self.assertIn("python3.13-devel", workflow)
        self.assertIn("zlib-ng-compat-static", workflow)
        for package in (
            "bzip2-libs",
            "dbus-libs",
            "fontconfig",
            "freetype",
            "mesa-libGL",
            "xcb-util-keysyms",
            "xcb-util-wm",
        ):
            self.assertIn(package, workflow)
        self.assertIn("--extra-libs=-lm", workflow)
        self.assertIn('"$RUNNER_TEMP/zlib-ng-source/LICENSE.md"', workflow)

    def test_fedora_python_uses_native_python_with_ssl_support(self) -> None:
        project = Path(__file__).resolve().parents[1]
        workflow = (
            project / ".github" / "workflows" / "portable-builds.yml"
        ).read_text(encoding="utf-8")
        linux_job = workflow.split("  build-linux:\n", 1)[1]
        prerequisites = linux_job.split("      - name: Check out repository", 1)[0]

        self.assertIn("python3.13", prerequisites)
        self.assertIn("python3.13-devel", prerequisites)
        self.assertIn("python3.13 -m venv", linux_job)
        self.assertNotIn("uses: actions/setup-python@v5", linux_job)
        self.assertLess(
            linux_job.index('"$RUNNER_TEMP/venv/bin/python" -c "import ssl;'),
            linux_job.index("      - name: Build static FFmpeg on Fedora"),
        )

    def test_fedora_installs_and_checks_qt_runtime_before_packaging(self) -> None:
        project = Path(__file__).resolve().parents[1]
        workflow = (
            project / ".github" / "workflows" / "portable-builds.yml"
        ).read_text(encoding="utf-8")
        linux_job = workflow.split("  build-linux:\n", 1)[1]
        prerequisites = linux_job.split("      - name: Check out repository", 1)[0]
        for package in (
            "bzip2-libs",
            "dbus-libs",
            "fontconfig",
            "freetype",
            "xcb-util-wm",
            "xcb-util-keysyms",
        ):
            self.assertIn(package, prerequisites)
        verification = linux_job.split("      - name: Verify Fedora Qt runtime\n", 1)[
            1
        ].split("      - name: Build portable package on Fedora", 1)[0]
        self.assertIn("QtWidgets.QApplication([])", verification)
        self.assertIn('ldd "$plugin_dir/platforms/libqxcb.so"', verification)
        self.assertIn('*"not found"*) exit 1', verification)

    def test_windows_release_signs_only_with_complete_optional_credentials(
        self,
    ) -> None:
        project = Path(__file__).resolve().parents[1]
        workflow = (
            project / ".github" / "workflows" / "portable-builds.yml"
        ).read_text(encoding="utf-8")
        signing = workflow.split(
            "      - name: Sign Windows executable when configured\n", 1
        )[1].split("      - name: Smoke-test portable package\n", 1)[0]

        self.assertIn("WINDOWS_SIGNING_CERTIFICATE", signing)
        self.assertIn("WINDOWS_SIGNING_PASSWORD", signing)
        self.assertIn("-xor", signing)
        self.assertIn("must both be present or both be absent", signing)
        self.assertIn("UNSIGNED portable/source-available build", signing)
        self.assertIn("SIGNED Authenticode build", signing)
        self.assertIn("WINDOWS-SIGNING-STATUS.txt", signing)
        self.assertIn("signtool.exe", signing)
        self.assertIn(" /fd SHA256 /td SHA256 /tr ", signing)
        self.assertIn(" verify /pa /v ", signing)

    def test_portable_archives_include_verified_checksum_sidecars(self) -> None:
        project = Path(__file__).resolve().parents[1]
        workflow = (
            project / ".github" / "workflows" / "portable-builds.yml"
        ).read_text(encoding="utf-8")

        self.assertIn("Get-FileHash $archive.FullName -Algorithm SHA256", workflow)
        self.assertIn("ReelTag-Windows-x64.zip.sha256", workflow)
        self.assertIn(
            "sha256sum ReelTag-Linux-x64.tar.gz > ReelTag-Linux-x64.tar.gz.sha256",
            workflow,
        )
        self.assertIn("ReelTag-Linux-x64.tar.gz.sha256", workflow)

    def test_tag_workflow_publishes_built_archives_to_github_release(self) -> None:
        project = Path(__file__).resolve().parents[1]
        build_workflow = (
            project / ".github" / "workflows" / "portable-builds.yml"
        ).read_text(encoding="utf-8")
        publish_workflow = (
            project / ".github" / "workflows" / "publish-release.yml"
        ).read_text(encoding="utf-8")

        self.assertIn('workflows: ["Build portable apps"]', publish_workflow)
        self.assertIn(
            "github.event.workflow_run.conclusion == 'success'", publish_workflow
        )
        self.assertIn("github.event.workflow_run.event == 'push'", publish_workflow)
        self.assertIn(
            "startsWith(github.event.workflow_run.head_branch, 'v')",
            publish_workflow,
        )
        self.assertIn("contents: write", publish_workflow)
        self.assertIn("uses: actions/download-artifact@v4", publish_workflow)
        self.assertIn("pattern: ReelTag-*-x64", publish_workflow)
        self.assertIn("run-id: ${{ github.event.workflow_run.id }}", publish_workflow)
        self.assertIn("GH_REPO: ${{ github.repository }}", publish_workflow)
        self.assertIn("name: Verify artifact checksums", publish_workflow)
        self.assertIn("sha256sum -c ReelTag-Linux-x64.tar.gz.sha256", publish_workflow)
        self.assertIn("sha256sum -c ReelTag-Windows-x64.zip.sha256", publish_workflow)
        self.assertIn("SHA256SUMS.txt", publish_workflow)
        self.assertIn(
            "SHA-256 mismatch for $artifact; refusing publication.",
            publish_workflow,
        )
        self.assertIn(
            "Unknown Windows signing status; refusing publication.", publish_workflow
        )
        self.assertIn("UNSIGNED portable/source-available", publish_workflow)
        self.assertIn("SIGNED Authenticode build", publish_workflow)
        self.assertIn("do not provide independent signing", publish_workflow)
        self.assertLess(
            publish_workflow.index("name: Verify artifact checksums"),
            publish_workflow.index("name: Publish verified release assets"),
        )
        self.assertIn('gh release create "$TAG_NAME"', publish_workflow)
        self.assertIn('gh release upload "$TAG_NAME"', publish_workflow)
        self.assertIn("--verify-tag", publish_workflow)
        self.assertIn("--notes-file", publish_workflow)
        self.assertNotIn("  publish-release:\n", build_workflow)

    def test_release_checksum_verification_rejects_tampered_artifacts(self) -> None:
        project = Path(__file__).resolve().parents[1]
        publish_workflow = (
            project / ".github" / "workflows" / "publish-release.yml"
        ).read_text(encoding="utf-8")
        step = publish_workflow.split("      - name: Verify artifact checksums\n", 1)[1]
        command = step.split("        run: |\n", 1)[1].split("\n      - name:", 1)[0]

        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            release_assets = root / "release-assets"
            release_assets.mkdir()
            archives = (
                "ReelTag-Linux-x64.tar.gz",
                "ReelTag-Windows-x64.zip",
            )
            for archive_name in archives:
                contents = f"contents of {archive_name}".encode()
                archive = release_assets / archive_name
                archive.write_bytes(contents)
                checksum = hashlib.sha256(contents).hexdigest()
                (release_assets / f"{archive_name}.sha256").write_text(
                    f"{checksum}  {archive_name}",
                    encoding="ascii",
                )

            result = subprocess.run(
                ["bash", "-e", "-c", textwrap.dedent(command)],
                cwd=root,
                capture_output=True,
                text=True,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            manifest = (release_assets / "SHA256SUMS.txt").read_text(encoding="utf-8")
            self.assertEqual(len(manifest.splitlines()), 2)
            self.assertIn(archives[0], manifest)
            self.assertIn(archives[1], manifest)

            (release_assets / archives[1]).write_bytes(b"tampered")
            rejected = subprocess.run(
                ["bash", "-e", "-c", textwrap.dedent(command)],
                cwd=root,
                capture_output=True,
                text=True,
            )
            self.assertNotEqual(rejected.returncode, 0)
            self.assertIn("SHA-256 mismatch", rejected.stderr)

    @unittest.skipUnless(
        os.name == "posix" and shutil.which("bash") and shutil.which("tar"),
        "Linux archive step requires bash and tar",
    )
    def test_linux_archive_step_includes_package_contents(self) -> None:
        project = Path(__file__).resolve().parents[1]
        workflow = (
            project / ".github" / "workflows" / "portable-builds.yml"
        ).read_text(encoding="utf-8")
        step = workflow.split("      - name: Archive portable package on Linux\n", 1)[1]
        command = step.split("        run: |\n", 1)[1].split("\n      - name:", 1)[0]

        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            package = root / "dist" / "ReelTag-Portable-Linux-x86_64"
            (package / "_internal").mkdir(parents=True)
            (package / "_internal" / "library.so").write_text("library")
            (package / ".hidden").write_text("hidden")

            subprocess.run(
                ["bash", "-e", "-c", textwrap.dedent(command)],
                cwd=root,
                check=True,
            )

            with tarfile.open(root / "ReelTag-Linux-x64.tar.gz") as archive:
                self.assertIn(
                    f"{package.name}/_internal/library.so", archive.getnames()
                )
                self.assertIn(f"{package.name}/.hidden", archive.getnames())


if __name__ == "__main__":
    unittest.main()
