"""后端生命周期与 bundle 管理命令。

多服务（link / bus / esp / motor）：

- ``omni backend start [link|bus|esp|motor]``：已有可达后端则复用，否则拉起该服务的常驻后端。
  位置参数默认 ``link``（向后兼容）。
- ``omni backend stop [link|bus|esp|motor]``：先优雅关停，失败再按端口定位进程树强杀。
- ``omni backend status [link|bus|esp|motor]``：查该服务；不带位置参数时给出其余服务的汇总。
- ``omni backend list``：列出所有已知服务的运行状态（等价于 status 的横向视图）。
- ``omni backend install PATH [PATH ...]``：把目录、zip 或全量离线包安装到 CLI 管理的 store。
- ``omni backend installed [SERVICE]`` / ``resolve`` / ``uninstall``：管理已安装版本。
"""

import json
import os
import sys
import time

from .. import __version__ as CLI_VERSION
from . import backend_bundles
from . import client as bclient
from . import settings
from .formatting import ctx_error
from .options import common_parser, local_parser
from .runtime import finish

SERVICE_CHOICES = settings.service_names()


def add_parser(sub):
    bp = sub.add_parser("backend", help="后端生命周期与 bundle 管理（link / bus / esp / motor）")
    bsub = bp.add_subparsers(dest="backend_sub", metavar="<sub>")

    sp = bsub.add_parser("start", parents=[common_parser(include_service=False)], help="启动常驻后端进程")
    sp.add_argument("service", nargs="?", default=None, choices=SERVICE_CHOICES, metavar="SERVICE",
                    help="后端服务（默认 link）")
    sp.set_defaults(func=_start)

    sp = bsub.add_parser("stop", parents=[common_parser(include_service=False)], help="停止常驻后端")
    sp.add_argument("service", nargs="?", default=None, choices=SERVICE_CHOICES, metavar="SERVICE",
                    help="后端服务（默认 link）")
    sp.set_defaults(func=_stop)

    sp = bsub.add_parser(
        "status", parents=[common_parser(include_service=False)],
        help="查询后端运行状态（退出码按指定的 SERVICE；省略时按 link，同时列出所有服务）")
    sp.add_argument("service", nargs="?", default=None, choices=SERVICE_CHOICES, metavar="SERVICE",
                    help="后端服务；省略时列出所有服务且退出码只看 link。"
                         "脚本要判断某个服务可用：`omni backend status esp --quiet`")
    sp.set_defaults(func=_status)

    sp = bsub.add_parser(
        "list", parents=[common_parser(include_service=False)],
        help="列出所有服务的运行状态（任一服务运行则退出码 0；脚本读 --json 的 services[]）")
    sp.set_defaults(func=_list)

    sp = bsub.add_parser(
        "install", parents=[local_parser()], help="安装 backend bundle（zip/目录，或全量离线包 .zst）"
    )
    sp.add_argument(
        "source", nargs="+", metavar="PATH",
        help="bundle 目录、.zip 压缩包或单个全量离线包 .zst；可一次给多个 bundle 路径",
    )
    sp.add_argument(
        "--force", action="store_true", default=False,
        help="同版本较旧构建、内容不同或已安装目录损坏时强制替换",
    )
    sp.set_defaults(func=_install_bundle)

    sp = bsub.add_parser("installed", parents=[local_parser()], help="列出 CLI 管理的 backend bundles")
    sp.add_argument("service", nargs="?", default=None, choices=SERVICE_CHOICES, metavar="SERVICE",
                    help="只列一个服务（默认全部）")
    sp.add_argument(
        "--verify", action="store_true", default=False, help="重新校验每个 bundle 的可执行文件哈希"
    )
    sp.set_defaults(func=_installed_bundles)

    sp = bsub.add_parser("resolve", parents=[local_parser()], help="解析一个兼容的已安装 backend bundle")
    sp.add_argument("service", nargs="?", default=None, choices=SERVICE_CHOICES, metavar="SERVICE",
                    help="后端服务（默认 link）")
    sp.add_argument("--protocol", type=int, default=None, metavar="N",
                    help="只接受协议版本 N 的 bundle")
    sp.add_argument("--min-version", default=None, metavar="VERSION",
                    help="只接受不低于该版本的 bundle")
    sp.set_defaults(func=_resolve_bundle)

    sp = bsub.add_parser("uninstall", parents=[local_parser()], help="移除指定版本的 backend bundle")
    sp.add_argument("service", choices=SERVICE_CHOICES, metavar="SERVICE", help="后端服务")
    sp.add_argument("version", metavar="VERSION", help="要移除的 backend 版本")
    sp.set_defaults(func=_uninstall_bundle)


