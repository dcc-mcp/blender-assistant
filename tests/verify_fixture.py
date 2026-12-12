"""Offline contract tests for the separate, operator-owned Blender smoke script.

Run with standard CPython and pass the path to blender-distribution-v1.py.
All payloads are inert. No Blender or native library is loaded.
"""

import hashlib
import importlib.util
import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

V1 = None
INSTANCE = "b6f4f798-609b-4025-8662-8cf95f976543"


def digest(data):
    return hashlib.sha256(data).hexdigest()


class FixtureTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.current = self.root / "DCC Buddy's kit" / "current"
        self.runtime = self.root / "Wheel target"
        self.args = ["--prefix", str(self.current.parent), "--runtime", str(self.runtime)]
        pins = {}
        for package in V1.RUNTIME_PINS:
            path = self.runtime / package / "__init__.py"
            self.write(path, b"raise AssertionError('do not import runtime')\n")
            pins[package] = digest(f"{package}/__init__.py {digest(path.read_bytes())}\n".encode())
        self.swap("RUNTIME_PINS", pins)
        self.swap("SERVICE_PIN", digest(b"inert service"))
        self.swap("ROOT", self.root)
        for module in ("__init__", "context", "desktop", "web_bridge", "bundle", "surface"):
            self.write(self.current / V1.SDK / (module + ".py"), b"raise AssertionError\n")
        for module in ("__init__", "_addon", "_context", "_window"):
            self.write(
                self.current / "python/blender_assistant" / (module + ".py"),
                b"raise AssertionError\n",
            )
        self.write(self.current / V1.SERVICE, b"inert service")
        self.write(self.current / V1.SERVICE_MARKER, (V1.SERVICE_PIN + "\n").encode())
        self.write(self.current / V1.WEB_MARKER, (V1.WEB_PIN + "\n").encode())
        self.write(self.current / V1.SDK / "_web/index.html", b"inert")
        self.write(self.current / V1.SDK / "_web/host.js", b"inert")
        self.save_manifest()

    def swap(self, name, value):
        active = patch.object(V1, name, value)
        active.start()
        self.addCleanup(active.stop)

    @staticmethod
    def write(path, data):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)

    def save_manifest(self):
        path = self.current / "manifest.json"
        meta = {
            "service": {"name": "dcc-buddy-service.exe", "sha256": V1.SERVICE_PIN},
            "web": {"sha256": V1.WEB_PIN},
            "files": {
                file.relative_to(self.current).as_posix(): digest(file.read_bytes())
                for file in self.current.rglob("*")
                if file.is_file() and file != path
            },
        }
        path.write_bytes(json.dumps(meta).encode())
        self.pin = digest(path.read_bytes())

    def command(self, mode="--check"):
        return [mode, *self.args, "--manifest-sha256", self.pin]

    def test_check_and_print_are_offline_and_non_mutating(self):
        before = set(self.root.rglob("*"))
        environment = os.environ.copy()
        search = sys.path.copy()
        with redirect_stdout(io.StringIO()) as report:
            self.assertEqual(V1.offline(self.command()), 0)
        self.assertEqual(json.loads(report.getvalue())["status"], "verified")
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(V1.offline(self.command("--print-launch")), 0)
        line = output.getvalue().strip()
        self.assertTrue(line.startswith("dcc-cua launch "))
        self.assertIn("'--new-instance'", line)
        self.assertIn("'--factory-startup'", line)
        self.assertIn("Buddy''s kit", line)
        self.assertIn(self.pin, line)
        self.assertNotIn("--python-exit-code", line)
        self.assertEqual(set(self.root.rglob("*")), before)
        self.assertEqual(os.environ.copy(), environment)
        self.assertEqual(sys.path, search)

    def test_refuses_untrusted_pin_and_unsafe_task_home(self):
        for bad in ("", "1", "z" * 64):
            with self.assertRaises(V1.Refused):
                V1.parse_args([*self.command()[:-1], bad])
        self.pin = "0" * 64
        with self.assertRaisesRegex(V1.Refused, "manifest SHA"):
            V1.preflight(V1.parse_args(self.command()))
        for home in ("../other", "..", "C:/not-local", "a/b"):
            with self.assertRaises(V1.Refused):
                V1.parse_args([*self.command(), "--task-home", home])

    def test_refuses_changed_and_unlisted_payloads(self):
        for name in (
            V1.SERVICE,
            V1.SERVICE_MARKER,
            V1.WEB_MARKER,
            V1.SDK + "_web/host.js",
            "python/blender_assistant/_window.py",
            "python/other.py",
        ):
            path = self.current / name
            old = path.read_bytes() if path.exists() else None
            self.write(path, b"changed")
            with self.subTest(name=name), self.assertRaises(V1.Refused):
                V1.preflight(V1.parse_args(self.command()))
            if old is not None:
                self.write(path, old)
            else:
                path.unlink()

    def test_rehashed_markers_still_have_to_match_the_fixed_pins(self):
        for name in (V1.SERVICE_MARKER, V1.WEB_MARKER):
            path = self.current / name
            old = path.read_bytes()
            self.write(path, b"0" * 64 + b"\n")
            self.save_manifest()
            with self.subTest(name=name), self.assertRaises(V1.Refused):
                V1.preflight(V1.parse_args(self.command()))
            self.write(path, old)

    def test_refuses_swapped_auroraview_blender(self):
        self.write(self.runtime / "auroraview_blender/runtime.py", b"changed")
        with self.assertRaisesRegex(V1.Refused, "auroraview_blender"):
            V1.preflight(V1.parse_args(self.command()))

    def test_preexisting_server_and_unknown_launch_never_stop_or_start_anything(self):
        fixture = V1.Fixture(Mock())
        fixture.mark = Mock()
        fixture.api = Mock()
        with self.assertRaises(V1.Refused):
            fixture.start(["--python", "anything"])
        with self.assertRaises(V1.Refused):
            fixture.bind()
        fixture.close()
        fixture.api.start_server.assert_not_called()
        fixture.api.stop_server.assert_not_called()
        fixture.bpy.app.timers.register.assert_not_called()

    def test_only_the_exact_owned_server_is_released(self):
        for change in ("none", "pid", "uuid", "singleton"):
            fixture = V1.Fixture(Mock())
            fixture.mark = Mock()
            server = SimpleNamespace(dcc_pid=os.getpid(), instance_id=INSTANCE, is_running=True)
            fixture.server = server
            fixture.api = Mock()
            fixture.api.get_server.return_value = server
            fixture.instance = fixture.check_identity()
            if change == "singleton":
                fixture.api.get_server.return_value = object()
            if change == "pid":
                server.dcc_pid += 1
            if change == "uuid":
                server.instance_id = INSTANCE[:8]
            if change != "none":
                with self.assertRaises((V1.Refused, ValueError)):
                    fixture.check_identity()
            fixture.close()
            fixture.close()
            self.assertEqual(fixture.api.stop_server.call_count, int(change == "none"))


if __name__ == "__main__":
    spec = importlib.util.spec_from_file_location("distribution_fixture", sys.argv.pop(1))
    V1 = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(V1)
    unittest.main()
