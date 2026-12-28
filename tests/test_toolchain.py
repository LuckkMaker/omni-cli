"""`omni toolchain` 的离线回归测试（不需要构建工具，也不改用户环境）。

用法::

    cd python
    python test_toolchain.py
"""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
from pathlib import Path

PY_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PY_DIR)
from support import requires_backend  # noqa: E402

from omni_cli import toolchain

failures: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    if not cond:
        failures.append(name)
        print(f"FAIL {name} {detail}")


def _fake_exe(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    source = shutil.which("where") or shutil.which("true") or shutil.which("echo")
    if source:
        shutil.copyfile(source, path)
    else:
        path.write_bytes(b"")
    try:
        path.chmod(0o755)
    except OSError:
        pass


def test_xtensa_toolchain() -> None:
    """Xtensa GCC / size / esptool 来自 IDF_TOOLS_PATH，选最新版本并可覆盖。"""

    saved = dict(os.environ)
    saved_prepared = toolchain._PREPARED
    suffix = ".exe" if os.name == "nt" else ""

    def fake_xtensa(root: Path, version: str) -> Path:
        bin_dir = root / "tools" / "xtensa-esp-elf" / version / "xtensa-esp-elf" / "bin"
        for name in ("gcc", "size", "objcopy"):
            _fake_exe(bin_dir / f"xtensa-esp32s3-elf-{name}{suffix}")
        return bin_dir

    try:
        with tempfile.TemporaryDirectory(prefix="omni-idf-") as tmp:
            root = Path(tmp)
            old_bin = fake_xtensa(root, "esp-14.2.0_20251107")
            new_bin = fake_xtensa(root, "esp-15.2.0_20251204")
            scripts = "Scripts" if os.name == "nt" else "bin"
            esptool_old = root / "python_env" / "idf5.5_py3.11_env" / scripts / f"esptool{suffix}"
            esptool_new = root / "python_env" / "idf6.1_py3.11_env" / scripts / f"esptool{suffix}"
            _fake_exe(esptool_old)
            _fake_exe(esptool_new)
            os.environ["IDF_TOOLS_PATH"] = tmp
            os.environ.pop("OMNI_XTENSA_GCC", None)
            os.environ.pop("OMNI_ESPTOOL", None)
            toolchain._PREPARED = False

            gcc = toolchain.resolve_tool("xtensa-esp32s3-elf-gcc")
            check("xtensa.gcc.newest",
                  os.path.normcase(gcc or "") == os.path.normcase(str(new_bin / f"xtensa-esp32s3-elf-gcc{suffix}")),
                  str(gcc))
            size = toolchain.resolve_tool("xtensa-esp32s3-elf-size")
            check("xtensa.size.sibling",
                  os.path.normcase(size or "") == os.path.normcase(str(new_bin / f"xtensa-esp32s3-elf-size{suffix}")),
                  str(size))
            esptool = toolchain.resolve_tool("esptool")
            check("esptool.newest",
                  os.path.normcase(esptool or "") == os.path.normcase(str(esptool_new)), str(esptool))
            data = toolchain.describe()
            check("xtensa.describe.name", "xtensa-esp32s3-elf-gcc" in data["tools"], str(data["tools"].keys()))
            check("xtensa.describe.source", data["tools"]["xtensa-esp32s3-elf-gcc"]["source"] == "idf",
                  str(data["tools"].get("xtensa-esp32s3-elf-gcc")))
            check("esptool.describe.source", data["tools"]["esptool"]["source"] == "idf",
                  str(data["tools"].get("esptool")))

            # OMNI_XTENSA_GCC 指向旧工具链时，size/objcopy 也从同一 bin 目录取。
            os.environ["OMNI_XTENSA_GCC"] = str(old_bin / f"xtensa-esp32s3-elf-gcc{suffix}")
            check("xtensa.gcc.override",
                  os.path.normcase(toolchain.resolve_tool("xtensa-esp32s3-elf-gcc") or "")
                  == os.path.normcase(str(old_bin / f"xtensa-esp32s3-elf-gcc{suffix}")))
            check("xtensa.size.override",
                  os.path.normcase(toolchain.resolve_tool("xtensa-esp32s3-elf-size") or "")
                  == os.path.normcase(str(old_bin / f"xtensa-esp32s3-elf-size{suffix}")))
            # 也可以覆盖成 bin 目录。
            os.environ["OMNI_XTENSA_GCC"] = str(new_bin)
            check("xtensa.gcc.dir.override",
                  os.path.normcase(toolchain.resolve_tool("xtensa-esp32s3-elf-gcc") or "")
                  == os.path.normcase(str(new_bin / f"xtensa-esp32s3-elf-gcc{suffix}")))
            os.environ["OMNI_ESPTOOL"] = str(esptool_old)
            check("esptool.override",
                  os.path.normcase(toolchain.resolve_tool("esptool") or "") == os.path.normcase(str(esptool_old)))
    finally:
        os.environ.clear()
        os.environ.update(saved)
        toolchain._PREPARED = saved_prepared


def test_esptool_eim_layout() -> None:
    """ESP-IDF 6.x EIM python env: tools/python/<idf-version>/venv/Scripts/esptool.exe."""

    saved = dict(os.environ)
    saved_prepared = toolchain._PREPARED
    suffix = ".exe" if os.name == "nt" else ""
    scripts = "Scripts" if os.name == "nt" else "bin"
    try:
        with tempfile.TemporaryDirectory(prefix="omni-idf-eim-") as tmp:
            root = Path(tmp)
            esptool = root / "tools" / "python" / "v6.1.1" / "venv" / scripts / f"esptool{suffix}"
            _fake_exe(esptool)
            os.environ["IDF_TOOLS_PATH"] = tmp
            os.environ.pop("OMNI_ESPTOOL", None)
            toolchain._PREPARED = False
            found = toolchain.resolve_tool("esptool")
            check("esptool.eim.layout",
                  os.path.normcase(found or "") == os.path.normcase(str(esptool)),
                  str(found))
            data = toolchain.describe()
            check("esptool.eim.describe", data["tools"]["esptool"]["source"] == "idf",
                  str(data["tools"].get("esptool")))
    finally:
        os.environ.clear()
        os.environ.update(saved)
        toolchain._PREPARED = saved_prepared


def main() -> int:
    saved = dict(os.environ)
    saved_prepared = toolchain._PREPARED
    try:
        with tempfile.TemporaryDirectory(prefix="omni-tools-") as tmp:
            root = Path(tmp)
            cmake = root / "cmake" / "bin" / ("cmake.exe" if os.name == "nt" else "cmake")
            ninja = root / "ninja" / ("ninja.exe" if os.name == "nt" else "ninja")
            clang = root / "llvm-embedded" / "19.1.5" / "bin" / ("clang.exe" if os.name == "nt" else "clang")
            gcc_bin = root / "gcc-arm-none-eabi" / "14.2.1" / "bin"
            gcc = gcc_bin / ("arm-none-eabi-gcc.exe" if os.name == "nt" else "arm-none-eabi-gcc")
            for exe in (cmake, ninja, clang, gcc):
                _fake_exe(exe)

            os.environ["OMNI_TOOLS_DIR"] = tmp
            os.environ.pop("OMNI_CMAKE", None)
            toolchain._PREPARED = False

            roots = toolchain.prepare_environment()
            check("root", any(path == tmp for _kind, path in roots))
            # Windows 的 shutil.which 可能返回 PATHEXT 里的大写扩展名，按 normcase 比较。
            check("cmake.bundled",
                  os.path.normcase(toolchain.resolve_tool("cmake") or "") == os.path.normcase(str(cmake)))
            check("ninja.bundled",
                  os.path.normcase(toolchain.resolve_tool("ninja") or "") == os.path.normcase(str(ninja)))
            check("path.prepended", os.environ["PATH"].split(os.pathsep)[0] == str(cmake.parent))
            check("clang.env", os.environ.get("CLANG_TOOLCHAIN_19_1_5") == str(clang.parent))
            check("gcc.env", os.environ.get("GCC_TOOLCHAIN_14_2_1") == str(gcc_bin))

            data = toolchain.describe()
            check("describe.root", data["tools_root"] == tmp)
            # OMNI_TOOLS_DIR 在 describe 里标记为 env（显式目录），shared 才是独立安装器目录。
            check("describe.source", data["tools"]["cmake"]["source"] == "env")

            # 去掉显式目录，改用共享目录（OMNI_TOOLCHAIN_HOME）。
            os.environ.pop("OMNI_TOOLS_DIR", None)
            os.environ["OMNI_TOOLCHAIN_HOME"] = tmp
            toolchain._PREPARED = False
            shared = toolchain.describe()
            check("shared.root", shared["tools_root"] == tmp)
            check("shared.source", shared["tools"]["cmake"]["source"] == "shared")

            # 显式覆盖优先于内置目录。
            override = root / "override-cmake"
            _fake_exe(override)
            os.environ["OMNI_CMAKE"] = str(override)
            check("override",
                  os.path.normcase(toolchain.resolve_tool("cmake") or "") == os.path.normcase(str(override)))

        # 没有实际可执行文件时，describe 不把仅含 README 的 tools/ 当成已配置。
        saved_root = os.environ.pop("OMNI_TOOLS_DIR", None)
        os.environ["OMNI_TOOLS_DIR"] = str(Path(tempfile.gettempdir()) / "omni-tools-does-not-exist")
        os.environ.pop("OMNI_CMAKE", None)
        toolchain._PREPARED = False
        check("missing.root", toolchain.describe()["tools_root"] is None)
        if saved_root is not None:
            os.environ["OMNI_TOOLS_DIR"] = saved_root
    finally:
        os.environ.clear()
        os.environ.update(saved)
        toolchain._PREPARED = saved_prepared

    test_xtensa_toolchain()
    test_esptool_eim_layout()

    if failures:
        print(f"{len(failures)} toolchain test(s) failed: {', '.join(failures)}")
        return 1
    print("all toolchain tests passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
