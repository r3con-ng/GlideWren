"""All user-selected file access goes through the Rust broker."""

from dataclasses import dataclass
from pathlib import Path
import difflib
import hashlib
import json
import os
import secrets
import sqlite3
import subprocess
import time

ROOT = Path(__file__).resolve().parent.parent
LOCAL = ROOT / ".local"
BINARY = ROOT / "target/release/glidewren-core"


class Problem(Exception):
    """An actionable error suitable for the local UI."""


def fingerprint(text):
    return hashlib.sha256(text.encode()).hexdigest()


@dataclass(frozen=True)
class Proposal:
    path: str
    original: str
    proposed: str
    token: str
    deadline: float
    undo: bool = False

    def diff(self):
        def lines(text):
            return [
                x if x.endswith("\n") else x + "\n\\ No newline at end of file\n"
                for x in text.splitlines(True)
            ]

        return "".join(
            difflib.unified_diff(
                lines(self.original),
                lines(self.proposed),
                "before/" + self.path,
                "after/" + self.path,
            )
        )


class Receipts:
    def __init__(self, folder=None):
        state = (
            Path(
                folder or os.environ.get("XDG_STATE_HOME", Path.home() / ".local/state")
            )
            / "glidewren"
        )
        state.mkdir(mode=0o700, parents=True, exist_ok=True)
        if (
            state.is_symlink()
            or state.stat().st_uid != os.getuid()
            or state.stat().st_mode & 0o077
        ):
            raise Problem("GlideWren requires a private state directory.")
        self.db = sqlite3.connect(state / "receipts.sqlite")
        self.db.execute(
            "CREATE TABLE IF NOT EXISTS log(t INTEGER, operation TEXT, outcome TEXT)"
        )

    def write(self, operation, outcome):
        with self.db:
            self.db.execute(
                "INSERT INTO log VALUES(?, ?, ?)",
                (int(time.time()), operation, outcome),
            )
            self.db.execute(
                "DELETE FROM log WHERE rowid NOT IN (SELECT rowid FROM log ORDER BY rowid DESC LIMIT 200)"
            )

    def recent(self):
        return list(
            self.db.execute(
                "SELECT datetime(t,'unixepoch','localtime'),operation,outcome FROM log ORDER BY rowid DESC LIMIT 30"
            )
        )


class Project:
    def __init__(self, path):
        self.path = Path(path).resolve(strict=True)
        if (
            self.path in (Path("/"), Path.home(), Path("/home"))
            or not self.path.is_dir()
        ):
            raise Problem("Choose a specific project directory.")
        self.ident = self.identity()
        self.pending = None
        self.history = []

    def identity(self):
        stat = self.path.stat()
        return stat.st_dev, stat.st_ino

    def call(self, op, **arguments):
        if self.identity() != self.ident:
            raise Problem("Project folder changed. Select it again.")
        if not BINARY.is_file():
            raise Problem("Run make build to compile the file broker.")
        result = subprocess.run(
            [BINARY, self.path],
            input=json.dumps({"op": op, **arguments}, ensure_ascii=False).encode(),
            capture_output=True,
            timeout=15,
        )
        if result.returncode:
            raise Problem(
                result.stderr.decode(errors="replace").strip()[:300]
                or "Broker refused request."
            )
        return json.loads(result.stdout)

    def preview(self, path, old, new):
        self.pending = None
        if not old or old == new:
            raise Problem("Enter two different values. The original cannot be empty.")
        before = self.call("read", path=path)["text"]
        if before.count(old) != 1:
            raise Problem(
                "The original must occur exactly once. Include more surrounding text."
            )
        after = before.replace(old, new, 1)
        if len(after.encode()) > 524288 or "\x00" in after:
            raise Problem("Result must be UTF-8 text up to 512 KiB.")
        self.pending = Proposal(
            path, before, after, secrets.token_urlsafe(18), time.monotonic() + 120
        )
        return self.pending

    def undo_preview(self):
        self.pending = None
        if not self.history:
            raise Problem("There is nothing to undo in this session.")
        entry = self.history[-1]
        if self.call("read", path=entry.path)["hash"] != fingerprint(entry.proposed):
            raise Problem(
                "The file changed after saving. Undo would overwrite a newer edit."
            )
        self.pending = Proposal(
            entry.path,
            entry.proposed,
            entry.original,
            secrets.token_urlsafe(18),
            time.monotonic() + 120,
            True,
        )
        return self.pending

    def apply(self, token):
        item, self.pending = self.pending, None
        if item is None or token != item.token or time.monotonic() > item.deadline:
            raise Problem("Review the change again. Approval is absent or expired.")
        result = self.call(
            "replace",
            path=item.path,
            expected=fingerprint(item.original),
            text=item.proposed,
        )
        if result["hash"] != fingerprint(item.proposed):
            raise Problem("Unverified write. Check the file.")
        if item.undo:
            self.history.pop()
        else:
            self.history = (self.history + [item])[-10:]
        return result["hash"]
