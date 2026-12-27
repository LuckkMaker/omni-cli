"""RTOS View 命令组：检测、任务列表、单任务详情与采样刷新。

复用 `/api/probes/{uid}/zone/rtos`，数据由 link 后端调用 pyOCD RTOS 插件生成。
读取前目标必须已暂停且已加载 ELF。
"""

import json
import sys
import time

from ...core.client import ApiClient, ApiError
from ...core.formatting import render_table
from ...core.options import common_parser
from ...core.runtime import finish, run_command
from ...core.util import parse_int, require_uid

_RTOS_CHOICES = ["auto", "freertos", "rtx5", "threadx", "zephyr", "argon"]

_STATE_LABELS = {
    "running": "运行",
    "ready": "就绪",
    "blocked": "阻塞",
    "suspended": "挂起",
    "terminated": "终止",
    "handler": "中断",
    "unknown": "未知",
}


def add_parser(sub):
    p = sub.add_parser("rtos", help="RTOS 任务视图（检测 / 任务列表 / 任务详情）")
    ps = p.add_subparsers(dest="rtos_sub", metavar="<sub>")

    s = ps.add_parser("status", parents=[common_parser()], help="检测 RTOS 类型与调度器状态")
    _uid(s)
    _rtos_option(s)
    s.set_defaults(func=run_command(_status))

    s = ps.add_parser("list", parents=[common_parser()],
                      help="列出 RTOS 任务（名称/状态/优先级/栈）")
    _uid(s)
    _rtos_option(s)
    s.add_argument("--filter", help="按任务名子串过滤（大小写不敏感）")
    s.add_argument("--sort", choices=["name", "priority", "state"], default="name",
                   help="排序字段（默认 name；priority 按 RTOS 原始数值升序）")
    s.add_argument("--stack", action="store_true",
                   help="附加扫描任务栈剩余字节（FreeRTOS；目标需已暂停）")
    s.set_defaults(func=run_command(_list))

    s = ps.add_parser("show", parents=[common_parser()], help="查看单个 RTOS 任务的详情")
    _uid(s)
    _rtos_option(s)
    s.add_argument("task", nargs="?", help="任务名（精确匹配，与 --id 二选一）")
    s.add_argument("--id", dest="task_id", help="TCB/线程 ID（hex 或十进制，与任务名二选一）")
    s.set_defaults(func=run_command(_show))

    s = ps.add_parser("follow", parents=[common_parser()],
                      help="按间隔刷新 RTOS 任务视图（采样，不是事件 trace）")
    _uid(s)
    _rtos_option(s)
    s.add_argument("--filter", help="按任务名子串过滤（大小写不敏感）")
    s.add_argument("--sort", choices=["name", "priority", "state"], default="name",
                   help="排序字段（默认 name）")
    s.add_argument("--stack", action="store_true",
                   help="附加扫描任务栈剩余字节（FreeRTOS；目标需已暂停）")
    s.add_argument("--interval-ms", type=int, default=500,
                   help="刷新间隔毫秒（默认 500，最小 100）")
    s.add_argument("--count", type=int, default=0,
                   help="采样次数（默认 0=持续到 Ctrl+C）")
    s.set_defaults(func=run_command(_follow))


def _uid(p):
    p.add_argument("--uid", help="探针唯一 ID（默认取第一个探针）")


def _rtos_option(p):
    p.add_argument("--rtos", choices=_RTOS_CHOICES, default="auto",
                   help="RTOS 类型（默认 auto=自动检测）")


def _fetch(c: ApiClient, uid: str, rtos: str, include_stack: bool = False) -> dict:
    params = []
    if rtos != "auto":
        params.append(f"rtos={rtos}")
    if include_stack:
        params.append("stack=1")
    query = f"?{'&'.join(params)}" if params else ""
    try:
        return c.get(f"/api/probes/{uid}/zone/rtos{query}")
    except ApiError as exc:
        if exc.status == 404:
            raise ApiError(
                404,
                "后端版本过低：RTOS 视图需要 link 后端 ≥ 0.5.0",
                exc.kind,
            ) from exc
        raise


def _require_uid(c: ApiClient, args):
    return require_uid(c, args)


