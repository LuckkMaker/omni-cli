"""兼容旧导入路径的薄别名包。

真实命令模块已迁移到 ``omni_cli.domains.link`` / ``omni_cli.domains.bus`` /
``omni_cli.local``，共享模块在 ``omni_cli.core``。这里只把旧模块名映射到同一
模块对象，不复制实现；新代码不要从这里 import。
"""

import sys as _sys

from ..core import backend, stream as _stream
from ..domains.bus import net, serial, usb
from ..domains.esp import commands as esp
from ..domains.link import (
    commander,
    debug,
    device,
    file,
    flash,
    monitor,
    pack,
    probe,
    rtt,
    rtos,
    system,
    target,
    tool,
)
from ..local import boards, build, modules, toolchain

_ALIASES = {
    "backend": backend,
    "boards": boards,
    "build": build,
    "commander": commander,
    "debug": debug,
    "device": device,
    "esp": esp,
    "file": file,
    "flash": flash,
    "monitor": monitor,
    "modules": modules,
    "net": net,
    "pack": pack,
    "probe": probe,
    "rtt": rtt,
    "rtos": rtos,
    "serial": serial,
    "system": system,
    "target": target,
    "tool": tool,
    "toolchain": toolchain,
    "usb": usb,
    "_stream": _stream,
}
for _alias_name, _alias_module in _ALIASES.items():
    globals()[_alias_name] = _alias_module
    _sys.modules[f"{__name__}.{_alias_name}"] = _alias_module

# 历史顺序快照，仅供外部检查；CLI 新注册路径不再依赖它。
_MODULES = tuple(_ALIASES[name] for name in (
    "backend", "boards", "build", "commander", "debug", "device", "file", "esp",
    "flash", "monitor", "modules", "net", "pack", "probe", "rtt", "rtos",
    "serial", "system", "target", "tool", "toolchain", "usb",
))


def add_all_parsers(sub) -> None:
    """Legacy entry: register current backend/link/bus/local parsers."""
    from ..domains import bus, link
    from ..local import add_parsers as add_local_parsers

    backend.add_parser(sub)
    link.add_parsers(sub)
    bus.add_parsers(sub)
    add_local_parsers(sub)


__all__ = tuple(_ALIASES)
