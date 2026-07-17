#!/usr/bin/env bash
set -euo pipefail

# 在此处直接修改运行配置。
ADB_PATH=""
FAKE_ADB_DEVICE_PORT=5555
FAKE_ADB_DEVICE_ADB_DAEMON_PORT=5037
FAKE_ADB_DEVICE_ALLOW_LAN=0
FAKE_ADB_DEVICE_RECONNECT_INTERVAL=0

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"

if [[ -z "${ADB_PATH}" ]]; then
    ADB_PATH="$(command -v adb || true)"
fi

if [[ -z "${ADB_PATH}" || ! -x "${ADB_PATH}" ]]; then
    echo "[错误] 找不到 adb。请先运行 ./安装依赖.sh，或在本脚本顶部设置 ADB_PATH。" >&2
    exit 1
fi

export FAKE_ADB_DEVICE_PORT
export FAKE_ADB_DEVICE_ADB_DAEMON_PORT
export FAKE_ADB_DEVICE_ALLOW_LAN
export FAKE_ADB_DEVICE_RECONNECT_INTERVAL

exec python3 "${SCRIPT_DIR}/run.py" --adb "${ADB_PATH}" "$@"
