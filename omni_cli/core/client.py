"""后端 REST 客户端与进程生命周期

- ApiClient：基于标准库 urllib 的轻量 HTTP 客户端，零第三方依赖。
- 破解 allure：managed（每次调用临时拉起/关停）与 persistent（常驻 daemon）两种
  后端进程管理模式，复用 Electron 主进程的 {@code {"port": N}} 握手协议。
"""

import json
import os
import signal
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request

from . import backend_bundles, settings


class ApiError(Exception):
    """后端业务/HTTP 错误。detail 提取后端 FastAPI 的 detail 字段。

    kind 用于 CLI 区分“后端没启动 / 后端僵死 / 后端返回业务错误”，避免把
    “HTTP 无响应”误报成“未找到后端”：
      - "http"        后端返回了 HTTP 错误（含 detail）
      - "timeout"     端口可连但请求超时（后端僵死或被硬件操作阻塞）
      - "unreachable" 连接失败（端口无监听）
      - "error"       其它本地异常
    """

    def __init__(self, status, detail, kind: str = "http"):
        self.status = status
        self.detail = detail
        self.kind = kind
        super().__init__(detail)


class ApiClient:
    def __init__(self, port: int, timeout: int = 30):
        self.port = int(port)
        self.base = f"http://127.0.0.1:{port}"
        self.timeout = timeout

    def _classify_timeout(self) -> ApiError:
        """超时归因：端口无监听（后端未启动）还是端口可连但 HTTP 不通（僵死）。

        Windows 上连接一个未监听的本机端口也会报 TimeoutError 而不是
        ConnectionRefused，单看异常类型无法区分；用一次短 TCP 探测补充判断，
        避免把“后端没启动”误报成“后端无响应”（实机报告 P1-3）。
        """
        if not port_open(self.port, timeout=0.5):
            return ApiError(0, f"无法连接后端（端口 {self.port} 无监听）", kind="unreachable")
        return ApiError(0, f"请求超时（{self.timeout} 秒）", kind="timeout")

    def request(self, method: str, path: str, payload=None) -> dict:
        url = self.base + path
        headers = {"Accept": "application/json"}
        data = None
        if payload is not None:
            data = json.dumps(payload).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                raw = resp.read().decode("utf-8", "replace")
                if not raw:
                    return {}
                return json.loads(raw)
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", "replace")
            try:
                j = json.loads(body)
                detail = j.get("detail", body)
            except Exception:
                detail = body
            raise ApiError(e.code, detail, kind="http") from None
        except urllib.error.URLError as e:
            reason = getattr(e, "reason", e)
            if isinstance(reason, (socket.timeout, TimeoutError)):
                raise self._classify_timeout() from None
            raise ApiError(0, f"无法连接后端: {reason}", kind="unreachable") from None
        except (socket.timeout, TimeoutError):
            raise self._classify_timeout() from None
        except json.JSONDecodeError as e:
            raise ApiError(0, f"后端返回了非 JSON 响应: {e}", kind="error") from None
        except Exception as e:
            raise ApiError(0, str(e), kind="error") from None

    def get(self, path: str) -> dict:
        return self.request("GET", path)

    def post(self, path: str, payload=None) -> dict:
        return self.request("POST", path, payload)

    def put(self, path: str, payload=None) -> dict:
        return self.request("PUT", path, payload)

    def patch(self, path: str, payload=None) -> dict:
        return self.request("PATCH", path, payload)

    def delete(self, path: str) -> dict:
        return self.request("DELETE", path)

    def health(self, timeout: float = 1.5, service: str | None = None) -> bool:
        """轻量健康探测，不抛异常。指定 service 时同时校验后端身份。"""
        old = self.timeout
        self.timeout = timeout
        try:
            resp = self.request("GET", "/api/health")
            if resp.get("status") != "ok":
                return False
            return service is None or resp.get("service") == service
        except Exception:
            return False
        finally:
            self.timeout = old


def reachable(port: int, timeout: float = 1.5, service: str | None = None) -> bool:
    return ApiClient(int(port), timeout).health(timeout, service=service)


# CLI 支持的最高后端协议版本。后端在 /api/health 里上报 protocol；
# 高于本值说明后端更新（新增了命令/字段），仍可工作，但提示升级 CLI。
BACKEND_PROTOCOL = 2

