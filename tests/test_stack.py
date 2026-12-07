#!/usr/bin/env python3
"""构建期栈分析的离线测试（不依赖工具链/硬件）。

用法::

    python tests/test_stack.py
"""

from __future__ import annotations

import json
import os
import struct
import sys
import tempfile

PY_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PY_DIR)

for stream in (sys.stdout, sys.stderr):
    try:
        stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    except (AttributeError, OSError, ValueError):
        pass

from omni_cli.builder.memory import MemoryRegion
from omni_cli.builder.stack import (
    StackReport,
    StackRoot,
    _ci_paths_from_commands,
    _longest_depths,
    _recursive_nodes,
    analysis_cmake_args,
    analyze,
    format_report,
    parse_arm_callgraph,
    parse_capacity,
    parse_ci,
    parse_su,
    split_stack_target,
)

failures: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    if not cond:
        failures.append(name)
    print(f"  {'PASS' if cond else 'FAIL'}  {name}" + (f"  ({detail})" if detail and not cond else ""))


# ---------------------------------------------------------------- ELF 构造


def make_elf(path: str, functions, vectors=(), text_extra=b"") -> None:
    """最小 ELF32：.vectors + .text + .data + .symtab。

    ``functions`` 是 ``(name, address, size)``；地址可以带 Thumb bit，用来验证
    ElfView 会归一化到偶数地址。
    """

    text_addr = 0x08000100
    text = bytearray(text_extra or b"")
    if len(text) < 32:
        text.extend(b"\x00" * (32 - len(text)))
    vector = bytearray(struct.pack("<I", 0x20001000))
    for address in vectors:
        vector.extend(struct.pack("<I", (address & ~1) | 1))

    text_off = 52
    vector_off = text_off + len(text)
    data_off = vector_off + len(vector)
    data = b"\x00" * 8
    sym_off = data_off + len(data)
    names = [name for name, _addr, _size in functions]
    strtab = b"\x00" + b"\x00".join(name.encode("utf-8") for name in names) + b"\x00"
    str_off = sym_off + (len(functions) + 1) * 16
    shstr = b"\x00.vectors\x00.text\x00.data\x00.symtab\x00.strtab\x00.shstrtab\x00"
    shstr_off = str_off + len(strtab)
    shoff = shstr_off + len(shstr)

    ehdr = bytearray(52)
    ehdr[0:4] = b"\x7fELF"
    ehdr[4] = 1
    ehdr[5] = 1
    ehdr[6] = 1
    struct.pack_into("<HHIIIIIHHHHHH", ehdr, 16,
                     2, 40, 1, 0, 0, 0, 0, 52, 0, 0, 40, 6, 5)

    name_offsets = {}
    cursor = 1
    for name in names:
        name_offsets[name] = cursor
        cursor += len(name) + 1
    symtab = struct.pack("<IIIBBH", 0, 0, 0, 0, 0, 0)
    for name, address, size in functions:
        # .text 的 section index 是 2
        symtab += struct.pack("<IIIBBH", name_offsets[name], address, size,
                              (1 << 4) | 2, 0, 2)

    def shdr(name_off, kind, flags, addr, offset, size, link=0, info=0,
             align=4, entsize=0):
        return struct.pack("<IIIIIIIIII", name_off, kind, flags, addr, offset,
                           size, link, info, align, entsize)

    sections = b"".join([
        shdr(0, 0, 0, 0, 0, 0),
        shdr(1, 1, 0x2, 0x08000000, vector_off, len(vector), align=4),
        shdr(10, 1, 0x6, text_addr, text_off, len(text), align=4),
        shdr(16, 1, 0x3, 0x20000000, data_off, len(data), align=4),
        shdr(22, 2, 0, 0, sym_off, len(symtab), link=5, info=1, align=4,
             entsize=16),
        shdr(30, 3, 0, 0, str_off, len(strtab), align=1),
        shdr(38, 3, 0, 0, shstr_off, len(shstr), align=1),
    ])
    struct.pack_into("<I", ehdr, 0x20, shoff)
    struct.pack_into("<H", ehdr, 0x30, 7)
    struct.pack_into("<H", ehdr, 0x32, 6)

    with open(path, "wb") as handle:
        handle.write(bytes(ehdr))
        handle.write(bytes(text))
        handle.write(bytes(vector))
        handle.write(data)
        handle.write(symtab)
        handle.write(strtab)
        handle.write(shstr)
        handle.write(sections)


