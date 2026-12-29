"""OMNI CLI（`omni`）

本包是独立项目（以 git submodule 形式挂在 OMNI Link 仓库的 `vendor/omni-cli/`），
内部按命令域组织：``core/`` 放公共能力，``domains/link``、``domains/bus``、
``domains/motor`` 放命令域，``local/`` 放本地工程命令；ESP 设备由统一
``probe`` / ``flash`` / ``debug`` 命令路由到独立 ``esp`` 后端。

旧的顶层模块导入路径（``omni_cli.client`` / ``omni_cli.settings`` 等）保留为
同一模块对象的兼容别名，便于已安装脚本和测试过渡；新代码直接 import core/domains。
"""

__version__ = "0.73.1"

# 离线发布制品版本（与 CLI 版本一起在本文件手工维护，构建脚本不再自动递增）
OFFLINE_BACKEND_VERSION = "0.2.1"
OFFLINE_TOOLCHAIN_VERSION = "0.1.0"

from .core import (  # noqa: E402
    autoinstall,
    client,
    context,
    cursors,
    formatting,
    options,
    runtime,
    settings,
    toolchain,
    util,
)

# Keep legacy module imports pointing at the audited core implementation (same
# module identity so monkeypatch-based tests remain effective).
import sys as _sys  # noqa: E402

_CORE_ALIASES = {
    "autoinstall": autoinstall,
    "client": client,
    "context": context,
    "cursors": cursors,
    "formatting": formatting,
    "options": options,
    "runtime": runtime,
    "settings": settings,
    "toolchain": toolchain,
    "util": util,
}
for _alias_name, _alias_module in _CORE_ALIASES.items():
    _sys.modules[f"{__name__}.{_alias_name}"] = _alias_module
    globals()[_alias_name] = _alias_module

del _alias_name, _alias_module
