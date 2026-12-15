# 外设电量

在 Windows 任务栏查看鼠标和键盘的电量、连接方式、DPI 和回报率。支持 2.4G 接收器、USB 有线和蓝牙连接，最多同时显示一只鼠标和一把键盘。设备查询在本机完成，无需登录。

## 下载与版本选择

**新版 `2.10.1+a7x.rs7.11` 仅提供源码，尚未发布对应的 Windows 免安装包。** GitHub 的「Code → Download ZIP」下载的是源码，解压后需要先构建才能运行 EXE。

| 你想使用的版本 | 获取方式 |
| --- | --- |
| 新版 `2.10.1+a7x.rs7.11`，包含 A7X Ultra 和 RS7 Air 适配、键盘唤醒优化及任务栏遮挡修复 | [下载 main 源码](https://github.com/MoreRelife/peripheral-battery-releases/archive/refs/heads/main.zip) · [按步骤构建 Windows x64 程序](BUILD.md) |
| 正式版 `v2.10.1`，解压即用，无需 Python，未包含上述更新 | [下载 Windows x64 免安装版](https://github.com/MoreRelife/peripheral-battery-releases/releases/download/v2.10.1/PeripheralBattery-windows-x64.zip) · [版本说明与 SHA-256](https://github.com/MoreRelife/peripheral-battery-releases/releases/tag/v2.10.1) |

## 新版源码的改动

- **有线键盘唤醒**　暂时检测不到已连接的 RS7 时，托盘会保留键盘图标，面板显示“确认中”。约 1.2 秒后程序会自动复查。恢复连接后显示新读数，确认断开后才移除图标。
- **迈从 MCHOSE A7X Ultra**　识别 2.4G 接收器，显示电量、当前 DPI 和回报率。电量与参数查询排队执行，读数缺失时自动补查。灰色数字表示上次确认的读数，最多保留 15 分钟。
- **RS7 Air PIKACHU Edition**　有线连接时显示 USB 供电和当前回报率，托盘使用带蓝色插头的键盘图标。
- **面板位置**　根据托盘图标所在屏幕的工作区和任务栏边界定位。识别第二台设备或打开设置时，面板在原屏幕向上展开，避免底部被任务栏遮挡。

## 正式版 v2.10.1 界面预览

<img src="performance.png" alt="浅色面板显示鼠标 1600 DPI、回报率 2K 和键盘标称回报率 1K" width="48%"> <img src="bluetooth-dark.png" alt="深色面板显示蓝牙连接和键盘标称回报率 125 Hz" width="48%">

*2.10.1 界面演示。截图使用模拟数据，实际读数取决于设备、固件和连接方式。*

<details>
<summary>查看有线充电和字体设置</summary>

<img src="wired.png" alt="有线鼠标的插头图标和充电状态" width="48%"> <img src="settings.png" alt="设置页可选择显示字体、托盘样式、刷新间隔和主题" width="48%">

</details>

## 开始使用

1. 下载正式版的 Windows 免安装 ZIP，或按[构建说明](BUILD.md)生成新版程序 ZIP，然后右键选择 **全部解压**。将整个「外设电量」文件夹放到固定位置。
2. 双击 **外设电量.exe**。在任务栏右下角查看图标，找不到时展开隐藏图标。
3. 左键打开面板，按 **Ctrl+R** 刷新。右键可以选择「设置」「使用帮助与版本」或「退出」。

首次运行默认跟随系统主题，每分钟刷新一次，登录启动默认关闭。程序未做代码签名，受管理的电脑请先确认组织的运行要求。

## 2.10.1 新功能

- **鼠标 DPI**　面板型号下方显示当前档位。横纵轴灵敏度不同时，以 X×Y 显示。切换档位后按 **Ctrl+R** 刷新，也可以把鼠标悬停在托盘图标上查看参数。
- **外设回报率**　1K、2K、4K、8K 分别表示 1000、2000、4000、8000 Hz。「回报率」来自设备设置，「标称回报率」来自型号规格。程序不记录鼠标移动或按键来测速，也不修改设备配置。
- **统一字体**　在「设置 → 显示字体」中同时调整托盘数字和详情面板。内置 Manrope、Inter、HarmonyOS Sans，已安装 MiSans 的电脑也能选用它。切换后即时预览，按 Esc 撤销。
- **连接标签**　新版面板将连接方式、设备参数和电量分开显示，改进了浅色、深色及不同屏幕缩放比例下的文字显示。

## 读懂图标

| 看到的标识 | 含义 |
| --- | --- |
| 连续线 / 三段线 | 默认样式下分别代表鼠标 / 键盘 |
| 蓝色插头 | 已识别为有线连接。充电状态单独显示在面板里 |
| 蓝牙标识 | 经典蓝牙或低功耗蓝牙连接 |
| 灰色数字 | 上次成功的读数。唤醒设备后再刷新 |
| — | 未取得可靠电量。真正的零电量会显示为 0% |

## 兼容性与常见问题

- **ATK A9 Air** 已实测 2.4G 模式下的电量、DPI 和当前回报率。接收器标注的最高回报率可能高于当前设置。鼠标休眠时可能暂未回复，移动鼠标再刷新。
- **EVO80** 的[标称回报率](https://www.qwertykeys.com/products/evo80)为有线和 2.4G 下 1K、蓝牙下 125 Hz。2.4G 模式暂未取得可靠电量。默认键位下可按住 Fn + D 查看 Esc 指示灯。
- **其他键鼠**　通用电量读取支持 Windows 上报的百分比和标准 HID 电量字段，不限定品牌。部分 ATK、VXE、罗技 HID++ 鼠标和雷蛇键鼠支持额外参数查询。新增型号经过模拟测试，仍待对应真机验证。读不到的参数会隐藏，已确认的电量仍可显示。
- 蓝牙设备请先在 Windows 中配对并连接。有线设备请使用数据线并切换到有线模式。仅接充电线时仍可能走无线。
- 有线、蓝牙切换和图标已经过模拟测试，仍待相应键鼠实测。其他型号支持程度各异，识别设备不保证能读取电量。

### 托盘图标消失时怎么查

使用 `rs7.11` 时，先在任务管理器中查看 `外设电量.exe` 是否还在运行，再打开 `%LOCALAPPDATA%\PeripheralBattery\application.log` 对照时间。

- `device=keyboard recheck=presence` 表示正在复查键盘连接。随后出现 `device=keyboard status=ok` 表示键盘已重新识别。
- `scan=failed` 表示一次设备查询失败。可以按 **Ctrl+R** 手动刷新。
- `app=start` 和 `app=exit` 分别记录程序启动和正常退出。从托盘菜单退出时还会记录 `exit_requested=tray`。仅凭缺少退出记录，无法判断程序是否崩溃。

[反馈兼容性问题](https://github.com/MoreRelife/peripheral-battery-releases/issues/new)时，请提供软件版本、设备型号、连接方式及看到的状态。请勿公开序列号、设备地址、个人路径或完整日志。

## 更新与卸载

更新前从托盘退出，完整解压新版。保留原目录位置可沿用登录启动路径。更换位置前请先关闭「登录时启动」，运行新版后再按需开启。设置和日志存放在 `%LOCALAPPDATA%\PeripheralBattery`。卸载前请先关闭「登录时启动」并保存，再退出并删除程序目录。

## 源码与许可

[浏览正式版 v2.10.1 源码](https://github.com/MoreRelife/peripheral-battery-releases/tree/v2.10.1) · [下载正式版源码 ZIP](https://github.com/MoreRelife/peripheral-battery-releases/releases/download/v2.10.1/PeripheralBattery-2.10.1-source.zip) · [查看 main 分支的构建说明](BUILD.md)

欢迎通过 Issues 反馈问题或通过 Pull Request 提交建议。官方主分支由维护者更新。自有代码公开供查看、下载和本地构建，未指定开源许可证。第三方组件按各自的许可使用。

## 第三方组件

应用使用动态链接的 Qt、PySide6 和 Shiboken6（LGPLv3），允许替换兼容的库。对应版本的库源码可直接下载 [Qt Base 6.12.0](https://download.qt.io/archive/qt/6.12/6.12.0/submodules/qtbase-everywhere-src-6.12.0.tar.xz) 和 [PySide6 / Shiboken6 6.12.0](https://download.qt.io/official_releases/QtForPython/pyside6/PySide6-6.12.0-src/pyside-setup-everywhere-src-6.12.0.tar.xz)。程序使用 HarmonyOS Sans、Inter 和 Manrope 字体。完整声明及替换方法见包内的 `THIRD_PARTY.txt` 和 `licenses`。
