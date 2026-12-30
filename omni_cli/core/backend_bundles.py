"""CLI 管理的 backend bundles。

bundle 是 backend 构建产物（可执行文件、依赖目录和 ``backend-manifest.ini``）。
CLI 只负责校验、安装、列举和解析，不复制后端业务逻辑，也不在本模块启动进程。

store 布局::

    <store>/<service>/<version>/backend-manifest.ini
    <store>/<service>/<version>/<artifact>

根目录默认是用户级数据目录，可用 ``OMNI_BACKEND_HOME`` 覆盖（测试/便携部署）。
"""

from __future__ import annotations

import configparser
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import tempfile
import uuid
import zipfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Optional

from . import settings

MANIFEST_FILENAME = "backend-manifest.ini"
BUNDLE_HOME_ENV = "OMNI_BACKEND_HOME"
MANIFEST_SECTION = "backend"
MANIFEST_SCHEMA = "1"

_HEX64 = re.compile(r"^[0-9a-fA-F]{64}$")
_SAFE_VERSION = re.compile(r"^[0-9A-Za-z][0-9A-Za-z._+-]*$")
#: backend 运行时生成、不属于安装产物的用户数据（link 顶层 packs/user-devices.xml 等）。
#: backend 的用户数据必须由启动环境重定向到用户级目录，不能跟随版本进入共享 store。
_RUNTIME_ENTRIES = ("packs", "flm", "user-devices.xml", ".omnilink_migrated")


class BundleError(Exception):
    """bundle 校验、安装或解析失败。"""


@dataclass(frozen=True)
class BackendBundle:
    service: str
    version: str
    protocol: int
    artifact: str
    sha256: str
    commit: str
    built_at: str
    path: str
    executable: str
    manifest: str

    def to_dict(self) -> dict:
        """稳定的机器可读形状；应用通过 ``backend resolve --json`` 消费这些字段。"""

        return {
            "service": self.service,
            "version": self.version,
            "protocol": self.protocol,
            "artifact": self.artifact,
            "sha256": self.sha256,
            "commit": self.commit,
            "builtAt": self.built_at,
            "bundlePath": self.path,
            "manifest": self.manifest,
            "executable": self.executable,
        }


def _platform_data_base() -> str:
    if os.name == "nt":
        return os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    return os.environ.get("XDG_DATA_HOME") or os.path.join(
        os.path.expanduser("~"), ".local", "share"
    )


def bundle_home() -> str:
    """返回 bundle store 根目录（不创建目录）。"""

    explicit = os.environ.get(BUNDLE_HOME_ENV)
    if explicit:
        return os.path.abspath(os.path.expanduser(explicit))
    return os.path.join(_platform_data_base(), "omni", "bundles")


def _version_key(version: str) -> tuple[int, ...]:
    """语义版本的可比较数字前缀；预发布/构建后缀不参与阶段一排序。"""

    core = str(version or "").lstrip("v").split("+", 1)[0].split("-", 1)[0]
    parts: list[int] = []
    for piece in core.split("."):
        digits = "".join(ch for ch in piece if ch.isdigit())
        if not digits:
            break
        parts.append(int(digits))
    while len(parts) < 3:
        parts.append(0)
    return tuple(parts)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _built_at_value(value: str) -> Optional[datetime]:
    text = str(value or "").strip()
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _is_newer_build(incoming: BackendBundle, existing: BackendBundle) -> bool:
    """同版本重构建：依赖/工具链变化会让构建时间更新，允许用较新构建刷新安装。"""

    incoming_at = _built_at_value(incoming.built_at)
    existing_at = _built_at_value(existing.built_at)
    if incoming_at is None or existing_at is None:
        return False
    return incoming_at > existing_at


def _manifest_file(path: Path) -> Path:
    """接受 bundle 目录或 manifest 文件路径。"""

    path = Path(path)
    return path / MANIFEST_FILENAME if path.is_dir() else path


