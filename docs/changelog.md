# 版本记录

> `omni` CLI 的完整版本历史（从 0.1.0 起），从 README 迁出。
> 安装、命令参考与测试见 [README](../README.md)。

## 0.74.3（2026-12-31）

- **Windows 安装器体验**：进度条上方显示当前步骤（复制程序文件 → 创建快捷方式 →
  写入卸载程序 → 配置用户 PATH → 写入卸载信息），不再展开 NSIS 细节列表；
  写入用户 PATH 失败时除日志外弹出提示，避免失败被隐藏。
- **安装器版本资源**：任务管理器和文件属性里的安装器显示为“OMNI CLI 安装程序”，
  不再是脚本生成的安装包文件名。

## 0.74.1（2026-12-30）

- **`omni backend install` 同版本重构建自动刷新**：同版本但内容不同时，若本次 bundle 的
  `built_at` 晚于已安装版本（同版本重新构建、依赖/工具链变化），直接用新构建替换并提示；
  更旧或无法比较的构建仍需 `--force`。修复安装新离线包时被
  “已安装但内容不同”阻断的问题。
- **`omni backend install` 显示安装目录**：进度行输出实际目标
  `<store>/<service>/<version>`，最终摘要列出安装目录与可执行文件路径（`--json`
  的 `bundlePath` / `executable` / `store` 不变）。
- **安装器只装 CLI**：NSIS 安装器不再内嵌/选择/安装 backend bundle，也不再写
  `OMNI_BACKEND_HOME`；backend zip 仍由 `build-artifacts.ps1` 从固定的
  `vendor/omni-backend` 构建并单独发布，用户用 `omni backend install <zip>` 安装。
- **CLI 只用自己安装的后端**：打包态解析顺序改为显式覆盖 → 非 frozen 源码 →
  CLI store 中的匹配 bundle；删除对旧 GUI 后端目录和 CLI 同目录 exe 的回退。
- **构建入口简化**：`build.ps1` 不再要求 backend 制品清单，也不再产出给应用嵌用的
  core setup；`make-installer.ps1` 删除 `-BackendManifest` / `-NoBackends`。
  默认每次 `build.ps1` 都从固定子模块重建四个 backend bundle 并刷新制品清单，
  可用 `-SkipBackends` 跳过；`build-artifacts.ps1` 新增 `-BundlesOnly`。

## 0.74.0（2026-12-29）

- **安装器 backend 选择页**：改为自定义页面，直接用 `Link 后端 1.0.1` 这类名称展示完整版本号，
  不再需要横向拖动；同时增大行距，把说明文字拆成独立行，避免换行文字重叠。安装位置页也改为
  分行标签并加大间距。组件默认全选，可单独取消；之后仍可用 `omni backend install` 补装。
- **安装器 backend 安装加速**：选中的 backend zip 合并为一次
  `omni backend install <zip...>` 调用，不再为每个服务启动一次 `omni.exe`；安装器压缩改用
  zlib，降低安装时解压 backend 载荷的耗时（安装器体积约增加 5%）。
- **`omni backend install` 支持多个 bundle 路径**：`omni backend install PATH [PATH ...]`，
  可一次安装多个 zip/目录；单个全量离线包 `.zst` 用法不变，多路径时 `--json` 返回 `bundles`。
- **zip 安装加速**：直接解压到 store 内的 staging，校验后整体改名，去掉“临时解压到系统临时目录 +
  再复制”的重复写入；同版本同哈希仍幂等，哈希不一致仍要求 `--force`。
- **构建加固**：`build.ps1` 在缺少 `omni-artifacts.json` 或其中引用的 backend bundle 时提前报错，
  并提示先运行 `scripts/build-artifacts.ps1`，不再静默生成 CLI-only 的“完整”安装包并跳过
  offline-backend zst；`make-installer.ps1` 在未显式传 `-NoBackends` 且找不到 bundle 时直接失败；
  `installer.nsi` 的 `BackendHomeEdit` 变量仅在 `HAS_BACKENDS` 时声明，消除核心安装包的
  NSIS 6001 警告；`build.ps1 -OutputDir` 下安装器改为打包 `dist\release\omni.exe`，清单刷新也
  指向同一输出目录。

## 0.73.0（2026-12-29）

- **环境变量更名**：backend bundle store 覆盖变量由 `OMNI_BUNDLE_HOME` 更名为
  `OMNI_BACKEND_HOME`（CLI、OMNI Link / Bus / Motor 统一；旧名不再读取，已有用户需同步改名）。
- **CLI 安装器集成 backend**：Windows NSIS 安装器内嵌 link / esp / bus / motor 四个
  backend bundle（约 230 MB），新增组件页勾选要安装的服务，并新增「Backend 安装位置」页：
  默认 `%LOCALAPPDATA%\omni\bundles`，已有 `OMNI_BACKEND_HOME` 时预填；选定目录后写入用户级
  `OMNI_BACKEND_HOME`，再调用 `omni backend install` 安装到共享 store。
- 静默 `/S` 默认仍只安装 CLI（供桌面应用安装器嵌入）；`/S /WITH_BACKENDS` 才会静默安装全部
  backend。`omni-offline-backend-*.zst`、`omni backend install <zip|zst>` 和 `omni backend resolve`
  保持可用；toolchain 归档继续独立可选，不并入 CLI 安装包。
- `scripts/build-artifacts.ps1` 调整为先构建/复用 bundle，再把 bundle 清单交给
  `make-installer.ps1` 嵌入；`make-installer.ps1` 新增 `-BackendManifest`、`-NoBackends`。
  同时产出供桌面应用内嵌的 `OMNI-CLI-<version>-x64-core-setup.exe`（仅 CLI，不含 backend）。
- 离线 zst 制品版本改为手工维护：`omni_cli/__init__.py` 新增
  `OFFLINE_BACKEND_VERSION` / `OFFLINE_TOOLCHAIN_VERSION`，`build-offline-backend.py` 与
  `build-toolchain-archive.py` 默认读取对应常量，不再按 bundle 签名自动复用或递增版本；
  仍需临时覆盖时保留 `--version`。
## 0.72.0（2026-12-29）

- 移除已弃用的 `omni esp` 隐藏兼容命令域（`domains/esp`、`commands.esp` 旧别名、
  `HIDDEN_COMMANDS` 及对应测试）；ESP 统一通过 `omni probe list` / `omni flash ...` /
  `omni debug ...`（`--uid` 或 `--port` 选通道，`--transport cdc|jtag` 选烧录链路）。
- 清理已退役 `omni-link-esp` 的安装探测候选（`core/autoinstall.py`）；不再从
  `OMNI Link for ESP32` / `omni-link-esp` 目录查找旧后端。
- README / `skills/omni-cli/SKILL.md` / AGENTS 同步统一入口与当前服务路由。
- 构建脚本修正：`omni-offline-backend-*.zst` 的自动版本只随各后端 bundle 的
  `service/version/protocol/sha256` 变化递增；仅 CLI 版本变化不再误增离线包版本。

## 0.71.0（2026-12-29）

- 构建脚本：`build.ps1` / `scripts/build-artifacts.ps1` 增加 `-BumpVersion patch|minor|major`
  （仅递增 `omni_cli/__init__.py`，发布说明仍需同步 README/changelog/skill）；
  `build-artifacts.ps1` 默认在四服务齐全时自动生成/刷新 `omni-offline-backend-*.zst`
  （内容未变复用、变化自动递增 patch；`-SkipOfflineBackend` 可跳过，子集构建沿用已有 zst）。
- 新增 **`omni debug stop [--run]`**（ESP USB-JTAG）：结束持久调试会话、优雅关闭 OpenOCD 并
  释放目标租约，幂等；默认保持目标当前状态，`--run` 先恢复运行再关闭；保留后端 ELF 与断点表，
  下次调试会话自动重下启用断点。
- **ESP 调试健壮性**：`debug status`（以及 halt/run/reset 返回的状态）在目标 paused 时输出
  `debugcause` / `debug_reason`；`debug run` 在 resume 后短暂窗口内再次 halts 且
  `DEBUGCAUSE.DI` 置位时，自动复位恢复并返回 `recovered: true` / `recovery_reason` /
  `recovery_action`；`debug reset --mode run` 改用 reset halt → 保留/补齐硬件断点 → resume，
  避免复位后断点丢失。恢复后可能停在重下的正常断点上（`state: halted`）。
- 配套后端 `esp ≥ 0.4.0` 提供新字段与自动恢复；旧 esp 后端字段缺失时按原行为降级
  （`debug stop` 使用的 `DELETE /debug/session` 在 0.3.0 已存在）。ESP 调试仍不支持
  `--managed`，需先启动常驻 esp 后端。
- 文档：README 与 `skills/omni-cli/SKILL.md` 同步为统一入口
  （`omni probe list` / `omni flash` / `omni debug`），移除 `omni esp` 公开命令文档。

## 0.70.0（2026-12-28）

- 新增 **CLI 管理的 backend bundle store**（`omni_cli.core.backend_bundles`）：
  `omni backend install <目录或zip>` 校验已有 `backend-manifest.ini`（服务、版本、协议、
  artifact、SHA-256）后安装到 `%LOCALAPPDATA%\omni\bundles`（`OMNI_BUNDLE_HOME` 可覆盖），
  布局为 `<service>/<version>/`；支持目录/zip、同版本幂等、冲突拒绝、`--force` 原子替换，
  拒绝路径穿越/符号链接 zip。
