# 遥控麦 Linux (RemoteMic-Linux)

小米蓝牙语音遥控器 2 Pro (RC003) 的 Linux 语音输入与按键映射工具。

Ubuntu 22.04 (X11) 上的小米蓝牙语音遥控器 2 Pro (RC003) 语音输入与按键映射守护进程 + 设置界面。

功能：BLE 语音遥控器双通道（语音 ATVV + 按键 HID）、内置云端/本地双语音转写、
实时 HUD、App 专属键位方案、常用语轮盘、鼠标模式、聚焦输入框、应用切换等。

## 许可与独立性声明

This project is an independent Linux implementation inspired by
[SayAll](https://sayall.app). It is **not** an official port of SayAll, is
**not** affiliated with SayAll, and does **not** use SayAll's source code,
design assets, logos, icons, screenshots or marketing copy. All code in this
repository was written from scratch for Linux/X11.

本项目是受 SayAll 启发的独立 Linux 实现，不是 SayAll 的官方移植，与 SayAll
及其作者无隶属关系；未使用 SayAll 的源码、Logo、图标、截图与宣传文案。

代码采用 **GPL-3.0-only**（见 LICENSE）。协议为作者自行选择——本项目未复用
SayAll 的 GPL 代码，因此没有义务采用该协议；选择相同协议是出于对原作者开源
立场的认同，也与 SayAll 的 GPL-3.0-only 保持一致。

> 遥控器产品图片来自公开渠道，仅用于识别设备外观；如需完全排除素材风险，
> 可用自己拍摄的设备照片替换 `assets/rc003_remote.png`。

## 开发

```bash
.venv/bin/sayall-linux run      # 启动守护进程
.venv/bin/sayall-linux gui      # 打开设置界面
.venv/bin/python scripts/verify_actions.py   # 全量功能验证
```
