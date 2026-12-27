"""构建命令：build（本地执行，不经过后端）。

等价于手工执行：

    cmake -S <project> -B <project>/build/<board>/<COMPILER>/<buildtype> -G Ninja \\
          -DOMNI_WORKSPACE_DIR=<repo> -DOMNI_BOARD=<board> -DOMNI_COMPILER=<compiler> \\
          -DCMAKE_TOOLCHAIN_FILE=<omni>/cmake/toolchains/<compiler>.cmake \\
          -DCMAKE_BUILD_TYPE=<buildtype>
    cmake --build <build-dir>
"""

from __future__ import annotations

import json
import os
import re
import sys

from ..core import context
from ..builder.footprint import build_report, format_report, report_kinds
from ..builder.report import BuildReporter
from ..builder.runner import (
    BUILD_TYPES,
    COMPILERS,
    DEFAULT_BUILD_TYPE,
    DEFAULT_COMPILER,
    _cli_base,
    build_directory,
    map_file,
    run_build,
    runner_argv,
)
from ..builder.stack import (
    analyze as analyze_stack,
    analysis_cmake_args,
    format_report as format_stack,
    split_stack_target,
)
from ..core.context import ProjectError
from ..core.formatting import Palette, color_enabled
from ..core.options import config_parser


def add_parser(sub):
    p = sub.add_parser(
        "build",
        parents=[config_parser()],
        help="配置并构建工程（CMake + Ninja；本地执行）",
    )
    p.add_argument("-c", "--compiler", default=DEFAULT_COMPILER, choices=COMPILERS,
                   help=f"编译器（默认 {DEFAULT_COMPILER}；ac6 / gcc / clang / xtensa 提供工具链文件）")
    p.add_argument("--build-type", dest="build_type", default=DEFAULT_BUILD_TYPE,
                   choices=BUILD_TYPES, help=f"构建类型（默认 {DEFAULT_BUILD_TYPE}）")
    p.add_argument("--cmake", action="store_true", default=False,
                   help="强制重新执行 CMake 配置（默认构建目录已存在时跳过）")
    p.add_argument("--clean", action="store_true", default=False,
                   help="先删除该上下文的构建目录")
    p.add_argument("--configure-only", action="store_true", default=False,
                   help="只做 CMake 配置，不编译")
    p.add_argument("-t", "--target", default=None, metavar="TARGET",
                   help="size | clean | flash | run | rom-report | ram-report | footprint | "
                        "stack-report | export | menuconfig | <cmake target>；flash/run 构建后调用 runner；"
                        "rom/ram-report/footprint 构建后按符号打印体积；stack-report 构建后"
                        "分析栈深度（可逗号组合，如 stack-report,rom-report）；"
                        "menuconfig 需交互终端，改动写回配置后重新 configure")
    p.add_argument("--stack-size", dest="stack_size", type=int, default=None, metavar="BYTES",
                   help="栈分析：覆盖主栈容量（默认从 map/内存区域读取）")
    p.add_argument("--stack-root", dest="stack_roots", action="append", default=None,
                   metavar="NAME", help="栈分析：追加根函数（可重复）")
    p.add_argument("--stack-task", dest="stack_tasks", action="append", default=None,
                   metavar="NAME=BYTES", help="栈分析：给任务入口指定栈容量（可重复）")
    p.add_argument("--stack-top", dest="stack_top", type=int, default=20, metavar="N",
                   help="栈分析：函数帧显示条数（默认 20）")
    p.add_argument("--runner-arg", dest="runner_args", action="append", default=None,
                   metavar="ARG", help="额外传给 runner（omni flash program）的参数（可重复）")
    p.add_argument("-o", "--cmake-arg", dest="cmake_args", action="append", default=None,
                   metavar="ARG", help="额外传给 cmake 配置的参数（可重复）")
    p.add_argument("-j", "--jobs", type=int, default=None, metavar="N",
                   help="并行编译任务数（默认交给 Ninja）")
    p.add_argument("-v", "--verbose", action="store_true", default=False,
                   help="打印完整命令（默认只显示缩写）并保留 cmake 全部输出")
    p.add_argument("--color", choices=("auto", "always", "never"), default="auto",
                   help="彩色输出（默认 auto：TTY 下开启；NO_COLOR 可关闭）")
    p.set_defaults(func=_run(_build))


