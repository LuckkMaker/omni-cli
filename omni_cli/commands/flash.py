"""Flash 命令：program / erase / verify / compare / blank-check / read / fill / cancel / reset。"""

import os
import sys

from ..client import ApiClient
from ..client import backend_pid
from ..formatting import render_table
from ..options import common_parser
from ..runtime import finish, run_command
from ..util import parse_int, require_uid


def _resolve_file(path: str) -> str | None:
    """把固件路径转为绝对路径并检查存在性。

    后端是按自己的 cwd（源码态为 python/）解析相对路径的；CLI 从别的目录执行时，
    相对路径会在后端侧找不到文件（甚至误命中同名文件），因此这里统一转绝对路径。
    """
    if not path:
        return None
    absolute = os.path.abspath(os.path.expanduser(path))
    if not os.path.isfile(absolute):
        print(f"错误: 文件不存在: {absolute}")
        return None
    return absolute


def _note_rtt_stopped(data: dict) -> None:
    """后端在 Flash 操作前自动停止了 RTT：提示用户日志需要重新 start。"""
    if data.get("rtt_stopped"):
        print("提示: Flash 操作前已自动停止 RTT 会话；需要日志请重新 `omni rtt start`。",
              file=sys.stderr)


def add_parser(sub):
    p = sub.add_parser("flash", help="Flash 烧录/擦除/校验/回读/填充/复位")
    ps = p.add_subparsers(dest="flash_sub", metavar="<sub>")
    _uid_arg = lambda s: s.add_argument("--uid", help="探针唯一 ID（默认取第一个探针）")
    def _esp_args(s):
        s.add_argument("--port", help="ESP USB Serial/JTAG 串口（如 COM23；指定后走 ESP 通道）")
        s.add_argument("--chip", help="ESP 芯片型号（默认 esp32s3）")
        s.add_argument("--flash-offset", help="ESP Flash 偏移（4K 对齐，默认 0x0）")
        s.add_argument("--flash-mode", help="ESP Flash 模式（默认 dio）")
        s.add_argument("--flash-freq", help="ESP Flash 频率（默认 40m）")
        s.add_argument("--flash-size", help="ESP Flash 容量（默认 16MB）")

    s = ps.add_parser("program", parents=[common_parser()], help="烧录固件")
    _uid_arg(s)
    _esp_args(s)
    s.add_argument("file", help="固件文件路径（hex/bin/elf）")
    s.add_argument("--no-verify", action="store_true", help="烧录后不校验")
    s.add_argument("--no-reset", action="store_true", help="烧录后不复位运行")
    s.add_argument("--base-address", help="基地址（十六进制或十进制）")
    s.add_argument("--erase", default="sector", choices=["sector", "chip"],
                   help="擦除模式：sector 只擦镜像覆盖的扇区（默认），chip 整片擦除")
    # 擦除+写入+校验经常超过 30s（1MB 全片擦除实测约 16s），默认放宽到 180s
    s.set_defaults(func=run_command(_program), timeout=180)

    s = ps.add_parser("erase", parents=[common_parser()],
                      help="擦除 Flash（操作前自动停止 RTT）")
    _uid_arg(s)
    _esp_args(s)
    s.add_argument("--type", default="chip", choices=["chip", "sector", "sector_range", "range"],
                   help="擦除范围")
    s.add_argument("--addr", help="起始地址（sector/sector_range）")
    s.add_argument("--size", help="大小（sector_range）")
    s.set_defaults(func=run_command(_erase), timeout=180)

    s = ps.add_parser("verify", parents=[common_parser()], help="校验 Flash 与固件文件")
    _uid_arg(s)
    _esp_args(s)
    s.add_argument("file", help="固件文件路径")
    s.add_argument("--base-address", help="基地址")
    s.set_defaults(func=run_command(_verify), timeout=120)

    s = ps.add_parser("compare", parents=[common_parser()],
                      help="对比目标内存/Flash 与文件内容")
    _uid_arg(s)
    _esp_args(s)
    s.add_argument("file", help="固件文件路径（hex/bin/elf）")
    s.add_argument("--base-address", help="基地址（bin 文件）")
    s.add_argument("--max-diffs", type=int, default=20,
                   help="最多返回的差异条数（默认 20；不影响总数统计）")
    s.add_argument("--fail-fast", action="store_true", help="首个差异即停止扫描")
    s.set_defaults(func=run_command(_compare), timeout=180)

    s = ps.add_parser("blank-check", parents=[common_parser()],
                      help="检查 Flash 是否空白")
    _uid_arg(s)
    _esp_args(s)
    s.add_argument("--addr", help="起始地址（默认 Flash 起始）")
    s.add_argument("--size", help="大小（默认整个 Flash）")
    s.set_defaults(func=run_command(_blank), timeout=120)

    s = ps.add_parser("read", parents=[common_parser()], help="读取 Flash 内容")
    _uid_arg(s)
    _esp_args(s)
    s.add_argument("--type", default="chip", choices=["chip", "range"], help="读取范围")
    s.add_argument("--addr", help="起始地址（range）")
    s.add_argument("--size", help="大小（range）")
    s.add_argument("--out", metavar="PATH", help="后端侧保存路径（可选，另回 base64 数据）")
    s.set_defaults(func=run_command(_read), timeout=120)

    s = ps.add_parser("fill", parents=[common_parser()], help="填充内存区域（Flash/RAM）")
    _uid_arg(s)
    _esp_args(s)
    s.add_argument("--addr", required=True, help="起始地址")
    s.add_argument("--size", required=True, help="大小")
    s.add_argument("--value", type=parse_int, default=0xFF,
                   help="填充字节 0-255（默认 0xFF，支持 0x55 形式）")
    s.set_defaults(func=run_command(_fill), timeout=120)

    s = ps.add_parser("cancel", parents=[common_parser()], help="取消正在进行的 Flash 操作")
    _uid_arg(s)
    _esp_args(s)
    s.set_defaults(func=run_command(_cancel))

    s = ps.add_parser("reset", parents=[common_parser()],
                      help="复位目标（默认硬件复位后运行；--no-run 暂停）")
    _uid_arg(s)
    _esp_args(s)
    s.add_argument("--type", default="hw", choices=["hw", "sw"], help="复位类型")
    s.add_argument("--no-run", action="store_true", help="复位后停留在暂停态，不继续运行")
    s.set_defaults(func=run_command(_reset))


