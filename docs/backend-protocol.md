# OMNI CLI ↔ 后端协议（v1）

协议文档的唯一来源在**后端仓库**，本文件只做指引，避免两份漂移：

- 仓库内 submodule：`vendor/omni-backend/docs/protocol.md`
- 独立克隆：`<workspace>/omni-backend/docs/protocol.md`
- 线上：<https://github.com/LuckkMaker/omni-backend/blob/dev/docs/protocol.md>

该文档覆盖：

1. 服务发现（`link` / `bus` / `esp` / `motor` 各自的 `backend.json` 登记表与状态目录环境变量）；
2. 启动握手（stdout 首行 `{"port": N}`）与端口优先级；
3. 协议版本与兼容窗口（`protocol` 只增不改语义）；
4. 生命周期接口（`/api/health`、`/api/system/shutdown` 与看门狗）；
5. 流式数据契约（环形缓存 + `--since` 游标 + `--follow`）；
6. 错误约定与各服务的边界。

CLI 侧与协议相关的实现：

| 位置 | 作用 |
| --- | --- |
| `omni_cli/core/client.py` | HTTP 客户端、`BACKEND_PROTOCOL`、进程生命周期（常驻/托管） |
| `omni_cli/core/settings.py` | 服务定义（`ServiceInfo`）、登记表/状态目录/后端位置解析 |
| `omni_cli/core/autoinstall.py` | 已安装 GUI 的后端目录自动探测 |
| `omni_cli/core/runtime.py` | 域命令固定路由、跨服务 `--service`、`--managed` 限制 |
| `omni_cli/domains/*/` | 域声明与各服务的命令模块（`link`/`bus`/`esp` 已实现，`motor` 占位） |

CLI 侧的版本基线（`BACKEND_MIN_VERSION`）：link `0.8.0` / bus `0.6.0` / esp `0.1.0` /
motor `0.1.0`。低于基线只在
stderr 提示并继续执行，具体字段差异由各命令按缺失字段降级；`protocol` 仍只负责
破坏性语义变更（当前 CLI 支持的 `BACKEND_PROTOCOL = 2`；link 为 2，bus/esp/motor 为 1）。

修改协议（新增字段/路由、调整语义）时：先改后端仓库的 `docs/protocol.md` 与
`PROTOCOL_VERSION`，再同步 CLI 的 `BACKEND_PROTOCOL`。
