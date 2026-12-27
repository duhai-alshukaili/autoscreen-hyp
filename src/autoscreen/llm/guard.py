"""Hard stops that keep applicant data on the university's network. There is no override."""

from __future__ import annotations

import ipaddress
import socket
from collections.abc import Mapping
from typing import Any
from urllib.parse import urlsplit

# Listed here rather than using is_private, which also covers ranges that are not a local network.
LOCAL_NETWORKS = tuple(
    ipaddress.ip_network(n)
    for n in ("127.0.0.0/8", "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "::1/128", "fc00::/7")
)


class OllamaSetupError(RuntimeError):
    """The server or its models may not, or cannot, be used. Stops the run."""


def _is_local(text: str) -> bool:
    address = ipaddress.ip_address(text.split("%")[0])
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped:
        address = address.ipv4_mapped
    return any(address in network for network in LOCAL_NETWORKS)


def check_address(base_url: str) -> None:
    """Refuse a server unless every address its name resolves to is loopback or private."""
    parts = urlsplit(base_url)
    if not parts.hostname:
        raise OllamaSetupError("ollama.base_url has no host name")
    try:
        found = socket.getaddrinfo(parts.hostname, parts.port, type=socket.SOCK_STREAM)
    except OSError as error:
        raise OllamaSetupError(f"cannot resolve the server name {parts.hostname}") from error
    addresses = sorted({str(info[4][0]) for info in found})
    if not addresses or not all(_is_local(a) for a in addresses):
        raise OllamaSetupError(
            f"{parts.hostname} is not on the local network; applicant pages may only go to a "
            "loopback or private address"
        )


def check_not_cloud(name: str, info: Mapping[str, Any]) -> None:
    """Refuse a model that Ollama would run elsewhere. ``info`` is its tags or show entry."""
    if name.casefold().endswith("cloud") or info.get("remote_host") or info.get("remote_model"):
        raise OllamaSetupError(f"{name} is an Ollama cloud model; only local models are allowed")