# ---------------------------------------------------------------- 用例


def test_split_target() -> None:
    print("== 1. -t 目标解析 ==")
    check("none", split_stack_target(None) == (False, None))
    check("stack-report", split_stack_target("stack-report") == (True, None))
    check("下划线/大小写", split_stack_target("STACK_REPORT") == (True, None))
    check("逗号组合", split_stack_target("stack-report,rom-report") ==
          (True, "rom-report"))
    check("只留其它报告", split_stack_target("rom-report") == (False, "rom-report"))
    check("拼错不透传", split_stack_target("stack-reportty") ==
          (False, "stack-reportty"))


def test_capacity() -> None:
    print("== 2. 栈容量 ==")
    check("GCC map", parse_capacity("_Min_Stack_Size = 0x400")[:1] == (1024,))
    check("AC6 map", parse_capacity("STACK 0x20001000 Section 1024")[:1] == (1024,))
    check("显式 .stack", parse_capacity(".stack 0x20000000 0x800")[:1] == (2048,))
    check("内存区域", parse_capacity("", [MemoryRegion("ARM_LIB_STACK", 1024, 2048)])[:1]
          == (2048,))
    check("命令行覆盖", parse_capacity("", [], 4096)[:1] == (4096,))
    check("找不到", parse_capacity("", [])[:1] == (None,))


def test_cmake_args() -> None:
    print("== 3. 构建开关 ==")
    with tempfile.TemporaryDirectory(prefix="omni-stack-") as tmp:
        args, needs = analysis_cmake_args("gcc", tmp, fresh=True)
        joined = " ".join(args)
        check("gcc 注入", needs and "-fcallgraph-info=su" in joined
              and "-fstack-usage" in joined, str(args))
        args, needs = analysis_cmake_args("ac6", tmp, fresh=True)
        check("ac6 注入", needs and args == ["-DCMAKE_EXE_LINKER_FLAGS=--callgraph"],
              str(args))
        args, needs = analysis_cmake_args("clang", tmp, fresh=True)
        check("clang 只要求 .su", needs and "-fstack-usage" in " ".join(args)
              and "-fcallgraph-info" not in " ".join(args), str(args))
        with open(os.path.join(tmp, "CMakeCache.txt"), "w", encoding="utf-8") as handle:
            handle.write("CMAKE_C_FLAGS:STRING=-fcallgraph-info=su -fstack-usage\n")
            handle.write("CMAKE_CXX_FLAGS:STRING=-fcallgraph-info=su -fstack-usage\n")
        args, needs = analysis_cmake_args("gcc", tmp)
        check("已开启不重复", args == [] and needs is False, f"{args} {needs}")
        args, needs = analysis_cmake_args("gcc", tmp,
                                          cmake_args=["-DCMAKE_C_FLAGS=-O2"])
        joined = " ".join(args)
        check("保留用户 flags", needs and "-O2" in joined and "-fcallgraph-info=su" in joined,
              str(args))