def _target(args) -> str:
    """命令要操作的服务名（位置参数优先）。"""
    return settings.service(getattr(args, "service", None)).name


def _reject_managed(args):
    """backend 子命令自己就是生命周期管理，--managed 无意义。"""
    if getattr(args, "managed", False):
        return ctx_error("backend 命令本身就是后端生命周期管理，不支持 --managed")
    return None


def _ports_for(name: str, args) -> list[int]:
    ports: list[int] = []
    if args.backend_port:
        ports.append(args.backend_port)
    ports += settings.candidate_ports(name)
    return ports


def _warn_version(name: str, port: int) -> None:
    """启动/复用后端后，版本低于 CLI 验证基线时提示一次（不阻断）。"""
    hint = bclient.version_warning(name, (bclient.health_info(port, service=name) or {}).get("version"))
    if hint:
        print(f"警告: {hint}", file=sys.stderr)


def _start(args):
    problem = _reject_managed(args)
    if problem:
        return problem
    name = _target(args)

    # 已有可达且 service 匹配的后端则直接复用；多实例时选择版本最高者。
    reused_port, _info = bclient.select_healthy(_ports_for(name, args), service=name)
    if reused_port is not None:
        finish(args, {"running": True, "reused": True, "service": name, "port": reused_port},
               f"后端（{name}）已在运行: 端口={reused_port}（复用现有后端，未重复启动）")
        _warn_version(name, reused_port)
        return 0

    info = bclient.start_persistent(args.timeout, name)
    human = f"后端（{name}）已启动: pid={info['pid']} 端口={info['port']}"
    finish(args, {"running": True, "service": name, "pid": info["pid"], "port": info["port"]}, human)
    _warn_version(name, info["port"])
    return 0


def _stop(args):
    problem = _reject_managed(args)
    if problem:
        return problem
    name = _target(args)
    rt = settings.read_runtime(name)
    pid = rt.get("pid") if rt else None
    ports = _ports_for(name, args)

    # 优雅关停只对 service 匹配的健康后端发起；其它服务即使端口碰撞也不能被误关。
    healthy_port, _health = bclient.select_healthy(ports, service=name)

    # 1) 优雅关停：仅对能响应 HTTP 的后端有效。事件循环被 J-Link 等同步调用阻塞时
    #    /api/health 恒超时（僵死），走不了优雅路径，直接落到强杀。
    if healthy_port is not None:
        listeners = _listener_pids([healthy_port])
        try:
            bclient.ApiClient(healthy_port, args.timeout).post("/api/system/shutdown")
        except Exception:
            # 服务端在响应后立即退出，连接中断属正常现象
            pass
        # 等后端自身退出：其关停看门狗宽限期 10s（common.omni_service.install_shutdown），
        # 这里多等几秒即可拿到干净结果，不必抢在它前面强杀。
        if _wait_pids_gone(listeners, timeout=14.0):
            settings.clear_runtime(name)
            pid_txt = f"  pid={pid}" if pid else ""
            finish(args, {"stopped": True, "service": name, "port": healthy_port, "pid": pid},
                   f"后端（{name}）已停止: 端口={healthy_port}{pid_txt}")
            return 0

    # 2) 强杀：只处理能确认归属本服务的端口（健康校验通过，或登记表明确标了本服务）；
    #    不能只因候选端口碰撞就杀掉别的服务/项目。
    target_ports: list[int] = [healthy_port] if healthy_port is not None else []
    shared = settings.read_shared_runtime(name)
    if shared and shared.get("service") == name:
        try:
            recorded_port = int(shared.get("port") or 0)
        except (TypeError, ValueError):
            recorded_port = 0
        if recorded_port in ports and recorded_port not in target_ports:
            target_ports.append(recorded_port)
    rt_record = settings.read_runtime(name)
    if rt_record:
        try:
            recorded_port = int(rt_record.get("port") or 0)
        except (TypeError, ValueError):
            recorded_port = 0
        if recorded_port in ports and recorded_port not in target_ports:
            target_ports.append(recorded_port)
    victims = _listener_pids(target_ports)
    if not victims and pid and bclient.pid_alive(pid):
        victims = [int(pid)]
    if not victims:
        return ctx_error(f"没有正在运行的后端（服务={name}；端口不可达或服务身份不匹配）")

    for v in victims:
        bclient.stop(v)

    # 3) 校验进程真的消失（僵死进程占着监听套接字，不确认就可能漏杀）
    if not _wait_pids_gone(victims, timeout=6.0):
        settings.clear_runtime(name)
        return ctx_error(
            f"后端进程 {victims}（服务={name}）未能停止（可能需管理员权限）"
        )
    settings.clear_runtime(name)
    finish(args, {"stopped": True, "service": name, "pids": victims},
           f"后端（{name}）已停止: pid={','.join(str(v) for v in victims)}")
    return 0


