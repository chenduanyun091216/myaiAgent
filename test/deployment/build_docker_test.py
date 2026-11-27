import gzip
import itertools
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[2]
MOCK_DOCKER = '''#!/usr/bin/env python3
import json
import os
import sys

args = sys.argv[1:]
with open(os.environ["MOCK_LOG"], "a") as log:
    log.write(json.dumps(args) + "\\n")
operation = args[0]
if operation == "build":
    operation = "deps" if "dockerfile.deps" in args else "app"
if operation == os.environ.get("MOCK_FAIL"):
    sys.stdout.write("partial output")
    sys.exit(9)
if operation == "image":
    if os.environ.get("MOCK_MISSING"):
        sys.exit(1)
    print(os.environ["MOCK_PLATFORM"])
if operation == "save":
    sys.stdout.write("image-tar-data")
'''


class BuildDockerTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="jxai-build-script-test-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        shutil.copy2(ROOT / "build_docker.sh", self.root / "build_docker.sh")
        self.bin = self.root / "bin"
        self.bin.mkdir()
        docker = self.bin / "docker"
        docker.write_text(MOCK_DOCKER)
        docker.chmod(0o755)
        self.log = self.root / "docker.jsonl"
        self.archive = self.root / "jxaiagent-app.tar.gz"

    def run_script(self, answers, platform="linux/amd64", version="", **overrides):
        self.log.unlink(missing_ok=True)
        self.archive.write_bytes(b"old-archive")
        env = dict(os.environ, PATH=f"{self.bin}:{os.environ['PATH']}",
                   MOCK_LOG=str(self.log), MOCK_PLATFORM=platform)
        env.update(overrides)
        result = subprocess.run(
            ["bash", str(self.root / "build_docker.sh")],
            input=version + "\n" + answers, text=True, capture_output=True, env=env, cwd="/tmp",
        )
        calls = [json.loads(line) for line in self.log.read_text().splitlines()] if self.log.exists() else []
        self.assertFalse(list(self.root.glob(".jxaiagent-app.tar.gz.*")))
        return result, calls

    def test_all_platform_update_export_and_mode_choices(self):
        for platform_choice, update, export, mode in itertools.product((1, 2), repeat=4):
            with self.subTest(platform=platform_choice, update=update, export=export, mode=mode):
                arch = "amd64" if platform_choice == 1 else "arm64"
                result, calls = self.run_script(
                    f"{platform_choice}\n{update}\n{export}\n{mode}\n", platform=f"linux/{arch}",
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                builds = [call for call in calls if call[0] == "build"]
                self.assertEqual(len(builds), 2 if update == 1 else 1)
                for call in builds:
                    self.assertEqual(call[call.index("--platform") + 1], f"linux/{arch}")
                self.assertIn(f"DEPS_IMAGE=jxaiagent-deps:{arch}", builds[-1])
                self.assertIn("APP_ENV=testing" if mode == 2 else "APP_ENV=production", builds[-1])
                self.assertIn("DOCKER_TEST=1" if mode == 2 else "DOCKER_TEST=0", builds[-1])
                if update == 1:
                    self.assertFalse(any(arg.startswith(("APP_ENV=", "DOCKER_TEST=")) for arg in builds[0]))
                self.assertIn("jxaiagent-app:latest", builds[-1])
                image_calls = [call[:2] for call in calls if call[0] == "image"]
                self.assertEqual(image_calls, [["image", "inspect"]])
                if export == 1:
                    self.assertEqual(gzip.decompress(self.archive.read_bytes()), b"image-tar-data")
                    self.assertIn(["save", "jxaiagent-app:latest"], calls)
                else:
                    self.assertEqual(self.archive.read_bytes(), b"old-archive")
                    self.assertFalse(any(call[0] == "save" for call in calls))

    def test_invalid_choices_retry_and_eof_cancels(self):
        result, _ = self.run_script("bad\n1\n0\n2\n3\n2\nbad\n1\n")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.count("请输入 1 或 2。"), 4)
        result, calls = self.run_script("1\n")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(calls, [])

    def test_custom_version_is_used_for_build_and_export(self):
        result, calls = self.run_script("1\n2\n1\n1\n", version="v2.3.3")
        self.assertEqual(result.returncode, 0, result.stderr)
        build = next(call for call in calls if call[0] == "build")
        self.assertEqual(build[build.index("-t") + 1], "jxaiagent-app:v2.3.3")
        self.assertIn(["save", "jxaiagent-app:v2.3.3"], calls)
        self.assertEqual(gzip.decompress(self.archive.read_bytes()), b"image-tar-data")

    def test_invalid_versions_retry_before_platform_prompt(self):
        for version in ("bad/tag", "bad:tag", "-bad", ".bad", "a" * 129, "bad tag"):
            with self.subTest(version=version):
                result, calls = self.run_script("v2.3.3\n2\n2\n2\n1\n", version=version,
                                                platform="linux/arm64")
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("版本号须为", result.stdout)
                build = next(call for call in calls if call[0] == "build")
                self.assertIn("jxaiagent-app:v2.3.3", build)

    def test_missing_or_wrong_platform_stops_before_business_build(self):
        for settings in ({"MOCK_MISSING": "1"}, {"platform": "linux/arm64"}):
            with self.subTest(settings=settings):
                result, calls = self.run_script("1\n2\n1\n1\n", **settings)
                self.assertNotEqual(result.returncode, 0)
                self.assertFalse(any(call[0] in ("build", "save") for call in calls))
                self.assertEqual(self.archive.read_bytes(), b"old-archive")

    def test_failures_preserve_old_archive_and_stop(self):
        for operation in ("info", "deps", "app", "save"):
            with self.subTest(operation=operation):
                result, calls = self.run_script("1\n1\n1\n1\n", MOCK_FAIL=operation)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(self.archive.read_bytes(), b"old-archive")
                if operation != "save":
                    self.assertFalse(any(call[0] == "save" for call in calls))

    def test_gzip_failure_preserves_old_archive(self):
        gzip_command = self.bin / "gzip"
        gzip_command.write_text("#!/bin/sh\ncat >/dev/null\nprintf partial\nexit 9\n")
        gzip_command.chmod(0o755)
        result, _ = self.run_script("1\n2\n1\n1\n")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.archive.read_bytes(), b"old-archive")


if os.environ.get("JXAI_SKIP_DOCKER_SCRIPT_TESTS") == "1":
    BuildDockerTest = unittest.skip("excluded from the non-Docker regression run")(BuildDockerTest)


if __name__ == "__main__":
    unittest.main()