def _run(handler):
    def _wrapped(args):
        try:
            return handler(args) or 0
        except ProjectError as exc:
            return _error(args, str(exc), exc.code)
        except OSError as exc:
            return _error(args, f"file/process operation failed: {exc}", 1)
        except KeyboardInterrupt:
            return _error(args, "已中断", 1)
        except Exception as exc:  # 防止未格式化的 traceback
            return _error(args, f"{type(exc).__name__}: {exc}", 1)

    return _wrapped


def _error(args, message: str, code: int) -> int:
    if not getattr(args, "quiet", False):
        if getattr(args, "json_", False):
            print(json.dumps(
                {"success": False, "exit_code": code, "error": message},
                ensure_ascii=False,
                indent=2,
            ))
        else:
            print(f"Error: {message}", file=sys.stderr)
    return code


def _build(args) -> int:
    ctx = context.resolve_context(
        project_dir=args.project_dir,
        omni_root=args.omni_root,
        target=args.board,
    )
    quiet = getattr(args, "quiet", False) or getattr(args, "json_", False)
    build_dir = build_directory(ctx.project_dir, ctx.target or "", args.compiler,
                                args.build_type)
    reporter = BuildReporter(
        Palette(color_enabled(getattr(args, "color", "auto"))),
        quiet=quiet,
        verbose=args.verbose,
        project_dir=ctx.project_dir,
        build_dir=build_dir,
        root=ctx.repo_root,
    )
    reporter.header(
        os.path.basename(os.path.normpath(ctx.project_dir)),
        ctx.target or "?",
        args.compiler,
        args.build_type,
    )
    if args.verbose and not quiet:
        reporter.info(f"omni root: {ctx.omni_root}")
        reporter.info("omni CLI : " + " ".join(_cli_base()))
    if args.target == "menuconfig":
        return _run_menuconfig(args, ctx, reporter, quiet)

    # 体积/栈报告只是"构建完再分析"，不交给 cmake/ninja 当目标。
    stack_requested, rest_target = split_stack_target(args.target)
    footprints = report_kinds(rest_target)
    if stack_requested and rest_target in ("flash", "run"):
        raise ProjectError(
            f"-t {args.target}：stack-report 不能与 flash/run 组合", code=2)
    if stack_requested and args.configure_only:
        raise ProjectError(
            "stack-report 需要实际构建，不能与 --configure-only 组合", code=2)
    if stack_requested and args.compiler in ("ac5", "xtensa"):
        raise ProjectError(
            f"stack-report 暂不支持 {args.compiler}（请用 ac6 / gcc / clang）", code=2)
    if not stack_requested and any((args.stack_size, args.stack_roots,
                                    args.stack_tasks, args.stack_top != 20)):
        raise ProjectError(
            "--stack-size/--stack-root/--stack-task/--stack-top 只在 "
            "-t stack-report 时有效", code=2)
    if stack_requested and args.stack_size is not None and args.stack_size <= 0:
        raise ProjectError("--stack-size 必须是正整数", code=2)
    if stack_requested and args.stack_top <= 0:
        raise ProjectError("--stack-top 必须是正整数", code=2)
    task_sizes = _task_sizes(args.stack_tasks) if stack_requested else {}

    if stack_requested:
        build_target = rest_target if (rest_target and not footprints) else None
    else:
        build_target = None if footprints else args.target

    stack_args, stack_needs_configure = ([], False)
    if stack_requested:
        stack_args, stack_needs_configure = analysis_cmake_args(
            args.compiler,
            build_dir,
            fresh=args.clean or rest_target == "clean",
            cmake_args=args.cmake_args,
        )
    cmake_args = list(args.cmake_args or []) + stack_args

    result = run_build(
        project_dir=ctx.project_dir,
        omni_root=ctx.omni_root,
        board=ctx.target,
        compiler=args.compiler,
        build_type=args.build_type,
        clean=args.clean,
        force_configure=args.cmake or stack_needs_configure,
        configure_only=args.configure_only,
        target=build_target,
        jobs=args.jobs,
        cmake_args=cmake_args,
        verbose=args.verbose,
        stream_build=not quiet,
        stream=None if quiet else reporter.line,
        on_start=None if quiet else reporter.phase,
        log=reporter.info,
    )
    payload = {"board": ctx.target, **result.as_dict()}

    if not result.success:
        if getattr(args, "quiet", False):
            return result.exit_code
        if getattr(args, "json_", False):
            print(json.dumps(payload, ensure_ascii=False, indent=2))
            return result.exit_code
        # 日志已经逐行实时打印过；这里只给结论，不再把整份日志重打一遍。
        reporter.failure(result, phase=result.failed_phase or "build")
        return result.exit_code

    if not getattr(args, "quiet", False) and not getattr(args, "json_", False):
        reporter.success(result, configure_only=args.configure_only)

    if footprints:
        elf = result.artifacts.get("omni.axf") or result.artifacts.get("omni.elf")
        if not elf:
            raise ProjectError(
                f"-t {args.target} 需要 omni.axf 或 omni.elf，但构建产物里没有", code=1)
        payload["footprint"] = {kind: build_report(elf, kind) for kind in footprints}
        if not getattr(args, "quiet", False) and not getattr(args, "json_", False):
            for kind in footprints:
                for line in format_report(payload["footprint"][kind]):
                    reporter.info(line)
                reporter.info("")

    if stack_requested:
        elf = result.artifacts.get("omni.axf") or result.artifacts.get("omni.elf")
        if not elf:
            raise ProjectError(
                f"-t {args.target} 需要 omni.axf 或 omni.elf，但构建产物里没有", code=1)
        map_path = (result.artifacts.get("omni.axf.map")
                    or result.artifacts.get("omni.elf.map")
                    or os.path.join(build_dir, map_file(args.compiler)))
        report = analyze_stack(
            args.compiler,
            build_dir=build_dir,
            elf_path=elf,
            map_path=map_path,
            regions=result.memory_regions,
            capacity=args.stack_size,
            roots=args.stack_roots or (),
            task_sizes=task_sizes,
            top=args.stack_top,
        )
        payload["stack"] = report.as_dict()
        if not getattr(args, "quiet", False) and not getattr(args, "json_", False):
            for line in format_stack(report, top=args.stack_top):
                reporter.info(line)
            reporter.info("")

    # runner 目标（flash / run）：构建完成后调用 omni flash program。
    if result.runner:
        # AC6 产物是 omni.axf，GCC/CLANG 是 omni.elf；两种都接受。
        elf = result.artifacts.get("omni.axf") or result.artifacts.get("omni.elf")
        if not elf:
            raise ProjectError(
                f"目标 '{result.runner}' 需要 omni.axf 或 omni.elf，但构建产物里没有", code=1
            )
        argv = runner_argv(result.runner, elf, args.runner_args)
        payload["runner_command"] = argv
        if not quiet:
            reporter.info(f"runner: {' '.join(argv)}")
        rc = _run_runner(argv, quiet=quiet, verbose=args.verbose, log=reporter.info)
        payload["runner_exit_code"] = rc
        payload["success"] = rc == 0
        payload["exit_code"] = rc
        if getattr(args, "json_", False):
            print(json.dumps(payload, ensure_ascii=False, indent=2))
        return rc

    if getattr(args, "json_", False):
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


