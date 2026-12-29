# OMNI CLI（`omni`）

把 OMNI Link 的调试能力（探针、烧录、RTT、设备库、Commander）和 OMNI 工程配置能力统一到一个命令行入口，便于脚本化、CI 与自动化测试。

> 本仓库是独立项目：OMNI Link / OMNI Bus **不再内置** CLI，`omni` 由本仓库单独
> 安装（portable zip / wheel / 安装脚本 / NSIS 安装器）。调试/烧录命令仍通过 HTTP 调用后端；
> backend 作为独立 bundle，由 NSIS 安装器组件页或 `omni backend install` 安装和管理。

## 定位

OMNI CLI 的命令按依赖分三类（`omni -h` 里按 `Backend` / `Debug & Flash` /
`Project Build` / `Serial / Network / USB` 分组显示）：

- **调试/烧录类**：`backend` / `probe` / `target` / `flash` / `commander` / `debug` / `monitor` / `rtos` / `device` / `pack` / `rtt` / `system` / `file` / `tool`。
  它们是 link 后端的瘦客户端，通过 HTTP 复用 REST 接口，不复制后端业务逻辑。
  （例外：`file checksum` 纯本地计算，不需要后端。）
- **总线工具类**：`serial` / `net` / `usb`。bus 后端的瘦客户端，命令组默认路由到
  bus 服务（`--service bus` 可显式重复；指定其他服务会报用法错误），收发共用 GUI 串口页的同一后端实例与接收环形缓存。
  `usb` 覆盖描述符、WinUSB 请求、USBPcap 抓包与回归用例，依赖见
  [docs/requirements.md](docs/requirements.md)。
- **工程构建类**：`omni build`、`omni toolchain`、`omni boards`、`omni modules`。本地执行，
  不经过后端；配置、头文件与导出物由 `omni build` 驱动的 CMake configure / target 生成。

```
omni (本包)
  ├── HTTP ──▶ OMNI Link Python 后端 (server.py) ──▶ 调试探针 ──▶ 目标芯片
  ├── 本地 ──▶ omni_cli.builder ──▶ CMake configure/build ──▶ 配置头文件/固件/导出物
  └── 本地 ──▶ file checksum ──▶ 原始文件字节校验和
```

因此：**调试/烧录命令需要后端；`omni build` 与 `omni file checksum` 不需要后端，也不需要探针。**

## 版本记录

当前版本 **0.74.0**（支持 link protocol 2；ESP 设备统一通过 `probe` / `flash` / `debug` 路由到独立 `esp` 后端）。本版重做安装器的 backend 选择页，完整显示各组件版本号并调整文字行距；选中的 backend 合并为一次 `omni backend install` 调用批量安装，安装器改用 zlib 压缩。`omni backend install` 也支持一次传入多个 bundle 路径，zip 安装改为直接解压到 store 内 staging，去掉重复复制。完整历史见 [docs/changelog.md](docs/changelog.md)。

## 安装

本仓库可单独克隆使用；GUI（OMNI Link / OMNI Bus）不再把它作为 submodule 内置。

### 方式一：wheel 安装（推荐，日常开发）

