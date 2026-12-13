"""Offscreen-only entry points. Never used for normal startup."""

import json
import tempfile
import time
from pathlib import Path

from PySide6.QtCore import QObject, QPoint, QTimer, Signal
from PySide6.QtGui import QColor, QFontInfo, QImage, QPainter
from PySide6.QtWidgets import QApplication

from .artwork import DARK
from .fonts import load_fonts
from .options import SettingsDialog
from .state import DeviceState, Observation, fixture
from .ui import Panel


def save_widget(widget, path, scale=2):
    widget.ensurePolished()
    widget.show()
    QApplication.processEvents()
    widget.setFocus()
    QApplication.processEvents()
    im = QImage(round(widget.width() * scale), round(widget.height() * scale),
                QImage.Format.Format_ARGB32_Premultiplied)
    im.setDevicePixelRatio(scale)
    im.fill(QColor("#17191C" if widget.colors is DARK else "#E8ECF0"))
    p = QPainter(im)
    widget.render(p, QPoint())
    p.end()
    path.parent.mkdir(parents=True, exist_ok=True)
    if not im.save(str(path)):
        raise RuntimeError("Cannot save offscreen capture")


class FixtureWorker(QObject):
    readingReady = Signal(object)
    busyChanged = Signal(bool)

    def __init__(self, *args):
        super().__init__()
        self.busy = False
        self.closing = False

    def refresh(self):
        if self.busy or self.closing:
            return
        self.busy = True
        self.busyChanged.emit(True)

        def done():
            if self.closing:
                return
            self.readingReady.emit(fixture().current)
            self.busy = False
            self.busyChanged.emit(False)

        QTimer.singleShot(5, done)

    def shutdown(self):
        self.closing = True
        self.busy = False


class NoStartup:
    @staticmethod
    def is_enabled():
        return False

    @staticmethod
    def set_enabled(enabled):
        raise AssertionError("Offscreen validation must not change startup settings")


def validate(args):
    args.output.parent.mkdir(parents=True, exist_ok=True)
    app = QApplication.instance() or QApplication([])
    if app.platformName() != "offscreen":
        raise RuntimeError("Validation refuses a desktop platform")
    app.setQuitOnLastWindowClosed(False)
    load_fonts()
    if args.tray_preview:
        from .tray_preview import render_tray_preview

        return render_tray_preview(args.output)
    if args.live_check:
        return live_check(app, args)
    if args.smoke:
        return smoke(app, args)
    return render(args)


