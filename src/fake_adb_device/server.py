"""兼容 MaaFramework 探测行为的精简 ADB 传输协议服务端。"""

from __future__ import annotations

import logging
import socket
import struct
import threading
from collections.abc import Callable
from typing import Final

from .backend import AppLaunchRequest, DeviceBackend, InputAction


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

_DEVICE_PROPERTIES: Final = {
    "ro.build.version.release": "11",
    "ro.build.version.sdk": "30",
    "ro.product.brand": "FakeAdbDevice",
    "ro.product.name": "fake-adb-device",
    "ro.product.device": "fake-adb-device",
    "ro.product.cpu.abi": "x86_64",
    "ro.product.model": "FakeAdbDevice",
    "ro.product.manufacturer": "fake-adb-device",
}


def build_packet(command: int, arg0: int, arg1: int, payload: bytes = b"") -> bytes:
    """构建一个 ADB 数据包。"""
    return struct.pack(
        "<6I",
        command,
        arg0,
        arg1,
        len(payload),
        sum(payload) & 0xFFFFFFFF,
        command ^ 0xFFFFFFFF,
    ) + payload


class FakeAdbServer:
    """将宿主回调暴露为可被常规 ADB 客户端连接的伪 Android 设备。"""

    def __init__(
        self,
        backend: DeviceBackend,
        host: str = "127.0.0.1",
        port: int = 5555,
        width: int = 1280,
        height: int = 720,
        command_reporter: Callable[[str, str], None] | None = None,
    ) -> None:
        self.backend = backend
        self.host = host
        self.port = port
        self.width = width
        self.height = height
        self.command_reporter = command_reporter
        self._socket: socket.socket | None = None
        self._stop_event = threading.Event()
        self._ready_event = threading.Event()
        self._startup_error: OSError | None = None

    def serve_forever(self) -> None:
        """持续监听客户端连接，直到调用 :meth:`close`。"""
        self._stop_event.clear()
        self._ready_event.clear()
        self._startup_error = None
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as server:
                self._socket = server
                server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                server.bind((self.host, self.port))
                self.port = server.getsockname()[1]
                server.listen(8)
                server.settimeout(0.25)
                self._ready_event.set()
                self._report("状态", f"正在监听 {self.host}:{self.port}")
                while not self._stop_event.is_set():
                    try:
                        connection, address = server.accept()
                    except TimeoutError:
                        continue
                    except OSError:
                        break
                    threading.Thread(
                        target=self._serve_connection,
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
        """等待监听器完成绑定。"""
        if not self._ready_event.wait(timeout):
            raise TimeoutError(f"伪设备未能在 {timeout:g} 秒内开始监听")
        if self._startup_error:
            raise RuntimeError("伪设备监听失败") from self._startup_error
        if self._socket is None:
            raise RuntimeError("伪设备在开始监听前已退出")

    def start_in_thread(self) -> threading.Thread:
        """在线程中启动服务并返回该线程。"""
        thread = threading.Thread(target=self.serve_forever, name="fake-adb-device", daemon=True)
        thread.start()
        return thread

    def close(self) -> None:
        """停止监听并关闭服务端套接字。"""
        self._stop_event.set()
        if self._socket is not None:
            try:
                self._socket.close()
            except OSError:
                pass

    def execute_command(self, command: str) -> bytes:
        """执行 shell/exec 命令，并对未知或格式错误命令保持兼容响应。"""
        tokens = command.strip().split()
        self._report("命令", command if command else "<空命令>")
        if not tokens:
            self._report("错误", "收到空命令")
            return b"\n"

        executable = tokens[0]
        try:
            if executable.endswith("screencap"):
                frame = self.backend.screencap()
                self._report("成功", f"screencap 返回 {len(frame)} 字节")
                return frame
            if executable == "input":
                self._dispatch_input(tokens)
                return b""
            launch = self._parse_launch(command, tokens)
            if launch is not None:
                dispatch = getattr(self.backend, "dispatch_app_launch", None)
                if dispatch is not None:
                    dispatch(launch)
                self._report("成功", f"请求启动 Android 包 {launch.package_name}")
                return f"Starting: Intent {{ cmp={launch.package_name}/.MainActivity }}\n".encode()
            if executable == "wm" and len(tokens) > 1 and tokens[1] in {"size", "density"}:
                return (
                    f"Physical size: {self.width}x{self.height}\n".encode()
                    if tokens[1] == "size"
                    else b"Physical density: 320\n"
                )
            if executable == "getprop":
                if len(tokens) >= 4 and tokens[1:3] == ["|", "grep"]:
                    pattern = " ".join(tokens[3:])
                    return "".join(
                        f"[{key}]: [{value}]\n"
                        for key, value in _DEVICE_PROPERTIES.items()
                        if pattern in key or pattern in value
                    ).encode()
                key = tokens[1] if len(tokens) > 1 else ""
                value = _DEVICE_PROPERTIES.get(key)
                # An absent Android property produces no content. Returning a
                # newline here makes MaaFramework's emulator probes see it as set.
                return b"" if value is None else f"{value}\n".encode()
            if executable == "settings":
                return b"0123456789abcdef\n" if "android_id" in tokens else b"\n"
            if executable == "pm" and len(tokens) > 1 and tokens[1] == "path":
                package = tokens[2] if len(tokens) > 2 else "fake.app"
                return f"package:/data/app/{package}/base.apk\n".encode()
            if executable == "echo":
                return (" ".join(tokens[1:]) + "\n").encode()
        except Exception as exc:
            self._report("错误", f"命令处理异常：{exc}")
            return b"\n"

        self._report("未知", f"未实现命令，已返回空响应：{command}")
        return b"\n"

    @staticmethod
    def _parse_launch(command: str, tokens: list[str]) -> AppLaunchRequest | None:
        """识别 ``am start`` 与 ``monkey -p`` 形式的应用启动请求。"""
        if len(tokens) < 2:
            return None
        package = ""
        if tokens[0] == "am" and tokens[1] in {"start", "start-activity", "startservice"}:
            for flag in ("-n", "--component"):
                if flag in tokens:
                    index = tokens.index(flag) + 1
                    if index < len(tokens):
                        package = tokens[index].split("/", 1)[0]
                        break
            if not package:
                candidates = [token for token in tokens[2:] if "." in token and not token.startswith("-")]
                if candidates:
                    package = candidates[-1].split("/", 1)[0]
        elif tokens[0] == "monkey" and "-p" in tokens:
            index = tokens.index("-p") + 1
            if index < len(tokens):
                package = tokens[index]
        if package and all(part and part.replace("_", "").replace("-", "").isalnum() for part in package.split(".")):
            return AppLaunchRequest(package, command)
        return None

    def _serve_connection(self, connection: socket.socket, address: object) -> None:
        """处理一条 ADB 传输连接。"""
        self._report("连接", f"客户端已连接：{address}")
        buffer = b""
        streams: dict[tuple[int, int], str] = {}
        try:
            with connection:
                while not self._stop_event.is_set():
                    received = connection.recv(65536)
                    if not received:
                        return
                    buffer += received
                    while len(buffer) >= HEADER_SIZE:
                        command, arg0, arg1, length, _checksum, _magic = struct.unpack("<6I", buffer[:HEADER_SIZE])
                        if len(buffer) < HEADER_SIZE + length:
                            break
                        payload = buffer[HEADER_SIZE : HEADER_SIZE + length]
                        buffer = buffer[HEADER_SIZE + length :]
                        self._handle_packet(connection, command, arg0, arg1, payload, streams)
        except (ConnectionError, OSError) as exc:
            self._report("连接", f"客户端连接关闭：{exc}")

    def _handle_packet(
        self,
        connection: socket.socket,
        command: int,
        arg0: int,
        arg1: int,
        payload: bytes,
        streams: dict[tuple[int, int], str],
    ) -> None:
        if command == A_CNXN:
            banner = b"device::ro.product.name=fake;ro.adb.secure=0;ro.product.model=FakeAdbDevice;ro.product.device=fake;"
            connection.sendall(build_packet(A_CNXN, A_VERSION, A_MAXDATA, banner))
            return
        if command == A_WRTE:
            self._handle_stream_write(connection, arg0, arg1, payload, streams)
            return
        if command == A_CLSE:
            streams.pop((arg0, arg1), None)
            streams.pop((arg1, arg0), None)
            return
        if command != A_OPEN:
            return

        remote_id = arg0
        local_id = remote_id + 1
        destination = payload.decode("utf-8", errors="replace").rstrip("\0")
        if destination == "sync:":
            self._report("服务", "客户端打开 sync: 通道")
            streams[(local_id, remote_id)] = "sync"
            connection.sendall(build_packet(A_OKAY, local_id, remote_id))
            return
        if not destination.startswith(("shell:", "exec:", "exec-out:")):
            self._report("未知", f"未实现 ADB 服务：{destination}")
            connection.sendall(build_packet(A_OKAY, local_id, remote_id))
            connection.sendall(build_packet(A_CLSE, local_id, remote_id))
            return

        command_text = destination.split(":", 1)[1]
        if command_text.strip() == "cat":
            self._report("服务", "保持 shell cat 监视连接")
            streams[(local_id, remote_id)] = "monitor"
            connection.sendall(build_packet(A_OKAY, local_id, remote_id))
            return

        result = self.execute_command(command_text)
        connection.sendall(build_packet(A_OKAY, local_id, remote_id))
        for offset in range(0, len(result), CHUNK_SIZE):
            connection.sendall(build_packet(A_WRTE, local_id, remote_id, result[offset : offset + CHUNK_SIZE]))
        connection.sendall(build_packet(A_CLSE, local_id, remote_id))

    def _handle_stream_write(
        self,
        connection: socket.socket,
        remote_id: int,
        local_id: int,
        payload: bytes,
        streams: dict[tuple[int, int], str],
    ) -> None:
        if streams.get((local_id, remote_id)) != "sync":
            return
        connection.sendall(build_packet(A_OKAY, local_id, remote_id))
        offset = 0
        while offset + 8 <= len(payload):
            sync_command = payload[offset : offset + 4]
            size = struct.unpack("<I", payload[offset + 4 : offset + 8])[0]
            offset += 8
            self._report("Sync", f"{sync_command.decode('ascii', errors='replace')}，长度 {size}")
            if sync_command == b"QUIT":
                connection.sendall(build_packet(A_CLSE, local_id, remote_id))
                streams.pop((local_id, remote_id), None)
                return
            if sync_command == b"DONE":
                message = b"fake-adb-device has no Android filesystem"
                failure = b"FAIL" + struct.pack("<I", len(message)) + message
                connection.sendall(build_packet(A_WRTE, local_id, remote_id, failure))
                connection.sendall(build_packet(A_CLSE, local_id, remote_id))
                streams.pop((local_id, remote_id), None)
                return
            if sync_command == b"STAT":
                connection.sendall(build_packet(A_WRTE, local_id, remote_id, b"STAT" + struct.pack("<3I", 0, 0, 0)))
            if sync_command == b"RECV":
                message = b"fake-adb-device has no Android filesystem"
                failure = b"FAIL" + struct.pack("<I", len(message)) + message
                connection.sendall(build_packet(A_WRTE, local_id, remote_id, failure))
                connection.sendall(build_packet(A_CLSE, local_id, remote_id))
                streams.pop((local_id, remote_id), None)
                return
            if sync_command not in {b"SEND", b"DATA", b"STAT"} or offset + size > len(payload):
                if sync_command not in {b"SEND", b"DATA", b"STAT"}:
                    self._report("错误", f"无法处理的 Sync 请求：{sync_command!r}")
                return
            offset += size

    def _dispatch_input(self, tokens: list[str]) -> None:
        """把 ADB input 参数转换为宿主输入动作，错误命令只记录不抛出。"""
        try:
            command = tokens[1]
            if command == "tap" and len(tokens) >= 4:
                action = InputAction("tap", int(tokens[2]), int(tokens[3]))
            elif command == "swipe" and len(tokens) >= 6:
                duration = int(tokens[6]) if len(tokens) >= 7 else 200
                action = InputAction("swipe", int(tokens[2]), int(tokens[3]), int(tokens[4]), int(tokens[5]), duration)
            elif command == "keyevent" and len(tokens) >= 3:
                action = InputAction("keyevent", value=tokens[2])
            elif command == "text" and len(tokens) >= 3:
                action = InputAction("text", value=" ".join(tokens[2:]).replace("%s", " "))
            else:
                self._report("错误", f"无法识别 input 参数：{' '.join(tokens)}")
                return
            self.backend.dispatch_input(action)
            self._report("成功", f"输入已转交宿主：{action}")
        except (IndexError, TypeError, ValueError) as exc:
            self._report("错误", f"无效 input 命令：{' '.join(tokens)}，原因：{exc}")

    def _report(self, category: str, message: str) -> None:
        if self.command_reporter is not None:
            self.command_reporter(category, message)
        else:
            _LOG.info("[%s] %s", category, message)