def _read_manifest(path: Path) -> dict:
    manifest = _manifest_file(path)
    if not manifest.is_file():
        raise BundleError(f"找不到 backend manifest：{manifest}")
    try:
        if manifest.stat().st_size > 256 * 1024:
            raise BundleError(f"backend manifest 过大：{manifest}")
        parser = configparser.ConfigParser(interpolation=None)
        parser.read(manifest, encoding="utf-8-sig")
        section = parser[MANIFEST_SECTION]
        data = {key: section.get(key, "").strip() for key in section}
    except BundleError:
        raise
    except Exception as exc:  # configparser 的异常类型随 Python 版本有差异
        raise BundleError(f"无法读取 backend manifest {manifest}: {exc}") from None

    schema = data.get("schema", MANIFEST_SCHEMA)
    if schema != MANIFEST_SCHEMA:
        raise BundleError(f"不支持的 backend manifest schema={schema!r}：{manifest}")
    service = data.get("service", "")
    if service not in settings.service_names():
        raise BundleError(
            f"backend manifest 的 service={service!r} 不在已知服务中："
            f"{', '.join(settings.service_names())}"
        )
    version = data.get("version", "")
    if not _SAFE_VERSION.fullmatch(version) or version in (".", ".."):
        raise BundleError(f"backend manifest 的 version 不合法：{version!r}")
    try:
        protocol = int(data.get("protocol", ""))
    except ValueError:
        raise BundleError(f"backend manifest 的 protocol 不是整数：{data.get('protocol')!r}") from None
    if protocol < 0:
        raise BundleError(f"backend manifest 的 protocol 不能为负数：{protocol}")
    artifact = data.get("artifact", "")
    if (
        not artifact
        or artifact in (".", "..")
        or "/" in artifact
        or "\\" in artifact
        or Path(artifact).name != artifact
    ):
        raise BundleError(f"backend manifest 的 artifact 必须是同目录文件名：{artifact!r}")
    sha256 = data.get("sha256", "").lower()
    if not _HEX64.fullmatch(sha256):
        raise BundleError(f"backend manifest 的 sha256 不合法：{data.get('sha256')!r}")
    data.update(
        service=service,
        version=version,
        protocol=protocol,
        artifact=artifact,
        sha256=sha256,
    )
    return data


def _bundle_from_dir(path: Path, *, verify: bool) -> BackendBundle:
    root = Path(path).resolve()
    manifest = root / MANIFEST_FILENAME
    data = _read_manifest(manifest)
    executable = root / data["artifact"]
    if not executable.is_file():
        raise BundleError(f"bundle 缺少可执行文件：{executable}")
    if verify:
        actual = _sha256(executable)
        if actual != data["sha256"]:
            raise BundleError(
                f"bundle SHA-256 不匹配：{executable}（manifest {data['sha256']}，实际 {actual}）"
            )
    return BackendBundle(
        service=data["service"],
        version=data["version"],
        protocol=data["protocol"],
        artifact=data["artifact"],
        sha256=data["sha256"],
        commit=data.get("commit", ""),
        built_at=data.get("built_at", ""),
        path=str(root),
        executable=str(executable.resolve()),
        manifest=str(manifest.resolve()),
    )


def _find_bundle_root(extracted: Path) -> Path:
    """zip 根目录或唯一的顶层目录/浅层目录里的 manifest。"""

    if (extracted / MANIFEST_FILENAME).is_file():
        return extracted
    candidates: list[Path] = []
    for manifest in extracted.rglob(MANIFEST_FILENAME):
        try:
            depth = len(manifest.relative_to(extracted).parts) - 1
        except ValueError:
            continue
        if depth <= 2:
            candidates.append(manifest.parent)
    unique = list(dict.fromkeys(candidates))
    if not unique:
        raise BundleError(f"压缩包内找不到 {MANIFEST_FILENAME}")
    if len(unique) > 1:
        raise BundleError(
            "压缩包内包含多个 backend bundle，请分别解压并逐个安装："
            + ", ".join(str(p) for p in unique)
        )
    return unique[0]


