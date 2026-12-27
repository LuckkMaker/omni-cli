"""RTT 命令：status / start / stop / channels / read / send / send-text /
device run|halt|reset|state。

对标前端 RTT Viewer 面板，提供 SEGGER RTT 会话控制、上行日志读取与目标内核控制。
"""

import argparse
import base64
import os

from ...core.client import ApiClient
from ...core.formatting import render_table
from ...core.options import common_parser
from ...core.runtime import finish, run_command
from ...core.stream import run_cursor_stream
from ...core.util import parse_int, resolve_uid


def add_parser(sub):
    p = sub.add_parser(
        "rtt",
        help="SEGGER RTT（扫描控制块/启停会话/读取上行日志/收发数据/内核控制）",
    )
    ps = p.add_subparsers(dest="rtt_sub", metavar="<sub>")

    s = ps.add_parser("status", parents=[common_parser()], help="查询 RTT 会话状态（含上行缓存统计）")
    s.add_argument("--uid", help="探针唯一 ID（默认取第一个探针）")
    s.set_defaults(func=run_command(_status))

    s = ps.add_parser("start", parents=[common_parser()],
                      help="启动 RTT 会话（多候选先用 rtt scan 选地址）")
    s.add_argument("--uid", help="探针唯一 ID（默认取第一个探针）")
    s.add_argument("--address", type=parse_int, help="控制块搜索起始地址（hex，默认自动检测）")
    s.add_argument("--size", type=parse_int, help="搜索范围大小")
    s.add_argument("--up-channel", type=int, default=0, help="监听的 up channel（默认 0）")
    s.add_argument("--down-channel", type=int, default=0, help="发送的 down channel（默认 0）")
    s.add_argument("--reset", action="store_true",
                   help="启动后复位并运行目标（抓启动日志用，省掉先 rtt start 再 debug reset）")
    # 后端 RTT_START_TIMEOUT=30s：CLI 的 HTTP 超时必须比它长，否则会把后端仍在
    # 正常扫描的启动误判成 "timed out"（随后日志里又出现"已启动"）。
    # set_defaults 优先于 common_parser 的 --timeout=30 默认值，用户显式传入仍生效。
    s.set_defaults(func=run_command(_start), timeout=45)

    s = ps.add_parser(
        "scan", parents=[common_parser()],
        help="扫描目标 RAM 中的 RTT 控制块候选（不启动会话）",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="Examples:\n"
               "  omni rtt scan                         # 全 RAM 扫描\n"
               "  omni rtt scan --address 0x20000000 --size 0x10000\n"
               "  多候选时用 `omni rtt start --address 0x...` 选中当前固件的控制块",
    )
    s.add_argument("--uid", help="探针唯一 ID（默认取第一个探针）")
    s.add_argument("--address", type=parse_int, help="扫描起始地址（默认遍历所有 RAM region）")
    s.add_argument("--size", type=parse_int, help="扫描范围（仅在给定 --address 时生效）")
    # 后端 RTT_SCAN_TIMEOUT=25s，CLI 超时要比它长
    s.set_defaults(func=run_command(_scan), timeout=45)

    s = ps.add_parser("stop", parents=[common_parser()], help="停止 RTT 会话（已缓存的上行数据仍可读取）")
    s.add_argument("--uid", help="探针唯一 ID（默认取第一个探针）")
    s.set_defaults(func=run_command(_stop))

    s = ps.add_parser("channels", parents=[common_parser()], help="列出 RTT 通道")
    s.add_argument("--uid", help="探针唯一 ID（默认取第一个探针）")
    s.set_defaults(func=run_command(_channels))

    s = ps.add_parser(
        "read", parents=[common_parser()],
        help="读取 RTT 上行数据（一次性或 --follow 持续跟踪）",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="Examples:\n"
               "  omni rtt read --uid 852001270         # 读取当前已缓存日志\n"
               "  omni rtt read --follow --out rtt.log  # 持续跟踪并落盘\n"
               "  omni rtt read --json                  # 每行一个 JSON（JSONL，含 seq/text）",
    )
    s.add_argument("--uid", help="探针唯一 ID（默认取第一个探针）")
    s.add_argument("--channel", type=int, help="只看指定 up channel（默认全部通道）")
    s.add_argument("--since", type=int, default=None,
                   help="从指定 seq 开始读取（0=从最旧可用数据；默认续读上次位置）")
    s.add_argument("--max-bytes", type=int, default=65536,
                   help="单次最多读取的字节数（默认 65536）")
    s.add_argument("--follow", action="store_true", help="持续跟踪新数据（Ctrl+C 结束）")
    s.add_argument("--interval", type=float, default=0.2,
                   help="follow 轮询间隔秒数（默认 0.2）")
    s.add_argument("--duration", type=float, default=0.0,
                   help="follow 持续秒数（默认 0=一直跟踪到 Ctrl+C）")
    s.add_argument("--out", metavar="FILE", help="把原始字节追加写入文件（二进制）")
    s.add_argument("--encoding", default=None, metavar="ENC",
                   help="按指定编码解码显示（默认原始字节直写 stdout；"
                        "非法字节用替换符，--json 的 base64 无损）")
    s.add_argument("--hex", action="store_true",
                   help="以十六进制转储显示（偏移 + 十六进制 + ASCII）")
    s.set_defaults(func=run_command(_read))

    s = ps.add_parser("send", parents=[common_parser()], help="向下行通道发送数据（down channel）")
    s.add_argument("--uid", help="探针唯一 ID（默认取第一个探针）")
    s.add_argument("--channel", type=int, help="down channel 索引（默认用启动时选中的）")
    s.add_argument("--base64", metavar="DATA", help="发送 base64 编码的原始字节")
    s.add_argument("--text", metavar="TEXT", help="或直接发送文本（追加换行用 --no-newline 关闭）")
    s.add_argument("--file", metavar="PATH", help="或发送文件的原始字节（二进制）")
    s.add_argument("--no-newline", action="store_true", help="文本发送时不追加换行符")
    s.set_defaults(func=run_command(_send))

    # 中间层 parser 不挂 common_parser：否则 `rtt device --uid X run` 的 --uid
    # 会被子 parser 的同名默认值(None)覆盖，静默丢失。全局选项只挂叶子 parser。
    s = ps.add_parser("device", help="目标内核控制（run/halt/reset/state）")
    sd = s.add_subparsers(dest="rtt_device_sub", metavar="<sub>")
    for name, help_ in [("run", "运行目标内核（resume）"), ("halt", "暂停目标内核"),
                        ("status", "查询内核状态"), ("reset", "复位目标并重初始化 RTT")]:
        ss = sd.add_parser(name, parents=[common_parser()], help=help_)
        ss.add_argument("--uid", help="探针唯一 ID（默认取第一个探针）")
        if name == "reset":
            ss.add_argument("--no-run", action="store_true", help="复位后停留在 HALTED（默认复位并运行）")
        ss.set_defaults(func=run_command(_device))
    s.set_defaults(func=run_command(_device_help))


