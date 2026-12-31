"""叶子命令运行时：后端连接解析、统一输出与退出码。

独立于 cli.py，避免命令模块与分发器循环导入。

多服务要点：

- **域命令固定服务**：命令 parser 声明 ``domain_service``（link / bus / esp /
  motor）；``--service`` 只能与域一致或省略，不匹配按用法错误处理。
- **跨服务命令**：``backend``、``system`` 等没有固定域的命令可显式 ``--service``。
- **状态型命令拒绝 --managed**：``* status`` 这类只查询的命令如果用临时托管后端，
  查到的永远是空状态（临时后端没有会话），因此直接拒绝并提示先 ``backend start``。
"""

import json
import sys

from . import client, settings
from .formatting import ctx_error

def service_for(args) -> str:
    """解析一条命令应该连哪个后端服务。

    域命令由 parser 声明的 ``domain_service`` 固定路由；``--service`` 只能重复
    同一服务（system 等跨服务命令没有 domain_service，可自由指定）。没有域且
    未给 ``--service`` 时退回默认 link，兼容直接调用 ``service_for`` 的测试/旧代码。
    """
    domain = getattr(args, "domain_service", None)
    explicit = getattr(args, "service", None)
    if explicit:
        name = settings.service(explicit).name
        if domain and name != domain:
            raise ValueError(
                f"该命令属于 {domain} 域，--service 只能指定 {domain}（收到 {name}）"
            )
        return name
    if domain:
        return domain
    return settings.DEFAULT_SERVICE


def leaf_subcommand(args) -> str:
    """取叶子子命令名（各模块的 subparser 都叫 ``*_sub``）。

    嵌套命令组（如 ``usb capture status``）会同时存在 ``usb_sub`` 与
    ``usb_capture_sub``；按解析顺序取**最后一个**非空值，才是真正的叶子。
    """
    leaf = ""
    for key, value in vars(args).items():
        if key.endswith("_sub") and isinstance(value, str) and value:
            leaf = value
    return leaf


def reject_managed(args, service_name: str | None = None) -> str | None:
    """状态型命令（``* status``）不允许 ``--managed``，返回错误文案或 None。"""
    if not getattr(args, "managed", False):
        return None
    if leaf_subcommand(args) == "status":
        svc = service_name or service_for(args)
        return (
            "状态查询命令不支持 --managed：临时托管后端没有会话，查到的永远是空状态。\n"
            f"  请先执行 `omni backend start {svc}` 启动常驻后端再查询。"
        )
    return None


def _warn_backend(service: str, info: dict) -> None:
    """后端协议过新、版本过旧时各提示一次（都不阻断，兼容窗口内仍可用）。"""
    proto = info.get("protocol")
    if isinstance(proto, int) and proto > client.BACKEND_PROTOCOL:
        print(
            f"警告: 后端协议 {proto} 高于本 CLI 支持的最高版本 {client.BACKEND_PROTOCOL}，"
            "部分命令可能不可用；建议升级 OMNI CLI。",
            file=sys.stderr,
        )
    hint = client.version_warning(service, info.get("version"))
    if hint:
        print(f"警告: {hint}", file=sys.stderr)


def run_command(handler):
    """包装叶子命令：建立后端客户端并执行，托管模式结束自动关停。"""

    def _run(args):
        try:
            svc = service_for(args)
        except ValueError as exc:
            print(f"错误: {exc}", file=sys.stderr)
            return 2
        problem = reject_managed(args, svc)
        if problem:
            return ctx_error(problem)
        c, cleanup, hung_ports = _resolve(args, svc)
        if c is None:
            if hung_ports:
                ports = ", ".join(str(p) for p in hung_ports)
                return ctx_error(
                    f"后端（服务={svc}）在端口 {ports} 上有监听但 HTTP 无响应"
                    "（进程可能已僵死，或正被挂起的硬件操作阻塞）。\n"
                    f"  请执行 `omni backend stop {svc}` 停止后重新 `omni backend start {svc}`。"
                )
            return ctx_error(
                f"未找到正在运行的后端（服务={svc}）。请先执行 `omni backend start {svc}` 启动常驻后端，"
                "或加 --managed 由本命令临时拉起。"
            )
        try:
            return handler(c, args) or 0
        finally:
            if cleanup:
                cleanup()

    return _run