# 各服务后端的最低验证版本。后端按服务独立发版（link-vX.Y.Z / bus-vX.Y.Z），
# 与 CLI 版本解耦；低于基线不阻断，命令按缺失字段降级，并提示升级后端。
BACKEND_MIN_VERSION = {
    settings.SERVICE_LINK: "0.8.0",
    settings.SERVICE_BUS: "0.6.0",
    settings.SERVICE_ESP: "0.1.0",
    settings.SERVICE_MOTOR: "0.1.0",
}

# 提示文案里的服务显示名。
BACKEND_LABELS = {
    settings.SERVICE_LINK: "OMNI Link",
    settings.SERVICE_BUS: "OMNI Bus",
    settings.SERVICE_ESP: "OMNI ESP",
    settings.SERVICE_MOTOR: "OMNI Motor",
}


def _version_tuple(text) -> tuple[int, ...]:
    """把 ``0.3.2`` 解析成可比较的元组；无法解析返回空元组。"""
    parts: list[int] = []
    for piece in str(text or "").split("."):
        digits = "".join(ch for ch in piece if ch.isdigit())
        if not digits:
            break
        parts.append(int(digits))
    if not parts:
        return ()
    return tuple(parts + [0] * (3 - len(parts)))


def backend_outdated(service: str, version) -> bool:
    """后端版本是否低于本 CLI 的验证基线（缺版本或无法解析时按不旧处理）。"""
    current = _version_tuple(version)
    baseline = _version_tuple(BACKEND_MIN_VERSION.get(service))
    return bool(current and baseline and current < baseline)


def version_warning(service: str, version) -> str | None:
    """低于基线时的提示文案；达标或无法判断时返回 None。"""
    if not backend_outdated(service, version):
        return None
    label = BACKEND_LABELS.get(service, service)
    return (
        f"后端（{label}）版本 {version} 低于本 CLI 验证的 {BACKEND_MIN_VERSION[service]}，"
        f"部分命令会降级或缺少字段；建议升级 {label} 后端。"
    )


def health_info(port: int, timeout: float = 1.5, service: str | None = None) -> dict | None:
    """返回 /api/health 的完整响应；不可达/非 JSON/服务身份不匹配时返回 None。

    指定 ``service`` 时只接受同服务的健康响应，避免把别的 OMNI 服务
    （或恰好返回 status=ok 的其它本地 HTTP 服务）当成目标后端。
    """
    client = ApiClient(int(port), timeout)
    try:
        info = client.get("/api/health")
    except Exception:
        return None
    if not isinstance(info, dict) or info.get("status") != "ok":
        return None
    if service is not None and info.get("service") != service:
        return None
    return info


def _semver_key(version) -> tuple[int, ...]:
    parts: list[int] = []
    for piece in str(version or "").lstrip("v").split("."):
        digits = "".join(ch for ch in piece if ch.isdigit())
        if not digits:
            break
        parts.append(int(digits))
    return tuple(parts)


def select_healthy(
    ports: list[int], service: str | None = None, timeout: float = 1.5
) -> tuple[int | None, dict | None]:
    """在候选端口中选版本最高的健康后端；同版本保持优先顺序。"""
    best = None
    for index, port in enumerate(dict.fromkeys(int(p) for p in ports if p)):
        info = health_info(port, timeout, service=service)
        if info is None:
            continue
        key = (_semver_key(info.get("version")), -index)
        if best is None or key > best[0]:
            best = (key, port, info)
    if best is None:
        return None, None
    return best[1], best[2]


def backend_pid(port: int, timeout: float = 1.0, service: str | None = None) -> int | None:
    """返回后端进程 pid；不可达、字段缺失或服务身份不匹配时返回 None。

    用于识别「操作期间后端被重启」：桌面端（OMNI Link）重启后端时，正在进行的
    擦除/编程/校验会被丢弃，回读拿到旧数据，看起来像是烧录失败或芯片写保护。
    """
    info = health_info(port, timeout, service=service)
    if not info:
        return None
    pid = info.get("pid")
    return int(pid) if isinstance(pid, int) else None


def port_open(port: int, timeout: float = 0.5) -> bool:
    """TCP 层探测端口是否有进程监听（不依赖后端 HTTP 响应）。

    后端事件循环被 J-Link 等同步调用阻塞时 /api/health 恒超时，但监听套接字
    仍在内核 accept 队列里，TCP 连接照样成功——据此区分「进程已退出」与
    「进程僵死仍占着端口/J-Link」。
    """
    import socket

    try:
        with socket.create_connection(("127.0.0.1", int(port)), timeout=timeout):
            return True
    except OSError:
        return False


