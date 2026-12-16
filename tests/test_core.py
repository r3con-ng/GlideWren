import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from glidewren import assistant
from glidewren.workspace import Project, Problem, Receipts
from glidewren.jobs import TestJob


class WorkspaceTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.root = self.base / "sample project"
        self.root.mkdir()
        self.file = self.root / "read me.txt"
        self.file.write_bytes("hello दुनिया\r\n".encode())
        self.project = Project(self.root)

    def preview(self):
        return self.project.preview(self.file.name, "hello", "namaste")

    def test_apply_and_undo(self):
        src = self.file.read_bytes()
        mode = self.file.stat().st_mode
        pending = self.preview()
        self.assertIn("+namaste", pending.diff())
        self.assertEqual(src, self.file.read_bytes())
        self.project.apply(pending.token)
        self.assertIn("namaste", self.file.read_text())
        self.assertEqual(mode, self.file.stat().st_mode)
        with self.assertRaises(Problem):
            self.project.apply(pending.token)
        self.project.apply(self.project.undo_preview().token)
        self.assertEqual(src, self.file.read_bytes())

    def test_expiry(self):
        p = self.preview()
        with patch("glidewren.workspace.time.monotonic", return_value=p.deadline + 1):
            with self.assertRaises(Problem):
                self.project.apply(p.token)

    def test_stale_approval(self):
        p = self.preview()
        self.file.write_text("a human edit")
        with self.assertRaises(Problem):
            self.project.apply(p.token)
        self.assertEqual(self.file.read_text(), "a human edit")

    def test_stale_undo(self):
        self.project.apply(self.preview().token)
        self.file.write_text("a newer edit")
        with self.assertRaises(Problem):
            self.project.undo_preview()

    def test_denied(self):
        marker = self.base / "outside"
        marker.write_text("not a project file")
        (self.root / "link").symlink_to(marker)
        (self.root / ".env").write_text("private")
        for path in ("../outside", str(marker), "link", ".env", "/etc/passwd"):
            with self.assertRaises(Problem):
                self.project.call("read", path=path)
        self.assertEqual(self.project.call("list")["paths"], [self.file.name])
        self.assertEqual(self.project.call("find", query="HELLO")["hits"][0]["line"], 1)
        self.assertNotIn("private", str(self.project.call("snapshot")))

    def test_ambiguous(self):
        self.file.write_text("hello hello")
        with self.assertRaises(Problem):
            self.preview()

    def test_receipt(self):
        receipts = Receipts(self.base)
        self.addCleanup(receipts.db.close)
        receipts.write("edit", "verified")
        self.assertEqual(receipts.recent()[0][1:], ("edit", "verified"))

    def test_many_approvals(self):
        for _ in range(30):
            self.project.apply(self.preview().token)
            self.project.apply(self.project.undo_preview().token)
            self.assertEqual(self.file.read_bytes(), "hello दुनिया\r\n".encode())

    def job(self, code):
        (self.root / "tests").mkdir()
        (self.root / "tests/test_demo.py").write_text(
            "import unittest,os,time\nclass Demo(unittest.TestCase):\n    def test_work(self):\n        "
            + code
            + "\n"
        )
        return TestJob(self.project).start()

    def test_sandbox(self):
        marker = self.base / "host"
        marker.write_text("unavailable")
        with patch.dict(os.environ, {"FAKE_PRIVATE_VALUE": "hidden"}):
            job = self.job(f"""self.assertFalse(os.path.exists({str(marker)!r}))
        self.assertFalse(os.path.exists('/run/user'))
        self.assertFalse(os.path.exists('/home'))
        self.assertNotIn('FAKE_PRIVATE_VALUE',os.environ)
        with self.assertRaises(OSError):open('/work/written','w')
        import socket
        with self.assertRaises(OSError):socket.create_connection(('192.0.2.1',9),.1)""")
            self.assertTrue(job.finished.wait(10))
            self.assertEqual(job.state, "passed", job.output)
        self.assertFalse((self.root / "written").exists())

    def test_failing_suite(self):
        job = self.job("self.fail('fixture failed')")
        self.assertTrue(job.finished.wait(10))
        self.assertEqual(job.state, "failed")
        self.assertIn("fixture failed", job.output)

    def test_cancel(self):
        job = self.job("time.sleep(20)")
        for _ in range(100):
            if job.state == "running":
                break
            time.sleep(0.01)
        job.cancel()
        self.assertTrue(job.finished.wait(3))
        self.assertEqual(job.state, "cancelled")


class Routing(unittest.TestCase):
    def test_routes(self):
        for phrase, kind in [
            ("रुको", "stop"),
            ("show me Save", "guide"),
            ("find apples", "search"),
            ("run tests", "tests"),
            ("undo", "undo"),
        ]:
            self.assertEqual(assistant.intent(phrase, False)[0], kind)

    def test_explicit_guide(self):
        self.assertEqual(
            assistant.intent(
                "Can you help me locate the Save button in my application?", False
            ),
            ("guide", "Save"),
        )

    def test_model_cannot_act(self):
        with patch.object(
            assistant,
            "ollama",
            return_value={"response": '{"kind":"write","value":"no"}'},
        ):
            with self.assertRaises(Problem):
                assistant.intent("something else")
