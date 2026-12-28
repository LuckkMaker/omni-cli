"""探针命令：list / connect / disconnect / status / target。"""

import os
import sys
import urllib.parse

from ...core.client import ApiClient, ApiError
from ...core import channels as channel_discovery
from ...core.formatting import render_table
from ...core.options import common_parser
from ...core.runtime import finish, run_command, run_unified_command
from ...core.util import parse_frequency, resolve_pack_paths


# 板名/型号简写 -> pyOCD target 名。只列本仓库实际支持、且名字容易写错的。
_PYOCD_TARGET_ALIASES = {
    "stm32g474re": "stm32g474retx",
    "stm32g431rb": "stm32g431rbtx",
    "stm32g491re": "stm32g491retx",
    "stm32f103cb": "stm32f103cb",
    "stm32f407ig": "stm32f407ig",
}

def add_parser(sub):
    p = sub.add_parser("probe", help="探针管理（列出/连接/断开/状态/目标）")
    ps = p.add_subparsers(dest="probe_sub", metavar="<sub>")

    s = ps.add_parser("list", parents=[common_parser()], help="列出所有已连接探针")
    s.add_argument("--refresh", action="store_true",
                   help="强制重新枚举（默认读 1~2s 监控快照；刚 connect 后以 probe status 为准）")
    s.add_argument("--no-sectors", action="store_true",
                   help="省略 target.sectors 全量表（256 KB Flash 会输出 256 项、几十 KB）")
    s.set_defaults(func=run_unified_command(_list, services=("link", "esp")))

    s = ps.add_parser("connect", parents=[common_parser()], help="连接指定探针（--target 必填）")
    s.add_argument("uid", help="探针唯一 ID（用 `omni probe list` 查看）")
    s.add_argument("-t", "--target", required=True,
                   help="目标芯片型号（必填，如 stm32f407xg；用 `omni target list` 查询）")
    s.add_argument("--interface", default="swd", choices=["swd", "jtag"], help="调试接口")
    s.add_argument("-f", "--frequency", "--speed", dest="speed", type=parse_frequency,
                   help="时钟频率 Hz（5000=5 kHz ~ 50000000=50 MHz；支持 4m、2.5khz 写法）")
    s.add_argument("-M", "--connect", "--connect-mode", dest="connect_mode",
                   choices=["attach", "halt", "pre-reset", "under-reset"],
                   help="连接模式：attach=附加/不复位 / halt=复位并暂停 / pre-reset=连接前复位 / under-reset=复位下连接")
    s.add_argument("--jlink-device", help="J-Link 目标设备名（如 G32F463XC），J-Link 必须设置")
    s.add_argument("--pack", action="append", metavar="PATH",
                   help="临时挂载 CMSIS-Pack（.pack，可重复；仅当前后端进程内有效，不写入设备库）")
    s.add_argument("--force", action="store_true", help="强制按新参数重连（即使已连接）")
    s.set_defaults(func=run_command(_connect))

    s = ps.add_parser("disconnect", parents=[common_parser()],
                      help="断开探针（等待底层关闭并释放 J-Link 等句柄）")
    s.add_argument("uid")
    s.set_defaults(func=run_command(_disconnect))

    s = ps.add_parser("status", parents=[common_parser()], help="查询探针连接状态")
    s.add_argument("uid")
    s.add_argument("--no-sectors", action="store_true",
                   help="省略 target.sectors 全量表（只保留 sector_count 与页/扇区大小）")
    s.set_defaults(func=run_command(_status))

    s = ps.add_parser("target", parents=[common_parser()], help="查询或设置目标芯片型号")
    s.add_argument("uid")
    s.add_argument("--part", metavar="PART_NUMBER", help="设置目标型号")
    s.add_argument("--pack", action="append", metavar="PATH",
                   help="设置目标时临时挂载 CMSIS-Pack（可重复；仅当前后端进程内有效）")
    s.set_defaults(func=run_command(_target))

    s = ps.add_parser("jlink-devices", parents=[common_parser()],
                      help="从 J-Link 设备库检索设备名（配合 --jlink-device）")
    s.add_argument("--search", default="", help="按设备名前缀过滤（不区分大小写）")
    s.add_argument("--flash-kb", type=int, help="按 Flash 容量精确过滤（KB）")
    s.add_argument("--limit", type=int, default=20, help="最多显示条数（默认 20）")
    s.set_defaults(func=run_command(_jlink_devices))


