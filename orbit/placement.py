"""Place the tray panel in the work area of a single monitor."""

from math import ceil

from PySide6.QtCore import QPoint, QRect
from PySide6.QtGui import QGuiApplication


def _windows_bounds(origin):
    """Query live physical bounds, including taskbars not reserved in rcWork."""
    import ctypes as C
    from ctypes import wintypes as W

    class MonitorInfo(C.Structure):
        _fields_ = [
            ("size", W.DWORD), ("monitor", W.RECT), ("work", W.RECT), ("flags", W.DWORD),
        ]

    def rect(r):
        return QRect(r.left, r.top, r.right - r.left, r.bottom - r.top)

    user = C.WinDLL("user32")
    user.MonitorFromPoint.argtypes = [W.POINT, W.DWORD]
    user.MonitorFromPoint.restype = W.HMONITOR
    user.GetMonitorInfoW.argtypes = [W.HMONITOR, C.POINTER(MonitorInfo)]
    user.FindWindowExW.argtypes = [W.HWND, W.HWND, W.LPCWSTR, W.LPCWSTR]
    user.FindWindowExW.restype = W.HWND
    user.IsWindowVisible.argtypes = [W.HWND]
    user.GetWindowRect.argtypes = [W.HWND, C.POINTER(W.RECT)]

    # On Windows Qt retains native screen origins, even with mixed scaling.
    monitor = user.MonitorFromPoint(W.POINT(origin.x(), origin.y()), 0)
    info = MonitorInfo(C.sizeof(MonitorInfo))
    if not monitor or not user.GetMonitorInfoW(monitor, C.byref(info)):
        return None

    bars = []
    for name in ("Shell_TrayWnd", "Shell_SecondaryTrayWnd"):
        hwnd = None
        while hwnd := user.FindWindowExW(None, hwnd, name, None):
            bounds = W.RECT()
            if user.IsWindowVisible(hwnd) and user.GetWindowRect(hwnd, C.byref(bounds)):
                bars.append(rect(bounds))
    return rect(info.monitor), rect(info.work), bars


def _work_area(screen, monitor, work, bars):
    # Compare rectangles in physical pixels first. Convert only the edge
    # offsets, never global positions on displays with different DPI.
    work = QRect(work)
    for bar in bars:
        edge = monitor.intersected(bar)
        if edge.isEmpty():
            continue
        if edge.width() == monitor.width() and edge.height() < monitor.height():
            if edge.bottom() == monitor.bottom():
                work.setBottom(min(work.bottom(), edge.top() - 1))
            elif edge.top() == monitor.top():
                work.setTop(max(work.top(), edge.bottom() + 1))
        elif edge.height() == monitor.height() and edge.width() < monitor.width():
            if edge.right() == monitor.right():
                work.setRight(min(work.right(), edge.left() - 1))
            elif edge.left() == monitor.left():
                work.setLeft(max(work.left(), edge.right() + 1))

    scale = screen.devicePixelRatio()
    bounds = screen.geometry().adjusted(
        ceil((work.left() - monitor.left()) / scale),
        ceil((work.top() - monitor.top()) / scale),
        -ceil((monitor.right() - work.right()) / scale),
        -ceil((monitor.bottom() - work.bottom()) / scale),
    )
    return bounds.intersected(screen.availableGeometry())


def panel_position(screen, anchor, size):
    area = screen.availableGeometry()
    if QGuiApplication.platformName() == "windows":
        native = _windows_bounds(screen.geometry().topLeft())
        if native:
            safe = _work_area(screen, *native)
            if not safe.isEmpty():
                area = safe

    # Leave 8 logical pixels outside the shadow, reducing only the margin
    # when the display is too small for the normal padding.
    dx = max(0, area.width() - size.width())
    dy = max(0, area.height() - size.height())
    mx, my = min(8, dx // 2), min(8, dy // 2)
    x = anchor.x() - (size.width() - 1) // 2 - area.left()
    return QPoint(area.left() + max(mx, min(x, dx - mx)), area.top() + dy - my)
