"""One AuroraView document and one transport per Blender registration."""

import logging
from inspect import signature

from ._context import read_context
from ._dock import Dock, DockUnavailable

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


def _rgb(value):
    """Blender theme RNA exposes gamma-encoded RGB(A) components."""
    if len(value) not in (3, 4) or (len(value) == 4 and value[3] != 1):
        return None
    if not all(type(v) in (float, int) and 0 <= v <= 1 for v in value):
        return None
    return tuple(round(v * 255) for v in value[:3])


def _luminance(rgb):
    def linear(channel):
        v = channel / 255
        return v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4

    return sum(linear(c) * weight for c, weight in zip(rgb, (0.2126, 0.7152, 0.0722), strict=True))


def _readable(a, b):
    if not a or not b:
        return False
    dark, light = sorted((_luminance(a), _luminance(b)))
    return (light + 0.05) / (dark + 0.05) >= 4.5


def _theme_options(bpy, bridge):
    """Snapshot the Properties editor on Blender's main thread at open time."""
    try:
        if "appearance" not in signature(bridge).parameters:
            return {}
        theme = bpy.context.preferences.themes[0]
        area = theme.properties.space
        canvas, text = _rgb(area.back), _rgb(area.text)
        if not _readable(canvas, text):
            return {}
        palette = {"canvas": canvas, "text": text}
        scheme = "dark" if _luminance(canvas) < _luminance(text) else "light"
        ui = theme.user_interface
        inset = _rgb(ui.wcol_text.inner)
        if _readable(inset, text):
            palette["inset"] = inset
        accent = _rgb(ui.wcol_regular.inner_sel)
        on_action = _rgb(ui.wcol_regular.text_sel)
        if _readable(accent, on_action):
            palette.update(accent=accent, action=accent, onAction=on_action)
        colors = {key: "#%02X%02X%02X" % rgb for key, rgb in palette.items()}
        return {"appearance": {"theme": scheme, "colors": colors}}
    except (AttributeError, LookupError, ReferenceError, RuntimeError, TypeError, ValueError):
        # Older Blender / SDK pairs still receive the host-specific fallback theme.
        return {}


class Window:
    def __init__(self, bpy, instance_id):
        self._bpy = bpy
        self._instance_id = instance_id
        self._session = None
        self._bridge = None
        self._dock = None
        self._document = None
        self.mode = None
        self.dock_reason = None
        self.dock_unavailable = False
        # Blender identifies a timer by the exact callback object.
        self._timer = None

    def live_view(self, instance_id):
        if self._timer is None or self._session is None or self._instance_id != instance_id:
            return None
        if self.mode == "DOCK":
            return self._dock if self._dock.is_alive() else None
        view = self._session.views.get(_VIEW_ID)
        return view if view is not None and view.is_alive() else None

    def open(self, mode="AUTO"):
        from auroraview_blender import BlenderSession
        from dcc_assistant_host.bundle import packaged_entry

        self._entry = packaged_entry()
        self._session = BlenderSession(self._bpy)
        self._session.start()
        self._dock = Dock(self._bpy, self._session.scheduler)
        view = self._present(mode)
        self._timer = self._poll
        self._bpy.app.timers.register(self._timer)
        return view

    def _connect(self, adapter, url):
        from dcc_assistant_host.desktop import DesktopSession
        from dcc_assistant_host.web_bridge import WebBridge

        if self._bridge is not None:
            self._bridge.replace_document(adapter, url)
        else:
            transport = DesktopSession(self._instance_id, "blender")
            try:
                self._bridge = WebBridge(
                    adapter,
                    url,
                    self._instance_id,
                    transport,
                    read_context=read_context,
                    host_surface="blender",
                    **_theme_options(self._bpy, WebBridge),
                )
            except BaseException:
                transport.close()
                raise
        self._document = adapter
        return self._bridge

    def _float(self):
        from dcc_assistant_host.surface import assistant_entry_url

        url = assistant_entry_url()

        def configure(view):
            self._connect(_View(view), url).install()

        view = self._session.open(
            _VIEW_ID,
            configure=configure,
            title="DCC Buddy",
            width=440,
            height=440,
            url=url,
            asset_root=str(self._entry.parent),
            debug=False,
            allow_new_window=False,
            allow_file_protocol=False,
            allow_downloads=False,
        )
        if self._bridge is None:
            raise RuntimeError("AuroraView did not configure the DCC Buddy window.")
        return view

    def _present(self, mode):
        if mode in ("AUTO", "DOCK"):
            try:
                view = self._dock.open(self._connect)
            except DockUnavailable as exc:
                if mode == "DOCK":
                    raise
                self.dock_reason = str(exc)
                self.dock_unavailable = exc.unavailable
                _LOG.info("DCC Buddy is using a floating view. %s", self.dock_reason)
            else:
                self.mode = "DOCK"
                self.dock_reason = None
                self.dock_unavailable = False
                return view
        view = self._float()
        self.mode = "FLOAT"
        return view

    def _retire(self, mode):
        if mode == "FLOAT":
            self._session.close(_VIEW_ID)
        else:
            self._dock.retire()

    def move(self, mode):
        """Keep a working document when preflight fails. Never replay an action."""
        before, old = self.mode, self._document
        try:
            view = self._present(mode)
        except Exception:
            if self._document is not old:
                # A new challenge was issued. The old page cannot be authorized again.
                self._retire(before)
                self._present(before)
            raise
        self._retire(before)
        return view

    def _poll(self):
        if self._timer is None:
            return None
        try:
            identity = read_context().instance_id
            if self.mode == "DOCK" and self._instance_id == identity and self._dock.failed:
                _LOG.warning("DCC Buddy editor lost the renderer. Restoring a floating view.")
                try:
                    self.move("FLOAT")
                except Exception:
                    _LOG.exception("DCC Buddy could not restore a floating view")
                    if self.live_view(identity) is not None:
                        return 0.5
                    raise
            if self.live_view(identity) is not None:
                if self.mode == "FLOAT":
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
                try:
                    if self._dock is not None:
                        self._dock.close()
                        self._dock = None
                finally:
                    if self._session is not None:
                        self._session.stop()
                        self._session = None
