"""Cross-service channel discovery for unified CLI commands.

The CLI keeps the M27 backend split (``link`` for ARM probes, ``esp`` for ESP
USB Serial/JTAG devices).  Unified commands such as ``probe list`` and
``flash`` aggregate the channel descriptors from both services so callers can
select a target by ``--uid``/``--port`` without knowing which service owns it.
"""

from __future__ import annotations


class SelectionError(Exception):
    """A target could not be selected unambiguously for a unified command."""


def normalize_esp_channel(channel: dict) -> dict:
    """Turn an esp channel descriptor into the probe-like unified shape."""
    uid = channel.get("uid")
    entry = dict(channel)
    entry.update({
        "uid": uid,
        "vendor": channel.get("vendor") or "Espressif",
        "product": channel.get("display_name") or channel.get("product")
                   or "USB JTAG/serial debug unit",
        "serial": channel.get("serial") or channel.get("port") or "",
        "state": channel.get("state") or "connected",
        "kind": channel.get("kind") or "esp-usb-serial-jtag",
        "is_esp": True,
        "backend": "esp",
    })
    entry.setdefault("display_name", entry["product"])
    entry.setdefault("capabilities", [])
    return entry


def collect_channels(clients: dict, *, refresh: bool = False) -> tuple[list[dict], list[tuple[str, str]]]:
    """Return ``(channels, errors)`` from the available link/esp clients.

    Each entry carries ``backend`` = ``"link"`` or ``"esp"``.  A failing
    service does not hide channels from the other one; its error is returned
    separately so callers can surface a warning.
    """
    channels: list[dict] = []
    errors: list[tuple[str, str]] = []

    link = clients.get("link")
    if link is not None:
        path = "/api/probes?refresh=true" if refresh else "/api/probes"
        try:
            data = link.get(path)
        except Exception as exc:  # noqa: BLE001 - reported as a channel error
            errors.append(("link", str(exc)))
        else:
            for probe in (data.get("probes") or []) if isinstance(data, dict) else []:
                if not isinstance(probe, dict):
                    continue
                # link 1.0 no longer exposes ESP channels; skip defensively.
                if probe.get("is_esp"):
                    continue
                entry = dict(probe)
                entry["backend"] = "link"
                entry.setdefault("kind", "pyocd-probe")
                channels.append(entry)

    esp = clients.get("esp")
    if esp is not None:
        try:
            data = esp.get("/api/esp/channels")
        except Exception as exc:  # noqa: BLE001
            errors.append(("esp", str(exc)))
        else:
            for channel in (data.get("channels") or []) if isinstance(data, dict) else []:
                if isinstance(channel, dict) and channel.get("uid"):
                    channels.append(normalize_esp_channel(channel))

    return channels, errors


def _describe(channels: list[dict]) -> str:
    lines = []
    for ch in channels:
        label = ch.get("display_name") or ch.get("product") or ""
        port = f" ({ch.get('port')})" if ch.get("port") else ""
        lines.append(f"  --uid {ch.get('uid')}  [{ch.get('backend')}] {label}{port}".rstrip())
    return "\n".join(lines)


def select_channel(clients: dict, *, uid: str | None = None,
                   port: str | None = None) -> dict:
    """Select one channel for a state-changing unified command.

    Returns ``{"backend", "uid", "channel"}``.  ``uid`` is ``None`` for the
    legacy link-only case without an explicit selector so the existing ARM
    resolution (unique connected probe / detailed multi-probe error) stays
    untouched.
    """
    channels, errors = collect_channels(clients)

    if uid:
        matches = [ch for ch in channels
                   if str(ch.get("uid", "")).lower() == str(uid).lower()]
        if not matches:
            raise SelectionError(
                f"未发现 uid={uid} 的设备/通道；请用 `omni probe list` 查看")
        if len(matches) > 1:
            raise SelectionError(f"uid={uid} 匹配到多个通道：\n{_describe(matches)}")
        chosen = matches[0]
        return {"backend": chosen["backend"], "uid": chosen["uid"], "channel": chosen}

    if port:
        matches = [ch for ch in channels
                   if ch.get("port") and str(ch["port"]).lower() == str(port).lower()]
        if not matches:
            raise SelectionError(
                f"未发现串口 {port} 对应的 ESP 通道（ARM 探针没有 --port 语义）；"
                "请用 `omni probe list` 查看")
        if len(matches) > 1:
            raise SelectionError(f"串口 {port} 匹配到多个通道：\n{_describe(matches)}")
        chosen = matches[0]
        return {"backend": chosen["backend"], "uid": chosen["uid"], "channel": chosen}

    link_channels = [ch for ch in channels if ch.get("backend") == "link"]
    esp_channels = [ch for ch in channels if ch.get("backend") == "esp"]

    if link_channels and esp_channels:
        raise SelectionError(
            "同时发现 ARM 探针与 ESP 通道，请用 --uid（或 ESP 的 --port）指定目标：\n"
            + _describe(link_channels + esp_channels))
    if link_channels:
        # Keep old ARM behaviour: uid None lets require_uid() pick the unique
        # connected probe or print its detailed multi-probe message.
        return {"backend": "link", "uid": None, "channel": None}
    if esp_channels:
        if len(esp_channels) == 1:
            chosen = esp_channels[0]
            return {"backend": "esp", "uid": chosen["uid"], "channel": chosen}
        raise SelectionError(
            "发现多个 ESP 通道，请用 --uid 或 --port 指定：\n" + _describe(esp_channels))

    if errors:
        details = "\n".join(f"  [{svc}] {msg}" for svc, msg in errors)
        raise SelectionError(f"未发现可用的 ARM 探针或 ESP 通道：\n{details}")
    raise SelectionError("未发现已连接的 ARM 探针或 ESP 通道")


def merged_probes(clients: dict, *, refresh: bool = False) -> tuple[dict, list[tuple[str, str]]]:
    """Build the unified ``probe list`` payload (probe-like objects)."""
    channels, errors = collect_channels(clients, refresh=refresh)
    return {"probes": channels}, errors
