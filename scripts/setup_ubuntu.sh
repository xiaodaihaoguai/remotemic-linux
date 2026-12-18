#!/usr/bin/env bash
# Ubuntu 22.04 环境准备 (需 sudo 密码)
# 用法: sudo bash scripts/setup_ubuntu.sh
set -eu

log() { echo -e "\033[1;32m[setup]\033[0m $*"; }

# 1. 系统工具: xdotool (Phase 1 按键/剪贴板注入), expect (配对脚本)
log "安装系统依赖 (xdotool, expect)..."
apt-get update -qq
apt-get install -y -qq xdotool expect

# 2. input 组: evdev 读取 /dev/input/event* 需要
TARGET_USER="${SUDO_USER:-$USER}"
if id -nG "$TARGET_USER" | grep -qw input; then
    log "$TARGET_USER 已在 input 组。"
else
    log "将 $TARGET_USER 加入 input 组..."
    usermod -aG input "$TARGET_USER"
    log "已加入。永久生效需注销重新登录一次。"
fi

# 3. 临时生效: 用 udev 规则把 event 设备开放给 input 组 (已默认), 并给 plugdev 组也开放,
#    让当前会话不重登就能读设备 (用户已在 plugdev 组)。
RULE=/etc/udev/rules.d/99-mi-rc-input.rules
if [ ! -f "$RULE" ]; then
    log "写入 udev 规则 $RULE (input+plugdev 可读 event 设备)..."
    cat > "$RULE" <<'EOF'
# SayAll-Linux (Xiaomi RC003): allow plugdev group to read evdev devices
# without re-login after joining input group.
SUBSYSTEM=="input", KERNEL=="event*", MODE="0660", GROUP="plugdev"
EOF
    udevadm control --reload-rules
    udevadm trigger
    log "udev 规则已生效。"
else
    log "udev 规则已存在, 跳过。"
fi

log "完成。下一步: 配对遥控器 -> bash scripts/pair_rc003.sh"
