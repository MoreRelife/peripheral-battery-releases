"""Package only the validated standalone build. No network or repository writes."""

import hashlib
import tempfile
import zipfile
from pathlib import Path

from build import ASSETS, ROOT
from orbit.version import VERSION

NAME = "外设电量"
ARCHIVE = "PeripheralBattery-windows-x64.zip"
BUILD = ROOT.parent / "outputs" / VERSION / NAME
DEST = ROOT.parent / "outputs" / f"peripheral-battery-v{VERSION}"


def payload(folder):
    required = {
        f"{NAME}.exe", "THIRD_PARTY.txt", "_internal/base_library.zip",
        "_internal/Qt6Core.dll", "_internal/Qt6Gui.dll", "_internal/Qt6Widgets.dll",
        "_internal/PySide6/plugins/platforms/qwindows.dll",
        *(f"assets/{name}" for name in ASSETS),
        *(p.relative_to(ROOT).as_posix() for p in (ROOT / "licenses").rglob("*.txt")),
    }
    files = {}
    for path in folder.rglob("*"):
        if path.is_symlink() or path.is_junction():
            raise ValueError(f"Unexpected link: {path}")
        if path.is_dir():
            continue
        key = path.relative_to(folder).as_posix()
        runtime = key.startswith("_internal/") and path.suffix in (".dll", ".pyd")
        if key not in required and not runtime:
            raise ValueError(f"Unexpected package file: {key}")
        if key.startswith(("assets/", "licenses/")) or key == "THIRD_PARTY.txt":
            if (ROOT / key).read_bytes() != path.read_bytes():
                raise ValueError(f"Rebuild required: {key}")
        files[key] = path
    missing = required - files.keys()
    if missing:
        raise ValueError(f"Missing package files: {sorted(missing)}")
    return files


def main():
    files = payload(BUILD)
    guide = (ROOT / "使用说明.txt").read_text(encoding="utf-8").format(version=VERSION)
    DEST.mkdir(parents=True, exist_ok=True)
    target = DEST / ARCHIVE
    with tempfile.TemporaryDirectory(dir=DEST) as staging:
        tmp = Path(staging) / ARCHIVE
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
            for name, path in sorted(files.items()):
                z.write(path, f"{NAME}/{name}")
            z.writestr(f"{NAME}/使用说明.txt", guide.replace("\n", "\r\n").encode("utf-8-sig"))
        with zipfile.ZipFile(tmp) as z:
            if z.testzip() is not None:
                raise ValueError("ZIP verification failed")
        digest = hashlib.sha256(tmp.read_bytes()).hexdigest()
        tmp.replace(target)
    target.with_suffix(".zip.sha256").write_text(f"{digest}  {ARCHIVE}\n", encoding="ascii")
    print(target, digest)


if __name__ == "__main__":
    main()
