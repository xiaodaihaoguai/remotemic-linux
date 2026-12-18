# SayAll-Linux (RC003)

小米蓝牙语音遥控器 2 Pro (RC003) 的 Linux 语音输入与按键映射工具：把遥控器变成
**无线麦克风 + 遥控键盘**，按住语音键说话即转写成文字上屏，方向键/音量键等可
映射为任意快捷键、翻页滚动、应用切换等动作。

功能：BLE 双通道（语音 ATVV + 按键 HID）、云端/本地双语音转写（自动降级）、
实时转写 HUD、App 专属键位方案自动切换、常用语轮盘、鼠标模式、聚焦输入框、
真实桌面 Dock 应用切换、AI 工具一键轮换、本地回眸历史 + 只读 MCP。

## 系统要求

- Ubuntu 22.04（**X11 会话**，登录界面选 “Ubuntu on Xorg”；Wayland 暂不支持）
- 小米蓝牙语音遥控器 2 Pro (RC003)，主机带蓝牙
- Python ≥ 3.10

## 快速开始

```bash
# 1. 克隆
git clone https://github.com/xiaodaihaoguai/remotemic-linux.git
cd remotemic-linux

# 2. 系统依赖 (需 sudo 密码)
sudo bash scripts/setup_ubuntu.sh

# 3. 虚拟环境 (必须带 --system-site-packages, 以使用系统 GTK/cairo)
python3 -m venv .venv --system-site-packages
.venv/bin/pip install -e .

# 4. 配对遥控器 (按脚本提示长按主页+菜单键进入配对模式)
bash scripts/pair_rc003.sh

# 5. 环境自检 (依赖/蓝牙/权限一键体检)
.venv/bin/sayall-linux doctor

# 6. 启动
.venv/bin/sayall-linux run     # 后台守护进程 (连接遥控器, 常驻)
.venv/bin/sayall-linux gui     # 图形设置界面 (未启动守护进程时自动拉起)

# 7. 可选: 桌面快捷方式 + 应用图标
.venv/bin/sayall-linux install-launcher
```

安装完成后：**按住遥控器语音键说话，松开即转写成文字上屏**；按 TV 键在运行中的
AI 工具之间轮换；其余按键行为在设置界面「按键映射」页自定义。

## 语音转写配置

- 默认使用**本地 SenseVoice**（CPU 推理，隐私不出机，首次使用自动下载模型）；
- 如需使用**豆包流式语音识别**（火山引擎，新用户 20 小时免费）：把
  `config.example.yaml` 复制为 `~/.config/sayall-linux/config.yaml`，填入
  `doubao` 下的 `api_key / access_key / resource_id / app_id`，并把
  `backend` 改为 `doubao`；无 Key 或请求失败时自动降级本地，也可在设置界面
  「连接与语音」页直接配置。

## 首次使用提示

- **按键映射**：每个 App 有独立键位方案，按窗口自动切换；改键即点即生效，
  无需保存按钮。
- **聚焦输入框**：确定键长按 = 把光标放进当前 App 的输入框；位置不准时在
  「聚焦与翻页」页学习一次精确位置。
- **切换应用**：默认 TV 键单击切换下一个 AI 工具；「快速切换应用」直接操作
  真实桌面 Dock（GNOME 概览里左右选择、OK 打开）。
- **系统 Alt+Tab**：绑定后按一下弹出系统切换器，再按同键/左右键循环，
  OK 确认、返回取消。

## 常见问题

- **遥控器连不上**：RC003 只在蓝牙 HID 断开时广播 LE，程序会自动执行
  “断开 → 等广播 → 连接 → 恢复信任”流程（最长等 60 秒，可按任意键唤醒）。
- **按键没反应**：重新执行 `sudo bash scripts/setup_ubuntu.sh`（evdev 权限），
  确认当前用户在 `input` 组；重启守护进程。
- **声音/音乐不受影响**：语音走蓝牙通道直连，不占用、不修改系统默认音频设备。
- **多显示器**：浮层和 HUD 自动定位到前台窗口所在屏幕。

## 版本与发布

版本号单一来源：`src/sayall_linux/__init__.py` 的 `__version__`（pyproject 动态读取，
设置界面侧栏、守护进程状态 `status.json`、`sayall-linux --version` 均引用它）。
发布一个版本的流程：

1. 跑全量验证：`.venv/bin/python scripts/verify_actions.py`（全部通过才发版）
2. 更新 `__version__`（遵循 SemVer：主.次.修订）
3. 本地提交并打 tag：`git tag v$(.venv/bin/python -c "import sayall_linux; print(sayall_linux.__version__)")`
4. 同步发布分支并推送 tag（见下）

```bash
git checkout release && git merge --squash master --allow-unrelated-histories
git checkout master -- . && git commit -m "release vX.Y.Z"
git push origin release:main && git push origin --tags
```

首个公开发布基线: **v2.1.0**（2026-12-18）。

## 开发与验证

```bash
.venv/bin/python scripts/verify_actions.py   # 29 项全链路验证
```

## 致谢与许可

本项目是受 [SayAll](https://sayall.app) 启发的独立 Linux 实现。感谢 SayAll
作者的开源精神与交流支持 —— 在沟通中得知社区对 Linux 版的需求后，才有了这个
项目。代码为独立开发，并非 SayAll 的官方移植；项目名称与功能用词已获 SayAll
作者授权使用。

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