def _require(c, args):
    if getattr(args, "port", None) or getattr(args, "chip", None):
        print("错误: ESP 通道不支持该操作（仅支持 program/erase/verify/read/reset）")
        return None
    uid = require_uid(c, args)
    if not uid:
        return None
    return uid


def _resolve_target(c: ApiClient, args):
    """Return ("esp", channel) or ("arm", uid), or None after printing an error."""
    if getattr(args, "port", None) or getattr(args, "chip", None):
        try:
            data = c.get("/api/esp/channels")
        except Exception as exc:
            print(f"错误: 读取 ESP 通道失败: {exc}")
            return None
        channels = data.get("channels", [])
        port = getattr(args, "port", None)
        chip = getattr(args, "chip", None)
        if port:
            channels = [ch for ch in channels
                        if str(ch.get("port", "")).lower() == port.lower()]
        elif chip:
            channels = [ch for ch in channels if str(ch.get("chip", "")).lower() == chip.lower()]
        if not channels:
            print("错误: 未发现匹配的 ESP USB Serial/JTAG 通道"
                  + (f"（port={port}）" if port else "")
                  + (f"（chip={chip}）" if chip else ""))
            return None
        if len(channels) > 1 and not port:
            print("错误: 发现多个 ESP 通道，请用 --port 指定")
            return None
        return ("esp", channels[0])
    uid = require_uid(c, args)
    return ("arm", uid) if uid else None


def _esp_common(args) -> dict:
    return {
        "chip": getattr(args, "chip", None) or "esp32s3",
        "flash_mode": getattr(args, "flash_mode", None),
        "flash_freq": getattr(args, "flash_freq", None),
        "flash_size": getattr(args, "flash_size", None),
    }


def _esp_offset(args) -> int:
    value = getattr(args, "flash_offset", None)
    if value is not None:
        return parse_int(value) or 0
    return parse_int(getattr(args, "base_address", None)) or 0


