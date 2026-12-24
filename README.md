# DCC Buddy for Blender

`blender-assistant` 0.1.0 adds **Window → DCC Buddy** to Blender 4.x and 5.x.
The command prefers a native Blender editor when a verified packaged renderer is available.
Existing installations can keep using the AuroraView floating window.
Enabling the add-on registers the command without opening a window or starting a server.

For a managed installation, use the [offline Blender deployment guide](docs/offline-blender.md).
It contains the reproducible [Windows x64 runtime pins](docs/blender-5.1-win64.txt),
source revisions, verified artifact digests and an operator-run acceptance test.

## Requirements

- The add-on can be imported on Python 3.10+. The upstream floating-window
  route targets interactive Blender 4.2+ on Windows x64 with Python 3.11+.
  Match the native packages to the target interpreter and architecture.
- `dcc-assistant-host==0.1.0` with its verified web bundle. This is the wheel's
  only Python distribution dependency.
- The [try-auroraview Blender adapter](https://github.com/try-auroraview/auroraview-blender)
  with `BlenderSession.open(configure=...)`. The reference installation pairs
  `auroraview-blender==0.1.0b1` with `auroraview==0.5.15`.
- An enabled `dcc-mcp-blender` adapter with a registered in-process server, the
  local DCC-MCP Gateway, and DCC Buddy Desktop or its local service with
  a configured model provider. See the [shared host guide](https://github.com/dcc-mcp/dcc-assistant-host)
  for service configuration.

## Docking and floating

On Windows with Blender Python 3.12 or newer, the optional native route needs
an AuroraView Blender build with `editor_input_class`, an offscreen client
and matching portable bundle with package support, and a host SDK with
`packaged_assets` and `WebBridge.replace_document`. Select the verified
bundle in AuroraView preferences or set `AURORAVIEW_RENDERER_BUNDLE`
for the Blender process. The older reference pins below support floating.
No runtime is fetched on launch.

From a workspace with a 3D Viewport, choose **Window → DCC Buddy**.
The add-on splits a native area and draws into the new Image Editor.
Use **Window → Float DCC Buddy** or **Window → Dock DCC Buddy** to move the
same conversation. Python callers can use `show(mode="FLOAT")` and
`show(mode="DOCK")`. A move retains the current service connection, rotates
the document challenge and refuses to abandon an unconfirmed action. Wait
for the action to finish before trying again. A restored split remains part
of the workspace and is reused when its original bindings still match.

## Panel appearance

With a compatible host SDK, the panel reads Blender's current Properties editor
background and text when it opens. Text fields and selected controls use the
active theme where the colour pairs are opaque and legible. Close and reopen
the panel after changing Blender themes. Older SDKs use the Blender profile.
Theme sampling never writes Blender preferences.

## Install a managed release

The shared installer owns `<prefix>/current/python/{dcc_assistant_host,blender_assistant}`.
Use the [stand-alone deployment tool](src/blender_assistant/deploy.py) from a
trusted copy of this release to stage one entry in a separate, private Blender
scripts root. It supports `install`, `check` and `uninstall`. The entry loads the
active release on enable. Repeat installs and repeated registration are safe.
It leaves the shared installation and preferences alone. Follow the
[step-by-step commands](docs/offline-blender.md#install-and-enable-the-blender-entry).

## Alternative direct package installation

Choose this layout only if you are managing Blender's Python environment
yourself. Keep the managed loader disabled in this layout.

1. Close Blender. Use the separate DCC Buddy installer to stage the verified kit
   and make its Python dependencies visible to Blender's embedded interpreter.
   Blender can use an isolated interpreter, so a system Python installation alone
   may be invisible to it.
2. Have the installer place the complete `blender_assistant/` package in the
   target Blender version's `scripts/addons/` directory. If the kit already
   installed the add-on, skip the copy. The package includes its native entry
   point and manifest.
3. Start Blender, enable the Blender DCC-MCP adapter, then enable **DCC Buddy**
   under **Edit → Preferences → Add-ons**.

The standard add-on layout is shared across Blender 4.x and 5.x.

```text
scripts/addons/blender_assistant/
    __init__.py
    _addon.py
    _context.py
    _dock.py
    _window.py
    deploy.py
    blender_manifest.toml
```

For a Blender 4.2+ extension deployment, the installer can instead use the
package contents as the extension root, with `blender_manifest.toml` and
`__init__.py` at the same level. Choose one registration layout per installation.
The Python wheel is intended for the installer. Blender's **Install from Disk**
expects an add-on or extension archive.

To prepare a staging directory from a local wheelhouse containing both wheels,
run this command with Python outside Blender. Supply the resulting package
directories to the installer. Keep the shared host package and its assets together.

```sh
python -m pip install --no-index --find-links ./wheelhouse --target ./stage/python --no-compile blender-assistant==0.1.0
```

## Use

Choose **Window → DCC Buddy** or search for **DCC Buddy** with **F3**.
For the standard add-on layout, the same operations are available on Blender's
main thread from the Python Console.

```python
import blender_assistant

blender_assistant.register()
view = blender_assistant.show()
assert blender_assistant.show() is view
```

`show()` registers on demand. It reads the Blender adapter's public
`get_server()`, checks `dcc_pid` against the running process and requires a full,
nonzero UUID. A lost or changed registration retires the old window. Reopen it
after the adapter registers again. Closing the window or loading another file
leaves the menu available.

## Uninstall

Disable **DCC Buddy** in Preferences. For a scripted registration, call
`blender_assistant.unregister()` on Blender's main thread. This removes the
command and callbacks, releases the bridge and stops the owned AuroraView
session. If Blender reports incomplete cleanup, retry `unregister()`.
For the managed layout, remove the entry with `deploy.py uninstall` and its
original arguments after the target host closes. For a direct installation,
remove only the manually copied `blender_assistant/` directory.
Keep dependencies used by other hosts.

## Limitations and verification

Background Blender does not register UI. The adapter supplies no frontend,
native SDK, model, credentials or service. Missing or unverified web assets
prevent opening. The local service controls authorization and session access.

Run the tests from this repository with standard CPython. The wheel test also
needs setuptools 77.0.3 or newer. It builds and extracts the wheel in a temporary
directory. To produce release artifacts, install the `build` frontend first.

```sh
python -B -m unittest discover -s tests -v
python -m build
```

The tests use in-memory Blender and transport substitutes. For deployment
acceptance on each target version, enable the add-on, open it twice, confirm
one window and the expected PID and UUID in the service receipt, load a file,
reopen, disable and exit Blender. These checks require a live installation.

[License](LICENSE) · [Notices](NOTICE)
