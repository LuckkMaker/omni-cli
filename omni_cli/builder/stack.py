"""构建期栈用量分析：``omni build -t stack-report`` 的实现。

数据来源按编译器分三档：

* AC6：链接时 ``--callgraph`` 生成的 ``omni.htm``，里面有每个函数的
  ``Stack size`` / ``Max Depth`` / ``Call Chain``；
* GCC：编译时 ``-fcallgraph-info=su`` 生成的 ``*.ci``（VCG 文本），
  合并后按「函数自身帧 + 被调函数深度」算最长路径；
* clang：``-fstack-usage`` 生成的 ``*.su``，只有函数帧，没有调用图。

这里只读构建产物，不执行编译器/链接器；容量、根函数和 ELF 符号都从
``omni build`` 已经收集的 map / ELF 里取。
"""

from __future__ import annotations

import glob
import html
import json
import os
import re
import struct
from dataclasses import dataclass, field
from typing import Optional

from ..core.context import ProjectError
from .footprint import read_elf
from .memory import format_size

#: ``-t`` 里的栈报告写法。
STACK_TARGETS = ("stack", "stack-report", "stack_report")
#: 主栈占用超过该比例时提示“接近上限”。
HIGH_USAGE = 85.0


# ---------------------------------------------------------------- 目标解析


def split_stack_target(target: Optional[str]) -> tuple:
    """把 ``-t`` 拆成 (是否要栈报告, 剩余给别的报告/CMake 的目标)。

    支持逗号组合，例如 ``stack-report,rom-report``；大小写、下划线与连字符
    都接受。拼错的 ``stack-reportty`` 原样留下，交给上层按 CMake 目标透传
    （与 ``report_kinds`` 的行为一致）。
    """

    if not target:
        return False, None
    stack = False
    rest = []
    for token in target.split(","):
        value = token.strip()
        if not value:
            continue
        if value.replace("_", "-").lower() in STACK_TARGETS:
            stack = True
        else:
            rest.append(value)
    return stack, ",".join(rest) if rest else None


# ---------------------------------------------------------------- 构建开关


def _desired_flags(compiler: str) -> dict:
    """栈分析需要的 CMake 变量 -> 追加的选项。"""

    compiler = (compiler or "").lower()
    if compiler == "ac6":
        # omni 的 armclang6.cmake 让 CMake 直接调用 armlink，因此这里不需要
        # ``-Wl,`` 前缀；带前缀会被 armlink 当成未知选项（L3900U）。
        return {"CMAKE_EXE_LINKER_FLAGS": ["--callgraph"]}
    if compiler in ("gcc",):
        return {
            "CMAKE_C_FLAGS": ["-fcallgraph-info=su", "-fstack-usage"],
            "CMAKE_CXX_FLAGS": ["-fcallgraph-info=su", "-fstack-usage"],
        }
    if compiler == "clang":
        return {
            "CMAKE_C_FLAGS": ["-fstack-usage"],
            "CMAKE_CXX_FLAGS": ["-fstack-usage"],
        }
    return {}


def _cache_values(build_dir: str) -> dict:
    """读 CMakeCache 里的 ``NAME:TYPE=value``，只取字符串变量。"""

    path = os.path.join(build_dir, "CMakeCache.txt")
    values: dict = {}
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            for line in handle:
                line = line.strip()
                if not line or line.startswith(("//", "#")):
                    continue
                key, sep, value = line.partition("=")
                if not sep:
                    continue
                name = key.split(":", 1)[0]
                values[name] = value
    except OSError:
        pass
    return values


def _arg_value(cmake_args: Optional[list], name: str) -> Optional[str]:
    prefix = f"-D{name}="
    for arg in cmake_args or []:
        if arg.startswith(prefix):
            return arg[len(prefix):]
    return None


def analysis_cmake_args(
    compiler: str,
    build_dir: str,
    *,
    fresh: bool = False,
    cmake_args: Optional[list] = None,
) -> tuple:
    """返回 (要追加的 ``-D`` 参数, 是否需要强制 configure)。

    不能只依赖命令行注入：用户可能已经手动开过分析；也不能只看 CMakeCache：
    ``--clean`` 会把缓存删掉。两处合起来判断，已经带齐选项时不重复注入。
    """

    desired = _desired_flags(compiler)
    if not desired:
        return [], False

    cache = {} if fresh else _cache_values(build_dir)
    args: list = []
    needs_configure = False
    for name, flags in desired.items():
        current = _arg_value(cmake_args, name)
        if current is None:
            current = cache.get(name, "")
        missing = [flag for flag in flags if flag not in current]
        if missing:
            value = " ".join([current, *missing]).strip()
            args.append(f"-D{name}={value}")
            needs_configure = True
    return args, needs_configure


# ---------------------------------------------------------------- 通用小工具


def _read_text(path: Optional[str]) -> str:
    if not path or not os.path.isfile(path):
        return ""
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            return handle.read()
    except OSError:
        return ""


def _int_value(text: str) -> Optional[int]:
    text = (text or "").strip()
    try:
        return int(text, 0)
    except (TypeError, ValueError):
        return None


def _basename(path: str) -> str:
    return os.path.basename(path.replace("\\", "/"))


def _is_fresh(artifact: str, reference: str, tolerance: float = 2.0) -> bool:
    """分析产物不能早于对应的镜像/对象文件；旧产物会静默给出旧结果。"""

    if not reference or not os.path.isfile(reference):
        return True
    try:
        return os.path.getmtime(artifact) + tolerance >= os.path.getmtime(reference)
    except OSError:
        return False