def _program(c: ApiClient, args):
    target = _resolve_target(c, args)
    if target is None:
        return 1
    kind, ident = target
    path = _resolve_file(args.file)
    if path is None:
        return 1
    if kind == "esp":
        payload = {
            "file_path": path,
            "base_address": _esp_offset(args),
            "verify": not args.no_verify,
            "reset": not args.no_reset,
            "erase": args.erase,
            **_esp_common(args),
        }
        pid_before = backend_pid(c.port)
        data = c.post(f"/api/esp/{ident['uid']}/flash/program", payload)
        _report_flash_result(args, "烧录", data, backend_port=c.port, pid_before=pid_before)
        return 1 if not data.get("success") else 0
    uid = ident
    payload = {
        "file_path": path,
        "verify": not args.no_verify,
        "reset": not args.no_reset,
        "base_address": parse_int(args.base_address),
        "erase": args.erase,
    }
    pid_before = backend_pid(c.port)
    data = c.post(f"/api/probes/{uid}/flash/program", payload)
    _report_flash_result(args, "烧录", data, backend_port=c.port, pid_before=pid_before)
    return 1 if not data.get("success") else 0


def _erase(c: ApiClient, args):
    target = _resolve_target(c, args)
    if target is None:
        return 1
    kind, ident = target
    if kind == "esp":
        erase_type = "range" if args.type in ("range", "sector_range", "sector") else args.type
        payload = {
            "type": erase_type,
            "address": parse_int(args.addr) or 0,
            "size": parse_int(args.size) or 0,
            **_esp_common(args),
        }
        data = c.post(f"/api/esp/{ident['uid']}/flash/erase", payload)
        _report_flash_result(args, "擦除", data, bytes_key="bytes_erased")
        return 1 if not data.get("success") else 0
    uid = ident
    payload = {
        "type": args.type,
        "address": parse_int(args.addr) or 0,
        "size": parse_int(args.size) or 0,
    }
    pid_before = backend_pid(c.port)
    data = c.post(f"/api/probes/{uid}/flash/erase", payload)
    _report_flash_result(args, "擦除", data, bytes_key="bytes_erased", backend_port=c.port,
                         pid_before=pid_before)
    return 1 if not data.get("success") else 0


def _verify(c: ApiClient, args):
    target = _resolve_target(c, args)
    if target is None:
        return 1
    kind, ident = target
    path = _resolve_file(args.file)
    if path is None:
        return 1
    if kind == "esp":
        payload = {"file_path": path, "base_address": _esp_offset(args), **_esp_common(args)}
        data = c.post(f"/api/esp/{ident['uid']}/flash/verify", payload)
        _report_flash_result(args, "校验", data, bytes_key="bytes_verified")
        return 1 if not data.get("success") else 0
    uid = ident
    payload = {"file_path": path, "base_address": parse_int(args.base_address)}
    data = c.post(f"/api/probes/{uid}/flash/verify", payload)
    _report_flash_result(args, "校验", data, bytes_key="bytes_verified")
    return 1 if not data.get("success") else 0


def _compare(c: ApiClient, args):
    uid = _require(c, args)
    if not uid:
        return 1
    path = _resolve_file(args.file)
    if path is None:
        return 1
    payload = {
        "file_path": path,
        "base_address": parse_int(args.base_address),
        "max_diffs": args.max_diffs,
        "fail_fast": args.fail_fast,
    }
    data = c.post(f"/api/probes/{uid}/flash/compare", payload)
    if args.json_:
        finish(args, data, "")
        return 0
    _note_rtt_stopped(data)
    if not data.get("success"):
        print(f"对比失败: {data.get('error')}")
        return 1

    if data.get("equal"):
        print(f"对比一致: {data.get('compared_bytes')} 字节  耗时 {data.get('duration_ms')}ms")
        return 0

    first = data.get("first_mismatch")
    first_txt = f"0x{first:08X}" if isinstance(first, int) else "-"
    print(f"对比不一致: {data.get('mismatch_count')} 个差异，首个 {first_txt}，"
          f"已扫描 {data.get('compared_bytes')}/{data.get('total_bytes')} 字节")
    diffs = data.get("diffs") or []
    if diffs:
        print(render_table(
            ["地址", "文件值", "目标值"],
            [[f"0x{d.get('address', 0):08X}", f"0x{d.get('expected', 0):02X}",
              f"0x{d.get('actual', 0):02X}"] for d in diffs],
        ))
    if data.get("mismatch_count", 0) > len(diffs):
        print(f"（仅显示前 {len(diffs)} 条，可用 --max-diffs 调整）")
    return 1


