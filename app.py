from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from dataclasses import asdict
from pathlib import Path

if not getattr(sys, "frozen", False) and os.environ.get("PERIPHERAL_BATTERY_RUNTIME"):
    sys.path.insert(0, os.environ["PERIPHERAL_BATTERY_RUNTIME"])


def write_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".tmp")
    temp.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(temp, path)


def main():
    parser = argparse.ArgumentParser(description="外设电量")
    parser.add_argument("--probe", action="store_true")
    parser.add_argument("--probe-device", choices=["mouse", "keyboard", "all"])
    parser.add_argument("--render", action="store_true")
    parser.add_argument("--smoke", action="store_true")
    parser.add_argument("--settings", action="store_true")
    parser.add_argument("--live-check", action="store_true")
    parser.add_argument("--tray-preview", action="store_true")
    parser.add_argument(
        "--state",
        choices=[
            "wireless",
            "full",
            "critical",
            "error",
            "low",
            "zero",
            "unknown",
            "stale",
            "absent",
        ],
        default="wireless",
    )
    parser.add_argument("--input", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--data-dir", type=Path)
    parser.add_argument("--background", action="store_true")
    parser.add_argument("--dark", action="store_true")
    args = parser.parse_args()
    if args.probe_device or args.probe:
        from orbit.providers import scan_devices

        readings = scan_devices()
        if args.probe_device in ("mouse", "keyboard"):
            result = asdict(next(i for i in readings if i.device == args.probe_device))
        else:
            result = {"readings": [asdict(i) for i in readings], "desktop_operations": False}
        if args.output:
            write_json(args.output, result)
        elif sys.stdout:
            print(json.dumps(result, ensure_ascii=False))
        return 0
    if args.render or args.smoke or args.live_check or args.tray_preview:
        if not args.output:
            parser.error("offscreen validation requires --output")
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        os.environ["QT_QUICK_BACKEND"] = "software"
        from orbit.validation import validate

        return validate(args)
    from logging.handlers import RotatingFileHandler

    from orbit.paths import data_path

    directory = data_path(args.data_dir)
    handler = RotatingFileHandler(
        directory / "application.log", maxBytes=256000, backupCount=2, encoding="utf-8"
    )
    logging.basicConfig(
        level=logging.INFO,
        handlers=[handler],
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    from orbit.application import run

    try:
        return run(directory, args.background)
    except Exception:
        logging.getLogger(__name__).exception("Application could not start")
        from PySide6.QtWidgets import QApplication, QMessageBox

        _app = QApplication.instance() or QApplication(sys.argv)
        QMessageBox.critical(
            None, "外设电量", "启动失败，请查看用户目录 PeripheralBattery 下的 application.log。"
        )
        return 1


if __name__ == "__main__":
    try:
        exit_code = main()
    except Exception:
        if any(
            flag in sys.argv
            for flag in (
                "--render",
                "--smoke",
                "--probe",
                "--probe-device",
                "--live-check",
                "--tray-preview",
            )
        ):
            import traceback

            if "--output" in sys.argv:
                target = Path(sys.argv[sys.argv.index("--output") + 1])
                target.parent.mkdir(parents=True, exist_ok=True)
                target.with_suffix(".error.txt").write_text(
                    traceback.format_exc(), encoding="utf-8"
                )
            exit_code = 1
        else:
            raise
    raise SystemExit(exit_code)