- 新增 `omni backend installed [--verify]`、`omni backend resolve [--protocol N]
  [--min-version V] [--json]`、`omni backend uninstall SERVICE VERSION`。`resolve --json`
  为应用提供稳定字段：`service/version/protocol/artifact/sha256/commit/builtAt/bundlePath/manifest/executable`。
  卸载运行中的服务和损坏/越界 bundle 有明确错误与原路径提示。
- `client._backend_command` 的启动优先级变为：显式环境变量 → 非 frozen 源码 `server.py`
  → CLI store 中最高版本 bundle → 旧 CLI 同目录/已安装 GUI exe 回退。仅安装 CLI 的机器
  安装 bundle 后即可 `backend start` / `--managed`，不再依赖 GUI 私有 `resources/python`。
- link 的用户数据（设备库/Pack/FLM）由启动环境写入 `OMNI_DATA_DIR`（默认 link 状态目录下
  `data`），不会写进版本化的共享 bundle；从旧 `resources\python` 目录安装时会把已有用户
  数据不覆盖地迁出，store 复制会忽略 `packs/`、`flm/`、`user-devices.xml` 和迁移标记。
- 仓库纳入 `vendor/omni-backend` 子模块，并新增 `scripts/build-artifacts.ps1`：
  由 CLI 仓库构建 CLI 安装器、四个服务 bundle zip、`omni-artifacts.json` 与
  `SHA256SUMS.txt`。GUI 仓库不再带 backend/CLI 子模块，改为按 lock 文件消费这些预构建
  制品；应用私有 backend 副本和构建期编译依赖退出。
- 保留旧 GUI 自动探测与显式 `OMNI_BACKEND_EXE`/`OMNI_BACKEND_DIR` 兼容；不改后端握手、
  `/api/health` 或运行登记表。新增离线单测覆盖安装/筛选/校验/恶意 zip/启动解析。

## 0.69.1（2026-12-28）

- 后端健康检查与发现现在校验 `service`：`link` 命令不会再把 `bus`/`esp`/`motor`
  或恰好返回 `status=ok` 的其它本地 HTTP 服务当成目标后端；`backend stop` 不对身份不匹配的端口
  发起关停或强杀。
- 已安装后端选择读取各产物自带的 `backend-manifest.ini`，按服务与完整语义版本选出最高版本；
  显式 `OMNI_*_HOME` 仍最优先，缺失清单的旧安装目录保持兼容。
- 运行时登记表增加 `executable`；健康探测优先选择兼容服务中版本最高的实例。配后端 ≥ 0.1.0 的
  `service/version` 字段与 `/api/health`（各服务既有契约，无需升级协议）。

## 0.69.0（2026-12-27）

- 配套 **link 后端 1.0.0 / protocol 2**：link 已移除旧 `/api/esp/*`、ESP 探针合并与
  esptool/pyserial 依赖（M27 step 08）；CLI 的 `omni esp` 走独立 esp 服务不受影响。
- CLI `BACKEND_PROTOCOL` 提升到 **2**，同时兼容仍为 protocol 1 的 bus / esp / motor；
  使用旧 CLI（protocol 上限 1）配新 link 时会出现协议过新提示，ARM 命令仍可用。
- link 版本基线仍为 `0.8.0`（ARM 命令兼容旧 link）；无旧 ESP CLI 语法（0.68.0 已无过渡删除）。

## 0.68.0（2026-12-27）

- 新增独立 **`omni esp`** 命令域（`domains/esp`，服务 `esp`）：
  `esp list`、`esp info [UID]`、`esp flash program|verify|erase|read`、`esp reset`；
  通道用 `--uid` 或 `--port` 选择，固件偏移用 `--offset`（别名 `--flash-offset`），
  `flash read` 必须用 `--out` 落盘且 `--json` 不再回传 base64 大块。
- `omni flash` 现在只用于 ARM 探针：移除全部 ESP 逻辑以及 `--port`/`--chip`/
  `--flash-offset`/`--flash-mode`/`--flash-freq`/`--flash-size` 参数；**不保留**
  旧 `omni flash --port COMx` 兼容别名/回退（按用户要求无过渡）。
- 配套 esp 后端 ≥ **0.1.0**（`/api/esp/*`，服务 `service=esp`）；`BACKEND_MIN_VERSION`
  的 esp 基线保持 0.1.0；ESP 烧录与 bus 串口继续共用 COM 租约。
- 顶层帮助 `Debug & Flash` 分组新增 `esp`；其余命令/JSON/退出码不变。

## 0.67.0（2026-12-27）

- CLI 内部重排为 `omni_cli/core/`（HTTP、服务表、设置、运行时、格式化等公共能力）+
  `domains/{link,bus,esp,motor}/`（按后端服务归属的命令域）+ `local/`（工程构建等本地命令）。
  旧的 `omni_cli.client/settings/runtime/...` 与 `omni_cli.commands.*` 导入仍指向同一模块对象。
- 服务表登记四服务：`link` / `bus` / `esp` / `motor`（各自状态目录、环境变量、后端子目录、
  exe 名与版本标签）；`omni backend start|stop|status|list` 支持四服务，autoinstall 探测
  OMNI Motor 与 OMNI Link for ESP32 的安装布局（含服务子目录）。
- 域命令固定路由到自己的服务；`--service` 只能重复本域服务，不匹配时在联网前以退出码 2
  报用法错误；`system` 保留跨服务 `--service` 选择。`esp` 与 `motor` 命令域先建占位入口，
  `omni esp` / `omni motor` 分别由后续步骤落地；现有 link/bus 命令、参数、`--json` 字段与
  退出码保持兼容。

## 0.66.0（2026-12-27）

- 新增 ESP32-S3 USB Serial/JTAG Flash 通道：`omni flash program/erase/verify/read/reset` 支持 `--port COMx`、`--chip esp32s3`、`--flash-offset`、`--flash-mode/--flash-freq/--flash-size`（无需探针 UID）。
- 配套 link 后端 ≥ **0.8.0**（新增 `EspSerialJtagBackend` 与 `/api/esp/channels`、`/api/esp/{uid}/flash/*` 路由）；`BACKEND_MIN_VERSION` 的 link 基线调整为 0.8.0。
- ESP 路径只接受 `.bin` + 4K 对齐 Flash 偏移；串口被占用时明确返回占用错误。ARM `--uid` 路径不变。

## 0.65.0（2026-12-26）

- 新增 **`omni build -c xtensa`** 构建档：使用 `xtensa.cmake` 工具链文件，GCC 取自
  `OMNI_XTENSA_GCC` 或 `IDF_TOOLS_PATH/tools/xtensa-esp-elf/<ver>/xtensa-esp-elf/bin`
  （多版本按 `esp-<major>.<minor>.<patch>` 选最新）；GNU size 输出与 GNU ld map 内存区域
  解析同时适用于 Xtensa；`stack-report` 暂不支持 xtensa（明确报错，AC6/GCC/Clang 不变）。
- `omni toolchain [--json]` 新增 `xtensa-esp32s3-elf-gcc` / `xtensa-esp32s3-elf-size` /
  `xtensa-esp32s3-elf-objcopy` / `esptool`；来源可标为 `idf`（`IDF_TOOLS_PATH`）。
  `OMNI_XTENSA_GCC` 可指向 exe 或 bin 目录；`OMNI_ESPTOOL` 覆盖 esptool；
  `esptool` 从 `IDF_TOOLS_PATH/python_env/*/Scripts/esptool.exe` 选最新 env。
- 新增 `tests/test_toolchain.py` 的 Xtensa 发现/覆盖用例与 `test_build_cli.py` 的
  xtensa 解析、工具链文件、GNU size 用例。ARM 的 `-c ac6/gcc/clang/ac5` 行为不变。

## 0.64.0（2026-12-25）

- Monitor `rtt` / `rtt_plus` 支持 J-Scope 兼容固件：
  - `--transport rtt` 支持 `JScope_I4...` / `JScope_T4...` 通道名和裸样本；旧 OMNI
    channel 0 帧继续支持，J-Scope RTT 仍按添加顺序要求相同数量的变量；
  - `--transport rtt_plus` 支持 `JScope_Data_t` / `JScope_Config` 配置握手和固定帧长
    样本；旧 OMNI v1 继续支持，无 seq 时 `missing_frames=0`；
  - 帮助与 README 同步 J-Scope 兼容说明。
- 配套 link 后端 ≥ **0.7.0**；`BACKEND_MIN_VERSION` 的 link 基线调整为 **0.7.0**。

## 0.63.0（2026-12-25）

- 「OMNI CLI Shell」横幅精简：去掉管理员状态行与两条抓包示例，`omni --help` 的提示改为
  「查看帮助」；后端状态改为同时显示 link 与 bus（运行中给端口/pid/版本，未运行直接给
  `omni backend start <服务>`，僵死给 `omni backend stop <服务>`）。
- USB 抓包文案与 0.51.0 起「普通用户直接抓、被拒再提权」的行为对齐：`usb capture start`
  帮助、`usb -h` 示例、`usb doctor` 下一步与 `not_elevated` 提示不再笼统写「需要管理员」，
  明确提权对象是 bus 后端（在管理员终端重启）；`winusb --capture` 找不到 hub 时不再误报
  需要管理员终端。
- 清理已移除命令的残留说明：`boards sync` 的 `next` 提示改为 `omni build --configure-only`；
  README 中 `omni config` 的本地命令、环境变量与退出码说明改为 `omni build` / `boards` /
  `modules` / `toolchain`；`usb -h` 示例改用内置回归用例 `--case`。

