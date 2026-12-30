import os
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from glidewren import assistant, guide, portal

try:
    from PySide6.QtCore import QCoreApplication, QEvent, QProcess, Qt, QTimer
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QMessageBox, QPushButton
    from glidewren import controls as controls_module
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
            ("prompt field", w.prompt),
            ("talk button", w.talk),
            ("primary button", ask),
            ("stop button", stop),
            ("tab bar", bar),
            ("search field", w.query),
            ("file selector", w.files),
            ("original field", w.before),
            ("replacement field", w.after),
            ("output view", w.view),
        ):
            with self.subTest(widget=name):
                baseline = w.query if widget is not w.query else w.prompt
                baseline.setFocus()
                self.app.processEvents()
                unfocused = widget.grab().toImage()
                widget.setFocus()
                self.app.processEvents()
                self.assertTrue(widget.hasFocus())
                focused = widget.grab().toImage()
                self.assertGreater(self._image_difference(unfocused, focused), 0)

    def _button(self, text):
        return next(
            b
            for b in self.window.findChildren(QPushButton)
            if b.text() == text and b.isVisible()
        )

    def test_tab_and_shift_tab_follow_logical_focus_order(self):
        w = self.window
        w.preview()
        self.app.processEvents()
        bar = w.tabs.tabBar()
        stop = w.findChild(QPushButton, "stop")
        expected = [
            w.prompt,
            w.talk,
            self._button("Ask"),
            bar,
            self._button("Try sample"),
            self._button("Open folder"),
            w.query,
            self._button("Find"),
            w.files,
            w.before,
            w.after,
            self._button("Preview diff"),
            self._button("Undo…"),
            self._button("Run isolated tests…"),
            w.view,
            self._button("Reload file"),
            w.apply_button,
            stop,
        ]
        w.prompt.setFocus()
        self.app.processEvents()
        self.assertIs(self.app.focusWidget(), w.prompt)

        for target in expected[1:] + [expected[0]]:
            QTest.keyClick(self.app.focusWidget(), Qt.Key.Key_Tab)
            self.app.processEvents()
            self.assertIs(self.app.focusWidget(), target)

        for target in reversed(expected):
            QTest.keyClick(
                self.app.focusWidget(),
                Qt.Key.Key_Backtab,
                Qt.KeyboardModifier.ShiftModifier,
            )
            self.app.processEvents()
            self.assertIs(self.app.focusWidget(), target)

        bar.setFocus()
        self.app.processEvents()
        QTest.keyClick(bar, Qt.Key.Key_Right)
        self.app.processEvents()
        self.assertEqual(w.tabs.currentIndex(), 1)
        QTest.keyClick(bar, Qt.Key.Key_Left)
        self.app.processEvents()
        self.assertEqual(w.tabs.currentIndex(), 0)

    def test_confirmation_dialogs_default_to_no_and_restore_focus(self):
        w = self.window
        seen = []

        def decline(key):
            box = QApplication.activeModalWidget()
            self.assertIsInstance(box, QMessageBox)
            no = box.button(QMessageBox.StandardButton.No)
            self.assertIs(box.defaultButton(), no)
            self.assertIs(box.focusWidget(), no)
            seen.append(box)
            QTest.keyClick(box, key)

        w.preview()
        w.apply_button.setFocus()
        self.app.processEvents()
        QTimer.singleShot(0, lambda: decline(Qt.Key.Key_Escape))
        w.apply()
        self.app.processEvents()
        self.assertIs(self.app.focusWidget(), w.apply_button)
        self.assertIsNotNone(w.project.pending)
        self.assertTrue(w.apply_button.isEnabled())
        self.assertEqual(len(seen), 1)
        w.stop()

        tests_button = self._button("Run isolated tests…")
        tests_button.setFocus()
        self.app.processEvents()
        QTimer.singleShot(0, lambda: decline(Qt.Key.Key_Return))
        w.tests()
        self.app.processEvents()
        self.assertIs(self.app.focusWidget(), tests_button)
        self.assertIsNone(w.job)
        self.assertEqual(len(seen), 2)

        controls = w.controls
        w.tabs.setCurrentIndex(2)
        self.app.processEvents()
        controls.guard = Mock()
        controls.ready = True
        controls.choices.addItem(
            "Kate / Sample / Find",
            {"app": "kate", "title": "Sample", "action": "find"},
        )
        controls.review.setEnabled(True)
        controls.review.setFocus()
        self.app.processEvents()
        with patch.object(controls, "run") as dispatch:
            QTimer.singleShot(0, lambda: decline(Qt.Key.Key_Escape))
            controls.approve()
            dispatch.assert_not_called()
        self.app.processEvents()
        self.assertIs(self.app.focusWidget(), controls.review)
        self.assertTrue(controls.ready)
        self.assertEqual(len(seen), 3)

    def test_escape_clears_pending_approval_from_focusable_controls(self):
        w = self.window
        for name, widget in (
            ("search field", w.query),
            ("file selector", w.files),
            ("original field", w.before),
            ("replacement field", w.after),
            ("output view", w.view),
            ("tab bar", w.tabs.tabBar()),
        ):
            with self.subTest(widget=name):
                w.preview()
                self.assertIsNotNone(w.project.pending)
                widget.setFocus()
                self.app.processEvents()
                QTest.keyClick(widget, Qt.Key.Key_Escape)
                self.app.processEvents()
                self.assertIsNone(w.project.pending)
                self.assertFalse(w.apply_button.isEnabled())
                self.assertEqual(
                    w.status.text(), "Stopped. Pending approvals cleared."
                )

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


