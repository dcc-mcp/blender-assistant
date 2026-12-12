# Deploy DCC Buddy to Blender offline

The distribution has three parts. The shared installer manages the release
under `<prefix>/current`. A separate directory supplies Blender's compatible
Python and native dependencies. One small add-on in Blender's scripts directory
connects them. Each Blender process must already have its own registered
DCC-MCP adapter when a user opens the window.

## Reproduce the Windows x64 Blender 5.1.1 runtime

The following versions match the reference installation. The package list is
also available as [blender-5.1-win64.txt](blender-5.1-win64.txt).

| Distribution | Version | Source or artifact |
| --- | --- | --- |
| `auroraview-blender` | `0.1.0b1` | [try-auroraview/auroraview-blender at e178326](https://github.com/try-auroraview/auroraview-blender/tree/e1783267a6f6df10df6e0e6b8b41573a701c4b94) |
| `auroraview` | `0.5.15` | `auroraview-0.5.15-cp38-abi3-win_amd64.whl` |
| `dcc-mcp-blender` | `0.1.43` | [dcc-mcp/dcc-mcp-blender at v0.1.43](https://github.com/dcc-mcp/dcc-mcp-blender/tree/1f1dacc54c1bb9fa0f8b347f345437f59c23e40d) |
| `dcc-mcp-core` | `0.22.5` | `dcc_mcp_core-0.22.5-cp38-abi3-win_amd64.whl` |
| `dcc-mcp-server` | `0.20.53` | `dcc_mcp_server-0.20.53-py3-none-win_amd64.whl` |
| `dcc-assistant-host` | `0.1.0` | Shared, staged DCC Buddy release |
| `blender-assistant` | `0.1.0` | This repository, `blender_assistant-0.1.0-py3-none-any.whl` |

**Why these versions matter.** The [Blender adapter's Core contract](https://github.com/try-auroraview/auroraview-blender/blob/e1783267a6f6df10df6e0e6b8b41573a701c4b94/docs/core-compatibility.md)
requires `auroraview>=0.5.13,<0.6`. The pinned commit contains the explicit
dependency declaration added after the beta tag. The floating route targets
Windows x64, Blender 4.2+ and Python 3.11+. Registration metadata for earlier
Blender 4.x versions does not establish floating-window support.

`dcc-mcp-blender==0.1.43` accepts `dcc-mcp-core>=0.19.63,<1.0.0`.
The separate `0.2.30` source line requires `>=0.20.0,<0.21.0`. Keep it out
of this runtime. The base AuroraView installation suffices. Its optional
`dcc-mcp` extra also selects the older Core range. The server wheel satisfies
the MCP Core dependency. The Blender fixture requires an embedded native Core
and never launches the server executable.

### Prepare the wheelhouse

Use local Git mirrors with the pinned objects available, a fresh build
directory and a provisioned build interpreter with `build`, Hatchling
(`1.31.0` for the reference Blender MCP wheel) and setuptools `>=77.0.3`.
These commands read exact Git snapshots, so local working-copy edits are
excluded. Run them in PowerShell from this repository and stop on any error.

```powershell
$avRepo = Read-Host 'Local try-auroraview/auroraview-blender checkout'
$mcpRepo = Read-Host 'Local dcc-mcp/dcc-mcp-blender checkout'
$work = Read-Host 'New build directory'
$wheels = Join-Path $work 'wheels'
New-Item -ItemType Directory -Path $work, $wheels -ErrorAction Stop
git -C $avRepo archive --format=zip --output="$work/av.zip" e1783267a6f6df10df6e0e6b8b41573a701c4b94
git -C $mcpRepo archive --format=zip --output="$work/mcp.zip" 1f1dacc54c1bb9fa0f8b347f345437f59c23e40d
Expand-Archive -LiteralPath "$work/av.zip" -DestinationPath "$work/av"
Expand-Archive -LiteralPath "$work/mcp.zip" -DestinationPath "$work/mcp"
python -I -B -m build --wheel --no-isolation --outdir $wheels "$work/av"
python -I -B -m build --wheel --no-isolation --outdir $wheels "$work/mcp"
python -I -B -m build --wheel --no-isolation --outdir $wheels .
```

Obtain the three platform wheels from the release owner. The two Core wheels
in the reference setup have the following SHA-256 values. Match exact native
artifacts because a version number alone does not identify a build.

| Artifact | SHA-256 |
| --- | --- |
| AuroraView 0.5.15 ABI3 wheel | `09363587d9c1384c588b13cf1542e0a5b54bd0821ce16f7aeef7499fe0cc4ed0` |
| DCC-MCP Core 0.22.5 ABI3 wheel | `7836cf6852ab6f90181e17d13058ceebb84aa3610c61deb76f9fbf907b57ab3d` |
| Original DCC-MCP Blender 0.1.43 wheel | `0f2c4a0957dd41f72b711d164e36b0da039f6f13311b0eb0fecb73059bd7c0bf` |
| Installed DCC-MCP Server 0.20.53 executable | `41622ff914e3866c4770c81ef6fd2bd70ee754b2a21b8b63ad124f58d7f05070` |

The last digest covers the installed executable only. Verify the entire server
wheel with a separately trusted wheelhouse inventory. A rebuilt pure Python
wheel can have different ZIP metadata. The fixture checks the extracted
package files, including the native libraries. It ignores bytecode caches and
normalizes CRLF to LF only for the pure Python AuroraView Blender adapter.

Feed only the add-on wheel and the matching `dcc-assistant-host==0.1.0`
wheel to the shared kit builder for this layout. Keep the complete
`auroraview-blender` wheel in the separate runtime. It includes
`auroraview_blender/assets/scene.html`, which the shared kit builder's
package filter rejects. Do not strip files from the adapter or add a
second copy to the kit.

To assemble a service-enabled Blender kit from a matching SDK checkout,
run the shared builder with reviewed inputs. It checks the web archive
against the SDK pin and writes both native and web markers. Save the
reported archive, installer and manifest digests in the release record.

```powershell
$sdk = Read-Host 'Matching dcc-assistant-host checkout'
$web = Read-Host 'Reviewed dcc-assistant-web-0.1.0.zip'
$service = Read-Host 'Reviewed dcc-buddy-service.exe'
$licenses = Read-Host 'Directory containing service licenses'
$servicePin = '2485cd3f87e4b9feae3f27505f68bdfa05b7cd0e18e9e1f94a2115753e5bb28c'
python -I -B -m build --wheel --no-isolation --outdir $wheels $sdk
python -I -S -B "$sdk/tools/build_kit.py" --wheel "$wheels/dcc_assistant_host-0.1.0-py3-none-any.whl" --wheel "$wheels/blender_assistant-0.1.0-py3-none-any.whl" --archive $web --service $service --service-sha256 $servicePin --service-licenses $licenses --output "$work/dcc-buddy-blender.zip"
```

On the offline target, install the five runtime wheels into
a **fresh** directory outside the managed prefix, using a Windows x64 Python
matching Blender's Python version. The reference host uses Python 3.13.

```powershell
$wheels = Read-Host 'Verified offline wheelhouse'
$runtime = Read-Host 'New absolute runtime directory'
if (Test-Path -LiteralPath $runtime) { throw 'Choose a new runtime directory' }
python -I -B -m pip --isolated install --no-index --find-links $wheels --only-binary=:all: --no-compile --target $runtime --requirement ./docs/blender-5.1-win64.txt
```

Do not install another copy of the MCP adapter if the process already has
a managed installation. In that case, use the existing trusted host Python
environment and omit `--runtime` when staging the loader below. Ensure it
provides the matching AuroraView packages as well.

## Install and enable the Blender entry

Use the [shared offline installer](https://github.com/dcc-mcp/dcc-assistant-host/blob/main/docs/installer.md)
to install a verified kit. Keep its installer, this release's `deploy.py`,
and the external manifest digest available outside the installed prefix.
Use an existing private scripts root configured for the target Blender
installation. It must be separate from the prefix. The deployment tool
never starts Blender or changes preferences.

```text
<prefix>/current/
    manifest.json
    python/
        blender_assistant/
        dcc_assistant_host/
            _web/index.html
            _web/.release-sha256
            _native/dcc-buddy-service.exe
            _native/.service-sha256
<runtime>/
    auroraview/
    auroraview_blender/
    dcc_mcp_blender/
    dcc_mcp_core/
    dcc_mcp_server/
<scripts-root>/addons/dcc_buddy_blender.py
```

Use the SHA-256 of the exact manifest bytes from the release owner. The hash
of the web ZIP, the service digest or a locally computed hash of an unknown
manifest cannot authenticate the installed release.

```powershell
$prefix = Read-Host 'Absolute DCC Buddy installation prefix'
$pin = Read-Host 'Trusted manifest SHA-256'
$scripts = Read-Host 'Absolute Blender scripts root'
$installer = Read-Host 'Trusted shared installer.py'
$deploy = './src/blender_assistant/deploy.py'
python -I -S -B $installer doctor --prefix $prefix --manifest-sha256 $pin
$entryArgs = @('--prefix', $prefix, '--manifest-sha256', $pin, '--scripts-root', $scripts, '--runtime', $runtime)
python -I -S -B $deploy install @entryArgs
python -I -S -B $deploy check @entryArgs
```

Stop on a failed check. The tool creates only `addons/dcc_buddy_blender.py`
and its parent directory if needed. A repeated install checks the same bytes.
The loader rechecks the manifest pin and both packages' Python sources at
enable time. The shared installer verifies the full release. The separate
runtime directory must come from a trusted wheelhouse.

Enable **DCC Buddy** in **Edit → Preferences → Add-ons** in the target
installation, or pass `--addons dcc_buddy_blender` to a dedicated launch.
Use only one loader or direct add-on per process. Enable the in-process MCP
adapter separately. Installing its wheel provides the API. A running adapter
and configured local service or Desktop are required for a connected session.

For a one-session entry without a persistent loader, the shared kit also
provides `<prefix>/current/launch/open_blender.py`. Run it on Blender's main
thread with all runtime dependencies already available. It calls the same
`register()` and `show()`. For the service kit, set `DCC_BUDDY_AUTOSTART=1`
in the target process environment before opening the panel. Use a shared
per-user `CUEMESH_HOME` and the correct Gateway port for the target session.

Choose **Window → DCC Buddy** twice. The adapter calls
`auroraview_blender.BlenderSession(bpy).start()` and
`open(view_id, configure=..., ...)`. The adapter owns both dispatchers and calls
`show(wait=False)` after the shared bridge is installed. A live view is reused.
The add-on calls `stop()` on its own session at teardown. It never starts or
stops a user's MCP server. Do not enable a second generic WebView or offscreen
renderer for this route.

### Disable, remove or upgrade

Disable the entry before maintenance. A scripted owner can call
`blender_assistant.unregister()` twice safely. After the target Blender has
closed, remove the loader with the same tool, release pin and paths.

```powershell
python -I -S -B $deploy uninstall @entryArgs
```

An already absent entry is harmless. A modified or foreign entry is preserved.
The runtime, shared prefix and other add-ons remain untouched. For upgrades,
remove the old loader, switch the shared installation, then install the new
loader with the new trusted pin. Restart the target host to avoid cached
Python packages from a previous release.

## Optional one-shot acceptance on Blender 5.1.1

The operator's separate `blender-distribution-v1.py` exercises a fresh,
unsaved factory process with the native service enabled. It does not depend
on the persistent loader. Keep the loader disabled for this test. Use a
dedicated task-local CueMesh home with the intended provider configuration
and a compatible local Gateway on port 19777. The runtime must match the
reference package trees above.

```powershell
$fixture = Read-Host 'Path to blender-distribution-v1.py'
$testArgs = @('--prefix', $prefix, '--manifest-sha256', $pin, '--runtime', $runtime, '--task-home', 'blender-distribution-v1-home')
python -I -S -B $fixture --check @testArgs
python -I -S -B $fixture --print-launch @testArgs
```

Both commands run offline. The second prints a quoted `dcc-cua launch`
command for the operator to review and run with `--new-instance`. For split
roots, replace `--runtime` with `--av-core`, `--av-blender` and `--mcp-root`
pointing to the three package parent directories. The task home is a single
directory name beside the fixture.

The shared SDK's `tools/build_motion_candidate.py` builds a separate local
Blender and Unreal preview with no service. Its `motion-candidate.lock.json`
identifies the exact Web source revision, byte count and SHA-256. Use the
matching Desktop broker, enable its embedded assistant and choose Desktop
mode. Open **Window → DCC Buddy** after the local adapter has registered.
The original service fixture retains its independent pin. The builder runs `tests/verify_motion_candidate.py`
against the verified kit, checks the loader's source roots and the SDK web entry,
and compares the original archive bytes against the kit's web pin. This check
does not register the add-on. Keep the service fixture and its independent pins
unchanged until the corresponding release and service have been reviewed.

The original fixture requires a full service kit. Its web ZIP must have SHA-256
`11b3018e1251218a355ab3ef6ded7e3ac9701762fc336c629fa2af58ee6892f2`.
The service must have SHA-256
`2485cd3f87e4b9feae3f27505f68bdfa05b7cd0e18e9e1f94a2115753e5bb28c`
and a matching ASCII marker with one LF. The script validates the actual
installed bytes before enabling `DCC_BUDDY_AUTOSTART=1` in the new process.
Only that factory scene and its cube receive temporary PID-based names.

Check the fixture's per-process JSONL log for `distribution_verified`,
`pump_verified`, `register_returned` with `reused=true`, and
`document_verified`. The last event confirms the local document handshake
only. Verify connectivity by comparing a read-only scene response and its
service receipt with the sample names, process PID and complete UUID.
Close the test panel, check `cleanup` for errors and close the new Blender
without saving. Leave any existing Blender process running.

Run the inert fixture tests separately with
`python -I -S -B tests/verify_fixture.py $fixture -v`. The normal repository
suite has no dependency on this external script.
