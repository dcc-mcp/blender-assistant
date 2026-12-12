"""Offline check of a trusted local kit. No Blender, renderer or add-on registration."""

import hashlib
import json
import sys
from pathlib import Path


def verify(current, manifest_pin):
    sys.path.insert(0, str(current / "python"))
    from dcc_assistant_host import bundle

    from blender_assistant import deploy

    roots = deploy._verify((str(current.parent), manifest_pin, None))
    if roots != [current / "python"]:
        raise ValueError("Unexpected package search roots")
    entry = bundle.packaged_entry()
    if entry != current / "python/dcc_assistant_host/_web/index.html":
        raise ValueError("Unexpected web entry")
    web = json.loads((current / "manifest.json").read_bytes())["web"]
    if bundle.PIN.sha256 != web["sha256"]:
        raise ValueError("The SDK and installed web release differ")
    original = current / "unreal" / bundle.PIN.filename
    if hashlib.sha256(original.read_bytes()).hexdigest() != web["sha256"]:
        raise ValueError("The two host payloads do not share the same web release")
    if {"bpy", "auroraview", "unreal"} & sys.modules.keys():
        raise RuntimeError("Native imports are forbidden during offline verification")


if __name__ == "__main__":
    verify(Path(sys.argv[1]), sys.argv[2])
