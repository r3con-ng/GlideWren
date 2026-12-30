"""Qt desktop client. Workers only return data, approvals stay on the UI thread."""

import os
import signal
import struct
import sys
import tempfile
import threading
from pathlib import Path
from PySide6.QtCore import Qt, QProcess, QTimer, Signal, QObject
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QMainWindow,
    QWidget,
    QFrame,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QVBoxLayout,
    QPushButton,
    QTabWidget,
    QMessageBox,
    QSplitter,
)
from . import assistant, guide
from .controls import Controls
from .workspace import Project, Receipts, ROOT
from .jobs import TestJob

STYLE = """
QWidget{background:#f4f7f6;color:#133338;font-size:14px}
QFrame#header,QFrame#header QLabel{background:#0e3036;color:#f3faf8}
QLabel#brand{font-weight:700;font-size:23px}
QLabel#kicker{color:#216861;font-weight:700;font-size:12px}
QLabel#detail{color:#4c6468;font-size:13px}
QLabel#status{color:#0a5554;font-size:13px;font-weight:600}
QLabel#preview{background:#122d32;color:#d7ebe7;border-radius:9px;padding:5px}
QPushButton{background:white;border:1px solid #c6d7d5;border-radius:7px;padding:9px 14px;font-weight:600}
QPushButton:hover{background:#e4f4ee;border-color:#198479}
QPushButton:disabled{background:#e6edeb;color:#627674}
QPushButton#primary{background:#00665f;color:white;border:1px solid #00665f}
QPushButton#primary:hover{background:#064e4c}
QPushButton#stop{background:#fce5d8;border:1px solid #fce5d8;color:#942e18}
QPushButton#record:pressed{background:#ffd0b3}
QPushButton:focus{border:2px solid #0e3036;padding:8px 13px}
QPushButton#primary:focus{border:2px solid #c3f27d;padding:8px 13px}
QPushButton#stop:focus{border:2px solid #0e3036;padding:8px 13px}
QLineEdit,QComboBox,QPlainTextEdit{border:1px solid #c2d3d0;background:white;border-radius:7px;padding:8px;selection-background-color:#186a65;selection-color:white}
QLineEdit:focus,QComboBox:focus,QPlainTextEdit:focus{border:1px solid #008074}
QPlainTextEdit{font-family:"Noto Sans Mono","DejaVu Sans Mono",monospace;font-size:13px}
QTabWidget::pane{border:0;border-top:1px solid #c8d9d7}
QTabBar::tab{padding:10px 18px;color:#4d6367;font-weight:600}
QTabBar::tab:selected{border-bottom:3px solid #087970;color:#00665f}
QTabBar::tab:selected:focus{background:#e4f4ee;border-bottom:3px solid #0e3036}
QSplitter::handle{background:#e6edeb}
"""


def row(*items):
    layout = QHBoxLayout()
    layout.setSpacing(9)
    for item in items:
        if item is None:
            layout.addStretch()
        elif isinstance(item, tuple):
            layout.addWidget(item[0], item[1])
        else:
            layout.addWidget(item)
    return layout


def column(parent, margin=0):
    layout = QVBoxLayout(parent)
    layout.setSpacing(11)
    layout.setContentsMargins(margin, margin, margin, margin)
    return layout


def label(text, kind="detail"):
    obj = QLabel(text)
    obj.setTextFormat(Qt.TextFormat.PlainText)
    obj.setObjectName(kind)
    return obj


def button(text, fn, style=""):
    obj = QPushButton(text)
    obj.setObjectName(style)
    obj.clicked.connect(lambda: fn())
    return obj


def field(hint):
    obj = QLineEdit()
    obj.setPlaceholderText(hint)
    obj.setAccessibleName(hint)
    return obj


def output():
    obj = QPlainTextEdit()
    obj.setReadOnly(True)
    return obj


class Results(QObject):
    ready = Signal(int, object, object)