def find_pids_by_port(port: int) -> list[int]:
    """返回本机监听指定端口的进程 PID（仅标准库，跨平台）。

    用于定位「手动 server.py / Electron 托管」这类没有运行时 pid 记录的后端。
    """
    pids: list[int] = []
    try:
        if os.name == "nt":
            out = subprocess.run(["netstat", "-ano", "-p", "TCP"],
                                 capture_output=True, text=True, timeout=10).stdout
            for line in out.splitlines():
                parts = line.split()
                # 形如：TCP  127.0.0.1:57123  0.0.0.0:0  LISTENING  17904
                if len(parts) >= 5 and parts[0].upper() == "TCP" \
                        and parts[3].upper() == "LISTENING" \
                        and parts[1].rsplit(":", 1)[-1] == str(port):
                    try:
                        pids.append(int(parts[4]))
                    except ValueError:
                        pass
        else:
            out = subprocess.run(["lsof", "-ti", f"tcp:{port}", "-sTCP:LISTEN"],
                                 capture_output=True, text=True, timeout=10).stdout
            pids = [int(x) for x in out.split() if x.strip().isdigit()]
    except Exception:
        pass
    return sorted(set(pids))


def pid_alive(pid: int) -> bool:
    """进程是否仍存活。

    不能用 os.kill(pid, 0) 判活：Windows 上 os.kill 只支持发送终止信号，
    传 0 会直接把进程 TerminateProcess 掉。故 Windows 走 tasklist。
    """
    if not pid:
        return False
    try:
        if os.name == "nt":
            out = subprocess.run(["tasklist", "/FI", f"PID eq {int(pid)}", "/NH"],
                                 capture_output=True, text=True, timeout=10).stdout
            # 输出每行形如：python.exe  17904  Console  1  115,932 K
            for line in out.splitlines():
                cols = line.split()
                if len(cols) >= 2 and cols[1] == str(int(pid)):
                    return True
            return False
        os.kill(int(pid), 0)
        return True
    except Exception:
        return False


# ── 后端进程管理 ────────────────────────────────────────────

def _backend_command(service_name: str = settings.DEFAULT_SERVICE) -> list[str]:
    """构造启动后端的命令：

    - 打包态：优先使用 CLI store 中最高版本的已安装 bundle。
    - 源码态：用当前解释器运行该服务的 ``server.py``，保证改动即时生效。
    - 迁移回退：CLI 同目录或旧 GUI 安装里的 backend exe。
    与 Electron 主进程约定一致：传 ``--port 0``（自动分配），读 stdout 首行
    ``{"port": N}`` 即就绪。
    """
    svc = settings.service(service_name)

    # 显式覆盖：OMNI_BACKEND_EXE（link）/ OMNI_BUS_BACKEND_EXE（bus）。
    # 路径不存在时直接报错而不是静默回退：否则会用当前解释器去跑源码 server.py，
    # 解释器缺后端依赖时会以难以定位的 500（如 ModuleNotFoundError: prettytable）失败。
    exe_var = "OMNI_BACKEND_EXE" if svc.name == settings.SERVICE_LINK else f"OMNI_{svc.name.upper()}_BACKEND_EXE"
    explicit = os.environ.get(exe_var)
    if explicit:
        if not os.path.exists(explicit):
            raise ApiError(
                0,
                f"{exe_var} 指向的后端可执行文件不存在: {explicit}\n"
                "  请修正该环境变量，或取消它改用后端源码/已安装 GUI 的产物。",
                kind="error",
            )
        return [explicit, "--port", "0"]

    server_py = settings.backend_server_py(svc.name)
    exes = _candidate_backend_exes(svc.name)

    # 源码态优先 server.py，避免误用 dist/ 里的旧 exe
    if not getattr(sys, "frozen", False) and os.path.exists(server_py):
        return [sys.executable, server_py, "--port", "0"]

    # CLI 自己安装的 bundle 优先于旧 GUI 的私有副本；GUI 只配回退。
    managed = backend_bundles.resolve_bundle(svc.name)
    if managed is not None:
        return [managed.executable, "--port", "0"]

    for exe in exes:
        if os.path.exists(exe):
            return [exe, "--port", "0"]

    # 源码态下 server.py 不存在但打包产物在（常见于只装了 GUI 的机器）
    from . import autoinstall  # 局部导入避免循环依赖

    home_var = autoinstall.home_env_var(svc.name)
    gui_name = BACKEND_LABELS.get(svc.name, svc.name)
    raise ApiError(
        0,
        f"未找到 {svc.name} 后端可执行文件（server.py: {server_py}）\n"
        f"  请执行 `omni backend install <bundle>` 安装到 {backend_bundles.bundle_home()}；\n"
        f"  已安装的 {gui_name} 会被自动复用；装在其他盘符或便携目录时，"
        f"设置 {home_var} 指向安装根目录（其下应有 resources\\python）。\n"
        + autoinstall.describe_search(svc.name)
        + "\n  也可以先手动启动后端，再用 --backend-port 指定端口。",
        kind="error",
    )


