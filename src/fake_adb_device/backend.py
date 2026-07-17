"""伪设备与宿主程序之间的回调接口。"""

from dataclasses import dataclass
from typing import Callable, Literal, Protocol


@dataclass(frozen=True)
class InputAction:
    """由 ADB 输入命令转换得到的宿主程序动作。"""

    kind: Literal["tap", "swipe", "keyevent", "text"]
    start_x: int | None = None
    start_y: int | None = None
    end_x: int | None = None
    end_y: int | None = None
    duration_ms: int = 0
    value: str | None = None


@dataclass(frozen=True)
class AppLaunchRequest:
    """由 ``am start`` 或 ``monkey`` 触发的 Android 包启动请求。"""

    package_name: str
    command: str


class DeviceBackend(Protocol):
    """伪设备所需的最小宿主能力。"""

    def screencap(self) -> bytes:
        """返回当前画面的 PNG 字节。"""

    def dispatch_input(self, action: InputAction) -> None:
        """接收一次点击或拖动动作。"""


class AppLaunchBackend(Protocol):
    """可选的应用启动回调接口。"""

    def dispatch_app_launch(self, request: AppLaunchRequest) -> None:
        """接收 Android 包启动请求。"""


class CallbackBackend:
    """将普通 Python 回调适配为伪设备后端。"""

    def __init__(
        self,
        screenshot_provider: Callable[[], bytes],
        input_handler: Callable[[InputAction], None],
    ):
        self._screenshot_provider = screenshot_provider
        self._input_handler = input_handler

    def screencap(self) -> bytes:
        """从宿主截图回调中取得 PNG 字节。"""
        screenshot = self._screenshot_provider()
        if not isinstance(screenshot, bytes) or not screenshot:
            raise ValueError("截图回调必须返回非空 bytes")
        return screenshot

    def dispatch_input(self, action: InputAction) -> None:
        """将输入动作交给宿主回调。"""
        self._input_handler(action)
