"""ESP32-S3 USB Serial/JTAG channel discovery and esptool operations."""

from __future__ import annotations

import argparse
import os

from ...core.client import ApiClient
from ...core.formatting import render_table
from ...core.options import common_parser
from ...core.runtime import finish, run_command
from ...core.util import parse_int

ESP_DEFAULT_CHIP = "esp32s3"


def _echo(args, text: str) -> None:
    if not getattr(args, "quiet", False):
        print(text)


def _resolve_file(path: str, *, quiet: bool = False) -> str | None:
    """Make firmware paths absolute before sending them to the esp service."""
    if not path:
        return None
    absolute = os.path.abspath(os.path.expanduser(path))
    if not os.path.isfile(absolute):
        if not quiet:
            print(f"错误: 文件不存在: {absolute}")
        return None
    return absolute


def _parse_int(value, label: str, default: int | None = 0, *, quiet: bool = False) -> int | None:
    if value is None:
        return default
    try:
        parsed = parse_int(value)
    except ValueError as exc:
        if not quiet:
            print(f"错误: {label}: {exc}")
        return None
    if parsed is None:
        return default
    return int(parsed)


def _channel_args(parser, *, positional: bool = False) -> None:
    if positional:
        parser.add_argument(
            "uid_pos", nargs="?", metavar="UID",
            help="ESP 通道 UID（也可用 --uid，省略时自动选择唯一通道）",
        )
    parser.add_argument("--uid", dest="uid_opt", metavar="UID",
                        help="ESP 通道 UID（与 --port 二选一，可同时给出时须一致）")
    parser.add_argument("--port", metavar="COM",
                        help="ESP USB Serial/JTAG 串口（如 COM23）")


def _flash_options(parser) -> None:
    parser.add_argument("--chip", default=None, metavar="CHIP",
                        help=f"ESP 芯片型号（默认 {ESP_DEFAULT_CHIP}）")
    parser.add_argument("--flash-mode", default=None, metavar="MODE",
                        help="Flash 模式（默认 dio）")
    parser.add_argument("--flash-freq", default=None, metavar="FREQ",
                        help="Flash 频率（默认 40m）")
    parser.add_argument("--flash-size", default=None, metavar="SIZE",
                        help="Flash 容量（默认 16MB）")


def _offset_arg(parser) -> None:
    parser.add_argument(
        "--offset", "--flash-offset", dest="offset", default=None, metavar="ADDR",
        help="Flash 偏移（默认 0x0）",
    )


def _flash_common(args) -> dict:
    return {
        "chip": getattr(args, "chip", None) or ESP_DEFAULT_CHIP,
        "flash_mode": getattr(args, "flash_mode", None),
        "flash_freq": getattr(args, "flash_freq", None),
        "flash_size": getattr(args, "flash_size", None),
    }


def _resolve_channel(c: ApiClient, args) -> dict | None:
    data = c.get("/api/esp/channels")
    channels = data.get("channels", []) if isinstance(data, dict) else []
    uid_pos = getattr(args, "uid_pos", None)
    uid_opt = getattr(args, "uid_opt", None)
    if uid_pos and uid_opt and str(uid_pos).lower() != str(uid_opt).lower():
        _echo(args, "错误: 位置 UID 与 --uid 不一致")
        return None
    uid = uid_opt or uid_pos
    port = getattr(args, "port", None)
    if uid:
        channels = [ch for ch in channels
                    if str(ch.get("uid", "")).lower() == str(uid).lower()]
    if port:
        channels = [ch for ch in channels
                    if str(ch.get("port", "")).lower() == str(port).lower()]
    if not channels:
        if uid or port:
            _echo(args, "错误: 未发现匹配的 ESP USB Serial/JTAG 通道"
                  + (f"（uid={uid}）" if uid else "")
                  + (f"（port={port}）" if port else ""))
        else:
            _echo(args, "错误: 未发现 ESP USB Serial/JTAG 通道")
        return None
    if len(channels) > 1:
        _echo(args, "错误: 发现多个 ESP 通道，请用 --uid 或 --port 指定")
        return None
    return channels[0]


