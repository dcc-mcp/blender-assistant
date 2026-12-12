"""No Blender, AuroraView, MCP, frontend, or service is required."""

import importlib
import os
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
from uuid import UUID

from doubles import INSTANCE, Blender, Runtime

SRC = Path(__file__).resolve().parents[1] / "src"
NEXT_ID = "dc339164-b399-4447-8beb-ec9ea0988720"


class AddonTests(unittest.TestCase):
    def setUp(self):
        modules = patch.dict(sys.modules)
        modules.start()
        self.addCleanup(modules.stop)
        for name in tuple(sys.modules):
            if name == "blender_assistant" or name.startswith("blender_assistant."):
                del sys.modules[name]
        for name in ("bpy", "auroraview_blender", "dcc_mcp_blender", "dcc_assistant_host"):
            sys.modules[name] = None
        with patch.object(sys, "path", [str(SRC), *sys.path]):
            self.addon = importlib.import_module("blender_assistant")
        self.addCleanup(self.addon.unregister)
        self.bpy = Blender()
        sys.modules["bpy"] = self.bpy
        self.handlers = self.bpy.app.handlers
        self.timers = self.bpy.app.timers
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.entry = Path(scratch.name) / "DCC Buddy" / "index.html"
        self.runtime = Runtime(self.entry)

    def test_discovery_and_registration_are_lazy_and_idempotent(self):
        self.assertEqual(self.addon.bl_info["name"], "DCC Buddy")
        self.assertEqual(self.addon.bl_info["version"], (0, 1, 0))
        self.addon.unregister()
        self.addon.register()
        self.addon.register()
        self.assertEqual(len(self.bpy.classes), 1)
        self.assertEqual(len(self.handlers.load_pre), 1)
        self.assertEqual(len(self.handlers.exit_pre), 1)
        self.assertFalse(self.timers.callbacks)
        (draw,) = self.bpy.menu
        menu = SimpleNamespace(layout=Mock())
        draw(menu, None)
        menu.layout.operator.assert_called_once_with("dcc_buddy.show")
        self.assertEqual(self.bpy.classes[0].bl_idname, "dcc_buddy.show")
        with patch.object(sys, "path", [str(SRC), *sys.path]):
            importlib.reload(self.addon).register()
        self.assertEqual(len(self.bpy.menu), 1)
        self.addon.unregister()
        self.addon.unregister()
        self.assertFalse(self.bpy.classes or self.bpy.menu)
        self.assertFalse(self.handlers.load_pre or self.handlers.exit_pre)

    def test_background_and_worker_threads_do_not_register(self):
        self.bpy.app.background = True
        self.addon.register()
        with self.assertRaisesRegex(RuntimeError, "interactive"):
            self.addon.show()
        self.bpy.app.background = False
        with ThreadPoolExecutor(max_workers=1) as worker:
            for call in (self.addon.register, self.addon.show, self.addon.unregister):
                with self.assertRaisesRegex(RuntimeError, "main thread"):
                    worker.submit(call).result()
        self.assertFalse(self.bpy.classes or self.bpy.menu or self.timers.callbacks)

    def test_registration_failure_rolls_back_the_operator(self):
        self.bpy.types.TOPBAR_MT_window = Mock()
        self.bpy.types.TOPBAR_MT_window.append.side_effect = RuntimeError("menu unavailable")
        with self.assertRaisesRegex(RuntimeError, "menu unavailable"):
            self.addon.register()
        self.assertFalse(self.bpy.classes)
        self.bpy.types.TOPBAR_MT_window = self.bpy.menu
        self.addon.register()
        self.assertEqual(len(self.bpy.classes), 1)

    def test_operator_reports_missing_dependencies_and_recovers(self):
        self.addon.register()
        op = self.bpy.classes[0]()
        op.report = Mock()
        self.assertEqual(op.execute(None), {"CANCELLED"})
        self.assertEqual(op.report.call_args.args[0], {"ERROR"})
        self.runtime.install()
        self.assertEqual(op.execute(None), {"FINISHED"})
        self.assertEqual(op.execute(None), {"FINISHED"})
        self.runtime.session.assert_called_once_with(self.bpy)

    def test_only_a_current_process_and_full_nonzero_uuid_can_open(self):
        self.runtime.install()
        for value in (
            None,
            "",
            "bad",
            INSTANCE[:8],
            INSTANCE.replace("-", ""),
            "{" + INSTANCE + "}",
            "urn:uuid:" + INSTANCE,
            str(UUID(int=0)),
            " " + INSTANCE,
            123,
        ):
            with self.subTest(value=value), self.assertRaises(RuntimeError):
                self.runtime.server.instance_id = value
                self.addon.show()
        for server in (
            None,
            SimpleNamespace(instance_id=INSTANCE),
            SimpleNamespace(instance_id=INSTANCE, dcc_pid=os.getpid(), is_running=False),
            SimpleNamespace(instance_id=INSTANCE, dcc_pid=os.getpid() + 1),
        ):
            with self.subTest(server=server), self.assertRaises(RuntimeError):
                self.runtime.server = server
                self.addon.show()
        self.runtime.get_server.side_effect = RuntimeError("stopping")
        with self.assertRaisesRegex(RuntimeError, "valid registration"):
            self.addon.show()
        self.runtime.session.assert_not_called()
        self.runtime.transport.assert_not_called()
        self.runtime.entry.assert_not_called()

    def test_show_passes_only_snapshot_options_before_bootstrapping_the_view(self):
        rt = self.runtime
        rt.install()
        options = {"appearance": {"theme": "light", "colors": {"canvas": "#F5F6F7"}}}
        module = importlib.import_module("blender_assistant._window")
        with patch.object(module, "_theme_options", return_value=options) as read:
            self.addon.show()
            read.assert_called_once_with(self.bpy, rt.bridge)
        self.assertEqual(rt.bridge.call_args.kwargs["appearance"], options["appearance"])

    def test_show_reuses_one_live_view_and_supplies_the_bridge_contract(self):
        rt = self.runtime
        rt.install()
        rt.server.instance_id = INSTANCE.upper()
        view = self.addon.show()
        self.assertIs(view, self.addon.show())
        rt.session.assert_called_once_with(self.bpy)
        rt.entry.assert_called_once_with()
        rt.transport.assert_called_once_with(INSTANCE, "blender")
        rt.bridge.return_value.install.assert_called_once_with()
        (session,) = rt.sessions
        session.start.assert_called_once_with()
        self.assertEqual(session.open.call_args.args, ("org.dcc-mcp.assistant",))
        options = session.open.call_args.kwargs
        self.assertEqual(options["asset_root"], str(self.entry.parent))
        self.assertEqual(options["url"], rt.url)
        self.assertEqual(options["title"], "DCC Buddy")
        self.assertEqual((options["width"], options["height"]), (440, 440))
        for key in ("allow_new_window", "allow_file_protocol", "allow_downloads", "debug"):
            self.assertIs(options[key], False)
        args, kwargs = rt.bridge.call_args
        adapter, url, instance, transport = args
        self.assertEqual((url, instance, transport), (rt.url, INSTANCE, rt.transport.return_value))
        self.assertEqual(kwargs["host_surface"], "blender")
        read_context = kwargs["read_context"]
        context = read_context()
        self.assertEqual(context.source, "blender-panel")
        self.assertEqual(context.dcc, "blender")
        self.assertEqual(context.instance_id, INSTANCE)
        self.assertEqual(adapter.current_url, rt.url)
        view.get_current_url.return_value = None
        self.assertEqual(adapter.current_url, "")
        callback = Mock()
        adapter.loadStarted.connect(callback)
        event, handler = view.on.call_args.args
        self.assertEqual(event, "navigation_started")
        handler({})
        callback.assert_called_once_with()
        self.assertEqual(self.timers.tick(), 0.5)
        rt.bridge.return_value.bootstrap.assert_called_once_with()
        rt.server.dcc_pid += 1
        self.assertIsNone(read_context().instance_id)
        self.assertIsNone(self.timers.tick())
        session.stop.assert_called_once_with()
        rt.bridge.return_value.close.assert_called_once_with()
        self.assertTrue(self.bpy.menu)

    def test_new_identity_requires_a_fresh_window_and_does_not_revive_old_timer(self):
        self.runtime.install()
        first = self.addon.show()
        (old_timer,) = self.timers.callbacks
        self.runtime.server.instance_id = UUID(NEXT_ID)
        second = self.addon.show()
        self.assertIsNot(first, second)
        self.runtime.sessions[0].stop.assert_called_once_with()
        self.assertEqual(self.runtime.transport.call_args.args, (NEXT_ID, "blender"))
        self.assertIsNone(old_timer())
        self.assertIs(self.addon.show(), second)
        self.assertEqual(len(self.timers.callbacks), 1)
        self.runtime.server = None
        with self.assertRaises(RuntimeError):
            self.addon.show()
        self.assertFalse(self.timers.callbacks)
        self.runtime.sessions[1].stop.assert_called_once_with()

    def test_user_close_and_file_load_leave_the_menu_usable(self):
        self.runtime.install()
        first = self.addon.show()
        first.is_alive.return_value = False
        self.assertIsNone(self.timers.tick())
        second = self.addon.show()
        self.assertIsNot(first, second)
        self.handlers.load_pre[0]("example.blend")
        self.assertFalse(self.timers.callbacks)
        self.assertEqual(len(self.bpy.menu), 1)
        third = self.addon.show()
        self.assertIsNot(second, third)
        third.is_alive.return_value = False
        self.assertIsNot(third, self.addon.show())
        self.assertEqual(len(self.timers.callbacks), 1)

    def test_exit_and_disable_remove_only_owned_resources(self):
        self.runtime.install()
        other = Mock()
        self.bpy.menu.append(other)
        self.handlers.load_pre.append(other)
        self.handlers.exit_pre.append(other)
        self.addon.show()
        self.timers.register(other)
        self.handlers.exit_pre[-1](None)
        self.addon.unregister()
        self.addon.unregister()
        self.assertEqual(self.timers.callbacks, [other])
        self.assertEqual(self.bpy.menu, [other])
        self.assertEqual(self.handlers.load_pre, [other])
        self.assertEqual(self.handlers.exit_pre, [other])
        self.runtime.sessions[0].stop.assert_called_once_with()
        self.runtime.bridge.return_value.close.assert_called_once_with()

    def test_atexit_fallback_is_released_on_disable(self):
        del self.handlers.exit_pre
        self.runtime.install()
        with patch.object(self.addon._addon, "atexit") as exit_hooks:
            self.addon.show()
            (on_exit,) = exit_hooks.register.call_args.args
            on_exit()
            self.addon.unregister()
            exit_hooks.unregister.assert_called_once_with(on_exit)
        self.assertFalse(self.timers.callbacks)
        self.runtime.sessions[0].stop.assert_called_once_with()

    def test_host_quit_keeps_a_failed_close_available_for_retry(self):
        del self.handlers.exit_pre
        self.handlers.quit_pre = []
        self.runtime.install()
        self.addon.show()
        (session,) = self.runtime.sessions
        self.runtime.bridge.return_value.close.side_effect = [RuntimeError("closing"), None]
        (on_exit,) = self.handlers.quit_pre
        with self.assertLogs("blender_assistant", level="ERROR"):
            on_exit()
        session.stop.assert_called_once_with()
        self.assertFalse(self.timers.callbacks)
        self.addon.unregister()
        self.assertFalse(self.handlers.quit_pre)
        self.assertEqual(self.runtime.bridge.return_value.close.call_count, 2)
        session.stop.assert_called_once_with()

    def test_reentrant_show_never_starts_a_second_session(self):
        self.runtime.install()

        def during_install():
            with self.assertRaisesRegex(RuntimeError, "already opening"):
                self.addon.show()

        self.runtime.bridge.return_value.install.side_effect = during_install
        self.assertIs(self.addon.show(), self.addon.show())
        self.runtime.session.assert_called_once_with(self.bpy)
        self.assertEqual(len(self.timers.callbacks), 1)

    def test_missing_assets_cannot_open_an_unverified_view(self):
        self.runtime.install()
        self.runtime.entry.side_effect = RuntimeError("missing packaged entry")
        with self.assertRaisesRegex(RuntimeError, "missing packaged entry"):
            self.addon.show()
        self.runtime.session.assert_not_called()
        self.runtime.transport.assert_not_called()
        self.assertFalse(self.timers.callbacks)

    def test_partial_window_setup_is_rolled_back_and_can_retry(self):
        rt = self.runtime
        rt.install()
        rt.bridge.side_effect = RuntimeError("constructor")
        with self.assertRaisesRegex(RuntimeError, "constructor"):
            self.addon.show()
        rt.transport.return_value.close.assert_called_once_with()
        rt.sessions[0].stop.assert_called_once_with()
        rt.bridge.side_effect = None
        rt.bridge.return_value.install.side_effect = RuntimeError("install")
        with self.assertRaisesRegex(RuntimeError, "install"):
            self.addon.show()
        rt.sessions[1].stop.assert_called_once_with()
        rt.bridge.return_value.close.assert_called_once_with()
        rt.bridge.return_value.install.side_effect = None
        with patch.object(self.timers, "register", side_effect=RuntimeError("timer")):
            with self.assertRaisesRegex(RuntimeError, "timer"):
                self.addon.show()
        rt.sessions[2].stop.assert_called_once_with()
        self.assertFalse(self.timers.callbacks)
        self.addon.show()
        self.assertEqual(len(self.timers.callbacks), 1)

    def test_bootstrap_failure_releases_window(self):
        self.runtime.install()
        self.addon.show()
        self.runtime.bridge.return_value.bootstrap.side_effect = RuntimeError("lost view")
        with self.assertLogs("blender_assistant", level="ERROR"):
            self.assertIsNone(self.timers.tick())
        self.runtime.sessions[0].stop.assert_called_once_with()
        self.assertFalse(self.timers.callbacks)

    def test_failed_shutdown_keeps_ownership_for_retry(self):
        self.runtime.install()
        self.addon.show()
        (session,) = self.runtime.sessions
        session.stop.side_effect = [RuntimeError("busy"), None]
        with self.assertRaisesRegex(RuntimeError, "Retry unregister"):
            self.addon.unregister()
        self.assertFalse(self.bpy.classes or self.bpy.menu or self.timers.callbacks)
        self.addon.unregister()
        self.assertEqual(session.stop.call_count, 2)
        self.runtime.bridge.return_value.close.assert_called_once_with()