def _percent(depth: Optional[int], capacity: Optional[int]) -> Optional[float]:
    if depth is None or not capacity:
        return None
    return round(100.0 * depth / capacity, 1)


def _status(depth: Optional[int], capacity: Optional[int]) -> str:
    if depth is None:
        return "unknown"
    percent = _percent(depth, capacity)
    if percent is None:
        return "ok"
    if percent > 100.0:
        return "over"
    if percent >= HIGH_USAGE:
        return "tight"
    return "ok"


def _dedup(items: list) -> list:
    seen = set()
    out = []
    for item in items:
        if item in seen:
            continue
        seen.add(item)
        out.append(item)
    return out


# ---------------------------------------------------------------- AC6：omni.htm


@dataclass
class ArmFunction:
    name: str
    own: Optional[int] = None
    depth: Optional[int] = None
    chain: list = field(default_factory=list)
    calls: list = field(default_factory=list)
    called_by: list = field(default_factory=list)
    address_ref: bool = False
    section: str = ""
    unknown: bool = False


@dataclass
class ArmCallgraph:
    functions: dict = field(default_factory=dict)
    max_usage: Optional[int] = None
    max_chain: list = field(default_factory=list)
    function_pointers: list = field(default_factory=list)
    vector_entries: list = field(default_factory=list)
    unknown: list = field(default_factory=list)


_TAG_RE = re.compile(r"<[^>]+>")
_ARM_BLOCK_RE = re.compile(
    r'<P><STRONG><a name="\[[0-9a-fA-F]+\]"></a>(.*?)</STRONG>\s*'
    r'(?:\((.*?)\))?(.*?)(?=<P><STRONG>|\Z)',
    re.S | re.I,
)
_ARM_SIZE_RE = re.compile(r"Stack size\s+(\d+|unknown)\s+bytes", re.I)
_ARM_DEPTH_RE = re.compile(r"Max Depth\s*=\s*(\d+)", re.I)
_ARM_CHAIN_RE = re.compile(r"Call Chain\s*=\s*([^<]+)", re.I)
_ARM_LINK_RE = re.compile(
    r"<LI>.*?</a>(?:&nbsp;|\s)*([^<\n]+)", re.S | re.I
)


def _text(fragment: str) -> str:
    return html.unescape(_TAG_RE.sub("", fragment or "")).strip()


def _links(fragment: str) -> list:
    return [_text(match) for match in _ARM_LINK_RE.findall(fragment or "")]


def _chain_parts(text: str) -> list:
    text = html.unescape(text or "").replace("⇒", "→")
    return [part.strip() for part in re.split(r"→|->", text) if part.strip()]


def parse_arm_callgraph(text: str) -> ArmCallgraph:
    """解析 armlink ``--callgraph`` 生成的 HTML。

    只依赖少数关键字段（``Stack size`` / ``Max Depth`` / ``Call Chain`` /
    ``Address Reference Count``），Arm 改排版时不至于整体失效。
    """

    graph = ArmCallgraph()
    max_match = re.search(
        r"Maximum Stack Usage\s*=\s*(\d+)\s*bytes([^<]*)", text or "", re.I
    )
    if max_match:
        graph.max_usage = int(max_match.group(1))
        tail = _text(max_match.group(2))
        if "Unknown" in tail or "Untraceable" in tail:
            graph.unknown.append("armlink: 存在未知/函数指针调用")
    for tail in re.findall(r"Call chain for Maximum Stack Depth:\s*</H3>\s*(.*?)</", text or "", re.I | re.S):
        chain = _chain_parts(_text(tail))
        if chain:
            graph.max_chain = chain

    pointers = re.search(r"<H3>\s*Function Pointers\s*</H3>(.*?)(?=<H3>|\Z)",
                         text or "", re.I | re.S)
    if pointers:
        for match in re.finditer(r"<LI><a[^>]*>([^<]+)</a>\s*([^<\n]*)",
                                 pointers.group(1), re.I):
            name = _text(match.group(1))
            detail = _text(match.group(2))
            if name and name not in graph.function_pointers:
                graph.function_pointers.append(name)
            # 启动文件的 (RESET) 段引用 = 向量表入口；任务入口只会被
            # 应用代码按地址引用（app.o(.text.start_thread) 之类）。
            if name and "(RESET)" in detail:
                graph.vector_entries.append(name)
        graph.vector_entries = _dedup(graph.vector_entries)

    for block in _ARM_BLOCK_RE.findall(text or ""):
        raw_name, meta, body = block
        name = _text(raw_name)
        if not name:
            continue
        meta = meta or ""
        size_match = _ARM_SIZE_RE.search(meta)
        if size_match and size_match.group(1).lower() != "unknown":
            own = int(size_match.group(1))
        else:
            own = None
        depth_match = _ARM_DEPTH_RE.search(body)
        depth = int(depth_match.group(1)) if depth_match else None
        chain_match = _ARM_CHAIN_RE.search(body)
        chain = []
        if chain_match:
            chain = _chain_parts(chain_match.group(1))
        section = ""
        parts = [part.strip() for part in meta.split(",")]
        if len(parts) >= 4:
            section = parts[-1]
        calls_match = re.search(r"\[Calls\]\s*<UL>(.*?)</UL>", body, re.I | re.S)
        called_match = re.search(r"\[Called By\]\s*<UL>(.*?)</UL>", body, re.I | re.S)
        entry = ArmFunction(
            name=name,
            own=own,
            depth=depth,
            chain=chain,
            calls=_links(calls_match.group(1)) if calls_match else [],
            called_by=_links(called_match.group(1)) if called_match else [],
            address_ref=bool(re.search(r"Address Reference Count", body, re.I)),
            section=section,
            unknown=(own is None or "Unknown Stack Size" in body),
        )
        previous = graph.functions.get(name)
        if previous is None:
            graph.functions[name] = entry
        else:
            # 同名局部符号在不同对象里可能出现；合并成一条，取较深的值。
            previous.calls = _dedup(previous.calls + entry.calls)
            previous.called_by = _dedup(previous.called_by + entry.called_by)
            previous.address_ref = previous.address_ref or entry.address_ref
            previous.unknown = previous.unknown or entry.unknown
            if entry.depth is not None and (previous.depth is None or entry.depth > previous.depth):
                previous.depth = entry.depth
                previous.chain = entry.chain
            if entry.own is not None and (previous.own is None or entry.own > previous.own):
                previous.own = entry.own
    return graph


