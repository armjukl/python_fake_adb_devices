"""无需安装包即可启动本地伪 ADB 设备。"""

import argparse
import os
import struct
import sys
import zlib
from pathlib import Path


PROJECT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(PROJECT_DIR / "src"))

from fake_adb_device import AdbDeviceSession, CallbackBackend, InputAction


def build_blank_png(width: int, height: int) -> bytes:
    """生成指定尺寸的黑色 PNG，供未配置截图来源时测试连接。"""
    rows = b"".join(b"\0" + b"\0\0\0" * width for _ in range(height))

    def chunk(kind: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data))
            + kind
            + data
            + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
        )

    return b"\x89PNG\r\n\x1a\n" + chunk(
        b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    ) + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b"")


def parse_args() -> argparse.Namespace:
    """解析直接启动伪设备所需的参数。"""
    parser = argparse.ArgumentParser(description="启动本地伪 ADB 设备")
    parser.add_argument(
        "--adb",
        default=str(PROJECT_DIR / "platform-tools" / "adb.exe"),
        help="adb.exe 路径，默认使用项目中的 platform-tools/adb.exe",
    )
    parser.add_argument("--host", help="伪设备监听地址；未指定时由局域网设置决定")
    parser.add_argument(
        "--connect-host",
        help="供本机 adb daemon 连接的地址；监听 0.0.0.0 时默认使用 127.0.0.1",
    )
    parser.add_argument(
        "--allow-lan",
        action="store_true",
        default=None,
        help="允许局域网连接；覆盖 FAKE_ADB_DEVICE_ALLOW_LAN",
    )
    parser.add_argument(
        "--no-allow-lan",
        action="store_false",
        dest="allow_lan",
        default=None,
        help="禁用局域网连接；覆盖 FAKE_ADB_DEVICE_ALLOW_LAN",
    )
    parser.add_argument("--port", type=int, help="伪设备监听端口；覆盖 FAKE_ADB_DEVICE_PORT")
    parser.add_argument(
        "--adb-daemon-port",
        type=int,
        help="本机 ADB daemon 端口；覆盖 FAKE_ADB_DEVICE_ADB_DAEMON_PORT",
    )
    parser.add_argument("--width", type=int, default=1280, help="设备逻辑宽度")
    parser.add_argument("--height", type=int, default=720, help="设备逻辑高度")
    parser.add_argument(
        "--reconnect-interval",
        type=float,
        help="掉线检查间隔（秒）；0 表示禁用，覆盖 FAKE_ADB_DEVICE_RECONNECT_INTERVAL",
    )
    parser.add_argument(
        "--screenshot",
        help="要返回的 PNG 截图路径；未提供时返回内置黑图，仅适合验证 ADB 连接",
    )
    return parser.parse_args()


def _env_bool(name: str, default: bool = False) -> bool:
    value = os.environ.get(name)
    if value is None or not value.strip():
        return default
    normalized = value.strip().lower()
    if normalized in {"1", "true", "yes", "on"}:
        return True
    if normalized in {"0", "false", "no", "off"}:
        return False
    raise ValueError(f"{name} 必须是 1/0、true/false、yes/no 或 on/off")


def _env_non_negative_float(name: str, default: float = 0) -> float:
    value = os.environ.get(name)
    if value is None or not value.strip():
        return default
    try:
        parsed = float(value)
    except ValueError as exc:
        raise ValueError(f"{name} 必须是非负数字") from exc
    if parsed < 0:
        raise ValueError(f"{name} 不能小于零")
    return parsed


def _env_port(name: str, default: int, *, allow_zero: bool = False) -> int:
    value = os.environ.get(name)
    if value is None or not value.strip():
        return default
    try:
        port = int(value)
    except ValueError as exc:
        raise ValueError(f"{name} 必须是 {'0 到 65535' if allow_zero else '1 到 65535'} 之间的整数") from exc
    minimum = 0 if allow_zero else 1
    if not minimum <= port <= 65535:
        raise ValueError(f"{name} 必须在 {minimum} 到 65535 之间")
    return port


def main() -> None:
    """启动会话，持续接收标准 adb 命令直到 Ctrl+C。"""
    args = parse_args()
    adb_path = Path(args.adb).expanduser()
    if not adb_path.is_file():
        raise FileNotFoundError(f"找不到 adb.exe: {adb_path}")
    allow_lan = args.allow_lan if args.allow_lan is not None else _env_bool("FAKE_ADB_DEVICE_ALLOW_LAN")
    host = args.host or ("0.0.0.0" if allow_lan else "127.0.0.1")
    reconnect_interval = (
        args.reconnect_interval
        if args.reconnect_interval is not None
        else _env_non_negative_float("FAKE_ADB_DEVICE_RECONNECT_INTERVAL")
    )
    port = args.port if args.port is not None else _env_port("FAKE_ADB_DEVICE_PORT", 5555, allow_zero=True)
    adb_daemon_port = (
        args.adb_daemon_port
        if args.adb_daemon_port is not None
        else _env_port("FAKE_ADB_DEVICE_ADB_DAEMON_PORT", 5037)
    )
    if host not in {"127.0.0.1", "localhost", "::1"} and not allow_lan:
        raise ValueError("监听非本机地址需要显式传入 --allow-lan")

    screenshot_path = Path(args.screenshot).expanduser() if args.screenshot else None
    blank_png = build_blank_png(args.width, args.height)

    def get_screenshot() -> bytes:
        if screenshot_path:
            screenshot = screenshot_path.read_bytes()
            print(f"收到 ADB 截图请求: {screenshot_path} ({len(screenshot)} bytes)")
            return screenshot
        print(f"收到 ADB 截图请求: 内置黑图 ({len(blank_png)} bytes)")
        return blank_png

    def handle_input(action: InputAction) -> None:
        print(f"收到 ADB 输入: {action}")

    def report_command(category: str, message: str) -> None:
        print(f"[ADB {category}] {message}", flush=True)

    backend = CallbackBackend(get_screenshot, handle_input)
    with AdbDeviceSession(
        backend,
        adb_path=adb_path,
        host=host,
        connect_host=args.connect_host,
        port=port,
        adb_daemon_port=adb_daemon_port,
        width=args.width,
        height=args.height,
        reconnect_interval=reconnect_interval,
        command_reporter=report_command,
    ) as device:
        print(f"本机 ADB 已连接: {device.address}（daemon 端口：{adb_daemon_port}）")
        print(f"局域网连接：{'已启用' if allow_lan else '已禁用'}；掉线检查间隔：{reconnect_interval:g} 秒")
        if host in {"0.0.0.0", "::"}:
            print(f"局域网客户端请连接: <本机局域网 IP>:{device.server.port}")
        print("按 Ctrl+C 停止。")
        try:
            while True:
                input()
        except (EOFError, KeyboardInterrupt):
            pass


if __name__ == "__main__":
    main()
