"""Separate one-shot accessibility control panel. No model or MCP interface."""

import json
import sys
from PySide6.QtCore import QProcess, QTimer
from PySide6.QtWidgets import QWidget, QVBoxLayout, QLabel, QPushButton, QComboBox
from PySide6.QtCore import Qt
from .workspace import ROOT


class Controls(QWidget):
    def __init__(self, owner):
        super().__init__()
        self.owner = owner
        self.guard = self.worker = None
        self.ready = False
        layout = QVBoxLayout(self)
        layout.setSpacing(14)
        heading = QLabel("SUPERVISED ACCESSIBILITY   /   EXPERIMENTAL")
        heading.setObjectName("kicker")
        layout.addWidget(heading)
        instructions = QLabel(
            "Open a disposable Kate document and enable KDE accessibility before testing. "
            "Only explicitly approved, allowlisted actions are permitted. "
            "GlideWren never changes accessibility settings automatically."
        )
        instructions.setWordWrap(True)
        layout.addWidget(instructions)
        self.message = QLabel(
            "Bind a KDE Stop shortcut, then click Arm controls. The shortcut stops immediately. Access expires after two minutes."
        )
        self.message.setTextFormat(Qt.TextFormat.PlainText)
        self.message.setWordWrap(True)
        layout.addWidget(self.message)
        self.begin = QPushButton("Set up Stop in KDE…")
        self.begin.clicked.connect(self.start)
        layout.addWidget(self.begin)
        self.arm = QPushButton("Arm controls")
        self.arm.setEnabled(False)
        self.arm.clicked.connect(self.arm_controls)
        layout.addWidget(self.arm)
        self.choices = QComboBox()
        self.choices.setMinimumContentsLength(15)
        self.choices.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        layout.addWidget(self.choices)
        self.review = QPushButton("Review one action…")
        self.review.setEnabled(False)
        self.review.clicked.connect(self.approve)
        layout.addWidget(self.review)
        layout.addStretch()

    def reset(self, text="Stopped. Set up a new shortcut session to continue."):
        self.ready = False
        self.choices.clear()
        self.review.setEnabled(False)
        self.begin.setEnabled(True)
        self.arm.setEnabled(False)
        self.message.setText(text)
        guard, worker = self.guard, self.worker
        self.guard = self.worker = None
        for p in (worker, guard):
            if p:
                if p.state() != QProcess.ProcessState.NotRunning:
                    p.kill()
                    p.waitForFinished(200)
                p.deleteLater()

    def start(self):
        self.owner.stop()
        p = QProcess(self)
        self.guard = p
        self.begin.setEnabled(False)
        self.message.setText(
            "Choose a Stop shortcut in KDE. After it is bound, click Arm controls."
        )
        p.readyReadStandardOutput.connect(lambda: self.events(p))
        p.finished.connect(lambda *args: self.stopped(p))
        p.errorOccurred.connect(lambda *args: self.stopped(p))
        p.start(sys.executable, ["-I", str(ROOT / "glidewren/portal.py"), "--shortcut"])

    def stopped(self, p):
        if self.guard is not p:
            return
        self.owner.stop()
        self.message.setText(
            "Stop activated, permission denied or session expired. No more controls are enabled."
        )

    def events(self, p):
        if p is not self.guard:
            return
        while p.canReadLine():
            line = bytes(p.readLine()).decode(errors="replace").strip()
            if line.startswith("bound "):
                self.arm.setEnabled(True)
                self.message.setText(
                    "Stop shortcut: " + line[6:] +
                    ". Click Arm controls to enable discovery. Press the shortcut once to stop."
                )
            elif line == "stopped":
                self.owner.stop()
                self.message.setText("Emergency stop activated. Assistance disabled.")

    def arm_controls(self):
        if (
            self.guard is None
            or self.guard.state() != QProcess.ProcessState.Running
            or not self.arm.isEnabled()
            or self.ready
        ):
            return
        self.ready = True
        self.arm.setEnabled(False)
        self.owner.indicator.setText("ASSISTANCE   /   ARMED")
        self.message.setText("Reading supported toolbar buttons only. Stop shortcut is active.")
        self.run(None)

    def approve(self):
        choice = self.choices.currentData()
        guard = self.guard
        if not self.ready or not choice or not guard:
            return
        msg = f"{choice['app']}  ·  {choice['title']}\n\nRequest “{choice['action']}” once?"
        if (
            self.owner.confirm("Approve one toolbar action", msg)
            and self.guard is guard
            and self.ready
        ):
            self.run(choice)

    def run(self, choice):
        if (
            self.worker
            or not self.ready
            or not self.guard
            or self.guard.state() != QProcess.ProcessState.Running
        ):
            return
        self.review.setEnabled(False)
        p = QProcess(self)
        self.worker = p
        p.finished.connect(lambda *args: self.done(p, choice))
        p.errorOccurred.connect(lambda *args: self.failed(p))
        p.start(sys.executable, ["-I", str(ROOT / "glidewren/assist.py")])
        if not p.waitForStarted(1000):
            self.failed(p)
            return
        p.write((json.dumps(choice) + "\n").encode())
        p.closeWriteChannel()
        QTimer.singleShot(7000, lambda: self.failed(p))

    def failed(self, p):
        if p is self.worker:
            self.owner.stop()
            self.message.setText(
                "Accessibility timed out or stopped. Check the target before retrying."
            )

    def done(self, p, choice):
        if self.worker is not p:
            return
        self.worker = None
        raw = bytes(p.readAllStandardOutput())
        p.deleteLater()
        try:
            data = json.loads(raw)
        except ValueError:
            data = {
                "error": "Accessibility is unavailable. Check python-gobject and AT-SPI."
            }
        if isinstance(data, list) and data and choice is None:
            for item in data:
                self.choices.addItem(
                    f"{item['app']}  /  {item['title']}  /  {item['action']}", item
                )
            self.review.setEnabled(True)
            self.message.setText(
                "Review the app, window title and button. Stop ends the session."
            )
            return
        self.owner.stop()
        if isinstance(data, dict):
            self.message.setText(
                data.get("status") or data.get("error", "No action verified.")
            )
            if choice:
                self.owner.report(
                    "Toolbar", "Requested" if data.get("status") else "Unverified"
                )
        else:
            self.message.setText(
                "No supported accessible toolbar buttons were exposed. "
                "Check that the application supports AT-SPI on this KDE session; "
                "no control action was performed."
            )