def _blank(c: ApiClient, args):
    uid = _require(c, args)
    if not uid:
        return 1
    payload = {"address": parse_int(args.addr), "size": parse_int(args.size)}
    data = c.post(f"/api/probes/{uid}/flash/blank-check", payload)
    if not args.json_:
        _note_rtt_stopped(data)
    if args.json_:
        finish(args, data, "")
        return 0
    ok = data.get("success")
    if not ok:
        print(f"错误: {data.get('error')}")
        return 1
    is_blank = data.get("is_blank")
    first = data.get("first_nonblank_addr")
    first_txt = f"  首个非空地址: 0x{first:x}" if isinstance(first, int) else ""
    print(f"空白: {'是' if is_blank else '否'}  扫描 {data.get('scanned_bytes')}/{data.get('total_bytes')} 字节"
          f"{first_txt}  耗时 {data.get('duration_ms')}ms")
    # blank-check 成功但非空白不算 CLI 失败（结果信息性）
    return 0


def _read(c: ApiClient, args):
    target = _resolve_target(c, args)
    if target is None:
        return 1
    kind, ident = target
    if kind == "esp":
        payload = {
            "address": parse_int(args.addr) or 0,
            "size": parse_int(args.size) or 0,
            "output_path": os.path.abspath(os.path.expanduser(args.out)) if args.out else "",
            "flash_size": getattr(args, "flash_size", None),
        }
        data = c.post(f"/api/esp/{ident['uid']}/flash/read", payload)
        if args.json_:
            summary = {k: v for k, v in data.items() if k != "base64_data"}
            raw = data.get("base64_data")
            if raw and not args.out and len(raw) <= 8192:
                summary["base64_data"] = raw
                summary["data_encoding"] = "base64"
            finish(args, summary, "")
            return 0 if data.get("success") else 1
        if not data.get("success"):
            print(f"错误: {data.get('error')}")
            return 1
        base = data.get("base_address")
        base_txt = f"0x{base:08X}" if isinstance(base, int) else str(base)
        print(f"读取成功: {data.get('bytes_read')} 字节 (@{base_txt})"
              + (f"  已保存: {data.get('output_path')}" if data.get("output_path") else "")
              + f"  耗时 {data.get('duration_ms')}ms")
        return 0
    uid = ident
    payload = {
        "type": args.type,
        "address": parse_int(args.addr) or 0,
        "size": parse_int(args.size) or 0,
        # 后端按自己的 cwd 写文件，这里统一转绝对路径，避免落到后端目录
        "output_path": os.path.abspath(os.path.expanduser(args.out)) if args.out else "",
    }
    data = c.post(f"/api/probes/{uid}/flash/read", payload)
    if not args.json_:
        _note_rtt_stopped(data)
    if args.json_:
        summary = {k: v for k, v in data.items() if k != "base64_data"}
        raw = data.get("base64_data")
        if raw and not args.out:
            # 没落盘时必须把数据带回来，否则 --json 只给出字节数，等于读不到内容。
            # 大块读（> 6 KiB）仍省略，避免一次 JSON 几 MB。
            if len(raw) <= 8192:
                summary["base64_data"] = raw
                summary["data_encoding"] = "base64"
            else:
                summary["data_omitted"] = True
                summary["data_hint"] = "数据超过 6 KiB，请用 --out 落盘后再读文件"
        elif raw:
            summary["data_omitted"] = True
            summary["data_hint"] = f"数据已写入 {data.get('output_path')}；需要 JSON 内联就去掉 --out"
        finish(args, summary, "")
        return 0
    ok = data.get("success")
    if not ok:
        print(f"错误: {data.get('error')}")
        return 1
    base = data.get("base_address")
    base_txt = f"0x{base:08X}" if isinstance(base, int) else str(base)
    print(f"读取成功: {data.get('bytes_read')} 字节 (@{base_txt})"
          + (f"  已保存: {data.get('output_path')}" if data.get("output_path") else "")
          + f"  耗时 {data.get('duration_ms')}ms")
    return 0