PORTAL_SCRIPT = """\
import sys, time
from pathlib import Path
root = Path(__file__).resolve().parent.parent
with (root / "starts.log").open("a") as log:
    log.write("portal\\n")
mode_file = root / "portal_mode"
mode = mode_file.read_text().strip() if mode_file.exists() else "hold"
if mode == "exit":
    sys.exit(1)
print("bound Ctrl+Alt+Escape", flush=True)
if mode == "emergency_wait":
    trigger = root / "emergency.trigger"
    while not trigger.exists():
        time.sleep(0.02)
    print("stopped", flush=True)
while True:
    time.sleep(0.05)
"""

ASSIST_SCRIPT = """\
import json, sys, time
from pathlib import Path
root = Path(__file__).resolve().parent.parent
with (root / "starts.log").open("a") as log:
    log.write("assist\\n")
sys.stdin.readline()
mode_file = root / "assist_mode"
mode = mode_file.read_text().strip() if mode_file.exists() else "sleep"
if mode == "discover":
    print(json.dumps([{"app": "kate", "title": "Sample", "action": "find", "pid": 1, "start": "1", "path": [0], "number": 0}]), flush=True)
elif mode == "action":
    print(json.dumps({"status": "Requested once."}), flush=True)
elif mode == "error":
    print("not-json", flush=True)
else:
    time.sleep(30)
"""