def _resolve(args, service_name: str = settings.DEFAULT_SERVICE):
    """返回 (client, cleanup, hung_ports)。

    - managed：临时拉起；
    - 否则附加到第一个“可达”端口；
    - 全部不可达时，记录“端口在监听但 HTTP 不通”的端口（僵死后端），
      交给调用方给出可执行的提示，而不是误报“后端未启动”。
    """
    explicit_port = getattr(args, "backend_port", None)
    env_port = settings.env_port(service_name)
    fixed_port = explicit_port or env_port
    if args.managed and fixed_port:
        # An app-spawned CLI or an explicit --backend-port must never start a
        # second backend: just attach to the fixed port (and fail if unreachable).
        ports = [int(fixed_port)]
        port, info = client.select_healthy(ports, service=service_name)
        if info is not None and port is not None:
            _warn_backend(service_name, info)
            return client.ApiClient(port, args.timeout), None, []
        hung = [int(fixed_port)] if client.port_open(int(fixed_port)) else []
        return None, None, hung
    if args.managed:
        proc, port = client.start_managed(args.timeout, service_name)
        info = client.health_info(port, service=service_name)
        if info is not None:
            _warn_backend(service_name, info)
        return client.ApiClient(port, args.timeout), lambda: client.stop(proc.pid), []

    ports = []
    if fixed_port:
        # Explicit port (env inherited from the owning app, or --backend-port)
        # has priority over this CLI owner's saved ports; do not fall through to
        # another owner's backend just because the fixed port is down.
        ports.append(int(fixed_port))
    else:
        ports += settings.candidate_ports(service_name)

    # 只接受 service 与目标一致的健康响应；多个实例时优先版本最高者。
    port, info = client.select_healthy(ports, service=service_name)
    if info is not None and port is not None:
        _warn_backend(service_name, info)
        return client.ApiClient(port, args.timeout), None, []

    # 没有匹配服务时再区分“没进程”与“端口可连但 HTTP 不通/服务身份不匹配”。
    hung: list[int] = []
    for p in dict.fromkeys(p for p in ports if p):
        if client.port_open(p) and client.health_info(p) is None:
            hung.append(p)
    return None, None, hung


def _guess_managed_service(args, services) -> str:
    """Pick the service for ``--managed`` when a unified command wraps both."""
    if "esp" in services:
        for key in ("port", "chip", "offset", "flash_mode", "flash_freq", "flash_size"):
            if getattr(args, key, None) not in (None, "", False):
                return "esp"
        uid = getattr(args, "uid", None)
        if uid and str(uid).lower().startswith("esp-"):
            return "esp"
    return services[0]


