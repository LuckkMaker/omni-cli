# `omni build` 加入堆栈分析的可行性评估

> 状态：已实现（0.57.0 MVP；框架级开关未做）  
> 评估日期：2026-12-07  
> 基线：omni CLI 0.56.0、omni 框架 0.5.3、Arm Compiler for Embedded 6.23、Arm GNU Toolchain 13.3.Rel1  
> 结论：**可行。已按“AC6 先行、GCC 紧随、clang 降级、任务容量二期”落地。**

## 0. 结论

`omni build` 已经能给出 ROM/RAM 总量（`-t size`）、区域占用（`memory_regions`）和符号级
明细（`-t rom-report` / `ram-report` / `footprint`）。**栈是这套账里最后一块静态数据**，
加一个 `-t stack-report` 在技术上成立，而且 AC6 的成本比预期低很多。

| 范围 | 可行性 | 数据来源 | 建议 |
| --- | --- | --- | --- |
| AC6 主栈 / 中断栈 / 任务入口深度 | 高 | `armlink --callgraph` 生成的 `omni.htm` | 首发 |
| GCC 主栈 / 中断栈 / 任务入口深度 | 中高 | `-fcallgraph-info=su` 生成的 `*.ci` + ELF | 紧随 AC6 |
| clang | 低（只能给函数帧） | `-fstack-usage` 生成的 `*.su` | 降级输出或二期 |
| AC5 | 不可行 | `omni build` 没有 `ac5.cmake` 工具链文件 | 不在范围 |
| RTOS 任务栈容量自动匹配 | 中 | 源码 / `osThreadAttr_t` / 运行期 | 二期 |
| 运行期真实高水位 | 已有 | `omni rtos list --stack` 的 `free_bytes` | 用于交叉验证，不重复实现 |

如果“堆栈分析”只是指**把 `.stack` / `.heap` 区域在 build 输出里单列**，那是另一个更小的
功能：解析 map/ELF 即可，1 人日内完成；但它回答不了“最坏调用链有多深”，价值远低于本文
讨论的调用链分析。

## 1. 先定义范围

本文的“堆栈分析”指**构建期静态栈用量分析**：

- 每个函数的栈帧大小；
- 函数之间的调用关系（调用图）；
- 每个“根”（`main`、中断服务函数、RTOS 任务入口）的最坏栈深度和调用链；
- 与链接脚本预留的栈容量比较，给出占用率和超限告警。

**不是**以下已有能力：

- `omni debug stack`：运行期调用栈回溯；
- `omni rtos list --stack`：FreeRTOS 任务栈高水位（剩余字节）；
- `utilities/coredump/omni_coredump.py`：故障现场转 GDB core。

也**不解决**：栈溢出检测、堆使用分析、`alloca`/VLA 的精确值、中断优先级嵌套的完整最坏
情况。这些边界要在输出里写清楚，不能给用户一个看似精确的数字。

## 2. 现有构建管线的集成点

`omni build` 当前的处理顺序在 `omni_cli/commands/build.py`：

1. `-t` 先经过 `builder/footprint.py` 的 `report_kinds()`；报告目标不交给 CMake/Ninja，
   而是构建成功后读产物；
2. `builder/runner.py` 执行 CMake 配置 + Ninja 构建，收集 `omni.axf` / `omni.elf` /
   map / `memory_regions`；
3. 构建成功后，`footprint.build_report()` 直接解析 ELF symtab 输出符号级报告。

栈分析可以复用同一条路：新增 `builder/stack.py`，`-t stack-report` 在构建成功后读
`omni.htm`（AC6）或 `*.ci`（GCC），再和 ELF / map 合并。**不需要碰 Ninja 目标，也不需
要新增后端接口。**

## 3. 数据源实测

以下数据是在本机 `omni-emb` 示例工程上实际跑出来的，用于判断“能不能拿到数据”，不是
某个工程的性能承诺。AC6 与 GCC 的数值不同是正常的：两套编译器的帧布局和优化不同。

### 3.1 AC6：`armlink --callgraph`（推荐，成本最低）

关键发现：**只需要加链接选项，不需要改编译选项。** armclang 生成的目标文件默认带
armlink 能识别的栈信息；实测不传 `-fstack-usage` 也能算出每个函数的栈大小。

给 CMake 传 `-DCMAKE_EXE_LINKER_FLAGS=--callgraph`（注意：CMake 这里直接调用
`armlink.exe`，`-Wl,--callgraph` 会被当成未知选项报 `L3900U`）。链接后生成
`omni.htm`，里面有：