## 0.62.0（2026-12-24）

- Monitor 新增 `rtt_plus`（RTT+）模式：`monitor start --transport rtt_plus` 由固件提供
  `omni_monitor_data`/`omni_monitor_config` 通道，上位机下发当前变量表并校验应答后接收
  带帧头、微秒时间戳和原始类型的样本；`rtt` 旧帧协议与 `swd`（HSS）保持不变。
  `monitor status` 增加 `transport` 与 `rtt_plus` 通道/丢帧/重同步统计；`--json` 直出后端字段。
- 配套 link 后端 ≥ **0.6.0**；`BACKEND_MIN_VERSION` 的 link 基线调整为 **0.6.0**。

## 0.61.0（2026-12-24）

- 新增 `omni usb dfu` 命令组：`list`、`open`、`close`、`status`、`detach`、`download`、`upload`、`leave`。
  CLI 只做薄 HTTP 封装，DFU 1.1 + DfuSe 状态机与 WinUSB 控制传输由 bus 后端完成。
  `open` 自动选择 DFU 接口；`download`/`upload` 支持二进制文件，`--json` 返回原始结果。
- 配套 bus 后端 ≥ **0.6.0**：新增 `/api/usb/dfu/{devices,open,close,status,detach,download,upload,leave}`，
  `device` 信息包含接口号、协议、传输大小、布局字符串。运行时固件通过 MS OS 2.0 WinUSB 描述符
  绑定系统自带 `winusb.sys`，不需要自研 KMDF 驱动或测试签名。
- `BACKEND_MIN_VERSION` 的 bus 基线调整为 **0.6.0**；旧后端没有 `/api/usb/dfu/` 路由时命令返回明确错误。
- 文档：README USB 命令表、`skills/omni-cli/SKILL.md` 同步；新增离线 CLI 测试
  `tests/test_usb_dfu_cli.py`。

## 0.60.0（2026-12-23）

- **移除 `omni config` 命令组**（`generate` / `bsp` / `menuconfig` / `sync-keil`）以及
  CLI 内置的第二套 Kconfig/BSP/Keil 生成实现；旧调用输出迁移提示并返回退出码 2：
  配置用 `omni build ... --configure-only`，导出用 `-t export`，交互配置用 `-t menuconfig`。
  CLI 的运行时第三方依赖只剩 `PyYAML`。
- 新增 `omni build -t menuconfig`：先做 CMake configure，再执行工程 CMake 的 `menuconfig`
  target；交互结束后 CLI 重新 configure，同步生成头文件与 CMake cache。Windows 下在独立
  控制台打开菜单；非交互终端、`--json`/`--quiet`、`--configure-only` 组合明确返回 2；
  `--configure-only` 直接刷新配置，`-t export` 保持 Keil/cbuild 导出入口。
- `build -t menuconfig` 在 target 后带内部交互环境标记，普通 `omni build` 行为不变；
  工程缺少 `menuconfig` target 时给出可操作的错误提示。
- 文档：README/skill 对齐 `build -t menuconfig` / `-t export`；删除 CLI 内置 config
  实现后同步离线测试。

## 0.59.0（2026-12-20）

- `usb hid read` 改为**批量读**：一次 HTTP 往返读多份报告（`--count`），返回 `tUs` /
  `rateHz` / `timeouts`；`--count` > 20 时只打印速率汇总。新增 `--follow --duration`
  连续读，`--json` 逐行输出 JSONL（含 `seq` / `rateHz` / `reports`），`--out` 追加原始
  字节。旧 bus 没有 `/read-batch` 时自动回退逐报告读取。
- `usb hid list/open` 支持 `--interface` / `--usage-page` / `--usage` / `--collection`；
  `usb cdc list` 增加接口号列（复合设备区分 CDC 接口）。
- 新增 `usb cdc stress`：批量写读回环压测（`--size` / `--count` / `--pattern` /
  `--seed`），输出吞吐与不一致次数。
- `usb test list` 改为列出**内置用例**（`enumeration` / `msc-flow` / `cdc-echo` /
  `cdc-throughput` / `hid-report-rate`），`usb test run --case NAME --set K=V` 直接执行；
  自定义用例格式用 `usb test list --schema`。真机用例新增 `readBatch` 动作，`echo`
  支持 `cdc` 通道。
- `usb capture transfers` 新增 `--from-time` / `--to-time`：支持 ISO、epoch 秒与相对秒
  （`1.5s` / `500ms` / `2m`，基准为抓包里最早一条传输）。
- `usb capture start` 回显实际选中的 root hub；`capture stop` 在零流量时向 stderr 提示
  换 hub、先 start 再插拔或 `capture bind`。
- 新增 `omni rtt scan`：调用 `/rtt/scan` 列出控制块候选（地址 / up / down / ELF 匹配），
  多候选时提示用 `rtt start --address` 选择。
- `monitor start --transport swd` 成功后提示：目标 WFI/低功耗时 SWD 采样可能为 0，
  改用 `--transport rtt` 或先 `monitor device halt`。
- 配套 bus 后端 ≥ **0.5.0**：新增 `POST /api/usb/hid/read-batch`、`GET /api/usb/test/cases`、
  `POST /api/serial/echo`；`/api/usb/hid/open` 增加 `interface` / `usage_page` / `usage` /
  `collection`；`/api/usb/transfers` 增加 `fromTime` / `toTime`；`/api/usb/test/run` 支持
  `builtin` + `vars`。旧后端按缺失字段降级（批量读回退逐报告、内置用例列表为空时提示）。
- 后端版本基线对齐：`BACKEND_MIN_VERSION` 调整为 link ≥ **0.5.2** / bus ≥ **0.5.0**
  （`rtt scan` 需要 link 0.5.2，批量读/内置用例需要 bus 0.5.0）；低于基线只提示不阻断。

## 0.58.0（2026-12-16）

- 新增 `omni serial clear`：清空接收缓冲（`POST /api/serial/clear`），释放后端
  1 MiB 环形缓存，并把本地游标同步推进到 `next_seq`。后端 seq 不重置（避免其它
  客户端把新数据误判成 `session_reset`）；清空后落后游标的读端得到 `lost` + 空数据。
- 新增 `omni serial read --latest`：只看从现在开始的新数据（等价 `--since <当前
  next_seq>`），与 `--since` 互斥。缓冲被大量日志灌满后 `read` 会从最旧数据返回，
  用它避免把旧日志误当成刚收到的内容。
- 旧 bus 后端（< 0.4.0）没有该路由时，`serial clear` 降级为只推进本地游标，并在
  stderr 说明缓存仍占用内存。
- 配套 bus 后端 ≥ **0.4.0**：新增 `POST /api/serial/clear`
  （`{connection_id}` → `{cleared_bytes, cleared_chunks, oldest_seq, next_seq}`）。

## 0.57.0（2026-12-07）

- 新增 `omni build -t stack-report`：构建成功后按根（`main` / 中断向量 /
  `*Thread`、`*Task`）输出最坏栈深度、调用链和主栈占用率；可与 `rom-report`、
  `ram-report`、`footprint` 逗号组合。
- 自动注入分析开关：AC6 链接 `--callgraph`（读 `omni.htm`）；GCC
  `-fcallgraph-info=su -fstack-usage`（读 `*.ci` 并计算最长调用链）；clang
  `-fstack-usage`（只给函数帧，明确标注无调用图）。开关写入构建目录缓存，
  首次开启可能触发重编译/重链接。
- 新增 `--stack-size BYTES`、`--stack-root NAME`（可重复）、
  `--stack-task NAME=BYTES`（可重复）、`--stack-top N`。
- `--json` 新增 `stack`：`confidence`（`upper` / `lower` / `partial`）、
  `main`、`roots`、`functions`、`unknown`、`capacity_source`。AC6 结果标注为
  静态上界，GCC 为静态下界；函数指针、汇编、预编译库、递归等缺口进入
  `unknown`，不伪装成精确值。
- 分析产物做新鲜度校验（`omni.htm` vs `omni.axf`，`.ci` vs 对象文件），旧的
  不完整产物会提示 `--clean` 重建，避免静默使用旧结果。
- 不依赖后端或 omni 框架新版本；旧的构建目录首次加 `-t stack-report` 会自动
  重新 configure。

## 0.56.0（2026-12-03）

- `rtos list --stack` 与 `rtos show` 增加 FreeRTOS 任务栈剩余字节：从 TCB 的 `pxStack`
  向上扫描 0xA5 填充，返回高水位剩余 `stack.free_bytes` / `truncated`；其他 RTOS 暂不支持，
  字段为 `null`。
- 新增 `omni rtos follow`：按 `--interval-ms`（默认 500）采样刷新任务视图，`--count`
  控制采样次数；TTY 下原地刷新，管道/JSON 下逐段输出（`--json` 为 JSONL）。
- 任务对象新增稳定字段 `state_kind`（running/ready/blocked/suspended/terminated/handler/
  unknown），CLI 表格与详情显示中文状态，`state` / `state_id` 仍保留插件原始值。
- `rtos list --json` 增加 `total`（过滤前总数）；`count` 改为过滤后数量。
- 配套 link 后端 ≥ **0.5.0**：`/zone/rtos` 支持 `stack=1`，并返回 `state_kind`、
  `stack_supported` 与每个任务的 `stack`。

## 0.55.0（2026-12-03）

- 新增 `omni rtos status|list|show`：读取目标上的 RTOS 任务/线程快照，展示任务名、状态、
  优先级、当前任务、栈指针和 TCB 地址；顶层归入 `Debug & Flash` 分组。
