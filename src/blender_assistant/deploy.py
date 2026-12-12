"""Stage one reversible Blender add-on entry for an installed DCC Buddy release.

This file doubles as the stand-alone loader. The staging command configures a
copy in the selected private scripts directory. Staging never imports Blender,
the installed payload or native dependencies.
"""

import hashlib
import importlib.util
import json
import os
import re
import stat
import sys
from pathlib import Path

bl_info = {
    "name": "DCC Buddy",
    "author": "Long Hao",
    "version": (0, 1, 0),
    "blender": (4, 0, 0),
    "location": "Window > DCC Buddy",
    "description": "Load DCC Buddy from a verified local installation",
    "category": "System",
}

_CONFIG = None
# Preserve ownership if Blender refreshes the add-on module in place.
_owner = globals().get("_owner")
_paths = globals().get("_paths", [])


def _plain(path, directory=False):
    info = path.lstat()
    if getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise ValueError("Refusing a linked path")
    if not (stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode)):
        raise ValueError("Expected an ordinary directory or file")
    if not directory and info.st_nlink != 1:
        raise ValueError("Refusing a hard-linked file")


def _directory(value):
    path = Path(value)
    if not path.is_absolute() or ".." in path.parts or path == Path(path.anchor):
        raise ValueError("Supply an absolute local directory below a filesystem root")
    for parent in reversed(path.parents):
        _plain(parent, directory=True)
    _plain(path, directory=True)
    return path.resolve(strict=True)


def _verify(config):
    prefix, pin, runtime = config
    root = _directory(Path(prefix) / "current")
    manifest = root / "manifest.json"
    _plain(manifest)
    if manifest.stat().st_size > 8 * 1024 * 1024:
        raise ValueError("Oversized manifest")
    data = manifest.read_bytes()
    if hashlib.sha256(data).hexdigest() != pin:
        raise ValueError("The active release no longer matches the trusted manifest")
    files = json.loads(data)["files"]
    if not isinstance(files, dict):
        raise ValueError("Expected a release file map")
    python = _directory(root / "python")
    # The shared installer owns full kit verification. Recheck the Python
    # sources that the loader can import before exposing the search paths.
    for name in ("blender_assistant", "dcc_assistant_host"):
        package = _directory(python / name)
        expected = {
            key for key in files if key.startswith(f"python/{name}/") and key.endswith(".py")
        }
        actual = set()
        for path in package.iterdir():
            if path.is_dir():
                _plain(path, directory=True)
                if path.name not in {"__pycache__", "_web", "_native"}:
                    raise ValueError("Unexpected package directory")
                continue
            if path.suffix != ".py":
                if path.name != "blender_manifest.toml":
                    raise ValueError("Unexpected package file")
                continue
            _plain(path)
            key = path.relative_to(root).as_posix()
            if hashlib.sha256(path.read_bytes()).hexdigest() != files.get(key):
                raise ValueError("Unverified Python source")
            actual.add(key)
        if actual != expected or f"python/{name}/__init__.py" not in actual:
            raise ValueError("Incomplete Python package")
    roots = [python]
    if runtime:
        deps = _directory(runtime)
        for name in (
            "auroraview",
            "auroraview_blender",
            "dcc_mcp_core",
            "dcc_mcp_blender",
            "dcc_mcp_server",
        ):
            _plain(_directory(deps / name) / "__init__.py")
        roots.append(deps)
    return roots


def _detach_paths():
    for entry in _paths:
        for index, path in enumerate(sys.path):
            if path is entry:
                sys.path.pop(index)
                break
    _paths.clear()


def register():
    """Blender calls this only when the staged loader is enabled."""
    global _owner
    if _owner is not None:
        return
    if _CONFIG is None:
        raise RuntimeError("Stage the DCC Buddy entry with the install command first")
    roots = _verify(_CONFIG)
    python = roots[0]
    for name in ("blender_assistant", "dcc_assistant_host"):
        cached = sys.modules.get(name)
        if cached is not None and Path(getattr(cached, "__file__", "") or "").resolve() != (
            python / name / "__init__.py"
        ):
            raise RuntimeError("Another DCC Buddy installation is loaded. Restart Blender.")
    _paths.extend(str(root) for root in roots if str(root) not in sys.path)
    sys.path[:0] = _paths
    try:
        for name in ("blender_assistant", "dcc_assistant_host"):
            spec = importlib.util.find_spec(name)
            expected = python / name / "__init__.py"
            if not spec or not spec.origin or Path(spec.origin).resolve() != expected:
                raise RuntimeError("Unexpected DCC Buddy package origin")
        import blender_assistant

        if Path(blender_assistant.__file__).resolve() != python / "blender_assistant/__init__.py":
            raise RuntimeError("Unexpected Blender add-on origin")
        if blender_assistant.is_registered():
            raise RuntimeError("DCC Buddy is already enabled by a different entry")
        blender_assistant.register()
        _owner = blender_assistant
    except BaseException:
        _detach_paths()
        raise


def unregister():
    global _owner
    if _owner is not None:
        _owner.unregister()
        _owner = None
    _detach_paths()


def stage(action, scripts_root, prefix, manifest_sha256, runtime=None):
    """Install or remove exactly this release's loader. Never update other files."""
    if not re.fullmatch(r"[0-9a-fA-F]{64}", manifest_sha256):
        raise ValueError("A trusted manifest SHA-256 is required")
    if _CONFIG is not None:
        raise ValueError("Use the original deployment tool outside the scripts directory")
    root = _directory(scripts_root)
    prefix = Path(prefix)
    if not prefix.is_absolute() or ".." in prefix.parts:
        raise ValueError("Supply an absolute prefix")
    if root.is_relative_to(prefix) or prefix.is_relative_to(root):
        raise ValueError("Keep the scripts directory separate from the installation")
    config = (str(prefix), manifest_sha256.lower(), str(runtime) if runtime else None)
    addons = root / "addons"
    target = addons / "dcc_buddy_blender.py"
    data = (
        Path(__file__).read_bytes().replace(b"_CONFIG = None", f"_CONFIG = {config!r}".encode(), 1)
    )
    if action != "uninstall":
        _verify(config)
    if action == "install":
        addons.mkdir(exist_ok=True)
    if not os.path.lexists(addons) and action == "uninstall":
        return "absent"
    _plain(addons, directory=True)
    if os.path.lexists(target):
        _plain(target)
        if target.read_bytes() != data:
            raise ValueError("Existing loader differs. Keep it or use its original installer.")
        if action == "uninstall":
            target.unlink()
            return "removed"
        return "installed"
    if action == "uninstall":
        return "absent"
    if action != "install":
        raise ValueError("The DCC Buddy entry is missing")
    with target.open("xb") as stream:
        stream.write(data)
    return "installed"


def main():
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("install", "check", "uninstall"))
    parser.add_argument("--scripts-root", required=True, type=Path)
    parser.add_argument("--prefix", required=True, type=Path)
    parser.add_argument("--manifest-sha256", required=True)
    parser.add_argument("--runtime", type=Path)
    args = parser.parse_args()
    try:
        print(stage(**vars(args)))
    except (OSError, ValueError, KeyError, TypeError) as exc:
        parser.exit(1, f"DCC Buddy deployment failed. {exc}\n")


if __name__ == "__main__":
    main()