- 全局 `Maximum Stack Usage = N bytes + Unknown(...)`；
- 每个函数的 `(Thumb, N bytes, Stack size S bytes, ...)`；
- 每个函数的 `[Stack] Max Depth = D` 和 `Call Chain = ...`；
- `[Calls]` / `[Called By]` / `[Address Reference Count]` / `Function Pointers`，
  可以直接识别“只通过函数指针被引用”的根（RTOS 任务入口、回调、ISR）；
- `+ Unknown Stack Size` 标记汇编/无法分析的部分。

（下面的 `ARM_LIB_STACK` / `STACK` 来自 `memory_regions` 或 map，不是 htm 的内容。）

实测 `examples/rtos/cmsis_freertos`（stm32f103cb）：

```text
Maximum Stack Usage = 368 bytes + Unknown(Cycles, Untraceable Function Pointers)
main           Max Depth = 368
start_thread   Max Depth = 352
led_thread     Max Depth = 192
ARM_LIB_STACK  1024 B
```

实测 `examples/usb/usbd_cdc_uart_bridge`（stm32f407ig）：

```text
Maximum Stack Usage = 620 bytes + Unknown(...)
uart_thread          Max Depth = 620
main                 Max Depth = 428
line_coding_thread   Max Depth = 452
start_thread         Max Depth = 356
led_thread           Max Depth = 212
USART1_IRQHandler    Max Depth = 348
SysTick_Handler      Max Depth = 228 + Unknown Stack Size
STACK                1024 B
```

结论：**AC6 的“根、深度、链、未知标记”都是现成的**，CLI 只需要解析 HTML、匹配容量和
根，不需要自己算最长路径。`omni.htm` 约 89 KB（小工程）到 361 KB（USB 工程），可以接受。

风险：HTML 是 Arm 的展示格式，不同 AC6 版本可能变。解析要宽松，只依赖 `Stack size`、
`Max Depth`、`Call Chain`、`Maximum Stack Usage` 几个关键字；拿不到 `Max Depth` 时退化为
“全局最大 + 一条链”。

### 3.2 GCC：`-fcallgraph-info=su`（可行，但结果是下界）

GCC 没有 armlink 那种“每个函数 Max Depth”的现成结果，需要两步：

1. 编译时加 `-fcallgraph-info=su`，每个目标文件旁生成一个 `<obj>.ci`（VCG 文本）；
2. CLI 合并所有 `.ci`，按“函数自身帧 + 被调函数深度”算最长路径。

`.ci` 的内容正好够用：

```text
node: { title: "mid" label: "mid\nn.c:2:31\n48 bytes (static)" }
edge: { sourcename: "mid" targetname: "leaf" label: "n.c:2:67" }
```

实测 `examples/basic/template`（stm32f407ig，104 个 `.ci`，491 个节点，600 条边）：

- `main` 深度 232 B；
- 链接脚本 `_Min_Stack_Size = 0x400`（1024 B）；
- ELF 里实际链接了 154 个函数，其中约 100 个是弱别名（各 IRQ 都指向
  `Default_Handler`），真正有 `.ci` 节点的约 54 个；其余是汇编或未链接代码。

实测 `examples/usb/usbd_cdc_uart_bridge`（stm32f407ig，128 个 `.ci`，1371 个节点，
2714 条边）：

```text
main                 368 B
led_thread           184 B
uart_thread          584 B
uart_tx_thread       200 B
line_coding_thread   376 B
start_thread         312 B
```

注意点：

- `.ci` 里的 `N bytes` 是**函数自身帧**，不是包含被调函数的累计值，深度必须自己累加；
- `-fcallgraph-info` 对 C/C++ 都有效；omni 工程目前以 C 为主，若有 C++，同样的选项也要
  加进 `CMAKE_CXX_FLAGS`；
- 汇编、预编译库没有 `.ci`，对应路径要标“未知”；
- `.ci` 覆盖所有编译过的 TU，包括被 `--gc-sections` 丢掉的代码，必须和 ELF 里实际
  链接的函数求交；
- 静态函数重名、LTO、旧版 GCC 都要降级或告警；
- 函数指针调用在 `.ci` 里是 `__indirect_call` 占位，没有目标，深度只能当**下界**。

结论：**GCC 可行，但输出必须写成“≥ N B”，不能写成精确值。**

### 3.3 clang：只能给函数帧

clang 支持 `-fstack-usage`，生成 `.su`：

```text
s1.cpp:1:_ZN2ns1fEi  20  static
```

函数名是 mangled，能和 ELF 对上，但**没有调用图**。因此 clang 只能列出“函数帧 Top N”，
不能给出最坏深度/调用链。补调用图需要反汇编（`llvm-objdump`）或额外的 LLVM pass，
成本和准确度都不划算，建议一期只做降级输出，二期再评估。