def _safe_zip_member(info: zipfile.ZipInfo) -> PurePosixPath:
    """拒绝绝对路径、盘符、反斜杠穿越和符号链接。"""

    name = info.filename
    if "\\" in name:
        raise BundleError(f"压缩包成员使用了反斜杠路径，拒绝安装：{name!r}")
    if PureWindowsPath(name).drive:
        raise BundleError(f"压缩包成员带盘符，拒绝安装：{name!r}")
    member = PurePosixPath(name)
    if member.is_absolute() or ".." in member.parts or not member.parts:
        raise BundleError(f"压缩包成员路径越界，拒绝安装：{name!r}")
    mode = (info.external_attr >> 16) & 0o170000
    if mode == stat.S_IFLNK:
        raise BundleError(f"压缩包成员是符号链接，拒绝安装：{name!r}")
    return member


def _extract_zip(archive: Path, destination: Path) -> None:
    try:
        with zipfile.ZipFile(archive) as zf:
            dest_root = destination.resolve()
            for info in zf.infolist():
                member = _safe_zip_member(info)
                target = destination.joinpath(*member.parts)
                if os.path.commonpath([str(dest_root), os.path.normpath(str(target))]) != str(dest_root):
                    raise BundleError(f"压缩包成员路径越界，拒绝安装：{info.filename!r}")
            zf.extractall(destination)
    except BundleError:
        raise
    except (zipfile.BadZipFile, OSError) as exc:
        raise BundleError(f"无法解压 bundle 压缩包 {archive}: {exc}") from None


def _bundle_ignore(root: Path):
    """copytree 忽略根目录的运行时用户数据（不误删 _internal 内的同名构建数据）。"""

    root_resolved = root.resolve()

    def ignore(directory: str, names: list[str]) -> set[str]:
        if Path(directory).resolve() != root_resolved:
            return set()
        return {name for name in names if name in _RUNTIME_ENTRIES}

    return ignore


def _adopt_link_legacy_data(source: Path) -> None:
    """把旧 GUI 后端目录中的 link 用户数据搬到 OMNI_DATA_DIR，不覆盖已有文件。

    只用于本地目录来源（应用安装器拿已安装/随包的 ``resources\\python`` 登记 bundle）；
    zip 发行包不会携带用户数据。迁移失败不阻止安装，后端仍可新建空用户库。
    """

    legacy_entries = [
        source / name
        for name in ("packs", "flm", "user-devices.xml")
        if (source / name).exists()
    ]
    if not legacy_entries:
        return
    target = settings.backend_data_dir("link", create=True)
    if not target:
        return
    destination = Path(target)

    def merge(src: Path, dst: Path) -> None:
        if src.is_dir():
            dst.mkdir(parents=True, exist_ok=True)
            for child in src.iterdir():
                merge(child, dst / child.name)
            return
        if not src.is_file() or dst.exists():
            return
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)

    for legacy in legacy_entries:
        try:
            merge(legacy, destination / legacy.name)
        except OSError:
            # 用户目录不可写/被占用时保留安装能力；运行时会给出真实错误。
            continue


def verify_bundle(bundle: BackendBundle) -> None:
    """重新校验已安装 bundle 的可执行文件哈希。"""

    root = Path(bundle.path)
    data = _read_manifest(root)
    artifact = root / data["artifact"]
    if not artifact.is_file():
        raise BundleError(f"bundle 缺少可执行文件：{artifact}")
    actual = _sha256(artifact)
    if actual != bundle.sha256:
        raise BundleError(
            f"bundle SHA-256 不匹配：{artifact}（期望 {bundle.sha256}，实际 {actual}）"
        )


def _replace_bundle(staging: Path, destination: Path) -> None:
    """用已校验的 staging 目录替换目标；失败时尽量恢复旧目录。"""

    backup = destination.parent / f".{destination.name}.backup-{uuid.uuid4().hex[:8]}"
    moved_old = False
    try:
        if destination.exists():
            os.replace(destination, backup)
            moved_old = True
        os.replace(staging, destination)
    except Exception as exc:
        if moved_old and backup.exists() and not destination.exists():
            try:
                os.replace(backup, destination)
            except OSError:
                pass
        raise BundleError(f"无法替换已安装 bundle {destination}: {exc}") from None
    finally:
        if backup.exists():
            shutil.rmtree(backup, ignore_errors=True)


