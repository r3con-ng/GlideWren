# First-run troubleshooting

This guide helps reproduce and explain first-run failures on a fresh checkout without a live desktop session, portal consent dialogs, network downloads, package installs, or credentials. Sharing starts off; no account, cloud model, or remote listener is required. See [README.md](../README.md) for the quick start, [SECURITY.md](../SECURITY.md) for trust boundaries, and [CONTRIBUTING.md](../CONTRIBUTING.md) for how to report a reproducible issue.

## 1. Portable baseline

The core checks need Linux with `openat2`, Git, Rust with Cargo, a C toolchain, Make, Python 3.11+ and PySide6. The isolated test recipe uses Arch's Bubblewrap and util-linux layout (`bwrap`, `prlimit`) and reads `/usr/bin/python3`. Run as a regular user. Run the commands from the checkout. Tests use temporary directories for sample data; build tools may use existing dependency caches.

```sh
make build
QT_QPA_PLATFORM=offscreen make check
./glidewren.sh doctor
```

`make build` compiles the Rust file broker at `target/release/glidewren-core`. Without it, `doctor` reports `"broker": false` and `Project.call` raises `Run make build to compile the file broker.` `make check` runs `make build`, then `cargo fmt --check`, `cargo clippy --locked --all-targets -- -D warnings`, `cargo test --locked` and `/usr/bin/python3 -m unittest discover -v -s tests`. Setting `QT_QPA_PLATFORM=offscreen` lets the Qt tests run without a display; the portable subset used by CI is listed in [.github/workflows/check.yml](../.github/workflows/check.yml).

| Symptom | Likely cause | Safe next step |
| --- | --- | --- |
| `"broker": false` or `Run make build to compile the file broker.` | Release binary not compiled yet | `make build` |
| Isolated project test fails to start | `bwrap` or `prlimit` missing, or unsupported sandbox setup | Do not fall back to host execution; see [SECURITY.md](../SECURITY.md) |
| GUI does not start / Qt tests skipped | `PySide6` missing (`doctor.modules.PySide6: false`) | Install the Qt Python bindings from your distribution; offline project CLI checks still work |
| `"session": "unknown"` in `doctor` | `XDG_SESSION_TYPE` is unset in a TTY, SSH, container, or headless shell | Harmless for offline diagnostics; check from inside the desktop session when authorized |

## 2. Portable, sanitized diagnostics

`./glidewren.sh doctor` prints one JSON object with these fields:

| Field | What it reports |
| --- | --- |
| `version` | Application version |
| `broker` | Whether `target/release/glidewren-core` exists |
| `session` | `XDG_SESSION_TYPE` value, or `"unknown"` |
| `tools` | `shutil.which` booleans for `bwrap`, `prlimit`, `pw-record`, `tesseract`, `gst-launch-1.0` |
| `modules` | `importlib.util.find_spec` booleans for `dbus`, `gi`, `pyatspi`, `PySide6`, `mcp` |
| `local_models` | Model names from a 2-second loopback `127.0.0.1:11434/api/tags` query, or `[]` when local Ollama is unavailable |
| `offline_speech` | Whether the local whisper binary and weights exist under `.local/` |
| `ocr` | Stem names of `.local/tessdata/*.traineddata` files |
| `desktop_permissions` | Always `"Not requested by diagnostics"` |

`doctor` does not open the portal picker, request desktop permissions, capture frames, record audio, read project files, or download anything. It only probes local executables and Python modules and asks loopback Ollama for model names.

**Sanitize before sharing:** review the JSON even though it contains no file contents. Check `local_models` for private model names and `session` for desktop details, and strip hostnames, usernames, and local paths. Never include project paths, file contents, search hits, diffs, test output, screenshots, transcripts, OAuth tokens, or `.local` configuration in a public issue; follow [SECURITY.md](../SECURITY.md) for private reporting of security concerns. A minimal, portable reproduction includes:

1. The exact command that failed and its first error line.
2. A manually summarized, sanitized subset of the doctor output (only relevant availability booleans).
3. The pass/fail summary of `make check` (or the targeted offscreen sample check below).
4. Distribution, session type, and whether the issue also occurs with the sample project.

## 3. Missing optional KDE portal and PipeWire components

The window picker and live window guide are optional. They need KDE's XDG desktop portal, PipeWire, GStreamer with the PipeWire and PNG plugins, `python-gobject` and `python-dbus` ([README.md](../README.md), "Optional components"). Distribution package names vary; `doctor` intentionally does not install or invoke them.

| Check | Role | When absent |
| --- | --- | --- |
| `modules.dbus` | Session D-Bus bindings for `org.freedesktop.portal.Desktop` | Portal capture cannot start |
| `modules.gi` | GLib/GStreamer Python bindings | Portal capture cannot start |
| `tools.gst-launch-1.0` + GStreamer PipeWire and PNG plugins (`pipewiresrc`, `pngenc`) | Builds the low-latency capture pipeline in `glidewren/portal.py` | Pipeline fails to start or emits no PNG frames |
| PipeWire daemon and KDE portal service | Supplies and mediates one window stream | No session, source selection fails, or first frame stalls |
| `tools.pw-record` | Voice dictation recording | Hold-to-talk cannot record; text prompt still works |
| `tools.tesseract` and `ocr` | Local OCR highlighting | Label highlighting unavailable |