@unittest.skipUnless(QApplication, "PySide6 not installed")
class ControlsProcessTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setStyle("Fusion")
        cls.app.setStyleSheet(STYLE)

    def setUp(self):
        state = tempfile.TemporaryDirectory()
        self.addCleanup(state.cleanup)
        env = patch.dict(os.environ, {"XDG_STATE_HOME": state.name})
        env.start()
        self.addCleanup(env.stop)

        fake = tempfile.TemporaryDirectory()
        self.addCleanup(fake.cleanup)
        self.fake_root = Path(fake.name)
        package = self.fake_root / "glidewren"
        package.mkdir()
        (package / "portal.py").write_text(PORTAL_SCRIPT)
        (package / "assist.py").write_text(ASSIST_SCRIPT)
        root_patch = patch.object(controls_module, "ROOT", self.fake_root)
        root_patch.start()
        self.addCleanup(root_patch.stop)

        self.timers = []

        class FakeTimer:
            @staticmethod
            def singleShot(ms, callback):
                self.timers.append((ms, callback))

        timer_patch = patch.object(controls_module, "QTimer", FakeTimer)
        timer_patch.start()
        self.addCleanup(timer_patch.stop)

        self.window = Desktop()
        self.addCleanup(self.window.close)
        self.window.show()
        self.app.processEvents()

    def _set_mode(self, name, mode):
        (self.fake_root / f"{name}_mode").write_text(mode)

    def _starts(self, kind):
        log = self.fake_root / "starts.log"
        if not log.exists():
            return 0
        return log.read_text().splitlines().count(kind)

    def _wait_until(self, predicate, timeout=3):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            self.app.processEvents()
            if predicate():
                return True
            time.sleep(0.01)
        self.app.processEvents()
        return predicate()

    def _process_alive(self, pid):
        try:
            os.kill(pid, 0)
            return True
        except ProcessLookupError:
            return False

    def _drain_deletes(self):
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.app.processEvents()

    def _start_guard(self):
        controls = self.window.controls
        self._set_mode("portal", "hold")
        controls.start()
        self.assertTrue(
            self._wait_until(
                lambda: controls.guard is not None and controls.arm.isEnabled()
            )
        )
        return controls.guard

    def _arm_worker(self, mode="sleep"):
        controls = self.window.controls
        self._set_mode("assist", mode)
        controls.arm_controls()
        worker = controls.worker
        self.assertIsNotNone(worker)
        self.assertTrue(
            self._wait_until(
                lambda: worker.state() == QProcess.ProcessState.Running
            )
        )
        self.assertTrue(self._wait_until(lambda: self._starts("assist") == 1))
        return worker

    def _assert_disarmed(self):
        controls = self.window.controls
        self.assertFalse(controls.ready)
        self.assertIsNone(controls.guard)
        self.assertIsNone(controls.worker)
        self.assertFalse(controls.review.isEnabled())
        self.assertEqual(controls.choices.count(), 0)
        self.assertTrue(controls.begin.isEnabled())
        self.assertFalse(controls.arm.isEnabled())
        self.assertEqual(self.window.indicator.text(), "LOCAL   /   SHARING OFF")

    def test_keyboard_stop_cancels_active_guard_and_worker_processes(self):
        w = self.window
        controls = w.controls
        guard = self._start_guard()
        worker = self._arm_worker("sleep")
        guard_pid = guard.processId()
        worker_pid = worker.processId()
        self.assertGreater(guard_pid, 0)
        self.assertGreater(worker_pid, 0)
        self.assertTrue(self._process_alive(guard_pid))
        self.assertTrue(self._process_alive(worker_pid))
        self.assertTrue(controls.ready)
        self.assertEqual(w.indicator.text(), "ASSISTANCE   /   ARMED")

        w.prompt.setFocus()
        self.app.processEvents()
        QTest.keyClick(w.prompt, Qt.Key.Key_Escape)

        self._assert_disarmed()
        self.assertEqual(
            controls.message.text(),
            "Stopped. Set up a new shortcut session to continue.",
        )
        self.assertEqual(w.status.text(), "Stopped. Pending approvals cleared.")
        self.assertFalse(self._process_alive(guard_pid))
        self.assertFalse(self._process_alive(worker_pid))
        self._drain_deletes()
        self.assertEqual(w.findChildren(QProcess), [])

    def test_late_signals_after_cancel_are_ignored(self):
        w = self.window
        controls = w.controls
        guard = self._start_guard()
        worker = self._arm_worker("sleep")
        w.stop()
        self._assert_disarmed()
        self.assertEqual(
            controls.message.text(),
            "Stopped. Set up a new shortcut session to continue.",
        )

        choice = {"app": "kate", "title": "Sample", "action": "find"}
        with patch.object(w, "report") as report:
            controls.done(worker, None)
            controls.done(worker, choice)
            controls.failed(worker)
            controls.stopped(guard)
            controls.events(guard)
            report.assert_not_called()

        self._assert_disarmed()
        self.assertEqual(
            controls.message.text(),
            "Stopped. Set up a new shortcut session to continue.",
        )
        self.assertEqual(w.status.text(), "Stopped. Pending approvals cleared.")
        self._drain_deletes()
        self.assertEqual(w.findChildren(QProcess), [])
        self._assert_disarmed()
        self.assertEqual(
            controls.message.text(),
            "Stopped. Set up a new shortcut session to continue.",
        )

    def test_stale_results_and_timeouts_do_not_affect_new_session(self):
        w = self.window
        controls = w.controls
        old_guard = self._start_guard()
        self._set_mode("assist", "discover")
        controls.arm_controls()
        old_worker = controls.worker
        self.assertIsNotNone(old_worker)
        self.assertTrue(
            self._wait_until(
                lambda: controls.worker is None and controls.choices.count() == 1
            )
        )
        self.assertTrue(controls.review.isEnabled())
        self.assertEqual(len(self.timers), 1)
        old_timer = self.timers[0][1]
        old_guard_pid = old_guard.processId()
        w.stop()
        self._assert_disarmed()
        self.assertFalse(self._process_alive(old_guard_pid))

        new_guard = self._start_guard()
        new_worker = self._arm_worker("sleep")
        new_guard_pid = new_guard.processId()
        new_worker_pid = new_worker.processId()
        self.assertTrue(controls.ready)
        self.assertFalse(controls.review.isEnabled())
        self.assertEqual(controls.choices.count(), 0)
        self.assertEqual(
            controls.message.text(),
            "Reading supported toolbar buttons only. Stop shortcut is active.",
        )

        choice = {"app": "kate", "title": "Sample", "action": "find"}
        with patch.object(w, "report") as report:
            controls.done(old_worker, None)
            controls.done(old_worker, choice)
            controls.failed(old_worker)
            controls.stopped(old_guard)
            controls.events(old_guard)
            old_timer()
            report.assert_not_called()

        self.assertIs(controls.guard, new_guard)
        self.assertIs(controls.worker, new_worker)
        self.assertTrue(controls.ready)
        self.assertFalse(controls.review.isEnabled())
        self.assertEqual(controls.choices.count(), 0)
        self.assertEqual(
            controls.message.text(),
            "Reading supported toolbar buttons only. Stop shortcut is active.",
        )
        self.assertEqual(w.indicator.text(), "ASSISTANCE   /   ARMED")
        self.assertTrue(self._process_alive(new_guard_pid))
        self.assertTrue(self._process_alive(new_worker_pid))

        w.stop()
        self._assert_disarmed()
        self.assertFalse(self._process_alive(new_guard_pid))
        self.assertFalse(self._process_alive(new_worker_pid))
        self._drain_deletes()
        self.assertEqual(w.findChildren(QProcess), [])

    def test_duplicate_worker_and_arm_execution_are_prevented(self):
        controls = self.window.controls
        self._start_guard()
        worker = self._arm_worker("sleep")
        worker_pid = worker.processId()
        self.assertEqual(self._starts("assist"), 1)

        controls.arm_controls()
        controls.run({"app": "kate", "title": "Sample", "action": "find"})

        self.assertIs(controls.worker, worker)
        self.assertEqual(worker.processId(), worker_pid)
        self.assertEqual(worker.state(), QProcess.ProcessState.Running)
        self.assertEqual(self._starts("assist"), 1)
        self.assertTrue(self._process_alive(worker_pid))

    def test_worker_timeout_terminates_processes_and_restores_state(self):
        w = self.window
        controls = w.controls
        guard = self._start_guard()
        worker = self._arm_worker("sleep")
        guard_pid = guard.processId()
        worker_pid = worker.processId()
        self.assertEqual(len(self.timers), 1)
        milliseconds, timeout = self.timers[0]
        self.assertEqual(milliseconds, 7000)

        timeout()

        self._assert_disarmed()
        self.assertEqual(
            controls.message.text(),
            "Accessibility timed out or stopped. Check the target before retrying.",
        )
        self.assertEqual(w.status.text(), "Stopped. Pending approvals cleared.")
        self.assertFalse(self._process_alive(guard_pid))
        self.assertFalse(self._process_alive(worker_pid))
        self._drain_deletes()
        self.assertEqual(w.findChildren(QProcess), [])

    def test_guard_termination_cancels_active_worker_and_restores_state(self):
        w = self.window
        controls = w.controls
        guard = self._start_guard()
        worker = self._arm_worker("sleep")
        guard_pid = guard.processId()
        worker_pid = worker.processId()

        guard.kill()

        self.assertTrue(
            self._wait_until(
                lambda: controls.guard is None and controls.worker is None
            )
        )
        self._assert_disarmed()
        self.assertEqual(
            controls.message.text(),
            "Stop activated, permission denied or session expired. No more controls are enabled.",
        )
        self.assertEqual(w.indicator.text(), "LOCAL   /   SHARING OFF")
        self.assertFalse(self._process_alive(guard_pid))
        self.assertFalse(self._process_alive(worker_pid))
        self._drain_deletes()
        self.assertEqual(w.findChildren(QProcess), [])

    def test_guard_emergency_stop_event_cancels_active_worker(self):
        w = self.window
        controls = w.controls
        self._set_mode("portal", "emergency_wait")
        controls.start()
        self.assertTrue(
            self._wait_until(
                lambda: controls.guard is not None and controls.arm.isEnabled()
            )
        )
        guard = controls.guard
        worker = self._arm_worker("sleep")
        guard_pid = guard.processId()
        worker_pid = worker.processId()

        (self.fake_root / "emergency.trigger").write_text("stop")
        self.assertTrue(
            self._wait_until(
                lambda: controls.guard is None and controls.worker is None
            )
        )

        self._assert_disarmed()
        self.assertEqual(
            controls.message.text(),
            "Emergency stop activated. Assistance disabled.",
        )
        self.assertEqual(w.indicator.text(), "LOCAL   /   SHARING OFF")
        self.assertFalse(self._process_alive(guard_pid))
        self.assertFalse(self._process_alive(worker_pid))
        self._drain_deletes()
        self.assertEqual(w.findChildren(QProcess), [])
