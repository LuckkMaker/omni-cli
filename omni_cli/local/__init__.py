"""Local project commands (no backend connection)."""

from . import boards, build, modules, toolchain

MODULES = (
    ("boards", boards),
    ("build", build),
    ("modules", modules),
    ("toolchain", toolchain),
)
COMMANDS = tuple(name for name, _module in MODULES)


def add_parsers(sub) -> None:
    for _name, module in MODULES:
        module.add_parser(sub)
