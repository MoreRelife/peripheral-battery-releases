"""Validate source or a standalone build without starting a normal instance."""

import json
import os
import subprocess
import sys
from pathlib import Path

from orbit.version import VERSION

ROOT = Path(__file__).resolve().parent
OUT = ROOT.parent / "work" / "app-validation" / VERSION
STATES = {
    "wireless": "68%",
    "full": "100%",
    "low": "16%",
    "critical": "8%",
    "zero": "0%",
    "stale": "68%",
    "error": "68%",
    "unknown": "—",
    "absent": None,
}


def main():
    packaged = len(sys.argv) > 1
    folder = OUT / ("packaged" if packaged else "source")
    folder.mkdir(parents=True, exist_ok=True)
    entry = (
        [str(Path(sys.argv[1]).resolve())] if packaged else [sys.executable, str(ROOT / "app.py")]
    )
    env = os.environ.copy()
    if packaged:
        for key in (
            "PERIPHERAL_BATTERY_RUNTIME",
            "PYTHONPATH",
            "QT_PLUGIN_PATH",
            "QT_QPA_PLATFORM",
        ):
            env.pop(key, None)
    results = []

    def run(name, *args, values=None, captions=None, performance=None):
        target = folder / name
        subprocess.run(
            [*entry, *args, "--output", str(target)],
            cwd=folder,
            env=env,
            timeout=30,
            check=True,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        if not target.is_file() or not target.stat().st_size:
            raise RuntimeError(f"Missing output: {target}")
        if "--render" in args or "--smoke" in args:
            data = json.loads(target.with_suffix(".json").read_text(encoding="utf-8"))
            assert data["platform"] == "offscreen"
            if "--smoke" in args:
                assert data["passed"] and not data["real_hardware"]
            if values is not None:
                assert data["values"] == values, (name, data)
            if captions is not None:
                assert data["captions"] == captions, (name, data)
            if performance is not None:
                assert data["performance"] == performance, (name, data)
        results.append(name)

    pair = folder / "fixture.json"
    readings = [
        {
            "device": "mouse",
            "model": "ATK A9 Air",
            "status": "ok",
            "percent": 68,
            "received_at": "13:08:05",
        },
        {"device": "keyboard", "model": "EVO80", "status": "unsupported"},
    ]
    pair.write_text(json.dumps({"readings": readings}), encoding="utf-8")
    performance = folder / "performance-fixture.json"
    wireless = [
        dict(readings[0], connection="receiver", dpi=1600, polling_hz=2000, polling_source="device"),
        dict(readings[1], connection="receiver", polling_hz=1000, polling_source="spec"),
    ]
    performance.write_text(json.dumps({"readings": wireless}), encoding="utf-8")
    cable = folder / "wired-fixture.json"
    wired = [
        dict(wireless[0], connection="wired", charging=True, polling_hz=8000),
        dict(wireless[1], connection="wired"),
    ]
    cable.write_text(json.dumps({"readings": wired}), encoding="utf-8")
    bluetooth = folder / "bluetooth-fixture.json"
    bt_pair = [
        dict(readings[0], model="Bluetooth Mouse", connection="bluetooth", detail="Windows"),
        dict(wireless[1], model="EVO80 BT2", connection="bluetooth", polling_hz=125),
    ]
    bluetooth.write_text(json.dumps({"readings": bt_pair}), encoding="utf-8")
    for suffix, flags in (("", []), ("-dark", ["--dark"])):
        for state, value in STATES.items():
            run(
                f"{state}{suffix}.png",
                "--render",
                "--state",
                state,
                *flags,
                values=[] if value is None else [value],
            )
        run(f"pair{suffix}.png", "--render", "--input", str(pair), *flags, values=["68%", "—"])
        run(
            f"performance{suffix}.png", "--render", "--input", str(performance), *flags,
            values=["68%", "—"], performance=["1600 DPI  ·  回报率 2K", "标称回报率 1K"],
        )
        run(
            f"wired{suffix}.png",
            "--render",
            "--input",
            str(cable),
            *flags,
            values=["68%", "—"],
            captions=["有线连接 · 充电中", "有线连接 · 未上报电量"],
            performance=["1600 DPI  ·  回报率 8K", "标称回报率 1K"],
        )
        run(
            f"bluetooth{suffix}.png",
            "--render",
            "--input",
            str(bluetooth),
            *flags,
            values=["68%", "—"],
            captions=["蓝牙连接 · 13:08:05", "蓝牙连接 · 未上报电量"],
            performance=["", "标称回报率 125 Hz"],
        )
        run(f"settings{suffix}.png", "--render", "--settings", "--input", str(pair), *flags)
    run("smoke.json", "--smoke")
    run("tray.png", "--tray-preview")
    report = {"packaged": packaged, "passed": len(results), "cases": results}
    (folder / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"{folder}: {len(results)} passed")


if __name__ == "__main__":
    main()
