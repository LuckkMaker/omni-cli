# AGENTS.md

本仓库是 `omni`（OMNI 元工具链）命令行工具。README 面向用户，本文件写给在这个仓库里
改代码的 agent：**动 CLI 之前先读「CLI 呈现规范」，改完按「改完要跑」验证，能力有变按
「能力变更要同步 skill」更新手册，并按「版本号」升版本。**

- 用户文档 / 命令参考：`README.md`
- 版本历史：`docs/changelog.md`
- 后端协议：`docs/backend-protocol.md`
- 增量重构方法：`.agents/skills/incremental-refactor-coaching/SKILL.md`
- Git 流程：`.agents/skills/git-workflow/SKILL.md`（`main` 只接受 PR；新工作从最新 `main` 创建 feature 分支，`dev` 已废弃）

## CLI 呈现规范

`omni` 的终端呈现向 `python -h`、`pip -h` 这类成熟命令行工具看齐：**靠排版和文字表达，
不靠颜色和装饰符号。**

### 帮助输出

- **不加颜色**：`omni -h` 及各级子命令帮助都不输出 ANSI 转义；不要在帮助渲染里引入
  `Palette` / `color_enabled`。颜色只属于 `omni build --color` 这类显式开关控制的输出。
- **不加装饰符号**：不用 `▍`、`›`、`✓`、`✗`、`·`、`⏳` 之类符号表达层级或状态；
  层级用缩进表达，状态用文字表达。
- **分组标题、栏目标题用英文**：`commands:`、`options:`（argparse 自带）、`Examples:`；
  分组名为 `Backend` / `Debug & Flash` / `Project Build` / `Serial / Network / USB`，
  未归类命令落到 `Other`。命令描述、提示与错误保持中文。
- **示例块逐行**：带 `epilog` 示例的 parser 必须传
  `formatter_class=argparse.RawDescriptionHelpFormatter`，否则 argparse 会把多行示例
  压成一段。
- **排版**：命令名按最长名字对齐；帮助文本按终端显示宽度折行（CJK 记 2 列），续行对齐到
  帮助列；中文禁则（`）` 不落行首、`（` 不留行尾）。
- **树形数据视图**例外：`usb list --all` 这类树形数据可以用 `├──` / `└──` / `│` 画层级；
  帮助输出仍只用缩进，不加符号。
- **实现位置**：分组数据在 `omni_cli/cli.py` 的 `COMMAND_CATEGORIES`
  （`(英文组名, 命令名元组)`），排版在 `_CategorizedHelpParser`。不要为分组去改写
  argparse 私有的 `_choices_actions`。

### 帮助文案

- 一条命令一句话：`动词 + 对象（补充说明）`，结尾不加句号，中文用全角括号。
- 术语统一：`默认`（不写「缺省」）、`列出`（不写「枚举」，USB enumeration 例外）、
  `烧录`、`探针`、`目标`、`会话`、`后端`。
- 默认值写成 `（默认 X）`；全局细节（例如 `--timeout` 的分档默认值）只写在对应选项的
  help 里，不要在每条子命令的一句话帮助里重复。
- 跨命令差异（如 `flash reset` 与 `debug reset` 默认值相反）用半句交代，完整说明放 README。

### 提示与进度

- 提示 / 警告 / 错误用纯文本前缀 `提示:` / `警告:` / `错误:`；错误与警告走 stderr。
  跟结果一起读的说明性提示（如 `pack list` 的缺失文件提示）可以留在 stdout，但
  `--json` 模式下 stdout 必须只有 JSON。
- 进度只在 TTY（`stream.isatty()`）里用 `\r` 原地刷新；管道、重定向、CI 下不输出。
- 退出码沿用 README「退出码约定」，不要为了排版改变退出码。

## 改完要跑

```powershell
python -B -m omni_cli -h           # 顶层分组与对齐
python -B -m omni_cli flash -h     # Flash 子命令帮助（argparse 原生排版）
python -B tests/test_serial_cli.py # 帮助分组 / 渲染断言

# 全部离线回归（无需硬件与后端）
Get-ChildItem tests\test_*.py | ForEach-Object { python -B $_.FullName }
```

