# 外设电量

在 Windows 11 任务栏里查看鼠标和键盘电量。支持 2.4G 接收器、USB 有线和蓝牙连接，最多同时显示一只鼠标和一把键盘。

**[下载 Windows x64 免安装版 ZIP](https://github.com/MoreRelife/peripheral-battery-releases/releases/latest/download/PeripheralBattery-windows-x64.zip)**　·　[版本说明与 SHA-256](https://github.com/MoreRelife/peripheral-battery-releases/releases/latest)　·　[下载 2.9.0 源码](https://github.com/MoreRelife/peripheral-battery-releases/releases/download/v2.9.0/PeripheralBattery-2.9.0-source.zip)

免登录 · 无需安装 Python · 设备查询在本机完成

<img src="wired.png" alt="有线连接的浅色面板演示" width="46%"> <img src="bluetooth-dark.png" alt="蓝牙连接的深色面板演示" width="46%">

*以上为演示数据。实际读数取决于设备、固件及连接方式。*

## 开始使用

1. 下载上面的 ZIP，右键选择 **全部解压**。将整个「外设电量」文件夹放到固定位置。
2. 双击 **外设电量.exe**。在任务栏右下角查看图标，找不到时展开隐藏图标。
3. 左键打开面板，按 **Ctrl+R** 刷新。右键可以选择「设置」「使用帮助与版本」或「退出」。

首次运行默认跟随系统主题，每分钟刷新一次，登录启动默认关闭。程序未做代码签名，受管理的电脑请先确认组织的运行要求。

## 读懂图标

| 看到的标识 | 含义 |
| --- | --- |
| 连续线 / 三段线 | 默认样式下分别代表鼠标 / 键盘 |
| 蓝色插头 | 已识别为有线连接。充电状态单独显示在面板里 |
| 蓝牙标识 | 经典蓝牙或低功耗蓝牙连接 |
| 灰色数字 | 上次成功的读数。唤醒设备后再刷新 |
| — | 未取得可靠电量。真正的零电量会显示为 0% |

## 兼容性与常见问题

- **ATK A9 Air** 的 2.4G 电量已实测。鼠标休眠时可能暂未回复，移动鼠标再刷新。
- **EVO80** 的 2.4G 连接可识别，目前未取得可靠百分比。默认键位下可按住 Fn + D 查看 Esc 指示灯。
- 蓝牙设备请先在 Windows 中配对并连接。有线设备请使用数据线并切换到有线模式。仅接充电线时仍可能走无线。
- 有线、蓝牙切换和图标已经过模拟测试，仍待相应键鼠实测。其他型号支持程度各异，识别设备不保证能读取电量。

[反馈兼容性问题](https://github.com/MoreRelife/peripheral-battery-releases/issues/new)时，请提供软件版本、设备型号、连接方式及看到的状态。请勿公开序列号、设备地址、个人路径或完整日志。

## 更新与卸载

更新前从托盘退出，完整解压新版。设置和日志存放在 `%LOCALAPPDATA%\PeripheralBattery`。卸载前请先关闭「登录时启动」并保存，再退出并删除程序目录。

## 正式版源码

本仓库同步发布正式版源码和 Windows 程序。可以直接[浏览 2.9.0 源码](https://github.com/MoreRelife/peripheral-battery-releases/tree/source-v2.9.0)、[下载完整源码 ZIP](https://github.com/MoreRelife/peripheral-battery-releases/releases/download/v2.9.0/PeripheralBattery-2.9.0-source.zip)，也可以按[构建说明](BUILD.md)运行测试和打包。

2.9.0 的应用先于源码发布。该版本发布页底部由 GitHub 自动生成的 Source code 文件只含最初的说明和演示图。需要源码时请下载 **PeripheralBattery-2.9.0-source.zip**。

欢迎通过 Issues 反馈问题或通过 Pull Request 提交建议。官方主分支由维护者更新。自有代码公开供查看、下载和本地构建，未指定开源许可证。第三方组件按各自的许可使用。

## 第三方组件

应用使用动态链接的 Qt、PySide6 和 Shiboken6（LGPLv3），允许替换兼容的库。对应版本的库源码可直接下载 [Qt Base 6.12.0](https://download.qt.io/archive/qt/6.12/6.12.0/submodules/qtbase-everywhere-src-6.12.0.tar.xz) 和 [PySide6 / Shiboken6 6.12.0](https://download.qt.io/official_releases/QtForPython/pyside6/PySide6-6.12.0-src/pyside-setup-everywhere-src-6.12.0.tar.xz)。程序使用 HarmonyOS Sans、Inter 和 Manrope 字体。完整声明及替换方法见包内的 `THIRD_PARTY.txt` 和 `licenses`。
