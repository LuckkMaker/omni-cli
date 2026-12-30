"""Motor command domain placeholder (service ``motor``).

Commands stay out of this step until the motor application is ready; the
service identity and discovery paths are already registered for ``backend``.
"""

SERVICE = "motor"
COMMANDS: tuple[str, ...] = ()


def add_parsers(sub) -> None:
    return None