- 帮助文案或分组有变动：同步 `tests/test_serial_cli.py` 的断言和 README 命令表。
- 命令、选项或输出格式有变动：按「能力变更要同步 skill」更新 `skills/omni-cli/SKILL.md`。
- 版本历史只写 `docs/changelog.md`；README 里只留一行指针。

## 能力变更要同步 skill

`skills/omni-cli/SKILL.md` 是随 CLI 一起发布的 agent 操作手册，能力变了它就是产品的一部分。
**同一次改动里一起改完，不要留到下次：**

| 变化 | 必须同步 |
| --- | --- |
| 新增/改名/删除命令、选项、默认值 | `skills/omni-cli/SKILL.md` 的示例、`README.md` 命令表、`tests/test_*_cli.py` |
| 输出格式（表格列、JSON 字段、提示文案） | skill 里的示例片段与 `tests/` 断言 |
| 后端字段/协议（如 `transfers` 的 `dataHex`） | skill 注明版本要求与旧后端的降级表现 |
| 退出码、错误码、修复提示 | skill 的排错段落与 README |

判断标准：**skill 里能照抄执行的命令，改完必须还能跑通**；跑不通就是同步漏了。涉及抓包或
后端启动时用 `scripts/dev-bus.ps1`（源码后端）验证，不要为此重新打包安装。

## 版本号

**任何用户可见的改动都必须升版本**，不允许攒着「未发布」等下次：

- 版本号只有一个来源：`omni_cli/__init__.py` 的 `__version__`（`pyproject.toml` 动态读取，
  安装包/发布包的文件名也由它决定，不要手改这些地方）。同一文件里的
  `OFFLINE_BACKEND_VERSION` / `OFFLINE_TOOLCHAIN_VERSION` 是离线 zst 制品版本，
  也由人工修改；`scripts/build-offline-backend.py` 与 `scripts/build-toolchain-archive.py`
  直接读取对应常量，不再自动递增或复用旧包。
- 规则：新增命令/选项、输出格式变化、安装形态变化 → minor（`0.29.0`）；兼容性修复 →
  patch（`0.29.1`）；只有内部重构、测试或文档、用户不可见 → 可以不升。
- 同一次改动里改齐：`docs/changelog.md` 新增该版本段落（标题带日期，不写「未发布」）、
  `README.md` 顶部版本行、`skills/omni-cli/SKILL.md` 的 description 与版本表、
  `skills/omni-cli/scripts/omni_runner.py` 的适配说明。
- 改完重新构建安装包前，先确认 `omni --version` 已经是新版本号。

### 后端版本与 CLI 发版

- 后端按服务独立发版：`link-vX.Y.Z` / `bus-vX.Y.Z` / `esp-vX.Y.Z` / `motor-vX.Y.Z`，
  与 CLI 版本解耦。后端内部修复、性能优化等 **CLI 不消费**的改动不需要发 CLI 版本。
- CLI 消费后端新增字段/路由或协议上限变化时才发版：按 minor 升 CLI 版本，并在
  `docs/changelog.md` 写明「配套后端 ≥ x.y.z / protocol」。
- CLI 必须兼容仍在窗口内的旧后端：字段缺失时降级并在 stderr 提示，不能因为版本偏低直接报错。
  `omni_cli/core/client.py` 的 `BACKEND_PROTOCOL` 是最高协议（当前 **2**；link 为 2，
  bus/esp/motor 为 1）；`BACKEND_MIN_VERSION` 是验证过的后端基线（link 0.8.0 / bus 0.6.0 /
  esp 0.1.0 / motor 0.1.0）。调整它们时同步 `README.md`、`skills/omni-cli/SKILL.md` 与 changelog。
- 后端仓库是 `omni-backend`（四个独立 FastAPI 服务：`link` / `bus` / `esp` / `motor`）；
  本仓只做 HTTP 瘦客户端和本地命令，**不复制后端业务逻辑，不把后端代码/RPC 塞回 CLI**。

## 项目速览

