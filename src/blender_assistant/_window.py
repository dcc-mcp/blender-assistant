"""One floating AuroraView window, scoped to one Blender registration."""

import logging

from ._context import read_context

_LOG = logging.getLogger(__name__)
_VIEW_ID = "org.dcc-mcp.assistant"


class _NavigationStarted:
    def __init__(self, view):
        self._view = view

    def connect(self, callback):
        self._view.on("navigation_started", lambda _event: callback())


class _View:
    """Expose Core's public WebView API in the form expected by WebBridge."""

    is_loading = False

    def __init__(self, view):
        self.loadStarted = _NavigationStarted(view)
        self.eval_js = view.eval_js
        self.bind_call = view.bind_call
        self._view = view

    @property
    def current_url(self):
        return self._view.get_current_url() or ""


class Window:
    def __init__(self, bpy, instance_id):
        self._bpy = bpy
        self._instance_id = instance_id
        self._session = None
        self._bridge = None
        # Blender identifies a timer by the exact callback object.
        self._timer = None

    def live_view(self, instance_id):
        if self._timer is None or self._session is None or self._instance_id != instance_id:
            return None
        view = self._session.views.get(_VIEW_ID)
        return view if view is not None and view.is_alive() else None

    def open(self):
        from auroraview_blender import BlenderSession
        from dcc_assistant_host.bundle import packaged_entry
        from dcc_assistant_host.desktop import DesktopSession
        from dcc_assistant_host.surface import assistant_entry_url
        from dcc_assistant_host.web_bridge import WebBridge

        entry = packaged_entry()
        url = assistant_entry_url()

        def configure(view):
            adapter = _View(view)
            transport = DesktopSession(self._instance_id, "blender")
            try:
                self._bridge = WebBridge(
                    adapter,
                    url,
                    self._instance_id,
                    transport,
                    read_context=read_context,
                    host_surface="blender",
                )
            except BaseException:
                transport.close()
                raise
            self._bridge.install()

        self._session = BlenderSession(self._bpy)
        self._session.start()
        view = self._session.open(
            _VIEW_ID,
            configure=configure,
            title="DCC Buddy",
            width=440,
            height=440,
            url=url,
            asset_root=str(entry.parent),
            debug=False,
            allow_new_window=False,
            allow_file_protocol=False,
            allow_downloads=False,
        )
        if self._bridge is None:
            raise RuntimeError("AuroraView did not configure the DCC Buddy window.")
        self._timer = self._poll
        self._bpy.app.timers.register(self._timer)
        return view

    def _poll(self):
        if self._timer is None:
            return None
        try:
            if self.live_view(read_context().instance_id) is not None:
                self._bridge.bootstrap()
                return 0.5
        except Exception:
            _LOG.exception("DCC Buddy window update failed")
        # Return None to retire this timer. Never unregister a running callback.
        self._timer = None
        self.close()
        return None

    def close(self):
        """Try every cleanup step and retain unfinished resources for a retry."""
        try:
            if self._timer is not None:
                timers = self._bpy.app.timers
                if timers.is_registered(self._timer):
                    timers.unregister(self._timer)
                self._timer = None
        finally:
            try:
                if self._bridge is not None:
                    self._bridge.close()
                    self._bridge = None
            finally:
                if self._session is not None:
                    self._session.stop()
                    self._session = None
