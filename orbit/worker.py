"""Bound the lifetime of a single out-of-process battery query."""

import json
import logging
from pathlib import Path
from uuid import uuid4

from PySide6.QtCore import QObject, QProcess, QTimer, Signal

from .paths import command
from .state import Observation

log = logging.getLogger(__name__)


class ProbeManager(QObject):
    readingReady = Signal(object)
    busyChanged = Signal(bool)

    def __init__(self, directory, parent=None, timeout_ms=5000):
        super().__init__(parent)
        self.directory = Path(directory) / "queries"
        self.directory.mkdir(parents=True, exist_ok=True)
        self.active = None
        self.closing = False
        self.timeout_ms = timeout_ms

    @property
    def busy(self):
        return self.active is not None

    def refresh(self):
        if self.busy or self.closing:
            return
        process = QProcess(self)
        path = self.directory / (uuid4().hex + ".json")
        timer = QTimer(process)
        timer.setSingleShot(True)
        self.active = process, timer, path
        process.finished.connect(lambda code, status: self.finish(process, code))
        process.errorOccurred.connect(
            lambda error: self.finish(process, -1) if error == QProcess.FailedToStart else None
        )
        timer.timeout.connect(lambda: self.finish(process, -2))
        args = command("--probe-device", "all", "--output", path)
        self.busyChanged.emit(True)
        timer.start(self.timeout_ms)
        process.start(args[0], args[1:])

    def finish(self, process, code):
        if not self.active or self.active[0] is not process:
            return
        _, timer, path = self.active
        self.active = None
        timer.stop()
        if process.state() != QProcess.NotRunning:
            process.kill()
            process.waitForFinished(500)
        process.deleteLater()
        try:
            if code != 0 or path.stat().st_size > 16384:
                raise ValueError("Failed probe")
            batch = json.loads(path.read_text(encoding="utf-8"))["readings"]
            reading = [Observation(**item) for item in batch]
            if len(reading) != 2 or {r.device for r in reading} != {"mouse", "keyboard"}:
                raise ValueError("Incomplete device list")
        except (OSError, ValueError, TypeError, KeyError) as error:
            if not self.closing:
                log.warning("scan=failed code=%d error=%s", code, type(error).__name__)
            reading = Observation(
                "mouse", "timeout" if code == -2 else "error", detail="scan-failed"
            )
        finally:
            for file in (path, path.with_suffix(".json.tmp")):
                try:
                    file.unlink(missing_ok=True)
                except OSError:
                    pass
        if not self.closing:
            self.readingReady.emit(reading)
            self.busyChanged.emit(False)

    def shutdown(self):
        self.closing = True
        if self.active:
            self.finish(self.active[0], -2)
