# OMNI CLI 优化计划（修订版）

> 状态：待评审  
> 基线版本：OMNI CLI 0.50.0  
> 修订日期：2026-11-25（替代同日草案；原稿不再维护）  
> 评审范围：先修已失真的支持声明，再用最小契约锁住现有行为，交付 `capabilities` 与
> `doctor` 两个只读入口；`bench`、`omni test` 执行器、报告、公共 SDK 与机器级租约按
> 消费者出现再启动

本文回答一个问题：**接下来哪些事值得做、按什么顺序做。** 设计细节够用即可，不追求
一次把未来三年写完。评审与排期以第 0 节为准。

## 0. 先看这一页

### 0.1 结论：做与不做

| 事项 | 结论 | 版本 | 理由 / 触发条件 |
| --- | --- | --- | --- |
| Python 3.9 支持修复（10 处 `future` import + CI 加 3.9） | 现在做 | 0.50.1（patch） | 现有声明与实际不符，属兼容性修复 |
| 契约基线（3 条代表命令 + 通用失败面） | 现在做 | 不升版 | 后续所有改动的安全网，纯测试与文档 |
| 顶层命令分组决策 | 现在做（文档） | 不升版 | 每个新命令 PR 的前置，先定归属 |
| `omni capabilities` | 现在做 | 0.51.0 | 只读、可离线交付，不依赖后端排期 |
| `omni doctor` | 现在做 | 0.51.0 | 聚合现有诊断面，成本低、收益直接 |
| `omni bench` 逻辑设备配置 | 有条件做 | 0.52.0（条件满足后） | 需要跨平台路径与第二个使用场景，见 §5 |
| `omni test` 串行执行器 | 暂缓 | 未排期 | 目前没有第二个消费者，成本最高，见 §6.1 |
| 报告 / JUnit / 证据包 | 暂缓 | 跟随执行器 | 没有执行器时没有事实来源可投影 |
| 公共 SDK | 暂缓 | 未排期 | 需要至少一个真实计划验证，见 §6.3 |
| 机器级租约 | 暂缓 | 未排期 | 进入条件不变，见 §6.4 |
| MCP | 不在本计划 | —— | 原样保留 |

### 0.2 相对原稿的修订

1. **Python 版本从“CI 缺口”升级为“当前已失真”。** 核对后确认 3.9 下 `import omni_cli.cli`
   即失败，不是“CI 没测到”这么轻；修复方式从“二选一”改为推荐保留 3.9（§4.1）。
2. **契约测试从全量快照改为三层断言。** 原稿要对 8 个命令组建 fixture/快照，后端每加
   一个字段都要改 golden；本版只锁承诺字段、通道与退出码、错误分类（§7.1）。
3. **`bench` 与 `test runner` 从主线移到“有条件 / 暂缓”。** 保留原设计要点到附录 B，
   但不再占用第一轮排期（§5、§6）。
4. **删除 `source: inferred`。** 只允许 `unknown`，避免与“不靠版本号和路由猜能力”
   自相矛盾（§4.2）。
5. **补齐四个原稿没交代的决策点：** 顶层命令分组、跨平台 bench 路径、Schema 校验方式、
   `doctor` 与 `system info` / `usb doctor` 的分工（§4.2、§4.3、§5）。
6. **每个阶段补“最小可交付”和“砍掉边界”。** 做不完时先砍什么，写清楚。
7. **首轮批次从 5 个 PR 收敛为 4 个**（§10）。

### 0.3 判定标准

- **先修错**：声明与实现不一致、CI 覆盖不到的问题，优先于任何新能力；
- **有消费者**：只做已有脚本、CI 或 skill 会直接使用的入口，不为想象中的调用方预埋；
- **可离线回归**：不依赖硬件和后端进程也能验证；
- **不加运行时依赖**：新增依赖只允许 dev/test 范围；
- **不改旧契约**：不改现有 `--json` payload、退出码和命令名。

## 1. 背景与目标

OMNI CLI 已覆盖工程配置与构建、探针、烧录、RTT、源码调试、Monitor、串口、网络、USB
抓包与 USB 回归测试。命令数量不再是主要矛盾；主要矛盾是这些能力能否被脚本、CI 和
未来的 Agent 接口稳定组合。

目标分层保持不变：