- 配套 link 后端 ≥ **0.4.0**：新增只读接口 `GET /api/probes/{uid}/zone/rtos`，复用 pyOCD
  自带的 FreeRTOS / RTX5 / ThreadX / Zephyr / Argon 线程插件；首版覆盖 FreeRTOS、
  CMSIS-FreeRTOS 与 RTX5。
- 读取前要求目标已暂停且已加载 ELF；未暂停、未加载 ELF、未检测到 RTOS 时给出中文提示。
  `--json` 输出结构化任务列表，供脚本和后续 GUI 复用。
- Event Recorder 事件流与任务级调用栈留到后续版本。

## 0.54.1（2026-12-01）

- **`rtt read --json` / `serial read --json` / 其它走共享流式读取的命令，输出统一为 JSONL**：
  一次性读过去是缩进美化 JSON，`--follow` 是逐行 JSON，同一条命令两种格式，按行解析的脚本
  在一次性读上会静默丢数据（JSON 解析失败的异常被吞掉后看起来像"没有输出"）。现在两种模式
  都只输出一行一个 JSON 对象，脚本只需一种解析逻辑。
- 补用例：一次性读断言 stdout 只有一行；`--follow` 断言逐批一行且每行可独立解析。

## 0.54.0（2026-11-30）

- `monitor var add --symbol` 支持一次给多个符号（`--symbol a b c`）：监控 5 个变量不再需要
  5 次进程启动 + 5 次后端往返。`--json` 单个符号仍返回对象，多个返回数组。
- `monitor read --by-name`：`--json` 时把 `samples[].values` 的键从变量 id 换成变量名。
  后端记录用 id 作键，脚本过去得自己按 `segments[].vars` 建映射。
- `monitor start --rate` 的帮助补充：采样率高于变量刷新率时同一值会重复出现（不是卡住）。

## 0.53.0（2026-11-30）

- **烧录期间识别「后端被重启」**：`flash program` / `flash erase` 失败时比对操作前后的后端
  pid，变了就明确提示「这次的擦除/编程/校验结果不可信（典型是桌面前端在重启后端）」，JSON
  增加 `backend_restarted` / `backend_pid_before` / `backend_pid_after`。以前这种失败会伪装成
  `Verify failed`，看起来像芯片写保护。
- `probe connect` 遇到 pyOCD 不认识的目标名时给出可操作提示：`-t` 要的是 pyOCD target 名，
  并对本仓库的板给出对应名字（如 `stm32g474re` → `stm32g474retx`，附 `pyocd pack install` 命令）。
- 新增 `rtt start --reset`：挂上 RTT 后复位并运行目标，一次到位抓启动日志，省掉
  「先 `rtt start` 再 `debug reset`」那套手法。
- `debug mem resolve --json` 的 `size` / `type` 字段缺失时补 `null`，脚本不必写两种分支。
- 修正 `tests/test_boards_cli.py` 的过期期望（仓库已有 7 块板，含 `stm32g474re_vendor`）。

## 0.52.1（2026-11-30）

- **多个探针已连接时不再静默挑一个**：`resolve_uid` 以前取「列表里第一个已连接」的探针，
  同时挂着 J-Link 和 ST-Link 时 `flash` / `debug` / `rtt` 会打到错的目标上，报错还是误导性的
  `Not connected`。现在只有一个已连接探针时自动选它，多个时直接拒绝并列出 `--uid` 候选。
- `debug mem read --size` 超出 1-1024 时给出用法错误，而不是把值传下去让后端静默截断；
  请求未被满足时 JSON 增加 `truncated` / `requested_size`，人读模式打 `警告:`。
- `flash read --json` 在没给 `--out` 时把 `base64_data` 带回（≤ 6 KiB），给了 `--out` 时
  标记 `data_omitted` 并提示数据落在哪个文件——以前 `--json` 永远只有字节数，等于读不到内容。
- `config generate` 的 Kconfig 警告不再只报 `Aborting due to Kconfig warnings`：警告原文
  （文件:行 + 符号名）进 `error` 字段，`omni build` 的 CMake 报错里能直接看到哪个符号写错了。

## 0.52.0（2026-11-30）

- 新增后端版本基线检查：`link` 0.3.2、`bus` 0.3.0 是本 CLI 验证的版本。低于基线时
  `omni backend status` / `list` 在状态行标注「低于本 CLI 验证的 x.y.z」，命令连接
  后端时在 stderr 提示一次；**不阻断**，命令仍按缺失字段降级。
- `backend status` / `list --json` 的每个服务新增 `minVersion` 与 `outdated`。
- 版本规则明确：后端内部改动（CLI 不消费）不发 CLI 版；CLI 消费后端新字段/路由才
  发版，并在 changelog 标注「配套后端 ≥ x.y.z」。

## 0.51.0（2026-11-26）

- `usb desc parse` 的人读输出补齐 BOS 与 MS OS 2.0：BOS 打印总长与能力列表，平台能力解出
  UUID；MS OS 2.0 平台能力解出 Windows 版本、描述符集长度、vendor code 与 alt enum。
  `msos20` 文档渲染配置子集、函数子集、兼容 ID（如 `WINNCM`）、注册表属性与未识别子描述符。
- `probe connect` 遇到 `J-Link is already open` 时直接给出排查顺序：删
  `%TEMP%\.pylink-usb-<serial>.lck` → 查占用进程（nrfutil-device / JLink.exe / Keil / Ozone）
  → 拔插探针 → `omni backend stop link && omni backend start link`。
- `usb doctor` 与 `usb capture` 的非管理员提示改为「先直接抓，USBPcapCMD 报 access denied
  再提权」：USBPcap 1.5.4 起普通用户即可抓包，`not_elevated` 文案改为「USBPcapCMD 拒绝访问」。

## 0.50.0（2026-11-24）

- `omni usb list` 使用 bus 后端 0.3.0+ 的 Windows hub IOCTL 地址，不启动 USBPcap 也能
  显示当前 `bus.device`；表头改为「USB 地址」。后端查询失败或版本较旧时，仍回退到
  0.49.0 的实时抓包描述符映射。
- 动态地址按 PnP driver key 精确关联，复合设备的父设备和各接口共享同一地址；重新插拔、
  USB 复位或重新枚举后再次执行 `usb list` 即读取新地址，不缓存旧值。

## 0.49.0（2026-11-24）

- `omni usb list` 新增「抓包地址」列，把正在进行的 USBPcap 实时抓包描述符映射为
  `bus.device`（如 `2.26`）；`--all` 树形视图同步显示，`--json` 每个设备新增
  `captureAddresses` 数组。映射同时核对所属 `USBPcapN` 与 VID/PID，同一 hub 上存在
  多个相同 VID/PID 时保留全部候选，有 USB 序列号时进一步消除歧义。
- 未运行实时抓包、抓包晚于设备枚举或后端不支持抓包查询时，抓包地址显示 `-`，不会把
  Windows 物理端口号或离线 pcap 中的旧地址误当成当前动态地址。

## 0.48.0（2026-11-24）

- `-t footprint` 一次给出 ROM 与 RAM 两份符号级报告；也可以逗号组合
  （`-t rom-report,ram-report`）。`--json` 的 `footprint` 变成按种类索引的对象
  （`{"rom": {...}, "ram": {...}}`）。
- `report_kinds` 对拼错的目标整体退化为 cmake 目标透传，不会静默吞掉。

## 0.47.0（2026-11-24）

- 新增 `omni build -t rom-report` / `-t ram-report`：构建成功后按**符号**打印 ROM / RAM 占用
  （前 20 个符号 + 其余合计 + 未归入符号的栈/堆/对齐），`--json` 里对应 `footprint` 字段。
  实现直接解析 ELF 的符号表，AC6 的 `omni.axf` 与 GCC/CLANG 的 `omni.elf` 同一套代码，
  不依赖 `nm`/`fromelf`，也不需要链接器 map 里的分目标尺寸表。
- `-t` 的其它值仍按原样透传给 `cmake --build --target`（如 `-t <自定义 ninja 目标>`）。

## 0.46.0（2026-11-24）

- `config generate` 额外输出 `<config-dir>/kconfig_sources.txt`：本次**实际解析到的**
  Kconfig 文件清单（每行一个绝对路径）。构建系统把它挂到 `CMAKE_CONFIGURE_DEPENDS` 后，
  改任意一个 Kconfig（含新增驱动目录里的）都会自动重配，不再需要手工 `omni build --cmake`。
  做法对齐 Zephyr 的 `PARSED_KCONFIG_SOURCES_TXT`（`zephyr/cmake/modules/kconfig.cmake`）。
- `config --json` 的 `generated` 列表包含这个文件。

## 0.45.1（2026-11-24）

- **恢复 `omni build` 结尾的段级细账**：0.45.0 把 `size  Code=… RO-data=… RW-data=…
  ZI-data=…`（AC6/AC5）和 `size  text=… data=… bss=…`（GCC/CLANG）这行改成了只在
  `-v` 时打印，默认输出只剩区域进度条。现在两者都打印：先区域条，再段级细账，信息与
  0.44 及更早版本一致。
- 区域进度条本身不变（数据来源、`--json` 的 `memory_regions`、`-t size` 修复都不变）。

## 0.45.0（2026-11-24）