def _status(c: ApiClient, args):
    uid = resolve_uid(c, args)
    if not uid:
        print("错误: 未发现探针。请确认探针已连接或用 --uid 指定。")
        return 1
    data = c.get(f"/api/probes/{uid}/rtt/status")
    cap = data.get("capture") or {}
    if cap.get("available"):
        capture = (f"缓存 {cap.get('buffered_bytes', 0)} 字节 "
                   f"(seq {cap.get('oldest_seq')}..{cap.get('next_seq')}"
                   f"，丢弃 {cap.get('dropped_bytes', 0)} 字节)")
    else:
        capture = "缓存: 未启动过 RTT"
    finish(args, data,
           f"RTT running={data.get('running')}   target connected={data.get('connected')}\n"
           f"  {capture}")
    return 0


def _start(c: ApiClient, args):
    uid = _require_uid(c, args)
    payload = {
        "address": args.address,
        "size": args.size,
        "up_channel": args.up_channel,
        "down_channel": args.down_channel,
    }
    data = c.post(f"/api/probes/{uid}/rtt/start", payload)
    if getattr(args, "reset", False) and data.get("success"):
        # 先挂 RTT 再复位：否则固件在 RTT 就绪前就把启动日志打完，环形缓冲里只剩尾巴。
        # 必须用 RTT 专用复位接口：它会在后端置 expect_reset，复位后继续复用当前会话；
        # zone 复位会广播 device.reset，按设计会让 RTT 会话失效（刚启动就被停掉）。
        reset = c.post(f"/api/probes/{uid}/rtt/device/reset", {"run": True})
        data["reset"] = reset
    finish(args, data, _render_start(data))
    return 0 if data.get("success") else 1


def _scan(c: ApiClient, args):
    uid = _require_uid(c, args)
    data = c.post(
        f"/api/probes/{uid}/rtt/scan",
        {"address": args.address, "size": args.size},
    )
    if not data.get("success", True):
        finish(args, data, f"RTT 扫描失败: {data.get('error') or '未知错误'}")
        return 1
    candidates = data.get("candidates") or []
    if args.json_:
        finish(args, data, "")
        return 0
    if not candidates:
        finish(
            args,
            data,
            "未发现 RTT 控制块候选：确认固件已初始化 SEGGER RTT（_SEGGER_RTT），"
            "或用 --address/--size 缩小/扩大扫描范围。",
        )
        return 0
    rows = [
        [
            f"0x{int(item.get('address') or 0):08X}",
            item.get("up_channels"),
            item.get("down_channels"),
            "是" if item.get("matches_elf") else "否",
        ]
        for item in candidates
    ]
    text = render_table(["地址", "Up", "Down", "ELF 匹配"], rows)
    if len(candidates) > 1:
        text += "\n提示: 多个候选；用 `omni rtt start --address 0x...` 选择当前固件的控制块。"
    else:
        text += "\n提示: 只有一个候选，可直接 `omni rtt start`（或带 --address 启动）。"
    finish(args, data, text)
    return 0


def _stop(c: ApiClient, args):
    uid = _require_uid(c, args)
    data = c.post(f"/api/probes/{uid}/rtt/stop")
    finish(args, data, f"RTT 已停止 (uid={uid})")
    return 1 if not data.get("success") else 0


