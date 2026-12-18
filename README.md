# 遥控麦 Linux (RemoteMic-Linux)

小米蓝牙语音遥控器 2 Pro (RC003) 的 Linux 语音输入与按键映射工具。

Ubuntu 22.04 (X11) 上的小米蓝牙语音遥控器 2 Pro (RC003) 语音输入与按键映射守护进程 + 设置界面。

功能：BLE 语音遥控器双通道（语音 ATVV + 按键 HID）、内置云端/本地双语音转写、
实时 HUD、App 专属键位方案、快捷短语盘、鼠标模式、定位输入框、应用切换等。

## 致谢与许可

本项目是受 [SayAll](https://sayall.app) 启发的独立 Linux 实现。感谢 SayAll
作者的开源精神与交流支持 —— 在沟通中得知社区对 Linux 版的需求后，才有了这个
项目。代码为独立开发，并非 SayAll 的官方移植。

This project is an independent Linux implementation inspired by
[SayAll](https://sayall.app), with thanks to its author for the inspiration
and support. It is not an official port of SayAll.

代码采用 **GPL-3.0-only**（见 LICENSE），与 SayAll 保持一致，向原作者的开源
立场致敬。

> 遥控器产品图片仅用于识别设备外观；如需排除素材风险，可用自己拍摄的设备
> 照片替换 `assets/rc003_remote.png`。

## 开发

```bash
.venv/bin/sayall-linux run      # 启动守护进程
.venv/bin/sayall-linux gui      # 打开设置界面
.venv/bin/python scripts/verify_actions.py   # 全量功能验证
```