- **`omni build` 结束现在打印内存区域占用（ASCII 进度条）**：链接完成后按链接脚本里的
  区域（`FLASH` / `RAM` / `CCMRAM` …）给出「已用 / 上限 / 百分比」，像 west 的内存报告
  但排版固定、不随链接器变：

  ```text
  构建完成  18 步  3.0s
    FLASH   [#...................]  17672 B /   1 MB   1.69%
    RAM     [#...................]   4544 B / 128 KB   3.47%
    CCMRAM  [....................]      0 B /  64 KB   0.00%
  ```

  数据来源：GCC/CLANG 取链接器 `-Wl,--print-memory-usage` 的已用字节与链接 map
  `Memory Configuration` 的区域上限；AC6/AC5 取 armlink map 的 `Load Region` /
  `Execution Region`。增量构建没有重新链接时按 map 里段的 VMA/LMA 求和（ELF 里
  `SHT_NOBITS` 的 `.bss` 不算 Flash）；lld 的 map 不含区域上限，复用上一次链接缓存到
  `<build-dir>/omni.memory.json` 的结果。链接器原来那段每行夹空行的
  `Memory region ...` 原始输出不再逐行转发，原文仍完整保留在 `build.log`。
- 段级细账（`Code=/RO-data=...` 或 `text=/data=/bss=`）当时只在 `-v` 时打印
  （0.45.1 起恢复为默认打印）。没有链接 map（例如只配置了没链接）时不显示进度条，仍打印细账。
- `--json` 新增 `memory_regions`：`[{"name", "used", "capacity", "percent"}]`，脚本/CI
  可以直接拿百分比做门禁（`size` / `gnu_size` 字段保持不变）。
- 修复 **`omni build -t size`**：size 目标名改为 configure 之后从 `build.ninja` 解析
  （真实名字是 `omni-size-<CMake 可执行目标>`），不再假设它等于工程目录名。此前
  `project(template)` + `add_executable(app)` 这类工程会报
  `ninja: error: unknown target 'omni-size-template'`；工程里存在多个 size 目标且都
  对不上工程名时会报错并列出候选，用 `-t <cmake target>` 明确指定。

## 0.45.0（2026-11-24）

- `config generate` 额外输出 `<config-dir>/kconfig_sources.txt`：本次**实际解析到的**
  Kconfig 文件清单（每行一个绝对路径）。构建系统用它挂 `CMAKE_CONFIGURE_DEPENDS`，
  改任意一个 Kconfig（含新增驱动目录里的）都会自动重配，不再需要手工 `omni build --cmake`。
  做法对齐 Zephyr 的 `PARSED_KCONFIG_SOURCES_TXT`（`zephyr/cmake/modules/kconfig.cmake`）。
- 顺带：`config --json` 的 `generated` 列表里包含这个文件。

## 0.44.0（2026-11-24）

- **menuconfig 改动会持久化**：`omni config menuconfig` 保存后，把它相对"生成前配置"的实际
  改动写进 `boards/<board>/board.conf` 末尾的受管块（`# >>> omni menuconfig ... # <<<`），
  随后按 `prj.conf` + `board.conf` 重新生成头文件。下一次 `omni config generate` 不会再丢掉
  交互式改动。只写有 prompt 的符号（派生符号写进片段会让下次 configure 报错）；
  `--no-save` 保留旧行为（只更新头文件，不回写）。
- 新增 `--config-dir DIR`（`config` / `config generate` / `config menuconfig` /
  `config bsp` / `config sync-keil` 通用）：把**全部生成物**写到一个目录——`omni_config.h`、
  `bsp_config.h`、`.config`、`kconfig_log.txt`。相对路径按工程目录解析；缺省仍是
  `boards/<board>/config`（cbuild / Keil 依赖该路径，保持兼容）。
- `.config` 与 `kconfig_log.txt` 从工程根移入生成物目录：工程根不再因为一次 configure
  多出两个文件。`omni config sync-keil` 会依次查找 `--config-dir`、`boards/<board>/config`、
  工程根，旧布局仍可用。
- 合成 Kconfig 的临时文件改写进生成物目录，且 `source` 用**绝对路径**：omni 作为只读
  子模块（打包/容器）时也能配置，不再往 `omni/` 根写临时文件。
- `config bsp --map` 标记为废弃并打印警告：`bsp_config.h` 只从源码扫描生成，链接 map
  不再参与（0.43.0 起已如此，但参数此前被静默忽略）。
- `config --json` 增加 `config_dir` 字段，便于脚本定位生成物。

## 0.43.0（2026-11-23）

- `config bsp` / `config generate` 生成的 `bsp_config.h` 现在同时声明**板级导出对象**：
  板目录下非 `static` 的 `const <type>_spec_t <name> = ...`（如 `const gpio_spec_t led`）
  生成 `extern const struct gpio_spec led;`。板级对象从此有编译期契约，应用不必再为
  `led` / `key` 之类手写 `extern`；`static` 对象仍跳过（板内私有，如 `led0_spec`）。
- 声明用结构体标签形式（`struct gpio_spec` 而不是 `gpio_spec_t`）：这个头由
  `omni/config.h` 全局包含，可能早于驱动头，标签形式不依赖 typedef 与包含顺序。
- 头文件 banner 改为说明真实来源（`omni config` 从板级源码生成），不再指向已迁走的
  `omni/scripts/omni_bspgen.py`。
- `bsp_config.h` 固定以 LF 写盘（与 `uvproj_sync` / `modules` 的生成物一致）：此前在 Windows
  上写 CRLF，与仓库里的 LF blob 不符，每次生成都会整文件改动。

## 0.42.0（2026-11-20）

- `config generate --msp` 标记为废弃：生成的 `driver_msp_config.h` 在本仓无任何驱动 include，
  也没有任何 SoC 提供模板文件。引脚/时钟/DMA 的实际归属是 vendor（CubeMX/SoC 的 `GPIO_Config()`），
  所以该选项不再有意义。**行为暂不变**（仍会生成），但会打印废弃警告，后续版本移除。
- `omni build` 的链接 map 名跟镜像名走：GCC/CLANG 由 `omni.axf.map` 改成 `omni.elf.map`
  （AC6 仍是 `omni.axf.map`），与 cbuild 的 `<image>.map` 一致；产物汇总与 `--json` 的
  `artifacts` 里出现的就是对应镜像的那个名字。

## 0.41.0（2026-11-19）

- `flash program --erase {sector,chip}`：可选擦除模式。默认 `sector` 只擦镜像覆盖的扇区；
  `chip` 整片擦除（本机 256 KB 实测 0.3 s，比逐扇区 18.9 s 快得多，但随后要重写全部页）。
- `flash program` 返回阶段耗时：`--json` 增加 `erase_ms` / `program_ms` / `verify_ms`，
  人类输出把它们附在总耗时后面。实测 105 KB：sector 擦除 18.9 s、校验 18.5 s；
  chip 擦除 0.3 s + 编程 25.1 s。
- `usb capture devices` 树补 IAD 与字符串：新增 `IAD 接口关联` 节点（接口范围 / 功能类 /
  `iFunction` 字符串），配置节点带配置字符串，接口节点带接口名（需要抓包里存在对应
  STRING 描述符）。
- `debug mem read` 默认改为阻塞读（等价 `--block`）；新增 `--no-block` 保留"探针被占用
  就跳过"的旧语义（GUI 周期刷新用）。
- `backend start` 在握手文件之后再确认一次存活：进程已退出或端口 3 s 内不可达时报错
  （附后端日志尾部），不再把刚死掉的后端报成"已启动"。

## 0.40.0（2026-11-19）

- `commander exec` 不再崩溃：`commander exec <cmd...>` 把参数解析成 list，服务路由把它当
  dict key 用，触发 `TypeError: unhashable type: 'list'`。
- `debug mem read` 不再静默返回空数据：非侵入读取用 try-acquire 拿探针锁，RTT 抓取运行中
  会被跳过（实测 6 次跳过 3 次），旧版仍报 `success: true` 且退出码 0。现在 JSON 增加
  `warning` 字段并以退出码 1 结束，人类可读模式提示"探针被占用（如 RTT 抓取）"。
- `debug mem read --block`：阻塞等探针空闲再读（halt + 读），RTT 抓取开着也能稳定取到值
  （实测 6/6 成功）；后端 `/zone/memory/read` 新增 `block` 字段区分"显式读取"与 GUI 刷新。
- `probe list|status --no-sectors`：省略 `target.sectors` 全量表，256 KB Flash 的
  `probe status --json` 从 25 KB 降到 0.75 KB（保留 `sector_count` 与页/扇区大小）。
- `usb desc parse` 语义化：IAD 显示为"接口关联"并带 `iFunction`/`iInterface`；CDC 功能
  描述符显示 Header/Call-Management/ACM/Union/NCM/…；接口行补类名（如 `CDC-Data(0x0A)`）。
- `debug watch eval` 在 `info` 为空或 `available=false` 时报错（JSON 带 `warning`，退出码 1），
  后端重启丢 ELF 会话时提示先 `debug elf load`；不再 `success: true` 返回空结果。
- `flash program` 失败且错误含 "not connected" 时提示先 `probe disconnect` + `connect`
  （探针句柄被 JLink.exe / Keil 占用过后会出现）。
- `net ping` 全丢包时提示目标可能被 halt，或本机网卡/静态 IP 未配置。

## 0.39.1（2026-11-19）

- 「OMNI CLI Shell」横幅显示后端的提权状态：`后端 bus: 运行中 …（后端未提权：capture start 会失败）`。
  管理员终端只代表客户端，抓包权限看的是已经在跑的后端进程——先 `backend stop` 再由管理员
  终端 `backend start` 才能提权。

## 0.39.0（2026-11-19）

