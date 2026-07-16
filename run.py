"""无需安装包即可启动本地伪 ADB 设备。"""

import argparse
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
    parser.add_argument("--host", default="127.0.0.1", help="伪设备监听地址")
    parser.add_argument(
        "--connect-host",
        help="供本机 adb daemon 连接的地址；监听 0.0.0.0 时默认使用 127.0.0.1",
    )
    parser.add_argument(
        "--allow-lan",
        action="store_true",
        help="允许监听非本机地址；伪设备没有 ADB 认证，仅用于受信任局域网测试",
    )
    parser.add_argument("--port", type=int, default=5555, help="伪设备监听端口")
    parser.add_argument("--width", type=int, default=1280, help="设备逻辑宽度")
    parser.add_argument("--height", type=int, default=720, help="设备逻辑高度")
    parser.add_argument(
        "--screenshot",
        help="要返回的 PNG 截图路径；未提供时返回内置黑图，仅适合验证 ADB 连接",
    )
    return parser.parse_args()


def main() -> None:
    """启动会话，持续接收标准 adb 命令直到 Ctrl+C。"""
    args = parse_args()
    adb_path = Path(args.adb).expanduser()
    if not adb_path.is_file():
        raise FileNotFoundError(f"找不到 adb.exe: {adb_path}")
    if args.host not in {"127.0.0.1", "localhost", "::1"} and not args.allow_lan:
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

    backend = CallbackBackend(get_screenshot, handle_input)
    with AdbDeviceSession(
        backend,
        adb_path=adb_path,
        host=args.host,
        connect_host=args.connect_host,
        port=args.port,
        width=args.width,
        height=args.height,
    ) as device:
        print(f"本机 ADB 已连接: {device.address}")
        if args.host in {"0.0.0.0", "::"}:
            print(f"局域网客户端请连接: <本机局域网 IP>:{device.server.port}")
        print("按 Ctrl+C 停止。")
        try:
            while True:
                input()
        except (EOFError, KeyboardInterrupt):
            pass


if __name__ == "__main__":
    main()