def test_arm_parser() -> None:
    print("== 4. AC6 omni.htm ==")
    html = """
<P><H3>Maximum Stack Usage = 300 bytes + Unknown(Cycles, Untraceable Function Pointers)</H3>
<H3>Function Pointers</H3><UL>
 <LI><a href="#[1]">SysTick_Handler</a> from it.o(.text) referenced from startup.o(RESET)
 <LI><a href="#[2]">led_thread</a> from app.o(.text) referenced from app.o(.text.start_thread)
</UL>
<P><STRONG><a name="[3]"></a>main</STRONG> (Thumb, 16 bytes, Stack size 16 bytes, main.o(.text.main))
<BR><BR>[Stack]<UL><LI>Max Depth = 300<LI>Call Chain = main &rArr; app_main
</UL>
<BR>[Calls]<UL><LI><a href="#[4]">&gt;&gt;</a>&nbsp;&nbsp;&nbsp;app_main
</UL>
<P><STRONG><a name="[1]"></a>SysTick_Handler</STRONG> (Thumb, 8 bytes, Stack size 8 bytes, it.o(.text))
<BR><BR>[Stack]<UL><LI>Max Depth = 72<LI>Call Chain = SysTick_Handler &rArr; tick
</UL>
<P><STRONG><a name="[2]"></a>led_thread</STRONG> (Thumb, 24 bytes, Stack size 24 bytes, app.o(.text))
<BR><BR>[Stack]<UL><LI>Max Depth = 192<LI>Call Chain = led_thread &rArr; osDelay
</UL>
<BR>[Address Reference Count : 1] app.o(.text.start_thread)
"""
    graph = parse_arm_callgraph(html)
    check("全局最大", graph.max_usage == 300, str(graph.max_usage))
    check("向量入口", graph.vector_entries == ["SysTick_Handler"], str(graph.vector_entries))
    check("函数指针含任务", "led_thread" in graph.function_pointers,
          str(graph.function_pointers))
    check("main 深度", graph.functions["main"].depth == 300)
    check("chain 拆分", graph.functions["main"].chain == ["main", "app_main"],
          str(graph.functions["main"].chain))
    check("unknown 标记", graph.functions["main"].unknown is False)
    check("调用边", graph.functions["main"].calls == ["app_main"],
          str(graph.functions["main"].calls))


def test_arm_analyze() -> None:
    print("== 5. AC6 分析入口 ==")
    html = """
<P><H3>Maximum Stack Usage = 300 bytes + Unknown(Cycles, Untraceable Function Pointers)</H3>
<H3>Function Pointers</H3><UL>
 <LI><a href="#[1]">SysTick_Handler</a> from it.o(.text) referenced from startup.o(RESET)
 <LI><a href="#[2]">led_thread</a> from app.o(.text) referenced from app.o(.text.start_thread)
</UL>
<P><STRONG><a name="[3]"></a>main</STRONG> (Thumb, 16 bytes, Stack size 16 bytes, main.o(.text.main))
<BR><BR>[Stack]<UL><LI>Max Depth = 300<LI>Call Chain = main &rArr; app_main
</UL>
<P><STRONG><a name="[1]"></a>SysTick_Handler</STRONG> (Thumb, 8 bytes, Stack size 8 bytes, it.o(.text))
<BR><BR>[Stack]<UL><LI>Max Depth = 72<LI>Call Chain = SysTick_Handler &rArr; tick
</UL>
<P><STRONG><a name="[2]"></a>led_thread</STRONG> (Thumb, 24 bytes, Stack size 24 bytes, app.o(.text))
<BR><BR>[Stack]<UL><LI>Max Depth = 192<LI>Call Chain = led_thread &rArr; osDelay
</UL>
<BR>[Address Reference Count : 1] app.o(.text.start_thread)
"""
    with tempfile.TemporaryDirectory(prefix="omni-stack-") as tmp:
        with open(os.path.join(tmp, "omni.htm"), "w", encoding="utf-8") as handle:
            handle.write(html)
        map_path = os.path.join(tmp, "omni.axf.map")
        with open(map_path, "w", encoding="utf-8") as handle:
            handle.write("STACK 0x20001000 Section 1024 \\n")
        report = analyze("ac6", build_dir=tmp, map_path=map_path,
                         task_sizes={"led_thread": 256})
        check("容量", report.capacity == 1024, str(report.capacity))
        check("main", report.main and report.main.depth == 300, str(report.main))
        kinds = {(root.name, root.kind) for root in report.roots}
        check("ISR 根", ("SysTick_Handler", "isr") in kinds, str(kinds))
        check("任务根", ("led_thread", "task") in kinds, str(kinds))
        task = next(root for root in report.roots if root.name == "led_thread")
        check("任务容量", task.capacity == 256 and task.status == "ok",
              f"{task.capacity} {task.status}")
        lines = format_report(report)
        check("文本含主栈", any("主栈" in line for line in lines), str(lines))