`doctor` checks only CLI binaries and Python module specs. `modules.gi: true` and `tools.gst-launch-1.0: true` do not prove the GStreamer PipeWire/PNG plugins or portal service are working, and `doctor` never opens a portal dialog to find out.

Messages you may see from `glidewren/portal.py`, `glidewren/guide.py`, `glidewren/__main__.py`, or `glidewren/assistant.py`:

- `KDE window sharing is unavailable. Check PipeWire and the KDE portal.` — Portal or GStreamer Python imports/setup failed.
- `Window capture stalled before first frame. Check PipeWire and KDE portal.` — No valid PNG frame within 12 seconds; check the portal, PipeWire, and plugins.
- `GStreamer could not start the PipeWire capture pipeline.` / `GStreamer capture error: ...` / `The KDE window stream ended.` — Pipeline or stream failure.
- `Window selection cancelled or denied`, `Window selection timed out`, or `The portal did not identify a single window. Sharing stopped.` — Consent was declined, timed out (90 seconds), or the portal did not return exactly one window (`source_type` 2).
- `Capture idle; waiting for window redraw.` — Informational stderr notice for a static Wayland window, not a failure; the approved session stays alive for a later redraw.
- `OCR unavailable. Run scripts/setup-media to install language data.` — Tesseract failed or language data is missing.
- `Run scripts/setup-media to enable voice.` / `Cannot start PipeWire recording.` — Local voice assets or `pw-record` are missing.
- `Local Ollama is unavailable. You can still search and edit manually.` — Free-form model advice is optional.

### Safe fallback

- Stay in the **Project** tab with sharing off: choose **Try sample** or a small trusted folder, find literal text, preview a single unique diff, apply the reviewed change, rerun isolated tests, and undo. This path needs the Rust broker, PySide6, and `bwrap`/`prlimit` for tests, but no portal, PipeWire, OCR, Ollama, or network.
- Fixed local phrases (`find heading`, `run tests`, `undo`, `stop`) work without a model. `show me <label>` routes to the Window guide and reports `Choose a window to locate this label.` when no frame is available.
- Confirmation dialogs default to **No**. The **Stop** button, or Escape from main-window focus, clears pending approvals, cancels active local work, and terminates capture; a late result is discarded. These are UI-level controls, not a guarantee that an already-dispatched external action can be rolled back ([SECURITY.md](../SECURITY.md)).
- Do not work around a missing sandbox by running project tests on the host, and do not run `scripts/setup-media` or install packages in an offline or restricted reproduction. That helper downloads OCR data and a speech model, builds whisper.cpp, and writes to `.local/`; it is outside this offline guide.

## 4. Wayland limitations

- Live capture requires compositor verification on each desktop and never bypasses portal permissions. A monitor stream or missing window identity is rejected. See [docs/ACCESSIBILITY-VALIDATION.md](ACCESSIBILITY-VALIDATION.md) for the scope of the recorded KDE Wayland check; it is not a cross-desktop certification.
- The guide highlights labels in one frozen preview frame using local OCR, or sends one frame to local Ollama only when you explicitly select **Ask local vision**. The window guide itself does not move your pointer or inject global keyboard input.
- Static Wayland windows may stop producing frames; the pipeline does not force a fixed frame rate to keep latency low. Use **Resume** for a fresh frame or **Stop** to end sharing.
- Supervised accessibility controls are experimental, disarmed by default, and require explicit arming plus per-action confirmation. Keep them out of release use until independent review is complete ([docs/ACCESSIBILITY-VALIDATION.md](ACCESSIBILITY-VALIDATION.md)).
- `doctor.session` only echoes `XDG_SESSION_TYPE`; `unknown`, `x11`, or `wayland` from a headless or nested shell does not by itself prove capture works or fails on the real desktop.

## 5. Verify with the sample project

After `make build`, start `./glidewren.sh gui` and select **Try sample**. This creates a temporary folder (`glidewren-demo-` prefix) with `README.md` containing `# Project heading` and `tests/test_heading.py` asserting that the heading equals `# GlideWren`. The folder is removed when the window closes.

1. Select **Run isolated tests…** and confirm. The fixed Python unittest recipe runs on a disposable offline snapshot inside Bubblewrap and reports `failed` with the heading mismatch.
2. The original/replacement fields are pre-filled with `Project heading` and `GlideWren`. Select **Preview diff**, review the unified diff, then **Apply reviewed change** and explicitly confirm Yes (the default is No; approval expires after two minutes).
3. Rerun **Run isolated tests…**; it reports `passed`.
4. Select **Undo…**, review the reverse diff, apply it, and rerun the tests to see `failed` again.

No portal, PipeWire, Ollama, OCR data, or network access is involved. The same isolated recipe is available from the CLI as `./glidewren.sh test /path/to/trusted-project`, which exits 0 on pass, 1 on test failure, and 2 on a usage or broker problem; check the output and exit status before treating a result as verified.

For a deterministic sample check without opening a real desktop window:

```sh
QT_QPA_PLATFORM=offscreen /usr/bin/python3 -m unittest -v tests.test_desktop.DesktopTest.test_complete_sample
```

This test exercises the local sample path, not live capture or independent security review.
