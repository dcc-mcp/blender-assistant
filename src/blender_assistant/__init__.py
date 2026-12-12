"""DCC Buddy for Blender. Safe to import during add-on discovery."""

from ._addon import is_registered, register, show, unregister

bl_info = {
    "name": "DCC Buddy",
    "author": "Long Hao",
    "version": (0, 1, 0),
    "blender": (4, 0, 0),
    "location": "Window > DCC Buddy",
    "description": "Open DCC Buddy for this Blender process",
    "category": "System",
}

__version__ = ".".join(map(str, bl_info["version"]))
__all__ = ["is_registered", "register", "show", "unregister"]
