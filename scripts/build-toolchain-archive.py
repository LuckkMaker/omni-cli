#!/usr/bin/env python3
"""Build the optional offline build-toolchain archive (tar + zstd).

Example:
    python -B scripts/build-toolchain-archive.py \
        --out dist/release --version 6.1.1-1 \
        --tools-root C:\Espressif\tools

The archive is a single-root tar.zst named
``omni-offline-toolchain-<version>-win-x64.zst`` containing
``omni-toolchain/tool-manifest.json``, cmake, ninja, xtensa-esp-elf and
licenses. It is independent of runtime backend bundles.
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

CMAKE_VERSION = "3.30.2"
NINJA_VERSION = "1.12.1"
XTENSA_VERSION = "esp-15.2.0_20251204"
ARM_GCC_VERSION = "14.2.1"
CLANG_VERSION = "19.1.5"
CMSIS_VERSION = "2.13.0"


def _find_licenses(root: Path, target: Path, prefix: str) -> None:
    target.mkdir(parents=True, exist_ok=True)
    for pattern in ("COPYING*", "LICENSE*", "NOTICE*"):
        for src in sorted(root.glob(pattern)):
            if src.is_file():
                shutil.copy2(src, target / f"{prefix}-{src.name}")
    # Common nested license locations (e.g. share/licenses, share/doc).
    for pattern in ("share/licenses/*", "share/doc/*/COPYING*", "share/doc/*/LICENSE*"):
        for src in sorted(root.glob(pattern))[:20]:
            if src.is_file():
                shutil.copy2(src, target / f"{prefix}-{src.parent.name}-{src.name}")


def _configured_version(repo: Path) -> str:
    init = repo / "omni_cli" / "__init__.py"
    text = init.read_text(encoding="utf-8")
    match = re.search(r'^OFFLINE_TOOLCHAIN_VERSION\s*=\s*"([^"]+)"', text, re.M)
    if not match:
        raise RuntimeError(f"无法从 {init} 解析 OFFLINE_TOOLCHAIN_VERSION")
    return match.group(1)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default=None)
    parser.add_argument("--version", default=None,
                        help="省略时读取 omni_cli/__init__.py 的 OFFLINE_TOOLCHAIN_VERSION")
    parser.add_argument("--tools-root", default=None,
                        help="Espressif tools 根（默认 IDF_TOOLS_PATH 或 C:\\Espressif\\tools）")
    parser.add_argument("--idf-version", default="6.1.1")
    parser.add_argument("--esptool-dir", default=None,
                        help="standalone esptool sidecar 目录（默认从兄弟仓库 omni-backend 的 dist 取）")
    parser.add_argument("--arm-gcc-dir", default=None,
                        help="ARM GNU Toolchain 14.2 rel1 根目录")
    parser.add_argument("--clang-dir", default=None,
                        help="compilers.arm.llvm.embedded 19.1.5 根目录")
    parser.add_argument("--cmsis-dir", default=None,
                        help="cmsis-toolbox 根目录")
    parser.add_argument("--keep-staging", action="store_true")
    args = parser.parse_args()
    repo = Path(__file__).resolve().parent.parent
    version = args.version or _configured_version(repo)
    out_dir = Path(args.out or repo / "dist" / "release").resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    tools_root = Path(args.tools_root or (
        Path(os.environ["IDF_TOOLS_PATH"]) / "tools" if os.environ.get("IDF_TOOLS_PATH")
        else Path(r"C:\Espressif\tools")))
    cmake_src = tools_root / "cmake" / CMAKE_VERSION
    ninja_src = tools_root / "ninja" / NINJA_VERSION / "ninja.exe"
    xtensa_src = tools_root / "xtensa-esp-elf" / XTENSA_VERSION / "xtensa-esp-elf"
    esptool_src = Path(args.esptool_dir) if args.esptool_dir else (
        repo.parent / "omni-backend" / "dist" / "esp" / "omni-esp-backend" / "sidecars" / "esptool")
    arm_gcc_src = Path(args.arm_gcc_dir or os.environ.get("OMNI_ARM_GCC_DIR") or
                       r"D:\ToolChain\Arm GNU Toolchain arm-none-eabi\14.2 rel1")
    if args.clang_dir:
        clang_src = Path(args.clang_dir)
    elif os.environ.get("OMNI_CLANG_DIR"):
        clang_src = Path(os.environ["OMNI_CLANG_DIR"])
    else:
        import glob
        found = sorted(glob.glob(os.path.join(os.path.expanduser("~"), ".vcpkg", "artifacts", "*",
                                              "compilers.arm.llvm.embedded", CLANG_VERSION)))
        clang_src = Path(found[-1]) if found else Path(
            r"C:\Users\Geehy\.vcpkg\artifacts\2139c4c6\compilers.arm.llvm.embedded\19.1.5")
    cmsis_src = Path(args.cmsis_dir or os.environ.get("OMNI_CMSIS_DIR") or
                     r"D:\ToolChain\cmsis-toolbox-windows-amd64")
    for label, src in (("cmake", cmake_src), ("ninja", ninja_src), ("xtensa-esp-elf", xtensa_src),
                       ("esptool sidecar", esptool_src / "esptool.exe"),
                       ("ARM GCC", arm_gcc_src / "bin" / "arm-none-eabi-gcc.exe"),
                       ("clang", clang_src / "bin" / "clang.exe"),
                       ("cmsis-toolbox", cmsis_src / "bin" / "cbuild.exe")):
        if not src.exists():
            print(f"missing {label}: {src}", file=sys.stderr)
            return 2
    output = out_dir / f"omni-offline-toolchain-{version}-win-x64.zst"
    staging = Path(tempfile.mkdtemp(prefix="omni-toolchain-build-"))
    try:
        root = staging / "omni-toolchain"
        root.mkdir()
        print("copying cmake...", flush=True)
        shutil.copytree(cmake_src, root / "cmake")
        print("copying ninja...", flush=True)
        (root / "ninja").mkdir()
        shutil.copy2(ninja_src, root / "ninja" / "ninja.exe")
        print("copying xtensa-esp-elf (this is large)...", flush=True)
        shutil.copytree(xtensa_src, root / "xtensa-esp-elf")
        print("copying esptool sidecar...", flush=True)
        shutil.copytree(esptool_src, root / "esptool")
        print("copying ARM GCC...", flush=True)
        shutil.copytree(arm_gcc_src, root / "gcc-arm-none-eabi" / ARM_GCC_VERSION)
        print("copying ARM clang/LLVM...", flush=True)
        shutil.copytree(clang_src, root / "llvm-embedded" / CLANG_VERSION)
        print("copying CMSIS-Toolbox...", flush=True)
        shutil.copytree(cmsis_src, root / "cmsis-toolbox" / CMSIS_VERSION)
        print("copying licenses...", flush=True)
        licenses = root / "licenses"
        _find_licenses(cmake_src, licenses, "cmake")
        _find_licenses(xtensa_src, licenses, "xtensa-esp-elf")
        _find_licenses(arm_gcc_src, licenses, "arm-gcc")
        _find_licenses(clang_src, licenses, "clang")
        _find_licenses(cmsis_src, licenses, "cmsis-toolbox")
        (licenses / "THIRD_PARTY_NOTICES.md").write_text(
            "# OMNI offline build toolchain bundle\n\n"
            f"- CMake {CMAKE_VERSION} (BSD-3-Clause)\n"
            f"- Ninja {NINJA_VERSION} (Apache-2.0)\n"
            f"- xtensa-esp-elf {XTENSA_VERSION} (GCC/binutils/newlib; GPL with runtime exceptions)\n\n"
            "- esptool 5.7.0 (GPL-2.0-or-later; standalone PyInstaller sidecar)\n\n"
            f"- Arm GNU Toolchain {ARM_GCC_VERSION} (GCC/binutils/newlib; GPL with runtime exceptions)\n"
            f"- LLVM/Clang {CLANG_VERSION} (Apache-2.0 with LLVM exceptions)\n"
            f"- CMSIS-Toolbox {CMSIS_VERSION} (Apache-2.0)\n\n"
            "These tools are separate executables copied from the Espressif IDF tool "
            "distribution. See accompanying license files and the upstream projects for "
            "source and license terms.\n",
            encoding="utf-8",
        )
        manifest = {
            "schema": 1,
            "kind": "toolchain",
            "version": version,
            "idfVersion": args.idf_version,
            "os": "win",
            "arch": "x64",
            "createdAt": datetime.now(timezone.utc).isoformat(),
            "tools": {
                "cmake": {"version": CMAKE_VERSION, "dir": "cmake",
                          "executable": "cmake/bin/cmake.exe"},
                "ninja": {"version": NINJA_VERSION, "dir": "ninja",
                          "executable": "ninja/ninja.exe"},
                "xtensa-esp-elf": {"version": XTENSA_VERSION, "dir": "xtensa-esp-elf",
                                   "executable": "xtensa-esp-elf/bin/xtensa-esp32s3-elf-gcc.exe"},
                "esptool": {"version": "5.7.0", "dir": "esptool",
                            "executable": "esptool/esptool.exe"},
                "arm-none-eabi-gcc": {"version": ARM_GCC_VERSION,
                                      "dir": f"gcc-arm-none-eabi/{ARM_GCC_VERSION}",
                                      "executable": f"gcc-arm-none-eabi/{ARM_GCC_VERSION}/bin/arm-none-eabi-gcc.exe"},
                "clang": {"version": CLANG_VERSION, "dir": f"llvm-embedded/{CLANG_VERSION}",
                          "executable": f"llvm-embedded/{CLANG_VERSION}/bin/clang.exe"},
                "cmsis-toolbox": {"version": CMSIS_VERSION, "dir": f"cmsis-toolbox/{CMSIS_VERSION}",
                                  "executable": f"cmsis-toolbox/{CMSIS_VERSION}/bin/cbuild.exe"},
            },
        }
        (root / "tool-manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        tar = shutil.which("tar")
        if not tar:
            print("tar not found", file=sys.stderr)
            return 2
        if output.exists():
            output.unlink()
        print(f"compressing with bsdtar --zstd -> {output}", flush=True)
        cmd = [tar, "--zstd", "-cf", str(output), "-C", str(staging), "omni-toolchain"]
        subprocess.check_call(cmd)
        if not output.is_file():
            print("archive was not created", file=sys.stderr)
            return 1
        print(f"built {output} ({output.stat().st_size / 1024 / 1024:.1f} MB)", flush=True)
        return 0
    finally:
        if args.keep_staging:
            print(f"staging kept: {staging}")
        else:
            shutil.rmtree(staging, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