def _existing_bundle_or_error(
    incoming: BackendBundle, destination: Path, *, force: bool, tell=None
) -> Optional[BackendBundle]:
    """返回可幂等复用的已有安装；需要替换时返回 None，冲突时抛 BundleError。"""

    if not destination.exists():
        return None
    try:
        existing = _bundle_from_dir(destination, verify=True)
    except BundleError:
        existing = None
    if existing is not None and existing.sha256 == incoming.sha256:
        return existing
    if existing is not None and not force and _is_newer_build(incoming, existing):
        if tell is not None:
            tell(
                f"用较新的同版本构建刷新 {incoming.service}@{incoming.version}"
                f"（{existing.built_at} → {incoming.built_at}）…"
            )
        return None
    if existing is not None and not force:
        raise BundleError(
            f"{incoming.service}@{incoming.version} 已安装但内容不同"
            f"（已安装 {existing.sha256}，本次 {incoming.sha256}）；"
            f"已安装目录 {destination}；"
            "请提升 backend version，或加 --force 替换"
        )
    if existing is None and not force:
        raise BundleError(
            f"{incoming.service}@{incoming.version} 的目标目录已存在但不可校验："
            f"{destination}；请检查或加 --force 修复"
        )
    return None


def _drop_runtime_entries(root: Path) -> None:
    """zip 根目录的运行时用户数据不进入共享 store（与目录来源的 ignore 行为一致）。"""

    for name in _RUNTIME_ENTRIES:
        entry = root / name
        if entry.is_dir():
            shutil.rmtree(entry)
        elif entry.exists():
            entry.unlink()


def _install_directory_bundle(
    root: Path, *, force: bool, home: Optional[str], tell
) -> BackendBundle:
    incoming = _bundle_from_dir(root, verify=True)
    if incoming.service == "link":
        _adopt_link_legacy_data(root)
    store = Path(home or bundle_home()).resolve()
    destination = store / incoming.service / incoming.version
    if Path(incoming.path) == destination and destination.is_dir():
        return incoming
    existing = _existing_bundle_or_error(incoming, destination, force=force, tell=tell)
    if existing is not None:
        return existing

    staging: Optional[Path] = None
    try:
        destination.parent.mkdir(parents=True, exist_ok=True)
        tell(f"复制 {incoming.service}@{incoming.version} 到 {destination}…")
        staging = destination.parent / f".{incoming.version}.install-{os.getpid()}-{uuid.uuid4().hex[:8]}"
        # 根目录的运行时用户数据不随 bundle 复制（避免旧数据进入新版本并污染共享 store）。
        shutil.copytree(root, staging, symlinks=False, ignore=_bundle_ignore(root))
        copied = _bundle_from_dir(staging, verify=True)
        if (
            copied.service != incoming.service
            or copied.version != incoming.version
            or copied.sha256 != incoming.sha256
        ):
            raise BundleError("复制后的 bundle 身份与来源不一致，安装中止")
        if destination.exists():
            _replace_bundle(staging, destination)
        else:
            os.replace(staging, destination)
        staging = None
        return _bundle_from_dir(destination, verify=False)
    except BundleError:
        raise
    except OSError as exc:
        raise BundleError(f"安装 bundle 失败：{exc}") from None
    finally:
        if staging is not None and staging.exists():
            shutil.rmtree(staging, ignore_errors=True)