- 复合设备（`0xEF/0x02`）的控制请求按接口类补全解码：RNDIS（`0xEF/0x04`）的
  `SEND_ENCAPSULATED_COMMAND` / `GET_ENCAPSULATED_RESPONSE` 不再显示成 `CLASS_0x00`；
  CDC/HID/MSC/Hub 的接口同样受益。

## 0.38.0（2026-11-19）

- USBD 状态码补全：`CRC`、`XACT_ERROR`、`BABBLE_DETECTED`、`ENDPOINT_HALTED`、
  `DEVICE_GONE`、`INVALID_PARAMETER`、`CANCELED`、`ERROR_SHORT_TRANSFER` 等；设备拔插/复位后
  不再显示 `USBD_0xXXXXXXXX`。

## 0.37.0（2026-11-19）

- URB 行的 Function 名补齐（`ABORT_PIPE`、`RESET_PIPE`、`SYNC_RESET_PIPE_AND_CLEAR_STALL`、
  `GET_MS_FEATURE_DESCRIPTOR` 等），不再只显示 `URB_0xNNNN`；其中 `0x002A` 是 Windows
  枚举时查询 MS OS 2.0 描述符。
- Hub class 请求按端口特性解码：`SET_FEATURE(PORT_RESET, port N)`、
  `CLEAR_FEATURE(PORT_SUSPEND, port N)` 等。suspend/resume 本身不是 URB，抓不到；
  reset/suspend 的意图可以从 hub 请求和管道控制 URB 看出来。

## 0.36.0（2026-11-19）

- `usb list --all` 改成带连接线的树：`USB → USBPcapN（root hub）→ 设备`，用
  `├──` / `└──` / `│` 表达层级（`--json` 结构不变）；AGENTS 里补了这条树形数据视图的例外。

## 0.35.0（2026-11-19）

- `usb capture transfers` 改成 Bus Hound 风格：用 **Phase** 列表示阶段，控制传输拆成
  `CTL`（SETUP 八字节）和 `IN`/`OUT`（数据阶段）两行；`--no-setup` 可只保留数据阶段。
- 列顺序调整为 `ID 时间 设备 端点 Phase 长度 状态 数据 描述`：去掉「方向」「类型」，
  「摘要」换成「描述」——控制传输给请求名，批量/中断只保留 MSC/CDC 类级解码，
  `BULK IN 18B` 这类噪音不再显示。

## 0.34.0（2026-11-19）

- `omni usb list` 新增「所属 hub」列（USBPcapN）与 `--all` 树形视图：按 root hub 分组，
  显示控制器名/PCI ID、`\\.\USBPcapN` 与当前绑定标记，bind 前可直接确认设备在哪颗 hub。
- 映射来源：USBPcap 服务的实例顺序（`HKLM\SYSTEM\CurrentControlSet\Services\USBPcap\Enum`）
  对应 `USBPcapN`，设备归属用 CfgMgr32 父链上溯到 `USB\ROOT_HUB`（后端新增
  `core/usb_topology.py`）。
- `usb list` 默认表格去掉「实例 ID」列（`--json` 仍保留），避免加 hub 列后过宽。

## 0.33.2（2026-11-19）

- `transfers --follow` 带 `--vid/--pid` 时，先检查当前抓包里有没有该设备的描述符；没有就
  立即提示「过滤不会命中、先 stop/start 再插拔；仍没有则换 USBPcap2」，不再静默等待。

## 0.33.1（2026-11-19）

- `transfers --vid/--pid` 没有命中时区分两种情况：完全没抓到数据 vs 抓到了但映射不到该
  VID/PID（设备在 capture start 前已枚举），后者给出「重启抓包再插拔」的下一步；
  `--follow` 的等待提示也带上过滤条件。

## 0.33.0（2026-11-19）

- 收敛 `omni usb` 命令面：
  - 删除未实现的 `usb capture replay`（help 里像能用，实际只返回里程碑提示）；
  - `usb capture doctor` 与 `usb doctor` 是同一处理器，合并为 `usb doctor`；
  - 文档/skill 同步：设备入口是 `usb list`，环境诊断是 `usb doctor`，抓包生命周期是
    `capture bind → start → transfers/detail → stop`。

## 0.32.0（2026-11-19）

- 新增 `usb capture bind` / `usb capture unbind`：绑定默认 root hub（写入用户级
  `cli.config.json`），之后 `capture start` 不用再传 `--device`。优先级：显式 `--device` >
  绑定 > 环境中唯一的一个；多个又没绑定时报错并列出可选值。
- `usb capture doctor` 显示当前绑定的 hub。

## 0.31.1（2026-11-19）

- `usb capture transfers` 的 `--device` 只接受设备地址；传 root hub 路径（`\\.\USBPcap1`）时
  直接提示「这里是设备地址、root hub 在 capture start 里选」，不再抛 argparse 的 invalid int。
- `usb capture transfers --endpoint` 支持 `0x81` 十六进制写法。

## 0.31.0（2026-11-19）

- `usb capture transfers` 新增 `--vid` / `--pid`：按抓包里的设备描述符映射到设备地址后过滤视图
  （要求抓包期间抓到该设备的 GET_DESCRIPTOR）；后端 `/api/usb/transfers` 同步支持
  `vid` / `pid` 参数。

## 0.30.1（2026-11-19）

- 修复子命令帮助错行：argparse 计算帮助列时少算 2 列缩进，最长命令名（如 `transfers`）
  被挤到下一行；现在所有子命令组（`usb capture`、`usb winusb`、`serial`、`net` 等）都对齐。

## 0.30.0（2026-11-19）

- 新增 `omni usb list`：列出系统 USB 设备（VID/PID、描述、驱动服务、实例 ID），支持
  `--vid` / `--pid` / `--driver` 过滤与 `--json`；`usb winusb list --all` 保留为等价入口。

## 0.29.2（2026-11-19）

- `usb capture transfers` 的控制传输在数据列首行显示 SETUP 八字节（`S:` 前缀，如
  `S:80 06 00 01 00 00 12 00`），`--no-setup` 可关；需要后端列表接口返回 `setupHex`
  （源码后端重启即可，旧后端只是不显示这一行）。

## 0.29.1（2026-11-19）

- 数据列默认 8 字节/行在 120 列控制台也能放下（摘要列下限从 24 收到 16），不再退化成 4 字节。
- 「OMNI CLI Shell」优先在 Windows Terminal 中打开（`wt.exe`，滚动历史不会被打断），
  没装或加 `-NoTerminal` 时退回当前控制台。

## 0.29.0（2026-11-19）

- `omni usb capture start --device USBPcap1` 这类短名会补全成 `\\.\USBPcap1`：USBPcapCMD
  的 `-d` 只认设备路径，传短名会立即退出且不报错，表现为「已开始捕获」但一条传输都没有。
- `omni usb capture doctor` 的「可抓 root hub」改为打印设备路径，可直接复制给 `--device`。
- `omni usb capture transfers` 新增「数据」列（排在摘要之前，和 Bus Hound 一致）：payload 以
  hex 按行显示，默认每行 8 字节，`--data-per-line 4|8|16` 可调，窗口过窄时自动降到 4，
  超长部分用 `…` 标注；`--data-bytes N` 控制显示字节数（默认 64，0 表示隐藏该列）。
- 表格渲染按终端显示宽度对齐（CJK 记 2 列），支持单元格内换行；整表超宽时先压摘要列，
  中文表头不再错位，数据列不会因窗口折行而跑到行首。
- 已安装 GUI 的后端查找不再依赖 C 盘默认路径：CLI 从注册表 `Uninstall` 键的
  `InstallLocation` / `DisplayIcon` / `UninstallString` 反推安装根目录，任意盘符、
  per-user 与 per-machine 两种安装都能复用；`backend start` 失败提示改为列出实际
  检查过的目录，并点名 `OMNI_LINK_HOME` / `OMNI_BUS_HOME`（原先误指 `OMNI_*_STATE_DIR`）。
- 新增 `scripts/dev-bus.ps1`：一键停掉现有后端并改用源码后端。
- 安装包新增「OMNI CLI Shell」开始菜单入口（`scripts/omni-shell.ps1`）：打开就是一个已配置好
  `omni` 的终端（类似 ESP-IDF Command Prompt），自动识别安装版 / 源码版；USB 抓包右键选
  「以管理员身份运行」。
- `scripts/build-exe.ps1` 补 UTF-8 BOM：Windows PowerShell 5.1 下无 BOM 会把中文字符串按 GBK
  解码，脚本直接解析失败。

## 0.28.1（2026-11-18）

- CLI 呈现统一到 `python -h` / `pip -h` 的风格：帮助只做缩进对齐与按显示宽度折行，
  不加颜色和符号装饰；分组标题改用英文（`Backend` / `Debug & Flash` / `Project Build` /
  `Serial / Network / USB`），栏目名为 `commands:`，示例块统一为 `Examples:`。
- 示例块改用 `RawDescriptionHelpFormatter` 渲染，保持逐行排版（此前会被 argparse 压成一段）。
- 帮助文案统一：`缺省` 改 `默认`、`枚举` 改 `列出`、去掉与 `--timeout` 重复的逐命令超时说明、
  统一「查询状态」「开启/关闭」等句式。
- `omni build` 输出去掉 `›` / `✓` / `✗` / `·` 等装饰，结论行改为纯文本（着色仍由 `--color` 控制）。
- `omni usb capture open` 的解析进度只在终端原地刷新，管道/重定向下不输出。
- `build.ps1` 默认一次构建三种产物（exe + wheel/portable zip + Setup.exe）；
  只想出 exe 用 `-Exe`，跳过安装包用 `-NoInstaller`，跳过发布包用 `-NoRelease`。

