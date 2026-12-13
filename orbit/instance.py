"""Per-user single instance: file lock plus an auto-reset Windows event."""

import ctypes
import hashlib
import time
from ctypes import wintypes as W

from PySide6.QtCore import QLockFile, QObject, QWinEventNotifier
from shiboken6 import VoidPtr


class Instance(QObject):
    def __init__(self, directory, on_show):
        super().__init__()
        self.on_show = on_show
        self.handle = None
        self.name = (
            "Local\\PeripheralBattery-"
            + hashlib.sha256(str(directory.resolve()).lower().encode()).hexdigest()[:24]
        )
        self.lock = QLockFile(str(directory / "instance.lock"))
        self.lock.setStaleLockTime(0)
        self.notifier = None
        self.kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        for name, args, ret in [
            ("CreateEventW", [ctypes.c_void_p, W.BOOL, W.BOOL, W.LPCWSTR], W.HANDLE),
            ("OpenEventW", [W.DWORD, W.BOOL, W.LPCWSTR], W.HANDLE),
            ("SetEvent", [W.HANDLE], W.BOOL),
            ("CloseHandle", [W.HANDLE], W.BOOL),
        ]:
            fn = getattr(self.kernel, name)
            fn.argtypes = args
            fn.restype = ret

    def claim(self, show=True):
        if self.lock.tryLock(0):
            self.handle = self.kernel.CreateEventW(None, False, False, self.name)
            if not self.handle:
                self.lock.unlock()
                raise ctypes.WinError(ctypes.get_last_error())
            try:
                # PySide expects the native HANDLE as a pointer, not a Python int.
                self.notifier = QWinEventNotifier(VoidPtr(self.handle), self)
                self.notifier.activated.connect(self.on_show)
            except Exception:
                self.close()
                raise
            return True
        if not show:
            return False
        deadline = time.monotonic() + 1
        while time.monotonic() < deadline:
            handle = self.kernel.OpenEventW(0x0002, False, self.name)
            if handle:
                try:
                    if not self.kernel.SetEvent(handle):
                        raise ctypes.WinError(ctypes.get_last_error())
                finally:
                    self.kernel.CloseHandle(handle)
                return False
            time.sleep(0.02)
        raise RuntimeError("已有实例正在启动或没有响应，请稍后重试。")

    def close(self):
        if self.notifier is not None:
            self.notifier.setEnabled(False)
            self.notifier.deleteLater()
            self.notifier = None
        if self.handle:
            self.kernel.CloseHandle(self.handle)
            self.handle = None
        self.lock.unlock()
