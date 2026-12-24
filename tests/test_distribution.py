"""Build and stage the add-on in isolation, without importing any host SDK."""

import importlib.metadata
import shutil
import subprocess
import sys
import tempfile
import unittest
from email.parser import BytesParser
from pathlib import Path
from tarfile import open as open_tar
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]


class DistributionTests(unittest.TestCase):
    def test_wheel_is_a_relocatable_blender_addon(self):
        try:
            version = importlib.metadata.version("setuptools")
        except importlib.metadata.PackageNotFoundError:
            self.skipTest("The wheel smoke test needs setuptools >= 77.0.3")
        if tuple(map(int, version.split(".")[:3])) < (77, 0, 3):
            self.skipTest("The wheel smoke test needs setuptools >= 77.0.3")

        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        root = Path(scratch.name)
        source = root / "build source"
        source.mkdir()
        for name in ("README.md", "pyproject.toml", "MANIFEST.in", "LICENSE", "NOTICE"):
            shutil.copyfile(ROOT / name, source / name)
        for directory in ("src", "tests"):
            shutil.copytree(
                ROOT / directory,
                source / directory,
                ignore=shutil.ignore_patterns("__pycache__", "*.egg-info"),
            )
        self._run(
            source,
            "from setuptools.build_meta import build_sdist, build_wheel\n"
            "build_sdist('dist')\n"
            "build_wheel('dist')",
        )
        (sdist,) = (source / "dist").glob("*.tar.gz")
        with open_tar(sdist) as archive:
            names = {item.split("/", 1)[-1] for item in archive.getnames()}
            self.assertIn("src/blender_assistant/blender_manifest.toml", names)
            self.assertIn("tests/doubles.py", names)
        (wheel,) = (source / "dist").glob("*.whl")
        self.assertEqual(wheel.name, "blender_assistant-0.1.0-py3-none-any.whl")
        stage = root / "Private DCC Buddy" / "scripts" / "addons"
        with ZipFile(wheel) as archive:
            prefix = "blender_assistant-0.1.0.dist-info/"
            metadata = BytesParser().parsebytes(archive.read(prefix + "METADATA"))
            self.assertEqual(metadata["Name"], "blender-assistant")
            self.assertEqual(metadata["Version"], "0.1.0")
            self.assertEqual(metadata.get_all("Requires-Dist"), ["dcc-assistant-host==0.1.0"])
            files = {item for item in archive.namelist() if not item.startswith(prefix)}
            self.assertEqual(
                files,
                {
                    "blender_assistant/__init__.py",
                    "blender_assistant/_addon.py",
                    "blender_assistant/_context.py",
                    "blender_assistant/_dock.py",
                    "blender_assistant/_window.py",
                    "blender_assistant/deploy.py",
                    "blender_assistant/blender_manifest.toml",
                },
            )
            archive.extractall(stage, members=files)
        manifest = (stage / "blender_assistant" / "blender_manifest.toml").read_text("utf-8")
        self.assertIn('id = "blender_assistant"', manifest)
        self.assertIn('version = "0.1.0"', manifest)
        self._run(
            stage,
            """
import sys
from pathlib import Path
sys.path.insert(0, str(Path.cwd()))
import blender_assistant as addon
assert Path(addon.__file__).parent.samefile(Path.cwd() / "blender_assistant")
assert addon.bl_info["version"] == (0, 1, 0)
assert addon.__version__ == "0.1.0"
assert all(callable(getattr(addon, name)) for name in ("register", "unregister", "show"))
addon.unregister()
blocked = {"bpy", "dcc_mcp_blender", "auroraview_blender", "dcc_assistant_host"}
assert blocked.isdisjoint(sys.modules)
""",
        )

    def _run(self, cwd, script):
        result = subprocess.run(
            [sys.executable, "-I", "-B", "-c", script],
            cwd=cwd,
            capture_output=True,
            text=True,
            timeout=90,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