def _candidate_backend_exes(service_name: str = settings.DEFAULT_SERVICE) -> list[str]:
    """收集可能的打包后端可执行文件路径：

    1. 安装态：CLI（resources/python/omni.exe）与后端同目录。
    2. 已安装 GUI：``%LOCALAPPDATA%/Programs/omni-link/resources/python`` 等。
    3. 构建态：``<omni-backend>/dist/<service>/<exe>/<exe>.exe``（onedir）。
    """
    svc = settings.service(service_name)
    exe_name = svc.exe_name + (".exe" if os.name == "nt" else "")
    exe_dir = os.path.dirname(os.path.abspath(sys.executable))
    candidates = [os.path.join(exe_dir, exe_name)]

    from . import autoinstall  # 局部导入避免循环依赖

    installed = autoinstall.find_installed_exe(svc.name)
    if installed:
        candidates.append(installed)

    backend = settings.backend_dir(svc.name)
    candidates.append(os.path.join(backend, "dist", svc.backend_subdir, svc.exe_name, exe_name))
    candidates.append(os.path.join(os.path.dirname(backend), "dist", svc.backend_subdir, svc.exe_name, exe_name))
    return candidates


def _backend_process_env(service_name: str) -> dict[str, str]:
    """启动 backend 的环境：给 link 指定用户级可写数据目录，避免写进只读/共享 bundle。"""

    env = os.environ.copy()
    data_dir = settings.backend_data_dir(service_name)
    if data_dir and not env.get("OMNI_DATA_DIR"):
        env["OMNI_DATA_DIR"] = data_dir
    return env


def _log_tail(log_file: str, lines: int = 15) -> str:
    """后端 stderr 末尾若干行（启动失败时给出真正原因，而不是只说"超时"）。"""
    try:
        with open(log_file, "r", encoding="utf-8", errors="replace") as f:
            data = f.readlines()
    except OSError:
        return ""
    tail = "".join(data[-lines:]).strip()
    if not tail:
        return ""
    return "\n  --- 后端日志末尾 ---\n  " + tail.replace("\n", "\n  ")


def _open_log(service_name: str = settings.DEFAULT_SERVICE) -> object:
    log_file = settings.service(service_name).log_file()
    os.makedirs(os.path.dirname(log_file) or ".", exist_ok=True)
    return open(log_file, "a", encoding="utf-8")


def _read_handshake_line(stream, deadline: float) -> int:
    """从流(文件或管道)中读取一行端正的端口 JSON，返回端口。

    server.py 就绪时向 stdout 打印 {"port": N}。
    """
    while True:
        remaining = deadline - time.time()
        if remaining <= 0:
            return None
        line = stream.readline()
        if not line:
            # 无更多输出：等待就绪文件中出现内容（文件写完后 readline 会立即返回 EOF；
            # 若进程已退出会因文件为空而持续 EOF——用重开方式兜底）
            if hasattr(stream, "flush"):
                stream.flush()
            time.sleep(0.05)
            continue
        try:
            line = line.strip()
            if not line:
                continue
            obj = json.loads(line)
            if isinstance(obj, dict) and obj.get("port"):
                return int(obj["port"])
        except Exception:
            pass


def _wait_reachable(port: int, deadline: float, service_name: str | None = None) -> bool:
    """轮询端口的 /api/health，直到可达且服务身份匹配或超时。"""
    while time.time() < deadline:
        if reachable(port, service=service_name):
            return True
        time.sleep(0.05)
    return False