def _status(c: ApiClient, args):
    uid = _require_uid(c, args)
    if not uid:
        return 1
    data = _fetch(c, uid, args.rtos)
    if args.json_ or args.quiet:
        finish(args, data, "")
        return 0 if data.get("detected") else 1
    if not data.get("detected"):
        print(f"RTOS: 未检测到（{data.get('reason') or '原因未知'}）")
        return 1
    rtos = data.get("rtos") or {}
    scheduler = _scheduler_text(data.get("scheduler_running"))
    print(f"RTOS: {rtos.get('name') or rtos.get('id') or '-'}   "
          f"目标: {'已暂停' if data.get('halted') else '运行中'}   "
          f"调度器: {scheduler}   任务: {data.get('count', 0)} 个")
    return 0


def _list(c: ApiClient, args):
    uid = _require_uid(c, args)
    if not uid:
        return 1
    data = _fetch(c, uid, args.rtos, include_stack=args.stack)
    tasks = _filter_tasks(data.get("tasks") or [], args.filter)
    _sort_tasks(tasks, args.sort)
    total = len(data.get("tasks") or [])

    payload = dict(data)
    payload["tasks"] = tasks
    payload["count"] = len(tasks)
    payload["total"] = total

    if args.json_ or args.quiet:
        finish(args, payload, "")
        return 0 if data.get("detected") else 1
    if not data.get("detected"):
        print(f"未检测到 RTOS：{data.get('reason') or '原因未知'}")
        return 1
    if args.stack and not data.get("stack_supported"):
        print("提示: 当前 RTOS 暂不支持栈剩余扫描", file=sys.stderr)
    print(_snapshot_text(data, tasks, total, args.stack))
    return 0


def _show(c: ApiClient, args):
    uid = _require_uid(c, args)
    if not uid:
        return 1
    if args.task is None and args.task_id is None:
        print("错误: 请提供任务名或 --id")
        return 2
    if args.task is not None and args.task_id is not None:
        print("错误: 任务名与 --id 只能二选一")
        return 2

    data = _fetch(c, uid, args.rtos, include_stack=True)
    if not data.get("detected"):
        if args.json_ or args.quiet:
            finish(args, data, "")
        else:
            print(f"未检测到 RTOS：{data.get('reason') or '原因未知'}")
        return 1

    task, error, candidates = _find_task(data.get("tasks") or [], args)
    if task is None:
        if args.json_:
            finish(args, {"success": False, "error": error, "candidates": candidates}, "")
        elif not args.quiet:
            print(f"错误: {error}")
            _print_candidates(candidates)
        return 1

    if args.json_ or args.quiet:
        payload = dict(data)
        payload["task"] = task
        finish(args, payload, "")
        return 0

    if not data.get("stack_supported"):
        print("提示: 当前 RTOS 暂不支持栈剩余扫描", file=sys.stderr)
    print(f"任务: {task.get('name') or '<unnamed>'}")
    print(f"  TCB: {_addr(task.get('id'))}")
    print(f"  状态: {_state_text(task)}")
    print(f"  优先级: {_priority_text(task.get('priority'))}")
    print(f"  当前: {'是' if task.get('current') else '否'}")
    print(f"  栈剩余: {_stack_text(task.get('stack'))}")
    print(f"  栈指针: {_addr(task.get('sp'))}")
    print(f"  类型: {task.get('kind') or '-'}")
    if task.get("description"):
        print(f"  描述: {task['description']}")
    return 0


def _follow(c: ApiClient, args):
    """按固定间隔采样同一份任务视图。

    目标仍需保持暂停；这里只刷新快照，不产生事件级 trace。
    TTY 下原地清屏刷新，管道/JSON 下逐段输出（JSON 为 JSONL）。
    """
    uid = _require_uid(c, args)
    if not uid:
        return 1
    interval = max(100, args.interval_ms) / 1000.0
    limit = max(0, args.count)
    tty = sys.stdout.isatty()
    samples = 0
    first = True
    try:
        while True:
            data = _fetch(c, uid, args.rtos, include_stack=args.stack)
            tasks = _filter_tasks(data.get("tasks") or [], args.filter)
            _sort_tasks(tasks, args.sort)
            total = len(data.get("tasks") or [])

            if args.json_:
                if not args.quiet:
                    payload = dict(data)
                    payload["tasks"] = tasks
                    payload["count"] = len(tasks)
                    payload["total"] = total
                    print(json.dumps(payload, ensure_ascii=False, separators=(",", ":")))
            elif not args.quiet:
                text = _snapshot_text(data, tasks, total, args.stack)
                if tty:
                    if not first:
                        sys.stdout.write("\033[2J\033[H")
                    sys.stdout.write(text + "\n")
                else:
                    if not first:
                        print()
                    print(text)
                sys.stdout.flush()

            samples += 1
            first = False
            if limit and samples >= limit:
                break
            time.sleep(interval)
    except KeyboardInterrupt:
        pass
    return 0