```text
用户 / CI / 未来 Agent
          │
          ├── CLI：参数解析、人类输出、退出码
          ├── test runner（暂缓）：多服务步骤编排、预检、报告
          └── 未来 MCP（不在本计划）：协议适配，不复制业务逻辑
                    │
          内部 action / result 接口（暂缓，先由 CLI 现有实现承担）
                    │
      ┌─────────────┼─────────────┐
      │             │             │
 link backend   bus backend   本地 build/config
```

本修订版只承诺四件事：

1. 已声明的 Python 支持范围真实可用，并由 CI 强制；
2. 三条代表命令的 JSON、通道、退出码和错误分类有回归测试；
3. `omni capabilities` 与 `omni doctor` 能在无副作用前提下说明环境；
4. 后续每一项较大投入都有明确的消费者触发条件，不提前建设。

## 2. 现状核对

以下结论均可由仓库内容复核，是本次排序的事实依据。

### 2.1 Python 支持现状

| 事实 | 证据 |
| --- | --- |
| 声明支持 3.9 | [pyproject.toml:10](../pyproject.toml#L10)、[requirements.md:11](requirements.md#L11) |
| CI 只测 3.10 / 3.12 | [.github/workflows/ci.yml:16](../.github/workflows/ci.yml#L16) |
| 25 个模块已加 `from __future__ import annotations` | 仓库现状 |
| 10 个模块没有该 import，却使用 PEP 604 注解 | 见下表 |

| 模块 | 行号 |
| --- | --- |
| `omni_cli/client.py` | 127 |
| `omni_cli/runtime.py` | 58 |
| `omni_cli/formatting.py` | 22、219 |
| `omni_cli/util.py` | 7、89、113 |
| `omni_cli/commands/_stream.py` | 71、72 |
| `omni_cli/commands/debug.py` | 1118、1144、1168 |
| `omni_cli/commands/file.py` | 39 |
| `omni_cli/commands/flash.py` | 13 |
| `omni_cli/commands/monitor.py` | 276 |
| `omni_cli/commands/pack.py` | 44 |

3.9 下注解在函数/模块定义时求值，`dict | None` 会抛 `TypeError`，因此 `import
omni_cli.cli` 直接失败。CI 的 `compileall` 只编译不执行，三个作业都不会发现这个问题。
`docs/requirements.md` 的“≥ 3.9”现在是错误承诺。

### 2.2 运行时分发

- [`runtime.run_command`](../omni_cli/runtime.py#L82) 一次只解析一个服务，命令组到
  服务的映射在 [`COMMAND_SERVICE`](../omni_cli/runtime.py#L20)。
- 跨 link / bus / 本地的计划编排需要独立的执行上下文，不能复用它；原稿的设计要点保留在
  附录 B，等执行器立项时再落地。
- 现有命令都是短进程；串口、RTT 等会话状态在后端，因此“清理”必须显式调用后端接口，
  不能依赖进程退出。

### 2.3 测试与依赖

- 测试是脚本式，共 120 个 `test_*` 函数，统一 `python tests/test_*.py` 执行，没有 pytest
  门禁；[`tests/support.py:61`](../tests/support.py#L61) 明确写了“脚本式测试没有 pytest.skip”。
- 进程内替身已存在：`tests/test_cli_fixes.py` 有 `StubClient` / `SimpleNamespace` 模式，
  可直接用于契约测试，不必新起 HTTP 服务。
- 运行时依赖只有 `kconfiglib` 与 `PyYAML`；`client.py` 明确保持“零第三方依赖”。
- CI 同时跑 `windows-latest` 与 `ubuntu-latest`，两条路径都要能过。

### 2.4 已有诊断与回归面

| 入口 | 位置 | 定位 |
| --- | --- | --- |
| `omni system info` | [system.py:14](../omni_cli/commands/system.py#L14) | 后端/数据库/Python/pyOCD 原始信息 |
| `omni backend status` / `list` | [backend.py:38](../omni_cli/commands/backend.py#L38)、[backend.py:43](../omni_cli/commands/backend.py#L43) | 服务运行状态 |
| `omni usb doctor` | [usb.py:2261](../omni_cli/commands/usb.py#L2261) | USB 专项环境诊断（USBPcap / 管理员 / WinUSB） |
| `omni usb test run` | [usb.py](../omni_cli/commands/usb.py) | 已有回归用例执行与 JUnit 输出 |

新增的 `capabilities` / `doctor` 必须说明与这四者的关系，不能变成第四、第五个互不相干的
诊断入口。

## 3. 设计原则

### 3.1 兼容优先

- 不一次性改写现有 `--json`；不改变已有退出码；不删除或重命名现有命令；
- 新结果模型先用于新命令；
- 后端新增字段保持向后兼容，旧客户端忽略未知字段。

### 3.2 一个能力只有一个实现

CLI、未来的 test runner 与 MCP 必须复用同一服务实现。禁止：

```text
MCP → subprocess omni.exe → 解析终端文本
```

也禁止 runner 重新实现烧录、串口或 USB 协议。

### 3.3 人类输出与机器结果分离

- 新命令内部不打印 stdout/stderr，返回结构化结果；
- CLI renderer 负责中文文本、表格与提示；
- `--json` 模式下 stdout 始终只包含 JSON，警告走 stderr 或字段。

### 3.4 预检先于副作用

需要在线信息的检查分两类：

- offline check：只校验 Schema、路径和静态关系；
- live resolve：只读解析设备和后端能力，不执行硬件写操作。

预检阶段不得启动托管后端、连接目标、打开串口、复位或烧录、修改 bench 配置。

### 3.5 明确真实保证

无法确认时返回 `unknown` 或 `not_supported`，不静默降级，不按版本号假设支持，不声称
尚未实现的独占语义。

### 3.6 声明必须可执行

**文档里写出的支持范围（Python 版本、OS、后端最低版本、命令可用性）必须由 CI 或测试
强制；否则视为文档缺陷，与代码 bug 同级处理。** 本节直接来自 §2.1 的教训。

## 4. 现在做

### 4.1 阶段 A：修复 Python 支持声明（0.50.1）

#### 目标

让 `requires-python = ">=3.9"` 成为真话，并防止回退。

#### 决策

| 方案 | 成本 | 影响 | 结论 |
| --- | --- | --- | --- |
| A. 保留 3.9：补 10 处 `future` import + CI 加 3.9 | 约 10 行 + 每 OS 1 个作业 | 无用户可见变化 | **推荐** |
| B. 提高到 3.10：删 3.9 声明 + CI 去掉 3.9 | 文档与版本改动 | 对 3.9 用户是破坏性安装变化，按 minor 发布 | 备选 |

推荐 A 的理由：3.9 的失败是**声明失真**，不是“不支持”；补 import 是机械修复，按
AGENTS 属兼容性修复，patch 版本即可。B 的收益只是省掉一条 import 约束，却要付出一次
minor 和一次支持面收缩。若后续出现仅 3.10+ 可用的依赖，再单独评估 B。

#### 工作项

1. 给 §2.1 表中 10 个模块补 `from __future__ import annotations`（放在模块 docstring 之后）；
2. CI matrix 增加 `"3.9"`，保留 Windows 与 Ubuntu 两个 OS；
3. 新增 `tests/test_python_compat.py`：用 `ast` 扫描 `omni_cli/`，发现“缺少 future
   import 且注解里出现 `BinOp(BitOr)`”即失败，并同时拦截 3.10+ 才有的语法（`match`、
   `except*`）；
4. 升版本到 `0.50.1`，按 AGENTS 同步 `docs/changelog.md`、README 版本行、
   `skills/omni-cli/SKILL.md` 版本表与 `omni_runner.py` 适配说明；
5. 在 `docs/requirements.md` 的 Python 一行补一句“由 CI 3.9 job 强制”。

#### 不做

- 不重写类型注解风格（不把 `X | Y` 改成 `Optional[X]`）；
- 不引入 mypy / ruff 作为门禁；
- 不改任何命令行为。

#### 验收

- 3.9 / 3.10 / 3.12 × Windows / Ubuntu 全部通过；
- 3.9 下 `python -m omni_cli --version` 与 `python -c "import omni_cli.cli"` 成功；
- 故意删掉一个 `future` import，`tests/test_python_compat.py` 能报错（做一次变异验证）；
- `omni -h` 输出与 0.50.0 逐字节一致。

#### 最小可交付 / 砍掉边界

- 最小：10 处 import + CI 3.9 + watcher 测试。
- 砍掉：`match` / `except*` 的拦截可以后补，不阻塞发布；Ubuntu 3.9 job 若 runner 不
  提供预编译包，先只保留 Windows 3.9 job，并在 changelog 注明。

### 4.2 阶段 B：`capabilities` 与 `doctor`（0.51.0）

#### 目标

让调用方在执行前知道本机、CLI 和后端实际支持什么，并得到无副作用的诊断；两者都只读。

#### B1 `omni capabilities`

命令面：

```text
omni capabilities
omni capabilities --json
omni capabilities --service link|bus
```

输出结构（`--json`）：

```json
{
  "schema_version": 1,
  "cli": {"version": "0.51.0", "python": "3.11.6", "test_plan_schema": []},
  "local": {
    "build": {"cmake": {"available": true, "version": "3.28.1"}},
    "config": {"kconfig": true},
    "toolchain": {"source": "PATH"}
  },
  "services": {
    "link": {"source": "declared", "protocol": 1, "capabilities": {}},
    "bus": {"source": "unknown", "reason": "backend_too_old"}
  }
}
```

约束：

- `source` 只允许 `declared`（后端显式返回）与 `unknown`（后端未提供 / 不可达）；
  **不实现 `inferred`**，不从路由或版本号推断；
- 默认不启动托管后端、不写文件、不打开串口；后端不可达不是命令失败，写入 `unknown`；
- 本地段（build/config/toolchain）先做，保证后端未升级时命令仍然有用；
- 能力标识使用版本化 ID（附录 A），与协议版本分开。

#### B2 `omni doctor`

命令面：

```text
omni doctor
omni doctor --json
omni doctor --service link|bus
omni doctor --strict
```

检查项以注册表实现，每项至少包含：

```json
{
  "id": "backend.link.reachable",
  "status": "ok|warn|fail|unknown",
  "summary": "link 后端可达",
  "remediation": "omni backend start link",
  "command": "omni backend status link"
}
```

第一版检查项（只读）：

1. CLI 与 Python 版本；
2. 状态目录可读写；
3. link / bus 发现状态（可达 / 未启动 / 端口监听但无响应）；
4. 协议与能力兼容性（只读，缺失记 `unknown`，不试错）；
5. 后端来源（GUI 托管 / CLI 常驻 / 手动启动 / 未知）；
6. 复用 `omni usb doctor` 的结论摘要（保留其原始入口）；
7. `system info` 已有且可直接复用的字段。

行为约束：

- 默认不启动 managed backend、不连接目标、不复位、不打开串口；探针/串口只读枚举放在
  第一版之后；
- 普通模式只在 CLI 自身无法完成检查时返回非零（例如状态目录不可写）；
- `--strict` 在任一 `fail` 时返回 1；`warn` / `unknown` 不导致失败；
- `--json` 下 stdout 只有 JSON；
- 每个失败项都必须给出可复制执行的 `remediation`。

#### 与现有入口的分工

| 入口 | 负责 |
| --- | --- |
| `system info` | 原始信息，不做判断，保持现状 |
| `backend status` / `list` | 单点运行状态，保持现状 |
| `usb doctor` | USB 专项，保持现状 |
| `doctor` | 聚合上述结论并给出“下一步做什么”，不新增事实来源 |

#### 验收

- 缺 backend、旧 backend、新 backend 三种情况都有 fixture 或 stub 覆盖；
- `doctor` 默认运行不产生硬件副作用（可用“后端不启动时仍能完成本地检查”验证）；
- 每个检查项有稳定 `id`、`status`、`summary`、`remediation`；
- `--json` stdout 无污染；
- 帮助、README、skill、测试、版本、changelog 同步（§8）。

#### 最小可交付 / 砍掉边界

- 最小：`capabilities` 的本地段 + link/bus 的 `unknown`；`doctor` 的 1–3 项检查。
- 砍掉（可后补）：探针/串口只读枚举、toolchain 版本探测、USBPcap 管理员状态；后端
  `capabilities` 正式协议等后端仓库就绪后再接，CLI 先按 `unknown` 工作。

### 4.3 阶段 C：命令面与文档收敛（不升版）

#### C1 顶层命令分组

AGENTS 只允许 `Backend` / `Debug & Flash` / `Project Build` / `Serial / Network / USB`
加兜底 `Other`，不新造标题。本次决策：

| 命令 | 归属 | 说明 |
| --- | --- | --- |
| `capabilities` | `Backend` | 与 `backend` 同属“后端与环境”，先扩这组的语义 |
| `doctor` | `Backend` | 同上 |
| `bench`（若做） | `Other` | 设备选择配置，暂不新造分组 |
| `test`（若做） | `Other` | 计划编排，暂不新造分组 |

落地时必须同步：`cli.py` 的 `COMMAND_CATEGORIES`、README 命令表、`tests/test_serial_cli.py`
的分组断言。若评审认为 `Backend` 不宜承载诊断，则四个命令全部落 `Other`，不留中间态。

#### C2 诊断入口说明

在 README 增加一小节“该看哪个诊断命令”，用一句话区分 `system info`、`backend status`、
`doctor`、`usb doctor`，并给出典型场景。这是 §4.2 分工表的用户侧投影。

#### C3 契约文档

`docs/command-contracts.md` 成为命令变更的必读文件；新增或修改命令时，先改契约再改代码，
PR 描述里引用契约段落。

## 5. 有条件做：逻辑 bench 配置（0.52.0）

### 5.1 进入条件

满足任一项再启动：

- 同一台机器上需要在两组以上设备组合之间反复切换；
- 第二个人或 CI 需要复用同一套设备选择；
- 出现“COM 口变化导致计划跑错设备”的真实事故。

不满足时，保持“命令里显式写 `--uid` / 端口”的现状。

### 5.2 最小形态

只做只读命令：

```text
omni bench list
omni bench show NAME
omni bench check NAME
omni bench check NAME --live
```

`create` / `adopt`（写文件）推迟到只读形态被真实使用之后再评估。

### 5.3 配置位置与优先级

固定为：

1. `--bench-file` 显式路径；
2. `--bench NAME` 的用户级配置；
3. `OMNI_BENCH` 环境变量；
4. 项目声明的逻辑 bench 名称；
5. 不自动选择。

用户级目录：

```text
Windows: %LOCALAPPDATA%\OMNI\benches\
其他:    $XDG_CONFIG_HOME/omni/benches/（未设置时 ~/.config/omni/benches/）
```

CI 在 Linux 上跑，必须有非 Windows 路径；否则阶段验收无法执行。找不到配置时明确报错并
打印两个候选目录，不猜测。

### 5.4 设计约束

- 配置只保存别名、选择条件与拓扑；不保存 session、运行目录、密码、临时端口；
- 优先保存稳定身份：probe UID、USB serial、VID/PID + interface；
- COM 口与 USB `bus.device` 是运行时解析结果，不持久化；
- 匹配到多个设备返回 `device_ambiguous`，不取第一个；
- `resource_id` 只表达同一物理板的拓扑关系，不构成机器级锁；
- Schema 在根和各对象上 `additionalProperties: false`；
- 校验用手写校验器（字段白名单 + 类型 + 范围），**不引入 `jsonschema` 作为运行时依赖**；
  测试可用 dev 依赖做交叉验证，但 `pip install omni-cli` 的依赖列表不变。

### 5.5 验收

- 同一份计划能在两份 bench 配置上解析；
- COM 口变化后能通过稳定身份找到新端口；
- 设备歧义不会静默选择；
- 配置错误返回完整字段路径；
- 配置文件不包含运行时状态；
- Windows 与 Linux 的默认目录都有测试覆盖。

## 6. 暂缓项与触发条件

### 6.1 `omni test` 串行执行器

**触发条件**（满足任一项）：

- 出现第二个真实消费者：CI 需要一个固定的 build → flash → serial/RTT 闭环，或
  `omni-mcp` 正式立项；
- 现有 `omni usb test` + PowerShell 脚本的组合在一次真实故障中暴露了无法绕过的编排缺陷。

**暂缓理由**：这是整份计划里最贵的一块（新计划格式、执行上下文、双客户端、取消与清理、
报告、JUnit），而当前没有独立证据表明脚本 + 现有 `usb test` 不够用。

**启动后的第一版边界**：只做单进程串行计划；报告标 `exclusivity: process_local`；不做
`status` / `stop`；动作集合与预检项沿用附录 B，不扩大。

### 6.2 报告、JUnit 与证据

跟随 §6.1。启动时先实现最小报告并冻结字段集合，再谈证据包、保留策略与脱敏导出。
报告是事实来源，JUnit 只做投影。

### 6.3 公共 SDK

触发条件：

- 至少一个真实计划完成 build → flash → serial 闭环；
- 出现第二个调用方（MCP、第三方脚本或另一个仓库）需要复用 action；
- 明确 import 路径、兼容政策与 Python 最低版本。

在此之前只保留内部接口，不承诺 `omni_cli.sdk.*` 存在。

### 6.4 机器级租约

进入条件保持原样：并行运行、GUI/CLI 互斥、多 Agent 共用机器、远程共享 bench、CI 设备
调度，任一成立才启动。在此之前维持串行与 `process_local` 标注，不建设半套锁。

## 7. 测试策略

### 7.1 契约测试三层

只覆盖 3 条代表命令与通用失败面，不锁全量 payload：

| 层 | 断言 | 失败含义 |
| --- | --- | --- |
| L1 字段 | 承诺字段存在且类型正确；新增字段只警告不失败 | 破坏脚本兼容 |
| L2 通道 | stdout / stderr 分流；`--json` 下 stdout 纯 JSON；退出码 | 破坏管道与 CI |
| L3 错误 | `ApiError.kind` → 提示前缀与退出码；`错误:` 走 stderr | 破坏排错路径 |

代表命令：

- `build --json`（本地，含 `footprint` 字段集合）；
- `flash program`（link，成功字段 + 失败路径）；
- `serial read`（bus，游标字段、超时与关闭后读取）。

通用失败面：后端未启动、端口监听但 HTTP 超时、HTTP 业务错误、非 JSON 响应、文件不存在、
参数错误、Ctrl+C。实现用现有 `StubClient` / `FakeStdout` 模式；Ctrl+C 与真实僵死后端
归入实机或手动用例。

### 7.2 契约文档

`docs/command-contracts.md` 每条命令记录：服务路由、是否接触硬件、是否改状态、默认超时、
成功 JSON 的承诺字段、失败行为、stdout/stderr、退出码、cancel 能力、后端最低要求。

### 7.3 集成与实机

- 进程内替身优先；只有验证服务发现、HTTP 超时这类协议层行为时，才用标准库
  `http.server` 起本地假后端，不引入新依赖；
- 实机闭环（build → flash → serial banner、Ctrl+C 清理、旧后端降级）不进入默认离线回归，
  用环境变量或 bench 标记启用。

### 7.4 每次改动

```powershell
python -m omni_cli -h
python -m omni_cli flash -h
python tests/test_serial_cli.py
Get-ChildItem tests\test_*.py | ForEach-Object { python $_.FullName }
```

帮助、命令、选项、输出或能力变化时，按 §8 同步。

## 8. 发布与文档规则

### 8.1 版本

| 改动 | 版本 |
| --- | --- |
| Python 3.9 修复、错误提示修正等兼容性修复 | patch |
| 新增 `capabilities` / `doctor` / `bench` / `test`、新增选项、新输出 Schema | minor |
| 仅测试、文档、内部重构 | 不升版 |

### 8.2 同一发布必须同步

- `omni_cli/__init__.py`；
- `docs/changelog.md`；
- README 顶部版本行与命令表；
- `skills/omni-cli/SKILL.md` 的 description、版本表和示例；
- `skills/omni-cli/scripts/omni_runner.py` 适配说明；
- 对应 `tests/test_*_cli.py`。

### 8.3 后端协议变更

先改后端仓库的协议文档与能力 Schema，再更新 CLI 与兼容 fixture，最后在
`docs/backend-protocol.md` 记录旧后端的降级表现。CLI 不得先假设后端能力。

## 9. 风险与控制

| 风险 | 影响 | 控制措施 |
| --- | --- | --- |
| 支持声明与实现不一致 | 安装后直接失败 | §4.1 修复 + CI 强制 + §3.6 原则 |
| 契约测试锁全量 payload | 每次发布都要改 golden | 只锁承诺字段、通道、错误分类 |
| `capabilities` 依赖后端排期 | CLI 版本空转 | 本地段先做；后端缺失记 `unknown` |
| `doctor` 变成第五个诊断入口 | 用户不知道看哪个 | 聚合现有结论并给 `remediation`，不新增事实来源 |
| 从路由/版本猜能力 | 误报可用，执行时才失败 | 只允许 `declared` / `unknown` |
| 提前做 test runner | 大投入、结构返工 | 触发条件 + 第一版边界（§6.1） |
| 跨平台路径只写 Windows | Linux CI 无法验收 | bench 路径双平台，测试覆盖 |
| Schema 校验引入运行时依赖 | 违反零依赖约束 | 手写校验器，dev 依赖不进安装包 |
| 命令面膨胀 | 帮助可读性下降 | 先定分组，新增命令必须一句话帮助 |
| 运行日志无限增长（执行器启动后） | 占满磁盘 | 大小、数量与保留上限，进入执行器阶段再落地 |

## 10. 首轮批次

### PR A1：Python 兼容性修复（0.50.1）

- 10 处 `future` import；
- CI 增加 3.9；
- `tests/test_python_compat.py`；
- changelog、README、skill、版本同步。

### PR A2：契约基线与文档（不升版）

- `docs/command-contracts.md`（3 条命令 + 通用失败面）；
- 契约测试三层断言；
- README 增补“该看哪个诊断命令”的一节。

### PR B1：`omni capabilities`（0.51.0）

- 本地能力 + 后端 `declared` / `unknown`；
- 分组、帮助、JSON、测试同步。

### PR B2：`omni doctor`（0.51.0）

- 检查注册表与第 1–3 项检查；
- 聚合 `system info` / `usb doctor` 结论；
- 版本、README、skill、changelog、测试同步。

A1 与 A2 可以并行；B1 依赖 A2 的契约文档；B2 依赖 B1 的能力模型。

## 11. 明确不做

- MCP server 与 Agent host 自动配置；
- 远程共享实验台、LAN HTTP 服务、多用户认证、分布式队列；
- 完整权限策略与防篡改审计链；
- 重写 link / bus 后端；
- 删除或重命名现有命令；
- 全局替换现有 `--json` 结构；
- 没有强制执行能力的“伪租约”；
- 为现有命令补全量 golden 快照。

## 12. 完成标准

本修订版完成（可进入下一轮评审）的条件：

1. 3.9 / 3.10 / 3.12 全部通过，声明与 CI 一致；
2. 3 条代表命令的契约测试与文档就位；
3. `capabilities` 在旧后端下能给出 `unknown` 且命令成功；
4. `doctor` 默认无硬件副作用，`--strict` 行为符合定义；
5. 现有命令、`usb test` 与 JSON 兼容性未被破坏；
6. README、skill、changelog、版本同步完成。

后续触发条件满足后，再按 §6 的顺序追加执行器、报告、SDK 与租约，并单独修订本文。

## 附录 A：能力标识（暂缓到后端协议就绪）

版本化 ID，与协议版本分开：

```text
flash.program@1
flash.cancel@1
serial.cursor-read@1
serial.record@1
rtt.cursor-read@1
usb.test-case@1
build.cmake@1
```

协议版本说明传输与兼容窗口；能力标识说明实际功能。后端协议允许新增路由而不改变既有语义，
因此两者必须分开。

## 附录 B：执行器设计要点（暂缓，触发后使用）

保留原稿中被验证过的设计，避免重复讨论：

- **上下文**：`PlanContext` 持有 `link` / `bus` 客户端、`local` 执行器、`ResolvedBench`、
  取消令牌；仅在步骤需要时连接对应后端；不复用 argparse Namespace 作为动作输入。
- **结果**：`ActionResult` 至少包含 `ok`、`error_type`、`summary`、`data`、`warnings`、
  起止时间、`duration_ms`、`hardware_contacted`、`state_changed`、`retry_safe`。
- **预检**：YAML 重复键、Schema、版本、未知字段、step ID 唯一、逻辑设备存在、动作与
  设备类型匹配、能力与动作版本、文件范围、会话顺序、步骤数上限、超时上限、估算最长
  运行时间。
- **清理顺序**：停止本次启动的调试/RTT → 关闭本次打开的串口/网络/USB 会话 → 记录无法
  确认的清理 → 写最终报告 → 停止本次启动的 managed backend → 返回稳定退出码。
- **取消**：第一版仅前台执行，Ctrl+C 进入统一清理；不做 `status` / `stop`。
- **v1 不支持**：任意 shell、任意表达式、DAG、并行、条件分支、通用 retry、无限循环、
  raw commander、计划内修改 bench、计划内扩权、远程 URL artifact。

## 附录 C：最小报告字段（暂缓，随执行器）

```json
{
  "schema_version": 1,
  "run_id": "...",
  "verdict": "passed",
  "exclusivity": "process_local",
  "plan": {"path": "...", "sha256": "..."},
  "bench": {"name": "...", "sha256": "..."},
  "environment": {"cli_version": "...", "backends": {}},
  "steps": [],
  "cleanup": {"ok": true, "actions": []}
}
```

物理设备身份默认脱敏，只保存逻辑设备名与配置摘要。字段集合在启动执行器时冻结，之后只
允许新增字段。