## 0.28.0（USB 能力）

- 新增 `omni usb` 命令组：诊断、抓包、描述符、请求、回归用例。
- 抓包：`doctor`、`capture start|stop|status|transfers(--follow)|detail|devices|open|save`。
- 描述符：`desc parse|validate|build|emit|template|from-capture`（hex / JSON）。
- 请求：`usb cdc`（复用串口，含 BREAK）、`usb hid`（报告级）、
  `usb winusb`（控制/批量/中断、pipe 控制、echo、list --all、--capture 联动）。
- 测试：`usb test run|list`，支持离线 pcap 断言与真机动作步骤，输出 JSON / JUnit。
- `serial` 新增 `break` 端点；顶层命令分组改为「串口 / 网络 / USB」。

## 0.24.0（独立项目首版）

- 从 OMNI Link 仓库（`python/omni_cli/`）拆分为独立仓库，git 历史随迁。
- 目录改为标准 Python 布局：包在 `omni_cli/`，测试在 `tests/`，打包/发布脚本在 `scripts/`。
- 后端定位不再假定"包目录上两级是 omni-link"：环境变量 → 持久化配置 → 仓库布局探测（含 submodule 布局）。
- 运行时文件（`.backend.log` / `.backend_runtime.json` / `cli.config.json`）统一写用户级目录，避免弄脏 submodule。
- 新增 `scripts/build-exe.ps1`（PyInstaller 单文件 exe），`cli-release.ps1` 改为调用它。
- `omni backend status` 输出后端 `protocol`；后端协议高于本 CLI 支持版本时给出一条升级提示。

## 0.22.0（未发布）

- **移除离线工具链打包**：不再产出 `omni-toolchain.exe`，也不再附带 `toolchains/`、
  `tools/`、`scripts/build-toolchain-offline.ps1`、`scripts/prepare-tools.ps1`。
  构建工具（cmake / ninja / 编译器）改由用户环境提供：显式覆盖环境变量 →
  可选工具目录（存在才生效）→ 系统 `PATH`；`omni toolchain` 仍可查看解析结果。
- 安装包与 `package.json` 同步去掉 `toolchain:package` / `package:with-tools`，
  以及 `toolchain/omni-toolchain.exe` 这项 extraResources。

## 0.21.0（2026-10-23）

- `omni build` 输出重做（仍然逐行实时转发，不缓冲、不过滤）：
  - 头部 3 行给出工程/板·编译器·类型/构建目录，配置与构建命令显示缩写（`-v` 打全量）；
  - 结尾给结论：成功 = 步数 + 耗时 + `Program Size` + 产物；失败 = exit + 失败目标数 + 首个错误 + 日志路径；
  - **修复重复**：失败时不再把已经流式打印过的整份日志往 stderr 重打一遍（实测每次多 41 KB）；
  - 新增 `--color auto|always|never`（TTY 自动着色，`NO_COLOR`/`OMNI_CLI_COLOR` 可覆盖），
    Windows 控制台自动开启 VT；
  - 全量原始日志落盘 `<build-dir>/build.log`（无 ANSI），`--json` 新增
    `configure_seconds` / `build_seconds` / `log_path` / `steps` / `failed_targets` / `first_error` / `failed_phase`。
- `-v` 恢复语义：显示完整命令；此前 `stream_build` 恒为真，`-v` 实际无效。
- 修复源码运行时 `python -m omni_cli` 的 PYTHONPATH 继承问题：configure 阶段
  （CMake 在构建目录里起子进程）不再报 `No module named omni_cli`。
- 新增 `omni toolchain`（`--json`）：显示 cmake / ninja / clang / gcc / cbuild
  的解析来源。安装目录的 `tools/` 默认前插到 `PATH`，缺失时回退系统环境；
  显式覆盖用 `OMNI_CMAKE` / `OMNI_NINJA` / `OMNI_CLANG` / `OMNI_GCC` / `OMNI_CBUILD`。
- `-t flash/run` 同时接受 `omni.axf`（AC6）与 `omni.elf`（GCC/CLANG）。
- 新增独立 `omni-toolchain.exe`（离线工具链安装器）与 `omni toolchain` 的
  `env` / `shared` / `app` / `system` 来源显示；工具链默认装到
  `%LOCALAPPDATA%\OMNI\toolchains`，不再塞进主安装包。

## 0.16.0（2026-10-22）

- `omni config bsp` 的 map 自动发现优先看 `build/<board>/**/*.map`：此前会抓到 `Listings/`、`Objects/`、`out/` 下的陈旧/其它板的 map，把不属于本板的设备实例写进 `bsp_config.h`（例如 f103cb 里多出 `_dev_gpioe`）。
  设备来源的正则本身没问题，`GPIO_DEVICE_DEFINE(gpiob, GPIOB)` 能正确解析成 `_dev_gpiob`。
## 0.15.0（2026-10-22）

- `omni build` 支持 GCC 产物：`omni.elf`（GCC/CLANG）与 `omni.axf`（AC5/AC6）并存识别；
  GCC 侧没有 armlink 的 `Program Size`，改从 `omni.size.txt`（`arm-none-eabi-size`）
  解析 `gnu_size`（text/data/bss）并在输出与 `--json` 里给出。
## 0.14.0（2026-10-22）

- `omni config bsp` 生成的 `bsp_config.h` 内容稳定化：注释不再写入「来自 linker map /
  源码扫描」这类随构建状态变化的信息，避免 configure 期（map 还不存在）与构建后
  生成不同字节、造成无意义 diff。来源信息仍打印在日志里。
## 0.13.0（2026-10-22）

- `omni build -t` 目标体系（对齐 `west build -t`）：
  - `-t size` → 构建 `omni-size-<project>` 目标；
  - `-t clean` → 等价 `--clean`；
  - `-t flash` / `-t run` → 构建完成后调用 `omni flash program <omni.axf>`（`--runner-arg` 透传参数）；
  - 其它值 → 原样透传给 `cmake --build --target`。
- runner 与 CMake 配置统一使用「当前 CLI」（PATH 上版本更低时自动退回 `python -m omni_cli`）。
## 0.12.0（2026-10-22）

- `omni build` 对齐 west 的行为：
  - **默认跳过 CMake 配置**（构建目录已有 `CMakeCache.txt` 时），`--cmake` 强制重新配置；
  - 构建目录与上下文绑定：cache 里的 board/compiler/build-type 不一致时报错并提示 `--clean`；
  - 新增 `-t/--target`（只构建指定目标，如 `omni-size-template`）；
  - 新增 `-o/--cmake-arg`（透传 cmake 参数，注意写成 `--cmake-arg=-DFOO=1`）；
  - `-t` 让给 `--target`，构建类型改用 `--build-type`。
## 0.11.0（2026-10-22）

- 新增 `omni build`：本地 CMake 配置 + 构建（Ninja），产物路径与尺寸直接返回：
  - 构建目录固定 `<project>/build/<board>/<COMPILER>/<buildtype>`；
  - `--clean` / `--configure-only` / `-j` / `--json` / `-v`；
  - 自动把「当前 CLI」传给 CMake（`-DOMNI_CLI` 或 `-DOMNI_CLI_PYTHON`+`-DOMNI_CLI_MODULE`），
    不再依赖 `PATH` 上的 omni 版本。
- `omni config bsp` 的 map 自动发现增加 `build/**/*.map`（CMake 产物目录）。
## 0.10.0（2026-10-22）

- 新增 `omni modules`：`list` / `check` / `generate`（本地命令，不依赖后端）：
  - 扫描 `modules/<dir>/omni/module.yml` 与 `omni/modules/<name>/module.yml`
    （后者对应 Zephyr 的 `cmake-ext`，用于上游镜像仓库）；
  - `generate` 写出 `omni/cmake/omni_modules.cmake` 与 `omni/Kconfig.modules`，
    `--check` 校验生成物是否漂移（不一致返回 2）。
## 0.9.0（2026-10-22）

- 新增 `omni boards`：`list` / `show` / `check` / `sync`（本地命令，不依赖后端）：
  - 板事实来自 `omni/boards/<board>/board.yml`；
  - `check` 比对工程 `boards/<board>/startup/*` 与 HAL 模块里的原始文件；
  - `sync` 只补缺失文件，默认不覆盖已有文件，可生成 HAL 配置头模板。
- 新增依赖 `PyYAML>=6.0`。
- README：修正 `project` 段标题为 `config`。
## 0.8.0（2026-10-22）

- 新增 `omni file`：
  - `info`：解析 bin/hex/elf 的格式、大小、段信息；
  - `checksum`：本地计算 modbus-crc16 / crc16-ccitt / crc32 / add8 / xor8 / add16，
    支持 `--start` / `--end` 字节范围。
- 新增 `omni flash compare <file>`：对比目标 Flash/RAM 与固件文件，返回首个不一致地址、
  差异总数与差异列表（`--max-diffs` / `--fail-fast`），不写目标。
- 新增 `omni tool map <file.map>`：解析 ARM 链接器 map，输出 ROM/RAM 使用、区域、
  分类与 ROM Top 条目。
- 后端新增 `POST /api/probes/{uid}/flash/compare`；Flash 地址对比前自动
  `reset_and_halt`，避免读到陈旧 Flash。

## 0.7.0（2026-10-21）

