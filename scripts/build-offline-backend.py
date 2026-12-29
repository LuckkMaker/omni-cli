#!/usr/bin/env python3
"""Build the full offline backend bundle (tar + zstd) from built backend zips.

Contains all services listed in dist/release/omni-artifacts.json (esp, link,
bus, motor) plus an ``offline-backend-manifest.json``. Installed with:
    omni backend install omni-offline-backend-<version>-win-x64.zst

Without ``--version`` the archive version is automatic: the newest existing
archive is reused when its service bundle signature is unchanged; a CLI-only
version change does not bump the offline archive. Otherwise the patch version
is incremented (first archive: 0.1.0).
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


def _signature(artifacts: dict) -> tuple:
    entries = []
    for item in artifacts.get("bundles") or []:
        entries.append((
            str(item.get("service", "")),
            str(item.get("version", "")),
            int(item.get("protocol", 0)),
            str(item.get("sha256", "")),
        ))
    entries.sort()
    return tuple(entries)


def _archive_manifest(path: Path) -> dict | None:
    tar = shutil.which("tar")
    if not tar:
        return None
    result = subprocess.run(
        [tar, "-xOf", str(path), "omni-backend/offline-backend-manifest.json"],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    if result.returncode != 0:
        return None
    try:
        return json.loads(result.stdout)
    except json.JSONDecodeError:
        return None


def _resolve_version(out_dir: Path, artifacts: dict) -> tuple[str | None, Path | None]:
    existing = []
    for path in out_dir.glob("omni-offline-backend-*-win-x64.zst"):
        match = re.fullmatch(r"omni-offline-backend-(\d+)\.(\d+)\.(\d+)-win-x64\.zst", path.name)
        if match:
            existing.append((tuple(int(part) for part in match.groups()), path))
    if not existing:
        return "0.1.0", None
    existing.sort(key=lambda item: item[0])
    latest_version, latest_path = existing[-1]
    previous = _archive_manifest(latest_path)
    if previous is not None and _signature(previous) == _signature(artifacts):
        return None, latest_path
    return f"{latest_version[0]}.{latest_version[1]}.{latest_version[2] + 1}", None


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default=None)
    parser.add_argument(
        "--version", default=None,
        help="显式指定归档版本；省略时按内容自动复用或递增 patch（首次 0.1.0）",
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
    if args.version:
        version = str(args.version)
    else:
        version, reusable = _resolve_version(out_dir, artifacts)
        if reusable is not None:
            print(f"offline backend archive up to date: {reusable}", flush=True)
            return 0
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