def _fill(c: ApiClient, args):
    uid = _require(c, args)
    if not uid:
        return 1
    value = args.value
    if not isinstance(value, int) or not (0 <= value <= 255):
        print(f"错误: --value 必须是 0-255 的整数（支持 0x55 形式），收到 {value!r}")
        return 2
    payload = {
        "address": parse_int(args.addr),
        "size": parse_int(args.size),
        "value": value,
    }
    data = c.post(f"/api/probes/{uid}/flash/fill", payload)
    _report_flash_result(args, "填充", data)
    return 1 if not data.get("success") else 0


def _cancel(c: ApiClient, args):
    uid = _require(c, args)
    if not uid:
        return 1
    data = c.post(f"/api/probes/{uid}/flash/cancel")
    finish(args, data, "已发送取消请求" if data.get("success") else "取消失败")
    return 0 if data.get("success") else 1


def _reset(c: ApiClient, args):
    target = _resolve_target(c, args)
    if target is None:
        return 1
    kind, ident = target
    if kind == "esp":
        payload = {"run": not args.no_run}
        data = c.post(f"/api/esp/{ident['uid']}/reset", payload)
        if args.json_:
            finish(args, data, "")
            return 0
        print("复位成功" if data.get("success") else "复位失败")
        return 0 if data.get("success") else 1
    uid = ident
    payload = {"type": args.type, "run": not args.no_run}
    data = c.post(f"/api/probes/{uid}/reset", payload)
    if args.json_:
        finish(args, data, "")
        return 0
    print("复位成功" if data.get("success") else "复位失败")
    return 0 if data.get("success") else 1


def _report_flash_result(args, label: str, data: dict, bytes_key: str = "bytes_written",
                         backend_port: int | None = None, pid_before: int | None = None):
    """统一输出 FlashResult（成功/失败/字节/耗时）。

    verify 用 ``bytes_verified``、erase 用 ``bytes_erased``；缺少该字段时只打印耗时，
    不再显示误导性的 ``0 字节``（P3-1）。
    """
    restarted = False
    if (not data.get("success")) and (backend_port is not None) and (pid_before is not None):
        pid_after = backend_pid(backend_port)
        if (pid_after is not None) and (pid_after != pid_before):
            restarted = True
            data["backend_restarted"] = True
            data["backend_pid_before"] = pid_before
            data["backend_pid_after"] = pid_after
    if args.json_:
        finish(args, data, "")
        return
    _note_rtt_stopped(data)
    if not data.get("success"):
        print(f"{label}失败: {data.get('error')}")
        message = str(data.get("error") or "")
        if restarted:
            print(f"提示：后端在{label}期间被重启过（pid {pid_before} → "
                  f"{data.get('backend_pid_after')}），这次的擦除/编程/校验结果不可信"
                  "（典型原因是桌面前端 OMNI Link 在重启后端）。"
                  "关掉 GUI 后重试一次即可。")
        elif "not connected" in message.lower() or "未连接" in message:
            print("提示：探针句柄可能已被其它工具（JLink.exe / Keil / Ozone）占用过，"
                  "后端记录的连接已失效：先 `omni probe disconnect <uid>`，"
                  "再 `omni probe connect <uid> -t <part>` 后重试。")
        return
    n = data.get(bytes_key)
    amount = f"{n} 字节  " if n is not None else ""
    phases = [
        (name, data.get(key))
        for name, key in (("擦除", "erase_ms"), ("编程", "program_ms"), ("校验", "verify_ms"))
        if data.get(key)
    ]
    phase_text = "（" + " / ".join(f"{name} {ms}ms" for name, ms in phases) + "）" if phases else ""
    print(f"{label}成功: {amount}耗时 {data.get('duration_ms')}ms{phase_text}")
