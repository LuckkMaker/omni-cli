"""多服务（link / bus / esp / motor）离线回归测试（无需硬件、不启动后端进程）。

覆盖：

1. ``settings.services()``：四个服务、各自独立的登记表路径与状态目录环境变量；
2. 环境变量覆盖（link/bus/esp/motor 各自的状态目录变量）；
3. 后端目录解析：四个服务的 ``*_BACKEND_DIR`` / ``*_BACKEND_SERVER`` 都能认；
4. ``runtime.service_for``：域命令固定服务、``system`` 跨服务、不匹配 ``--service`` 报错；
5. ``runtime.reject_managed``：``* status`` 拒绝 ``--managed``；
6. ``autoinstall``：候选安装目录/后端目录覆盖 link / bus / esp / motor 且不重复。

用法::

    python tests/test_multi_service.py
"""

import os
import sys
import tempfile
from pathlib import Path

PY_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PY_DIR)

from types import SimpleNamespace  # noqa: E402

from omni_cli import autoinstall, client, runtime, settings  # noqa: E402
from omni_cli.commands import backend as backend_cmd  # noqa: E402
from omni_cli.cli import build_parser  # noqa: E402

failures: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    status = "PASS" if cond else "FAIL"
    if not cond:
        failures.append(name)
    print(f"  {status}  {name}" + (f"  ({detail})" if detail and not cond else ""))


def _args(**kwargs):
    """构造最小 args（其余字段按叶子命令默认值补齐）。"""
    base = dict(backend_port=None, service=None, managed=False, json_=False,
                quiet=False, timeout=30, command=None, domain_service=None)
    base.update(kwargs)
    return SimpleNamespace(**base)


# ── 1. 服务定义 ────────────────────────────────────────────────
def test_services() -> None:
    print("[1] settings.services()")
    services = settings.services()
    check("四个服务：link / bus / esp / motor",
          set(services) == {"link", "bus", "esp", "motor"}, str(set(services)))

    link, bus, esp, motor = (services[n] for n in ("link", "bus", "esp", "motor"))
    check("link 状态环境变量为 OMNI_STATE_DIR", link.state_env == "OMNI_STATE_DIR", link.state_env)
    check("bus 状态环境变量为 OMNI_BUS_STATE_DIR", bus.state_env == "OMNI_BUS_STATE_DIR", bus.state_env)
    check("esp 状态环境变量为 OMNI_ESP_STATE_DIR", esp.state_env == "OMNI_ESP_STATE_DIR", esp.state_env)
    check("motor 状态环境变量为 OMNI_MOTOR_STATE_DIR", motor.state_env == "OMNI_MOTOR_STATE_DIR", motor.state_env)
    check("默认目录互不相同",
          len({s.default_dir for s in services.values()}) == 4,
          str([s.default_dir for s in services.values()]))
    check("四个登记表路径不同",
          len({s.registry_file() for s in services.values()}) == 4,
          str([s.registry_file() for s in services.values()]))
    check("登记表文件名固定 backend.json",
          all(s.registry_file().endswith("backend.json") for s in services.values()))
    check("四个 exe 名不同",
          len({s.exe_name for s in services.values()}) == 4,
          str([s.exe_name for s in services.values()]))
    check("esp 子目录/exe 正确",
          (esp.backend_subdir, esp.exe_name) == ("esp", "omni-esp-backend"),
          f"{esp.backend_subdir}/{esp.exe_name}")
    check("motor 子目录/exe 正确",
          (motor.backend_subdir, motor.exe_name) == ("motor", "omni-motor-backend"),
          f"{motor.backend_subdir}/{motor.exe_name}")


