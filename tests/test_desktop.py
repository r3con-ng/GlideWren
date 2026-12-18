import os
import tempfile
import unittest
from unittest.mock import Mock, patch
from glidewren import guide, portal

try:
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
