#!/usr/bin/env bash
# 一键配对小米蓝牙语音遥控器 2 Pro (RC003)
# 用法: bash scripts/pair_rc003.sh
set -u

log() { echo -e "\033[1;32m[配对]\033[0m $*"; }
warn() { echo -e "\033[1;33m[提示]\033[0m $*"; }

log "请先将遥控器进入配对模式: 同时长按【主页键】+【菜单键】3 秒以上，指示灯开始闪烁后松开。"
warn "遥控器已经配对过其他设备时，需要先恢复出厂: 同时长按【主页】+【返回】约 3 秒。"
read -r -p "按回车继续，开始扫描 (将扫描 25 秒)..." _

btctl() { echo "$@" | bluetoothctl; }

log "开始扫描附近的蓝牙设备..."
btctl "scan on" >/dev/null
sleep 25
btctl "scan off" >/dev/null

log "当前已发现的设备:"
bluetoothctl devices | grep -Ei 'MI|Xiaomi|遥控|RC' || {
    warn "没有发现名字包含 MI/Xiaomi 的设备。";
    warn "请确认遥控器仍在配对模式（指示灯闪烁），重新运行本脚本。";
    exit 1;
}

MAC=$(bluetoothctl devices | grep -Ei 'MI|Xiaomi|遥控|RC' | head -1 | awk '{print $2}')
log "检测到候选设备 MAC: $MAC"

log "开始配对 (可能自动弹出 PIN/确认，统一选 yes/确认)..."
expect -c "spawn bluetoothctl; send \"pair $MAC\r\"; expect \"Confirm passkey\"; send \"yes\r\"; sleep 3; send \"trust $MAC\r\"; sleep 2; send \"connect $MAC\r\"; sleep 4; send \"quit\r\"; expect eof" 2>/dev/null || {
    warn "expect 不可用，改为手动指令序列:"
    echo "pair $MAC" | bluetoothctl
    echo "trust $MAC" | bluetoothctl
    echo "connect $MAC" | bluetoothctl
}

log "配对信息:"
bluetoothctl info "$MAC"
log "完成。之后运行: .venv/bin/python scripts/probe_rc003.py scan 验证发现。"