def test_ci_graph() -> None:
    print("== 6. GCC .ci 图 ==")
    text = """
graph: { title: "app.c"
node: { title: "main" label: "main\\napp.c:1:1\\n8 bytes (static)" }
node: { title: "app.c:helper" label: "helper\\napp.c:2:1\\n40 bytes (static)" }
node: { title: "leaf" label: "leaf\\napp.c:3:1\\n16 bytes (static)" }
node: { title: "__indirect_call" label: "Indirect Call Placeholder" shape : ellipse }
edge: { sourcename: "main" targetname: "app.c:helper" label: "app.c:1:2" }
edge: { sourcename: "app.c:helper" targetname: "leaf" label: "app.c:2:2" }
edge: { sourcename: "app.c:helper" targetname: "__indirect_call" label: "app.c:2:3" }
}
"""
    graph = parse_ci(text, source="app.c")
    check("static 前缀", graph.nodes["app.c:helper"].name == "helper")
    check("大小", graph.nodes["app.c:helper"].size == 40)
    nodes = {node.name: node for node in graph.nodes.values() if node.size is not None}
    adj = {"main": ["helper"], "helper": ["leaf"], "leaf": []}
    depths = _longest_depths(nodes, adj, set())
    check("最长链", depths["main"][0] == 64, str(depths["main"]))
    check("链内容", depths["main"][1] == ["main", "helper", "leaf"], str(depths["main"][1]))
    cyclic = {"main": ["a"], "a": ["a"]}
    recursive = _recursive_nodes(cyclic)
    check("自环识别", "a" in recursive, str(recursive))


def test_su_parser() -> None:
    print("== 7. clang .su ==")
    gcc = "D:/x/app.c:12:5:int ns::f(int)\t32\tstatic\n"
    clang = "app.c:12:_ZN2ns1fEi\t20\tstatic\n"
    entries = parse_su(gcc)
    check("gcc C++ 名", entries and entries[0].name == "int ns::f(int)"
          and entries[0].size == 32, str(entries))
    entries = parse_su(clang)
    check("clang mangled", entries and entries[0].name == "_ZN2ns1fEi"
          and entries[0].size == 20, str(entries))


def test_ci_disabled() -> None:
    print("== 7b. 关闭分析后不读旧 .ci ==")
    with tempfile.TemporaryDirectory(prefix="omni-stack-") as tmp:
        ci = os.path.join(tmp, "app.ci")
        with open(ci, "w", encoding="utf-8") as handle:
            handle.write("node: { title: \"main\" label: \"main\\n1 bytes (static)\" }\n")
        with open(os.path.join(tmp, "compile_commands.json"), "w",
                  encoding="utf-8") as handle:
            json.dump([{"directory": tmp, "command": "cc -o app.o app.c"}], handle)
        paths, _lto = _ci_paths_from_commands(tmp, "-fcallgraph-info", ".ci")
        check("无开关不读旧产物", paths == [], str(paths))


