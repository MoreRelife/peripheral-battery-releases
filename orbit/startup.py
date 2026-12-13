import os
import subprocess

from .paths import command

VALUE = "PeripheralBattery"


def is_enabled():
    if os.name != "nt":
        return False
    import winreg

    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run"
        ) as key:
            return bool(winreg.QueryValueEx(key, VALUE)[0])
    except OSError:
        return False


def set_enabled(enabled):
    if os.name != "nt":
        raise OSError("Windows only")
    import winreg

    with winreg.CreateKey(
        winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run"
    ) as key:
        if enabled:
            args = command("--background")
            if args[0].lower().endswith("python.exe"):
                args[0] = args[0][:-10] + "pythonw.exe"
            winreg.SetValueEx(key, VALUE, 0, winreg.REG_SZ, subprocess.list2cmdline(args))
        else:
            try:
                winreg.DeleteValue(key, VALUE)
            except FileNotFoundError:
                pass
