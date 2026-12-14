# 从源码构建外设电量

`main` 分支的 `2.10.1+a7x.rs7.10` 目前仅提供源码。要运行这一版，请先在 Windows x64 上安装 Python 3.12 x64，下载并完整解压源码。在包含 `app.py` 的源码目录打开独立 PowerShell 窗口。构建依赖、验证结果和发行包写入源码目录上一级的 `work` 与 `outputs` 目录，重新构建会替换同版本的输出。请将正在运行的程序保存在独立目录。

```powershell
$ErrorActionPreference = 'Stop'
python -m pip install --target ..\work\build-tools -r requirements.txt -r requirements-build.txt
$env:PYTHONUTF8 = '1'
$env:PYTHONDONTWRITEBYTECODE = '1'
$env:PYTHONPATH = (Resolve-Path '..\work\build-tools').Path
$env:PERIPHERAL_BATTERY_RUNTIME = $env:PYTHONPATH
$env:QT_QPA_PLATFORM = 'offscreen'
python -m unittest discover -s tests -q
python validate_release.py
python build.py
$version = python -c "from orbit.version import VERSION; print(VERSION)"
python validate_release.py "..\outputs\$version\外设电量\外设电量.exe"
python package_release.py
```

请逐步执行，某一步报错时先解决再继续。验证脚本使用模拟数据生成面板、设置和托盘截图。运行单元测试和离屏验证无需连接键鼠。打包成功后，免安装 ZIP 和 SHA-256 位于 `..\outputs\peripheral-battery-v<版本号>\`，版本号取自 [orbit/version.py](orbit/version.py)。

在 PowerShell 中执行以下命令打开输出目录，完整解压其中的 `PeripheralBattery-windows-x64.zip`，然后双击 `外设电量.exe`。请从资源管理器启动程序，以免继承测试窗口的离屏设置。

```powershell
Invoke-Item "..\outputs\peripheral-battery-v$version"
```

## 本地运行

正常启动请另开 PowerShell 窗口，退出正在运行的外设电量，避免离屏环境变量和单实例锁影响测试。

```powershell
$env:PYTHONUTF8 = '1'
$env:PYTHONPATH = (Resolve-Path '..\work\build-tools').Path
python app.py --data-dir ..\work\local-settings
```

`--data-dir` 隔离配置文件和日志。启动项仍然使用当前 Windows 用户的注册表，测试时请保持「登录时启动」关闭。需要验证真实设备时，在已配置依赖的窗口执行 `python app.py --live-check --output ..\work\live.png`。查询结果保存在同目录的 JSON 中，包含设备型号及本地设备标识，请勿直接公开。

## 代码入口

- `app.py` 解析启动参数。`orbit/application.py` 管理托盘、刷新与设置，`orbit/placement.py` 计算面板位置。
- `orbit/providers.py` 选择设备和电量来源。`orbit/state.py` 区分有效读数、上次读数和未知电量。
- `orbit/atk.py` 和 `orbit/protocols.py` 负责支持型号的只读查询。`orbit/hid_battery.py` 解析标准电量字段。
- `orbit/icons.py`、`orbit/ui.py`、`orbit/artwork.py` 与 `orbit/fonts.py` 绘制托盘和面板。
- `tests/` 包含设备模拟、图标与界面回归测试。