### 3.4 AC5 / 非 CMake 工程

`omni build -c ac5` 目前会在 `toolchain_file()` 直接报“工具链文件尚未提供”。AC5 的
`--callgraph` 是另一套格式，不在本方案范围。IAR、Keil uVision 工程也不走 `omni build`
的 CMake 管线，天然不支持。

### 3.5 复现命令

在示例工程根目录：

```powershell
# AC6：只加链接选项
omni build -b stm32f103cb -c ac6 --cmake `
  "--cmake-arg=-DCMAKE_EXE_LINKER_FLAGS=--callgraph"

# GCC：加编译选项（首次会全量重编译）
omni build -b stm32f407ig -c gcc --cmake `
  "--cmake-arg=-DCMAKE_C_FLAGS=-fcallgraph-info=su"
```

注意 `--cmake-arg=-D...` 必须用 `=` 连写；写成 `-o -D...` 时 argparse 会把 `-D` 当成
另一个选项，报 `expected one argument`。这也是建议 CLI 内部注入开关、而不是让用户手写
`-o` 的原因之一。

## 4. 关键难点

### 4.1 栈容量从哪里来

- **AC6 / FreeRTOS 工程**：`memory_regions` 里已经有 `ARM_LIB_STACK`（实测 cmsis_freertos
  是 1024 B），直接用；
- **AC6 / 启动文件自带 STACK**：map 里有 `STACK ... Section 1024`，或 scatter 里的
  `__STACK_SIZE`，解析得到；
- **GCC / STM32Cube 风格 .ld**：map 里有 `_Min_Stack_Size = 0x400`，实测可直接读；
  其他写法（`__STACK_SIZE`、`_stack_size`、显式 `.stack` 段）做一个候选名列表；
- 都找不到时用 `--stack-size BYTES` 让用户显式给，报告里注明“容量未知”。

**RTOS 任务栈容量**是另一回事：`xTaskCreate(..., stack_size, ...)` 或
`osThreadAttr_t.stack_size` 的值不在 ELF 调用图里，静态上不能可靠恢复。一期只报“任务
入口的最坏深度”，容量列留空或由 `--stack-task name=bytes` 提供；二期再做源码扫描/配置/
运行期读取。

### 4.2 根怎么找

- **main**：`main` 符号；
- **中断**：解析 `.vectors` / `.isr_vector` 段，每个表项是 Thumb 地址（bit0=1），映射到
  符号；大量弱别名会折叠到 `Default_Handler`，不需要重复计算；
- **RTOS 任务入口 / 回调**：
  - AC6：`omni.htm` 的 `[Address Reference Count]` + 没有 `[Called By]`，实测能自动
    找到 `led_thread`、`start_thread`；
  - GCC：扫 `.text` / `.rodata` 里的 32 位字面量，`word & ~1` 命中函数地址就视为
    “被取地址”；实测能找到 `led_thread`、`uart_thread`、`line_coding_thread` 等；
    会有误报（跳转表、常量表），所以输出要标“候选”；
  - 最稳的兜底：`--stack-root NAME` 显式指定。

### 4.3 中断与异常帧

Cortex-M 异常入栈 8 个字（32 B）；使能 FPU 且发生惰性 stacking 时最多 26 个字
（104 B）。静态调用图里没有这部分，报告要单独加：

- 主栈最坏深度 + 一个异常帧；
- 中断嵌套无法完整建模，只能给“主栈 + 单个最深 ISR + 异常帧”的保守估计，并注明假设；
- 8 B 栈对齐也要留。

### 4.4 准确性表述

- AC6：链接器算的是**静态上界**，但不含异常帧和中断嵌套；
- GCC：函数指针、汇编、预编译库会让结果变成**静态下界**；
- 两者都不能当成运行时承诺。输出里必须有 `confidence`（`upper` / `lower` / `partial`）
  和 `unknown` 列表，不能只给一个数字。

## 5. 建议设计

### 5.1 CLI

```text
omni build -t stack-report
omni build -t stack-report,rom-report
omni build -t stack-report --json
```

选项建议：

| 选项 | 作用 |
| --- | --- |
| `--stack-size BYTES` | 覆盖主栈容量（map 里找不到时） |
| `--stack-root NAME` | 追加根函数（可重复，用于回调/任务入口） |
| `--stack-task NAME=BYTES` | 给任务入口配容量（二期也可换成工程配置） |
| `--stack-top N` | 函数帧 Top N，默认 20 |
| `--json` | 结构化输出到 `payload["stack"]` |