def _snapshot_text(data: dict, tasks: list, total: int, include_stack: bool) -> str:
    rtos = data.get("rtos") or {}
    scheduler = _scheduler_text(data.get("scheduler_running"))
    count = f"{len(tasks)}/{total} 个" if len(tasks) != total else f"{len(tasks)} 个"
    lines = [f"RTOS: {rtos.get('name') or rtos.get('id') or '-'}   "
             f"调度器: {scheduler}   任务: {count}"]
    if not tasks:
        if data.get("reason"):
            lines.append(data["reason"])
        return "\n".join(lines)

    headers = ["任务", "状态", "优先级", "当前"]
    if include_stack:
        headers.append("栈剩余")
    headers += ["栈指针", "TCB"]
    rows = []
    for task in tasks:
        row = [
            task.get("name") or "-",
            _state_text(task),
            _priority_text(task.get("priority")),
            "是" if task.get("current") else "否",
        ]
        if include_stack:
            row.append(_stack_text(task.get("stack")))
        row += [_addr(task.get("sp")), _addr(task.get("id"))]
        rows.append(row)
    lines.append(render_table(headers, rows))
    return "\n".join(lines)


def _find_task(tasks: list, args):
    if args.task_id is not None:
        try:
            target_id = parse_int(args.task_id)
        except ValueError:
            return None, f"无效的任务 ID：{args.task_id}", []
        for task in tasks:
            if task.get("id") == target_id:
                return task, None, []
        return None, f"未找到 ID 为 {_addr(target_id)} 的任务", tasks

    wanted = args.task.casefold()
    matches = [task for task in tasks if (task.get("name") or "").casefold() == wanted]
    if len(matches) == 1:
        return matches[0], None, []
    if not matches:
        return None, f"未找到任务 {args.task!r}", tasks
    return None, f"任务名 {args.task!r} 对应多个任务，请用 --id 指定", matches


def _print_candidates(tasks: list) -> None:
    if not tasks:
        return
    print(render_table(
        ["任务", "TCB"],
        [[task.get("name") or "-", _addr(task.get("id"))] for task in tasks],
    ))


def _filter_tasks(tasks: list, pattern: str | None) -> list:
    if not pattern:
        return list(tasks)
    needle = pattern.casefold()
    return [task for task in tasks if needle in (task.get("name") or "").casefold()]


def _sort_tasks(tasks: list, key: str) -> None:
    if key == "priority":
        tasks.sort(key=lambda task: (
            task.get("priority") is None,
            task.get("priority") if isinstance(task.get("priority"), int) else 0,
        ))
    elif key == "state":
        tasks.sort(key=lambda task: (
            task.get("state_kind") or "",
            (task.get("state") or "").casefold(),
        ))
    else:
        tasks.sort(key=lambda task: (task.get("name") or "").casefold())


def _scheduler_text(value) -> str:
    if value is True:
        return "运行中"
    if value is False:
        return "未运行"
    return "未知"


def _state_text(task: dict) -> str:
    kind = task.get("state_kind")
    if kind and kind != "unknown":
        return _STATE_LABELS.get(kind, kind)
    return task.get("state") or "-"


def _stack_text(stack) -> str:
    if not isinstance(stack, dict):
        return "-"
    free = stack.get("free_bytes")
    if not isinstance(free, int):
        return "-"
    prefix = "≥ " if stack.get("truncated") else ""
    return f"{prefix}{free} B"


def _priority_text(value) -> str:
    return str(value) if isinstance(value, int) else "-"


def _addr(value) -> str:
    return f"0x{value:08X}" if isinstance(value, int) else "-"
