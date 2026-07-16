"""真实 adb daemon 与伪设备服务的生命周期封装。"""

import subprocess
import threading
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
        width: int = 1280,
        height: int = 720,
        startup_timeout: float = 5.0,
    ):
        self.adb_path = str(adb_path)
        self.startup_timeout = startup_timeout
        self.server = FakeAdbServer(backend, host, port, width, height)
        self.connect_host = connect_host or (
            "127.0.0.1" if host in {"0.0.0.0", "::"} else host
        )
        self._thread: threading.Thread | None = None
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
        except Exception:
            self.close()
            raise

    def close(self) -> None:
        """断开本伪设备并停止监听器，不会关闭共享的 adb daemon。"""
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
            [self.adb_path, *args],
            capture_output=True,
            text=True,
            check=False,
        )
        if check and completed.returncode:
            details = completed.stderr.strip() or completed.stdout.strip() or "未知错误"
            raise RuntimeError(f"adb {' '.join(args)} 失败: {details}")
        return completed
