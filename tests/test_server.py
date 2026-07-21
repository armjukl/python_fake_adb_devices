import importlib.util
import os
import unittest
from pathlib import Path
from unittest.mock import patch

from fake_adb_device import CallbackBackend, FakeAdbServer
from fake_adb_device.session import AdbDeviceSession


PNG = b"\x89PNG\r\n\x1a\nminimal"
_RUN_SPEC = importlib.util.spec_from_file_location("fake_adb_device_run", Path(__file__).parents[1] / "run.py")
assert _RUN_SPEC and _RUN_SPEC.loader
RUN = importlib.util.module_from_spec(_RUN_SPEC)
_RUN_SPEC.loader.exec_module(RUN)


class FakeAdbServerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.actions = []
        self.reports = []
        backend = CallbackBackend(lambda: PNG, self.actions.append)
        self.server = FakeAdbServer(backend, command_reporter=lambda category, message: self.reports.append((category, message)))

    def test_common_maafw_commands_are_handled(self) -> None:
        self.assertEqual(self.server.execute_command("wm size"), b"Physical size: 1280x720\n")
        self.assertEqual(self.server.execute_command("getprop ro.product.cpu.abi"), b"x86_64\n")
        self.assertEqual(self.server.execute_command("getprop ro.product.brand"), b"FakeAdbDevice\n")
        self.assertEqual(
            self.server.execute_command("getprop | grep ro.product.brand"),
            b"[ro.product.brand]: [FakeAdbDevice]\n",
        )
        self.assertEqual(self.server.execute_command("getprop sys.tencent.imei"), b"")
        self.assertEqual(self.server.execute_command("pm path com.example.game"), b"package:/data/app/com.example.game/base.apk\n")
        self.assertEqual(self.server.execute_command("input tap 4 5"), b"")
        self.assertEqual(self.server.execute_command("input keyevent 4"), b"")
        self.assertEqual(self.server.execute_command("input text hello%sworld"), b"")
        self.assertEqual([action.kind for action in self.actions], ["tap", "keyevent", "text"])

    def test_unknown_and_malformed_commands_are_reported_without_crashing(self) -> None:
        self.assertEqual(self.server.execute_command("unsupported-command --bad"), b"\n")
        self.assertEqual(self.server.execute_command("input tap invalid 5"), b"")
        self.assertTrue(any(category == "未知" for category, _ in self.reports))
        self.assertTrue(any(category == "错误" for category, _ in self.reports))

    def test_environment_value_parsers_and_disabled_reconnect_default(self) -> None:
        with patch.dict(os.environ, {"FAKE_ADB_DEVICE_ALLOW_LAN": "yes", "FAKE_ADB_DEVICE_PORT": "0"}, clear=False):
            self.assertTrue(RUN._env_bool("FAKE_ADB_DEVICE_ALLOW_LAN"))
            self.assertEqual(RUN._env_port("FAKE_ADB_DEVICE_PORT", 5555, allow_zero=True), 0)
        session = AdbDeviceSession(CallbackBackend(lambda: PNG, lambda _action: None), port=0)
        self.assertEqual(session.reconnect_interval, 0)
        self.assertIsNone(session._watcher)
        with self.assertRaises(ValueError):
            AdbDeviceSession(CallbackBackend(lambda: PNG, lambda _action: None), adb_daemon_port=0)


if __name__ == "__main__":
    unittest.main()
