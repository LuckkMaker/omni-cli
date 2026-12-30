"""RTOS View CLI 离线回归测试（无需硬件、无需后端）。

覆盖：
1. `rtos list` 表格、过滤、排序、--stack 与 JSON
2. `rtos status` 检测/未检测到
3. `rtos show` 按名称/ID 命中、找不到、同名歧义
4. `rtos follow` 有限采样与 JSONL
5. 顶层分类与参数解析

用法::

    python tests/test_rtos_cli.py
"""

import argparse
import contextlib
import io
import json
import os
import sys
from types import SimpleNamespace

PY_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PY_DIR)

failures: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    status = "PASS" if cond else "FAIL"
    if not cond:
        failures.append(name)
    print(f"  {status}  {name}" + (f"  ({detail})" if detail and not cond else ""))


class StubClient:
    def __init__(self, result):
        self.calls = []
        self._result = result

    def get(self, path):
        self.calls.append(("GET", path))
        return self._result

    def post(self, path, payload=None):
        self.calls.append(("POST", path, payload))
        return self._result


def _args(**kw):
    base = dict(uid="u1", json_=False, quiet=False, rtos="auto", filter=None,
                sort="name", task=None, task_id=None, stack=False,
                interval_ms=500, count=0)
    base.update(kw)
    return SimpleNamespace(**base)


def _stack(free):
    return {"free_bytes": free, "truncated": False, "source": "fill-0xA5"}


def _payload(detected=True):
    tasks = [
        {"id": 0x20000B30, "name": "UART_Command", "state": "Ready",
         "state_kind": "running", "state_id": 2, "priority": 2, "current": True,
         "sp": 0x20001E80, "description": "Ready; Priority 2", "kind": "thread",
         "stack": _stack(1024)},
        {"id": 0x20000A10, "name": "LED", "state": "Blocked",
         "state_kind": "blocked", "state_id": 3, "priority": 5, "current": False,
         "sp": 0x20001F20, "description": "Blocked; Priority 5", "kind": "thread",
         "stack": _stack(256)},
    ]
    if not detected:
        return {
            "success": True, "detected": False, "rtos": None, "halted": True,
            "scheduler_running": None, "stack_supported": False, "count": 0,
            "tasks": [], "reason": "未在 ELF 符号中找到受支持 RTOS 的内核符号",
        }
    return {
        "success": True, "detected": True,
        "rtos": {"id": "freertos", "name": "FreeRTOS"},
        "halted": True, "scheduler_running": True, "stack_supported": True,
        "count": 2, "tasks": tasks,
    }


def _run(fn, args, payload):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = fn(StubClient(payload), args)
    return code, out.getvalue()


def test_list() -> None:
    print("== 1. rtos list ==")
    from omni_cli.commands import rtos

    code, text = _run(rtos._list, _args(), _payload())
    check("退出码 0", code == 0, str(code))
    check("包含 RTOS 行", "RTOS: FreeRTOS" in text, text)
    check("包含表头", "任务" in text and "栈指针" in text, text)
    check("状态显示中文", "运行" in text and "阻塞" in text, text)
    check("默认按名称排序", text.index("LED") < text.index("UART_Command"), text)

    code, text = _run(rtos._list, _args(filter="uart"), _payload())
    check("过滤命中 UART", "UART_Command" in text and "LED" not in text, text)

    code, text = _run(rtos._list, _args(sort="priority"), _payload())
    check("priority 升序", text.index("UART_Command") < text.index("LED"), text)

    client = StubClient(_payload())
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        rtos._list(client, _args(stack=True, filter="led"))
    text = out.getvalue()
    check("--stack 增加列", "栈剩余" in text and "256 B" in text, text)
    check("--stack 请求参数", client.calls[0][1].endswith("?stack=1"), str(client.calls))

    code, text = _run(rtos._list, _args(json_=True), _payload())
    data = json.loads(text)
    check("JSON 可解析", data["count"] == 2, text)
    check("JSON 任务数正确", len(data["tasks"]) == 2, text)
    check("JSON 地址保持整数", isinstance(data["tasks"][0]["id"], int), text)
    uart = next(task for task in data["tasks"] if task["name"] == "UART_Command")
    check("JSON 带 state_kind", uart["state_kind"] == "running", text)
    check("JSON 带栈信息", uart["stack"]["free_bytes"] == 1024, text)

    code, text = _run(rtos._list, _args(json_=True, filter="uart"), _payload())
    data = json.loads(text)
    check("过滤后 count 为命中数", data["count"] == 1, text)
    check("过滤后保留 total", data["total"] == 2, text)