# ---------------------------------------------------------------- GCC：*.ci


@dataclass
class CiNode:
    key: str
    name: str
    size: Optional[int]
    qualifier: str
    source: str = ""


@dataclass
class CiGraph:
    nodes: dict = field(default_factory=dict)
    edges: dict = field(default_factory=dict)

    def add_edge(self, source: str, target: str) -> None:
        self.edges.setdefault(source, [])
        if target not in self.edges[source]:
            self.edges[source].append(target)


_CI_NODE_RE = re.compile(
    r'node:\s*\{\s*title:\s*"((?:\\.|[^"\\])*)"\s*'
    r'label:\s*"((?:\\.|[^"\\])*)"'
)
_CI_EDGE_RE = re.compile(
    r'edge:\s*\{\s*sourcename:\s*"((?:\\.|[^"\\])*)"\s*'
    r'targetname:\s*"((?:\\.|[^"\\])*)"'
)
_CI_SIZE_RE = re.compile(r"(\d+)\s+bytes\s+\((\w+)\)")
_CI_FILE_RE = re.compile(r"^(.*\.(?:c|cc|cpp|cxx|c\+\+)):(.+)$", re.I)


def _vcg_unescape(value: str) -> str:
    return (value.replace('\\"', '"').replace("\\n", "\n")
            .replace("\\t", "\t").replace("\\\\", "\\"))


def ci_symbol_name(key: str) -> str:
    """把 ``app.c:static_fn`` 还原成 ELF 里的符号名。

    GCC 会给 static 函数加 ``源文件:`` 前缀避免重名；C++ 的 mangled 名本身
    不含冒号，所以按最后一个 ``:`` 切分即可。
    """

    match = _CI_FILE_RE.match(key)
    return match.group(2) if match else key


def parse_ci(text: str, source: str = "") -> CiGraph:
    graph = CiGraph()
    for match in _CI_NODE_RE.finditer(text or ""):
        key = _vcg_unescape(match.group(1))
        label = _vcg_unescape(match.group(2))
        size_match = _CI_SIZE_RE.search(label)
        size = int(size_match.group(1)) if size_match else None
        qualifier = size_match.group(2) if size_match else "unknown"
        graph.nodes[key] = CiNode(
            key=key,
            name=ci_symbol_name(key),
            size=size,
            qualifier=qualifier,
            source=source,
        )
    for match in _CI_EDGE_RE.finditer(text or ""):
        graph.add_edge(_vcg_unescape(match.group(1)), _vcg_unescape(match.group(2)))
    return graph


def parse_ci_files(paths: list) -> CiGraph:
    merged = CiGraph()
    for path in paths:
        part = parse_ci(_read_text(path), source=_basename(path))
        for key, node in part.nodes.items():
            previous = merged.nodes.get(key)
            if previous is None or (node.size is not None and
                                    (previous.size is None or node.size > previous.size)):
                merged.nodes[key] = node
        for key, targets in part.edges.items():
            for target in targets:
                merged.add_edge(key, target)
    return merged


# ---------------------------------------------------------------- clang：*.su


@dataclass
class SuFunction:
    name: str
    size: Optional[int]
    qualifier: str
    source: str


_SU_RE = re.compile(
    r"^(?P<file>.*?):(?P<line>\d+):(?:(?P<col>\d+):)?(?P<func>.+?)\t"
    r"(?P<size>\d+)\t(?P<qualifier>\w+)\s*$"
)


def parse_su(text: str, source: str = "") -> list:
    functions = []
    for line in (text or "").splitlines():
        match = _SU_RE.match(line)
        if not match:
            continue
        functions.append(SuFunction(
            name=match.group("func").strip(),
            size=int(match.group("size")),
            qualifier=match.group("qualifier"),
            source=source or _basename(match.group("file")),
        ))
    return functions


# ---------------------------------------------------------------- ELF / 向量表 / 容量


