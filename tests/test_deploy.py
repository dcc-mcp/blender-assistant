"""Test the stand-alone entry using disposable directories and fake Blender."""

import hashlib
import importlib.util
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from doubles import Blender

PACKAGE = Path(__file__).resolve().parents[1] / "src" / "blender_assistant"


def load_file(path):
    spec = importlib.util.spec_from_file_location("test_blender_loader", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


deploy = load_file(PACKAGE / "deploy.py")


class DeploymentTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.directory = Path(temp.name).resolve()
        self.prefix = self.directory / "DCC Buddy"
        self.current = self.prefix / "current"
        self.python = self.current / "python"
        self.scripts = self.directory / "Private scripts"
        self.scripts.mkdir()
        self.entry = self.scripts / "addons" / "dcc_buddy_blender.py"
        self.runtime = self.directory / "Offline runtime"
        for name in (
            "dcc_mcp_blender",
            "dcc_mcp_core",
            "dcc_mcp_server",
            "auroraview",
            "auroraview_blender",
        ):
            module = self.runtime / name / "__init__.py"
            module.parent.mkdir(parents=True)
            module.write_text("raise AssertionError('not needed during registration')\n", "utf-8")
        host = self.python / "dcc_assistant_host"
        host.mkdir(parents=True)
        (host / "__init__.py").write_text("raise AssertionError('premature SDK import')\n", "utf-8")
        shutil.copytree(
            PACKAGE, self.python / "blender_assistant", ignore=shutil.ignore_patterns("__pycache__")
        )
        self.manifest = self.current / "manifest.json"
        files = {
            p.relative_to(self.current).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in self.python.rglob("*")
            if p.is_file()
        }
        self.manifest.write_text(json.dumps({"files": files}), "utf-8")
        self.pin = hashlib.sha256(self.manifest.read_bytes()).hexdigest()

        modules = patch.dict(sys.modules)
        modules.start()
        self.addCleanup(modules.stop)
        for name in tuple(sys.modules):
            if name.split(".")[0] in {"blender_assistant", "dcc_assistant_host"}:
                del sys.modules[name]
        paths = patch.object(sys, "path", sys.path.copy())
        paths.start()
        self.addCleanup(paths.stop)
        self.bpy = Blender()
        sys.modules["bpy"] = self.bpy

    def stage(self, action, pin=None):
        return deploy.stage(action, self.scripts, self.prefix, pin or self.pin, self.runtime)

    def test_repeated_install_enable_disable_and_uninstall(self):
        original = sys.path.copy()
        self.assertEqual(self.stage("install"), "installed")
        contents = self.entry.read_bytes()
        self.assertEqual(self.stage("install"), "installed")
        self.assertEqual(self.stage("check"), "installed")
        self.assertEqual(contents, self.entry.read_bytes())
        self.assertEqual([self.entry], list(self.entry.parent.iterdir()))
        self.assertNotIn("blender_assistant", sys.modules)
        loader = load_file(self.entry)
        self.assertEqual(loader.bl_info["name"], "DCC Buddy")
        self.assertEqual(sys.path, original)
        loader.register()
        loader.register()
        self.assertEqual(len(self.bpy.menu), 1)
        self.assertEqual(len(self.bpy.classes), 1)
        self.assertEqual(sys.path[:2], [str(self.python), str(self.runtime)])
        self.assertTrue(sys.modules["blender_assistant"].is_registered())
        self.assertNotIn("dcc_assistant_host", sys.modules)
        loader.unregister()
        loader.unregister()
        self.assertEqual(sys.path, original)
        self.assertFalse(self.bpy.menu or self.bpy.classes)
        loader.register()
        loader.unregister()
        neighbor = self.entry.with_name("other_addon.py")
        neighbor.write_text("# untouched", encoding="utf-8")
        self.assertEqual(self.stage("uninstall"), "removed")
        self.assertEqual(self.stage("uninstall"), "absent")
        self.assertEqual(neighbor.read_text("utf-8"), "# untouched")
        self.assertTrue(self.manifest.exists())

    def test_untrusted_changes_block_enable_but_do_not_block_removal(self):
        with self.assertRaisesRegex(ValueError, "trusted manifest"):
            self.stage("install", "0" * 64)
        self.assertFalse(self.entry.exists())
        self.stage("install")
        loader = load_file(self.entry)
        original = sys.path.copy()
        (self.python / "blender_assistant" / "_addon.py").write_text("raise SystemExit", "utf-8")
        with self.assertRaisesRegex(ValueError, "Unverified"):
            loader.register()
        self.assertEqual(original, sys.path)
        self.assertNotIn("blender_assistant", sys.modules)
        self.manifest.write_text("{}", "utf-8")
        with self.assertRaisesRegex(ValueError, "trusted manifest"):
            self.stage("check")
        self.assertEqual(self.stage("uninstall"), "removed")

    def test_preserves_foreign_or_edited_entry(self):
        self.stage("install")
        self.entry.write_text("# locally modified", encoding="utf-8")
        for action in ("check", "install", "uninstall"):
            with self.subTest(action=action), self.assertRaisesRegex(ValueError, "differs"):
                self.stage(action)
        self.assertEqual(self.entry.read_text("utf-8"), "# locally modified")

    def test_never_takes_over_an_enabled_addon(self):
        self.stage("install")
        owner = load_file(self.entry)
        other = load_file(self.entry)
        owner.register()
        with self.assertRaisesRegex(RuntimeError, "already enabled"):
            other.register()
        other.unregister()
        self.assertEqual(len(self.bpy.menu), 1)
        self.assertIn(str(self.python), sys.path)
        owner.unregister()
        self.assertFalse(self.bpy.menu)

    def test_registration_failure_rolls_back_only_added_paths(self):
        sys.path.append(str(self.runtime))
        original = sys.path.copy()
        self.stage("install")
        loader = load_file(self.entry)
        with patch.object(self.bpy.utils, "register_class", side_effect=RuntimeError("conflict")):
            with self.assertRaisesRegex(RuntimeError, "conflict"):
                loader.register()
        self.assertEqual(sys.path, original)
        self.assertFalse(self.bpy.menu or self.bpy.classes)

    def test_requires_separate_private_roots_and_host_adapter(self):
        with self.assertRaisesRegex(ValueError, "separate"):
            deploy.stage("install", self.current, self.prefix, self.pin, self.runtime)
        (self.runtime / "auroraview_blender" / "__init__.py").unlink()
        with self.assertRaises(FileNotFoundError):
            self.stage("install")
        self.assertFalse(self.entry.exists())