def test_domain_import_isolation() -> None:
    print("[1b] 域模块互不 import")
    import ast

    root = Path(__file__).resolve().parents[1] / "omni_cli"
    violations: list[str] = []
    for domain in ("link", "bus", "esp", "motor"):
        domain_dir = root / "domains" / domain
        for path in domain_dir.rglob("*.py"):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            package = list(path.relative_to(root).with_suffix("").parts[:-1])
            for node in ast.walk(tree):
                if not isinstance(node, ast.ImportFrom):
                    continue
                if node.level:
                    base = package[: len(package) - (node.level - 1)] if node.level > 1 else package
                    parts = base + ([node.module] if node.module else [])
                    target = ".".join(parts)
                else:
                    target = node.module or ""
                if target.startswith("omni_cli.domains.") and not target.startswith(
                    f"omni_cli.domains.{domain}"
                ):
                    violations.append(f"{path.relative_to(root)} -> {target}")
    check("link/bus/esp/motor 域之间无 import", not violations, "; ".join(violations))


def test_compat_aliases_and_placeholders() -> None:
    print("[1c] 旧导入别名 / esp 命令域与 motor 占位域")
    from omni_cli import client as legacy_client
    from omni_cli.core import client as core_client
    from omni_cli.commands import flash as legacy_flash
    from omni_cli.commands import esp as legacy_esp
    from omni_cli.domains import esp, motor
    from omni_cli.domains.esp import commands as esp_commands
    from omni_cli.domains.link import flash as domain_flash

    check("旧 client 路径指向 core 同一模块", legacy_client is core_client)
    check("旧 commands.flash 指向 link 域同一模块", legacy_flash is domain_flash)
    check("commands.esp 指向 esp 域同一模块", legacy_esp is esp_commands)
    check("esp 域注册 esp 命令", esp.SERVICE == "esp" and esp.COMMANDS == ("esp",))
    check("motor 域占位无命令", motor.SERVICE == "motor" and motor.COMMANDS == ())


# ── 2. 状态目录覆盖 ────────────────────────────────────────────
def test_state_env_override() -> None:
    print("[2] 状态目录环境变量覆盖")
    saved = {s.state_env: os.environ.get(s.state_env) for s in settings.services().values()}
    try:
        with tempfile.TemporaryDirectory(prefix="omni-multi-") as tmp:
            for name, svc in settings.services().items():
                os.environ[svc.state_env] = str(Path(tmp) / name)
                check(f"{name} 状态目录跟随 {svc.state_env}",
                      svc.state_dir() == str(Path(tmp) / name), svc.state_dir())
                check(f"{name} 登记表落在状态目录下",
                      Path(svc.registry_file()).parent == Path(tmp) / name,
                      svc.registry_file())
    finally:
        for key, value in saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


# ── 3. 后端目录解析 ────────────────────────────────────────────
def test_backend_dir_resolution() -> None:
    print("[3] 后端目录解析")
    env_names = {
        "link": ("OMNI_BACKEND_DIR", "OMNI_BACKEND_SERVER"),
        "bus": ("OMNI_BUS_BACKEND_DIR", "OMNI_BUS_BACKEND_SERVER"),
        "esp": ("OMNI_ESP_BACKEND_DIR", "OMNI_ESP_BACKEND_SERVER"),
        "motor": ("OMNI_MOTOR_BACKEND_DIR", "OMNI_MOTOR_BACKEND_SERVER"),
    }
    saved = {k: os.environ.get(k) for k in
             [x for pair in env_names.values() for x in pair]}
    try:
        for key in saved:
            os.environ.pop(key, None)
        with tempfile.TemporaryDirectory(prefix="omni-backend-") as tmp:
            root = Path(tmp)
            for name, (dir_var, server_var) in env_names.items():
                service_dir = root / name
                service_dir.mkdir(parents=True)
                (service_dir / "server.py").write_text("# stub\n", encoding="utf-8")

                # 3a. 环境变量指向"服务目录"
                os.environ[dir_var] = str(service_dir)
                check(f"{name}: 环境变量指向服务目录可识别",
                      Path(settings.backend_dir(name)) == service_dir, settings.backend_dir(name))

                # 3b. 环境变量指向"后端仓库根"
                os.environ[dir_var] = str(root)
                check(f"{name}: 环境变量指向仓库根可识别",
                      Path(settings.backend_dir(name)) == service_dir, settings.backend_dir(name))

                # 3c. OMNI_*_BACKEND_SERVER 直接给 server.py
                os.environ.pop(dir_var, None)
                os.environ[server_var] = str(service_dir / "server.py")
                check(f"{name}: *_BACKEND_SERVER 生效",
                      Path(settings.backend_server_py(name)) == service_dir / "server.py",
                      settings.backend_server_py(name))
                os.environ.pop(server_var, None)
    finally:
        for key, value in saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


