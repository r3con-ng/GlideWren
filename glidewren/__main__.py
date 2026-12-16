"""Command-line entry point. Only the interactive desktop accepts file changes."""

from pathlib import Path
import argparse, importlib.util, json, os, shutil, subprocess, sys
from .workspace import BINARY, LOCAL, Problem, Project
from . import assistant, __version__


def doctor():
    try:
        models = assistant.models()
    except Problem:
        models = []
    return {
        "version": __version__,
        "broker": BINARY.is_file(),
        "session": os.environ.get("XDG_SESSION_TYPE", "unknown"),
        "tools": {
            p: bool(shutil.which(p))
            for p in ["bwrap", "prlimit", "pw-record", "tesseract", "gst-launch-1.0"]
        },
        "modules": {
            p: bool(importlib.util.find_spec(p))
            for p in ["dbus", "gi", "pyatspi", "PySide6", "mcp"]
        },
        "local_models": models,
        "offline_speech": assistant.WHISPER.is_file() and assistant.WEIGHTS.is_file(),
        "ocr": [p.stem for p in sorted((LOCAL / "tessdata").glob("*.traineddata"))],
        "desktop_permissions": "Not requested by diagnostics",
    }


def main():
    parser = argparse.ArgumentParser(prog="glidewren")
    parser.add_argument("--version", action="version", version=__version__)
    sub = parser.add_subparsers(dest="op")
    sub.add_parser("doctor")
    gui = sub.add_parser("gui")
    gui.add_argument("project", nargs="?")
    for op in ("files", "find", "preview", "test", "mcp"):
        p = sub.add_parser(op)
        p.add_argument("project", type=Path)
        if op == "find":
            p.add_argument("query")
        if op == "preview":
            for arg in ("path", "old", "new"):
                p.add_argument(arg)
        if op == "mcp":
            p.add_argument("--allow-tests", action="store_true")
            p.add_argument(
                "--gateway", type=Path, help="Loopback OAuth resource server config"
            )
    a = parser.parse_args()
    if a.op in ("gui", None):
        from .desktop import launch

        return launch(getattr(a, "project", None))
    if a.op == "doctor":
        print(json.dumps(doctor(), indent=2))
        return 0
    ws = Project(a.project)
    if a.op == "files":
        print(json.dumps(ws.call("list"), indent=2))
    if a.op == "find":
        print(json.dumps(ws.call("find", query=a.query), indent=2, ensure_ascii=False))
    if a.op == "preview":
        print(ws.preview(a.path, a.old, a.new).diff())
    if a.op == "test":
        from .jobs import TestJob

        job = TestJob(ws).start()
        try:
            job.finished.wait()
        except KeyboardInterrupt:
            job.cancel()
            job.finished.wait(3)
            return 130
        print(
            json.dumps(
                {"state": job.state, "exit": job.code, "output": job.output},
                ensure_ascii=False,
                indent=2,
            )
        )
        return int(job.state != "passed")
    if a.op == "mcp":
        from .bridge import serve

        serve(ws, a.allow_tests, a.gateway)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (
        Problem,
        ValueError,
        OSError,
        subprocess.SubprocessError,
        ImportError,
    ) as exc:
        print(str(exc), file=sys.stderr)
        sys.exit(2)
