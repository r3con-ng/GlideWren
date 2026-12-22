import os
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch
from glidewren import assistant, guide, portal

try:
    from PySide6.QtCore import Qt, QTimer
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QMessageBox, QPushButton
    from glidewren.desktop import QApplication, Desktop, STYLE
except ImportError:
    QApplication = None


class PortalTest(unittest.TestCase):
    def test_selection(self):
        for selection in (
            [],
            [(1, {})],
            [(1, {"source_type": 1})],
            [(1, {"source_type": 2}), (2, {"source_type": 2})],
        ):
            with self.assertRaises(RuntimeError):
                portal.require_window(selection)
        self.assertEqual(portal.require_window([(88, {"source_type": 2})]), 88)

    def test_frame_stream_graceful_reader_disconnect(self):
        import io
        import struct
        out = io.BytesIO()
        self.assertTrue(portal.send_frame(out, b"test"))
        self.assertEqual(out.getvalue(), struct.pack("!I", 4) + b"test")

        class Closed:
            def write(self, _data):
                raise BrokenPipeError()
            def flush(self):
                pass

        self.assertFalse(portal.send_frame(Closed(), b"test"))

    def test_portal_maintains_approved_session_after_first_frame(self):
        from pathlib import Path
        source = Path(portal.__file__).read_text()
        self.assertIn("if frames_seen:", source)
        self.assertIn("Capture idle; waiting for window redraw.", source)

    def test_capture_pipeline_does_not_force_framerate(self):
        pipeline = portal.capture_pipeline(12, 34)
        self.assertNotIn("videorate", pipeline)
        self.assertNotIn("framerate=3/1", pipeline)
        self.assertIn("fd=12 path=34", pipeline)

    def test_labels(self):
        rows = [
            dict(
                block_num=1,
                par_num=1,
                line_num=1,
                conf=88,
                top=10,
                left=i * 80,
                width=70,
                height=40,
                text=text,
            )
            for i, text in enumerate(["Save", "As", "Save"])
        ]
        self.assertEqual(guide.match(rows, "save as"), [(0, 10, 150, 40)])
        self.assertEqual(len(guide.match(rows, "Save")), 2)
        self.assertFalse(guide.match(rows, "delete"))


