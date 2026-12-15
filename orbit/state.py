"""Battery observations and independent last confirmed readings."""

import re
import time
from dataclasses import dataclass

from .profiles import A7X_ULTRA

# Never keep a sleeping device's last good reading indefinitely.
MAX_STALE_SECONDS = 15 * 60


def is_evo80(model):
    return bool(
        re.fullmatch(
            r"EV[O0]80(?:[ _-]*(?:BT|BLE|BLUETOOTH)[ _-]*[123]?)?", model.strip(), re.IGNORECASE
        )
    )


@dataclass(frozen=True)
class Observation:
    device: str
    status: str
    percent: int | None = None
    received_at: str = ""
    detail: str = ""
    model: str = ""
    identity: str = ""
    connection: str = ""
    charging: bool | None = None
    dpi: int | None = None
    dpi_y: int | None = None
    polling_hz: int | None = None
    polling_source: str = ""
    usb_powered: bool = False  # Explicitly battery-free, not inferred from a USB connection.

    def __post_init__(self):
        if self.device not in ("mouse", "keyboard") or self.status not in (
            "ok",
            "timeout",
            "absent",
            "unsupported",
            "error",
        ):
            raise ValueError("Invalid device or status")
        if self.connection not in ("", "wired", "usb", "receiver", "bluetooth"):
            raise ValueError("Invalid connection type")
        if type(self.usb_powered) is not bool or (
            self.usb_powered and (
                self.connection != "wired" or self.percent is not None or self.charging is not None
            )
        ):
            raise ValueError("Invalid USB power state")
        if self.charging is not None and (
            type(self.charging) is not bool or self.status != "ok" or self.percent is None
        ):
            raise ValueError("Invalid charging flag")
        if self.percent is not None and (
            type(self.percent) is not int or not 0 <= self.percent <= 100
        ):
            raise ValueError("Invalid battery percentage")
        for value in (self.dpi, self.dpi_y):
            if value is not None and (
                self.device != "mouse" or type(value) is not int or not 1 <= value <= 100000
            ):
                raise ValueError("Invalid DPI")
        if self.dpi_y is not None and self.dpi is None:
            raise ValueError("Missing horizontal DPI")
        if self.polling_hz is None:
            if self.polling_source != "":
                raise ValueError("Missing polling rate")
        elif (
            type(self.polling_hz) is not int or not 1 <= self.polling_hz <= 16000
            or self.polling_source not in ("device", "spec")
        ):
            raise ValueError("Invalid polling rate")
        if not all(
            isinstance(x, str) for x in (self.received_at, self.detail, self.model, self.identity)
        ):
            raise ValueError("Invalid metadata")