def test_gcc_analyze() -> None:
    print("== 8. GCC 分析入口 ==")
    with tempfile.TemporaryDirectory(prefix="omni-stack-") as tmp:
        build = os.path.join(tmp, "build")
        os.makedirs(build)
        elf_path = os.path.join(build, "omni.elf")
        main_addr, a_addr, b_addr, task_addr, isr_addr = (
            0x08000100, 0x08000110, 0x08000120, 0x08000130, 0x08000140)
        # .text 前 4 字节放 task_thread 的 Thumb 地址字面量（模拟 xTaskCreate）
        extra = struct.pack("<I", task_addr | 1)
        make_elf(elf_path,
                 [("main", main_addr | 1, 8), ("a", a_addr | 1, 40),
                  ("b", b_addr | 1, 16), ("task_thread", task_addr | 1, 8),
                  ("ISR", isr_addr | 1, 8)],
                 vectors=[isr_addr], text_extra=extra)
        obj = os.path.join(build, "app.o")
        ci = os.path.join(build, "app.ci")
        with open(ci, "w", encoding="utf-8") as handle:
            handle.write("""
node: { title: "main" label: "main\\napp.c:1\\n8 bytes (static)" }
node: { title: "a" label: "a\\napp.c:2\\n40 bytes (static)" }
node: { title: "b" label: "b\\napp.c:3\\n16 bytes (static)" }
node: { title: "task_thread" label: "task_thread\\napp.c:4\\n8 bytes (static)" }
node: { title: "ISR" label: "ISR\\napp.c:5\\n8 bytes (static)" }
edge: { sourcename: "main" targetname: "a" label: "x" }
edge: { sourcename: "a" targetname: "b" label: "x" }
edge: { sourcename: "task_thread" targetname: "a" label: "x" }
edge: { sourcename: "ISR" targetname: "b" label: "x" }
""")
        compile_commands = [{
            "directory": build,
            "command": "-fcallgraph-info=su -o " + obj + " app.c",
        }]
        with open(os.path.join(build, "compile_commands.json"), "w",
                  encoding="utf-8") as handle:
            json.dump(compile_commands, handle)
        map_path = os.path.join(build, "omni.elf.map")
        with open(map_path, "w", encoding="utf-8") as handle:
            handle.write("_Min_Stack_Size = 0x400\\n")
        report = analyze("gcc", build_dir=build, elf_path=elf_path,
                         map_path=map_path, top=10,
                         task_sizes={"task_thread": 256})
        check("GCC 容量", report.capacity == 1024, str(report.capacity))
        check("GCC main 深度", report.main and report.main.depth == 64,
              str(report.main))
        kinds = {(root.name, root.kind) for root in report.roots}
        check("GCC ISR 根", ("ISR", "isr") in kinds, str(kinds))
        check("GCC 任务根", ("task_thread", "task") in kinds, str(kinds))
        task = next(root for root in report.roots if root.name == "task_thread")
        check("GCC 任务百分比", task.capacity == 256 and task.percent == 25.0,
              f"{task.capacity} {task.percent}")
        check("GCC confidence", report.confidence == "lower")


def test_format_warning() -> None:
    print("== 9. 文本告警 ==")
    report = StackReport(
        compiler="gcc", method="gcc-callgraph", confidence="lower",
        elf="omni.elf", capacity=512, capacity_source="链接 map",
        main=StackRoot("main", "main", 500, ["main", "a"], 512, "tight"),
        roots=[StackRoot("t_thread", "task", 600, ["t_thread"], 512, "over")],
        functions=[], unknown=[], notes=[],
    )
    lines = "\n".join(format_report(report))
    check("接近上限", "接近上限" in lines, lines)
    check("超限", "超过栈容量" in lines, lines)


def main() -> int:
    test_split_target()
    test_capacity()
    test_cmake_args()
    test_arm_parser()
    test_arm_analyze()
    test_ci_graph()
    test_su_parser()
    test_ci_disabled()
    test_gcc_analyze()
    test_format_warning()
    print()
    if failures:
        print(f"FAILED ({len(failures)}): " + ", ".join(failures))
        return 1
    print("ALL PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