# ── 4. 命令组 → 服务映射 ───────────────────────────────────────
def test_service_for() -> None:
    print("[4] 域命令固定路由 / system 跨服务")
    parser = build_parser()
    for argv, expected in (
        (["serial", "ports"], "bus"),
        (["net", "interfaces"], "bus"),
        (["usb", "doctor"], "bus"),
        (["probe", "list"], "link"),
        (["target", "list"], "link"),
        (["flash", "program", "fw.bin"], "link"),
        (["rtt", "status"], "link"),
        (["rtos", "status"], "link"),
        (["monitor", "status"], "link"),
        (["system", "info"], "link"),
        (["system", "info", "--service", "bus"], "bus"),
        (["system", "info", "--service", "motor"], "motor"),
        (["serial", "ports", "--service", "bus"], "bus"),
    ):
        args = parser.parse_args(argv)
        try:
            got = runtime.service_for(args)
        except Exception as exc:  # noqa: BLE001
            got = f"{type(exc).__name__}: {exc}"
        check(f"{argv} → {expected}", got == expected, str(got))

    mismatch = parser.parse_args(["serial", "ports", "--service", "link"])
    try:
        runtime.service_for(mismatch)
        rejected = False
    except ValueError as exc:
        rejected = "属于 bus 域" in str(exc)
    check("域命令传不匹配 --service 被拒绝", rejected)

    import contextlib
    import io
    err = io.StringIO()
    with contextlib.redirect_stderr(err):
        rc = mismatch.func(mismatch)
    check("不匹配 --service 在联网前返回 2",
          rc == 2 and "属于 bus 域" in err.getvalue(), f"rc={rc} err={err.getvalue()}")


# ── 5. 状态型命令拒绝 --managed ────────────────────────────────
def test_reject_managed() -> None:
    print("[5] 状态型命令拒绝 --managed")
    status_args = _args(command="probe", probe_sub="status", managed=True)
    problem = runtime.reject_managed(status_args)
    check("probe status --managed 被拒绝", bool(problem))
    check("拒绝提示点名服务", "omni backend start link" in (problem or ""), problem or "")

    bus_status = _args(command="serial", serial_sub="status", managed=True, domain_service="bus")
    check("bus 命令的拒绝提示点名 bus", "omni backend start bus" in (runtime.reject_managed(bus_status) or ""))

    check("非 status 命令允许 --managed",
          runtime.reject_managed(_args(command="probe", probe_sub="list", managed=True)) is None)
    check("未加 --managed 时不受影响",
          runtime.reject_managed(_args(command="probe", probe_sub="status", managed=False)) is None)


