"""Blender registration and main-thread lifetime for DCC Buddy."""

import atexit
import logging
import threading
from functools import partial

from ._context import read_context
from ._window import Window

_LOG = logging.getLogger(__name__)
_registration = None


def _require_main_thread():
    if threading.current_thread() is not threading.main_thread():
        raise RuntimeError("DCC Buddy must run on Blender's main thread.")


def _draw_menu(menu, _context):
    menu.layout.operator("dcc_buddy.show")
    window = _registration.window if _registration is not None else None
    if window is not None and window.mode and not window.dock_unavailable:
        docked = window.mode == "DOCK"
        option = menu.layout.operator(
            "dcc_buddy.show", text="Float DCC Buddy" if docked else "Dock DCC Buddy"
        )
        option.mode = "FLOAT" if docked else "DOCK"


def _remove_handler(handlers, callback):
    if callback in handlers:
        handlers.remove(callback)


class _Registration:
    def __init__(self, bpy):
        self.bpy = bpy
        self._undo = []
        self._window = None
        self._opening = False
        self.enabled = False

    @property
    def window(self):
        return self._window

    def install(self):
        bpy = self.bpy

        class DCC_BUDDY_OT_show(bpy.types.Operator):
            bl_idname = "dcc_buddy.show"
            bl_label = "DCC Buddy"
            bl_description = "Open DCC Buddy for this Blender process"
            if hasattr(bpy, "props"):
                mode: bpy.props.EnumProperty(
                    items=[
                        ("AUTO", "Open", "Prefer a native Blender editor"),
                        ("DOCK", "Dock", "Return to the Blender editor"),
                        ("FLOAT", "Float", "Move the same conversation to a window"),
                    ],
                    default="AUTO",
                    options={"SKIP_SAVE"},
                )

            def execute(self, context):
                try:
                    show(mode=getattr(self, "mode", "AUTO"))
                except Exception as exc:
                    self.report({"ERROR"}, str(exc))
                    return {"CANCELLED"}
                return {"FINISHED"}

        bpy.utils.register_class(DCC_BUDDY_OT_show)
        self._undo.append(partial(bpy.utils.unregister_class, DCC_BUDDY_OT_show))
        menu = bpy.types.TOPBAR_MT_window
        menu.append(_draw_menu)
        self._undo.append(partial(menu.remove, _draw_menu))

        handlers = bpy.app.handlers

        @handlers.persistent
        def release_window(*_args):
            # File loads discard non-persistent timers. Release the old session
            # first, without modifying the handler list during dispatch.
            try:
                self._close_window()
            except Exception:
                _LOG.exception("DCC Buddy window cleanup failed during host teardown")

        handlers.load_pre.append(release_window)
        self._undo.append(partial(_remove_handler, handlers.load_pre, release_window))
        exit_pre = getattr(handlers, "exit_pre", None)
        if exit_pre is None:
            exit_pre = getattr(handlers, "quit_pre", None)
        if exit_pre is None:
            atexit.register(release_window)
            self._undo.append(partial(atexit.unregister, release_window))
        else:
            exit_pre.append(release_window)
            self._undo.append(partial(_remove_handler, exit_pre, release_window))
        self.enabled = True

    def show(self, mode):
        if mode not in ("AUTO", "DOCK", "FLOAT"):
            raise ValueError("Unknown DCC Buddy view mode")
        if self._opening:
            raise RuntimeError("DCC Buddy is already opening.")
        self._opening = True
        moving = False
        try:
            instance_id = read_context().instance_id
            if self._window is not None:
                view = self._window.live_view(instance_id)
                if view is not None:
                    if mode in ("AUTO", self._window.mode):
                        return view
                    moving = True
                    return self._window.move(mode)
                self._close_window()
            if not instance_id:
                raise RuntimeError(
                    "Enable DCC-MCP for Blender and wait for a valid registration "
                    "in this process before opening DCC Buddy."
                )
            self._window = Window(self.bpy, instance_id)
            return self._window.open(mode)
        except BaseException:
            if moving and self._window.live_view(instance_id) is not None:
                raise
            try:
                self._close_window()
            except Exception:
                _LOG.exception("DCC Buddy window cleanup needs a retry")
            raise
        finally:
            self._opening = False

    def _close_window(self):
        if self._window is not None:
            self._window.close()
            self._window = None

    def remove(self):
        self.enabled = False
        errors = []
        try:
            self._close_window()
        except Exception as exc:
            errors.append(exc)
        for release in reversed(self._undo.copy()):
            try:
                release()
            except Exception as exc:
                errors.append(exc)
            else:
                self._undo.remove(release)
        if errors:
            raise RuntimeError("DCC Buddy cleanup failed. Retry unregister().") from errors[0]


def is_registered():
    """Let a deployment entry avoid taking over another registration."""
    return _registration is not None and _registration.enabled


def register():
    """Install the Window menu command without opening a window or starting services."""
    global _registration
    _require_main_thread()
    if _registration is not None:
        if _registration.enabled:
            return
        unregister()

    import bpy

    if bpy.app.background:
        return
    _registration = _Registration(bpy)
    try:
        _registration.install()
    except BaseException:
        try:
            unregister()
        except Exception:
            _LOG.exception("DCC Buddy registration rollback needs a retry")
        raise


def show(*, mode="AUTO"):
    """Return the current live view, lazily registering the add-on if necessary."""
    register()
    if _registration is None:
        raise RuntimeError("DCC Buddy needs an interactive Blender session.")
    return _registration.show(mode)


def unregister():
    """Stop only this add-on's window and remove its native registration."""
    global _registration
    _require_main_thread()
    if _registration is not None:
        _registration.remove()
        _registration = None