def _strip_sectors(data):
    """把 target.sectors 全量表换成 sector_count（--no-sectors）。"""
    def trim(target):
        if isinstance(target, dict) and "sectors" in target:
            target["sector_count"] = len(target.pop("sectors") or [])

    trim(data.get("target"))
    for probe in data.get("probes") or []:
        trim(probe.get("target"))
    return data


def _list(c: ApiClient, args):
    clients = getattr(args, "_clients", None)
    if clients:
        data, errors = channel_discovery.merged_probes(
            clients, refresh=getattr(args, "refresh", False))
        for service, message in errors:
            print(f"警告: 服务 {service} 通道枚举失败: {message}", file=sys.stderr)
        if getattr(args, "no_sectors", False):
            _strip_sectors(data)
        probes = data.get("probes", [])
        if args.json_:
            finish(args, data, "")
            return 0
        if not probes:
            print("未发现已连接的探针或 ESP 通道")
            return 0
        print(render_table(
            ["UID", "厂商", "产品", "串号", "连接状态"],
            [[p.get("uid", ""), p.get("vendor", ""), p.get("product", ""),
              p.get("serial", ""), p.get("state", "")] for p in probes],
        ))
        return 0
    # 默认读监控快照（避免每次请求都做 USB 枚举）；--refresh 强制实时枚举
    path = "/api/probes?refresh=true" if getattr(args, "refresh", False) else "/api/probes"
    data = c.get(path)
    if getattr(args, "no_sectors", False):
        _strip_sectors(data)
    probes = data.get("probes", [])
    if args.json_:
        finish(args, data, "")
        return 0
    if not probes:
        print("未发现已连接的探针")
        return 0
    print(render_table(
        ["UID", "厂商", "产品", "串号", "连接状态"],
        [[p.get("uid", ""), p.get("vendor", ""), p.get("product", ""),
          p.get("serial", ""), p.get("state", "")] for p in probes],
    ))
    return 0


def _connect(c: ApiClient, args):
    try:
        packs = resolve_pack_paths(getattr(args, "pack", None))
    except ValueError as e:
        print(f"错误: {e}")
        return 1

    payload = {
        "target": args.target,
        "interface": args.interface,
        "speed": args.speed,
        "connect_mode": args.connect_mode,
        "force": args.force,
        "jlink_device": args.jlink_device,
        "pack": packs or None,
    }
    try:
        data = c.post(f"/api/probes/{args.uid}/connect", payload)
    except ApiError as exc:
        message = str(exc)
        if "not recognized" in message.lower():
            print(f"错误: {message}")
            print("提示: `-t` 要的是 pyOCD 的 target 名（通常带封装/容量后缀），"
                  "不是板名或型号简写。")
            alias = _PYOCD_TARGET_ALIASES.get(args.target.lower())
            if alias:
                print(f"  本仓库这块板对应 `-t {alias}`"
                      + (f"（先 `pyocd pack install {alias.upper()}`）"
                         if alias.startswith("stm32g") else ""))
            print("  查本机可用 target: pyocd list --targets | findstr <前缀>")
            print("  装新目标: pyocd pack find <型号> / pyocd pack install <型号>")
            return 1
        if "already open" in message.lower():
            print(f"错误: {message}")
            print("提示: 先查 pylink 的 PID 锁文件，再查占用进程。按顺序排查：")
            print("  0) 最常见：pylink 的锁文件残留（记录着上次的 PID，被 Windows 复用给别的程序）：")
            print("     del \"%TEMP%\\.pylink-usb-<serial>.lck\"    # 新版后端连前会自动清理")
            print("  1) 找占用者（常见是 nrfutil-device / nRF Connect 后台、JLink.exe、Keil、Ozone）：")
            print("     powershell -NoProfile -Command \"Get-Process | ? { $_.Modules.ModuleName -match 'JLink' } | select Id,Name\"")
            print("  2) 结束占用进程后重试；仍报错就拔插 J-Link 的 USB 线（残留会话只能靠断电清除）。")
            print("  3) 若只是本后端句柄失效：omni backend stop link && omni backend start link")
            return 1
        raise
    head = f"已连接 uid={args.uid}"
    if packs:
        head += "\n  临时 Pack: " + ", ".join(os.path.basename(p) for p in packs) + "（仅当前后端进程有效）"
    finish(args, data, _head_block(head, data.get("target")))
    return 0


