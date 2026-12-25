# GlideWren

A local desktop assistant for KDE Wayland. Inspect a project, preview an exact edit, run its Python tests in an isolated copy, or highlight a label in a window you choose.

**Developer preview for Garuda and Arch Linux.** The app starts with sharing off. No account, cloud model or remote listener is required. You control the selected project and confirm each write.

## Start here

You need Linux with `openat2`, Git, Rust with Cargo, a C toolchain, Make, Python 3.11+ and PySide6. The test runner uses Arch's Bubblewrap, util-linux and Python layout. Run as a regular user.

```sh
git clone https://github.com/r3con-ng/GlideWren.git
cd GlideWren
make build
./glidewren.sh doctor
./glidewren.sh gui
```

Choose **Try sample**. Run the isolated tests and inspect the failing heading. Select **Preview diff**, then **Apply reviewed change**. Rerun the test and try **Undo**. The sample lives in a temporary directory.

For first-run errors or missing optional components, see the [troubleshooting guide](docs/FIRST-RUN-TROUBLESHOOTING.md).

## What works

| Feature | What to expect |
| --- | --- |
| Project | Search for literal text, review a single unique replacement and restore one of the last ten changes in this session. Approval expires after two minutes. |
| Tests | Run a fixed Python unittest recipe against a disposable text snapshot. A test can fail because it needs omitted files, dependencies, subprocesses, writes or network access. |
| Window guide | Pick one KDE window. Highlight text in the frozen preview or ask a local vision model about one frame. Press Stop to disconnect. Live capture needs compositor verification on each desktop. |
| Voice | Hold the microphone button, release it, review the transcript and press Ask. Dictation does not execute a command on its own. |
| Local models | Fixed phrases such as `find heading`, `show me Save`, `run tests` and `undo` work without a model. Free-form advice uses local Ollama. |
| MCP | Expose one selected project over stdio. The optional loopback OAuth resource server is read-only. Neither interface can apply edits, record audio or control the keyboard. |

## Optional components

- For the window picker install KDE's XDG desktop portal, PipeWire, GStreamer with the PipeWire and PNG plugins, python-gobject and python-dbus. A monitor stream or missing window identity is rejected.
- For OCR and dictation install Tesseract, PipeWire's `pw-record`, curl, CMake and Ninja. Run `./scripts/setup-media` to fetch verified English and Hindi OCR data, build whisper.cpp and fetch its multilingual base model. The assets stay in `.local/`. This step uses the network. No audio is recorded during setup.
- For optional inference use a local Ollama service on 127.0.0.1 with `qwen3:4b` for text and `qwen3-vl:2b` for vision. Model downloads are separate. The app sends a vision frame only when you select **Ask local vision**.
- For MCP, see [the adapter guide](docs/MCP.md). The Python MCP SDK and JWT integration are optional.

## CLI

```sh
./glidewren.sh files /path/to/project
./glidewren.sh find /path/to/project 'heading'
./glidewren.sh preview /path/to/project README.md 'old heading' 'new heading'
./glidewren.sh test /path/to/trusted-project
make check
```

The CLI test command authorizes the fixed recipe. It does not accept arbitrary shell text. Check the exit status and output before treating a result as verified.

## Boundaries

Use a small, trusted project. Regular UTF-8 files up to 512 KiB are supported. Hidden paths, symlinks, hard-linked files, common sensitive filenames and build directories are excluded from content reads. This is not a general secret detector. The project limit is 4,000 entries and the text snapshot limit is 32 MiB. See [security and limitations](SECURITY.md).

Keyboard navigation is local. Focused buttons and the selected tab show a visible focus ring. Confirmation dialogs default to No, and the Stop button or Escape from main-window focus clears pending approvals and cancels active local work. A late result is discarded. These are UI-level controls, not a guarantee that an already-dispatched external action can be rolled back.

## Credits

The interaction and workflow research drew on [Freefall](https://github.com/walidboulanouar/freefall), [OpenAI Skydive](https://openai.com/index/meet-skydive/) and [Desktop Commander](https://github.com/wonderwhy-er/DesktopCommanderMCP). GlideWren is an independent implementation with no affiliation to these projects.

[MIT license](LICENSE) · [Third-party components](docs/DEPENDENCIES.md)
