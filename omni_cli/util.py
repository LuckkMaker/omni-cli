"""Phase 2 共享小工具：整数/频率/Pack 路径解析、确认与探针 uid 解析。"""

import argparse
import os
import sys


def parse_int(value) -> int | None:
    """解析支持 0x/0b/0o 前缀的整数；None 原样返回。"""
    if value is None:
        return None
    s = str(value).strip()
    try:
        if s.lower().startswith("0x"):
            return int(s, 16)
        if s.lower().startswith("0b"):
            return int(s, 2)
        if s.lower().startswith("0o"):
            return int(s, 8)
        return int(s)
    except ValueError:
        raise ValueError(f"不是合法的整数: {value!r}")


def parse_frequency(value) -> int:
    """解析频率为 Hz，兼容 pyOCD 写法：``1000000`` / ``4m`` / ``2.5khz``。"""
    if isinstance(value, int):
        if value <= 0:
            raise argparse.ArgumentTypeError(f"频率必须大于 0: {value!r}")
        return value

    text = str(value).strip().lower()
    if not text:
        raise argparse.ArgumentTypeError("频率不能为空")

    multiplier = 1
    if text.endswith("hz"):
        text = text[:-2]
    if text.endswith("k"):
        multiplier = 1_000
        text = text[:-1]
    elif text.endswith("m"):
        multiplier = 1_000_000
        text = text[:-1]

    try:
        frequency = int(float(text) * multiplier)
    except ValueError:
        raise argparse.ArgumentTypeError(
            f"不是合法的频率: {value!r}（示例：1000000、4m、2.5khz）"
        ) from None
    if frequency <= 0:
        raise argparse.ArgumentTypeError(f"频率必须大于 0: {value!r}")
    return frequency


def resolve_pack_paths(values) -> list[str]:
    """把 ``--pack`` 的路径规范化/校验为绝对路径列表（客户端预校验）。

    与后端 ``pack_manager.validate_pack_paths`` 同规则；失败抛 ValueError，
    由命令处理器转成可读错误，避免把坏路径发到后端。
    """
    if not values:
        return []

    result: list[str] = []
    seen: set[str] = set()
    for raw in values:
        path = os.path.abspath(os.path.expanduser(str(raw).strip()))
        if not os.path.isfile(path):
            raise ValueError(f"Pack 文件不存在: {path}")
        if not path.lower().endswith(".pack"):
            raise ValueError(f"不是 .pack 文件: {path}")
        key = os.path.normcase(path)
        if key in seen:
            continue
        seen.add(key)
        result.append(path)
    return result


def bounded_int(maximum: int, minimum: int = 1, label: str = "数值"):
    """argparse type 工厂：把超范围的值变成明确的用法错误，而不是静默截断。

    实机报告 2026-11-30：`debug mem read --size 1350` 能通过解析，后端只回 1024 字节，
    CLI 也不提示，调用方按 1350 解析就错位了。
    """

    def _convert(text: str) -> int:
        try:
            value = int(text, 0)
        except ValueError:
            raise argparse.ArgumentTypeError(f"{label}必须是整数，收到 {text!r}")
        if not (minimum <= value <= maximum):
            raise argparse.ArgumentTypeError(
                f"{label}必须在 {minimum}-{maximum} 之间，收到 {value}"
            )
        return value

    return _convert


def confirm(prompt: str) -> bool:
    """交互确认；非交互/EOF 视为取消。"""
    try:
        return input(f"{prompt} [y/N] ").strip().lower() in ("y", "yes")
    except (EOFError, KeyboardInterrupt):
        return False


def resolve_uid(c, args) -> str | None:
    """显式 --uid 优先；否则只在「唯一已连接」的探针上自动选择。

    多探针场景不能盲取 probes[0]，也不能在多个已连接探针里按列表顺序挑：
    机器上同时挂着连了 F407 的 J-Link 和连了另一块板的 CMSIS-DAP 时，静默挑第一个
    会让 `flash`/`debug`/`rtt` 全部作用到错的目标上，报错还是误导性的
    「Probe not connected」（实机报告 2026-11-30）。多个探针同时连接时直接拒绝，
    让用户用 --uid 指名。

    注意：后端通信错误（ApiError）必须向上抛，由 cli.main 统一给出「后端无响应 /
    未启动」的提示；吞掉它会变成误导性的「缺少探针 uid」（实机报告 P1-3）。
    """
    if getattr(args, "uid", None):
        return args.uid
    probes = c.get("/api/probes").get("probes", [])
    # ESP USB Serial/JTAG channels share the discovery list but are not pyOCD
    # probes; ARM commands must not auto-select them as a target.
    probes = [p for p in probes if not p.get("is_esp")]
    if not probes:
        return None

    connected = [p for p in probes if p.get("state") == "connected"]
    if len(connected) > 1:
        lines = [
            "有多个探针已连接，请用 --uid 指定要操作的那一个：",
        ]
        for p in connected:
            lines.append(
                f"  --uid {p.get('uid')}  {p.get('vendor', '')} "
                f"{p.get('product', '')}".rstrip()
            )
        if getattr(args, "uid", None) is None:
            lines.append("（`omni probe list` 可查看完整列表；未连接的探针不会参与自动选择）")
        args._uid_reason = "\n".join(lines)
        return None

    if connected:
        return connected[0]["uid"]
    return probes[0]["uid"]


def _err(msg: str) -> None:
    print(f"错误: {msg}", file=sys.stderr)


def require_uid(c, args) -> str | None:
    uid = resolve_uid(c, args)
    if not uid:
        _err(getattr(args, "_uid_reason", None)
             or "缺少探针 uid：请用 --uid 指定，或确保至少有一个探针已连接")
    return uid
