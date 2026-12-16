"""Run a fixed unittest recipe on a disposable, offline snapshot."""

from pathlib import Path
import os
import signal
import subprocess
import tempfile
import threading
import uuid
import time
from .workspace import Problem

RUNNER = """
import unittest, sys, os, resource
resource.setrlimit(resource.RLIMIT_NPROC, (1,1))
sys.path.insert(0, '/work')
suite=unittest.TestLoader().discover('tests')
if not suite.countTestCases():
    print('No tests discovered')
    sys.exit(2)
result=unittest.TextTestRunner(verbosity=2).run(suite)
sys.exit(0 if result.wasSuccessful() else 1)
"""


def sandbox(work):
    return [
        "/usr/bin/prlimit",
        "--cpu=25",
        "--as=1073741824",
        "--fsize=1048576",
        "--nofile=128",
        "--",
        "/usr/bin/bwrap",
        "--die-with-parent",
        "--new-session",
        "--unshare-all",
        "--cap-drop",
        "ALL",
        "--clearenv",
        "--setenv",
        "PATH",
        "/usr/bin",
        "--setenv",
        "HOME",
        "/tmp",
        "--setenv",
        "LANG",
        "C.UTF-8",
        "--ro-bind",
        "/usr",
        "/usr",
        "--symlink",
        "usr/bin",
        "/bin",
        "--symlink",
        "usr/lib",
        "/lib",
        "--symlink",
        "usr/lib",
        "/lib64",
        "--proc",
        "/proc",
        "--dev",
        "/dev",
        "--size",
        "67108864",
        "--tmpfs",
        "/tmp",
        "--ro-bind",
        str(work),
        "/work",
        "--chdir",
        "/work",
        "/usr/bin/python3",
        "-I",
        "-S",
        "-B",
        "-c",
        RUNNER,
    ]


class TestJob:
    def __init__(self, project):
        self.id = uuid.uuid4().hex
        self.project = project
        self.state = "queued"
        self.code = None
        self.output = ""
        self.stopping = threading.Event()
        self.finished = threading.Event()
        self.thread = threading.Thread(target=self.run, daemon=True)

    def start(self):
        self.thread.start()
        return self

    def cancel(self):
        self.stopping.set()

    def result(self, offset=0):
        txt = self.output
        return {
            "id": self.id,
            "state": self.state,
            "exit": self.code,
            "output": txt[offset : offset + 8192],
            "next": min(len(txt), offset + 8192),
            "truncated": len(txt) >= 65536,
        }

    def run(self):
        self.state = "preparing"
        try:
            files = self.project.call("snapshot")
            if not any(k.startswith("tests/") and k.endswith(".py") for k in files):
                raise Problem("This recipe needs Python unittest files in tests/.")
            with tempfile.TemporaryDirectory(prefix="glidewren-") as folder:
                work = Path(folder) / "copy"
                for key, value in files.items():
                    if self.stopping.is_set():
                        return
                    dest = work / key
                    if not dest.is_relative_to(work) or ".." in Path(key).parts:
                        raise Problem("Invalid snapshot path")
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    dest.write_bytes(value.encode())
                with tempfile.TemporaryFile() as log:
                    if self.stopping.is_set():
                        return
                    self.state = "running"
                    deadline = time.monotonic() + 30
                    with subprocess.Popen(
                        sandbox(work),
                        env={"PATH": "/usr/bin"},
                        stdin=subprocess.DEVNULL,
                        stdout=log,
                        stderr=subprocess.STDOUT,
                        start_new_session=True,
                    ) as proc:
                        try:
                            while proc.poll() is None:
                                self.output = os.pread(log.fileno(), 65536, 0).decode(
                                    errors="replace"
                                )
                                if self.stopping.wait(0.08):
                                    break
                                if time.monotonic() > deadline:
                                    self.state = "timeout"
                                    break
                        finally:
                            if proc.poll() is None:
                                try:
                                    os.killpg(proc.pid, signal.SIGKILL)
                                except ProcessLookupError:
                                    pass
                            self.code = proc.wait()
                        self.output = os.pread(log.fileno(), 65536, 0).decode(
                            errors="replace"
                        )
                        if self.state != "timeout":
                            self.state = "passed" if self.code == 0 else "failed"
        except Exception as exc:
            self.output = str(exc)[:400]
            self.state = "error"
        finally:
            if self.stopping.is_set():
                self.state = "cancelled"
            self.finished.set()
