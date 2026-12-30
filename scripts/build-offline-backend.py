#!/usr/bin/env python3
"""Build the full offline backend bundle (tar + zstd) from built backend zips.

Contains all services listed in dist/release/omni-artifacts.json (esp, link,
bus, motor) plus an ``offline-backend-manifest.json``. Installed with:
    omni backend install omni-offline-backend-<version>-win-x64.zst

Without ``--version`` the archive version is read from
``omni_cli/__init__.py`` (``OFFLINE_BACKEND_VERSION``); edit that constant to
choose the version to build.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path


def _configured_version(repo: Path) -> str:
    init = repo / "omni_cli" / "__init__.py"
    text = init.read_text(encoding="utf-8")
    match = re.search(r'^OFFLINE_BACKEND_VERSION\s*=\s*"([^"]+)"', text, re.M)
    if not match:
        raise RuntimeError(f"无法从 {init} 解析 OFFLINE_BACKEND_VERSION")
    return match.group(1)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default=None)
    parser.add_argument(
        "--version", default=None,
        help="显式指定归档版本；省略时读取 omni_cli/__init__.py 的 OFFLINE_BACKEND_VERSION",
    )
    parser.add_argument("--artifacts-json", default=None)
    args = parser.parse_args()
    repo = Path(__file__).resolve().parent.parent
    out_dir = Path(args.out or repo / "dist" / "release").resolve()
    manifest_path = Path(args.artifacts_json or out_dir / "omni-artifacts.json")
    if not manifest_path.is_file():
        print(f"missing artifacts manifest: {manifest_path}", file=sys.stderr)
        return 2
    artifacts = json.loads(manifest_path.read_text(encoding="utf-8"))
    bundles = artifacts.get("bundles") or []
    if not bundles:
        print("omni-artifacts.json has no bundles", file=sys.stderr)
        return 2
    version = str(args.version) if args.version else _configured_version(repo)
    print(f"offline backend version: {version}", flush=True)
    bundle_dir = manifest_path.parent / "bundles"
    entries = []
    staging = Path(tempfile.mkdtemp(prefix="omni-offline-backend-"))
    try:
        root = staging / "omni-backend"
        (root / "bundles").mkdir(parents=True)
        for item in bundles:
            src = bundle_dir / item["file"]
            if not src.is_file():
                print(f"missing backend bundle: {src}", file=sys.stderr)
                return 2
            shutil.copy2(src, root / "bundles" / src.name)
            entries.append({
                "service": item["service"], "version": item["version"],
                "protocol": item["protocol"], "file": f"bundles/{src.name}",
                "sha256": item["sha256"], "artifact": item.get("artifact", ""),
                "artifactSha256": item.get("artifactSha256", ""),
            })
        (root / "offline-backend-manifest.json").write_text(json.dumps({
            "schema": 1, "kind": "backend-bundle-set", "version": version,
            "cliVersion": artifacts.get("cliVersion", ""),
            "createdAt": datetime.now(timezone.utc).isoformat(),
            "bundles": entries,
        }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        (root / "licenses").mkdir()
        (root / "licenses" / "THIRD_PARTY_NOTICES.md").write_text(
            "# OMNI offline backend bundle\n\n"
            "Contains the official service backend bundles (esp/link/bus/motor). "
            "Third-party tool licenses (esptool, OpenOCD, GDB) are included inside "
            "the esp backend bundle's sidecars/licenses directory.\n", encoding="utf-8")
        tar = shutil.which("tar")
        if not tar:
            print("tar not found", file=sys.stderr)
            return 2
        out_dir.mkdir(parents=True, exist_ok=True)
        output = out_dir / f"omni-offline-backend-{version}-win-x64.zst"
        if output.exists():
            output.unlink()
        print(f"compressing with bsdtar --zstd -> {output}", flush=True)
        subprocess.check_call([tar, "--zstd", "-cf", str(output), "-C", str(staging), "omni-backend"])
        print(f"built {output} ({output.stat().st_size / 1024 / 1024:.1f} MB)", flush=True)
        return 0
    finally:
        shutil.rmtree(staging, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