def _ninja_has_target(build_dir: str, target: str) -> bool:
    try:
        with open(os.path.join(build_dir, "build.ninja"), encoding="utf-8",
                  errors="replace") as handle:
            text = handle.read()
    except OSError:
        return False
    return re.search(rf"^build {re.escape(target)}(?::|\s)", text, re.MULTILINE) is not None


def _run_menuconfig(args, ctx, reporter, quiet: bool) -> int:
    """Run the CMake menuconfig target iff interactive, then reconfigure."""

    if getattr(args, "json_", False) or getattr(args, "quiet", False):
        raise ProjectError("menuconfig 是交互式命令，不支持 --json / --quiet", code=2)
    if args.configure_only:
        raise ProjectError("-t menuconfig 不能与 --configure-only 组合", code=2)
    if any((args.stack_size, args.stack_roots, args.stack_tasks, args.stack_top != 20)):
        raise ProjectError(
            "--stack-size/--stack-root/--stack-task/--stack-top 只在 "
            "-t stack-report 时有效", code=2)
    interactive = (sys.stdin.isatty()
                   or os.environ.get("OMNI_MENUCONFIG_INTERACTIVE") == "1")
    if not interactive:
        raise ProjectError(
            "menuconfig 需要交互式终端，请在 PowerShell/CMD 中运行；"
            "CI 请直接编辑 prj.conf 或 <board>_defconfig 后运行 omni build。",
            code=2,
        )

    common = dict(
        project_dir=ctx.project_dir,
        omni_root=ctx.omni_root,
        board=ctx.target,
        compiler=args.compiler,
        build_type=args.build_type,
        jobs=args.jobs,
        cmake_args=list(args.cmake_args or []),
        verbose=args.verbose,
        stream_build=not quiet,
        stream=None if quiet else reporter.line,
        on_start=None if quiet else reporter.phase,
        log=reporter.info,
    )
    preflight = run_build(
        clean=args.clean,
        force_configure=args.cmake,
        configure_only=True,
        target=None,
        **common,
    )
    if not preflight.success:
        reporter.failure(preflight, phase=preflight.failed_phase or "configure")
        return preflight.exit_code
    build_dir = preflight.build_dir
    if not _ninja_has_target(build_dir, "menuconfig"):
        raise ProjectError(
            "当前工程的 CMake 未提供 menuconfig target；请确认工程使用 "
            "omni_bootstrap() 且 omni-embedded 已更新后重新 configure。",
            code=1,
        )

    env = os.environ.copy()
    env["OMNI_MENUCONFIG_INTERACTIVE"] = "1"
    result = run_build(
        clean=False,
        force_configure=False,
        configure_only=False,
        target="menuconfig",
        env=env,
        **common,
    )
    if not result.success:
        reporter.failure(result, phase=result.failed_phase or "build")
        return result.exit_code

    # The target only edits Kconfig fragments and .config; rerun CMake configure
    # so generated headers, cache symbols and devicetree tables match again.
    reconfigured = run_build(
        clean=False,
        force_configure=True,
        configure_only=True,
        target=None,
        **common,
    )
    if not reconfigured.success:
        reporter.failure(reconfigured, phase=reconfigured.failed_phase or "configure")
        return reconfigured.exit_code
    result.configured = True
    result.configure_seconds += reconfigured.configure_seconds
    result.log.extend(reconfigured.log)
    reporter.success(result, configure_only=True)
    reporter.info("menuconfig: 改动已写回配置并重新 configure")
    return 0


