"""查看/安装构建工具链：共享 tool store、环境变量覆盖与 PATH 回退。"""

import argparse
import json
import sys

from ..core import toolchain, toolchain_bundles


def add_parser(sub):
    p = sub.add_parser("toolchain", help="显示 cmake/ninja/编译器/工具的解析来源")
    p.add_argument("--json", dest="json_", action="store_true", help="输出 JSON（供脚本/CI 消费）")
    p.set_defaults(func=_run)
    tp = p.add_subparsers(dest="toolchain_sub", metavar="<sub>")
    sp = tp.add_parser("install", help="安装离线工具链归档（.zst / .zip / 目录）")
    sp.add_argument("path", metavar="ARCHIVE", help="工具链离线归档")
    sp.add_argument("--force", action="store_true", default=False,
                    help="允许替换已安装工具链版本")
    sp.add_argument("--json", dest="json_", action="store_true", default=argparse.SUPPRESS,
                    help="输出 JSON（供脚本/CI 消费）")
    sp.set_defaults(func=_install)


def _install(args) -> int:
    stream = sys.stderr if args.json_ else sys.stdout
    def progress(message: str) -> None:
        print(f"[toolchain] {message}", file=stream, flush=True)
    try:
        result = toolchain_bundles.install_archive(args.path, force=args.force,
                                                   progress=progress)
    except toolchain_bundles.ToolchainBundleError as exc:
        print(f"错误: {exc}")
        return 1
    # In the same process (tests/embedded use) let the next describe/prepare
    # see the newly installed shared tool root.
    toolchain._PREPARED = False
    if args.json_:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(f"工具链已安装: {result['version']}  ->  {result['store']}")
        for name in result["dirs"]:
            print(f"  {name}")
    return 0


def _run(args) -> int:
    data = toolchain.describe()
    if args.json_:
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return 0

    roots = data.get("roots") or []
    if roots:
        for item in roots:
            print(f"root  {item.get('kind', '-'):<8} {item.get('path', '')}")
    else:
        print("root  (没有工具目录，全部使用系统 PATH)")
    print(f"shared {data.get('shared_root', '-')}")
    for name, info in data["tools"].items():
        path = info.get("path") or "-"
        print(f"  {name:<20} {info.get('source', '-'):<8} {path}")
    return 0