def test_status() -> None:
    print("== 2. rtos status ==")
    from omni_cli.commands import rtos

    code, text = _run(rtos._status, _args(), _payload())
    check("检测成功退出码 0", code == 0, str(code))
    check("显示调度器状态", "调度器: 运行中" in text, text)
    check("显示任务数", "任务: 2 个" in text, text)

    code, text = _run(rtos._status, _args(), _payload(detected=False))
    check("未检测到退出码 1", code == 1, str(code))
    check("未检测到提示", "未检测到" in text, text)


def test_show() -> None:
    print("== 3. rtos show ==")
    from omni_cli.commands import rtos

    code, text = _run(rtos._show, _args(task="led"), _payload())
    check("按名称命中", code == 0 and "任务: LED" in text, text)
    check("显示 TCB", "0x20000A10" in text, text)
    check("显示栈剩余", "栈剩余: 256 B" in text, text)
    check("显示中文状态", "状态: 阻塞" in text, text)

    code, text = _run(rtos._show, _args(task=None, task_id="0x20000B30"), _payload())
    check("按 ID 命中", code == 0 and "UART_Command" in text, text)

    code, text = _run(rtos._show, _args(task="missing"), _payload())
    check("找不到退出码 1", code == 1, str(code))
    check("找不到提示", "未找到任务" in text, text)

    code, text = _run(rtos._show, _args(task="missing", json_=True), _payload())
    data = json.loads(text)
    check("JSON 找不到仍是合法 JSON", code == 1 and data["success"] is False, text)

    payload = _payload()
    payload["tasks"].append(dict(payload["tasks"][0], id=0x20000C00))
    code, text = _run(rtos._show, _args(task="uart_command"), payload)
    check("同名歧义退出码 1", code == 1, str(code))
    check("同名歧义提示", "对应多个任务" in text, text)

    code, text = _run(rtos._show, _args(task=None, task_id=None), _payload())
    check("缺少定位参数退出码 2", code == 2, str(code))


def test_follow() -> None:
    print("== 4. rtos follow ==")
    from omni_cli.commands import rtos

    old_sleep = rtos.time.sleep
    rtos.time.sleep = lambda _: None
    try:
        code, text = _run(rtos._follow, _args(count=2), _payload())
        check("有限次数退出码 0", code == 0, str(code))
        check("输出两次快照", text.count("RTOS: FreeRTOS") == 2, text)

        code, text = _run(rtos._follow, _args(count=1, json_=True), _payload())
        lines = [line for line in text.splitlines() if line.strip()]
        data = json.loads(lines[0])
        check("follow JSON 为单行", len(lines) == 1, text)
        check("follow JSON 带 total", data["total"] == 2, text)
    finally:
        rtos.time.sleep = old_sleep


def test_parser_and_category() -> None:
    print("== 5. 参数与分类 ==")
    from omni_cli import cli
    from omni_cli.commands import rtos

    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="cmd")
    rtos.add_parser(sub)
    args = parser.parse_args(["rtos", "list", "--sort", "priority", "--filter", "LED"])
    check("解析 list 参数", args.rtos_sub == "list" and args.sort == "priority", str(args))
    args = parser.parse_args(["rtos", "list", "--stack"])
    check("解析 list --stack", args.stack is True, str(args))
    args = parser.parse_args(["rtos", "show", "--id", "0x20000B30"])
    check("解析 show --id", args.task_id == "0x20000B30", str(args))
    args = parser.parse_args(["rtos", "follow", "--count", "3", "--interval-ms", "200", "--stack"])
    check("解析 follow 参数",
          args.rtos_sub == "follow" and args.count == 3 and args.interval_ms == 200
          and args.stack is True, str(args))
    try:
        parser.parse_args(["rtos", "list", "--sort", "bogus"])
        check("非法 sort 被拒绝", False)
    except SystemExit:
        check("非法 sort 被拒绝", True)

    categories = dict(cli.COMMAND_CATEGORIES)
    check("rtos 归入 Debug & Flash", "rtos" in categories.get("Debug & Flash", ()),
          str(categories))


def main() -> int:
    test_list()
    test_status()
    test_show()
    test_follow()
    test_parser_and_category()
    print()
    if failures:
        print(f"FAILED: {len(failures)} 项")
        for name in failures:
            print(f"  - {name}")
        return 1
    print("ALL PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