class DeviceState:
    def __init__(self):
        self.current: Observation | None = None
        self.data: Observation | None = None
        self.last_success = 0.0
        self._settings: Observation | None = None
        self._settings_time = 0.0

    def accept(self, reading: Observation):
        now = time.monotonic()
        if self.current and (
            reading.device,
            reading.identity,
            reading.model,
            reading.connection,
        ) != (
            self.current.device,
            self.current.identity,
            self.current.model,
            self.current.connection,
        ):
            self.data = None
            self._settings = None
        self.current = reading
        # A charge-only success must never refresh the age of old DPI/rate.
        if reading.status == "absent" or now - self._settings_time >= MAX_STALE_SECONDS:
            self._settings = None
        if (self.is_a7x_receiver and reading.dpi is not None
                and reading.polling_hz is not None and reading.polling_source == "device"):
            self._settings = reading
            self._settings_time = now
        if reading.status == "ok":
            self.data = reading
            self.last_success = now
        elif (
            reading.status == "absent" or now - self.last_success >= MAX_STALE_SECONDS
        ):
            self.data = None

    @property
    def is_a7x_receiver(self):
        return bool(self.current and self.current.status != "absent" and self.kind == "mouse"
                    and self.model == A7X_ULTRA and self.connection == "receiver")

    @property
    def needs_settings(self):
        return self.is_a7x_receiver and self._settings is not self.current

    @property
    def cached_settings(self):
        return (self.needs_settings and self._settings is not None
                and time.monotonic() - self._settings_time < MAX_STALE_SECONDS)

    @property
    def kind(self):
        return self.current.device if self.current else "mouse"

    @property
    def model(self):
        if self.current and self.current.model:
            return self.current.model
        return "鼠标" if self.kind == "mouse" else "键盘"

    @property
    def connection(self):
        return self.current.connection if self.current else ""

    @property
    def usb_powered(self):
        return bool(self.current and self.current.usb_powered)

    @property
    def connection_label(self):
        if self.connection == "receiver" and self.model == A7X_ULTRA:
            return "2.4G 无线接收器"
        return {
            "wired": "有线连接",
            "usb": "USB 连接",
            "receiver": "无线接收器",
            "bluetooth": "蓝牙连接",
        }.get(self.connection, "")

    @property
    def transport_tag(self):
        if self.connection == "receiver":
            if is_evo80(self.model) or self.model in ("ATK A9 Air", A7X_ULTRA):
                return "2.4G"
            return "接收器"
        return {"wired": "有线", "usb": "USB", "bluetooth": "蓝牙"}.get(self.connection, "")

    @property
    def panel_status(self):
        if self.checking_connection:
            return "正在重新检测有线键盘…"
        if self.usb_powered:
            return f"{self.status}  ·  USB 供电"
        if self.cached_settings:
            return "电量和参数均为上次读数" if self.stale and self.data else f"{self.status}  ·  参数为上次读数"
        if self.needs_settings and not self.stale:
            return f"{self.status}  ·  参数暂未读取"
        if self.is_a7x_receiver and self.stale and self.data:
            return "上次电量  " + self.data.received_at
        if self.stale and self.data:
            return self.caption
        if self.current and self.current.status == "unsupported":
            if self.kind == "keyboard" and is_evo80(self.model):
                return "按住 Fn + D 查看 Esc 灯"
            return "未上报电量"
        if self.current and self.current.received_at:
            return f"{self.status}  ·  {self.current.received_at}"
        return self.status

    @property
    def stale(self):
        return self.current is None or self.current.status != "ok"

    @property
    def percent(self):
        return self.data.percent if self.data else None

    @property
    def value(self):
        if self.usb_powered:
            return self.status
        return "—" if self.percent is None else f"{self.percent}%"

    @property
    def checking_connection(self):
        return bool(self.current and self.current.detail == "checking-connection")

    @property
    def status(self):
        if self.current is None:
            return "等待读取"
        if self.checking_connection:
            return "确认中"
        if self.stale:
            return {
                "absent": "设备未连接",
                "unsupported": "暂未回复" if self.data else "暂未提供电量",
                "error": "读取失败",
                "timeout": "暂未回复",
            }[self.current.status]
        if self.usb_powered:
            return "已连接"
        if self.percent is None:
            return "电量未知"
        if self.current.charging:
            return "充电中"
        return "电量低" if self.percent <= 20 else "已连接"

    @property
    def timestamp(self):
        if self.usb_powered:
            return ""
        if not self.data or not self.data.received_at:
            return "尚无读数" if self.percent is None else ""
        return ("上次读数  " if self.stale else "更新于  ") + self.data.received_at

    @property
    def caption(self):
        if self.usb_powered:
            return f"{self.connection_label} · USB 供电" if not self.stale else self.status
        if self.stale and self.percent is not None:
            return self.timestamp or "上次读数"
        if self.current and self.current.connection in ("wired", "usb", "bluetooth"):
            if self.current.status == "unsupported":
                extra = "未上报电量"
            elif self.status == "已连接":
                extra = self.current.received_at
            else:
                extra = self.status
            return " · ".join(filter(None, (self.connection_label, extra)))
        if (
            self.current is not None
            and self.current.status == "unsupported"
            and not self.data
            and self.kind == "keyboard"
            and is_evo80(self.model)
        ):
            return "按住 Fn + D 查看 Esc 灯"
        if self.percent is None or not self.data.received_at:
            return self.status
        return f"{self.status}  ·  {self.data.received_at}"

    def tooltip(self):
        if self.checking_connection:
            return f"{self.model}\n{self.panel_status}"
        kind = "键盘" if self.kind == "keyboard" else "鼠标"
        if self.usb_powered:
            label = f"{self.model}\n{kind} · {self.connection_label} · USB 供电 · {self.status}"
            return label + ("\n" + self.performance if self.performance else "")
        parts = [f"{self.model}  {self.value}", f"{kind} · {self.status}"]
        if self.connection_label:
            parts[1] = f"{kind} · {self.connection_label} · {self.status}"
        performance = self.performance
        if performance:
            parts.append(("上次参数  " if self.cached_settings else "") + performance)
        elif self.needs_settings and not self.stale:
            parts.append("参数暂未读取")
        if self.kind == "keyboard" and is_evo80(self.model) and self.percent is None:
            parts.append("按住 Fn + D 查看 Esc 灯")
        if self.percent is not None and self.timestamp:
            if self.is_a7x_receiver and self.stale:
                parts.append("上次电量  " + self.data.received_at)
            else:
                parts.append(("电量" if self.is_a7x_receiver else "") + self.timestamp)
        if self.data and self.data.detail in ("Windows", "HID Battery Strength", "HID Relative State of Charge"):
            parts.append("来源 · " + self.data.detail)
        return "\n".join(parts)

    @property
    def performance(self):
        # Reuse only the last successful reading of the same device/transport.
        item = self.current
        if self.usb_powered and self.stale:
            return ""
        if self.is_a7x_receiver:
            if self.needs_settings and not self.cached_settings:
                return ""
            item = self._settings
        elif item and item.status in ("timeout", "error") and self.data:
            item = self.data
        if not item or item.status == "absent":
            return ""
        fields = []
        if item.dpi is not None:
            axes = str(item.dpi)
            if item.dpi_y is not None and item.dpi_y != item.dpi:
                axes += f"×{item.dpi_y}"
            fields.append(f"{axes} DPI")
        hz = item.polling_hz
        if hz is not None:
            rate = f"{hz // 1000}K" if hz % 1000 == 0 else f"{hz} Hz"
            label = "标称回报率" if item.polling_source == "spec" else "回报率"
            fields.append(f"{label} {rate}")
        return "  ·  ".join(fields)


def fixture(name="wireless"):
    state = DeviceState()
    percent = {"low": 16, "critical": 8, "zero": 0, "unknown": None, "full": 100}.get(name, 68)
    state.accept(Observation("mouse", "ok", percent, "13:08:05", model="ATK A9 Air"))
    if name in ("stale", "absent", "error"):
        state.accept(
            Observation("mouse", "timeout" if name == "stale" else name, model="ATK A9 Air")
        )
    return state
