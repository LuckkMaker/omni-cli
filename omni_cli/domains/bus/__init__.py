"""Serial/network/USB command domain (backend service ``bus``)."""

from . import net, serial, usb

SERVICE = "bus"
MODULES = (
    ("net", net),
    ("serial", serial),
    ("usb", usb),
)
COMMANDS = tuple(name for name, _module in MODULES)


def add_parsers(sub) -> None:
    for name, module in MODULES:
        module.add_parser(sub)
        sub.choices[name].set_defaults(domain_service=SERVICE)