def _install_zip_bundle(
    path: Path, *, force: bool, home: Optional[str], tell
) -> BackendBundle:
    """把 zip 直接解到 store 内的 staging，校验后整体改名，避免“临时解压 + 再复制”。"""

    store = Path(home or bundle_home()).resolve()
    staging: Optional[Path] = None
    try:
        store.mkdir(parents=True, exist_ok=True)
        staging = store / f".install-{os.getpid()}-{uuid.uuid4().hex[:8]}"
        staging.mkdir()
        tell(f"解压 {path.name}…")
        _extract_zip(path, staging)
        root = _find_bundle_root(staging)
        _drop_runtime_entries(root)
        incoming = _bundle_from_dir(root, verify=True)
        destination = store / incoming.service / incoming.version
        existing = _existing_bundle_or_error(incoming, destination, force=force, tell=tell)
        if existing is not None:
            return existing
        destination.parent.mkdir(parents=True, exist_ok=True)
        tell(f"安装 {incoming.service}@{incoming.version} 到 {destination}…")
        if destination.exists():
            _replace_bundle(root, destination)
        else:
            os.replace(root, destination)
        return _bundle_from_dir(destination, verify=False)
    except BundleError:
        raise
    except OSError as exc:
        raise BundleError(f"安装 bundle 失败：{exc}") from None
    finally:
        if staging is not None and staging.exists():
            shutil.rmtree(staging, ignore_errors=True)


def install_bundle(
    source: str | os.PathLike, *, force: bool = False, home: Optional[str] = None,
    progress=None,
) -> BackendBundle:
    """校验并安装一个 bundle；同版本同哈希幂等，同版本不同哈希需 ``force``。"""

    def tell(message: str) -> None:
        if progress:
            try:
                progress(message)
            except Exception:  # noqa: BLE001
                pass

    path = Path(source).expanduser().resolve()
    tell(f"读取 backend bundle: {path.name}…")
    if not path.exists():
        raise BundleError(f"bundle 来源不存在：{path}")
    if path.is_dir():
        return _install_directory_bundle(path, force=force, home=home, tell=tell)
    if path.suffix.lower() != ".zip":
        raise BundleError("bundle 来源必须是包含 backend-manifest.ini 的目录或 .zip 压缩包")
    return _install_zip_bundle(path, force=force, home=home, tell=tell)


def scan_installed(
    service: Optional[str] = None, *, verify: bool = False, home: Optional[str] = None
) -> tuple[list[BackendBundle], list[str]]:
    """扫描 store，返回 (有效 bundles, 损坏条目的说明)。

    只认 ``<store>/<service>/<version>`` 两层布局；无效/损坏目录不会阻塞其它 bundle。
    """

    if service is not None:
        service = settings.service(service).name
    store = Path(home or bundle_home())
    bundles: list[BackendBundle] = []
    issues: list[str] = []
    if not store.is_dir():
        return bundles, issues
    services = (service,) if service else sorted(settings.service_names())
    for name in services:
        service_dir = store / name
        if not service_dir.is_dir():
            continue
        for version_dir in sorted(p for p in service_dir.iterdir() if p.is_dir()):
            if version_dir.name.startswith("."):
                continue
            try:
                bundle = _bundle_from_dir(version_dir, verify=verify)
                if bundle.service != name:
                    raise BundleError(
                        f"目录服务={name} 与 manifest service={bundle.service} 不一致"
                    )
                bundles.append(bundle)
            except BundleError as exc:
                issues.append(str(exc))
    bundles.sort(key=lambda b: (_version_key(b.version), b.version, b.path))
    return bundles, issues


