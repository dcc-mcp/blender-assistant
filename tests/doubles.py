"""Small in-memory stand-ins for the Blender and native runtime contracts."""

import os
import sys
from types import SimpleNamespace
from unittest.mock import Mock

INSTANCE = "b6f4f798-609b-4025-8662-8cf95f976543"


class Timers:
    def __init__(self):
        self.callbacks = []
        self._running = None

    def register(self, callback, **_):
        self.callbacks.append(callback)

    def is_registered(self, callback):
        return any(item is callback for item in self.callbacks)

    def unregister(self, callback):
        if callback is self._running or not self.is_registered(callback):
            raise ValueError("Expected a registered, idle timer")
        self.callbacks.remove(callback)

    def tick(self):
        (callback,) = self.callbacks
        self._running = callback
        try:
            interval = callback()
        finally:
            self._running = None
        if interval is None:
            self.callbacks.remove(callback)
        return interval


class Blender:
    def __init__(self):
        self.classes = []
        self.menu = []
        self.utils = SimpleNamespace(
            register_class=self.classes.append, unregister_class=self.classes.remove
        )
        self.types = SimpleNamespace(Operator=object, TOPBAR_MT_window=self.menu)
        self.app = SimpleNamespace(
            background=False,
            timers=Timers(),
            handlers=SimpleNamespace(load_pre=[], exit_pre=[], persistent=lambda cb: cb),
        )


class Runtime:
    def __init__(self, entry):
        self.server = SimpleNamespace(instance_id=INSTANCE, dcc_pid=os.getpid())
        self.get_server = Mock(side_effect=lambda: self.server)
        self.session = Mock(side_effect=self._session)
        self.sessions = []
        self.entry = Mock(return_value=entry)
        self.url = "https://auroraview.localhost/index.html"
        self.transport = Mock()
        self.bridge = Mock()

    def install(self):
        sys.modules.update(
            {
                "dcc_mcp_blender.server": SimpleNamespace(get_server=self.get_server),
                "auroraview_blender": SimpleNamespace(BlenderSession=self.session),
                "dcc_assistant_host.context": SimpleNamespace(SourceContext=SimpleNamespace),
                "dcc_assistant_host.bundle": SimpleNamespace(packaged_entry=self.entry),
                "dcc_assistant_host.surface": SimpleNamespace(assistant_entry_url=lambda: self.url),
                "dcc_assistant_host.desktop": SimpleNamespace(DesktopSession=self.transport),
                "dcc_assistant_host.web_bridge": SimpleNamespace(WebBridge=self.bridge),
            }
        )

    def _session(self, bpy):
        session = Mock(views={}, bpy=bpy)
        self.sessions.append(session)

        def open_view(view_id, *, configure, **options):
            view = Mock()
            view.get_current_url.return_value = options["url"]
            view.is_alive.return_value = True
            configure(view)
            session.views[view_id] = view
            return view

        session.open.side_effect = open_view
        return session
