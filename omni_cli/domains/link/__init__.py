"""ARM probe/flash/debug command domain (backend service ``link``)."""

from . import (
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

SERVICE = "link"

# ``system`` is a cross-service query: its default is link, but --service may
# select another backend without violating a fixed domain route.
MODULES = (
    ("commander", commander),
    ("debug", debug),
    ("device", device),
    ("file", file),
    ("flash", flash),
    ("monitor", monitor),
    ("pack", pack),
    ("probe", probe),
    ("rtt", rtt),
    ("rtos", rtos),
    ("system", system),
    ("target", target),
    ("tool", tool),
)

COMMANDS = tuple(name for name, _module in MODULES)


def add_parsers(sub) -> None:
    for name, module in MODULES:
        module.add_parser(sub)
        if name != "system":
            sub.choices[name].set_defaults(domain_service=SERVICE)