def _task_sizes(items) -> dict:
    """把 ``--stack-task name=bytes`` 解析成 {name: bytes}。"""

    sizes: dict = {}
    for item in items or []:
        name, sep, value = str(item).partition("=")
        name = name.strip()
        if not sep or not name:
            raise ProjectError(f"--stack-task 需要 NAME=BYTES，收到 '{item}'", code=2)
        try:
            size = int(value.strip(), 0)
        except ValueError as exc:
            raise ProjectError(f"--stack-task '{item}' 的字节数不是整数", code=2) from exc
        if size <= 0:
            raise ProjectError(f"--stack-task '{item}' 的字节数必须是正整数", code=2)
        sizes[name] = size
    return sizes


def _run_runner(argv: list, *, quiet: bool, verbose: bool, log) -> int:
    """执行 runner 命令（omni flash program ...），输出透传或按需捕获。"""

    import subprocess

    if not quiet:
        log(f"$ {' '.join(argv)}")
    try:
        if quiet:
            proc = subprocess.run(
                argv, capture_output=True, text=True, encoding="utf-8", errors="replace"
            )
        else:
            proc = subprocess.run(argv)
    except OSError as exc:
        raise ProjectError(f"runner 执行失败: {argv[0]}: {exc}", code=1) from exc
    return proc.returncode
