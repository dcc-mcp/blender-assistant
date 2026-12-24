"""Use AuroraView's verified offscreen editor without sharing another add-on's input."""

from html import escape
from urllib.parse import quote

ENTRY = "auroraview://app/__host__.html"


class DockUnavailable(RuntimeError):
    """The active Blender workspace has no temporary native route."""

    unavailable = False


class DockUnsupported(DockUnavailable):
    """The installed runtime lacks the native docking capability."""

    unavailable = True


def _target(context, slot):
    window = getattr(context, "window", None)
    if window is None:
        raise DockUnavailable("Open DCC Buddy from a Blender window.")
    areas = [area for area in window.screen.areas if area.type == "VIEW_3D"]
    for area in areas:
        if slot == (window.as_pointer(), area.as_pointer(), area.spaces.active.as_pointer()):
            return window, area, False
    if not areas:
        raise DockUnavailable("A 3D Viewport is needed to dock DCC Buddy.")
    current = getattr(context, "area", None)
    area = current if current in areas else max(areas, key=lambda a: a.width * a.height)
    return window, area, True


def _document(styles):
    links = "".join(
        '<link rel="stylesheet" href="./{}">'.format(escape(quote(name, safe="/")))
        for name in styles
    )
    return (
        '<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        f"<title>DCC Buddy</title>{links}</head>"
        '<body><main id="root"><p>DCC Buddy · 正在连接</p></main>'
        '<script type="module" src="./__host__.mjs"></script></body></html>'
    )


class _Port:
    """Only the trusted top-level document receives these three native methods."""

    is_loading = False
    current_url = ENTRY

    def __init__(self):
        self.bridge = None

    def call(self, name, params):
        bridge = self.bridge
        if bridge is None or type(params) is not dict:
            raise ValueError("Inactive DCC Buddy document")
        if name == "assistant.ready" and params.keys() == {"nonce"}:
            return bridge.ready(params["nonce"])
        if name == "assistant.submit" and params.keys() == {"nonce", "intent"}:
            return bridge.submit(params["intent"], params["nonce"])
        if name == "assistant.collect" and params.keys() == {"nonce", "ticket"}:
            return bridge.collect(params["ticket"], params["nonce"])
        raise ValueError("Unsupported DCC Buddy operation")


class Dock:
    """Own one operator, one borrowed scheduler and at most one verified document."""

    def __init__(self, bpy, scheduler):
        self.bpy = bpy
        self.scheduler = scheduler
        self.editor = None
        self._operator = None
        self._port = None
        self._surface = None
        self._slot = None

    def is_alive(self):
        manager = self.editor.manager if self.editor else None
        return self._port is not None and manager is not None and self._surface in manager.surfaces

    @property
    def failed(self):
        if self.editor is None:
            return False
        if self.editor.last_error:
            return True
        manager = self.editor.manager
        return bool(manager and manager.last_error)

    def _setup(self):
        try:
            from auroraview_blender import editor_input_class
            from auroraview_blender.docking import DockSession, packaged_renderer
            from dcc_assistant_host.bundle import packaged_assets
            from dcc_assistant_host.web_bridge import WebBridge
        except ImportError as exc:
            raise DockUnsupported("This installation supports floating windows only.") from exc
        if not callable(getattr(WebBridge, "replace_document", None)):
            raise DockUnsupported("The host bridge does not support changing views.")
        try:
            renderer = packaged_renderer(self.bpy.context)
        except (ImportError, RuntimeError) as exc:
            raise DockUnsupported(str(exc)) from exc
        try:
            root, pins, styles = packaged_assets()
        except (ImportError, RuntimeError) as exc:
            raise DockUnsupported(str(exc)) from exc
        if self._operator is None:
            operator = editor_input_class("dcc_buddy", lambda: self.editor, bpy=self.bpy)
            self.bpy.utils.register_class(operator)
            self._operator = operator
        self.editor = DockSession(
            self.bpy,
            self.scheduler,
            renderer_factory=renderer,
            input_operator=self.bpy.ops.dcc_buddy.surface_input,
        )
        return {"root": str(root), "assets": pins, "document": _document(styles)}

    def open(self, connect):
        if self.editor is not None and self.editor.manager is not None:
            raise DockUnavailable("The previous editor is still closing.")
        window, area, split = _target(getattr(self.bpy, "context", None), self._slot)
        spec = self._setup()
        port = _Port()
        port.bridge = connect(port, ENTRY)
        self._port = port
        # Trusted module data stays on the private pipe. No nonce is written to disk.
        spec["startup"] = (
            "window.auroraviewAssetBaseUrl = new URL('./', document.baseURI).href;\n"
            + port.bridge.bootstrap_script()
        )
        try:
            with self.bpy.context.temp_override(window=window, area=area):
                self._surface = self.editor.open(
                    self.bpy.context, split=split, package=spec, backend=port
                )
        except BaseException:
            self.retire()
            raise
        return self

    def retire(self):
        if self._port is not None:
            self._port.bridge = None
            self._port = None
        if self.editor is None or self.editor.manager is None:
            return
        manager = self.editor.manager
        if self._surface in manager.surfaces:
            # Reuse the same restored area on return only while all three identities match.
            info = manager.get_info(self._surface)
            manager.close(self._surface)
            self._surface = None
            self._slot = None
            window = getattr(self.bpy.context, "window", None)
            if window and window.as_pointer() == info["window_pointer"]:
                for area in window.screen.areas:
                    if area.as_pointer() == info["area_pointer"] and area.type == "VIEW_3D":
                        self._slot = (
                            window.as_pointer(),
                            area.as_pointer(),
                            area.spaces.active.as_pointer(),
                        )
        self.editor.stop(force=False)

    def close(self):
        self.retire()
        if self.editor is not None:
            self.editor.stop(force=True)
            self.editor = None
        if self._operator is not None:
            self.bpy.utils.unregister_class(self._operator)
            self._operator = None
