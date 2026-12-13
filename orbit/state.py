"""Battery observations and independent last confirmed readings."""

import re
import time
from dataclasses import dataclass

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
        if self.charging is not None and (
            type(self.charging) is not bool or self.status != "ok" or self.percent is None
        ):
            raise ValueError("Invalid charging flag")
        if self.percent is not None and (
            type(self.percent) is not int or not 0 <= self.percent <= 100
        ):
            raise ValueError("Invalid battery percentage")
        if not all(
            isinstance(x, str) for x in (self.received_at, self.detail, self.model, self.identity)
        ):
            raise ValueError("Invalid metadata")


class DeviceState:
    def __init__(self):
        self.current: Observation | None = None
        self.data: Observation | None = None
        self.last_success = 0.0

    def accept(self, reading: Observation):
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
        self.current = reading
        if reading.status == "ok":
            self.data = reading
            self.last_success = time.monotonic()
        elif (
            reading.status == "absent" or time.monotonic() - self.last_success >= MAX_STALE_SECONDS
        ):
            self.data = None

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
    def connection_label(self):
        return {
            "wired": "有线连接",
            "usb": "USB 连接",
            "receiver": "无线接收器",
            "bluetooth": "蓝牙连接",
        }.get(self.connection, "")

    @property
    def stale(self):
        return self.current is None or self.current.status != "ok"

    @property
    def percent(self):
        return self.data.percent if self.data else None

    @property
    def value(self):
        return "—" if self.percent is None else f"{self.percent}%"

    @property
    def status(self):
        if self.current is None:
            return "等待读取"
        if self.stale:
            return {
                "absent": "设备未连接",
                "unsupported": "暂未回复" if self.data else "暂未提供电量",
                "error": "读取失败",
                "timeout": "暂未回复",
            }[self.current.status]
        if self.percent is None:
            return "电量未知"
        if self.current.charging:
            return "充电中"
        return "电量低" if self.percent <= 20 else "已连接"

    @property
    def timestamp(self):
        if not self.data or not self.data.received_at:
            return "尚无读数" if self.percent is None else ""
        return ("上次读数  " if self.stale else "更新于  ") + self.data.received_at

    @property
    def caption(self):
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
        kind = "键盘" if self.kind == "keyboard" else "鼠标"
        parts = [f"{self.model}  {self.value}", f"{kind} · {self.status}"]
        if self.connection_label:
            parts[1] = f"{kind} · {self.connection_label} · {self.status}"
        if self.kind == "keyboard" and is_evo80(self.model) and self.percent is None:
            parts.append("按住 Fn + D 查看 Esc 灯")
        if self.percent is not None and self.timestamp:
            parts.append(self.timestamp)
        if self.data and self.data.detail in ("Windows", "HID Battery Strength"):
            parts.append("来源 · " + self.data.detail)
        return "\n".join(parts)


def fixture(name="wireless"):
    state = DeviceState()
    percent = {"low": 16, "critical": 8, "zero": 0, "unknown": None, "full": 100}.get(name, 68)
    state.accept(Observation("mouse", "ok", percent, "13:08:05", model="ATK A9 Air"))
    if name in ("stale", "absent", "error"):
        state.accept(
            Observation("mouse", "timeout" if name == "stale" else name, model="ATK A9 Air")
        )
    return state
