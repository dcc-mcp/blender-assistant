"""One floating AuroraView window, scoped to one Blender registration."""

import logging
from inspect import signature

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
        options = _theme_options(self._bpy, WebBridge)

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
                    **options,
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