本方式会在仓库内创建 `.venv` 并把 `omni` 装进去；只是想在源码上跑一下命令，可直接用
[方式二](#方式二源码直接运行开发调试零安装)。

在 omni-cli 仓库根执行：

```powershell
powershell -File scripts\cli-package.ps1
```

该脚本会：`uv build --wheel` → `uv pip install` 到仓库 `.venv` → 记录 link 后端目录 → 验证 `omni --version`。
后端目录按以下顺序自动探测：`-BackendDir` 参数 → `OMNI_BACKEND_DIR` → 本仓
`vendor/omni-backend/link` → 同级 `omni-backend/link` → 旧布局 `omni-link\python`。

安装后 `omni` 位于 `.venv\Scripts\omni.exe`，激活 venv 后可直接使用：

```powershell
omni --version
omni -h
```

> `omni build` 需要本机的 CMake、Ninja 与目标编译器；`omni build -t menuconfig`
> 使用 omni-embedded 随仓的 `kconfiglib`/`menuconfig`，运行 CMake 的 Python
> 在 Windows 上还需要 `windows-curses`（`pip install windows-curses`）。

可用参数：

| 参数 | 说明 |
| --- | --- |
| `-NoBuild` | 跳过构建，仅重装已有 wheel |
| `-StartBackend` | 安装后顺带启动常驻后端 |
| `-BackendDir` | 显式指定 omni-link 的 `python/` 目录 |

### 方式二：源码直接运行（开发调试，零安装）

`.venv` 只有跑过方式一（`cli-package.ps1`）之后才存在；没装也能直接跑源码，
在仓库根用系统 Python 即可：

```powershell
cd D:\workspace\embedded\omni-cli

python -m omni_cli -v           # 版本
python -m omni_cli -h           # 分组帮助
python -m omni_cli probe list   # 需要后端；未启动时提示「未找到正在运行的后端」属预期
```

> 已按方式一建好 venv 的话，把 `python` 换成 `& ".\.venv\Scripts\python.exe"` 同样成立。
> 直接用 `& ".venv\Scripts\python.exe"` 而 `.venv` 不存在时，PowerShell 会报
> `&: 无法加载模块 '.venv'` —— 这不是命令本身的问题，改用上面的系统 `python` 即可。

- 必须在仓库根执行：`-m` 从当前目录加载 `omni_cli` 包，换目录会 `No module named omni_cli`。
- `probe` / `flash` 等命令仍需要后端；只验证帮助和版本不需要。
- 本地构建命令需要本机 CMake/Ninja/编译器；CLI 自身的第三方依赖只有 `PyYAML`。
- 改完源码立即生效，不用重装；只有 `omni.exe` / wheel 产物需要重新构建。

> 两种方式并存：wheel 安装后源码改动需要重跑一次 `cli-package.ps1` 才会生效。

### 方式三：CLI-only 独立发布（不打包整个应用）

```powershell
.\scripts\cli-release.ps1
# 或只重建可执行文件
.\scripts\build-exe.ps1
```

产物：

```text
dist\cli-release\omni-cli-<version>-win64.zip
dist\cli-release\omni_cli-<version>-py3-none-any.whl
dist\cli-release\SHA256SUMS.txt
dist\omni.exe
```

zip 内包含 `omni.exe`、`README.md`、`LICENSE`、`install.ps1`、`uninstall.ps1`
和 `SHA256SUMS.txt`。安装脚本默认装到
`%LOCALAPPDATA%\Programs\OMNI CLI\bin` 并加入用户 PATH。

可选参数：

```powershell
# 只重打 zip，不重新构建 exe/wheel
.\scripts\cli-release.ps1 -SkipBuild -SkipWheel

# 不生成 zip，只保留组装目录
.\scripts\cli-release.ps1 -NoZip -KeepStaging

# 代码签名（可选）
.\scripts\cli-release.ps1 `
  -PfxPath .\certs\omni.pfx -PfxPassword "******" -RequireSigned
```

> portable zip 不内嵌调试后端；下载或随应用附带的 backend bundle 可用
> `omni backend install <含 manifest 的目录或 zip>` 安装到用户级 store，之后
> `probe/flash/debug/rtt` 可由 `omni backend start` / `--managed` 独立启动。
> `omni build`、`boards`、`modules`、`toolchain` 等本地命令始终不需要后端。
> 迁移窗口内仍兼容已安装 GUI 自带的后端，或 `OMNI_BACKEND_DIR`/`OMNI_BACKEND_SERVER`。

### 方式四：GUI 安装器交付

GUI 仓库（OMNI Link / Bus / Motor）不再带 `vendor/omni-backend`、
`vendor/omni-cli` 子模块，也不自行编译 backend/CLI。它们用各自的
`omni-artifacts.lock.json` 固定所需版本，构建时从此处生成的制品目录暂存
**CLI-only 核心安装器**（`*-core-setup.exe`）和所需 service bundle zip；安装器先装 CLI，
再交给 `omni backend install` 登记到共享 store。面向用户的 CLI 安装器则内嵌四个 backend，
通过组件页选择安装（见上节）。

## 构建与发布

```powershell
.\build.ps1                      # 默认一次出三种：exe + wheel/portable zip + Setup.exe
.\build.ps1 -Exe                 # 只构建 dist\omni.exe（PyInstaller 单文件）
.\build.ps1 -NoRelease           # 跳过发布包，只出 exe + Setup.exe
.\build.ps1 -NoInstaller         # 跳过安装包（未装 NSIS 时）
.\build.ps1 -BumpVersion minor   # 先升 CLI 版本再构建（只改 omni_cli/__init__.py）
.\build.ps1 -Plan                # 只打印将执行的命令，不构建
```

`build.ps1` 只是编排，实际工作在 `scripts/build-exe.ps1`（exe）、
`scripts/cli-release.ps1`（发布包）与 `scripts/make-installer.ps1`（NSIS 安装包）。

`build.ps1` 的安装器步骤要求 `dist\release\omni-artifacts.json` 与其中引用的
`dist\release\bundles\` 文件已经存在；缺失时会在构建前直接报错并提示先运行
`scripts\build-artifacts.ps1`，不会再静默生成只有 CLI 的“完整”安装包。
`build.ps1` 不构建 backend bundle；构建完成后会通过 `scripts\build-artifacts.ps1`
刷新清单，四个服务 bundle 齐全时重新生成 `omni-offline-backend-*.zst`。单独调用
`scripts\make-installer.ps1` 且只需 CLI-only 安装器时，需显式传 `-NoBackends`。

版本号唯一来源是 `omni_cli/__init__.py`；构建默认不改版本。`-BumpVersion patch|minor|major`
会在构建前显式递增该文件；`README.md` 当前版本段、`docs/changelog.md` 的发布说明与
`skills/omni-cli/SKILL.md` 版本文案仍需人工同步后再提交。离线 zst 制品版本也在同一文件手工修改：
`OFFLINE_BACKEND_VERSION`（offline-backend）与 `OFFLINE_TOOLCHAIN_VERSION`（offline-toolchain）。

### 发布制品（GUI 的唯一来源）

```powershell
git submodule update --init --recursive
.\scripts\build-artifacts.ps1                 # 默认构建 CLI Setup + 四个服务 bundle + offline-backend zst
.\scripts\build-artifacts.ps1 -Services link,bus
.\scripts\build-artifacts.ps1 -BumpVersion minor -SkipCli   # 只升版本并重建 bundle/离线包（复用已有 CLI setup）
```

输出到 `dist\release\`：

```text
OMNI-CLI-<version>-x64-setup.exe
OMNI-CLI-<version>-x64-core-setup.exe  # 供桌面应用安装器内嵌的 CLI-only 安装器（不嵌 backend）
bundles\omni-<service>-backend-<version>-win-x64.zip
omni-offline-backend-<version>-win-x64.zst   # 四服务齐全时按 OFFLINE_BACKEND_VERSION 生成
omni-offline-toolchain-<version>-win-x64.zst # 可选，build-toolchain-archive.py 产出后自动收录
omni-artifacts.json          # 版本、协议、文件、SHA-256
SHA256SUMS.txt
```

`build-artifacts.ps1` 的版本只读取 `omni_cli/__init__.py` 与各后端 `backend-manifest.ini`，
默认不递增；`-BumpVersion patch|minor|major` 仅递增 CLI 的 `__version__`（仍需同步
changelog/README/skill）。四服务 bundle 齐全时，脚本最后调用
`scripts/build-offline-backend.py` 生成/覆盖 `omni-offline-backend-<version>-win-x64.zst`，
版本取 `omni_cli/__init__.py` 的 `OFFLINE_BACKEND_VERSION`（不再按内容自动复用或递增）；
`scripts/build-toolchain-archive.py` 同样默认取 `OFFLINE_TOOLCHAIN_VERSION`，两者都可用各自的
`--version` 临时覆盖。`-Services` 子集构建不会生成全量离线包（沿用已有最新 zst）；
`-SkipOfflineBackend` 可显式跳过。

`omni-cli/vendor/omni-backend` 是 backend 源码的固定版本来源；bundle 的
`backend-manifest.ini` 仍由 backend 构建脚本生成。应用安装器不再复制私有 backend
到 `resources\python`，而是把 bundle zip 作为离线载荷，用
`omni backend install <zip>` 安装到用户级 store。

ESP 服务 bundle 还会按 backend 的构建脚本收集 OpenOCD、Xtensa GDB 和 esptool
sidecar；本机没有通过 `IDF_TOOLS_PATH` 暴露 ESP-IDF 工具时，用
`OMNI_OPENOCD`、`OMNI_GDB`、`OMNI_ESPTOOL_SITE_PACKAGES` 显式指向已安装的工具。

安装包行为：

- 按用户安装到 `%LOCALAPPDATA%\Programs\OMNI CLI\bin`，无需管理员；
- 自动把该目录加入用户 PATH，卸载时移除；
- 安装器内嵌 link / esp / bus / motor 四个 backend bundle：GUI 安装时可在选择页勾选要安装的服务
  （名称后显示完整版本号，默认全选），
  并在「Backend 安装位置」页选择共享 store 根目录（默认 `%LOCALAPPDATA%\omni\bundles`；
  已有 `OMNI_BACKEND_HOME` 时预填该路径）；安装器会把选定路径写入用户级 `OMNI_BACKEND_HOME`，
  再用一次 `omni backend install <zip...>` 把选中的 backend 安装到该 store。
  CLI 与 OMNI Link / Bus / Motor 共用这个 store；
- 静默安装 `/S` 默认只安装 CLI（供桌面应用安装器嵌入，保持原有行为）；需要静默安装全部
  backend 时用 `/S /WITH_BACKENDS`。不选 backend 或只装 CLI 时，仍可随时用
  `omni backend install <zip|zst>`（或离线 zst）安装到 `OMNI_BACKEND_HOME` / 默认 store；
- 离线全量包 `omni-offline-backend-*.zst` 与 `omni backend install` 继续保留；
  toolchain 归档独立可选，不并入 CLI 安装包；
- 在开始菜单创建「OMNI CLI Shell」：打开即是一个已配置好 `omni` 的终端（类似 ESP-IDF
  Command Prompt），优先在 Windows Terminal 中打开（滚动历史不会被打断），横幅显示
  CLI 路径与后端状态；
- 在「应用和功能」里注册卸载项，支持静默安装/卸载（`/S`）；
- 卸载 CLI 不删除共享 backend store（可先 `omni backend remove` 或用 CLI 命令管理版本）；
- `makensis` 找不到时自动使用 electron-builder 缓存，也可用 `-NsisPath` 指定。

GUI（OMNI Link / OMNI Bus）不再内置 CLI，由本仓库的安装包或
`scripts/cli-install/install.ps1` 单独安装。

## 快速开始

```powershell
# 1) 启动常驻后端（只需一次）
omni backend start

# 2) 查看探针
omni probe list

# 3) 连接目标芯片（内置型号）
omni probe connect 852001270 --target stm32f407xg

# 3b) 或临时挂载厂商 DFP，连接 Pack 中的型号（不写入设备库）
omni probe connect 852001270 -t g32f020k8 --pack .\Geehy.G32F020_DFP.0.0.11.pack

# 4) 读内存 / 烧录
omni commander exec read32 0x080000C0 4
omni flash program .\app.hex

# 5) 用完停掉后端
omni backend stop
```

ESP32-S3 使用 USB Serial/JTAG 时走独立 `esp` 服务；对外统一用 `probe` / `flash` / `debug`
（旧的 `omni esp` 命令组已移除）：

```powershell
omni probe list --refresh
omni flash program --port COM23 --offset 0x0 .\omni.bin
omni flash verify --port COM23 --offset 0x0 .\omni.bin
omni flash read --port COM23 --type range --addr 0x0 --size 256 --out readback.bin
omni flash reset --port COM23
```

ESP 通道用 `--port` 或 `--uid` 选择（只有唯一通道时可省略）；`--transport cdc|jtag` 选择
默认 esptool/CDC 或 USB-JTAG/OpenOCD。ESP 烧录与已打开的串口互斥；`omni flash` 同时服务
ARM 探针与 ESP，旧的 `omni esp` 命令组已移除。

## 后端连接的三种模式

| 模式 | 用法 | 适用场景 |
| --- | --- | --- |
| **常驻** | `omni backend start` 后用普通命令 | 连续多次操作，最省事 |
| **托管** | 任意命令加 `--managed` | 单条命令即用即走，执行完自动关停后端 |
| **附加** | `--backend-port 57123` | 后端已由前端/手动启动，直接接管 |

端口查找顺序：`--backend-port` → 共享登记表（`backend.json`）→ 常驻运行时记录 → `backend.config.json`
→ `OMNI_BACKEND_PORT`（bus 服务对应 `OMNI_BUS_BACKEND_PORT`）。

## 全局选项

挂在**叶子命令**上（即写在具体子命令之后），例如 `omni probe list --json`：

| 选项 | 说明 |
| --- | --- |
| `--backend-port PORT` | 指定后端端口，优先于其它来源 |
| `--managed` | 临时拉起托管后端，执行完自动关停 |
| `--json` | 输出结构化 JSON，供脚本/CI 消费 |
| `--quiet` | 不输出内容，仅设置退出码 |
| `--timeout SEC` | 后端 HTTP 超时秒数（默认 30；`flash program/erase` 默认 180，`verify/blank-check/read/fill` 默认 120） |

> `omni build`、`boards`、`modules`、`toolchain` 等本地命令只使用 `--json` / `--quiet`
> （`toolchain` 只有 `--json`），**不接受** `--backend-port` / `--managed` / `--timeout`；
> `build` / `boards` 另有 `--project-dir` / `--omni-root` / `-b/--board` 等上下文选项。
>
> ℹ️ `omni commander exec` 的命令参数用 `REMAINDER` 收集。为兼容常见写法，CLI 解析前会把
> 命令之后出现的**已知全局选项**（`--uid` / `--backend-port` / `--timeout` / `--managed` /
> `--json` / `--quiet`）自动前移，因此下面两种写法都可用：
>
> ```powershell
> omni commander exec --uid 852001270 read32 0x080000C0 4   # 推荐
> omni commander exec "read32 0x080000C0 4" --timeout 15    # 也可
> ```
>
> 其它以 `--` 开头的选项（不属于全局选项）仍须写在命令之前，否则会作为命令参数传给 pyOCD。
> `--` 之后的内容不会被提取。

## 命令参考

> **行为变更（0.25.0）**：`rtt read` 默认改为**原始字节直写 stdout**（与
> `serial read` 一致，管道/重定向无损）；按文本解码显示改为显式
> `--encoding utf-8`。`--json` 的 base64 与 `--out` 落盘不受影响。


### `backend` — 后端生命周期与 bundle 管理（link / bus / esp / motor 四个服务）

OMNI 平台的服务表登记四个独立后端服务，各自是独立进程、独立登记表（`esp` 服务
由统一 `probe` / `flash` / `debug` 路由；`motor` 命令域暂为占位）：

| 服务 | 用途 | 登记表 | 状态目录环境变量 |
| --- | --- | --- | --- |
| `link` | 探针 / 烧录 / RTT / 调试 | `%LOCALAPPDATA%\omni-link\backend.json` | `OMNI_STATE_DIR` |
| `bus` | 串口 / 网络 / Modbus / USB | `%LOCALAPPDATA%\omni-bus\backend.json` | `OMNI_BUS_STATE_DIR` |
| `esp` | ESP USB Serial/JTAG 烧录与 USB-JTAG 调试 | `%LOCALAPPDATA%\omni-esp\backend.json` | `OMNI_ESP_STATE_DIR` |
| `motor` | 电机协议 / 控制 / 遥测（CLI 占位） | `%LOCALAPPDATA%\omni-motor\backend.json` | `OMNI_MOTOR_STATE_DIR` |

| 子命令 | 说明 |
| --- | --- |
| `start [link\|bus\|esp\|motor]` | 启动常驻后端 daemon（默认 `link`；已有可达后端则复用，不重复启动） |
| `stop [link\|bus\|esp\|motor]` | 停止后端：先走 HTTP 优雅关停；若后端僵死（事件循环被探针操作阻塞）则按端口定位进程树强杀，并等进程真正退出 |
| `status [link\|bus\|esp\|motor]` | 查询运行状态（退出码 0=运行中，1=未运行；不带服务名时同时输出其余服务的汇总） |
| `list` | 横向列出所有服务的运行状态（`--json` 给出 `services` 数组） |
| `install PATH [PATH ...] [--force]` | 校验目录或 zip 内的 `backend-manifest.ini` 与 SHA-256，安装到 CLI 管理的用户级 store；可一次传多个 bundle 路径（`--json` 返回 `bundles`）；同版本同哈希幂等，不同哈希需 `--force` |
| `installed [SERVICE] [--verify]` | 列出已安装 bundle（`--json` 含 `bundles` / `issues` / `store`）；`--verify` 重新校验可执行文件哈希 |
| `resolve [SERVICE] [--protocol N] [--min-version V]` | 选出最高兼容版本；`--json` 返回 `service`、`version`、`protocol`、`executable`、`bundlePath` 等，供应用消费 |
| `uninstall SERVICE VERSION` | 移除指定版本；该服务有运行中的后端时拒绝，需先 `backend stop` |

```powershell
omni backend start              # link
omni backend start bus          # bus
omni backend status             # 四个服务各一行
omni backend status --quiet; echo $LASTEXITCODE   # 仅看退出码，适合脚本
omni backend list --json
omni backend stop bus

omni backend install .\omni-link-backend-bundle.zip
omni backend install .\omni-link-backend-bundle.zip .\omni-bus-backend-bundle.zip   # 一次安装多个
omni backend installed
omni backend resolve link --protocol 2 --json
```

bundle store 位于 Windows `%LOCALAPPDATA%\omni\bundles`（可用 `OMNI_BACKEND_HOME` 覆盖），
布局为 `<store>/<service>/<version>/`。CLI 启动 backend 时的优先级：
显式 `OMNI_BACKEND_EXE`/`OMNI_BACKEND_DIR` → 非 frozen 源码态的 `server.py` →
store 中最高版本 bundle → 旧回退（CLI 同目录 exe、已安装 GUI 的私有 exe）。
同版本不同哈希不会被静默覆盖；删除/升级前先检查运行中的服务。

link 后端会把用户设备库、Pack、FLM 写到可写用户数据目录，而不是共享 bundle 版本目录：
启动时 CLI/GUI 设置 `OMNI_DATA_DIR`（显式值优先；默认 `<link 状态目录>\data`，
例如 `%LOCALAPPDATA%\omni-link\data`）。`install` 的目录来源若带有旧 GUI 的
`packs/`、`flm/`、`user-devices.xml`，会把这些数据不覆盖地迁入用户目录，并且不会复制进
bundle store。zip 安装包不携带用户数据。

`stop` 不依赖运行时记录：即使后端由手动 `python server.py` 或 Electron 主进程拉起，
也能按端口找到并停止，确保 J-Link 等探针句柄被释放。若优雅关停的清理被探针操作卡住，
后端自身的关停看门狗（后端仓库 `common/omni_service.py`，宽限 10s）会兜底强制退出。

`serial` / `net` / `usb` 固定走 `bus`；`probe` / `flash` / `debug` 等统一命令按目标设备
自动路由 `link` 或 `esp`，也可用 `--service esp` 显式限定，并用 `--uid` 或 ESP 的 `--port`
选择通道；`system` 是跨服务查询，可用 `--service link|bus|esp|motor` 选择。`--service`
与命令支持的服务不匹配会在联网前以退出码 2 拒绝。`* status` 这类只查询的命令不接受
`--managed`（临时后端没有会话，查到的永远是空状态）。

启动失败时会打印后端 stderr 末尾（例如缺 `pymodbus`）；只有 CLI 的机器可安装对应
backend bundle，旧安装仍会回退复用 GUI 的 `resources/python/` 里的后端。

### `serial` — 串口收发（bus 服务）

| 子命令 | 说明 |
| --- | --- |
| `ports` | 枚举主机串口（COM 口），含 VID:PID 与厂商 |
| `open` | 打开串口：`--port` 必填；`--baud/--bytesize/--parity/--stopbits/--flow/--rts/--dtr` 配置线路参数；`--id` 指定连接实例（默认 `cli`，多口并行各自指定） |
| `send` | 发送数据：`--text`（默认补换行，`--no-newline` 关闭）/ `--hex` / `--file` 三选一 |
| `read` | 读取接收缓冲：默认原始字节直写 stdout；`--since` 游标续读、`--latest` 只看从现在开始的新数据、`--wait MS` 同步等读（AT 命令式）、`--follow` 持续跟踪、`--encoding` 解码显示、`--hex` 十六进制转储、`--out FILE` 落盘、`--json` base64 无损 |
| `status` | 串口开合状态 + 接收缓冲统计（oldest_seq / next_seq / dropped） |
| `close` | 关闭串口；接收缓存保留，仍可 `read` 回看 |
| `clear` | 清空接收缓冲：后端丢弃已缓存数据（释放 1 MiB 环形缓存），seq 不重置；本地游标同步推进到 `next_seq` |
| `update` | 在线更新参数（`--baud / --rts / --no-rts / --dtr / --no-dtr`），无需关闭重开 |
| `record start/stop/status` | **后端侧录制**：`--out PATH` 落盘。与 `read --out` 的区别是录在后端——关掉终端仍继续，且不受客户端卡顿影响 |
| `auto-send start/stop/update` | 定时循环发送（`--hex` + `--interval MS`），后端持有定时器，`stop` 返回发送/失败计数 |

```powershell
omni serial ports
omni serial open --port COM3 --baud 115200
omni serial send --text "AT+GMR"
omni serial read --wait 500                 # 等 500ms 内到达的响应
omni serial read --latest                   # 只看从现在开始的新数据（不重放历史）
omni serial read --follow --out rx.bin      # 持续接收并落盘
omni serial clear                           # 丢掉已缓存日志，释放后端环形缓存
omni serial close
```

数据链路与 GUI 串口页共用同一后端实例与接收环形缓存（1 MiB，溢出丢最旧整批并经
`lost` 告知）；seq 游标跨串口重开单调递增，多客户端（GUI + CLI）互不影响。
CLI 收不到数据时先确认：对端已在发送、波特率/校验位匹配、`serial status` 里
`buffered_bytes` 在增长。

缓冲被大量日志灌满后，`read` 会从最旧可用数据开始返回（`lost` 警告），容易把旧日志
误当成刚收到的内容：用 `read --latest` 只看新数据，或先 `serial clear` 彻底清空。
`clear` 需要 bus 后端 ≥ 0.4.0；旧后端会降级为只推进本地游标并提示缓存未释放。

### `net` — 网络调试（bus 服务）

| 子命令 | 说明 |
| --- | --- |
| `interfaces` | 枚举本机 IPv4 地址与主机名 |
| `tcp-server start/stop/status` | 本机监听；`status` 列出已连客户端（id / 对端地址 / 收发字节） |
| `tcp-server send` | 向客户端发送（`--target ID` 可重复，缺省广播） |
| `tcp-server kick/echo` | 断开指定客户端 / 开-关服务端回显 |
| `tcp-client connect/disconnect/status/send` | 主动连接远端服务器并收发 |
| `udp start/stop/status/send/echo` | 绑定本地端口收发、向目标地址发数据报、开-关回声 |
| `read` | 读取接收缓冲：`--kind tcp-server\|tcp-client\|udp`、`--peer host:port` 过滤、`--since` 游标、`--wait MS` 同步等读、`--follow`、`--hex`、`--out`、`--json` |
| `ping` | ICMP ping：`-n` 次数、`-i` 间隔、`-W` 超时、`-s` 包长；`--last` 查最近一次汇总（时延 min/avg/max、丢包率） |
| `tftp server-start/server-stop/server-status/server-files` | TFTP 服务器：给设备提供文件下载/上传（板子固件、配置文件） |
| `tftp get/put` | TFTP 客户端：从设备侧服务器取文件 / 传文件过去；`--max-wait` 控制等待上限，完成后报真实字节数 |
| `tcp-server\|tcp-client\|udp auto-send start/stop` | 定时循环发送（后端定时器，`stop` 返回发送/失败计数） |

```powershell
omni net interfaces
omni net ping 192.168.1.100 -n 4
omni net tcp-client connect --host 192.168.1.100 --port 6000
omni net tcp-client send --text "hello" && omni net read --kind tcp-client --wait 500 --hex
omni net read --kind tcp-server --peer 192.168.1.101:52036 --follow
omni net udp start --port 5000 && omni net read --kind udp --wait 500

# 给设备传文件（板子作 TFTP 服务器）
omni net tftp get --host 192.168.1.100 --remote fw.bin --local D:\\tmp\\fw.bin
# 板子从本机取文件（本机作 TFTP 服务器）
omni net tftp server-start --root D:\\share
omni net tftp server-files

# 定时循环发送（后端持有定时器，关掉终端仍继续）
omni net tcp-client auto-send start --hex A1B2 --interval 100
omni net tcp-client auto-send stop        # 返回发送/失败计数
```

**游标记忆**：`read` 默认续读上次位置（记录在 `<服务状态目录>/.read_cursor.json`），
所以「发一条、收一条」不会重放历史；首次读从最旧数据开始；`--since 0` 显式要求
从头读，`--since N` 覆盖记录。`rtt` / `serial` / `net` 三个流式命令共用这一行为。

### `usb` — USB 设备、请求与抓包（bus 服务）

| 子命令 | 说明 |
| --- | --- |
| `list` | 列出 VID:PID、描述、驱动、所属 USBPcap hub 与动态 USB 地址；`--all` 按 hub 显示树形视图，`--json` 用 `captureAddresses` 数组返回地址 |
| `capture start/stop/status` | 启停 USBPcap 实时抓包并查看统计；USBPcap 1.5.4 起普通用户可直接抓，USBPcapCMD 报 access denied 时再从管理员终端重启 bus 后端 |
| `capture transfers/detail/devices` | 跟踪传输、查看单条详情、查看抓包重建的描述符设备树 |
| `desc` / `winusb` / `dfu` / `hid` / `cdc` / `test` | 解析与生成描述符（BOS / MS OS 2.0 含人读摘要）、通过对应驱动收发、运行 USB 回归用例 |

「USB 地址」采用 `bus.device` 格式，例如 `2.47`。bus 后端 0.3.0+ 直接读取 Windows hub，
不需要启动抓包；查询失败或使用旧后端时，CLI 回退到正在运行的实时抓包描述符映射。
同一 hub 上有多个相同 VID/PID 且没有可匹配的 USB 序列号时，回退结果显示逗号分隔的候选地址。

USB 请求与回归用例（bus ≥ 0.5.0）：

- `usb hid list/open` 支持 `--interface` / `--usage-page` / `--usage` / `--collection`
  （复合设备按 `mi_XX`、`colXX` 选接口/集合）；`usb cdc list` 显示接口号。
- `usb hid read` 默认走**一次往返批量读**（`/read-batch`），`--count N` 打印速率汇总
  （≤20 份仍逐份 hexdump）；`--follow --duration S` 连续读，`--json` 时逐行输出 JSONL，
  `--out` 追加原始字节。旧 bus 没有该路由时自动回退逐报告读取。
- `usb cdc stress` 做批量写读回环压测（`--size` / `--count` / `--pattern` / `--seed`），
  输出吞吐与不一致次数。
- `usb test list` 列出内置用例（`enumeration` / `msc-flow` / `cdc-echo` /
  `cdc-throughput` / `hid-report-rate`），`usb test run --case NAME --set K=V` 直接执行；
  自定义用例格式用 `usb test list --schema`。
- `usb capture transfers --from-time/--to-time` 按时间区间过滤：支持 ISO、epoch 秒和
  相对秒（`1.5s` / `500ms` / `2m`，以抓包里最早一条传输为基准）。
- `usb capture start` 回显实际选中的 root hub；`capture stop` 在零流量时提示换 hub、
  先 start 再插拔，或 `capture bind` 固定 hub。
- `usb dfu`（bus ≥ 0.6.0）通过 WinUSB 自动绑定（固件带 MS OS 2.0 描述符，无需自研驱动）：
  `list` 列出 omni DFU 设备，`open` 打开会话（自动选择 DFU 接口），`status` 读取协议/传输大小/布局与
  GETSTATUS，`download`/`upload` 读写二进制，`leave` 发送零长度 DNLOAD manifest，`detach` 在
  runtime 模式下切到 DFU 模式并关闭会话。runtime 正常模式 PID `0x001A`，重新枚举为 DFU 模式后
  PID `0x001E`；`usbd_dfu` 为 `0x0018`。`usbd_dfu_mal` 的 `0483:DF11` 继续使用 ST 官方驱动和
  STM32CubeProgrammer。

```powershell
omni usb list
omni usb capture start --devices 47
omni usb capture transfers --follow --bus 2 --device 47
omni usb capture transfers --from-time 1.5s --to-time 2m
omni usb hid read --count 1000
omni usb cdc stress --size 4096 --count 500
omni usb test run --case enumeration --set pcap=captures\enum.pcap
omni usb dfu list
omni usb dfu open --id dfu --pid 0x0018
omni usb dfu status --id dfu
omni usb dfu download --id dfu --address 0x08020000 --file app.bin
omni usb dfu upload --id dfu --address 0x08020000 --length 4096 --out readback.bin
```

### `system` — 系统信息

| 子命令 | 说明 |
| --- | --- |
| `info` | 后端/数据库/Python/pyOCD 版本、数据库路径、设备库来源统计 |

```powershell
omni system info
omni system info --json
```

### 配置与导出（`omni build` 的 CMake target）

`omni config generate|bsp|menuconfig|sync-keil` 已移除；旧调用会提示迁移目标并以退出码 2 结束。
配置、`omni_config.h` 与 devicetree 生成物都由 `omni build` 的 CMake configure 产出，
CLI 不再维护第二套生成器。

```powershell
cd D:\workspace\embedded\omni-embedded
omni build -b stm32f407ig --project-dir examples\basic\template --configure-only
omni build -b stm32f407ig --project-dir examples\basic\template -t export
omni build -b stm32f407ig --project-dir examples\basic\template -t menuconfig
```

- 只刷新配置：`omni build ... --configure-only`（等价的旧命令是 `omni config generate`）。
- Keil/cbuild 导出：`-t export`（等价旧 `sync-keil`；产物由 omni-embedded 的 `export` target 生成）。
- 交互配置：`-t menuconfig` 触发 omni-embedded 的 CMake `menuconfig` target。菜单中实际改动的
  可配置符号，原来写在 `prj.conf` 的会就地更新；其余合并到
  `boards/<board>/board.conf` 的受管块（无 prompt 的派生符号不写回）。退出后 CLI 重新
  configure，头文件与 CMake cache 同步更新。
- `menuconfig` 需要交互式终端；Windows 下打开独立控制台窗口。`--json`、`--quiet` 与
  CI/非交互终端会被明确拒绝并返回 2；CI 直接修改 `prj.conf` / `<board>_defconfig` 后构建。
  工程没有提供 `menuconfig` target 时 CLI 会报明确错误。

### `build` — 配置并构建（本地命令）

不经过后端；内部就是 `cmake -S … -B … -G Ninja` + `cmake --build`，但会自动补上
工作区、板、编译器、工具链、CLI 等参数。

| 选项 | 说明 |
| --- | --- |
| `-b/--board` | 板级目标（多板工程必填） |
| `-c/--compiler` | `ac6`（默认）/ `gcc` / `clang` / `ac5` / `xtensa`；ac6 / gcc / clang / xtensa 提供工具链文件（xtensa 需要 `OMNI_XTENSA_GCC` 或 `IDF_TOOLS_PATH`） |
| `--build-type` | `Debug`（默认）/ `Release` |
| `--cmake` | 强制重新执行 CMake 配置（默认已有构建目录时跳过） |
| `--clean` | 先删除该上下文的构建目录 |
| `--configure-only` | 只配置，不编译 |
| `-t/--target T` | `size` / `clean` / `flash` / `run` / `rom-report` / `ram-report` / `footprint` / `stack-report` / `export` / `menuconfig` / 任意 cmake 目标 |
| `--stack-size BYTES` | 栈分析：覆盖主栈容量（默认从 link map / 内存区域读取） |
| `--stack-root NAME` | 栈分析：追加根函数，可重复（用于没按 `*Thread`/`*Task` 命名的任务/回调） |
| `--stack-task NAME=BYTES` | 栈分析：给任务入口指定栈容量，可重复 |
| `--stack-top N` | 栈分析：函数帧显示条数（默认 20） |
| `-o/--cmake-arg ARG` | 额外 cmake 参数（写成 `--cmake-arg=-DFOO=1`，可重复） |
| `--runner-arg ARG` | 传给 runner（`omni flash program`）的参数，可重复 |
| `-j/--jobs N` | 并行任务数 |
| `-v/--verbose` | 打印完整命令（默认只显示缩写）并保留 cmake 全部输出 |
| `--color MODE` | `auto`（默认，TTY 下着色）/ `always` / `never` |
| `--json` / `--quiet` | 供脚本与 CI 消费 |

```powershell
cd D:\workspace\embedded\omni-emb

omni build -b stm32f407ig --project-dir examples\basic\template
omni build -b stm32f407ig --project-dir examples\basic\template --clean
omni build -b stm32f407ig --project-dir examples\basic\template --configure-only
omni build -b stm32f407ig --project-dir examples\basic\template -t size
omni build -b stm32f407ig --project-dir examples\basic\template -t stack-report
omni build -b stm32f407ig --project-dir examples\basic\template -t stack-report,rom-report
omni build -b stm32f407ig --project-dir examples\basic\template -t stack-report --json
```

`-t size` 会先构建再跑工程的 size 工具（GCC/CLANG 是 `arm-none-eabi-size` / `llvm-size`，
AC6/AC5 是 `fromelf`），随后同样打印内存区域进度条。目标名由 configure 生成的
`build.ninja` 解析（`omni-size-<CMake 可执行目标>`），不要求可执行目标名等于工程目录名。

输出分三段（日志本身仍是实时逐行转发）：

```text
omni build  template
  board   stm32f407ig / ac6 / Debug
  build   build\stm32f407ig\AC6\Debug

configure  cmake -S . -B .\build\stm32f407ig\AC6\Debug -G Ninja
...
build      cmake --build .\build\stm32f407ig\AC6\Debug

构建完成  129 步  1.2s
  FLASH  [#...................]  6544 B /   1 MB   0.62%
  RAM    [#...................]  1064 B / 128 KB   0.81%
  size          Code=5946  RO-data=582  RW-data=12  ZI-data=1052
  omni.axf ...\omni.axf
  log      ...\build.log
```

结尾的内存区域行按链接脚本里的区域算（GCC/CLANG 用 `--print-memory-usage`、
AC6/AC5 用 armlink map），`[#...]` 是 20 格的占用条，右侧是「已用 / 上限 / 百分比」。
`size` 行仍是段级细账（AC6/AC5 是 `Code=`/`RO-data=`/…，GCC/CLANG 是 `text=`/`data=`/`bss=`）；
`--json` 里对应 `memory_regions` 字段。链接器自带的 `Memory region ...` 原始块不再逐行转发
（原文在 `build.log`）。

失败时只给结论，不再重打日志：

```text
构建失败（exit 1）  15 个目标  12.3s
  首个错误  modules\cmsis-rtx\Include\rtx_def.h:32:10: fatal error: 'RTX_Config.h' file not found
  完整日志  build\stm32f407ig\AC6\Debug\build.log
```

原始日志（无 ANSI 转义）始终写到 `<build-dir>/build.log`，`--json` 里也有
`log`、`first_error`、`failed_targets`、`memory_regions` 等字段。

#### 构建期栈分析（`-t stack-report`）

构建成功后按**根**（`main` / 中断向量 / `*Thread`、`*Task`）打印最坏栈深度、调用链，
以及和主栈容量的百分比：

```text
栈分析  omni.axf（ac6，armlink-callgraph）
  主栈容量  1 KB （内存区域 ARM_LIB_STACK）
  主栈  368 B / 1 KB  35.9%   main → app_main → osThreadNew → ...
  中断  SysTick_Handler  72 B / 1 KB  7.0%
  任务  led_thread  192 B / 256 B  75.0%
  函数
      16 B  main
      ...
  未知
    12 个函数栈大小未知（汇编/无法分析）
  说明  AC6 数据来自 armlink --callgraph，属于静态上界；未含异常帧和中断嵌套。
```

`omni build` 会自动给当前构建目录注入分析开关：

| 编译器 | 开关 | 结果 |
| --- | --- | --- |
| AC6 | 链接加 `--callgraph` | `omni.htm`，含每个函数的 `Max Depth` / `Call Chain` |
| GCC | `-fcallgraph-info=su -fstack-usage` | `*.ci` 调用图，CLI 自己算最长路径 |
| clang | `-fstack-usage` | `*.su` 函数帧，没有调用图 |

GCC 侧要求编译器支持 `-fcallgraph-info=su`（Arm GNU Toolchain 13.3 实测）；AC6 要求
armlink 支持 `--callgraph`（Arm Compiler 6.23 实测）。不支持时命令会在编译/链接阶段
报错，不会静默降级。

开关写入当前构建目录的 CMake 缓存，**首次开启可能触发重编译/重链接**；之后增量构建
不受影响。想彻底关掉时用 `--clean` 重建。分析产物（`omni.htm`、`*.ci`）必须比镜像/
对象新；旧产物会被拒绝，用 `--clean` 重建。

选项：

- `--stack-size BYTES`：覆盖主栈容量（map/内存区域里找不到时）；
- `--stack-root NAME`：追加根函数，可重复；用于没按 `*Thread`/`*Task` 命名的任务或回调；
- `--stack-task NAME=BYTES`：给任务入口配容量，可重复；
- `--stack-top N`：函数帧显示条数（默认 20）。

可信度：AC6 是静态**上界**（未含异常帧/中断嵌套），GCC 是静态**下界**（函数指针、
汇编、预编译库未计入），clang 只到函数帧。`--json` 的 `stack` 字段带
`confidence`（`upper` / `lower` / `partial`）、`main`、`roots`、`functions`、`unknown`。
栈分析失败不会掩盖构建结果：构建成功但分析失败时退出码非零，并提示缺失的产物。

### `toolchain` — 工具解析（本地命令）

显示 cmake / ninja / clang / arm-none-eabi-gcc / xtensa-esp32s3-elf-gcc（含 size/objcopy）/
esptool / cbuild 的最终路径与来源：

- `env`：`OMNI_TOOLS_DIR`
- `shared`：`OMNI_TOOLCHAIN_HOME`（默认 `%LOCALAPPDATA%\OMNI\toolchains`）
- `app`：安装目录 `tools/`（源码态是仓库根的 `tools/`）
- `idf`：`IDF_TOOLS_PATH` 下的 ESP-IDF 工具（Xtensa GCC、esptool；同一目录有多个版本时选最新）
- `system`：用户系统 `PATH`

安装包不再自带工具链；以上目录都是可选的，不存在就直接跳过。

```powershell
omni toolchain
omni toolchain --json
```

解析顺序：显式覆盖环境变量 → `OMNI_TOOLS_DIR` → `OMNI_TOOLCHAIN_HOME`/共享目录 →
安装目录 `tools/` → 系统 `PATH`。多个工具目录会一起前插 PATH；同一版本只让
最高优先级的目录导出 CMSIS-Toolbox 需要的 `CLANG_TOOLCHAIN_x_y_z` /
`GCC_TOOLCHAIN_x_y_z`。

Xtensa 工具链单独从 ESP-IDF 环境解析：`OMNI_XTENSA_GCC`（可执行文件或 bin 目录）→
`IDF_TOOLS_PATH/tools/xtensa-esp-elf/<version>/xtensa-esp-elf/bin`（按 `esp-<major>.<minor>.<patch>`
选最新版本，例如 15.2.0 而不是旧的 14.2.0）→ `PATH`。`esptool`：`OMNI_ESPTOOL` →
`IDF_TOOLS_PATH/python_env/*/Scripts/esptool.exe`（选最新 env）→ `PATH`。`xtensa-esp32s3-elf-size`
与 `-objcopy` 从选中的 GCC 同目录派生。

### `boards` — 板定义（本地命令）

不经过后端；读取 `omni/boards/<board>/board.yml`。板目录只保存板事实，
工程 `boards/<board>/` 仍是独立的受管副本（tracked、可修改）。

| 子命令 | 说明 |
| --- | --- |
| `list`（默认） | 列出框架里的板（board / device / cpu / fpu / hal / series） |
| `show BOARD` | 显示单个板的完整事实与上游文件位置 |
| `check` | 比对工程 `boards/<board>/startup/*` 与 HAL 模块里的原始文件；`--all` 汇总全仓 |
| `sync` | 为工程补齐缺失的板级文件；默认不覆盖已有文件 |

```powershell
cd D:\workspace\embedded\omni-emb

omni boards list
omni boards show stm32f407ig
omni boards check --project-dir examples\basic\template -b stm32f407ig
omni boards sync  --project-dir examples\basic\template -b stm32f407ig --dry-run
omni boards sync  --project-dir examples\basic\template -b stm32f407ig
```

> `check` 报告 `identical / modified / missing / project-only`，**始终返回 0**（先观察漂移）；
> `check --all` 扫描 `examples/` 与 `applications/`，按板汇总每个文件的漂移次数，
> 并列出缺文件的工程（例如 `ram_boot` 只提供 RAM 链接脚本，属预期）。
> `sync` 只补缺失文件；加 `--force` 才会覆盖，`--dry-run` 只打印动作。
> 新工程脚手架会生成 `board.clayer.yml`、`board.conf`、`bsp.c`，并从 HAL 模块复制
> 启动文件、链接脚本、system 源文件与 HAL 配置头模板。

`boards` 与 `target` 的分工：`boards` 是**构建目标**（`OMNI_BOARD` / `$TargetType$`），
`target` 是**调试/烧录的芯片型号**；`boards show` 会给出对应的 `omni target info <device>`。
### `modules` — 模块注册表（本地命令）

不经过后端；模块声明来自 `module.yml`，`generate` 产出 CMake 注册表与 Kconfig 入口。

| 子命令 | 说明 |
| --- | --- |
| `list`（默认） | 列出模块及其 glue 位置、CMake 目录、Kconfig、enable 符号 |
| `check` | 检查声明是否自洽（目录/文件是否存在、是否声明 enable） |
| `generate` | 生成 `omni/cmake/omni_modules.cmake` 与 `omni/Kconfig.modules`；`--check` 只校验 |

```powershell
cd D:\workspace\embedded\omni-emb

omni modules list
omni modules check
omni modules generate
omni modules generate --check   # CI：注册表与 module.yml 不一致时返回 2
```

> 模块的构建胶水有两个合法位置：`modules/<dir>/omni/`（仓库是自己的，如 hal_stm32）
> 与 `omni/modules/<name>/`（上游镜像，用 `module: ../../../modules/<dir>` 指回源码）。
> `enable` 是 Kconfig 符号，为 y 时模块参与 CMake 构建，目标名 `omni_module_<name>`。
### `probe` — 探针管理

| 子命令 | 说明 |
| --- | --- |
| `list` | 枚举探针（UID / 厂商 / 产品 / 串号 / 连接状态；状态来自 1~2s 监控快照） |
| `connect <uid>` | 连接探针并指定目标芯片（支持 `--pack` 临时挂包） |
| `disconnect <uid>` | 断开探针（等待底层关闭，释放 J-Link 等探针句柄） |
| `status <uid>` | 查询连接状态与目标信息（**连接的权威状态以此为准**） |
| `target <uid> [--part PART] [--pack PATH]` | 查询或设置目标型号（切换目标时可挂包） |
| `jlink-devices` | 从 J-Link 设备库检索设备名（`--search` / `--flash-kb` / `--limit`） |

> `probe list` 为了性能读取后台监控快照（每 2s 刷新），刚 `connect` 后可能仍显示
> `disconnected`；需要立即刷新用 `omni probe list --refresh`，或用 `omni probe status <uid>`。

`connect` 选项：

| 选项 | 说明 |
| --- | --- |
| `-t, --target` | **必填**，目标芯片型号（如 `stm32f407xg`；用 `omni target list` 查询） |
| `--interface` | `swd`（默认）/ `jtag` |
| `-f, --frequency, --speed` | 时钟频率，范围 5000（5 kHz）~ 50000000（50 MHz）；支持 `4000000`、`4m`、`2.5khz` |
| `-M, --connect, --connect-mode` | `attach` 附加不复位 / `halt` 复位并暂停 / `pre-reset` 连接前复位 / `under-reset` 复位下连接 |
| `--jlink-device` | **J-Link 必填**，SEGGER 数据库中的设备名（如 `G32F463XC`） |
| `--pack PATH` | **临时挂载 CMSIS-Pack**（可重复）；仅当前后端进程有效，不写入设备库 |
| `--force` | 已连接时强制按新参数重连 |

> `--target` 由 CLI 与服务端双重校验：CLI 缺少时直接报用法错误（退出码 2 的同类错误），
> 直接调 REST 则立即返回 400，不会把空目标交给 pyOCD 长时间探测。失败后探针回落到
> `disconnected`，修正参数后可直接重试，无需先 `disconnect`。
>
> `--speed` 低于 J-Link 下限时不再只显示 DLL 原文 `Minimum is 5.`，而是明确给出
> “`4000 Hz = 4 kHz`，下限 `5 kHz`（`--speed 5000`）”。

```powershell
omni probe list
omni probe list --refresh          # 强制重新枚举（刚 connect 后看即时状态）
omni probe connect 852001270 --target stm32f407xg
omni probe connect 852001270 --target G32F463XC --jlink-device G32F463XC
omni probe connect 852001270 -t g32f020k8 --pack .\Geehy.G32F020_DFP.0.0.11.pack
omni probe status 852001270
omni probe target 852001270 --part stm32f407xg
omni probe jlink-devices --search G32 --flash-kb 256   # 查 J-Link 设备名
omni probe disconnect 852001270
```

> **临时挂包（`--pack`）与 pyOCD 的 `--pack` 对齐**：
> - 只把 Pack 中的型号注册到当前后端进程的 pyOCD `TARGET`，不复制文件、不写设备库/安装清单；
> - `omni backend stop`（或重启）后失效；同一后端内后续 `flash/debug/commander/rtt` 直接可用，
>   无需重复传 `--pack`；
> - 与内置型号同名时**内置优先**，与多个 Pack 同名时按 `--pack` 顺序先到先得；
> - Pack 条目没有 `jlink_device`，J-Link 用户仍需 `--jlink-device`；
> - `--pack` 与 `--managed` 同时使用时，命令结束后端即关停，临时包也随之消失；多步操作请先
>   `omni backend start`。

### `target` — 目标型号

| 子命令 | 说明 |
| --- | --- |
| `list` | 列出后端支持的全部 MCU 型号（`--search` 过滤 / `--limit` 限量） |
| `info <part>` | 查询某型号是否受支持 |

```powershell
omni target list --search stm32f4 --limit 8
omni target info stm32f407xg
```

### `pack` — CMSIS-Pack 管理

与 GUI「设置 → 芯片管理 → DFP 导入」共用同一份设备库与安装清单；与 `--pack`
临时挂包的区别是：`pack import` 会**复制文件并持久安装**，重启后端后仍生效。

| 子命令 | 说明 |
| --- | --- |
| `list`（别名 `show`） | 列出已安装 Pack（名称/版本/设备数/文件是否存在） |
| `preview <file>` | 预览 `.pack` 中的芯片（`--search` / `--limit`；不导入） |
| `import <file>` | 导入 `.pack`（`--parts a,b` 只导入指定型号；缺省=全部） |
| `remove <name> [-y]` | 卸载 Pack（只删除本 Pack 独有的目标；内置型号不受影响） |

```powershell
omni pack list
omni pack preview .\Geehy.G32F020_DFP.0.0.11.pack --search g32f020
omni pack preview .\Keil.STM32F1xx_DFP.2.4.1.pack --limit 20

# 持久导入（写入设备库与安装清单）
omni pack import .\Geehy.G32F020_DFP.0.0.11.pack
omni pack import .\Keil.STM32F1xx_DFP.2.4.1.pack --parts stm32f103c8,stm32f103rb
omni device list --source pack
omni target list --search g32f020

# 卸载
omni pack remove Geehy.G32F020_DFP -y
```

> ℹ️ `--parts` 只影响设备库展示；导入时整包型号都会注册到 pyOCD `TARGET`，
> 因此未勾选的型号仍可通过 `--target` 连接（与 pyOCD 加载整包一致）。对已安装的
> Pack 重新执行 `pack import --parts` 会以本次选择**替换**设备库条目（上次导入但本次
> 未选中的型号从设备库移除），TARGET 注册仍保留整包。
>
> ℹ️ 若安装清单里的路径来自另一份源码树 / 拷贝目录，CLI 启动加载会按 filename
> 从 `packs/` 目录自愈；`omni pack list` 中“文件=缺失”的条目可重新导入修复。
>
> ℹ️ 临时挂包请用 `probe connect --pack`；它不会出现在 `pack list` / `device list`，
> 重启后端后自动消失。

### ESP32-S3 USB Serial/JTAG — 统一 probe / flash / debug

ESP32-S3 通道由 `omni probe list` 统一列出；烧录/校验/擦除/回读用统一 `omni flash`
（`--port` 或 `--uid` 选择，默认 CDC/esptool，`--transport jtag` 走 USB-JTAG/OpenOCD）；
调试用 `omni debug`（需常驻 esp 后端，先 `omni backend start esp`，不支持 `--managed`）。

```powershell
omni probe list --refresh
omni flash program --port COM23 --offset 0x0 .\omni.bin    # 默认 CDC/esptool
omni flash program --port COM23 --transport jtag --offset 0x0 .\omni.bin
omni flash verify --port COM23 --offset 0x0 .\omni.bin
omni flash erase --port COM23 --type range --addr 0x10000 --size 4096
omni flash read --port COM23 --type range --addr 0x0 --size 256 --out readback.bin
omni flash reset --port COM23
omni debug elf load .\build\...\omni.elf
omni debug bp add --file main.c --line 53
omni debug run
omni debug stop --run
```

ESP 的 `--chip`/`--flash-mode`/`--flash-freq`/`--flash-size`/`--offset` 由统一 `flash` 接受；
USB-JTAG 的独立 `verify`/`erase`/`read` 暂未实现（`program`（含 verify）与 `reset` 可用），
这些操作用默认 CDC/esptool。ESP 烧录与 bus 串口共用 COM 租约；串口被占用时后端返回 409，
关闭占用后重试。

### `flash` — Flash 烧录 / 擦除 / 校验 / 回读（ARM 探针 + ESP）

统一 `flash` 同时服务 ARM 调试探针与 ESP USB Serial/JTAG；ARM 用 `--uid` 选择探针，
ESP 用 `--uid` 或 `--port` 选择，ESP 默认 `--transport cdc`（esptool），`--transport jtag`
走 USB-JTAG/OpenOCD。旧的独立 `omni esp` 命令组已移除。

除 `--uid` 外，各子命令：

| 子命令 | 说明 | 默认 HTTP 超时 |
| --- | --- | --- |
| `program <file>` | 烧录固件（hex/bin/elf），默认烧后校验并复位运行 | 180s |
| `erase` | 擦除，`--type chip`（默认）/ `sector` / `sector_range` | 180s |
| `verify <file>` | 校验 Flash 与固件文件是否一致 | 120s |
| `compare <file>` | 对比目标与文件，返回首个差异/差异列表（`--max-diffs` / `--fail-fast`） | 180s |
| `blank-check` | 检查是否空白（默认整个 Flash），返回首个非空地址 | 120s |
| `read` | 回读，`--type chip`（默认）/ `range`；`--out PATH` 让后端另存文件 | 120s |
| `fill` | 填充内存区域（Flash/RAM），`--addr` `--size` 必填，`--value` 0-255（默认 `0xFF`，支持 `0x55`） | 120s |
| `cancel` | 取消正在进行的 Flash 操作 | 30s |
| `reset` | 复位目标，`--type hw`（默认）/ `sw`；**默认复位后运行**，`--no-run` 暂停 | 30s |

> ⏱️ 全片擦除 1 MiB Flash 实测约 16s，叠加 RTT 轮询后可能超过 30s。`program` / `erase`
> 的默认超时已放宽到 **180s**（`verify/read/blank-check/fill` 为 120s）；仍可用
> `--timeout SEC` 显式覆盖。超时只影响 CLI 的 HTTP 等待，后端线程仍会继续执行。

```powershell
# 全片擦除：默认 180s；建议先停 RTT（现在后端也会在 Flash 操作前自动停止 RTT）
omni rtt stop
omni flash erase --type chip --timeout 180

omni flash program .\app.hex
omni flash program .\app.bin --base-address 0x08000000 --no-reset
omni flash verify .\app.hex
omni flash compare .\app.hex                     # 一致返回 0；不一致返回 1 并列出差异
omni flash compare .\app.hex --max-diffs 50
omni flash blank-check --addr 0x08000000 --size 64
omni flash read --type range --addr 0x08000000 --size 64 --json
omni flash fill --addr 0x08000000 --size 256 --value 0x55   # 支持 0x 前缀
omni flash reset --no-run
```

> ⚠️ `program` / `erase` / `fill` 会真实改写芯片内容，执行前请确认目标板可擦写。

> ℹ️ 所有 Flash 操作开始前，后端会自动暂停 Monitor 并停止 RTT 轮询（Flash 算法需要独占
> SWD，RTT 每 10ms 的读会显著拖慢擦除，还可能并发访问 target）。响应中的
> `rtt_stopped: true` 表示本次操作前主动停了 RTT；需要日志请重新 `omni rtt start`。
> 同一探针同时只允许一个 Flash 操作，重复请求会立即返回 409 而不是排队到超时。

> ℹ️ 计数字段按操作区分：`program`/`fill` → `bytes_written`；`verify` → `bytes_verified`；
> `erase` → `bytes_erased`（chip 擦除为 Flash 区域大小，扇区擦除为实际擦除的扇区总大小）。
> 响应中不会再出现与本次操作无关的 `0` 值计数字段。

> ℹ️ **校验前会复位**：Flash 算法写完后，芯片复位前调试口可能读到陈旧内容（实机稳定复现：
> chip erase → program 内部校验误报 `0x08000000` 不一致，复位后即正确）。因此
> `program` 的内部校验与独立 `flash verify` 都会先 `reset_and_halt` 再读；独立
> `verify` 结束后目标停在 paused。`erase` / `fill`（Flash）结束后也会复位一次，
> 保证后续 `blank-check` / `read` 读到真实内容。
>
> ℹ️ **reset 默认值差异**：`flash reset` 默认复位后**运行**（`--no-run` 才暂停）；
> `debug reset` **默认复位并暂停**（`--mode run` 才运行）。

### `file` — 固件文件工具

| 子命令 | 说明 |
| --- | --- |
| `info <file>` | 解析 bin/hex/elf 的格式、大小、entry 与段信息（`--base-address` 用于 bin） |
| `checksum <file>` | **本地执行**（不需要后端）：计算原始文件字节校验和：`modbus-crc16` / `crc16-ccitt` / `crc32` / `add8` / `xor8` / `add16`；`--start` / `--end` 指定字节范围 |

```powershell
omni file info .\app.hex
omni file info .\app.bin --base-address 0x08000000
omni file checksum .\app.bin --algorithm crc32
omni file checksum .\app.bin --algorithm modbus-crc16 --start 0 --end 1024
```

> ℹ️ `checksum` 计算的是**原始文件字节**，与 GUI 文件校验页一致；不会解析 hex/elf 的地址段。
> `--end` 为不含端点的字节偏移。
> `checksum` 不建后端客户端，也没有 `--managed` / `--backend-port` / `--timeout` 这些后端连接选项；
> `info` 仍需后端（hex/elf 解析在后端完成）。

### `tool` — 离线工具

| 子命令 | 说明 |
| --- | --- |
| `map <file.map>` | 分析 ARM 链接器 map：ROM/RAM 使用、执行区域、分类、ROM Top 条目（`--top N`） |

```powershell
omni tool map .\Listings\stm32f407\omni.map
omni tool map .\omni.map --top 20 --json
```

### `commander` — pyOCD Commander

直接复用后端的 pyOCD 命令系统（`reg` / `read32` / `write32` / `break` / `step` / `disasm` 等）。

| 子命令 | 说明 |
| --- | --- |
| `exec <command...>` | 执行单条命令 |
| `shell` | 交互式 REPL；`--command CMD` 可非交互批量执行（`;` 分隔） |
| `reset` | 重置探针的 Commander 上下文（目标切换/重连后） |
| `cancel` | 取消该探针上正在执行的命令（长命令/僵死命令的出口） |

> 列出 pyOCD 可用命令用 **`omni commander exec help`**（不带参数）。
> `omni commander exec list` 是 pyOCD 的“探针/目标”列表命令，输出的是探针与目标表，
> **不是**命令列表。

```powershell
omni commander exec help                     # 列出 pyOCD 全部命令
omni commander exec help read32              # 查看某命令用法
omni commander exec read32 0x080000C0 4
omni commander exec read32 0x40021000 64     # 一次读一段：长度=字节数（这里是 16 个寄存器）
omni commander exec reg
omni commander exec list                     # pyOCD 的探针/目标列表（不是命令列表）
omni commander shell                         # 进 REPL，连续调试最省事
omni commander shell --command "status; reg"
omni commander exec run_batch .\regs.txt     # 按文件批量执行（一行一条，失败不中断）
omni commander cancel                         # 取消正在执行的命令
omni commander reset                          # 目标切换/重连后重置上下文
```

### `debug` — 调试控制

源码级调试工作台，复用后端 `/api/probes/{uid}/zone/*` 接口。**会话状态（是否已加载 ELF、
断点表、目标是否暂停）保存在后端**，因此每条 `omni` 命令都是独立进程：`elf load` 之后
可直接在下一条命令里下断点、读寄存器，无需在同一进程内维持会话。

| 子命令 | 说明 |
| --- | --- |
| `status` | 查询目标状态（halted/running + PC） |
| `halt` | 暂停目标 |
| `run` | 继续运行（continue） |
| `stop` | 结束调试会话并释放目标（目前仅 ESP USB-JTAG；`--run` 先恢复运行；不是暂停目标） |
| `step` | 单步，`--mode into`（默认）/ `over` / `out` |
| `reset` | 复位，`--mode halt`（默认，复位并暂停）/ `run` / `break-symbol`（复位运行并停在入口符号；与 `flash reset` 默认运行相反） |
| `run-to-cursor` | 运行到 `--file` + `--line` 后暂停 |
| `elf load <path>` | 加载 ELF/AXF（后端按 uid 保存；下断点与源码查询的前提） |
| `elf info` | 查询已加载的 ELF |
| `src files` | 列出 ELF 中的源文件（`--filter` 过滤） |
| `src line --addr A` | 地址反查源码位置（文件 / 行 / 函数） |
| `bp add --file F --line L` | 按源码行设置断点（`--mode break/log/execute`，`--condition` 条件） |
| `bp list` | 列出全部断点 |
| `bp del` / `bp enable` / `bp disable` | 删除 / 启用 / 停用断点 |
| `bp clear` | 清除全部断点 |
| `regs` | 读取 CPU 核心寄存器（`--filter` 过滤，如 `pc` / `r1`） |
| `mem read --addr A` | 读取内存并 hex dump（`--size` 字节数） |
| `mem resolve <expr>` | 解析地址表达式（hex / `&符号` / `name[下标]`） |
| `mem usage` | 内存占用统计（Flash/RAM 分类与 Section 明细） |
| `stack [--locals]` | 调用栈回溯（`--locals` 同时展开每帧局部变量/形参） |
| `locals` | 当前函数局部变量/形参（需目标暂停） |
| `disasm --addr A` | 反汇编（`--length` 字节数 / `--count` 指令条数） |
| `functions` | 列出函数（`--filter` / `--offset` / `--limit`） |
| `callgraph --addr A` | 指定函数的直接被调函数（callees） |
| `hover <name>` | 悬停求值：函数地址 / 变量值 |
| `watch eval <expr>` | 表达式求值（`var.field` / `arr[i]` / `*ptr` / `&x`） |
| `watch set` | 写内存或寄存器（`--address` 或 `--register`，`--value` 必填） |
| `periph list` | 列出外设（名称/基址/寄存器数） |
| `periph regs <name>` | 读取外设寄存器值（`--filter` 过滤寄存器名） |
| `periph nvic` | NVIC 中断源状态（使能/挂起/活动/优先级） |
| `periph scb` / `periph systick` | SCB / SysTick 内核寄存器（含位域分解） |
| `src content <file>` | 读取源文件内容（`--start` / `--end` 限定行范围） |
| `src search <query>` | 全部源文件文本搜索（`--limit` 限量） |
| `src symbol <name>` | 按名字解析符号定义位置 |
| `session list` | 列出已保存的会话配置 |
| `session save <name>` | 保存会话配置（`--file` 读 JSON 文件，或 `--data` 直接给 JSON） |
| `session load <name>` / `session del <name>` | 读取 / 删除会话配置 |

> ESP USB-JTAG（esp 服务）：`status/halt/run/stop/step/reset/elf/src/bp/regs/mem/stack/locals/disasm/functions/callgraph/hover/watch` 可用；`step` 仅 `into`，`reset` 仅 `halt`/`run`，`watch set` 仅内存地址，`--managed` 不支持。目标 paused 时 `debug status` 等人读/JSON 输出附带 `debugcause` 与 `debug_reason`（如 `0x20 debug-request`）；`debug run` 遇到陈旧 DI 会自动复位恢复并返回 `recovered: true`（恢复后可能停在原有硬件断点上）。`debug stop` 只关闭调试会话，目标保持当前状态；`--run` 先恢复运行。

`bp del` / `bp enable` / `bp disable` 支持两种定位方式（二选一）：`--address`（hex 或符号）
或 `--file` + `--line`。符号地址与源码行断点地址常落在**同一函数的不同位置**，命令内部按
「精确 → Thumb 位归一 → 同函数」三级匹配对齐，因此 `--address main` 也能命中按行设置的断点。

```powershell
omni debug elf load .\app.axf                       # 1) 加载 ELF（后端按 uid 保存）
omni debug src files --filter main                  # 2) 找源文件
omni debug bp add --file main.c --line 93           # 3) 下断点（回显落点地址）
omni debug reset --mode halt                        # 4) 复位并暂停
omni debug run                                      # 5) 继续运行，命中后自动暂停
omni debug status                                   # 6) 查看状态与 PC
omni debug regs --filter pc                         # 7) 读寄存器
omni debug mem read --addr 0x20000000 --size 64     # 8) 看内存
omni debug bp list                                  # 9) 查看断点
omni debug bp clear                                 # 10) 清除全部断点
```

命中后查看现场（调用栈 / 局部变量 / 反汇编 / 外设 / 表达式求值）：

```powershell
omni debug stack --locals                           # 调用栈 + 每帧局部变量
omni debug locals                                   # 当前函数局部变量/形参
omni debug disasm --addr main --count 20            # 反汇编 main 前 20 条
omni debug functions --filter gpio                  # 列出含 gpio 的函数
omni debug mem usage                                # Flash/RAM 占用
omni debug watch eval "counter"                     # 求值表达式
omni debug hover main                               # 查看符号地址/类型
omni debug periph list                              # 外设列表
omni debug periph regs GPIOA --filter ODR           # 读 GPIOA 寄存器
omni debug periph nvic                              # 中断源状态
omni debug periph scb                               # SCB 内核寄存器
omni debug session save my-session --file cfg.json  # 保存会话配置
```

> ⚠️ `reset --mode break-symbol` 依赖**板载固件与 ELF 一致**：后端复位后运行，并在入口符号
> （如 `main`）处下临时断点；若 8s 内未命中会提示确认固件与 ELF 是否匹配。断点若落在实际
> 不执行的地址上，命令不报错但也不会命中——可先用 `src line` 确认目标地址确有所属源码行。
>
> ℹ️ `bp clear` 会清空目标上**全部**硬件断点，包括通过 `commander exec break` 直接设置的
> 断点（二者共用 pyOCD 的断点管理器）。

### `rtos` — RTOS 任务视图

复用后端 `/api/probes/{uid}/zone/rtos`，通过 pyOCD 的 RTOS 插件读取目标上的任务/线程信息。
读取前目标必须已暂停，且已通过 `omni debug elf load` 加载与固件一致的 ELF。

| 子命令 | 说明 |
| --- | --- |
| `status` | 检测 RTOS 类型、目标是否暂停、调度器是否运行、任务数 |
| `list` | 列出任务：名称 / 状态 / 优先级 / 当前 / 栈指针 / TCB；`--stack` 附加栈剩余 |
| `show <task>` | 查看单个任务详情（含栈剩余）；可用 `--id 0x...` 按 TCB 地址匹配 |
| `follow` | 按 `--interval-ms` 采样刷新（默认 500ms；`--count 0` 持续到 Ctrl+C） |

```powershell
omni debug elf load .\examples\rtos\freertos\Objects\stm32f407\omni.axf
omni debug reset --mode run
Start-Sleep -Seconds 1
omni debug halt
omni rtos status
omni rtos list
omni rtos list --stack
omni rtos list --json
omni rtos show LED
omni rtos list --rtos freertos --filter uart --sort priority
omni rtos follow --interval-ms 500 --stack --count 10
```

`state_kind` 把各插件的状态统一成 running / ready / blocked / suspended / terminated /
handler / unknown，CLI 表格显示对应中文；`state` 与 `state_id` 保留插件原始值。
`list --stack` 与 `show` 会从 FreeRTOS TCB 的 `pxStack` 向上扫描 0xA5 填充，返回
`stack.free_bytes`（历史最小剩余栈，即高水位；`truncated` 表示扫描到上限）。其他 RTOS
暂不支持，字段为 `null`。
`--json` 下 `count` 是过滤后的数量，`total` 是过滤前总数；`follow --json` 输出 JSONL。

首版自动检测 FreeRTOS / CMSIS-FreeRTOS / RTX5 / ThreadX / Zephyr / Argon；FreeRTOS 与
CMSIS-FreeRTOS 共用同一插件。任务优先级保留 RTOS 原始数值语义，CLI 不做换算。

### `monitor` — 变量采样与导出

复用后端 `/api/probes/{uid}/monitor/*`：加载 ELF → 选符号 → 加监视变量 → 采样 → 读取/导出。

| 子命令 | 说明 |
| --- | --- |
| `status` | 采样状态（运行/暂停/实际速率/变量数/缓冲点数） |
| `elf load <file>` / `elf changed` | 加载 ELF/AXF（Monitor 符号） / 检测文件是否变化 |
| `symbols` | 查询符号（`--filter` / `--type object\|func\|all` / `--page` / `--page-size`） |
| `var list` | 列出监视变量（ID/名称/地址/类型/刷新/备注） |
| `var add --symbol <name> [--index N]` | 按符号添加；数组必须给 `--index` |
| `var add --name N --address A --type T` | 手工地址添加（`--index` 可用于数组元素） |
| `var rm <id>` / `var set <id> --value V` | 删除变量 / 写回目标内存 |
| `start` / `stop` / `pause` / `resume` | 采样控制（`--rate` / `--max-points` / `--transport swd\|rtt\|rtt_plus`；`swd` 即 HSS，`rtt_plus` 为 RTT+ 配置握手模式） |
| `device run\|halt\|reset\|state` | 目标内核控制（`reset --no-run` 复位后暂停） |
| `read` | 读取落盘样本（`--start-ms` / `--end-ms` / `--limit` / `--max-points`） |
| `read --follow` | 持续跟踪新样本（`--interval` / `--duration`，Ctrl+C 结束） |
| `export <out.csv>` | 导出落盘 CSV（`--mode all\|recent\|custom`，`--force` 覆盖） |

```powershell
omni monitor elf load .\app.axf
omni monitor symbols --filter counter
omni monitor var add --symbol g_counter
omni monitor var add --symbol g_buf --index 3
omni monitor var list
omni monitor start --rate 1000
omni monitor read --limit 20
omni monitor read --follow --duration 5
omni monitor export .\monitor.csv --mode recent --recent 10 --force
omni monitor stop
```

> ℹ️ `var add --symbol` 会先按名字精确匹配；数组符号必须 `--index`，越界/歧义会直接拒绝。
> `read` 默认只显示 200 个样本（`--limit 0` 表示全部）；`--follow` 不受该限制，
> 默认从当前最新样本之后开始跟踪，不重复输出；需要回放历史时显式传 `--start-ms 0`。
>
> ℹ️ 采样数据落盘后 `read/export` 可跨会话读取；后端在读取前会 flush 当前文件，
> 因此采样进行中也能看到最新样本。
>
> ℹ️ SWD（HSS）采样在目标进入 WFI/低功耗时可能一直读到 0；`monitor start --transport swd`
> 会提示改用 `--transport rtt`（旧 OMNI 帧或 J-Scope RTT 通道；J-Scope 旧模式按通道顺序
> 添加变量）或 `--transport rtt_plus`（OMNI v1 或 J-Scope
> `JScope_Data_t`/`JScope_Config` 配置握手），或先 `monitor device halt`。

### `device` — 设备应用库

设备目录有三种来源：`builtin`（内置，只读）、`pack`、`flm`（自定义）。增删改只作用于用户库。

| 子命令 | 说明 |
| --- | --- |
| `list` | 列出设备（`--search` / `--source` / `--limit`） |
| `info <part>` | 查询单个设备详情 |
| `summary` | 各来源数量统计 |
| `create <json_file>` | 按 JSON 新增设备 |
| `update <part> <json_file>` | 按 JSON 更新设备（内置型号只读） |
| `delete <part> [-y]` | 删除设备（内置型号只读） |
| `custom <flm>` | 用 `.FLM` 算法文件创建自定义芯片 |
| `flm-info <flm>` | 从 `.FLM` 自动提取 Flash 参数（供 `custom` 填参） |
| `reimport` | 从 `device_info.json` 重新导入初始数据 |

`custom` 必填参数：`--part-number` `--flash-base` `--flash-size`(KB) `--ram-base` `--ram-size`(KB)；可选 `--core`（默认 `Cortex-M4`）`--vendor` `--display-name`。

```powershell
omni device summary
omni device list --search G32
omni device info g32f463xc
omni device flm-info .\G32F463.FLM          # 查看 FLM 的 base/size/page/sector
omni device custom .\G32F463.FLM --part-number MYCHIP --flash-base 0x08000000 `
    --flash-size 1024 --ram-base 0x20000000 --ram-size 128
omni device delete MYCHIP -y
```

### `rtt` — SEGGER RTT

| 子命令 | 说明 |
| --- | --- |
| `status` | 查询 RTT 会话状态（含上行缓存统计：`buffered_bytes` / `next_seq` / `dropped_bytes`） |
| `start` | 启动 RTT 会话（`--address` / `--size` 指定控制块搜索范围，`--up-channel` / `--down-channel` 选通道） |
| `scan` | 扫描目标 RAM 里的 RTT 控制块候选（不启动会话）；多候选时用 `start --address` 选当前固件 |
| `stop` | 停止 RTT 会话（已缓存的上行数据仍可读取） |
| `channels` | 列出 up/down 通道 |
| `read` | **读取上行数据**：一次性读取当前缓存，或 `--follow` 持续跟踪 |
| `send` | 发送数据：`--file PATH` / `--base64 DATA` / `--text TEXT`（三选一），`--channel` 指定通道 |
| `device run\|halt\|status\|reset` | 目标内核控制；`reset` 会重新初始化 RTT 控制块，`--no-run` 复位后停在暂停态 |

`read` 选项：

| 选项 | 说明 |
| --- | --- |
| `--channel N` | 只看指定 up channel（缺省全部通道） |
| `--since SEQ` | 从指定 seq 续读（默认 0 = 从当前最旧可用数据）。seq 在同一后端进程内**跨 `rtt start` 单调递增**；后端重启后从 1 开始 |
| `--max-bytes N` | 单次最多读取的字节数（默认 65536；按整块返回，不拆块） |
| `--follow` | 持续跟踪新数据（Ctrl+C 结束，退出码 0） |
| `--interval SEC` | follow 轮询间隔（默认 0.2） |
| `--duration SEC` | follow 持续秒数（默认 0 = 一直跟踪；适合 CI 定时采样） |
| `--out FILE` | 把原始字节追加写入文件（与 `--json` 可同时使用） |
| `--encoding ENC` | 文本解码编码（默认 utf-8；非法字节替换，`--json` 的 base64 无损） |

后端在轮询线程里把每个通道读到的数据同时写入一份 **64 KiB 环形缓存**（WebSocket 推送不受影响），
REST 与 CLI 都从这份缓存增量读取，因此：

- GUI 没开（或没连 WebSocket）时，CLI 依然能拿到日志；
- 多个 `rtt read` 客户端互不影响（各自维护 `cursor`，服务端不消费游标）；
- 缓存被覆盖时响应带 `lost: true`，CLI 会向 stderr 打警告；
- **seq 在后端进程内单调递增**：`rtt start/stop/start` 只清空缓存，不重置编号，旧会话的
  `next_seq` 可以继续作为 `--since` 游标；只有**后端重启**后 seq 才从 1 开始，此时旧游标
  会触发 `session_reset: true`，CLI 打警告并从当前最旧数据重读；
- `--json` 返回 `{seq, channel, data(base64), text, cursor, truncated, lost, session_reset, oldest_seq, next_seq, dropped_bytes}`，
  可直接用于 CI 断言；**`--json` 始终逐行输出 JSON（JSONL）**——一次性读也只有一行，
  与 `--follow --json` 完全同构，脚本可以统一按行解析。
- **`--json` 模式下 stdout 始终是纯 JSON/JSONL**：`session_reset` / `lost` 等警告放在响应的
  `warning` 字段里（不会写 stderr，避免 `2>&1` 把中文警告混进 JSON）；人类可读模式才把警告
  写到 stderr。`--follow --json` 在“只有警告、暂无数据”时也会输出一行带 `warning` 的对象。

```powershell
omni rtt scan --uid 852001270                 # 多候选时先看控制块地址
omni rtt start --uid 852001270
omni rtt read --uid 852001270                 # 打印当前已缓存日志
omni rtt read --uid 852001270 --follow        # 持续跟踪（Ctrl+C 退出）
omni rtt read --uid 852001270 --json          # 可断言的 JSON（含 seq/text）
omni rtt read --uid 852001270 --channel 0 --out rtt.log --follow --duration 10
omni rtt channels --uid 852001270
omni rtt send --uid 852001270 --text "hello"
omni rtt send --uid 852001270 --file .\payload.bin
omni rtt device halt --uid 852001270
omni rtt device reset --uid 852001270
omni rtt stop --uid 852001270
```

## 退出码约定

| 退出码 | 含义 |
| --- | --- |
| `0` | 成功 |
| `1` | 业务失败或运行错误（错误信息输出到 stderr，前缀 `错误:`） |
| `2` | 用法错误：未指定子命令、`argparse` 参数错误、多目标未指定 `-b/--board`；`build -t menuconfig` 在非交互终端或带 `--json`/`--quiet`、`modules generate --check` 检测到漂移时也返回 2 |
| `3` | `omni_config.py` 启动器环境错误：找不到 `omni` 或版本过低 |

脚本中判断后端是否存活：

```powershell
omni backend status --quiet
if ($LASTEXITCODE -ne 0) { omni backend start }
```

后端异常时 CLI 会区分三种情况，不再一律说“未找到后端”：

| 情况 | 提示 |
| --- | --- |
| 端口无监听 | 无法连接后端，引导 `omni backend start`（或 `--managed`） |
| 端口在监听但请求超时 | 后端无响应（可能僵死/被硬件操作阻塞），引导 `omni backend stop` 后重启 |
| 后端返回 4xx/5xx | 透传后端 `detail` |

## 输出编码

CLI 在管道/重定向下会把 stdout/stderr 显式设为 UTF-8（`errors=backslashreplace`），
避免中文 Windows 的 cp936 编码与消费端（PowerShell 7 / CI / Node）的 UTF-8 解码不一致，
从而产生 `�`（U+FFFD）。设置了 `PYTHONIOENCODING` 时尊重用户配置。

后端日志（stderr）同样固定为 UTF-8，`.backend.log` 不再出现中文乱码。

构建脚本会在打包前检查所有第一方 `.py` 是否为合法 UTF-8 且不含 U+FFFD，并在打包后
运行 `omni backend -h` 校验帮助输出：

```powershell
python scripts\build-exe.ps1      # 构建单文件 exe（内含源码编码检查 + 产物自检）
```

## 环境变量

| 变量 | 说明 |
| --- | --- |
| `OMNI_BACKEND_HOME` | CLI 管理的 backend bundle store 根目录（默认 `%LOCALAPPDATA%\omni\bundles` / `$XDG_DATA_HOME/omni/bundles`） |
| `OMNI_DATA_DIR` | link 后端的用户库/Pack/FLM 可写目录；显式值优先，否则 CLI 启动时用 `<link 状态目录>\data` |
| `OMNI_LINK_HOME` / `OMNI_BUS_HOME` | GUI 安装根目录（其下含 `resources\python`）。装在非默认盘符或便携目录时用于定位内置后端 |
| `OMNI_BACKEND_DIR` | 后端根目录（含 `server.py`）。wheel 安装后用于定位后端 |
| `OMNI_BACKEND_SERVER` | 直接指定 `server.py` 路径，优先级最高 |
| `OMNI_BACKEND_PORT` | 后端端口覆盖（与 Electron 主进程一致） |
| `OMNI_PROJECT_DIR` | 本地构建命令的工程根目录覆盖 |
| `OMNI_EMB_ROOT` / `OMNI_ROOT` | 本地构建命令的 omni 框架根目录覆盖（接受仓库根或 `omni/`） |
| `OMNI_BOARD` | 本地构建命令的默认板级目标 |
| `OMNI_CLI` | `omni_config.py` 启动器查找的 `omni` 可执行文件/目录 |
| `OMNI_PROJECT_SKIP_VERSION_CHECK` | 设为 `1` 时启动器跳过版本检查 |
| `OMNI_XTENSA_GCC` | Xtensa GCC 覆盖（可执行文件或 bin 目录；size/objcopy 从同目录派生） |
| `OMNI_ESPTOOL` | esptool 可执行文件覆盖 |
| `IDF_TOOLS_PATH` | ESP-IDF 工具目录（含 `tools/`、`python_env/`），用于自动发现 Xtensa GCC/esptool |

`server.py` 定位优先级：`OMNI_BACKEND_SERVER` → `OMNI_BACKEND_DIR` → 用户级 `cli.config.json`（`cli-package.ps1` / `save_backend_dir` 写入）→ 仓库布局探测（含 submodule 布局）→ 已安装 GUI 的内置后端（含注册表反查）。

实际启动可执行文件时，若处于打包态或源码布局找不到 `server.py`，会先使用
`OMNI_BACKEND_HOME`/默认 store 中 `resolve` 出的最高版本 bundle，再回退到旧 GUI/同目录 exe。
`omni backend resolve` 的 `--json` 字段是应用集成的稳定接口。

已安装 GUI 的查找不依赖盘符：未设 `OMNI_*_HOME` 时，CLI 还会从注册表 `Uninstall` 键的
`InstallLocation` / `DisplayIcon` / `UninstallString` 反推安装根目录，因此装到
`D:\Program Files\OMNI Bus` 这类非默认路径也能自动复用其内置后端。

## 运行时文件

均位于用户级状态目录（`%LOCALAPPDATA%\omni-link\`，`OMNI_STATE_DIR` 可覆盖）——
不再写进包目录或仓库，避免弄脏 git（尤其在 submodule 里）：

| 文件 | 说明 |
| --- | --- |
| `cli.config.json` | 持久化的后端目录（wheel 安装时写入） |
| `.backend_runtime.json` | 常驻后端的 pid / port 记录 |
| `.backend.log` | 后端 stderr 日志，启动失败时排查用 |
| `.backend.handshake.jsonl` | 常驻模式握手文件（stdout 重定向） |

## 测试

> 下面的 `& .\.venv\Scripts\python.exe` 指方式一装出来的 venv 解释器；**没建 venv 就换成
> `python`**（在仓库根执行即可，测试脚本会自行把仓库根加入 `sys.path`）。

```powershell
cd D:\workspace\embedded\omni-cli

# 全部离线回归（无需硬件/后端）：CLI 全命令组
Get-ChildItem tests\test_*.py | ForEach-Object { & .\.venv\Scripts\python.exe $_.FullName }

# 单个用例
& .\.venv\Scripts\python.exe tests\test_cli_fixes.py

# 源码编码检查（UTF-8 / 无 U+FFFD）
& .\.venv\Scripts\python.exe -c "import sys; sys.path.insert(0,'tests'); import support; print(support.check_source_encoding(support.REPO_ROOT) or 'OK')"

# 种子用例：自检 + 探针/目标 + 设备库 + Commander（不写 Flash）
powershell -File scripts\cli-smoke.ps1 -UseInstalled

# 追加破坏性回环：program → verify（含 bytes_verified 断言）→ blank-check → erase → blank-check
powershell -File scripts\cli-smoke.ps1 -UseInstalled -Firmware .\app.hex

# 追加调试控制段：elf load → src files → bp add/list/del → regs → mem → stack/locals/disasm → periph → session
powershell -File scripts\cli-smoke.ps1 -UseInstalled -Elf .\app.axf

# 追加 RTT 上行读取：rtt start → status → read --json → read --follow --duration 2 → stop
powershell -File scripts\cli-smoke.ps1 -UseInstalled -Rtt
```

`-UseInstalled` 表示使用 venv 中已安装的 `omni.exe`；省略则用源码 `python -m omni_cli`。脚本会自行拉起后端、自动取第一个探针，结束时清理进程，每条命令后打印 `exit=`。
`cli-smoke.ps1` 还会检查帮助输出无 U+FFFD、缺少 `--target` 的 `probe connect` 立即失败，任一检查不通过时脚本以非 0 退出。

`tests/` 里有一部分"契约测试"直接断言 omni-link 后端的内部实现（RTT 环形缓存、flash payload、pack 管理）。
它们按以下顺序寻找后端源码：`OMNI_LINK_PYTHON` → submodule 布局 → 同级 `omni-backend/link`
（或 `omni-link/vendor/omni-backend/link`）→ 旧布局 `omni-link\python`；都找不到时打印
`SKIP` 而不是失败，因此 CI 不需要拉 omni-link。

## 技能（skills）

`skills/omni-cli/` 是「omni-cli 实机联调」技能的**源**（SKILL.md + 辅助脚本），
`omni-emb/.agents/skills/omni-cli/` 是给 omni-emb 的 agent 用的同步副本。

```powershell
python scripts/sync-skill.py --check   # 检查副本是否漂移（提交前/CI）
python scripts/sync-skill.py           # 同步到 ..\omni-emb\.agents\skills\omni-cli
```

默认目标可用 `--target` 覆盖；同步会删除目标里源中不存在的文件（忽略 `__pycache__`）。

## 常见问题

**`错误: 未找到正在运行的后端`**
先 `omni backend start`，或给命令加 `--managed`。

**`后端在端口 xxxxx 上有监听但 HTTP 无响应` / `请求超时`**
后端进程还活着，但被挂起的 pyOCD 操作（连接/烧录/调试）拖住了。执行 `omni backend stop`
（会按端口定位进程树强杀）后重新 `omni backend start`。连接超时也会把该探针会话标记为失效，
不需要重启后端即可重试。

**`错误: 未找到后端 server.py: ...\site-packages\server.py`**
wheel 安装后未记录后端位置。重跑 `scripts\cli-package.ps1`，或临时设置 `OMNI_BACKEND_DIR` 指向 `python\` 目录。

**`omni config ...` 报“命令已移除”**
配置改用 `omni build ... --configure-only`，Keil/cbuild 导出用 `-t export`，交互配置用
`-t menuconfig`。旧命令不会回退到 CLI 内置的冻结配置生成器。

**`omni build -t menuconfig` 报需要交互式终端 / 不支持 `--json` / `--quiet`**
它是 curses 交互目标，需在 PowerShell/CMD 终端运行；CI 请直接修改配置文件后构建。
Windows 下若报找不到 `curses`，给 CMake 使用的 Python 安装 `windows-curses`。

**`omni build -t export` / `-t menuconfig` 报没有对应 target**
工程需使用 omni-embedded 的 `omni_bootstrap()` 并更新到带 `export`/`menuconfig` target 的版本，
然后用 `--cmake` 重新 configure。多板工程必须带 `-b/--board`。

**`omni_config.py` 报“未找到 omni CLI”或版本过低**
构建钩子通过启动器调用 CLI。安装 OMNI CLI（0.3.2+），或设置
`OMNI_CLI=D:\path\to\omni.exe`。启动器返回码 3 表示环境问题，不是配置生成失败。

**J-Link 连不上目标**
必须用 `--jlink-device` 指定 SEGGER 数据库中的设备名（大小写敏感），例如 `--jlink-device G32F463XC`。该名称与 CMSIS-PACK 型号不一定相同。

**`错误: incorrect number of arguments`**
命令参数个数或格式有误，常见是地址被拆成多个 token。用 `omni commander exec help <命令>` 查用法，例如 `read32 0x080000C0 4`（地址是一个 token）。

**`device info` 查不到型号**
设备库中型号为小写（如 `g32f463xc`），查询时需保持一致。

**改了源码但 `omni` 行为没变**
wheel 安装态用的是 site-packages 中的副本，重跑 `cli-package.ps1` 重新安装即可。