def _listener_pids(ports) -> list[int]:
    """汇总候选端口上的监听进程 PID（去重）。"""
    pids: set[int] = set()
    for p in ports:
        if p:
            pids |= set(bclient.find_pids_by_port(p))
    return sorted(pids)


def _wait_pids_gone(pids, timeout: float = 8.0) -> bool:
    """等待给定 PID 全部退出，确认后端进程消失、设备等资源已释放。空集合视为已完成。"""
    pids = [p for p in pids if p]
    if not pids:
        return True
    deadline = time.time() + timeout
    while time.time() < deadline:
        if not any(bclient.pid_alive(p) for p in pids):
            return True
        time.sleep(0.1)
    return False


def _probe(name: str, args, with_backend_port: bool = True) -> dict:
    """探测一个服务的运行状态。

    以端口监听为准：进程存在但 HTTP 不通=僵死（Windows 上 os.kill 不可靠）。
    """
    # pid 优先取 CLI 自己的常驻记录；后端由 GUI/手动拉起时只有共享登记表里有 pid
    rt = settings.read_runtime(name)
    shared = settings.read_shared_runtime(name)
    pid = (rt.get("pid") if rt else None) or (shared.get("pid") if shared else None)

    ports: list[int] = []
    if with_backend_port and args.backend_port:
        ports.append(args.backend_port)
    ports += settings.candidate_ports(name)

    port, health = bclient.select_healthy(ports, service=name)
    hung = False
    if port is None:
        for p in dict.fromkeys(p for p in ports if p):
            if bclient.port_open(p) and bclient.health_info(p) is None:
                port, hung = p, True
                break

    return {
        "service": name,
        "running": port is not None,
        "hung": hung,
        "pid": pid,
        "port": port,
        "protocol": health.get("protocol") if health else None,
        "version": health.get("version") if health else None,
        "minVersion": bclient.BACKEND_MIN_VERSION.get(name),
        "outdated": bclient.backend_outdated(name, (health or {}).get("version")),
    }


