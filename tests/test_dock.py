"""Exercise owned Blender routing without a display, network or installed host."""

import contextlib
import importlib
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from doubles import INSTANCE, Blender, Runtime

SRC = Path(__file__).resolve().parents[1] / "src"


class DockedWindowTests(unittest.TestCase):
    def setUp(self):
        modules = patch.dict(sys.modules)
        modules.start()
        self.addCleanup(modules.stop)
        for name in tuple(sys.modules):
            if name == "blender_assistant" or name.startswith("blender_assistant."):
                del sys.modules[name]
        with patch.object(sys, "path", [str(SRC), *sys.path]):
            self.addon = importlib.import_module("blender_assistant")
        self.addCleanup(self.addon.unregister)
        self.bpy = bpy = Blender()
        sys.modules["bpy"] = bpy
        self.area = Mock(type="VIEW_3D", width=900, height=680)
        self.area.as_pointer.return_value = 9
        self.area.spaces.active.as_pointer.return_value = 45
        window = Mock()
        window.as_pointer.return_value = 72
        window.screen.areas = [self.area]
        bpy.context = SimpleNamespace(
            window=window,
            area=Mock(type="TOPBAR"),
            temp_override=Mock(return_value=contextlib.nullcontext()),
        )
        bpy.ops = Mock()
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        entry = Path(scratch.name) / "_web" / "index.html"
        runtime = self.rt = Runtime(entry)
        runtime.install()
        runtime.bridge.return_value.bootstrap_script.return_value = "/* memory-only */"
        self.operator = type("REVIEW_OT_input", (), {})
        sys.modules["auroraview_blender"].editor_input_class = Mock(return_value=self.operator)
        sys.modules["dcc_assistant_host.bundle"].packaged_assets = Mock(
            return_value=(entry.parent, {"host.js": "a" * 64}, ("assets/test.css",))
        )
        self.factory = Mock()
        self.docks = []
        sys.modules["auroraview_blender.docking"] = SimpleNamespace(
            packaged_renderer=self.factory,
            DockSession=Mock(side_effect=self.make_editor),
        )

    def make_editor(self, bpy, scheduler, *, renderer_factory, input_operator):
        self.assertIs(bpy, self.bpy)
        self.assertIs(scheduler, self.rt.sessions[0].scheduler)
        self.assertIs(renderer_factory, self.factory.return_value)
        self.assertIs(input_operator, bpy.ops.dcc_buddy.surface_input)
        manager = Mock(last_error=None, surfaces={"id": object()})
        manager.get_info.return_value = {"window_pointer": 72, "area_pointer": 9}
        editor = Mock(manager=manager, last_error=None)
        editor.open.return_value = "id"
        editor.stop.side_effect = lambda **_: setattr(editor, "manager", None)
        self.docks.append(editor)
        return editor

    def test_native_first_float_and_return_preserve_one_transport(self):
        dock = self.addon.show()
        self.assertTrue(dock.is_alive())
        self.assertIs(self.addon.show(), dock)
        self.rt.sessions[0].open.assert_not_called()
        self.assertEqual(len(self.docks), 1)
        options = self.docks[0].open.call_args.kwargs
        self.assertTrue(options["split"])
        self.assertIn('src="./__host__.mjs"', options["package"]["document"])
        self.assertIn("assets/test.css", options["package"]["document"])
        self.assertNotIn("memory-only", options["package"]["document"])
        self.assertIn("memory-only", options["package"]["startup"])
        self.assertEqual(self.bpy.app.timers.tick(), 0.5)
        self.rt.bridge.return_value.bootstrap.assert_not_called()
        port = options["backend"]
        self.rt.bridge.return_value.ready.return_value = True
        self.assertTrue(port.call("assistant.ready", {"nonce": "proof"}))
        for name, payload in (
            ("blender.context", {}),
            ("assistant.ready", {"nonce": "x", "extra": 0}),
            ("assistant.submit", None),
            ("eval", {}),
        ):
            with self.assertRaises(ValueError):
                port.call(name, payload)
        floated = self.addon.show(mode="FLOAT")
        self.assertIs(floated, self.addon.show())
        with self.assertRaises(ValueError):
            port.call("assistant.ready", {"nonce": "proof"})
        again = self.addon.show(mode="DOCK")
        self.assertIs(dock, again)
        self.assertFalse(self.docks[1].open.call_args.kwargs["split"])
        self.rt.bridge.assert_called_once()
        self.rt.transport.assert_called_once_with(INSTANCE, "blender")
        self.assertEqual(self.rt.bridge.return_value.replace_document.call_count, 2)
        self.rt.bridge.return_value.close.assert_not_called()
        self.addon.unregister()
        self.rt.bridge.return_value.close.assert_called_once_with()
        self.assertEqual(self.bpy.classes, [])
        self.assertFalse(self.bpy.app.timers.callbacks)

    def _menu_options(self):
        (draw,) = self.bpy.menu
        options = []
        menu = SimpleNamespace(layout=Mock())
        menu.layout.operator.side_effect = lambda *args, **kwargs: options.append(
            SimpleNamespace(args=args, kwargs=kwargs, mode="AUTO")
        ) or options[-1]
        draw(menu, None)
        return options

    def test_unavailable_bundle_uses_existing_window_and_never_splits(self):
        self.factory.side_effect = RuntimeError("no packaged renderer")
        original = self.addon.show()
        self.assertFalse(self.docks)
        self.assertIs(original, self.addon.show())
        options = self._menu_options()
        self.assertEqual(len(options), 1)
        self.assertEqual(options[0].args, ("dcc_buddy.show",))
        with self.assertRaisesRegex(RuntimeError, "no packaged renderer"):
            self.addon.show(mode="DOCK")
        self.assertIs(original, self.addon.show())
        self.rt.transport.assert_called_once()

    def test_context_failure_keeps_dock_menu_action_and_recovers_after_retry(self):
        self.bpy.context.window.screen.areas = []
        self.addon.show()
        options = self._menu_options()
        self.assertEqual(len(options), 2)
        self.assertEqual(options[0].args, ("dcc_buddy.show",))
        self.assertEqual(options[1].kwargs["text"], "Dock DCC Buddy")
        self.assertEqual(options[1].mode, "DOCK")

        self.bpy.context.window.screen.areas = [self.area]
        docked = self.addon.show(mode="DOCK")
        self.assertTrue(docked.is_alive())
        self.assertIs(docked, self.addon.show())
        self.rt.bridge.return_value.replace_document.assert_called_once()
        self.rt.transport.assert_called_once()

    def test_pending_write_keeps_the_old_document(self):
        floating = self.addon.show(mode="FLOAT")
        self.rt.bridge.return_value.replace_document.side_effect = RuntimeError("pending action")
        with self.assertRaisesRegex(RuntimeError, "pending action"):
            self.addon.show(mode="DOCK")
        self.assertIs(floating, self.addon.show())
        self.rt.sessions[0].close.assert_not_called()
        self.rt.bridge.return_value.close.assert_not_called()

    def test_changed_registration_releases_dock_without_floating_or_replay(self):
        self.addon.show()
        self.rt.server.instance_id = None
        self.assertIsNone(self.bpy.app.timers.tick())
        self.rt.sessions[0].open.assert_not_called()
        self.rt.bridge.return_value.close.assert_called_once_with()
        self.assertNotIn(self.operator, self.bpy.classes)

    def test_renderer_failure_restores_the_same_session_in_the_floating_route(self):
        self.addon.show()
        self.docks[0].last_error = "renderer disconnected"
        with self.assertLogs("blender_assistant", level="WARNING"):
            self.assertEqual(self.bpy.app.timers.tick(), 0.5)
        self.rt.sessions[0].open.assert_called_once()
        self.rt.transport.assert_called_once()
        self.rt.bridge.return_value.replace_document.assert_called_once()
        self.rt.bridge.return_value.close.assert_not_called()

    def test_renderer_recovery_pending_write_keeps_the_dock_connection(self):
        self.addon.show()
        editor = self.docks[0]
        editor.last_error = "renderer disconnected"
        self.rt.bridge.return_value.replace_document.side_effect = RuntimeError("pending action")
        with self.assertLogs("blender_assistant", level="ERROR"):
            self.assertEqual(self.bpy.app.timers.tick(), 0.5)
        self.assertIs(self.addon.show().editor, editor)
        self.rt.bridge.return_value.close.assert_not_called()
        self.bpy.app.timers.tick()
        self.addon.unregister()
        self.rt.bridge.return_value.close.assert_called_once_with()
        editor.stop.assert_called()

    def test_renderer_recovery_failed_dock_retire_keeps_the_floating_successor(self):
        self.addon.show()
        editor = self.docks[0]
        editor.last_error = "renderer disconnected"
        original_stop = editor.stop.side_effect
        editor.stop.side_effect = lambda **kwargs: (
            (_ for _ in ()).throw(RuntimeError("retiring"))
            if not kwargs.get("force")
            else original_stop(**kwargs)
        )
        with self.assertLogs("blender_assistant", level="ERROR"):
            self.assertEqual(self.bpy.app.timers.tick(), 0.5)
        self.assertEqual(self.bpy.app.timers.tick(), 0.5)
        self.assertEqual(self.rt.sessions[0].open.call_count, 1)
        self.rt.bridge.return_value.close.assert_not_called()
        editor.stop.side_effect = original_stop
        self.addon.unregister()
        self.rt.bridge.return_value.close.assert_called_once_with()

    def test_failed_dock_cleanup_still_stops_the_session(self):
        self.addon.show()
        (editor,) = self.docks
        (session,) = self.rt.sessions
        original_stop = editor.stop.side_effect
        editor.stop.side_effect = lambda **kwargs: (
            (_ for _ in ()).throw(RuntimeError("retiring"))
            if kwargs.get("force")
            else original_stop(**kwargs)
        )
        with self.assertRaisesRegex(RuntimeError, "Retry unregister"):
            self.addon.unregister()
        session.stop.assert_called_once_with()
        self.assertFalse(self.bpy.app.timers.callbacks)
        editor.stop.side_effect = original_stop
        self.addon.unregister()

    def test_invalid_display_mode_does_not_open_any_view(self):
        with self.assertRaises(ValueError):
            self.addon.show(mode="unexpected")
        self.rt.transport.assert_not_called()
