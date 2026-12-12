"""Read the active Blender singleton without starting or selecting a server."""

import os
from uuid import UUID


def _instance_id() -> str | None:
    from dcc_mcp_blender.server import get_server

    server = get_server()
    if server is None or server.dcc_pid != os.getpid() or not getattr(server, "is_running", True):
        return None
    value = server.instance_id
    if isinstance(value, UUID):
        return str(value) if value.int else None
    if not isinstance(value, str) or len(value) != 36:
        return None
    identity = UUID(value)
    if identity.int and str(identity) == value.lower():
        return str(identity)
    return None


def read_context():
    """Recheck the process and full registration on every bridge request."""
    from dcc_assistant_host.context import SourceContext

    try:
        instance_id = _instance_id()
    except (AttributeError, ImportError, RuntimeError, TypeError, ValueError):
        instance_id = None
    return SourceContext(instance_id=instance_id, source="blender-panel", dcc="blender")