def _report_result(args, label: str, data: dict, bytes_key: str = "bytes_written") -> int:
    ok = data.get("success", True)
    if args.json_:
        finish(args, data, "")
        return 0 if ok else 1
    if args.quiet:
        return 0 if ok else 1
    if not ok:
        _echo(args, f"{label}失败: {data.get('error')}")
        return 1
    amount = f"{data[bytes_key]} 字节  " if data.get(bytes_key) is not None else ""
    phases = [
        (name, data.get(key))
        for name, key in (("擦除", "erase_ms"), ("编程", "program_ms"), ("校验", "verify_ms"))
        if data.get(key)
    ]
    phase_text = "（" + " / ".join(f"{name} {ms}ms" for name, ms in phases) + "）" if phases else ""
    _echo(args, f"{label}成功: {amount}耗时 {data.get('duration_ms')}ms{phase_text}")
    return 0


def add_parser(sub) -> None:
    # Deprecated compatibility alias; the public surface is the unified
    # probe/flash commands, so keep this group hidden from help.
    p = sub.add_parser("esp", help=argparse.SUPPRESS)
    ps = p.add_subparsers(dest="esp_sub", metavar="<sub>")

    s = ps.add_parser("list", parents=[common_parser()], help="列出 ESP USB Serial/JTAG 通道")
    s.set_defaults(func=run_command(_list))

    s = ps.add_parser("info", parents=[common_parser()], help="识别通道的芯片 / Flash / MAC")
    _channel_args(s, positional=True)
    s.set_defaults(func=run_command(_info), timeout=120)

    fp = ps.add_parser("flash", help="ESP Flash 操作（program / verify / erase / read）")
    fps = fp.add_subparsers(dest="esp_flash_sub", metavar="<sub>")

    s = fps.add_parser("program", parents=[common_parser()], help="烧录固件")
    _channel_args(s)
    _flash_options(s)
    _offset_arg(s)
    s.add_argument("file", help="固件文件路径（.bin）")
    s.add_argument("--no-verify", action="store_true", help="烧录后不校验")
    s.add_argument("--no-reset", action="store_true", help="烧录后不复位运行")
    s.add_argument("--erase", default="sector", choices=["sector", "chip"],
                   help="擦除模式：sector 只擦镜像覆盖的扇区（默认），chip 整片擦除")
    s.set_defaults(func=run_command(_program), timeout=300)

    s = fps.add_parser("verify", parents=[common_parser()], help="校验 Flash 与固件文件")
    _channel_args(s)
    _flash_options(s)
    _offset_arg(s)
    s.add_argument("file", help="固件文件路径")
    s.set_defaults(func=run_command(_verify), timeout=240)

    s = fps.add_parser("erase", parents=[common_parser()], help="擦除 Flash")
    _channel_args(s)
    _flash_options(s)
    s.add_argument("--type", default="chip", choices=["chip", "range"], help="擦除范围")
    s.add_argument("--addr", help="起始地址（range）")
    s.add_argument("--size", help="大小（range，4K 对齐）")
    s.set_defaults(func=run_command(_erase), timeout=300)

    s = fps.add_parser("read", parents=[common_parser()], help="读取 Flash 并保存文件")
    _channel_args(s)
    s.add_argument("--addr", required=True, help="起始地址")
    s.add_argument("--size", required=True, help="读取大小")
    s.add_argument("--out", required=True, metavar="FILE", help="输出文件路径")
    s.add_argument("--flash-size", default=None, metavar="SIZE", help="Flash 容量（默认 16MB）")
    s.set_defaults(func=run_command(_read), timeout=240)

    s = ps.add_parser("reset", parents=[common_parser()], help="复位目标（默认硬件复位后运行）")
    _channel_args(s)
    s.add_argument("--no-run", action="store_true", help="复位后不再运行")
    s.set_defaults(func=run_command(_reset), timeout=90)


def _list(c: ApiClient, args) -> int:
    data = c.get("/api/esp/channels")
    if args.json_:
        finish(args, data, "")
        return 0
    if args.quiet:
        return 0
    channels = data.get("channels", []) if isinstance(data, dict) else []
    if not channels:
        print("未发现 ESP USB Serial/JTAG 通道")
        return 0
    print(render_table(
        ["UID", "串口", "芯片", "设备"],
        [[ch.get("uid", ""), ch.get("port", ""), ch.get("chip", ""),
          ch.get("display_name", ch.get("product", ""))] for ch in channels],
    ))
    return 0