class Desktop(QMainWindow):
    def __init__(self, project=None):
        super().__init__()
        self.setWindowTitle("GlideWren")
        self.setWindowIcon(QIcon(str(ROOT / "packaging/glidewren.svg")))
        self.resize(1080, 744)
        self.setMinimumSize(840, 620)
        body = QWidget()
        self.setCentralWidget(body)
        layout = column(body)
        layout.setSpacing(0)
        self.project = None
        self.demo = None
        self.job = None
        self.stream = None
        self.voice = None
        self.frame = b""
        self.buffer = bytearray()
        self.frozen = False
        self.epoch = 0
        self.busy = False
        self.receipts = Receipts()
        self.signal = Results()
        self.signal.ready.connect(self.complete)
        head = QFrame()
        head.setObjectName("header")
        logo = label("")
        logo.setPixmap(self.windowIcon().pixmap(38, 38))
        self.indicator = label("LOCAL   /   SHARING OFF", "live")
        self.indicator.setStyleSheet("color:#c3f27d;font-weight:700;font-size:12px")
        banner = row(
            logo,
            label("GlideWren", "brand"),
            None,
            self.indicator,
            button("■   Stop", self.stop, "stop"),
        )
        banner.setContentsMargins(23, 13, 23, 13)
        head.setLayout(banner)
        layout.addWidget(head)
        panel = QWidget()
        layout.addWidget(panel, 1)
        content = column(panel, 22)
        self.prompt = field("Try “find heading”, “show me Save” or “run tests”")
        self.prompt.returnPressed.connect(self.ask)
        self.talk = QPushButton("Hold to talk")
        self.talk.setObjectName("record")
        self.talk.pressed.connect(self.record)
        self.talk.released.connect(self.release)
        content.addLayout(
            row((self.prompt, 1), self.talk, button("Ask", self.ask, "primary"))
        )
        self.tabs = QTabWidget()
        content.addWidget(self.tabs, 1)
        self.work_page()
        self.guide_page()
        self.controls = Controls(self)
        self.tabs.addTab(self.controls, "Supervised controls")
        self.activity = output()
        self.tabs.addTab(self.activity, "Activity")
        self.tabs.currentChanged.connect(self.tab)
        self.status = label("Ready. Choose a project or try the sample.", "status")
        self.status.setWordWrap(True)
        content.addWidget(self.status)
        self.job_timer = QTimer(self)
        self.job_timer.timeout.connect(self.refresh_job)
        if project:
            self.open_project(project)

    def work_page(self):
        work = QWidget()
        self.tabs.addTab(work, "Project")
        layout = column(work, 10)
        self.folder = label("No folder selected", "kicker")
        layout.addLayout(
            row(
                (self.folder, 1),
                button("Try sample", self.sample),
                button("Open folder", self.choose),
            )
        )
        split = QSplitter()
        left = QWidget()
        right = QWidget()
        split.addWidget(left)
        split.addWidget(right)
        split.setHandleWidth(12)
        split.setSizes([325, 640])
        layout.addWidget(split, 1)
        col = column(left)
        col.addWidget(label("SEARCH THE PROJECT", "kicker"))
        self.query = field("Exact text")
        self.query.returnPressed.connect(self.search)
        col.addLayout(row((self.query, 1), button("Find", self.search)))
        col.addSpacing(4)
        col.addWidget(label("REVIEW ONE REPLACEMENT", "kicker"))
        self.files = QComboBox()
        self.files.setMinimumContentsLength(12)
        self.files.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.files.currentIndexChanged.connect(self.show_file)
        col.addWidget(self.files)
        self.before = field("Original text")
        self.after = field("Replacement")
        for widget in (self.before, self.after):
            col.addWidget(widget)
            widget.textChanged.connect(self.invalidate)
        col.addLayout(
            row(
                button("Preview diff", self.preview, "primary"),
                button("Undo…", self.undo),
            )
        )
        col.addStretch()
        col.addWidget(button("Run isolated tests…", self.tests))
        col = column(right)
        self.caption = label("WORKSPACE", "kicker")
        col.addWidget(self.caption)
        self.view = output()
        self.view.setPlainText(
            "Start with the sample project\n\n1. Run its test to see a failing heading.\n2. Preview the suggested change.\n3. Apply the edit and rerun the test.\n\nYou can undo the change in this session."
        )
        col.addWidget(self.view, 1)
        self.apply_button = button("Apply reviewed change…", self.apply, "primary")
        self.apply_button.setEnabled(False)
        col.addLayout(
            row(button("Reload file", self.show_file), None, self.apply_button)
        )

    def guide_page(self):
        page = QWidget()
        self.tabs.addTab(page, "Window guide")
        col = column(page, 10)
        self.share = button("Choose window…", self.share_window, "primary")
        self.lookup = field("Visible label, e.g. Save As")
        self.lookup.returnPressed.connect(self.locate)
        col.addLayout(
            row(
                self.share,
                (self.lookup, 1),
                button("Highlight", self.locate),
                button("Ask local vision", lambda: self.locate(True)),
                button("Resume", self.resume),
            )
        )
        self.preview_image = label(
            "Choose one window in the KDE picker.\n\nHighlights appear here. GlideWren will not move your pointer.",
            "preview",
        )
        self.preview_image.setAlignment(Qt.AlignmentFlag.AlignCenter)
        from PySide6.QtWidgets import QSizePolicy

        self.preview_image.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored
        )
        col.addWidget(self.preview_image, 1)
        self.hint = label(
            "Only the selected window is shared with this local preview. Stop ends sharing."
        )
        self.hint.setWordWrap(True)
        col.addWidget(self.hint)

    def tab(self, index):
        if index != 1 and self.stream:
            self.stop()
        if index == 3:
            self.activity.setPlainText(
                "\n".join("   ·   ".join(row) for row in self.receipts.recent())
                or "No completed tasks yet."
            )

    def notify(self, msg):
        self.status.setText(str(msg).splitlines()[0][:165] if str(msg) else "Ready.")

    def report(self, kind, outcome):
        try:
            self.receipts.write(kind, outcome)
        except Exception:
            self.notify("Task completed. Local activity storage is unavailable.")

    def safe(self, action):
        try:
            return action()
        except Exception as exc:
            self.notify(exc)

    def later(self, fn, done, message):
        if self.busy:
            return self.notify("Wait for the active request, or press Stop.")
        self.busy = True
        stamp = self.epoch
        self.notify(message)

        def run():
            try:
                value = fn()
            except Exception as exc:
                value = exc
            try:
                self.signal.ready.emit(stamp, done, value)
            except RuntimeError:
                pass

        threading.Thread(target=run, daemon=True).start()

    def complete(self, stamp, done, value):
        if stamp != self.epoch:
            return
        self.busy = False
        if isinstance(value, Exception):
            self.notify(value)
        else:
            self.safe(lambda: done(value))

    def confirm(self, title, text):
        previous = self.focusWidget()
        box = QMessageBox(self)
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setWindowTitle(title)
        box.setText(text)
        box.setStandardButtons(
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
        )
        box.setDefaultButton(QMessageBox.StandardButton.No)
        result = box.exec()
        box.deleteLater()
        if previous is not None:

            def restore():
                try:
                    if previous.isVisible() and previous.isEnabled():
                        self.activateWindow()
                        previous.setFocus(Qt.FocusReason.OtherFocusReason)
                except RuntimeError:
                    pass

            QTimer.singleShot(0, restore)
        return result == QMessageBox.StandardButton.Yes

    def choose(self):
        folder = QFileDialog.getExistingDirectory(self, "Choose a project")
        if folder:
            self.safe(lambda: self.open_project(folder))

    def sample(self):
        if self.demo is None:
            self.demo = tempfile.TemporaryDirectory(prefix="glidewren-demo-")
            base = Path(self.demo.name)
            (base / "tests").mkdir()
            (base / "README.md").write_text("# Project heading\n")
            (base / "tests/test_heading.py").write_text(
                "import unittest\nfrom pathlib import Path\nclass Heading(unittest.TestCase):\n    def test_heading(self):\n        self.assertEqual(Path('README.md').read_text().strip(), '# GlideWren')\n"
            )
        self.open_project(self.demo.name)
        self.before.setText("Project heading")
        self.after.setText("GlideWren")
        self.notify("Sample ready. Run tests, preview the fix, then rerun tests.")

    def open_project(self, path):
        project = Project(path)
        paths = project.call("list")["paths"]
        self.stop()
        self.project = project
        self.folder.setText(project.path.name[:45])
        self.folder.setToolTip(str(project.path))
        self.before.clear()
        self.after.clear()
        self.query.clear()
        self.files.blockSignals(True)
        self.files.clear()
        self.files.addItems(paths)
        self.files.setCurrentIndex(
            paths.index("README.md") if "README.md" in paths else 0
        )
        self.files.blockSignals(False)
        self.view.clear()
        self.show_file()

    def invalidate(self):
        self.apply_button.setEnabled(False)
        if self.project:
            self.project.pending = None

    def show_file(self, *_):
        self.invalidate()
        self.view.clear()
        if not self.project or not self.files.currentText():
            return self.notify("No visible files in this folder.")
        self.caption.setText("FILE PREVIEW")

        def read():
            text = self.project.call("read", path=self.files.currentText())["text"]
            self.view.setPlainText(
                text[:60000] + ("\n[Preview shortened]" if len(text) > 60000 else "")
            )
            self.notify("Preview only. Files stay local.")

        self.safe(read)

    def search(self):
        if not self.project:
            return self.notify("Select a project first.")
        self.invalidate()
        ws = self.project
        query = self.query.text()

        def show(result):
            self.invalidate()
            self.caption.setText("SEARCH RESULTS")
            self.view.setPlainText(
                "\n".join(
                    f"{h['path']}  ·  {h['line']}\n{h['preview']}\n"
                    for h in result["hits"]
                )
                or "No matches."
            )
            self.notify(
                "First 100 matches."
                if result["limited"]
                else f"{len(result['hits'])} results."
            )

        self.later(lambda: ws.call("find", query=query), show, "Searching…")

    def preview(self):
        if self.project:
            self.invalidate()
            self.safe(
                lambda: self.render_diff(
                    self.project.preview(
                        self.files.currentText(), self.before.text(), self.after.text()
                    )
                )
            )
        else:
            self.notify("Choose a project first.")

    def undo(self):
        if self.project:
            self.invalidate()
            self.safe(lambda: self.render_diff(self.project.undo_preview()))

    def render_diff(self, item):
        self.caption.setText("UNDO PREVIEW" if item.undo else "DIFF PREVIEW")
        self.view.setPlainText(item.diff())
        self.apply_button.setEnabled(True)
        self.notify("Review the full change. Approval expires in two minutes.")

    def apply(self):
        item = self.project.pending if self.project else None
        if item and self.confirm(
            "Confirm file change", f"Apply the displayed diff to {item.path}?"
        ):
            self.apply_button.setEnabled(False)

            def save():
                digest = self.project.apply(item.token)
                self.report("Undo" if item.undo else "Edit", "Verified")
                self.files.setCurrentText(item.path)
                self.show_file()
                self.notify("Saved and verified   ·   " + digest[:12])

            self.safe(save)

    def tests(self):
        if not self.project:
            return self.notify("Select a project first.")
        if self.job:
            return self.notify("A test is already running.")
        if not self.confirm(
            "Run project tests",
            "Run Python unittest discovery in a read-only copy with no network? Only run projects you trust.",
        ):
            return
        self.invalidate()
        self.job = TestJob(self.project).start()
        self.caption.setText("TEST OUTPUT")
        self.view.clear()
        self.job_timer.start(150)
        self.notify("Running isolated tests…")

    def refresh_job(self):
        if not self.job:
            return
        self.invalidate()
        self.view.setPlainText(self.job.output)
        if self.job.finished.is_set():
            self.notify("Test run " + self.job.state + ".")
            self.report("Tests", self.job.state)
            self.job_timer.stop()
            self.job = None

    def ask(self):
        text = self.prompt.text().strip()
        if text.lower() in ("stop", "cancel", "pause", "रुको", "रुक जाओ", "bas karo"):
            return self.stop()

        def route(result):
            kind, value = result
            if kind == "stop":
                self.stop()
            elif kind == "guide":
                self.tabs.setCurrentIndex(1)
                self.lookup.setText(value)
                if self.frame:
                    self.locate()
                else:
                    self.notify("Choose a window to locate this label.")
            else:
                self.tabs.setCurrentIndex(0)
                if kind == "search":
                    self.query.setText(value)
                    self.search()
                elif kind == "tests":
                    self.tests()
                elif kind == "undo":
                    self.undo()
                else:
                    self.invalidate()
                    self.caption.setText("LOCAL MODEL")
                    self.view.setPlainText(value)
                    self.notify("Advice only. No files changed.")

        self.later(
            lambda: assistant.intent(text), route, "Reading the request locally…"
        )

    def record(self):
        if self.voice or self.busy:
            return
        if not assistant.WHISPER.exists() or not assistant.WEIGHTS.exists():
            return self.notify("Run scripts/setup-media to enable voice.")
        self.recdir = tempfile.TemporaryDirectory(prefix="glidewren-voice-")
        path = Path(self.recdir.name) / "input.wav"
        proc = QProcess(self)
        self.voice = proc
        proc.finished.connect(lambda *args: self.transcribe(proc, path))
        proc.errorOccurred.connect(lambda *_: self.audio_error(proc))
        proc.start(
            "/usr/bin/pw-record",
            ["--rate=16000", "--channels=1", "--format=s16", str(path)],
        )
        self.notify("Recording locally. Release to transcribe, then review the text.")
        QTimer.singleShot(30000, lambda: self.release() if self.voice is proc else None)

    def audio_error(self, proc):
        if self.voice is proc and proc.error() == QProcess.ProcessError.FailedToStart:
            self.voice = None
            self.recdir.cleanup()
            self.notify("Cannot start PipeWire recording.")

    def release(self):
        proc = self.voice
        if proc and proc.processId() > 0:
            try:
                os.kill(proc.processId(), signal.SIGINT)
            except ProcessLookupError:
                pass
            QTimer.singleShot(1500, lambda: proc.kill() if self.voice is proc else None)
        elif proc:
            proc.kill()

    def transcribe(self, proc, path):
        if self.voice is not proc:
            return
        self.voice = None
        data = self.recdir
        proc.deleteLater()

        def task():
            try:
                return assistant.transcribe(path)
            finally:
                data.cleanup()

        def done(text):
            self.prompt.setText(text)
            self.notify(
                "Review the transcript and press Ask."
                if text
                else "No speech detected."
            )

        if self.busy:
            data.cleanup()
            self.notify("Recording discarded while busy.")
            return
        self.later(task, done, "Transcribing with local Whisper…")

    def share_window(self):
        self.stop()
        proc = QProcess(self)
        self.stream = proc
        proc.readyReadStandardOutput.connect(lambda: self.frames(proc))
        proc.finished.connect(lambda *args: self.end_stream(proc))
        proc.errorOccurred.connect(lambda *_: self.end_stream(proc))
        proc.start(sys.executable, ["-I", str(ROOT / "glidewren/portal.py")])
        self.notify("Select one window in KDE. Cancel to stay private.")
        self.indicator.setText("WINDOW PICKER")

    def end_stream(self, proc):
        if self.stream is proc:
            error = bytes(proc.readAllStandardError()).decode(errors="replace").strip()
            self.stop()
            self.notify(error or "Window sharing ended.")

    def frames(self, proc):
        if self.stream is not proc:
            return
        self.buffer.extend(bytes(proc.readAllStandardOutput()))
        while len(self.buffer) >= 4:
            size = struct.unpack("!I", self.buffer[:4])[0]
            if size > 10000000 or size < 1:
                return self.stop()
            if len(self.buffer) < size + 4:
                return
            png = bytes(self.buffer[4 : 4 + size])
            del self.buffer[: size + 4]
            if self.frozen:
                continue
            if not self.frame:
                self.notify("Live preview. Enter the words to highlight.")
                self.indicator.setText("SHARING   /   ONE WINDOW")
            self.frame = png
            self.paint_frame([])

    def paint_frame(self, boxes):
        pix = QPixmap()
        if not pix.loadFromData(self.frame, "PNG"):
            return
        painter = QPainter(pix)
        painter.setPen(QPen(QColor("#ff673a"), 4))
        for x, y, w, h in boxes:
            painter.drawRoundedRect(x - 7, y - 6, w + 14, h + 12, 5, 5)
        painter.end()
        self.preview_image.setPixmap(
            pix.scaled(
                self.preview_image.size() * 0.95,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
        )

    def locate(self, vision=False):
        if not self.frame or self.busy:
            return self.notify("Wait for the preview or active task.")
        label = self.lookup.text().strip()
        if not label:
            return self.notify("Enter a label first.")
        self.frozen = True
        image = self.frame
        self.indicator.setText("SHARING   /   PREVIEW PAUSED")

        def show(out):
            if vision:
                self.hint.setText(out[:400])
            else:
                self.paint_frame(out)
                self.hint.setText(
                    f"{len(out)} matching labels in this still image."
                    if out
                    else "No exact label found. Try local vision or different words."
                )
            self.notify("Preview paused. Resume to refresh, or Stop to end sharing.")

        self.later(
            lambda: (
                assistant.describe(image, label)
                if vision
                else guide.locate(image, label)
            ),
            show,
            "Checking a single local frame…",
        )

    def resume(self):
        if not self.stream:
            return self.notify("Select a window to begin.")
        self.epoch += 1
        self.busy = False
        self.frozen = False
        self.frame = b""
        self.preview_image.setText("Waiting for a fresh frame…")
        self.hint.setText("Sharing one window locally.")

    def stop(self):
        if hasattr(self, "controls"):
            self.controls.reset()
        self.epoch += 1
        self.invalidate()
        self.busy = False
        if self.job:
            self.job.cancel()
            self.job = None
            self.job_timer.stop()
        proc, self.stream = self.stream, None
        if proc:
            proc.kill()
            proc.waitForFinished(300)
            proc.deleteLater()
        rec, self.voice = self.voice, None
        if rec:
            rec.kill()
            rec.waitForFinished(300)
            rec.deleteLater()
            self.recdir.cleanup()
        self.frame = b""
        self.buffer.clear()
        self.frozen = False
        self.preview_image.setText("Sharing off. Choose a window to start.")
        self.hint.setText(
            "Guidance only. The pointer and keyboard stay under your control."
        )
        self.indicator.setText("LOCAL   /   SHARING OFF")
        self.notify("Stopped. Pending approvals cleared.")

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self.stop()
        else:
            super().keyPressEvent(event)

    def closeEvent(self, event):
        self.stop()
        self.receipts.db.close()
        if self.demo:
            self.demo.cleanup()
        super().closeEvent(event)


def launch(project=None):
    app = QApplication.instance() or QApplication(sys.argv[:1])
    app.setStyle("Fusion")
    app.setStyleSheet(STYLE)
    window = Desktop(project)
    window.show()
    return app.exec()