def install_bundle_set(source: str | os.PathLike, *, force: bool = False,
                       home: Optional[str] = None, progress=None) -> list[BackendBundle]:
    """Install every backend zip listed in an offline-backend multi-bundle archive."""
    def tell(message: str) -> None:
        if progress:
            try:
                progress(message)
            except Exception:  # noqa: BLE001
                pass

    path = Path(source).expanduser().resolve()
    if not path.exists():
        raise BundleError(f"backend 离线包不存在：{path}")
    temp: Optional[tempfile.TemporaryDirectory] = None
    try:
        if path.is_file() and path.name.lower().endswith((".zst", ".tar.zst", ".tar")):
            tar = shutil.which("tar")
            if not tar:
                raise BundleError("需要支持 zstd 的 tar 来解包 backend 离线包")
            temp = tempfile.TemporaryDirectory(prefix="omni-backend-set-")
            dest = Path(temp.name)
            tell(f"解压 backend 离线包（约 {path.stat().st_size / 1024 / 1024:.0f} MB）…")
            proc = subprocess.run([tar, "-xf", str(path), "-C", str(dest)],
                                  capture_output=True, text=True, encoding="utf-8",
                                  errors="replace", timeout=600)
            if proc.returncode != 0:
                raise BundleError(f"解包 backend 离线包失败（exit={proc.returncode}）: {(proc.stderr or proc.stdout)[-400:]}")
            tell("解压完成，正在安装后端 bundle…")
            root = dest
        elif path.is_dir():
            root = path
        else:
            raise BundleError("backend 离线包需要 .zst/.tar.zst 文件或解开的目录")
        manifests = sorted(root.rglob("offline-backend-manifest.json"), key=lambda p: len(p.parts))
        if not manifests:
            raise BundleError("不是全量 backend 离线包：未找到 offline-backend-manifest.json")
        manifest_path = manifests[0]
        base = manifest_path.parent
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise BundleError(f"offline-backend-manifest.json 无法解析: {exc}") from None
        if manifest.get("kind") != "backend-bundle-set":
            raise BundleError("offline-backend-manifest.json 的 kind 不是 backend-bundle-set")
        entries = manifest.get("bundles") or []
        if not entries:
            raise BundleError("backend 离线包没有 bundles 条目")
        installed = []
        for index, entry in enumerate(entries, 1):
            rel = str(entry.get("file") or "")
            target = base / rel
            if not target.is_file():
                raise BundleError(f"backend 离线包缺少 bundle：{rel}")
            tell(f"安装 [{index}/{len(entries)}] {entry.get('service')}@{entry.get('version')}…")
            digest = hashlib.sha256()
            with open(target, "rb") as handle:
                for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                    digest.update(chunk)
            if digest.hexdigest().lower() != str(entry.get("sha256", "")).lower():
                raise BundleError(f"backend bundle sha256 不匹配: {rel}")
            installed.append(install_bundle(target, force=force, home=home, progress=progress))
        return installed
    finally:
        if temp is not None:
            temp.cleanup()


def installed_bundles(
    service: Optional[str] = None, *, verify: bool = False, home: Optional[str] = None
) -> list[BackendBundle]:
    """返回有效已安装 bundle（按版本升序）。"""

    return scan_installed(service, verify=verify, home=home)[0]


def resolve_bundle(
    service: Optional[str] = None,
    *,
    protocol: Optional[int] = None,
    min_version: Optional[str] = None,
    home: Optional[str] = None,
) -> Optional[BackendBundle]:
    """选择最高兼容版本；没有匹配时返回 None。"""

    svc = settings.service(service)
    candidates = installed_bundles(svc.name, home=home)
    if protocol is not None:
        candidates = [bundle for bundle in candidates if bundle.protocol == protocol]
    if min_version:
        floor = _version_key(min_version)
        candidates = [bundle for bundle in candidates if _version_key(bundle.version) >= floor]
    if not candidates:
        return None
    return max(candidates, key=lambda b: (_version_key(b.version), b.version, b.path))


def remove_bundle(service: str, version: str, *, home: Optional[str] = None) -> Path:
    """移除指定已安装版本；调用方负责确认没有运行中的后端占用该服务。"""

    svc = settings.service(service)
    if not _SAFE_VERSION.fullmatch(version or "") or version in (".", ".."):
        raise BundleError(f"bundle version 不合法：{version!r}")
    store = Path(home or bundle_home())
    destination = store / svc.name / version
    if not destination.is_dir():
        raise BundleError(f"未安装 {svc.name}@{version}：{destination}")
    _bundle_from_dir(destination, verify=False)
    try:
        shutil.rmtree(destination)
    except OSError as exc:
        raise BundleError(f"无法移除 {svc.name}@{version}：{exc}") from None
    return destination


__all__ = [
    "BUNDLE_HOME_ENV",
    "MANIFEST_FILENAME",
    "BackendBundle",
    "BundleError",
    "bundle_home",
    "install_bundle",
    "installed_bundles",
    "remove_bundle",
    "resolve_bundle",
    "scan_installed",
    "verify_bundle",
]
