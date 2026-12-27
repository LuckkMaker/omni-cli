"""ESP32-S3 USB Serial/JTAG command domain (backend service ``esp``)."""

from . import commands

SERVICE = "esp"
COMMANDS = ("esp",)


def add_parsers(sub) -> None:
    commands.add_parser(sub)
    sub.choices["esp"].set_defaults(domain_service=SERVICE)