def _info(c: ApiClient, args) -> int:
    channel = _resolve_channel(c, args)
    if channel is None:
        return 1
    data = c.get(f"/api/esp/{channel['uid']}/info")
    if args.json_:
        finish(args, data, "")
        return 0 if data.get("success", True) else 1
    ok = data.get("success", True)
    if args.quiet:
        return 0 if ok else 1
    if not ok:
        print(f"识别失败: {data.get('error')}")
        return 1
    rows = [
        ("串口", data.get("port")),
        ("芯片", data.get("chip")),
        ("芯片类型", data.get("chip_type")),
        ("特性", data.get("features")),
        ("晶振", data.get("crystal")),
        ("USB 模式", data.get("usb_mode")),
        ("MAC", data.get("mac")),
        ("Flash 厂商", data.get("flash_manufacturer")),
        ("Flash 设备", data.get("flash_device")),
        ("Flash 容量", data.get("flash_size")),
        ("耗时", f"{data.get('duration_ms')}ms" if data.get("duration_ms") is not None else ""),
    ]
    print(render_table(["字段", "值"], [[k, "" if v is None else str(v)] for k, v in rows]))
    return 0


def _program(c: ApiClient, args) -> int:
    channel = _resolve_channel(c, args)
    if channel is None:
        return 1
    path = _resolve_file(args.file, quiet=args.quiet)
    if path is None:
        return 1
    offset = _parse_int(args.offset, "--offset", quiet=args.quiet)
    if offset is None:
        return 2
    payload = {
        "file_path": path,
        "base_address": offset,
        "verify": not args.no_verify,
        "reset": not args.no_reset,
        "erase": args.erase,
        **_flash_common(args),
    }
    data = c.post(f"/api/esp/{channel['uid']}/flash/program", payload)
    return _report_result(args, "烧录", data, "bytes_written")


def _verify(c: ApiClient, args) -> int:
    channel = _resolve_channel(c, args)
    if channel is None:
        return 1
    path = _resolve_file(args.file, quiet=args.quiet)
    if path is None:
        return 1
    offset = _parse_int(args.offset, "--offset", quiet=args.quiet)
    if offset is None:
        return 2
    data = c.post(
        f"/api/esp/{channel['uid']}/flash/verify",
        {"file_path": path, "base_address": offset, **_flash_common(args)},
    )
    return _report_result(args, "校验", data, "bytes_verified")


def _erase(c: ApiClient, args) -> int:
    channel = _resolve_channel(c, args)
    if channel is None:
        return 1
    address = _parse_int(args.addr, "--addr", quiet=args.quiet)
    size = _parse_int(args.size, "--size", quiet=args.quiet)
    if address is None or size is None:
        return 2
    payload = {
        "type": args.type,
        "address": address,
        "size": size,
        **_flash_common(args),
    }
    data = c.post(f"/api/esp/{channel['uid']}/flash/erase", payload)
    return _report_result(args, "擦除", data, "bytes_erased")


def _read(c: ApiClient, args) -> int:
    channel = _resolve_channel(c, args)
    if channel is None:
        return 1
    address = _parse_int(args.addr, "--addr", quiet=args.quiet)
    size = _parse_int(args.size, "--size", quiet=args.quiet)
    if address is None or size is None:
        return 2
    output_path = os.path.abspath(os.path.expanduser(args.out))
    payload = {
        "address": address,
        "size": size,
        "output_path": output_path,
        "flash_size": getattr(args, "flash_size", None),
    }
    data = c.post(f"/api/esp/{channel['uid']}/flash/read", payload)
    if args.json_:
        summary = {k: v for k, v in data.items() if k != "base64_data"}
        summary["data_encoding"] = "file"
        finish(args, summary, "")
        return 0 if data.get("success", True) else 1
    ok = data.get("success", True)
    if args.quiet:
        return 0 if ok else 1
    if not ok:
        print(f"读取失败: {data.get('error')}")
        return 1
    base = data.get("base_address")
    base_txt = f"0x{base:08X}" if isinstance(base, int) else str(base)
    print(f"读取成功: {data.get('bytes_read')} 字节 (@{base_txt})"
          + (f"  已保存: {data.get('output_path')}" if data.get("output_path") else "")
          + f"  耗时 {data.get('duration_ms')}ms")
    return 0


def _reset(c: ApiClient, args) -> int:
    channel = _resolve_channel(c, args)
    if channel is None:
        return 1
    data = c.post(f"/api/esp/{channel['uid']}/reset", {"run": not args.no_run})
    if args.json_:
        finish(args, data, "")
        return 0 if data.get("success", True) else 1
    ok = data.get("success", True)
    if args.quiet:
        return 0 if ok else 1
    print("复位成功" if ok else "复位失败")
    return 0 if ok else 1