- **破坏性变更**：`omni project` 重命名为 `omni config`，子命令 `generate`（默认）/ `menuconfig` / `bsp` / `sync-keil`；不保留旧命令。
- **破坏性变更**：板级选项 `--target` 改为 `-b/--board`；`probe connect --target` 仍表示芯片型号，未变。
- **破坏性变更**：环境变量 `OMNI_TARGET` 改为 `OMNI_BOARD`。
- 包结构：`omni_cli.project` → `omni_cli.config`；`context` 上提为 `omni_cli.context`。
- 命令注册改为单一来源（`commands.add_all_parsers`），新增命令不必再改 `cli.py`。
- 启动器路径（omni-emb 侧）：`omni/scripts/omni_project/omni_project.py` → `omni/scripts/omni_config/omni_config.py`。

## 0.6.0（2026-10-21）

- 新增运维与设备信息命令：
  - `omni system info`（后端/数据库/Python/pyOCD 版本与设备库统计）；
  - `omni commander reset|cancel`；
  - `omni probe jlink-devices`（J-Link 设备库检索，配合 `--jlink-device`）；
  - `omni device flm-info <file.FLM>`（自动提取 Flash 参数供 `device custom`）；
  - `omni rtt send --file <path>`（发送文件原始字节）。

## 0.5.0（2026-10-21）

- 新增 `omni monitor`：ELF/符号、监视变量增删改、采样 start/stop/pause/resume、
  目标内核 run/halt/reset/state、历史读取（`read`，支持 `--follow`）与 CSV 导出。
- `monitor var add --symbol` 自动解析符号地址/类型；数组必须 `--index`，越界/歧义会拒绝。
- `SessionRecorder.read_range` 读取前 flush 当前文件，采样进行中即可读到最新样本，
  支撑 `monitor read --follow`。

## 0.4.0（2026-10-21）

- 新增 **临时挂包**：`omni probe connect <uid> -t <part> --pack <file.pack>`（可重复）。
  行为对齐 pyOCD `--pack`：只注册到当前后端进程的 `TARGET`，不复制文件、不写设备库，
  `backend stop/restart` 后失效；同一后端内的后续命令无需重复 `--pack`。
- 新增 `omni pack` 命令组：`list(show)` / `preview` / `import` / `remove`，复用 GUI
  「设置 → 芯片管理」的 `/api/packs` 能力。
- `probe connect` 增加 pyOCD 风格别名：`-t/--target`、`-f/--frequency`（支持 `4m`、
  `2.5khz`）、`-M/--connect`；`probe target --pack` 可在切换目标时挂包。
- Pack 生命周期修正：卸载只删除本 Pack 拥有的 `TARGET` 键，内置型号与其它 Pack 的
  同名型号不被误删；安装清单路径失效时按 filename 从 `packs/` 自愈；`device list`
  不再把 Pack 芯片误标为“不可烧录”。
- 新增能力缺口评审：`docs/tech/cli-coverage.md`（pyOCD CLI 与应用端 REST/UI 对照）。

## 0.3.2（2026-10-21）

- `omni project` 的人类可读成功摘要改为 ASCII/英文（`Project configuration generated.`
  等），避免在 Keil 的 GBK 控制台里显示为乱码；错误前缀也改为 `Error:`。
- 配套修复 CMSIS `execute`：项目目录改为通过 `$input(1)$` 传递，避免
  `$ProjectDir$` 在 `run` 中展开为空导致 `--project-dir: expected one argument`。
- 启动器最低版本提升到 `0.3.2`。

## 0.3.1（2026-10-21）

- 修复 `omni project sync-keil` 的 FatFs 规则：`CONFIG_FATFS` → `CONFIG_FS_FATFS`
  （当前 omni 框架使用 `FS_FATFS`，旧符号导致 `fatfs_arch.c` 不会同步进 Keil 工程）。
- 修复 `omni project menuconfig` 在找不到 `menuconfig` 命令时遗留临时
  `omni-app-*.Kconfig` 的问题。
- 补充 `FS_FATFS`、`--stop-on-change`、`menuconfig` 清理的离线回归测试。

## 0.3.0（2026-10-21）

- 产品名统一为 **OMNI CLI**；Python 包 `omnilink_cli` → `omni_cli`。
  发行名 `omni-cli` 和命令 `omni` 不变；开发态调用改为 `python -m omni_cli`。
- 新增本地命令 `omni project`：
  - `config`：Kconfig 合并、`omni_config.h`、`bsp_config.h`，可选 MSP / Keil 同步；
  - `menuconfig`：交互式配置；
  - `bsp`：独立生成 `bsp_config.h`；
  - `sync-keil`：按已有 `.config` 同步 Keil 工程，默认全部 `*.uvprojx`。
- 工程配置逻辑从 `omni-emb/omni/scripts` 重新实现到 CLI；旧脚本保留作参考/备份，
  不再被 CLI 调用。
- 新增 `kconfiglib` 依赖（`config` / `menuconfig`）；`bsp` / `sync-keil` 不需要它。
- 新增 `omni-emb/omni/scripts/omni_project/omni_project.py` 薄启动器，供 Keil/CMSIS 构建钩子调用。

## 0.2.3（2026-10-20）

- 修复 `rtt read --since <过期游标> --json` 的 stdout 被中文警告污染、无法被
  `ConvertFrom-Json` 解析的问题：`--json` 模式不再向 stderr 输出 `session_reset`/`lost`
  警告，改为在 JSON 响应中增加 `warning` 字段；stdout 始终是纯 JSON/JSONL，人类可读模式
  的警告仍在 stderr。
- `rtt read --json --out FILE` 不再输出“已追加写入”stderr 提示，避免合并捕获时污染 JSON。

## 0.2.2（2026-10-20）

- 修复 `flash erase --type chip` 后 `program` 内部校验误报 `Verify failed at 0x08000000`：
  Flash 算法写完后调试口在复位前可能读到陈旧内容。`program` 的内部校验与独立
  `flash verify` 现在先 `reset_and_halt` 再读取；`erase` / `fill`（Flash）结束也会复位一次。
- 修复 `flash fill`：导入路径改为 `pyocd.flash.loader`（原 `flash_loader` 不存在）；
  Flash 填充使用 `chip_erase="sector"`，并校验范围落在单个 region 内。
- `flash fill --value` 支持 `0x55` 等十六进制写法（仍限制 0-255）。
- RTT `--since`：`seq` 改为在同一后端进程内跨 `rtt start` 单调递增（只清缓存、不重置编号），
  旧会话的 `next_seq` 可继续作为游标；后端重启后才从 1 开始，并返回 `session_reset` 提示，
  不再静默返回 0 字节。
- `probe list` 新增 `--refresh`；文档说明其状态来自 1~2s 监控快照，连接权威状态用
  `probe status`。
- 文档明确 `flash reset`（默认复位后运行）与 `debug reset`（默认复位并暂停）的默认值相反。

## 0.2.1（2026-10-20）

- Flash 操作前自动停止 RTT 轮询（Flash 算法需要独占 SWD）：修复 RTT 会话运行时全片擦除
  被 30s 超时掐断、重试排队超时的问题；响应中的 `rtt_stopped` 告知是否自动停止。
- `flash program` / `erase` 默认 HTTP 超时提高到 **180s**；`verify` / `blank-check` /
  `read` / `fill` 为 120s（仍可用 `--timeout` 覆盖）。
- `flash erase --json` 返回 `bytes_erased`，不再返回误导性的 `bytes_written: 0`；
  各操作只输出本操作有意义的计数字段。
- 同一探针的 Flash 操作串行化：重复请求立即 409，避免客户端超时后并发擦除/烧录。
- 修复 `debug halt` 后立即 `debug regs` 的偶发竞态：RTT 轮询与寄存器读取共享 target
  （现通过调试协调锁串行），且 Zone 的 halt 不再被 RTT 自动 resume 覆盖。
- 文档修正：`commander exec list` 是 pyOCD 的探针/目标列表，列出 pyOCD 命令应使用
  `commander exec help`。

## 0.2.0（2026-10-20）

- **新增命令 `omni rtt read`**：读取 SEGGER RTT 上行数据。支持 `--follow`（持续跟踪）、
  `--duration`、`--out`（原始字节落盘）、`--channel`、`--since`、`--json`（follow 为 JSONL）。
- `probe connect`：`--target` 改为必填（帮助与 argparse 双重标注）；`--speed` 校验
  5 kHz ~ 50 MHz 并给出 `Hz/kHz` 单位提示；连接失败回落到 `disconnected`，修正参数后可直接重试。
- `commander exec`：命令之后出现的已知全局选项（`--uid/--backend-port/--timeout/--managed/--json/--quiet`）
  自动前移，`--json` 在任意位置均可用。
- `flash verify --json`：不再返回误导性的 `bytes_written`，改为 `bytes_verified`。
- `debug regs` / `debug status`：会话失效时返回 `success:false` 与非零退出码；
  寄存器接口区分“目标运行中（409，提示先 halt）”与“会话失效（503）”。
- 修复管道/重定向下中文输出 `�`（U+FFFD）：CLI stdout/stderr 显式固定 UTF-8，后端日志同步修复；
  构建脚本新增源码编码检查与打包后帮助输出校验。
- 后端配套：RTT 上行环形缓存（REST 与 WebSocket 共用）、探针列表状态快照、
  connect/set-target/寄存器读取的 HTTP 超时、commander 调试锁有限等待。

## 0.1.0

- 首个版本：`backend` / `probe` / `target` / `flash` / `commander` / `debug` / `device` / `rtt` 基础命令。