def live_check(app, args):
    from dataclasses import asdict

    from .application import Controller

    with tempfile.TemporaryDirectory(prefix="live-check-", dir=args.output.parent) as temp:
        controller = Controller(
            app, Path(temp), show_trays=False, auto_poll=False, startup_service=NoStartup
        )
        controller.worker.refresh()
        deadline = time.monotonic() + 8
        while controller.worker.busy and time.monotonic() < deadline:
            app.processEvents()
            time.sleep(0.005)
        completed = not controller.worker.busy and all(
            state.current is not None for state in controller.states.values()
        )
        controller.panel.apply_theme(args.dark)
        controller.panel.set_devices(controller.visible_devices())
        save_widget(controller.panel, args.output)
        report = {
            "platform": "offscreen",
            "completed": completed,
            "real_hardware": True,
            "real_query_manager": True,
            "desktop_operations": False,
            "readings": [asdict(b.current) for b in controller.visible_devices()],
        }
        controller.shutdown()
    args.output.with_suffix(".json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return 0 if completed else 1


def smoke(app, args):
    from PySide6.QtGui import QFontDatabase

    assert {"Inter", "Manrope", "HarmonyOS Sans"}.issubset(QFontDatabase.families())
    from .application import Controller
    from .instance import Instance

    with tempfile.TemporaryDirectory(prefix="smoke-", dir=args.output.parent) as temp:
        controller = Controller(
            app,
            Path(temp),
            show_trays=False,
            auto_poll=False,
            worker_factory=FixtureWorker,
            startup_service=NoStartup,
        )
        assert controller.states["mouse"].data is None
        controller.panel.refresh_button.click()
        deadline = time.monotonic() + 2
        while controller.worker.busy and time.monotonic() < deadline:
            app.processEvents()
            time.sleep(0.005)
        assert (
            controller.states["mouse"].data.percent == 68
            and controller.tray.toolTip() == controller.states["mouse"].tooltip()
        )
        assert not controller.worker.busy and controller.panel.refresh_button.isEnabled()
        controller.panel.settings_button.click()
        app.processEvents()
        assert controller.dialog is not None
        faces = controller.dialog.boxes["tray_font"]
        original = controller.tray.icon().pixmap(16, 16).toImage()
        images = []
        for i in range(faces.count()):
            if faces.model().item(i).isEnabled():
                faces.setCurrentIndex(i)
                images.append(controller.tray.icon().pixmap(16, 16).toImage())
        assert len(images) >= 3 and all(a != b for i, a in enumerate(images) for b in images[:i])
        controller.dismiss()
        font_count = len(images)
        assert controller.tray.icon().pixmap(16, 16).toImage() == original
        for kinds in (("keyboard",), ("mouse", "keyboard"), ("mouse",)):
            controller.received(
                [
                    Observation(k, "ok", 68) if k in kinds else Observation(k, "absent")
                    for k in ("mouse", "keyboard")
                ]
            )
            assert tuple(s.kind for s in controller.panel.devices) == kinds
            assert bool(controller.second_tray) == (len(kinds) == 2)
            if controller.second_tray:
                assert (
                    controller.tray.icon().pixmap(16, 16).toImage()
                    != controller.second_tray.icon().pixmap(16, 16).toImage()
                )
        controller.show_settings()
        controller.dialog.boxes["interval"].setCurrentIndex(0)
        controller.dialog.boxes["tray_font"].setCurrentIndex(
            controller.dialog.boxes["tray_font"].findData("harmony")
        )
        controller.dialog.save()
        app.processEvents()
        assert controller.prefs.data["tray_font"] == "harmony"
        assert (
            controller.prefs.data["interval"] == 30
            and controller.timer.interval() == 30000
            and controller.dialog is None
        )
        assert json.loads((Path(temp) / "settings.json").read_text())["interval"] == 30
        controller.shutdown()
        assert controller.worker.closing and not controller.timer.isActive()
        seen = []
        guard = Instance(Path(temp), lambda: seen.append(True))
        second = Instance(Path(temp), lambda: None)
        try:
            assert guard.claim() and not second.claim()
            deadline = time.monotonic() + 1
            while not seen and time.monotonic() < deadline:
                app.processEvents()
                time.sleep(0.005)
            assert seen == [True]
        finally:
            guard.close()
        report = {
            "passed": True,
            "tray_fonts": font_count,
            "platform": QApplication.platformName(),
            "checks": [
                "refresh button to readings to panel/tray models",
                "busy disabled/re-enabled",
                "font preview/cancel/persist",
                "mouse/keyboard hotplug",
                "settings open/save/reload",
                "poll interval updated",
                "shutdown cleanup",
                "single instance and native event activation",
            ],
            "real_hardware": False,
            "desktop_operations": False,
            "startup_registration_changed": False,
        }
    args.output.write_text(json.dumps(report, indent=2), encoding="utf-8")
    return 0


def render(args):
    from .fonts import available_tray_font

    panel = Panel()
    panel.apply_font(available_tray_font("misans"))
    panel.apply_theme(args.dark)
    if args.input:
        raw = json.loads(args.input.read_text(encoding="utf-8"))
        states = {key: DeviceState() for key in ("mouse", "keyboard")}
        for item in raw["readings"]:
            states[item["device"]].accept(Observation(**item))
        panel.set_devices(
            [s for s in states.values() if s.current and s.current.status != "absent"],
            footer="演示数据",
        )
    else:
        board = fixture(args.state)
        panel.set_devices([] if board.current.status == "absent" else [board], footer="演示数据")
    if args.settings:
        panel.show_options(True)
        page = SettingsDialog(
            panel,
            {
                "interval": 60,
                "tray": "meter",
                "tray_font": "misans",
                "theme": "system",
                "startup": True,
            },
        )
        page.setGeometry(panel.rect().adjusted(panel.M, panel.M, -panel.M, -panel.M))
        page.show()
    widget = panel
    save_widget(widget, args.output)
    report = {
        "platform": QApplication.platformName(),
        "demo": True,
        "state": args.state,
        "size": [widget.width(), widget.height()],
        "values": [s.value for s in panel.devices],
        "captions": [s.caption for s in panel.devices],
        "panel_status": [s.panel_status for s in panel.devices],
        "performance": [s.performance for s in panel.devices],
        "font": QFontInfo(panel.font()).family(),
        "desktop_operations": False,
    }
    args.output.with_suffix(".json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    widget.hide()
    return 0