# ── 6. 已安装 GUI 探测 ────────────────────────────────────────
def test_autoinstall_candidates() -> None:
    print("[6] 已安装 GUI 探测")
    for name in ("link", "bus", "esp", "motor"):
        homes = autoinstall.candidate_homes(name)
        check(f"{name}: 有安装目录候选", bool(homes), str(homes))
        check(f"{name}: 候选去重", len(homes) == len({os.path.normcase(h) for h in homes}), str(homes))
        dirs = autoinstall.backend_dirs(name)
        check(f"{name}: 后端目录含 resources/python",
              any(d.endswith(os.path.join("resources", "python")) for d in dirs), str(dirs))
        check(f"{name}: 后端目录含服务子目录",
              any(d.endswith(os.path.join("resources", "python", settings.service(name).backend_subdir))
                  for d in dirs), str(dirs))

    link_homes = set(autoinstall.candidate_homes("link"))
    bus_homes = set(autoinstall.candidate_homes("bus"))
    check("link/bus 的安装目录候选不同", link_homes != bus_homes)
    check("motor 候选指向 OMNI Motor",
          any("omni-motor" in h.lower() or "omni motor" in h.lower()
              for h in autoinstall.candidate_homes("motor")))
    check("esp 候选指向 OMNI Link for ESP32",
          any("omni-link-esp" in h.lower() or "omni link for esp32" in h.lower()
              for h in autoinstall.candidate_homes("esp")))

    # 环境变量显式指定时排在最前
    saved = os.environ.get("OMNI_LINK_HOME")
    try:
        os.environ["OMNI_LINK_HOME"] = r"C:\custom\omni-link"
        check("OMNI_LINK_HOME 优先", autoinstall.candidate_homes("link")[0] == r"C:\custom\omni-link",
              autoinstall.candidate_homes("link")[0])
    finally:
        if saved is None:
            os.environ.pop("OMNI_LINK_HOME", None)
        else:
            os.environ["OMNI_LINK_HOME"] = saved


# ── 6b. 注册表卸载登记反查 ────────────────────────────────────
def test_autoinstall_registry() -> None:
    print("[6b] 注册表卸载登记反查安装目录")
    check("bus 的显式变量名", autoinstall.home_env_var("bus") == "OMNI_BUS_HOME",
          autoinstall.home_env_var("bus"))
    check("link 的显式变量名", autoinstall.home_env_var("link") == "OMNI_LINK_HOME",
          autoinstall.home_env_var("link"))

    with tempfile.TemporaryDirectory() as tmp:
        bus_home = Path(tmp) / "OMNI Bus"
        backend = bus_home / "resources" / "python" / "omni-bus-backend.exe"
        backend.parent.mkdir(parents=True)
        backend.write_bytes(b"MZ")

        # 1) 只有 DisplayIcon：electron-builder 的 NSIS 常常不写 InstallLocation
        entry = {
            "name": "OMNI Bus 0.2.4",
            "install_location": "",
            "display_icon": f"{bus_home / 'OMNI Bus.exe'},0",
            "uninstall_string": "",
        }
        home = autoinstall.home_from_uninstall_entry(entry, "bus")
        check("DisplayIcon 反推安装目录", home == str(bus_home), str(home))

        # 2) InstallLocation 直接命中
        entry = {"name": "OMNI Bus 0.2.4", "install_location": str(bus_home),
                 "display_icon": "", "uninstall_string": ""}
        check("InstallLocation 反推安装目录",
              autoinstall.home_from_uninstall_entry(entry, "bus") == str(bus_home))

        # 3) 只有 UninstallString（带引号与 /allusers 参数）
        uninst = bus_home / "Uninstall OMNI Bus.exe"
        entry = {"name": "OMNI Bus 0.2.4", "install_location": "",
                 "display_icon": "",
                 "uninstall_string": f'"{uninst}" /allusers'}
        check("UninstallString 反推安装目录",
              autoinstall.home_from_uninstall_entry(entry, "bus") == str(bus_home))

        # 4) 名称不匹配 / 服务不串用
        check("非 OMNI 应用不匹配",
              autoinstall.home_from_uninstall_entry(
                  {"name": "Other Tool", "install_location": str(bus_home)}, "bus") is None)
        check("Link 条目不会命中 bus",
              autoinstall.home_from_uninstall_entry(
                  {"name": "OMNI Link 0.5.10", "install_location": str(bus_home)}, "bus") is None)

        # 5) 目录里没有后端时不算命中（避免把卸载残留当成可用安装）
        empty_home = Path(tmp) / "empty"
        empty_home.mkdir()
        check("无后端文件的目录不算命中",
              autoinstall.home_from_uninstall_entry(
                  {"name": "OMNI Bus 0.2.4", "install_location": str(empty_home)}, "bus") is None)

        motor_home = Path(tmp) / "OMNI Motor"
        motor_exe = motor_home / "resources" / "python" / "omni-motor-backend.exe"
        motor_exe.parent.mkdir(parents=True)
        motor_exe.write_bytes(b"MZ")
        check("motor 安装目录反查",
              autoinstall.home_from_uninstall_entry(
                  {"name": "OMNI Motor 0.1.0", "install_location": str(motor_home)}, "motor")
              == str(motor_home))
        check("motor 条目不会被 bus 误认",
              autoinstall.home_from_uninstall_entry(
                  {"name": "OMNI Motor 0.1.0", "install_location": str(motor_home)}, "bus") is None)

        esp_home = Path(tmp) / "OMNI Link for ESP32"
        esp_exe = esp_home / "resources" / "python" / "esp" / "omni-esp-backend.exe"
        esp_exe.parent.mkdir(parents=True)
        esp_exe.write_bytes(b"MZ")
        check("esp 服务子目录布局反查",
              autoinstall.home_from_uninstall_entry(
                  {"name": "OMNI Link for ESP32 0.2.0", "install_location": str(esp_home)}, "esp")
              == str(esp_home))

    # 6) homes_from_registry：非 Windows 或没装 GUI 时返回空列表，装了则返回安装根目录
    autoinstall._registry_homes_cache.clear()
    homes = autoinstall.homes_from_registry("bus")
    check("homes_from_registry 返回列表", isinstance(homes, list), str(type(homes)))
    check("homes_from_registry 结果去重", len(homes) == len(set(homes)), str(homes))
    autoinstall._registry_homes_cache.clear()