def _channels(c: ApiClient, args):
    uid = _require_uid(c, args)
    data = c.get(f"/api/probes/{uid}/rtt/channels")
    if args.json_:
        finish(args, data, "")
        return 0
    if not data.get("success"):
        print(f"错误: {data.get('error')}")
        return 1
    lines = [f"RTT 通道（up_channel={data.get('up_channel')}, down_channel={data.get('down_channel')}）"]
    lines.append("Up channels (target -> host):")
    lines.append(render_table(
        ["#", "名称", "大小"],
        [[ch.get("index"), ch.get("name"), ch.get("size")] for ch in data.get("up_channels", [])],
    ))
    lines.append("Down channels (host -> target):")
    lines.append(render_table(
        ["#", "名称", "大小"],
        [[ch.get("index"), ch.get("name"), ch.get("size")] for ch in data.get("down_channels", [])],
    ))
    print("\n".join(lines))
    return 0


def _read(c: ApiClient, args):
    """读取 RTT 上行缓存：一次性打印/落盘，或 --follow 持续跟踪。

    - 与 GUI 共用后端的同一份环形缓存，不消费服务端游标，多客户端互不影响。
    - 默认原始字节直写 stdout；--encoding 按增量解码器显示（多字节字符跨批
      不切坏）；--json 保留 base64 原始块，CI 可无损断言。
    - 通用循环见 commands/_stream.py（rtt / serial / net 共用）。
    """
    uid = _require_uid(c, args)
    channel = args.channel

    def _fetch(since: int, max_bytes: int) -> dict:
        query = f"since={since}&max_bytes={max_bytes}"
        if channel is not None:
            query += f"&channel={int(channel)}"
        return c.get(f"/api/probes/{uid}/rtt/data?{query}")

    return run_cursor_stream(
        args, _fetch,
        subject="RTT",
        empty_hint="（暂无 RTT 数据：确认固件已初始化 SEGGER RTT 并产生输出，"
                   "或先执行 `omni rtt start`）",
        cursor_key=f"rtt:{uid}:{channel if channel is not None else '*'}",
        service_name="link",
    )


def _send(c: ApiClient, args):
    uid = _require_uid(c, args)
    if args.file:
        path = os.path.abspath(os.path.expanduser(args.file))
        if not os.path.isfile(path):
            print(f"错误: 文件不存在: {path}")
            return 1
        try:
            raw = open(path, "rb").read()
        except OSError as e:
            print(f"错误: 读取失败: {e}")
            return 1
        data = c.post(f"/api/probes/{uid}/rtt/send",
                      {"data": base64.b64encode(raw).decode("ascii"),
                       "channel": args.channel})
        verb = f"已发送 {len(raw)} 字节（{os.path.basename(path)}）"
    elif args.base64:
        data = c.post(f"/api/probes/{uid}/rtt/send",
                      {"data": args.base64.replace(" ", ""), "channel": args.channel})
        verb = f"已发送 {len(base64.b64decode(args.base64.replace(' ', '')))} 字节"
    elif args.text is not None:
        data = c.post(f"/api/probes/{uid}/rtt/send-text",
                      {"text": args.text, "channel": args.channel,
                       "append_newline": not args.no_newline})
        verb = f"已发送文本: {args.text!r}"
    else:
        print("错误: 请提供 --file PATH、--base64 DATA 或 --text TEXT。")
        return 1
    if args.json_:
        finish(args, data, "")
        return 0
    print(verb + ("  (success)" if data.get("success") else "  (failed)"))
    return 0 if data.get("success") else 1


def _device(c: ApiClient, args):
    sub = args.rtt_device_sub
    if sub == "status":
        uid = _require_uid(c, args)
        data = c.get(f"/api/probes/{uid}/rtt/device/state")
        finish(args, data, f"内核状态: {data.get('state')}")
        return 0
    uid = _require_uid(c, args)
    if sub == "reset":
        data = c.post(f"/api/probes/{uid}/rtt/device/reset", {"run": not args.no_run})
    else:
        data = c.post(f"/api/probes/{uid}/rtt/device/{sub}")
    verb = {"run": "已运行", "halt": "已暂停", "reset": "已复位"}.get(sub, sub)
    finish(args, data, f"{verb} (uid={uid})")
    return 0 if data.get("success") else 1


def _device_help(c: ApiClient, args):
    print("用法: omni rtt device <run|halt|status|reset> [--uid ...]")
    return 2


def _render_start(data: dict) -> str:
    if not data.get("success"):
        return f"RTT 启动失败: {data.get('error', '未知错误')}"
    up = data.get("up_channels", [])
    down = data.get("down_channels", [])
    return (f"RTT 启动成功（up={len(up)} 通道, down={len(down)} 通道, "
            f"up_channel={data.get('up_channel')}, down_channel={data.get('down_channel')}）")


def _require_uid(c: ApiClient, args) -> str:
    uid = resolve_uid(c, args)
    if not uid:
        raise SystemExit("未发现探针。请确认探针已连接或用 --uid 指定。")
    return uid