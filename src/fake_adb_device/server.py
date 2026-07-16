"""最小 ADB 传输协议服务端。"""

import logging
import socket
import struct
import threading
from typing import Final

from .backend import DeviceBackend, InputAction


_LOG = logging.getLogger("fake_adb_device")

A_CNXN: Final = 0x4E584E43
A_OPEN: Final = 0x4E45504F
A_OKAY: Final = 0x59414B4F
A_WRTE: Final = 0x45545257
A_CLSE: Final = 0x45534C43
A_VERSION: Final = 0x01000001
A_MAXDATA: Final = 1024 * 1024
HEADER_SIZE: Final = 24
CHUNK_SIZE: Final = 512 * 1024


def build_packet(command: int, arg0: int, arg1: int, payload: bytes) -> bytes:
    """构建一个 ADB 包头和负载。"""
    checksum = sum(payload) & 0xFFFFFFFF
    header = struct.pack(
        "<6I",
        command,
        arg0,
        arg1,
        len(payload),
        checksum,
        command ^ 0xFFFFFFFF,
    )
    return header + payload


class FakeAdbServer:
    """将简化 ADB 请求桥接到 `DeviceBackend`。"""

    def __init__(
        self,
        backend: DeviceBackend,
        host: str = "127.0.0.1",
        port: int = 5555,
        width: int = 1280,
        height: int = 720,
    ):
        self.backend = backend
        self.host = host
        self.port = port
        self.width = width
        self.height = height
        self._socket: socket.socket | None = None
        self._stop_event = threading.Event()
        self._ready_event = threading.Event()
        self._startup_error: OSError | None = None

    def serve_forever(self) -> None:
        """持续监听客户端连接，直到调用 `close()`。"""
        self._stop_event.clear()
        self._ready_event.clear()
        self._startup_error = None
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as server:
                self._socket = server
                server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                server.bind((self.host, self.port))
                self.port = server.getsockname()[1]
                server.listen(5)
                server.settimeout(0.5)
                self._ready_event.set()
                _LOG.info("伪设备正在监听 %s:%s", self.host, self.port)
                while not self._stop_event.is_set():
                    try:
                        connection, address = server.accept()
                    except TimeoutError:
                        continue
                    except OSError:
                        break
                    threading.Thread(
                        target=self._handle_connection,
                        args=(connection, address),
                        daemon=True,
                    ).start()
        except OSError as exc:
            self._startup_error = exc
            self._ready_event.set()
            raise
        finally:
            self._socket = None

    def wait_until_ready(self, timeout: float = 5.0) -> None:
        """等待监听器绑定完成，失败时抛出原始启动错误。"""
        if not self._ready_event.wait(timeout):
            raise TimeoutError(f"伪设备未能在 {timeout:g} 秒内开始监听")
        if self._startup_error:
            raise RuntimeError("伪设备监听失败") from self._startup_error
        if self._socket is None:
            raise RuntimeError("伪设备在开始监听前已退出")

    def start_in_thread(self) -> threading.Thread:
        """以守护线程启动监听器并返回线程对象。"""
        thread = threading.Thread(target=self.serve_forever, daemon=True)
        thread.start()
        return thread

    def close(self) -> None:
        """停止监听并关闭服务端套接字。"""
        self._stop_event.set()
        if self._socket:
            try:
                self._socket.close()
            except OSError:
                pass

    def execute_command(self, command: str) -> bytes:
        """执行一条 shell 或 exec 命令，便于宿主测试。"""
        parts = command.split()
        if not parts:
            return b"\n"

        if "screencap" in parts[0]:
            return self.backend.screencap()

        if parts[0] == "input" and len(parts) >= 3:
            self._dispatch_input(parts)
            return b"\n"

        if "echo" in command:
            return (" ".join(parts[1:]) + "\n").encode()
        if "settings" in command:
            return b"0123456789abcdef\n" if "android_id" in command else b"\n"
        if "wm" in command:
            return f"{self.width}\n{self.height}\n".encode()
        if "getprop" in command:
            if "release" in command:
                return b"11\n"
            if "sdk" in command:
                return b"30\n"
            if "cpu" in command:
                return b"x86_64\n"
            return b"\n"
        if "pm" in command and "path" in command:
            return b"package:/data/app/arknights/base.apk\n"
        return b"\n"

    def _handle_connection(self, connection: socket.socket, address) -> None:
        """解析一个客户端连接中的全部 ADB 数据包。"""
        _LOG.info("客户端已连接: %s", address)
        buffer = b""
        try:
            while not self._stop_event.is_set():
                data = connection.recv(4096)
                if not data:
                    break
                buffer += data
                buffer = self._drain_packets(connection, buffer)
        except (ConnectionError, OSError) as exc:
            _LOG.info("客户端已断开: %s", exc)
        finally:
            try:
                connection.close()
            except OSError:
                pass

    def _drain_packets(self, connection: socket.socket, buffer: bytes) -> bytes:
        """处理缓存中的完整包，并返回尚未完成的剩余字节。"""
        while len(buffer) >= HEADER_SIZE:
            command, arg0, arg1, length, _, _ = struct.unpack("<6I", buffer[:HEADER_SIZE])
            total_length = HEADER_SIZE + length
            if len(buffer) < total_length:
                break
            payload = buffer[HEADER_SIZE:total_length]
            buffer = buffer[total_length:]
            self._handle_packet(connection, command, arg0, arg1, payload)
        return buffer

    def _handle_packet(
        self,
        connection: socket.socket,
        command: int,
        arg0: int,
        arg1: int,
        payload: bytes,
    ) -> None:
        """根据 ADB 命令类型返回连接或逻辑流响应。"""
        if command == A_CNXN:
            banner = (
                b"device::ro.product.name=fake;ro.adb.secure=0;"
                b"ro.product.model=FakeAdbDevice;ro.product.device=fake;"
            )
            connection.sendall(build_packet(A_CNXN, A_VERSION, A_MAXDATA, banner))
            return

        if command != A_OPEN:
            return

        destination = payload.decode("utf-8", errors="replace").rstrip("\0")
        remote_id = arg0
        local_id = (remote_id % 65535) + 1
        if not any(prefix in destination for prefix in ("shell:", "exec:", "exec-out:")):
            connection.sendall(build_packet(A_OKAY, local_id, remote_id, b""))
            connection.sendall(build_packet(A_CLSE, local_id, remote_id, b""))
            return

        command_text = destination.split(":", 1)[1]
        result = self.execute_command(command_text) or b"\n"
        connection.sendall(build_packet(A_OKAY, local_id, remote_id, b""))
        for offset in range(0, len(result), CHUNK_SIZE):
            connection.sendall(
                build_packet(A_WRTE, local_id, remote_id, result[offset : offset + CHUNK_SIZE])
            )
        connection.sendall(build_packet(A_CLSE, local_id, remote_id, b""))

    def _dispatch_input(self, parts: list[str]) -> None:
        """把 ADB input 参数转换为后端输入动作。"""
        try:
            if parts[1] == "tap" and len(parts) >= 4:
                self.backend.dispatch_input(InputAction("tap", int(parts[2]), int(parts[3])))
            elif parts[1] == "swipe" and len(parts) >= 6:
                duration = int(parts[6]) if len(parts) > 6 else 200
                self.backend.dispatch_input(
                    InputAction(
                        "swipe",
                        int(parts[2]),
                        int(parts[3]),
                        int(parts[4]),
                        int(parts[5]),
                        duration,
                    )
                )
        except ValueError as exc:
            _LOG.warning("忽略无效输入命令 %s: %s", parts, exc)
