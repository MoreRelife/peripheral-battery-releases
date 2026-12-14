"""Build the Windows tray application without touching the running copy."""

import os
import shutil
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
WORK = ROOT.parent / "work"
RUNTIME = Path(os.environ.get("PERIPHERAL_BATTERY_RUNTIME", WORK / "build-tools"))
ASSETS = ("application.ico", "Inter.ttf", "Manrope.ttf", "HarmonyOS_Sans_Medium.ttf")


def write_icon(path):
    """Render a native frame for each small-icon grid and the large Explorer view."""
    from PySide6.QtCore import QBuffer, QIODevice, QPointF, QRectF, Qt
    from PySide6.QtGui import (
        QColor,
        QGuiApplication,
        QImage,
        QLinearGradient,
        QPainter,
        QPainterPath,
        QPen,
    )

    _app = QGuiApplication.instance() or QGuiApplication([])
    sizes = (16, 20, 24, 32, 40, 48, 64, 96, 128, 256)
    header = bytearray(struct.pack("<HHH", 0, 1, len(sizes)))
    data = bytearray()
    for size in sizes:
        im = QImage(size, size, QImage.Format_ARGB32_Premultiplied)
        im.fill(Qt.transparent)
        with QPainter(im) as p:
            p.setRenderHint(QPainter.Antialiasing)
            p.scale(size / 64, size / 64)
            bg = QLinearGradient(8, 0, 44, 64)
            bg.setColorAt(0, QColor("#35414B"))
            bg.setColorAt(1, QColor("#13181F"))
            p.setPen(Qt.NoPen)
            p.setBrush(bg)
            p.drawRoundedRect(QRectF(1, 1, 62, 62), 15, 15)
            arc = QRectF(11, 11, 42, 42)
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(QColor("#4C5963"), 5))
            p.drawEllipse(arc)
            mint = QLinearGradient(0, 10, 0, 52)
            mint.setColorAt(0, QColor("#86FEC4"))
            mint.setColorAt(1, QColor("#19CD8E"))
            p.setPen(QPen(mint, 5, Qt.SolidLine, Qt.RoundCap))
            p.drawArc(arc, 90 * 16, -270 * 16)
            bolt = QPainterPath(QPointF(35, 18))
            for x, y in ((22, 34), (31, 34), (28, 46), (42, 29), (33, 29)):
                bolt.lineTo(x, y)
            bolt.closeSubpath()
            p.fillPath(bolt, QColor("#FFFFFF"))
        buf = QBuffer()
        buf.open(QIODevice.WriteOnly)
        if not im.save(buf, "PNG"):
            raise RuntimeError("Application icon rendering failed")
        frame = bytes(buf.data())
        offset = 6 + 16 * len(sizes) + len(data)
        header.extend(
            struct.pack("<BBBBHHII", size % 256, size % 256, 0, 0, 1, 32, len(frame), offset)
        )
        data.extend(frame)
    path.write_bytes(header + data)


def trim_runtime(internal):
    """Raster widgets use ICO and PNG only. Keep Windows, offscreen and native styles."""
    # This app ships its own Chinese strings and never loads a QTranslator.
    for catalog in (internal / "PySide6" / "translations").glob("*.qm"):
        catalog.unlink()
    plugins = internal / "PySide6" / "plugins"
    for group, keep in {
        "platforms": {"qwindows.dll", "qoffscreen.dll"},
        "imageformats": {"qico.dll"},
        "iconengines": set(),
        "generic": set(),
    }.items():
        for dll in (plugins / group).glob("*.dll"):
            if dll.name not in keep:
                dll.unlink()
        if (plugins / group).is_dir() and not any((plugins / group).iterdir()):
            (plugins / group).rmdir()
    # Software OpenGL, TUIO and SVG are unused. Qt needs System32 ICU,
    # not the build host's variant with versioned exports.
    for pattern in (
        "PySide6/opengl32sw.dll",
        "Qt6Network.dll",
        "Qt6Svg.dll",
        "icuuc.dll",
        "icudt*.dll",
    ):
        for dll in internal.glob(pattern):
            dll.unlink()


def windows_version(name, version):
    from PyInstaller.utils.win32 import versioninfo as vi

    numeric = (*map(int, version.partition("+")[0].split(".")), 0)
    fields = {
        "FileDescription": "外设电量",
        "FileVersion": version,
        "OriginalFilename": name + ".exe",
        "ProductName": "外设电量",
        "ProductVersion": version,
    }
    strings = vi.StringTable("080404B0", [vi.StringStruct(k, v) for k, v in fields.items()])
    info = vi.VSVersionInfo(
        vi.FixedFileInfo(filevers=numeric, prodvers=numeric),
        [vi.StringFileInfo([strings]), vi.VarFileInfo([vi.VarStruct("Translation", [2052, 1200])])],
    )
    target = WORK / (name + "-version.txt")
    target.write_text(str(info), encoding="utf-8")
    return target


def main():
    sys.path[:0] = [str(WORK / "build-tools"), str(RUNTIME)]
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    os.environ.setdefault("PYINSTALLER_CONFIG_DIR", str(WORK / "cache"))
    from PyInstaller.__main__ import run

    from orbit.version import VERSION

    diagnostic = "--diagnostic" in sys.argv
    name = "BatteryDiagnostic" if diagnostic else "外设电量"
    dist = (WORK / "diagnostic" if diagnostic else ROOT.parent / "outputs" / VERSION).resolve()
    if not dist.is_relative_to(ROOT.parent.resolve()) or (dist / name).resolve() == ROOT:
        raise RuntimeError("Unexpected build destination")
    icon = ROOT / "assets" / "application.ico"
    write_icon(icon)
    run(
        [
            "--name",
            name,
            "--console" if diagnostic else "--windowed",
            "--onedir",
            "--noupx",
            "--noconfirm",
            "--distpath",
            str(dist),
            "--workpath",
            str(WORK / "pyinstaller"),
            "--specpath",
            str(WORK),
            "--paths",
            str(RUNTIME),
            "--paths",
            str(ROOT),
            "--hidden-import",
            "hid",
            "--icon",
            str(icon),
            "--version-file",
            str(windows_version(name, VERSION)),
            "--exclude-module",
            "PySide6.QtQuick",
            "--exclude-module",
            "PySide6.QtQml",
            "--exclude-module",
            "PySide6.QtNetwork",
            str(ROOT / "app.py"),
        ]
    )
    package = dist / name
    trim_runtime(package / "_internal")
    (package / "assets").mkdir(exist_ok=True)
    for asset in ASSETS:
        shutil.copy2(ROOT / "assets" / asset, package / "assets" / asset)
    shutil.copytree(ROOT / "licenses", package / "licenses", dirs_exist_ok=True)
    shutil.copy2(ROOT / "THIRD_PARTY.txt", package)


if __name__ == "__main__":
    main()