def _status(args):
    problem = _reject_managed(args)
    if problem:
        return problem

    explicit = getattr(args, "service", None)
    primary = settings.service(explicit).name
    # 不给位置参数时同时展示另一个服务（默认仍以 link 的退出码为准，向后兼容）
    others = [n for n in SERVICE_CHOICES if n != primary] if explicit is None else []

    main = _probe(primary, args)
    extra = [_probe(n, args, with_backend_port=False) for n in others]

    alive = bool(main["running"])
    if args.quiet:
        return 0 if alive else 1

    if args.json_:
        import json
        payload = {
            "cliVersion": CLI_VERSION,
            "running": alive,
            "hung": main["hung"],
            "pid": main["pid"],
            "port": main["port"],
            "protocol": main["protocol"],
            "version": main["version"],
            "service": primary,
            "services": [main] + extra,
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0 if alive else 1

    print(f"CLI    omni {CLI_VERSION}")
    print(_format_state(main))
    for item in extra:
        print(_format_state(item))
    return 0 if alive else 1


def _format_state(info: dict) -> str:
    """一行状态文案（各服务共用）。"""
    name = info["service"]
    if info["hung"]:
        pid_txt = f"  pid={info['pid']}" if info["pid"] else ""
        return (f"僵死  {name}  端口={info['port']}{pid_txt}"
                f"（HTTP 无响应，用 `omni backend stop {name}` 强杀）")
    if info["running"]:
        pid_txt = f"  pid={info['pid']}" if info["pid"] else ""
        proto_txt = f"  协议={info['protocol']}" if info["protocol"] else ""
        ver_txt = f"  版本={info['version']}" if info["version"] else ""
        stale_txt = (f"  低于本 CLI 验证的 {info['minVersion']}，部分命令会降级"
                     if info.get("outdated") else "")
        return f"运行中  {name}  端口={info['port']}{pid_txt}{proto_txt}{ver_txt}{stale_txt}"
    return f"未运行  {name}（可用 `omni backend start {name}` 启动）"


def _list(args):
    problem = _reject_managed(args)
    if problem:
        return problem

    states = [_probe(n, args, with_backend_port=False) for n in SERVICE_CHOICES]
    alive = any(s["running"] for s in states)
    if args.quiet:
        return 0 if alive else 1
    if args.json_:
        import json
        print(json.dumps({"cliVersion": CLI_VERSION, "services": states, "running": alive},
                         ensure_ascii=False, indent=2))
        return 0 if alive else 1
    print(f"CLI    omni {CLI_VERSION}")
    for item in states:
        print(_format_state(item))
    return 0 if alive else 1


def _is_bundle_set_source(source: str) -> bool:
    return (
        source.lower().endswith((".zst", ".tar.zst", ".tar"))
        or (
            os.path.isdir(source)
            and not os.path.isfile(os.path.join(source, backend_bundles.MANIFEST_FILENAME))
        )
    )


def _installed_bundles_human(bundles) -> str:
    return "\n".join(
        f"已安装 backend bundle: {b.service}@{b.version} protocol={b.protocol}\n"
        f"  安装目录: {b.path}\n"
        f"  可执行文件: {b.executable}"
        for b in bundles
    )


def _install_bundle(args):
    try:
        sources = [str(item) for item in args.source]
        stream = sys.stderr if args.json_ else sys.stdout

        def progress(message: str) -> None:
            print(f"[backend] {message}", file=stream, flush=True)

        if len(sources) == 1 and _is_bundle_set_source(sources[0]):
            bundles = backend_bundles.install_bundle_set(
                sources[0], force=args.force, progress=progress
            )
            finish(
                args,
                {"bundles": [b.to_dict() for b in bundles], "store": backend_bundles.bundle_home()},
                _installed_bundles_human(bundles),
            )
            return 0
        if len(sources) == 1:
            bundle = backend_bundles.install_bundle(
                sources[0], force=args.force, progress=progress
            )
            finish(
                args,
                {"bundle": bundle.to_dict(), "store": backend_bundles.bundle_home()},
                f"已安装 backend bundle: {bundle.service}@{bundle.version} "
                f"protocol={bundle.protocol}\n"
                f"  安装目录: {bundle.path}\n"
                f"  可执行文件: {bundle.executable}",
            )
            return 0
        bundles = []
        for index, source in enumerate(sources, 1):
            label = os.path.basename(os.path.normpath(source))
            progress(f"安装 [{index}/{len(sources)}] {label}…")
            if _is_bundle_set_source(source):
                bundles.extend(
                    backend_bundles.install_bundle_set(
                        source, force=args.force, progress=progress
                    )
                )
            else:
                bundles.append(
                    backend_bundles.install_bundle(
                        source, force=args.force, progress=progress
                    )
                )
        finish(
            args,
            {"bundles": [b.to_dict() for b in bundles], "store": backend_bundles.bundle_home()},
            _installed_bundles_human(bundles),
        )
        return 0
    except backend_bundles.BundleError as exc:
        return ctx_error(str(exc))


def _installed_bundles(args):
    bundles, issues = backend_bundles.scan_installed(args.service, verify=args.verify)
    payload = {
        "store": backend_bundles.bundle_home(),
        "bundles": [bundle.to_dict() for bundle in bundles],
        "issues": issues,
    }
    if args.json_:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    elif not args.quiet:
        print(f"store  {payload['store']}")
        if not bundles:
            print("未安装 backend bundle（用 `omni backend install <bundle>` 安装）")
        for bundle in bundles:
            print(
                f"{bundle.service}@{bundle.version}  protocol={bundle.protocol}  "
                f"{bundle.executable}"
            )
        for issue in issues:
            print(f"警告: {issue}", file=sys.stderr)
    return 1 if issues else 0


def _resolve_bundle(args):
    bundle = backend_bundles.resolve_bundle(
        args.service, protocol=args.protocol, min_version=args.min_version
    )
    if bundle is None:
        service = settings.service(args.service).name
        constraints = []
        if args.protocol is not None:
            constraints.append(f"protocol={args.protocol}")
        if args.min_version:
            constraints.append(f">={args.min_version}")
        suffix = ("（" + "，".join(constraints) + "）") if constraints else ""
        return ctx_error(
            f"未找到已安装的 {service} backend bundle{suffix}；"
            f"请执行 `omni backend install <bundle>`（store: {backend_bundles.bundle_home()}）"
        )
    payload = dict(bundle.to_dict(), store=backend_bundles.bundle_home())
    finish(args, payload, bundle.executable)
    return 0


def _uninstall_bundle(args):
    service = settings.service(args.service).name
    port, _info = bclient.select_healthy(settings.candidate_ports(service), service=service)
    if port is not None:
        return ctx_error(
            f"后端（{service}）正在运行（端口 {port}）；请先执行 `omni backend stop {service}` 再卸载"
        )
    try:
        removed = backend_bundles.remove_bundle(service, args.version)
    except backend_bundles.BundleError as exc:
        return ctx_error(str(exc))
    finish(
        args,
        {"removed": True, "service": service, "version": args.version, "path": str(removed)},
        f"已移除 backend bundle: {service}@{args.version}",
    )
    return 0