class ElfView:
    """栈分析需要的 ELF 视图：函数符号、地址索引、段内容。"""

    def __init__(self, path: str) -> None:
        self.path = path
        self.elf = read_elf(path, include_zero_size=True)
        self.data = b""
        try:
            with open(path, "rb") as handle:
                self.data = handle.read()
        except OSError:
            self.data = b""
        self.functions: dict = {}
        self.by_addr: dict = {}
        self.sections: dict = {}
        for section in self.elf.sections:
            self.sections[section.name] = section
        for symbol in self.elf.symbols:
            if symbol.section and symbol.kind:
                # Thumb 函数符号的 st_value 可能带 bit0（nm 显示时会清掉），
                # 向量表和字面量里存的是偶地址，索引时统一归一化。
                self.by_addr.setdefault(symbol.value & ~1, []).append(symbol)
            # 只把代码段里的函数当函数；.ramfunc（可写可执行）也要算进来。
            if symbol.symbol_type == "func":
                self.functions.setdefault(symbol.name, []).append(symbol)

    def section_bytes(self, name: str) -> bytes:
        section = self.sections.get(name)
        if section is None or not section.size or section.offset <= 0:
            return b""
        return self.data[section.offset:section.offset + section.size]

    def vector_addresses(self) -> set:
        """向量表里出现的所有入口地址（已归一化 Thumb 位）。"""

        section = self.sections.get(".vectors") or self.sections.get(".isr_vector")
        if section is None:
            return set()
        data = self.section_bytes(section.name)
        addresses = set()
        for offset in range(0, len(data) - 3, 4):
            word = struct.unpack_from("<I", data, offset)[0]
            if word & 1 and self.by_addr.get(word & ~1):
                addresses.add(word & ~1)
        return addresses

    def vector_roots(self) -> list:
        """从 ``.vectors`` / ``.isr_vector`` 取中断入口（按地址去重）。"""

        section = self.sections.get(".vectors") or self.sections.get(".isr_vector")
        if section is None:
            return []
        data = self.section_bytes(section.name)
        roots = []
        seen = set()
        for offset in range(0, len(data) - 3, 4):
            word = struct.unpack_from("<I", data, offset)[0]
            if not (word & 1):
                continue
            address = word & ~1
            if address in seen:
                continue
            names = [s.name for s in self.by_addr.get(address, [])]
            if not names:
                continue
            seen.add(address)
            # 弱别名都指向 Default_Handler 时，不要把任意一个 IRQ 名字当成
            # “真正的实现”；只在有独立实现时用具体名字。
            if "Default_Handler" in names:
                root_name = "Default_Handler"
            else:
                root_name = sorted(names)[0]
            roots.append((root_name, "isr"))
        return roots

    def address_taken(self) -> set:
        """扫代码/只读数据里的 Thumb 函数地址字面量。

        这是 GCC 侧识别 RTOS 任务入口/回调的兜底：``xTaskCreate(task, ...)``
        会把 ``task`` 的地址放进字面量池。会有误报（跳转表等），所以调用方
        只把它当“候选根”，不直接当成确定的任务。
        """

        taken = set()
        for name in (".text", ".data", ".rodata", ".vectors", ".ramfunc"):
            data = self.section_bytes(name)
            for offset in range(0, len(data) - 3, 4):
                word = struct.unpack_from("<I", data, offset)[0]
                if not (word & 1):
                    continue
                for symbol in self.by_addr.get(word & ~1, []):
                    if symbol.name in self.functions:
                        taken.add(symbol.name)
        return taken


_CAPACITY_PATTERNS = (
    re.compile(r"^\s*STACK\s+0x[0-9a-fA-F]+\s+Section\s+(\d+)", re.M),
    re.compile(r"^\s*\.stack\s+0x[0-9a-fA-F]+\s+(0x[0-9a-fA-F]+)", re.M),
    re.compile(r"_Min_Stack_Size\s*=\s*(0x[0-9a-fA-F]+|\d+)", re.I),
    re.compile(r"__STACK_SIZE\s*[:=]\s*(0x[0-9a-fA-F]+|\d+)", re.I),
    re.compile(r"Stack_Size\s+EQU\s+(0x[0-9a-fA-F]+|\d+)", re.I),
    re.compile(r"_stack_size\s*[:=]\s*(0x[0-9a-fA-F]+|\d+)", re.I),
)


def parse_capacity(map_text: str, regions=(), override: Optional[int] = None) -> tuple:
    """返回 (主栈容量, 来源)；找不到时 (None, "")。"""

    if override:
        return int(override), "命令行 --stack-size"
    for region in regions or ():
        name = getattr(region, "name", "")
        if "STACK" in str(name).upper():
            capacity = getattr(region, "capacity", 0) or 0
            if capacity > 0:
                return int(capacity), f"内存区域 {name}"
    for pattern in _CAPACITY_PATTERNS:
        match = pattern.search(map_text or "")
        if match:
            value = _int_value(match.group(1))
            if value and value > 0:
                return value, "链接 map"
    return None, ""


# ---------------------------------------------------------------- 调用图计算


def _ci_paths_from_commands(build_dir: str, flag: str, suffix: str) -> tuple:
    """从 compile_commands.json 找分析产物；返回 (路径列表, 是否 LTO)。

    不能直接 glob：关掉分析开关后旧的 ``.ci`` / ``.su`` 还在，拿旧文件算出来
    的结果会静默失真。这里只认「当前编译命令里确实带分析选项」的那些产物。
    """

    path = os.path.join(build_dir, "compile_commands.json")
    entries = []
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            entries = json.load(handle)
    except (OSError, ValueError):
        entries = []
    if not isinstance(entries, list):
        entries = []

    found = []
    lto = False
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        args = entry.get("arguments")
        if isinstance(args, list):
            command = " ".join(str(part) for part in args)
        else:
            command = str(entry.get("command") or "")
        if "-flto" in command:
            lto = True
        if flag not in command:
            continue
        obj = _output_path(entry)
        if not obj:
            continue
        candidate = os.path.splitext(obj)[0] + suffix
        if os.path.isfile(candidate) and _is_fresh(candidate, obj):
            found.append(candidate)
    return _dedup(found), lto