def _disconnect(c: ApiClient, args):
    # wait=true：等后端真正关闭底层句柄再返回，避免 J-Link 等探针残留在后台
    data = c.post(f"/api/probes/{args.uid}/disconnect?wait=true")
    finish(args, data, f"已断开 uid={args.uid}")
    return 0


def _status(c: ApiClient, args):
    data = c.get(f"/api/probes/{args.uid}/status")
    if getattr(args, "no_sectors", False):
        _strip_sectors(data)
    head = f"uid={data.get('uid')}  state={data.get('state')}"
    finish(args, data, _head_block(head, data.get("target")))
    return 0


def _target(c: ApiClient, args):
    if args.part:
        try:
            packs = resolve_pack_paths(getattr(args, "pack", None))
        except ValueError as e:
            print(f"错误: {e}")
            return 1
        data = c.post(f"/api/probes/{args.uid}/target",
                      {"part_number": args.part, "pack": packs or None})
        head = f"目标已设置为 {args.part}"
        if packs:
            head += "\n  临时 Pack: " + ", ".join(os.path.basename(p) for p in packs) + "（仅当前后端进程有效）"
        finish(args, data, _head_block(head, data.get("target")))
        return 0
    data = c.get(f"/api/probes/{args.uid}/target")
    finish(args, data, _head_block("", data))
    return 0


def _jlink_devices(c: ApiClient, args):
    params = {"search": args.search or "", "limit": args.limit}
    if args.flash_kb is not None:
        params["flash_kb"] = args.flash_kb
    data = c.get("/api/probes/jlink/devices?" + urllib.parse.urlencode(params))
    if args.json_:
        finish(args, data, "")
        return 0
    devices = data.get("devices") or []
    if not devices:
        print("未找到匹配的 J-Link 设备")
        return 0
    print(render_table(
        ["设备名", "Flash", "RAM", "厂商"],
        [[d.get("name", ""), _size(d.get("flash_size")), _size(d.get("ram_size")),
          d.get("manufacturer", "")] for d in devices],
    ))
    return 0


def _size(value):
    if not isinstance(value, int) or value <= 0:
        return "-"
    if value >= 1024 * 1024:
        return f"{value / 1024 / 1024:g} MB"
    return f"{value / 1024:g} KB"


def _head_block(head: str, target) -> str:
    """拼装人类可读文本：标题行 + 目标信息块（每字段一行）。"""
    lines = [head] if head else []
    for tl in _target_lines(target):
        lines.append(_INDENT + tl)
    return "\n".join(lines)


_INDENT = "  "


def _target_lines(target) -> list[str]:
    """返回 TargetInfo 的 key: value 行列表（跳过缺失字段）。"""
    if not target:
        return []
    lines = [
        ("型号", target.get("part_number")),
        ("内核", target.get("core")),
        ("Flash", str(target.get("flash_size")) if target.get("flash_size") is not None else None),
        ("RAM", str(target.get("ram_size")) if target.get("ram_size") is not None else None),
        ("Flash起始", _hex(target.get("flash_start"))),
        ("页大小", _hex(target.get("page_size"))),
        ("扇区大小", _hex(target.get("sector_size"))),
        ("core_id", target.get("core_id")),
        ("device_id", target.get("device_id")),
    ]
    return [f"{k}: {v}" for k, v in lines if v not in (None, "")]


def _hex(v):
    return f"0x{v:x}" if isinstance(v, int) else v