@unittest.skipUnless(QApplication, "PySide6 not installed")
class DesktopTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setStyle("Fusion")
        cls.app.setStyleSheet(STYLE)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env = patch.dict(os.environ, {"XDG_STATE_HOME": tmp.name})
        env.start()
        self.addCleanup(env.stop)
        self.window = Desktop()
        self.addCleanup(self.window.close)
        self.window.show()
        self.window.sample()
        self.app.processEvents()

    def test_supervised_controls_require_explicit_arm(self):
        self.assertFalse(self.window.controls.arm.isEnabled())
        self.window.controls.arm_controls()
        self.assertFalse(self.window.controls.ready)

    def test_supervised_controls_are_disarmed_initially(self):
        self.assertFalse(self.window.controls.ready)
        self.assertFalse(self.window.controls.review.isEnabled())
        self.window.stop()
        self.assertFalse(self.window.controls.ready)

    def test_supervised_controls_declined_approval_never_dispatches(self):
        controls = self.window.controls
        controls.guard = Mock()
        controls.ready = True
        controls.choices.addItem("Kate / Sample / Find", {
            "app": "kate", "title": "Sample", "action": "find",
        })

        with (
            patch.object(self.window, "confirm", return_value=False) as confirm,
            patch.object(controls, "run") as dispatch,
        ):
            controls.approve()
            confirm.assert_called_once()
            dispatch.assert_not_called()

    def test_supervised_controls_stop_during_confirmation_never_dispatches(self):
        controls = self.window.controls
        controls.guard = Mock()
        controls.ready = True
        controls.choices.addItem("Kate / Sample / Find", {
            "app": "kate", "title": "Sample", "action": "find",
        })
        controls.review.setEnabled(True)

        def late_confirmation(*args):
            self.window.stop()
            return True

        with (
            patch.object(self.window, "confirm", side_effect=late_confirmation),
            patch.object(controls, "run") as dispatch,
        ):
            controls.approve()
            dispatch.assert_not_called()

        self.assertFalse(controls.ready)
        self.assertIsNone(controls.guard)
        self.assertFalse(controls.review.isEnabled())
        self.assertEqual(controls.choices.count(), 0)

    def test_supervised_controls_ignore_stale_discovery_after_stop(self):
        controls = self.window.controls
        old_worker = Mock()
        controls.worker = old_worker
        controls.ready = True
        self.window.stop()

        # Simulate a queued completion from the cancelled discovery worker.
        old_worker.reset_mock()
        controls.done(old_worker, None)
        old_worker.readAllStandardOutput.assert_not_called()
        self.assertFalse(controls.ready)
        self.assertFalse(controls.review.isEnabled())
        self.assertEqual(controls.choices.count(), 0)

    def test_complete_sample(self):
        w = self.window
        w.confirm = lambda *args: True

        def tests(expected):
            w.tests()
            self.assertTrue(w.job.finished.wait(10))
            self.assertEqual(w.job.state, expected, w.job.output)
            w.refresh_job()

        tests("failed")
        w.preview()
        self.assertTrue(w.apply_button.isEnabled())
        w.apply()
        self.assertEqual((w.project.path / "README.md").read_text(), "# GlideWren\n")
        tests("passed")
        w.undo()
        w.apply()
        tests("failed")

    def test_cancel_and_reject_late_result(self):
        w = self.window
        w.preview()
        stamp = w.epoch
        w.stop()
        w.complete(stamp, lambda value: self.fail("stale worker resumed"), None)
        self.assertFalse(w.apply_button.isEnabled())
        self.assertIsNone(w.project.pending)
        self.assertFalse(w.frame)

    def _image_difference(self, first, second):
        self.assertEqual(first.size(), second.size())
        return sum(
            first.pixel(x, y) != second.pixel(x, y)
            for y in range(first.height())
            for x in range(first.width())
        )

    def test_focus_is_visible_on_buttons_and_tabs(self):
        w = self.window
        ask = next(
            b
            for b in w.findChildren(QPushButton)
            if b.text() == "Ask" and b.isVisible()
        )
        stop = w.findChild(QPushButton, "stop")
        bar = w.tabs.tabBar()
        for name, widget in (
            ("primary button", ask),
            ("stop button", stop),
            ("tab bar", bar),
        ):
            with self.subTest(widget=name):
                w.query.setFocus()
                self.app.processEvents()
                unfocused = widget.grab().toImage()
                widget.setFocus()
                self.app.processEvents()
                self.assertTrue(widget.hasFocus())
                focused = widget.grab().toImage()
                self.assertGreater(self._image_difference(unfocused, focused), 0)

    def test_keyboard_confirmation_defaults_to_no(self):
        w = self.window
        original = (w.project.path / "README.md").read_text()
        for key in (Qt.Key.Key_Return, Qt.Key.Key_Escape):
            with self.subTest(key=key):
                w.preview()
                self.assertTrue(w.apply_button.isEnabled())

                def answer(key=key):
                    box = QApplication.activeModalWidget()
                    self.assertIsInstance(box, QMessageBox)
                    QTest.keyClick(box, key)

                QTimer.singleShot(0, answer)
                w.apply()
                self.assertEqual((w.project.path / "README.md").read_text(), original)
                self.assertIsNotNone(w.project.pending)
                self.assertTrue(w.apply_button.isEnabled())
                w.stop()

    def test_keyboard_stop_clears_pending_approval(self):
        w = self.window
        stop_button = w.findChild(QPushButton, "stop")
        self.assertIsNotNone(stop_button)

        def press_stop():
            stop_button.setFocus()
            QTest.keyClick(stop_button, Qt.Key.Key_Space)

        def press_escape():
            w.prompt.setFocus()
            QTest.keyClick(w.prompt, Qt.Key.Key_Escape)

        for trigger, activate in (
            ("escape", press_escape),
            ("stop button", press_stop),
        ):
            with self.subTest(trigger=trigger):
                w.preview()
                self.assertIsNotNone(w.project.pending)
                self.assertTrue(w.apply_button.isEnabled())
                activate()
                self.app.processEvents()
                self.assertIsNone(w.project.pending)
                self.assertFalse(w.apply_button.isEnabled())
                self.assertEqual(w.status.text(), "Stopped. Pending approvals cleared.")

    def test_keyboard_stop_cancels_inflight_request(self):
        w = self.window
        w.preview()
        self.assertIsNotNone(w.project.pending)
        started = threading.Event()
        release = threading.Event()
        finished = threading.Event()
        self.addCleanup(release.set)

        def slow(_text):
            started.set()
            try:
                release.wait(3)
                return "answer", "LATE ADVICE MUST NOT APPEAR"
            finally:
                finished.set()

        baseline_threads = set(threading.enumerate())
        with patch.object(assistant, "intent", side_effect=slow) as intent:
            w.prompt.setText("slow request")
            w.prompt.setFocus()
            QTest.keyClick(w.prompt, Qt.Key.Key_Return)
            self.assertTrue(started.wait(2))
            self.assertTrue(w.busy)
            QTest.keyClick(w.prompt, Qt.Key.Key_Return)
            self.assertEqual(intent.call_count, 1)
            self.assertIn("Wait for the active request", w.status.text())
            QTest.keyClick(w.prompt, Qt.Key.Key_Escape)
            self.assertFalse(w.busy)
            self.assertIsNone(w.project.pending)
            self.assertFalse(w.apply_button.isEnabled())
            release.set()
            self.assertTrue(finished.wait(2))
            deadline = time.monotonic() + 2
            while time.monotonic() < deadline:
                self.app.processEvents()
                if not any(
                    t.is_alive() for t in set(threading.enumerate()) - baseline_threads
                ):
                    break
                time.sleep(0.005)
            self.app.processEvents()
        self.assertFalse(
            any(t.is_alive() for t in set(threading.enumerate()) - baseline_threads)
        )
        self.assertEqual(w.status.text(), "Stopped. Pending approvals cleared.")
        self.assertNotIn("LATE ADVICE", w.view.toPlainText())
        self.assertNotIn("LATE ADVICE", w.hint.text())

    def test_edit_invalidates_approval(self):
        w = self.window
        w.preview()
        w.after.setText("some other heading")
        self.assertFalse(w.apply_button.isEnabled())

    def test_highlight(self):
        from PySide6.QtGui import QPixmap, QPainter, QFont
        from PySide6.QtCore import QBuffer, QIODevice
        from glidewren.workspace import LOCAL

        if not (LOCAL / "tessdata/eng.traineddata").exists():
            self.skipTest("run scripts/setup-media")
        art = QPixmap(800, 400)
        art.fill("white")
        painter = QPainter(art)
        painter.setFont(QFont("DejaVu Sans", 38))
        painter.drawText(80, 170, "Save As")
        painter.end()
        buf = QBuffer()
        buf.open(QIODevice.OpenModeFlag.WriteOnly)
        art.save(buf, "PNG")
        data = bytes(buf.data())
        boxes = guide.locate(data, "Save As")
        self.assertEqual(len(boxes), 1)
        self.window.frame = data
        self.window.paint_frame(boxes)
        self.assertFalse(self.window.preview_image.pixmap().isNull())