def _output_path(entry: dict) -> Optional[str]:
    args = entry.get("arguments")
    obj = None
    if isinstance(args, list):
        for index, part in enumerate(args):
            if part == "-o" and index + 1 < len(args):
                obj = str(args[index + 1])
                break
    else:
        match = re.search(r'(?:^|\s)-o\s+("([^"]+)"|\'([^\']+)\'|(\S+))', str(entry.get("command") or ""))
        if match:
            obj = next((group for group in match.groups()[1:] if group), None)
    if not obj:
        return None
    directory = str(entry.get("directory") or "")
    if not os.path.isabs(obj):
        obj = os.path.join(directory, obj)
    return os.path.normpath(obj)


def _fallback_suffix_paths(build_dir: str, suffix: str) -> list:
    return _dedup(glob.glob(os.path.join(build_dir, "**", "*" + suffix), recursive=True))


def _recursive_nodes(adj: dict) -> set:
    """Kosaraju 找非平凡强连通分量（含自环）里的节点。"""

    nodes = set(adj)
    for targets in adj.values():
        nodes.update(targets)
    reverse = {node: [] for node in nodes}
    for node, targets in adj.items():
        reverse.setdefault(node, [])
        for target in targets:
            reverse.setdefault(target, []).append(node)

    visited = set()
    order: list = []
    for start in sorted(nodes):
        if start in visited:
            continue
        stack = [(start, 0)]
        visited.add(start)
        while stack:
            node, index = stack[-1]
            children = adj.get(node, [])
            if index < len(children):
                child = children[index]
                stack[-1] = (node, index + 1)
                if child not in visited:
                    visited.add(child)
                    stack.append((child, 0))
            else:
                order.append(node)
                stack.pop()

    assigned = set()
    recursive = set()
    for start in reversed(order):
        if start in assigned:
            continue
        group = []
        stack = [start]
        assigned.add(start)
        while stack:
            node = stack.pop()
            group.append(node)
            for child in reverse.get(node, []):
                if child not in assigned:
                    assigned.add(child)
                    stack.append(child)
        if len(group) > 1 or start in adj.get(start, []):
            recursive.update(group)
    return recursive


def _longest_depths(nodes: dict, adj: dict, recursive: set) -> dict:
    """返回 ``name -> (depth, chain, unknown)``，有环/缺口时 unknown=True。"""

    memo: dict = {}

    def visit(name: str) -> tuple:
        if name in memo:
            return memo[name]
        node = nodes.get(name)
        own = node.size if node is not None and node.size is not None else 0
        unknown = node is None or node.size is None or node.qualifier == "dynamic"
        best_depth = own
        best_chain = [name]
        for child in sorted(adj.get(name, [])):
            if child in recursive:
                unknown = True
                continue
            child_depth, child_chain, child_unknown = visit(child)
            unknown = unknown or child_unknown
            if own + child_depth > best_depth:
                best_depth = own + child_depth
                best_chain = [name] + child_chain
        memo[name] = (best_depth, best_chain, unknown)
        return memo[name]

    for name in nodes:
        visit(name)
    return memo


def _reachable(adj: dict, roots) -> set:
    seen = set()
    stack = [root for root in roots if root]
    while stack:
        node = stack.pop()
        if node in seen:
            continue
        seen.add(node)
        stack.extend(adj.get(node, []))
    return seen


# ---------------------------------------------------------------- 报告数据结构


@dataclass
class StackRoot:
    name: str
    kind: str
    depth: Optional[int]
    chain: list = field(default_factory=list)
    capacity: Optional[int] = None
    status: str = "unknown"

    @property
    def percent(self) -> Optional[float]:
        return _percent(self.depth, self.capacity)

    def as_dict(self) -> dict:
        return {
            "name": self.name,
            "kind": self.kind,
            "depth": self.depth,
            "capacity": self.capacity,
            "percent": _percent(self.depth, self.capacity),
            "status": self.status,
            "chain": list(self.chain),
        }


@dataclass
class StackFunction:
    name: str
    own: Optional[int]
    depth: Optional[int] = None
    section: str = ""

    def as_dict(self) -> dict:
        return {
            "name": self.name,
            "own": self.own,
            "depth": self.depth,
            "section": self.section,
        }


@dataclass
class StackReport:
    compiler: str
    method: str
    confidence: str
    elf: str = ""
    capacity: Optional[int] = None
    capacity_source: str = ""
    main: Optional[StackRoot] = None
    roots: list = field(default_factory=list)
    functions: list = field(default_factory=list)
    unknown: list = field(default_factory=list)
    notes: list = field(default_factory=list)

    def as_dict(self) -> dict:
        return {
            "compiler": self.compiler,
            "method": self.method,
            "confidence": self.confidence,
            "elf": self.elf,
            "capacity": self.capacity,
            "capacity_source": self.capacity_source,
            "main": self.main.as_dict() if self.main else None,
            "roots": [root.as_dict() for root in self.roots],
            "functions": [func.as_dict() for func in self.functions],
            "unknown": list(self.unknown),
            "notes": list(self.notes),
        }


def _root(name: str, kind: str, depth: Optional[int], chain, capacity: Optional[int],
          task_sizes: Optional[dict] = None) -> StackRoot:
    if task_sizes and name in task_sizes:
        capacity = task_sizes[name]
    return StackRoot(
        name=name,
        kind=kind,
        depth=depth,
        chain=list(chain or []),
        capacity=capacity,
        status=_status(depth, capacity),
    )


