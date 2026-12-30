"""Command domains grouped by backend service.

Domain modules only import from ``omni_cli.core`` and their own package;
they do not import another domain's business modules.
"""

DOMAINS = ("link", "bus", "esp", "motor")
