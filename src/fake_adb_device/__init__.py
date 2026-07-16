"""可嵌入宿主程序的最小 ADB 伪设备服务。"""

from .backend import CallbackBackend, DeviceBackend, InputAction
from .session import AdbDeviceSession
from .server import FakeAdbServer

__all__ = [
    "AdbDeviceSession",
    "CallbackBackend",
    "DeviceBackend",
    "FakeAdbServer",
    "InputAction",
]