- 包结构：`omni_cli/core/`（HTTP 客户端、runtime、settings、options、autoinstall 等公共层）、
  `omni_cli/domains/{link,bus,motor}/`（命令域；`link`/`bus` 已实现，`motor` 暂占位；
  ESP 设备由统一 `probe`/`flash`/`debug` 路由到独立 `esp` 后端，不再有 `domains/esp`）、
  `omni_cli/local/`（build/boards/modules/toolchain 等本地命令）。
  `omni_cli/commands/__init__.py` 只是旧导入路径的兼容别名，不是新命令的落点。
- 两层子命令 `omni <group> <sub>`；叶子命令用 `run_command(handler)` 包装，统一处理后端连接、
  异常、`--json/--quiet/--managed/--timeout/--backend-port` 与退出码。域命令的 `service_for`
  固定连本域服务（`serial`/`net`/`usb` → bus，link 域命令 → link）；统一 `probe`/`flash`/
  `debug` 按设备自动路由 link 或 esp（`--uid`/ESP `--port`，可 `--service esp` 限定）。
  `system`/`backend` 可跨服务。新增命令必须挂 `domain_service` 或在 `cli.py` 明确归类。
- 开发/运行：

  ```powershell
  python -B -m omni_cli --version
  python -B -m omni_cli probe list
  python -B -m omni_cli -h
  ```

  源码直跑无需安装；打包/发布用 `scripts/` 下的脚本与 `build.ps1`（wheel、独立 exe + NSIS 安装包）。
  后端源码是本仓的 `vendor/omni-backend` 子模块（独立仓库与发版）：开发 `bus` 命令或统一命令的
  ESP 路由时用该子模块启动对应服务，或用 `--managed`/`--backend-port`/`scripts/dev-bus.ps1`；
  不要在 CLI 包内复制后端实现。发布制品由 `scripts/build-artifacts.ps1` 生成。
- **后端与 CLI 的分布关系**：
  - CLI 独立仓库独立安装（`pip` wheel / portable / `omni.exe` / NSIS 到
    `%LOCALAPPDATA%\Programs\OMNI CLI`），不内置进后端，也不长期塞进 GUI 的应用 `resources`；
  - 本仓通过 `vendor/omni-backend` 子模块固定 backend 源码版本，并由
    `scripts/build-artifacts.ps1` 产出 CLI 安装器与各服务 bundle zip；
  - GUI 仓库（`omni-link` / `omni-bus` / `omni-motor`）不再带
    `vendor/omni-backend`、`vendor/omni-cli` 子模块；它们用 `omni-artifacts.lock.json`
    锁定本仓发布的 CLI/bundle 版本，构建时从制品目录暂存并由安装器交给 CLI 安装；
  - CLI 按 `%LOCALAPPDATA%/omni-{link,bus,esp,motor}/backend.json` 登记表、服务环境变量
    （`OMNI_STATE_DIR` / `OMNI_BUS_STATE_DIR` / `OMNI_ESP_STATE_DIR` / `OMNI_MOTOR_STATE_DIR`）、
    端口覆盖（`OMNI_BACKEND_PORT` / `OMNI_BUS_BACKEND_PORT` / `OMNI_ESP_BACKEND_PORT` /
    `OMNI_MOTOR_BACKEND_PORT`）和 `--backend-port` 发现/复用后端；迁移窗口内
    `core/autoinstall.py` 仍探测旧 GUI 的 `resources/python/...` 作为回退。源码态开发可用
    `scripts/dev-bus.ps1` 或 `python -B vendor/omni-backend/<service>/server.py --port 0`。
- 关键迁移约定：后端仍是 link / bus / esp / motor 四服务；对外统一用 `probe` / `flash` / `debug`
  路由 ESP（`--uid`/`--port`/`--transport cdc|jtag`），`omni esp` 命令域与隐藏别名已移除，
  不要再加回；`omni-link-esp` 已退役，autoinstall 不再探测它。
- 已知离线测试基线：`tests/test_pack_support.py` 的「只写入选中的 aaa」
  是后端 `pack_manager.import_pack` 既有行为（干净 CLI HEAD 也复现）；不要把新回归混进去。
- 较大改动/协议或服务边界迁移按 `.agents/skills/incremental-refactor-coaching/SKILL.md` 拆步并写评审。
