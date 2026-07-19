# fake-adb-device 命令说明

本文记录当前伪设备接受的 ADB 服务和 shell/exec 命令，以及客户端收到的响应。所有客户端请求都会在执行 `run.py` 的终端中输出审计记录。

## 终端输出

| 前缀 | 含义 |
| --- | --- |
| `[ADB 连接]` | 客户端连接、断开等传输状态。 |
| `[ADB 命令]` | 收到的完整 shell、exec 或 exec-out 命令。 |
| `[ADB 成功]` | 截图、输入转交或包启动成功。 |
| `[ADB 未知]` | 未实现的 shell 命令或 ADB 服务，已返回兼容响应。 |
| `[ADB 错误]` | 空命令、格式错误输入或处理异常；服务不会退出。 |
| `[ADB Sync]` | 文件同步通道的 `STAT`、`SEND`、`DATA`、`DONE`、`RECV` 或 `QUIT` 操作。 |

## ADB 服务

| 服务 | 行为 | 客户端响应 |
| --- | --- | --- |
| `shell:<命令>` | 执行命令并返回标准输出。 | 见下表。 |
| `exec:<命令>` | 与 `shell:` 相同，不包装 shell。 | 见下表。 |
| `exec-out:<命令>` | 与 `shell:` 相同，适合获取二进制 PNG。 | 见下表。 |
| `shell:cat` | 保持连接，供 MaaFramework 作为控制器状态监视器使用。 | 返回 `OKAY`，直到客户端关闭。 |
| `sync:` | 支持文件系统探测和可安全失败的 push/pull。 | `STAT` 返回不存在；push/pull 返回 `FAIL fake-adb-device has no Android filesystem`。 |
| 其他服务 | 例如未实现的 `root:`、`tcp:`。 | 返回 `OKAY` 后关闭流，并记录“未知”。 |

## Shell 与 Exec 命令

| 命令 | 行为 | 标准输出/结果 |
| --- | --- | --- |
| `screencap -p` | 调用宿主 `screencap()` 回调。 | 原始 PNG 二进制字节。 |
| `input tap X Y` | 转交 `InputAction("tap", X, Y)`。 | 空输出，表示 Android `input` 成功。 |
| `input swipe X1 Y1 X2 Y2 [毫秒]` | 转交 `InputAction("swipe", ...)`；未给时长时为 `200`。 | 空输出。 |
| `input keyevent 键值` | 转交 `InputAction("keyevent", value=键值)`。 | 空输出。 |
| `input text 文本` | 转交 `InputAction("text", value=文本)`；`%s` 转为空格。 | 空输出。 |
| 格式错误的 `input` | 记录错误，不向宿主转交。 | 空输出，连接保持。 |
| `am start -n 包名/活动` | 识别包名并调用可选 `dispatch_app_launch()`。 | `Starting: Intent { cmp=包名/.MainActivity }`。 |
| `monkey -p 包名 ...` | 同上。 | `Starting: Intent { cmp=包名/.MainActivity }`。 |
| `wm size` | 返回伪设备逻辑分辨率。 | `Physical size: 宽x高`。 |
| `wm density` | 返回固定密度。 | `Physical density: 320`。 |
| `getprop ro.build.version.release` | Android 版本探测。 | `11`。 |
| `getprop ro.build.version.sdk` | Android SDK 探测。 | `30`。 |
| `getprop ro.product.cpu.abi` | CPU ABI 探测。 | `x86_64`。 |
| 其他 `getprop` | 未定义属性。 | 空行。 |
| `settings ... android_id` | Android ID 探测。 | `0123456789abcdef`。 |
| 其他 `settings` | 未定义设置。 | 空行。 |
| `pm path 包名` | 伪造安装包路径。 | `package:/data/app/包名/base.apk`。 |
| `echo 内容` | 回显参数。 | `内容` 后跟换行。 |
| 其他命令 | 记录“未知”。 | 单个换行，连接保持。 |

## 文件同步命令

伪设备没有 Android 文件系统，因此不会写入或读取主机文件。

| Sync 请求 | 响应 |
| --- | --- |
| `STAT` | 返回模式、大小、时间均为 `0`，表示目标不存在。 |
| `SEND` / `DATA` / `DONE` | 在 `DONE` 时返回 `FAIL fake-adb-device has no Android filesystem` 并关闭流。 |
| `RECV` | 立即返回同样的 `FAIL` 并关闭流。 |
| `QUIT` | 正常关闭 Sync 流。 |
| 未知 Sync 请求 | 记录错误并停止处理当前数据包，不会终止整个设备服务。 |

## 限制

本项目不是完整 `adbd`。不支持 APK 安装、真实文件系统、端口转发、ADB 认证和 MaaTouch/minitouch。局域网模式默认关闭，启用后任何可访问该端口的客户端都可发送上述命令。
