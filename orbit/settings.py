import json
import os
import tempfile
from pathlib import Path

TRAY_FONTS = {
    "manrope": "Manrope",
    "misans": "MiSans",
    "inter": "Inter",
    "harmony": "HarmonyOS Sans",
}
DEFAULT_FONT = "manrope"

OPTIONS = (
    ("interval", "刷新间隔", (("30 秒", 30), ("1 分钟", 60), ("5 分钟", 300))),
    (
        "tray",
        "托盘显示",
        (
            ("数字与电量线", "meter"),
            ("电量环", "ring"),
            ("圆角方标", "badge"),
            ("简洁数字", "digits"),
            ("电量条", "battery"),
        ),
    ),
    (
        "tray_font",
        "显示字体",
        (
            ("Manrope", "manrope"),
            ("小米 MiSans", "misans"),
            ("Inter", "inter"),
            ("华为 HarmonyOS Sans", "harmony"),
        ),
    ),
    ("theme", "外观", (("浅色", "light"), ("深色", "dark"), ("跟随系统", "system"))),
)
VALID_VALUES = {key: tuple(value for _, value in choices) for key, _, choices in OPTIONS}
DEFAULTS = {
    "tray_font": DEFAULT_FONT,
    "theme": "system",
    "tray": "meter",
    "interval": 60,
    "startup": False,
}


class Preferences:
    def __init__(self, path: Path | None = None):
        self.path = (
            path
            or Path(os.environ.get("LOCALAPPDATA", Path.home())) / "PeripheralBattery/settings.json"
        )
        self.data = dict(DEFAULTS)
        try:
            if self.path.stat().st_size <= 4096:
                raw = json.loads(self.path.read_text(encoding="utf-8"))
                if not isinstance(raw, dict):
                    return
                for key in DEFAULTS:
                    if key in raw and self.valid(key, raw[key]):
                        self.data[key] = raw[key]
        except (OSError, ValueError, TypeError):
            pass

    @staticmethod
    def valid(key, value):
        if key == "startup":
            return type(value) is bool
        return (
            key in VALID_VALUES
            and type(value) is type(DEFAULTS[key])
            and value in VALID_VALUES[key]
        )

    def set(self, key, value):
        self.update({key: value})

    def update(self, changes):
        if any(key not in DEFAULTS or not self.valid(key, value) for key, value in changes.items()):
            raise ValueError("Invalid preference")
        replacement = {**self.data, **changes}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, name = tempfile.mkstemp(prefix=".orbit-", suffix=".tmp", dir=self.path.parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(replacement, f)
            os.replace(name, self.path)
            self.data = replacement
        finally:
            if os.path.exists(name):
                os.unlink(name)