def _task_kind(name: str, task_sizes: Optional[dict]) -> str:
    if task_sizes and name in task_sizes:
        return "task"
    if re.search(r"(?:thread|task)$", name, re.I):
        return "task"
    return "callback"


def _is_task_name(name: str, task_sizes: Optional[dict]) -> bool:
    return bool(task_sizes and name in task_sizes) or bool(
        re.search(r"(?:thread|task)$", name, re.I))


# ---------------------------------------------------------------- AC6


def _analyze_arm(build_dir: str, elf_path: str, map_path: str, regions, capacity,
                 explicit_roots, task_sizes, top: int) -> StackReport:
    html_path = os.path.join(build_dir, "omni.htm")
    text = _read_text(html_path)
    if not text:
        raise ProjectError(
            "没有找到 AC6 的 omni.htm；请用 -t stack-report 让 omni build 注入 "
            "armlink --callgraph 后重新构建；若开关已开启，请用 --clean 重建", code=1)
    if elf_path and os.path.isfile(elf_path) and not _is_fresh(html_path, elf_path):
        raise ProjectError(
            "omni.htm 早于 omni.axf，可能是旧的分析产物；请用 --clean 重建后再分析",
            code=1)
    graph = parse_arm_callgraph(text)
    main_capacity, capacity_source = parse_capacity(
        _read_text(map_path), regions, override=capacity)

    roots: list = []
    main_entry = graph.functions.get("main")
    main_root = _root(
        "main", "main",
        main_entry.depth if main_entry else None,
        main_entry.chain if main_entry else ["main"],
        main_capacity,
    ) if main_entry or main_capacity else None

    used = {"main"}
    isr_roots: list = []
    isr_unknown = 0
    for name in graph.vector_entries:
        if name in used:
            continue
        used.add(name)
        entry = graph.functions.get(name)
        if entry is None or entry.depth is None:
            isr_unknown += 1
            continue
        isr_roots.append(_root(
            name, "isr", entry.depth, entry.chain, main_capacity, task_sizes))
    isr_roots.sort(key=lambda item: (-(item.depth or 0), item.name))
    roots.extend(isr_roots[:12])

    candidates = [
        entry for name, entry in graph.functions.items()
        if name not in used and entry.address_ref and not entry.called_by
        and entry.depth is not None and _is_task_name(name, task_sizes)
    ]
    candidates.sort(key=lambda item: (-(item.depth if item.depth is not None else -1), item.name))
    for entry in candidates[:20]:
        used.add(entry.name)
        roots.append(_root(
            entry.name, _task_kind(entry.name, task_sizes),
            entry.depth, entry.chain,
            task_sizes.get(entry.name) if task_sizes else None,
            task_sizes,
        ))

    for name in explicit_roots or []:
        if name in used:
            continue
        used.add(name)
        entry = graph.functions.get(name)
        roots.append(_root(
            name, _task_kind(name, task_sizes),
            entry.depth if entry else None,
            entry.chain if entry else [name],
            task_sizes.get(name) if task_sizes else None,
            task_sizes,
        ))

    functions = [
        StackFunction(entry.name, entry.own, entry.depth, entry.section)
        for entry in graph.functions.values() if entry.own is not None or entry.depth is not None
    ]
    functions.sort(key=lambda item: (-(item.depth if item.depth is not None else -1),
                                     -(item.own or 0), item.name))

    unknown = [item if isinstance(item, dict) else {"kind": "armlink", "detail": item}
               for item in graph.unknown]
    unresolved = [entry.name for entry in graph.functions.values() if entry.unknown]
    if unresolved:
        unknown.append({
            "kind": "armlink-unknown",
            "detail": f"{len(unresolved)} 个函数栈大小未知（汇编/无法分析）",
        })
    if isr_unknown:
        unknown.append({
            "kind": "isr",
            "detail": f"{isr_unknown} 个向量入口没有栈信息（弱别名/汇编）",
        })

    notes = [
        "AC6 数据来自 armlink --callgraph，属于静态上界；未含异常帧和中断嵌套。",
        "自动任务根按 *Thread / *Task 命名识别；其他回调用 --stack-root 指定。",
    ]
    if not capacity_source:
        notes.append("未找到主栈容量；可用 --stack-size 指定。")
    return StackReport(
        compiler="ac6",
        method="armlink-callgraph",
        confidence="upper",
        elf=_basename(elf_path) if elf_path else "omni.axf",
        capacity=main_capacity if main_capacity is not None else capacity,
        capacity_source=capacity_source,
        main=main_root,
        roots=roots,
        functions=functions[:top],
        unknown=unknown,
        notes=notes,
    )


# ---------------------------------------------------------------- GCC