def run_unified_command(handler, services=("link", "esp")):
    """Run a command that can target channels from more than one service.

    The handler still receives ``(primary_client, args)`` for backwards
    compatibility; all reachable service clients are attached as
    ``args._clients`` and handlers use ``core.channels`` to select a target.
    """

    def _run(args):
        explicit = getattr(args, "service", None)
        if explicit and explicit not in services:
            print(
                f"错误: 该命令支持服务 {' / '.join(services)}，不支持 {explicit}",
                file=sys.stderr,
            )
            return 2
        if (getattr(args, "managed", False) and getattr(args, "command", None) == "debug"
                and "esp" in services
                and (explicit or _guess_managed_service(args, services)) == "esp"):
            return ctx_error(
                "ESP 调试命令不支持 --managed：临时托管后端会在命令结束时被强制终止，"
                "丢失 OpenOCD 会话/断点/ELF 状态，并可能使目标停在不可控状态。\n"
                "  请先执行 `omni backend start esp`，再执行 `omni debug ... --uid esp-...`（或 --port COMx）。"
            )
        cleanups = []
        clients = {}
        try:
            if getattr(args, "managed", False):
                probe_list = (
                    getattr(args, "command", None) == "probe"
                    and leaf_subcommand(args) == "list"
                    and "esp" in services
                )
                if not explicit and probe_list:
                    # 探针/通道列表要同时发现 ARM 探针（link）与 ESP 通道（esp）；
                    # 只拉 link 会把“ESP 没显示”误报成板子不存在。
                    failed = []
                    for svc in services:
                        try:
                            c, cleanup, hung = _resolve(args, svc)
                        except Exception as exc:  # noqa: BLE001
                            failed.append(f"{svc}: {exc}")
                            continue
                        if c is None:
                            if hung:
                                ports = ", ".join(str(p) for p in hung)
                                failed.append(
                                    f"{svc}: 端口 {ports} 有监听但 HTTP 无响应")
                            continue
                        clients[svc] = c
                        if cleanup:
                            cleanups.append(cleanup)
                    if not clients:
                        detail = ("\n  " + "\n  ".join(failed)) if failed else ""
                        return ctx_error(
                            "未能启动任何后端服务（--managed）。请检查 link / esp 后端安装："
                            + detail)
                    for item in failed:
                        print(f"警告: --managed 未能启动 {item}", file=sys.stderr)
                else:
                    svc = explicit or _guess_managed_service(args, services)
                    c, cleanup, hung = _resolve(args, svc)
                    if c is None:
                        if hung:
                            ports = ", ".join(str(p) for p in hung)
                            return ctx_error(
                                f"后端（服务={svc}）在端口 {ports} 上有监听但 HTTP 无响应"
                                "（进程可能已僵死，或正被挂起的硬件操作阻塞）。")
                        return ctx_error(
                            f"未找到正在运行的后端（服务={svc}）。请先执行 `omni backend start {svc}`，"
                            "或加 --managed 由本命令临时拉起。")
                    clients[svc] = c
                    if cleanup:
                        cleanups.append(cleanup)
            else:
                targets = [explicit] if explicit else list(services)
                hung_details = []
                for svc in targets:
                    c, cleanup, hung = _resolve(args, svc)
                    if c is not None:
                        clients[svc] = c
                        if cleanup:
                            cleanups.append(cleanup)
                    elif hung:
                        hung_details.append((svc, hung))
                if not clients:
                    if hung_details:
                        text = "；".join(
                            f"服务={svc} 端口 {', '.join(str(p) for p in ports)} 有监听但 HTTP 无响应"
                            for svc, ports in hung_details)
                        return ctx_error(
                            f"{text}（后端可能已僵死）。请执行 `omni backend stop <服务>` 后重启。")
                    joined = " / ".join(targets)
                    return ctx_error(
                        f"未找到正在运行的后端（服务={joined}）。请先执行 "
                        "`omni backend start link`（ARM 探针）或 `omni backend start esp`（ESP），"
                        "或加 --managed 由本命令临时拉起。")
            args._clients = clients
            primary = clients.get("link") or next(iter(clients.values()))
            return handler(primary, args) or 0
        finally:
            for cleanup in cleanups:
                try:
                    cleanup()
                except Exception:  # noqa: BLE001 - cleanup must not mask result
                    pass

    return _run


def run_local(handler):
    """包装本地命令：不解析后端连接，仅统一异常与退出码。

    与 ``run_command`` 的区别只在第一步——不建 ``ApiClient``，因此后端没启动
    也能执行。用于只读本地文件/配置的命令（如 ``file checksum``、``config *``）。
    """

    def _run(args):
        try:
            return handler(args) or 0
        except KeyboardInterrupt:
            return ctx_error("已中断")
        except OSError as e:
            return ctx_error(f"文件/进程操作失败: {e}")
        except Exception as e:  # 本地命令不把 traceback 抛给终端用户
            return ctx_error(f"{type(e).__name__}: {e}")

    return _run


def finish(args, raw, human):
    """统一输出：json 模式打印 raw 对象，否则打印 human 文本。"""
    if args.quiet:
        return
    if args.json_:
        print(json.dumps(raw, ensure_ascii=False, indent=2))
    else:
        print(human)
