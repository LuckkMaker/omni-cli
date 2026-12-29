"""Install offline toolchain archives (tar.zst / zip / directory) into the CLI tool store.

Large archives are extracted into a temporary directory on the *same volume* as
the destination store and then moved into place with os.replace (a rename), so
we never copy several gigabytes a second time.  The CLI prints phase messages
and a heartbeat while tar decompresses, so it no longer looks "stuck".
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import time
import uuid
import zipfile
from pathlib import Path

from . import toolchain

MANIFEST_NAME = "tool-manifest.json"


class ToolchainBundleError(RuntimeError):
    pass


def _progress(progress, message: str) -> None:
    if progress:
        try:
            progress(message)
        except Exception:  # noqa: BLE001
            pass


def _run_tar(args: list[str], *, progress=None, label: str = "解压", timeout: int = 900) -> None:
    """Run tar with a heartbeat while it works (bsdtar has no progress meter)."""
    proc = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            text=True, encoding="utf-8", errors="replace")
    start = time.time()
    next_report = start + 3
    try:
        while proc.poll() is None:
            now = time.time()
            if progress and now >= next_report:
                _progress(progress, f"{label}中… 已用 {int(now - start)}s（请稍候）")
                next_report = now + 5
            if now - start > timeout:
                proc.kill()
                raise ToolchainBundleError(f"{label}超时")
            time.sleep(0.2)
    finally:
        try:
            _, err = proc.communicate(timeout=5)
        except Exception:  # noqa: BLE001
            proc.kill()
            _, err = proc.communicate()
    if proc.returncode != 0:
        tail = ((err or "") or "").strip()[-500:]
        raise ToolchainBundleError(f"{label}失败（exit={proc.returncode}）: {tail}")


def _find_manifest(root: Path) -> Path:
    direct = root / MANIFEST_NAME
    if direct.is_file():
        return direct
    found = sorted(root.rglob(MANIFEST_NAME), key=lambda p: len(p.parts))
    if not found:
        raise ToolchainBundleError(f"归档内未找到 {MANIFEST_NAME}")
    return found[0]


def install_archive(path: str | os.PathLike, *, force: bool = False,
                    home: str | None = None, progress=None) -> dict:
    source = Path(path).expanduser().resolve()
    if not source.exists():
        raise ToolchainBundleError(f"工具链归档不存在: {source}")
    dest_root = Path(home or toolchain.shared_root()).expanduser().resolve()
    dest_root.mkdir(parents=True, exist_ok=True)
    temp: tempfile.TemporaryDirectory | None = None
    try:
        bundle_root: Path
        if source.is_dir():
            bundle_root = _find_manifest(source).parent
        elif source.name.lower().endswith(".zip"):
            _progress(progress, f"解压工具链 zip: {source.name}…")
            temp = tempfile.TemporaryDirectory(prefix=".omni-toolchain-extract-", dir=str(dest_root.parent))
            with zipfile.ZipFile(source) as zf:
                zf.extractall(temp.name)
            bundle_root = _find_manifest(Path(temp.name)).parent
        elif source.name.lower().endswith((".zst", ".tar.zst", ".tar")):
            _progress(progress,
                      f"解压工具链归档（tar+zstd，约 {source.stat().st_size / 1024 / 1024:.0f} MB，"
                      f"提取到与 tool store 同卷的临时目录）…")
            temp = tempfile.TemporaryDirectory(prefix=".omni-toolchain-extract-", dir=str(dest_root.parent))
            tar = shutil.which("tar")
            if not tar:
                raise ToolchainBundleError("需要支持 zstd 的 tar 来解包 .zst 工具链归档")
            _run_tar([tar, "-xf", str(source), "-C", str(temp.name)], progress=progress,
                     label="解压工具链归档")
            _progress(progress, "解压完成，正在放置工具目录…")
            bundle_root = _find_manifest(Path(temp.name)).parent
        else:
            raise ToolchainBundleError("工具链归档仅支持 .zst / .tar.zst / .zip / 目录")

        manifest_path = bundle_root / MANIFEST_NAME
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
        for index, tool_dir in enumerate(dirs, 1):
            src = bundle_root / tool_dir
            dst = dest_root / tool_dir
            if not src.is_dir():
                raise ToolchainBundleError(f"归档缺少工具目录: {tool_dir}")
            _progress(progress, f"安装 [{index}/{len(dirs)}] {tool_dir}…")
            dst.parent.mkdir(parents=True, exist_ok=True)
            backup = dst.parent / f".{dst.name}.backup-{os.getpid()}-{uuid.uuid4().hex[:8]}"
            had_old = dst.exists()
            try:
                if had_old:
                    os.replace(dst, backup)
                os.replace(src, dst)
                if backup.exists():
                    _progress(progress, f"清理旧工具 {tool_dir}…")
                    shutil.rmtree(backup, ignore_errors=True)
            except OSError as exc:
                if backup.exists() and not dst.exists():
                    try:
                        os.replace(backup, dst)
                    except OSError:
                        pass
                raise ToolchainBundleError(f"安装工具目录 {tool_dir} 失败: {exc}") from None
            installed_dirs.append(tool_dir)

        licenses = bundle_root / "licenses"
        if licenses.is_dir():
            dst_lic = dest_root / "licenses"
            if dst_lic.exists():
                shutil.rmtree(dst_lic, ignore_errors=True)
            shutil.copytree(licenses, dst_lic)
        shutil.copy2(manifest_path, old_manifest)
        _progress(progress, f"工具链 {version} 已安装到 {dest_root}")
        return {"store": str(dest_root), "version": version, "manifest": manifest,
                "dirs": installed_dirs}
    finally:
        if temp is not None:
            _progress(progress, "清理临时解压目录…")
            temp.cleanup()