def _analyze_gcc(build_dir: str, elf_path: str, map_path: str, regions, capacity,
                 explicit_roots, task_sizes, top: int) -> StackReport:
    if not elf_path or not os.path.isfile(elf_path):
        raise ProjectError("GCC 栈分析需要 omni.elf，但构建产物里没有", code=1)
    view = ElfView(elf_path)
    paths, lto = _ci_paths_from_commands(build_dir, "-fcallgraph-info", ".ci")
    if not paths and not os.path.isfile(os.path.join(build_dir, "compile_commands.json")):
        paths = _fallback_suffix_paths(build_dir, ".ci")
    if not paths:
        commands_path = os.path.join(build_dir, "compile_commands.json")
        commands_text = _read_text(commands_path)
        hint = ("compile_commands 里已带 -fcallgraph-info，但 .ci 缺失或过期"
                if "-fcallgraph-info" in commands_text
                else "编译命令里没有 -fcallgraph-info（分析开关未生效）")
        raise ProjectError(f"{hint}；请用 --clean 重建后再分析", code=1)

    graph = parse_ci_files(paths)
    live = set(view.functions)
    nodes: dict = {}
    for node in graph.nodes.values():
        if node.name not in live:
            continue
        previous = nodes.get(node.name)
        if previous is None or (node.size is not None and
                                (previous.size is None or node.size > previous.size)):
            nodes[node.name] = node

    adj: dict = {}
    indirect: set = set()
    for key, targets in graph.edges.items():
        node = graph.nodes.get(key)
        source = node.name if node else ci_symbol_name(key)
        if source not in nodes:
            continue
        for target_key in targets:
            if target_key == "__indirect_call" or "indirect" in target_key.lower():
                indirect.add(source)
                continue
            target_node = graph.nodes.get(target_key)
            target = target_node.name if target_node else ci_symbol_name(target_key)
            if target in live:
                adj.setdefault(source, [])
                if target not in adj[source]:
                    adj[source].append(target)

    recursive = _recursive_nodes(adj)
    depths = _longest_depths(nodes, adj, recursive)

    def root_of(name: str, kind: str, root_capacity: Optional[int]) -> StackRoot:
        if name not in nodes:
            return _root(name, kind, None, [name], root_capacity, task_sizes)
        depth, chain, _unknown = depths.get(name, (None, [name], True))
        return _root(name, kind, depth, chain, root_capacity, task_sizes)

    main_capacity, capacity_source = parse_capacity(
        _read_text(map_path), regions, override=capacity)

    main_root = root_of("main", "main", main_capacity) if "main" in live else None
    roots: list = []
    used = {"main"}
    isr_addrs = view.vector_addresses()
    isr_roots: list = []
    isr_unknown = 0
    for name, _kind in view.vector_roots():
        if name in used:
            continue
        used.add(name)
        if name not in nodes:
            isr_unknown += 1
            continue
        root = root_of(name, "isr", main_capacity)
        if root.depth is None:
            isr_unknown += 1
            continue
        isr_roots.append(root)
    isr_roots.sort(key=lambda item: (-(item.depth or 0), item.name))
    roots.extend(isr_roots[:12])

    reachable = _reachable(adj, ["main", *[root.name for root in isr_roots]])
    candidates = []
    for name in view.address_taken():
        if name in reachable or name in used:
            continue
        if not _is_task_name(name, task_sizes):
            continue
        symbols = view.functions.get(name, [])
        if any((symbol.value & ~1) in isr_addrs for symbol in symbols):
            continue
        candidates.append(name)
    for name in sorted(candidates, key=lambda item: (
            -(depths.get(item, (0, [], True))[0] or 0), item))[:20]:
        used.add(name)
        roots.append(root_of(name, _task_kind(name, task_sizes),
                             task_sizes.get(name) if task_sizes else None))

    for name in explicit_roots or []:
        if name in used:
            continue
        used.add(name)
        roots.append(root_of(name, _task_kind(name, task_sizes),
                             task_sizes.get(name) if task_sizes else None))

    functions = []
    for name, node in nodes.items():
        depth, _chain, _unknown = depths.get(name, (node.size, [name], True))
        functions.append(StackFunction(name, node.size, depth,
                                       node.source or ""))
    functions.sort(key=lambda item: (-(item.depth if item.depth is not None else -1),
                                     -(item.own or 0), item.name))

    unknown = []
    if isr_unknown:
        unknown.append({
            "kind": "isr",
            "detail": f"{isr_unknown} 个向量入口没有 .ci（弱别名/汇编）",
        })
    if indirect:
        unknown.append({
            "kind": "function-pointer",
            "detail": f"{len(indirect)} 个函数有间接调用，目标未知",
        })
    if recursive:
        unknown.append({
            "kind": "recursive",
            "detail": f"{len(recursive)} 个函数处于递归环，深度无界",
        })
    missing_nodes = sum(1 for name in live if name not in nodes)
    if missing_nodes:
        unknown.append({
            "kind": "no-callgraph",
            "detail": f"{missing_nodes} 个已链接函数没有 .ci（汇编/预编译库）",
        })
    dynamic = sum(1 for node in nodes.values() if node.qualifier == "dynamic")
    if dynamic:
        unknown.append({
            "kind": "dynamic",
            "detail": f"{dynamic} 个函数含 alloca/VLA，栈大小动态",
        })
    if lto:
        unknown.append({
            "kind": "lto",
            "detail": "检测到 -flto，逐文件调用图可能不完整",
        })

    notes = [
        "GCC 数据来自 -fcallgraph-info=su，深度是静态下界：函数指针、汇编、"
        "预编译库未计入。",
        "自动任务根按 *Thread / *Task 命名识别；其他回调用 --stack-root 指定。",
    ]
    if not capacity_source:
        notes.append("未找到主栈容量；可用 --stack-size 指定。")
    return StackReport(
        compiler="gcc",
        method="gcc-callgraph",
        confidence="lower",
        elf=_basename(elf_path),
        capacity=main_capacity,
        capacity_source=capacity_source,
        main=main_root,
        roots=roots,
        functions=functions[:top],
        unknown=unknown,
        notes=notes,
    )


# ---------------------------------------------------------------- clang


