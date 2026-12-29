"""Install offline toolchain archives (tar.zst / zip / directory) into the CLI tool store."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import uuid
import zipfile
from pathlib import Path

from . import toolchain

MANIFEST_NAME = "tool-manifest.json"


class ToolchainBundleError(RuntimeError):
    pass


def _source_dir(path: str | os.PathLike) -> tuple[Path, tempfile.TemporaryDirectory | None]:
    source = Path(path).expanduser().resolve()
    if source.is_dir():
        return source, None
    if not source.is_file():
        raise ToolchainBundleError(f"工具链归档不存在: {source}")
    temp = tempfile.TemporaryDirectory(prefix="omni-toolchain-")
    dest = Path(temp.name)
    suffix = source.name.lower()
    try:
        if suffix.endswith(".zip"):
            with zipfile.ZipFile(source) as zf:
                zf.extractall(dest)
        elif suffix.endswith(".zst") or suffix.endswith(".tar.zst") or suffix.endswith(".tar"):
            tar = shutil.which("tar")
            if not tar:
                raise ToolchainBundleError("需要 tar（支持 zstd 的 bsdtar）来解包 .zst 工具链归档")
            args = [tar, "-xf", str(source), "-C", str(dest)]
            proc = subprocess.run(args, capture_output=True, text=True, encoding="utf-8",
                                  errors="replace", timeout=600)
            if proc.returncode != 0:
                raise ToolchainBundleError(
                    f"解包工具链归档失败（exit={proc.returncode}）: {(proc.stderr or proc.stdout)[-400:]}")
        else:
            raise ToolchainBundleError("工具链归档仅支持 .zst / .tar.zst / .zip / 目录")
    except Exception:
        temp.cleanup()
        raise
    return dest, temp


def _find_manifest(root: Path) -> Path:
    direct = root / MANIFEST_NAME
    if direct.is_file():
        return direct
    found = sorted(root.rglob(MANIFEST_NAME), key=lambda p: len(p.parts))
    if not found:
        raise ToolchainBundleError(f"归档内未找到 {MANIFEST_NAME}")
    return found[0]


def install_archive(path: str | os.PathLike, *, force: bool = False,
                    home: str | None = None) -> dict:
    source, temp = _source_dir(path)
    try:
        manifest_path = _find_manifest(source)
        bundle_root = manifest_path.parent
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ToolchainBundleError(f"tool-manifest.json 无法解析: {exc}") from None
        if manifest.get("kind") != "toolchain":
            raise ToolchainBundleError("tool-manifest.json 的 kind 不是 toolchain")
        version = str(manifest.get("version") or "")
        if not version:
            raise ToolchainBundleError("tool-manifest.json 缺少 version")
        tools = manifest.get("tools") or {}
        if not isinstance(tools, dict) or not tools:
            raise ToolchainBundleError("tool-manifest.json 缺少 tools")
        dirs: list[str] = []
        for name, info in tools.items():
            tool_dir = str((info or {}).get("dir") or "")
            executable = str((info or {}).get("executable") or "")
            if not tool_dir or not executable:
                raise ToolchainBundleError(f"工具 {name} 的 dir/executable 缺失")
            if not (bundle_root / executable).is_file():
                raise ToolchainBundleError(f"归档缺少工具可执行文件: {executable}")
            dirs.append(tool_dir)

        dest_root = Path(home or toolchain.shared_root()).expanduser().resolve()
        dest_root.mkdir(parents=True, exist_ok=True)
        old_manifest = dest_root / MANIFEST_NAME
        if old_manifest.is_file() and not force:
            try:
                old = json.loads(old_manifest.read_text(encoding="utf-8"))
            except Exception:  # noqa: BLE001
                old = {}
            old_version = str(old.get("version") or "")
            if old_version and old_version != version:
                raise ToolchainBundleError(
                    f"已安装工具链版本 {old_version}，归档版本 {version}；升级请加 --force")
        installed_dirs = []
        for tool_dir in dirs:
            src = bundle_root / tool_dir
            dst = dest_root / tool_dir
            if not src.is_dir():
                raise ToolchainBundleError(f"归档缺少工具目录: {tool_dir}")
            dst.parent.mkdir(parents=True, exist_ok=True)
            staging = dst.parent / f".{dst.name}.install-{os.getpid()}-{uuid.uuid4().hex[:8]}"
            backup = dst.parent / f".{dst.name}.backup-{os.getpid()}-{uuid.uuid4().hex[:8]}"
            try:
                shutil.copytree(src, staging)
                if dst.exists():
                    os.replace(dst, backup)
                os.replace(staging, dst)
                if backup.exists():
                    shutil.rmtree(backup, ignore_errors=True)
            except OSError as exc:
                if backup.exists() and not dst.exists():
                    try:
                        os.replace(backup, dst)
                    except OSError:
                        pass
                raise ToolchainBundleError(f"安装工具目录 {tool_dir} 失败: {exc}") from None
            finally:
                if staging.exists():
                    shutil.rmtree(staging, ignore_errors=True)
            installed_dirs.append(tool_dir)
        licenses = bundle_root / "licenses"
        if licenses.is_dir():
            dst_lic = dest_root / "licenses"
            if dst_lic.exists():
                shutil.rmtree(dst_lic, ignore_errors=True)
            shutil.copytree(licenses, dst_lic)
        shutil.copy2(manifest_path, dest_root / MANIFEST_NAME)
        return {"store": str(dest_root), "version": version, "manifest": manifest,
                "dirs": installed_dirs}
    finally:
        if temp is not None:
            temp.cleanup()
