#!/usr/bin/env bash
set -euo pipefail

if [[ "${EUID}" -eq 0 ]]; then
    SUDO=()
elif command -v sudo >/dev/null 2>&1; then
    SUDO=(sudo)
else
    echo "[错误] 需要 root 或 sudo 权限来安装 Python 3 和 adb。" >&2
    exit 1
fi

if command -v apt-get >/dev/null 2>&1; then
    "${SUDO[@]}" apt-get update
    "${SUDO[@]}" apt-get install -y --no-install-recommends python3 adb
elif command -v dnf >/dev/null 2>&1; then
    "${SUDO[@]}" dnf install -y python3 android-tools
elif command -v pacman >/dev/null 2>&1; then
    "${SUDO[@]}" pacman -Sy --needed --noconfirm python android-tools
else
    echo "[错误] 不支持当前发行版的包管理器，请手动安装 python3 和 adb。" >&2
    exit 1
fi

echo "[完成] 已安装依赖。运行 ./启动伪设备.sh 启动伪设备。"
