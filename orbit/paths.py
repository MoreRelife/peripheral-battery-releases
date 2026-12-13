import os
import sys
from pathlib import Path

ROOT = (
    Path(sys.executable).resolve().parent
    if getattr(sys, "frozen", False)
    else Path(__file__).resolve().parents[1]
)


def data_path(override=None):
    path = (
        Path(override)
        if override
        else Path(os.environ.get("LOCALAPPDATA", Path.home())) / "PeripheralBattery"
    )
    path.mkdir(parents=True, exist_ok=True)
    return path


def command(*args):
    if getattr(sys, "frozen", False):
        return [sys.executable, *map(str, args)]
    exe = sys.executable
    if exe.lower().endswith("pythonw.exe"):
        exe = str(Path(exe).with_name("python.exe"))
    return [exe, str(ROOT / "app.py"), *map(str, args)]
