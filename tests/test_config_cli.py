"""`omni config` 移除后的迁移提示与 `build -t menuconfig` 门禁（纯离线）。"""

from __future__ import annotations

import contextlib
import io
import os
import subprocess
import sys
import tempfile
from pathlib import Path

PY_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PY_DIR)

from omni_cli import cli  # noqa: E402

failures: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    if not cond:
        failures.append(name)
    print(f"  {'PASS' if cond else 'FAIL'}  {name}" + (f"  ({detail})" if detail and not cond else ""))


def run_main(argv: list[str]) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = cli.main(argv)
    return code, out.getvalue(), err.getvalue()


def test_help_hides_config() -> None:
    print("== 1. 顶层帮助不再出现 config ==")
    parser = cli.build_parser()
    text = parser.format_help()
    check("帮助无 config 命令行", "\n    config " not in text, text)
    check("Project Build 仍有 build/toolchain",
          "\n    build " in text and "\n    toolchain " in text, text)
    check("分类不含 config",
          all("config" not in names for _, names in cli.COMMAND_CATEGORIES),
          str(cli.COMMAND_CATEGORIES))
    try:
        with contextlib.redirect_stderr(io.StringIO()):
            parser.parse_args(["config", "generate"])
    except SystemExit as exc:
        check("argparse 不认识 config", exc.code == 2, str(exc.code))
    else:
        check("argparse 不认识 config", False)


def test_legacy_migration_messages() -> None:
    print("== 2. 旧 config 命令给出迁移提示并退出 2 ==")
    cases = {
        "generate": ["config", "generate", "-b", "x"],
        "bsp": ["config", "bsp", "-b", "x"],
        "sync-keil": ["config", "sync-keil"],
        "menuconfig": ["config", "menuconfig", "-b", "x"],
        "bare": ["config"],
    }
    for name, argv in cases.items():
        code, out, err = run_main(argv)
        check(f"{name}: exit 2", code == 2, f"{code} {out} {err}")
        check(f"{name}: stderr 提示", "已移除" in err and "omni build" in err, err)
        check(f"{name}: 不写 stdout", out == "", out)

    _, _, err = run_main(["config", "bsp"])
    check("bsp: 指向 configure 自动生成", "自动生成" in err, err)
    _, _, err = run_main(["config", "sync-keil"])
    check("sync-keil: 指向 -t export", "-t export" in err, err)
    _, _, err = run_main(["config", "menuconfig"])
    check("menuconfig: 指向 -t menuconfig", "-t menuconfig" in err, err)
    _, _, err = run_main(["config", "generate", "--sync-keil"])
    check("generate --sync-keil: 覆盖两个迁移目标",
          "omni build" in err and "-t export" in err, err)
    _, _, err = run_main(["config", "unknown"])
    check("未知 config 子命令同样给出迁移", "已移除" in err, err)


def test_build_menuconfig_parser_and_target_probe() -> None:
    print("== 3. build -t menuconfig 与 ninja target 探测 ==")
    from omni_cli.commands.build import _ninja_has_target

    parser = cli.build_parser()
    args = parser.parse_args(["build", "-b", "stm32g474re", "-t", "menuconfig"])
    check("parser 接收 -t menuconfig", args.target == "menuconfig" and args.board == "stm32g474re",
          str(args))
    with tempfile.TemporaryDirectory() as tmp:
        ninja = Path(tmp) / "build.ninja"
        ninja.write_text(
            "build menuconfig: CUSTOM_COMMAND\n"
            "build export: CUSTOM_COMMAND\n",
            encoding="utf-8",
        )
        check("发现 menuconfig target", _ninja_has_target(tmp, "menuconfig"))
        check("不误认 menuconfig-extra", not _ninja_has_target(tmp, "menuconfig-extra"))
        ninja.write_text("build export: CUSTOM_COMMAND\n", encoding="utf-8")
        check("缺失 target 返回 False", not _ninja_has_target(tmp, "menuconfig"))
        check("无 build.ninja 返回 False", not _ninja_has_target(tmp + "-missing", "menuconfig"))


def test_menuconfig_non_interactive() -> None:
    print("== 4. build -t menuconfig 非交互明确退出 2 ==")
    repo = Path(__file__).resolve().parents[1]
    workspace = repo.parent / "omni-embedded"
    if not (workspace / "omni" / "cmake" / "omni.cmake").is_file():
        print("skip non-interactive build test (omni-embedded workspace not found)")
        return
    env = os.environ.copy()
    env.pop("OMNI_MENUCONFIG_INTERACTIVE", None)
    env.pop("OMNI_MENUCONFIG_COMMAND", None)
    result = subprocess.run(
        [sys.executable, "-B", "-m", "omni_cli", "build",
         "-b", "stm32g474re", "--project-dir",
         str(workspace / "examples" / "basic" / "template"), "-t", "menuconfig"],
        cwd=repo, input="", text=True, capture_output=True, env=env,
        encoding="utf-8", errors="replace",
    )
    check("非交互 exit 2", result.returncode == 2,
          f"{result.returncode}: {result.stdout} {result.stderr}")
    check("给出交互终端提示", "交互式终端" in result.stderr, result.stderr)

    result = subprocess.run(
        [sys.executable, "-B", "-m", "omni_cli", "build",
         "-b", "stm32g474re", "--project-dir",
         str(workspace / "examples" / "basic" / "template"),
         "-t", "menuconfig", "--json"],
        cwd=repo, input="", text=True, capture_output=True, env=env,
        encoding="utf-8", errors="replace",
    )
    check("--json 被拒绝且仍为 JSON", result.returncode == 2
          and '"success": false' in result.stdout, result.stdout + result.stderr)


def test_deleted_implementation_has_no_importers() -> None:
    print("== 5. 旧实现已删除且没有残留引用 ==")
    repo = Path(__file__).resolve().parents[1]
    check("omni_cli/config 已删除", not (repo / "omni_cli" / "config").exists())
    check("commands/config.py 已删除", not (repo / "omni_cli" / "commands" / "config.py").exists())
    offenders = []
    for path in (repo / "omni_cli").rglob("*.py"):
        text = path.read_text(encoding="utf-8", errors="replace")
        if any(token in text for token in
               ("from ..config", "from .config", "from . import config", "omni_cli.config")):
            offenders.append(str(path.relative_to(repo)))
    check("没有残留 config 包引用", not offenders, str(offenders))


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")
        except (AttributeError, OSError, ValueError):
            pass
    test_help_hides_config()
    test_legacy_migration_messages()
    test_build_menuconfig_parser_and_target_probe()
    test_menuconfig_non_interactive()
    test_deleted_implementation_has_no_importers()
    if failures:
        print(f"{len(failures)} failure(s): {', '.join(failures)}")
        return 1
    print("all config migration tests passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