def _analyze_clang(build_dir: str, elf_path: str, map_path: str, regions, capacity,
                   explicit_roots, task_sizes, top: int) -> StackReport:
    paths, _lto = _ci_paths_from_commands(build_dir, "-fstack-usage", ".su")
    if not paths and not os.path.isfile(os.path.join(build_dir, "compile_commands.json")):
        paths = _fallback_suffix_paths(build_dir, ".su")
    if not paths:
        commands_path = os.path.join(build_dir, "compile_commands.json")
        commands_text = _read_text(commands_path)
        hint = ("compile_commands 里已带 -fstack-usage，但 .su 缺失或过期"
                if "-fstack-usage" in commands_text
                else "编译命令里没有 -fstack-usage（分析开关未生效）")
        raise ProjectError(f"{hint}；请用 --clean 重建后再分析", code=1)

    functions_by_name: dict = {}
    for path in paths:
        for entry in parse_su(_read_text(path), source=_basename(path)):
            previous = functions_by_name.get(entry.name)
            if previous is None or entry.size > previous.size:
                functions_by_name[entry.name] = entry

    live = set()
    if elf_path and os.path.isfile(elf_path):
        live = set(ElfView(elf_path).functions)
    if live:
        functions_by_name = {
            name: entry for name, entry in functions_by_name.items() if name in live
        }

    main_capacity, capacity_source = parse_capacity(
        _read_text(map_path), regions, override=capacity)
    main_entry = functions_by_name.get("main")
    main_root = _root(
        "main", "main", None, ["main"], main_capacity, task_sizes
    ) if main_entry else None
    functions = [
        StackFunction(entry.name, entry.size, None, entry.source)
        for entry in functions_by_name.values()
    ]
    functions.sort(key=lambda item: (-(item.own or 0), item.name))
    return StackReport(
        compiler="clang",
        method="stack-usage",
        confidence="partial",
        elf=_basename(elf_path) if elf_path else "omni.elf",
        capacity=main_capacity,
        capacity_source=capacity_source,
        main=main_root,
        roots=[],
        functions=functions[:top],
        unknown=[{
            "kind": "no-callgraph",
            "detail": "clang 只有 -fstack-usage，没有调用图；只能看函数帧",
        }],
        notes=[
            "clang 的栈分析只到函数帧一级，不计算最坏调用链；需要深度请用 AC6 或 GCC。",
        ] + ([ "clang 模式没有调用图，--stack-root / --stack-task 不生效。"]
             if (explicit_roots or task_sizes) else []),
    )


# ---------------------------------------------------------------- 入口与呈现


def analyze(compiler: str, *, build_dir: str, elf_path: str = "", map_path: str = "",
            regions=(), capacity: Optional[int] = None, roots=(),
            task_sizes: Optional[dict] = None, top: int = 20) -> StackReport:
    """按编译器分析构建产物；失败抛 :class:`ProjectError`。"""

    compiler = (compiler or "").lower()
    if compiler == "ac6":
        return _analyze_arm(build_dir, elf_path, map_path, regions, capacity,
                            roots, task_sizes, top)
    if compiler == "gcc":
        return _analyze_gcc(build_dir, elf_path, map_path, regions, capacity,
                            roots, task_sizes, top)
    if compiler == "clang":
        return _analyze_clang(build_dir, elf_path, map_path, regions, capacity,
                              roots, task_sizes, top)
    raise ProjectError(f"栈分析暂不支持编译器 '{compiler}'（支持 ac6 / gcc / clang）", code=2)


def _chain_text(chain, limit: int = 6) -> str:
    chain = [str(item) for item in (chain or [])]
    if not chain:
        return ""
    if len(chain) > limit:
        return " → ".join(chain[:limit] + ["…"])
    return " → ".join(chain)


def _root_line(root: StackRoot) -> str:
    depth = "未知" if root.depth is None else f"{root.depth} B"
    text = f"{depth}"
    if root.capacity:
        percent = _percent(root.depth, root.capacity)
        text += f" / {format_size(root.capacity)}"
        if percent is not None:
            text += f"  {percent:.1f}%"
    if root.status == "over":
        text += "  警告: 超过栈容量"
    elif root.status == "tight":
        text += "  警告: 接近上限"
    return text


def format_report(report: StackReport, top: Optional[int] = None) -> list:
    """把报告排成等宽文本行；调用方决定是否着色/缩进。"""

    lines = [f"栈分析  {report.elf}（{report.compiler}，{report.method}）"]
    if report.capacity:
        source = f"（{report.capacity_source}）" if report.capacity_source else ""
        lines.append(f"  主栈容量  {format_size(report.capacity)} {source}".rstrip())
    if report.main:
        chain = _chain_text(report.main.chain)
        line = f"  主栈  {_root_line(report.main)}"
        if chain:
            line += f"   {chain}"
        lines.append(line)
    for root in report.roots:
        label = {"isr": "中断", "task": "任务", "callback": "回调"}.get(root.kind, "根")
        chain = _chain_text(root.chain)
        line = f"  {label}  {root.name}  {_root_line(root)}"
        if chain and label != "中断":
            line += f"   {chain}"
        lines.append(line)
    selected = report.functions[:top] if top else report.functions
    if selected:
        lines.append("  函数")
        for func in selected:
            own = "?" if func.own is None else f"{func.own} B"
            lines.append(f"    {own:>6}  {func.name}")
    if report.unknown:
        lines.append("  未知")
        for item in report.unknown:
            detail = item.get("detail", item) if isinstance(item, dict) else str(item)
            lines.append(f"    {detail}")
    for note in report.notes:
        lines.append(f"  说明  {note}")
    return lines
