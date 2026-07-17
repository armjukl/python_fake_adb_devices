"""真实 adb daemon 与伪设备服务的生命周期封装。"""

import subprocess
import threading
from collections.abc import Callable
from pathlib import Path

from .backend import DeviceBackend
from .server import FakeAdbServer


class AdbDeviceSession:
    """启动伪设备并通过真实 adb daemon 将其注册为可用设备。"""

    def __init__(
        self,
        backend: DeviceBackend,
        adb_path: str | Path = "adb",
        host: str = "127.0.0.1",
        connect_host: str | None = None,
        port: int = 5555,
        adb_daemon_port: int = 5037,
        width: int = 1280,
        height: int = 720,
        startup_timeout: float = 5.0,
        reconnect_interval: float = 0,
        command_reporter: Callable[[str, str], None] | None = None,
    ):
        self.adb_path = str(adb_path)
        self.startup_timeout = startup_timeout
        if not 0 <= port <= 65535:
            raise ValueError("伪设备端口必须在 0 到 65535 之间")
        if not 1 <= adb_daemon_port <= 65535:
            raise ValueError("ADB daemon 端口必须在 1 到 65535 之间")
        self.adb_daemon_port = adb_daemon_port
        if reconnect_interval < 0:
            raise ValueError("reconnect_interval 不能小于零")
        self.reconnect_interval = reconnect_interval
        self.server = FakeAdbServer(backend, host, port, width, height, command_reporter)
        self.connect_host = connect_host or (
            "127.0.0.1" if host in {"0.0.0.0", "::"} else host
        )
        self._thread: threading.Thread | None = None
        self._watcher: threading.Thread | None = None
        self._watch_stop = threading.Event()
        self._connected = False

    @property
    def address(self) -> str:
        """返回本机 adb daemon 连接伪设备使用的地址。"""
        return f"{self.connect_host}:{self.server.port}"

    @property
    def listen_address(self) -> str:
        """返回伪设备实际绑定的监听地址。"""
        return f"{self.server.host}:{self.server.port}"

    def start(self) -> None:
        """启动伪设备、真实 adb daemon，并连接该设备。"""
        if self._thread and self._thread.is_alive():
            raise RuntimeError("伪设备会话已经启动")

        self._thread = self.server.start_in_thread()
        try:
            self.server.wait_until_ready(self.startup_timeout)
            self._run_adb("start-server")
            self._run_adb("connect", self.address)
            self._connected = True
            if self.reconnect_interval > 0:
                self._start_connection_watcher()
        except Exception:
            self.close()
            raise

    def close(self) -> None:
        """断开本伪设备并停止监听器，不会关闭共享的 adb daemon。"""
        self._stop_connection_watcher()
        if self._connected:
            self._run_adb("disconnect", self.address, check=False)
            self._connected = False
        self.server.close()
        if self._thread:
            self._thread.join(self.startup_timeout)
            self._thread = None

    def __enter__(self) -> "AdbDeviceSession":
        self.start()
        return self

    def __exit__(self, exc_type, exc_value, traceback) -> None:
        self.close()

    def _run_adb(self, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
        """运行一条 adb 客户端命令，并在失败时给出可诊断的错误。"""
        completed = subprocess.run(
            [self.adb_path, "-P", str(self.adb_daemon_port), *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
        if check and completed.returncode:
            details = (completed.stderr or "").strip() or (completed.stdout or "").strip() or "未知错误"
            raise RuntimeError(f"adb {' '.join(args)} 失败: {details}")
        return completed

    def _start_connection_watcher(self) -> None:
        """启动后台检查，避免其他客户端断开设备后长期离线。"""
        self._watch_stop.clear()
        self._watcher = threading.Thread(
            target=self._maintain_connection,
            name="fake-adb-device-keepalive",
            daemon=True,
        )
        self._watcher.start()

    def _stop_connection_watcher(self) -> None:
        self._watch_stop.set()
        if self._watcher is not None:
            self._watcher.join(self.reconnect_interval + 1)
            self._watcher = None

    def _maintain_connection(self) -> None:
        """仅在设备从 adb 列表消失时重新执行 connect。"""
        while not self._watch_stop.wait(self.reconnect_interval):
            if self._device_is_registered():
                continue
            result = self._run_adb("connect", self.address, check=False)
            if result.returncode:
                message = result.stderr.strip() or result.stdout.strip()
                print(f"[ADB 重连失败] {message}", flush=True)

    def _device_is_registered(self) -> bool:
        result = self._run_adb("devices", check=False)
        if result.returncode:
            return False
        expected = f"{self.address}\tdevice"
        return any(line.startswith(expected) for line in result.stdout.splitlines())