`-t stack-report` 与现有 `rom-report` / `ram-report` / `footprint` 可以逗号组合；`stack`
作为别名。帮助文案、README 命令表、`skills/omni-cli/SKILL.md` 按仓库规范同步。

### 5.2 构建期开关

MVP 采用 CLI 直接注入 CMake 变量，不要求 omni 框架升级（避免跨仓版本耦合）：

- AC6：`CMAKE_EXE_LINKER_FLAGS` 追加 `--callgraph`；
- GCC：`CMAKE_C_FLAGS` / `CMAKE_CXX_FLAGS` 追加 `-fcallgraph-info=su -fstack-usage`；
- clang：`CMAKE_C_FLAGS` / `CMAKE_CXX_FLAGS` 追加 `-fstack-usage`。

`analysis_cmake_args()` 先读 CMakeCache 和用户 `-D` 参数：已经带齐选项时不再注入；
缺选项时返回 `-DNAME=...` 并强制 configure，用户原有的 flags 会保留。`--clean` 时按
空缓存处理，避免删目录后丢开关。

代价：**开启分析会改 CMake 缓存；GCC/CLANG 首次要重编译全部 C 文件**（实测 template
105 步 7.3 s，USB 工程更大），AC6 通常只多一次链接（改缓存也可能触发部分重编译）。
之后增量构建不受影响。报告里要提示这一点，避免用户以为命令卡住。

开关是构建目录级缓存：一旦开启，后续普通 `omni build` 也会带着分析选项（GCC 多出
`.ci`，AC6 每次链接多写 `omni.htm`）。需要彻底关掉时用 `--clean` 重建。

框架级 `OMNI_STACK_ANALYSIS` 仍可作为后续清理：它能把编译器差异收进 omni 框架，
但需要 omni-emb 先发版，MVP 不依赖它。

### 5.3 数据流

```text
run_build(...)  ->  omni.axf / omni.elf / map / memory_regions
      |
      +-- AC6   : parse omni.htm  ->  roots / depth / chain / unknown
      +-- GCC   : compile_commands.json -> *.ci -> graph -> longest path
      +-- CLANG : *.su -> function frames only
      |
      +-- capacity: memory_regions / map / linker script / --stack-size
      |
      v
  payload["stack"] + 人读报告
```

实现要点：

- 用 `compile_commands.json` 里的 `-o` 定位 `.ci` / `.su`，避免陈旧文件；检测到
  `-flto` 时直接告警并降级；
- **产物新鲜度校验**：`omni.htm` 不能早于 `omni.axf`，`.ci` 不能早于对应
  `.o`/`.obj`；把分析开关关掉后旧文件不会自动删除，不能拿上一次的 `omni.htm` 当结果；
- 复用 `footprint.read_elf()`，但需要扩展：保留 `size == 0` 的函数符号、读 section
  的 `sh_offset`（用于 `.vectors` / 地址字面量扫描）；
- HTML 用标准库 `html.parser` 或宽松正则，不引入第三方依赖；
- 失败不阻断构建：栈分析是构建后的附加报告，解析失败时给 `警告:` + 原始产物路径，
  退出码仍按构建结果。

### 5.4 输出示意

```text
栈分析  omni.axf（AC6，armlink --callgraph）
  主栈   428 B / 1024 B   42%   最深 main → app_main → ... → atomic_inc_32
  中断   USART1_IRQHandler 348 B（+ 异常帧 32 B）
  任务   uart_thread          620 B / 1024 B   61%
         line_coding_thread   452 B /  512 B   88%   警告: 接近上限
  函数   HAL_UART_IRQHandler   96 B
  未知   Untraceable Function Pointers ×1
```

表格宽度、`警告:` 前缀、`--color` 开关都沿用现有 `report.py` / `formatting.py` 的做法；
`--json` 时 stdout 只有 JSON。

### 5.5 JSON 草案

```json
"stack": {
  "method": "armlink-callgraph",
  "confidence": "upper",
  "main": {"depth": 428, "capacity": 1024, "chain": ["main", "app_main"]},
  "roots": [
    {"name": "uart_thread", "kind": "task", "depth": 620, "capacity": 1024,
     "chain": ["uart_thread", "uart_receive_continuous"]}
  ],
  "functions": [{"name": "HAL_UART_IRQHandler", "own": 96, "depth": 348}],
  "unknown": [{"kind": "function-pointer", "detail": "Untraceable Function Pointers ×1"}]
}
```

`confidence` 取 `upper`（AC6）、`lower`（GCC）、`partial`（clang）。

## 6. 实测验证与工作量

### 6.1 已经验证的事