def start_managed(timeout: int = 30, service_name: str = settings.DEFAULT_SERVICE) -> tuple[subprocess.Popen, int]:
    """临时托管模式：启动后端，读握手，返回 (进程, 端口)。调用方负责 terminate。"""
    logf = _open_log(service_name)
    proc = subprocess.Popen(
        _backend_command(service_name),
        stdout=subprocess.PIPE,
        stderr=logf,
        text=True,
        env=_backend_process_env(service_name),
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    deadline = time.time() + timeout
    port = None
    try:
        port = _read_handshake_line(proc.stdout, deadline)
    except Exception:
        pass
    finally:
        # 进程会继续往 stderr 打日志；stdout 只剩握手一行，释放读端即可
        proc.stdout.close()
    if port is None:
        proc.kill()
        raise ApiError(
            0,
            "后端启动超时或握手失败（未从 stdout 收到端口 JSON）"
            + _log_tail(settings.service(service_name).log_file()),
            kind="error",
        )
    # 端口 JSON 在 uvicorn 绑定 socket 之前就已打印，需等到真正可连才返回
    if not _wait_reachable(port, deadline, service_name):
        proc.kill()
        raise ApiError(0, "后端端口未在期限内就绪", kind="error")
    return proc, port


def start_persistent(timeout: int = 30, service_name: str = settings.DEFAULT_SERVICE) -> dict:
    """启动常驻后端 daemon。

    Windows 下子进程不会随父进程退出而被回收；用分离标志 + stdout 重定向到文件，
    轮询握手文件解析端口，写 pid/port 到运行时文件。返回 {pid, port}。
    """
    svc = settings.service(service_name)
    handshake_file = svc.handshake_file()
    os.makedirs(os.path.dirname(handshake_file) or ".", exist_ok=True)
    logf = _open_log(service_name)
    handshake = open(handshake_file, "w", encoding="utf-8")
    flags = 0
    flags |= getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NO_WINDOW", 0)
    proc = subprocess.Popen(
        _backend_command(service_name),
        stdout=handshake,
        stderr=logf,
        text=True,
        env=_backend_process_env(service_name),
        creationflags=flags,
    )
    handshake.close()

    deadline = time.time() + timeout
    port = None
    while time.time() < deadline:
        try:
            with open(handshake_file, "r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if line.startswith("{"):
                        try:
                            obj = json.loads(line)
                            if obj.get("port"):
                                port = int(obj["port"])
                                break
                        except Exception:
                            pass
                if port:
                    break
        except FileNotFoundError:
            pass
        if proc.poll() is not None:
            break
        time.sleep(0.05)

    if port is None:
        proc.kill()
        raise ApiError(
            0,
            f"后端（{svc.name}）常驻进程启动失败或超时"
            + _log_tail(svc.log_file()),
            kind="error",
        )
    if not _wait_reachable(port, deadline, svc.name):
        proc.kill()
        raise ApiError(
            0,
            f"后端（{svc.name}）端口未在期限内就绪" + _log_tail(svc.log_file()),
            kind="error",
        )

    # 握手行在 bind 之前打印：刚“可达”也可能随即退出（端口被占、依赖缺失、
    # 父进程退出时被一起回收）。再确认一次，别把死掉的后端报成“已启动”。
    time.sleep(0.25)
    if proc.poll() is not None or not _wait_reachable(port, time.time() + 3.0, svc.name):
        try:
            proc.kill()
        except Exception:
            pass
        raise ApiError(
            0,
            f"后端（{svc.name}）启动后立即退出或不可达"
            f"（exit={proc.poll()}，端口={port}）" + _log_tail(svc.log_file()),
            kind="error",
        )
    settings.write_runtime({"pid": proc.pid, "port": port, "managed": False, "service": svc.name},
                           svc.name)
    return {"pid": proc.pid, "port": port}


def stop(pid: int) -> None:
    """终止后端进程及其子进程（兼容 Windows/Unix）。

    Windows 下 venv 启动器会再派生一个真实解释器子进程，只杀父进程会留下
    仍持有 J-Link 句柄的子进程，故用 /T 连整棵进程树一起终止。
    """
    if not pid:
        return
    try:
        if os.name == "nt":
            subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"],
                           capture_output=True, timeout=10)
        else:
            os.kill(pid, signal.SIGTERM)
    except Exception:
        pass