# ── 7. 后端版本基线 ────────────────────────────────────────────
def test_backend_version_baseline() -> None:
    print("[7] 后端版本基线")
    check("bus 0.5.9 低于基线", client.backend_outdated("bus", "0.5.9"))
    check("bus 0.6.0 达标", not client.backend_outdated("bus", "0.6.0"))
    check("link 0.6.0 低于基线", client.backend_outdated("link", "0.6.0"))
    check("link 0.8.0 达标", not client.backend_outdated("link", "0.8.0"))
    check("缺版本不判定", not client.backend_outdated("link", None))
    check("无法解析不判定", not client.backend_outdated("link", "dev"))

    hint = client.version_warning("bus", "0.5.9")
    check("低版本提示含服务与基线",
          bool(hint) and "OMNI Bus" in hint and "0.6.0" in hint, hint or "")
    check("达标无提示", client.version_warning("bus", "0.6.0") is None)

    state = {
        "service": "bus", "running": True, "hung": False, "pid": 1, "port": 9004,
        "protocol": 1, "version": "0.5.9", "minVersion": "0.6.0", "outdated": True,
    }
    line = backend_cmd._format_state(state)
    check("status 行内提示低版本", "低于" in line and "0.5.9" in line, line)
    state["outdated"] = False
    check("达标不附加提示", "低于" not in backend_cmd._format_state(state))


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")
        except (AttributeError, OSError, ValueError):
            pass
    try:
        test_services()
        test_domain_import_isolation()
        test_compat_aliases_and_placeholders()
        test_state_env_override()
        test_backend_dir_resolution()
        test_service_for()
        test_reject_managed()
        test_autoinstall_candidates()
        test_autoinstall_registry()
        test_backend_version_baseline()
    except Exception:
        import traceback
        traceback.print_exc()
        failures.append("unexpected exception")
    print()
    if failures:
        print(f"FAILED: {len(failures)} 项")
        for name in failures:
            print(f"  - {name}")
        return 1
    print("ALL PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