- AC6 只加链接选项就能拿到每个函数 `Max Depth` / `Call Chain` / 未知标记；
- GCC `.ci` 能覆盖实际构建的 C 代码，能算主栈和任务入口深度；
- 栈容量在两类工程里都能从 `memory_regions` / map 读到；
- 地址引用扫描能找到 RTOS 任务入口；
- 样例工程的构建时间、产物大小可接受（AC6 htm 89-361 KB；GCC `.ci` 128 个约 1.4 MB）。

### 6.2 工作量估算

| 阶段 | 内容 | 人日 | 版本 |
| --- | --- | --- | --- |
| 0 | 本评估 + 样例验证 | 1 | — |
| 1 | AC6 `stack-report`：htm 解析、容量、根、文本/JSON、测试 | 2-3 | CLI 0.57.0 |
| 2 | GCC：`.ci` 解析、最长路径、live 过滤、容量、未知/环 | 3-4 | CLI 0.57.0 |
| 3 | clang 降级（函数帧 Top N，明确“无调用图”） | 1 | CLI 0.57.0 |
| 4 | RTOS 任务容量：`osThreadAttr_t` / `xTaskCreate` 源码扫描或配置 | 2-3 | 未排期 |
| 5 | README / skill / changelog / 离线回归 | 2 | 0.57.0 |

MVP（AC6 + GCC 的主栈/ISR/任务入口深度，以及 clang 函数帧）已落地；RTOS 任务容量仍
依赖 `--stack-task` 手工给，源码扫描留到后续。

### 6.3 落地清单

按仓库 `AGENTS.md`：

- `omni_cli/builder/stack.py`（新增）、`commands/build.py`（`-t` 分发 +
  `--stack-*` 选项）、`builder/footprint.py`（ELF 读取器扩展）；
- `tests/test_stack.py`：合成 `.ci` / `.htm` / ELF / map，覆盖递归、间接调用、未知、
  容量缺失、拼写错误等分支；
- `README.md` 的 build 命令表与示例、`skills/omni-cli/SKILL.md` 的 build 段、
  `docs/changelog.md` 新版本段落、`omni_cli/__init__.py` 版本号；
- 不依赖 omni 框架新版本；旧构建目录首次加 `-t stack-report` 时会自动重新
  configure，分析产物缺失/过期时提示 `--clean`，不直接抛 traceback。

## 7. 风险与备选

| 风险 | 影响 | 缓解 |
| --- | --- | --- |
| 把 GCC 下界当精确值 | 用户按偏小的数字配栈，可能溢出 | 输出 `≥` / `confidence`，给余量建议；与 `rtos list --stack` 交叉验证 |
| RTOS 任务容量无法自动匹配 | 任务栈只能看深度，不能看百分比 | 一期留空/`--stack-task`；二期源码扫描或运行期 |
| AC6 HTML 格式随版本变化 | 解析失败 | 宽松解析 + 关键字段缺失降级；保留原始 `omni.htm` 路径 |
| 首次开启全量重编译 | 用户以为卡住 | 构建前/报告中提示；复用已有 `-t` 报告流程 |
| CLI 直接注入 CMAKE_* flags | 分析开关留在构建目录缓存 | 读 cache 合并且不重复注入；`--clean` 可清掉 |
| LTO / 汇编 / 预编译库 | 深度不完整 | 检测并告警，标“未知”，不静默给数字 |
| 中断嵌套 / FPU 异常帧 | 实际栈比静态值大 | 固定加异常帧（32/104 B）+ 8 B 对齐，注明假设 |

备选方案：

1. **只做 AC6**：成本最低，覆盖 Keil 用户；GCC 后续。
2. **只做运行期**：继续用 `omni rtos list --stack` 看高水位；但看不到最坏调用链，
   也不能在构建阶段拦住问题。
3. **外部工具**：puncover 等只做体积；栈分析工具会引入依赖、格式和退出码不统一，
   与 CLI 的 `--json` / 退出码约定冲突。

## 8. 建议

**建议做，按“AC6 先行、GCC 紧随、clang 降级、任务容量二期”的节奏。**

一期就把 `confidence` / `unknown` / 容量缺失做进输出，宁可少给一个数字，也不要把静态
下界包装成精确值。AC6 的实测数据已经足够支撑 `-t stack-report` 的 MVP；GCC 的调用图
数据也够用，只是要多做“求交、环检测、未知标记”三件事。

如果目标只是“在 build 输出里看到栈/堆区域占了多少”，不必引入本方案，解析 map 即可；
本方案的价值在**最坏调用链**和**任务/中断入口的深度对比**。
