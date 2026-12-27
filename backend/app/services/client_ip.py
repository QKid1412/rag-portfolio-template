"""Which visitor a request comes from, for the rate limits and the AI allowance.

`X-Forwarded-For` can't be trusted on its own: a visitor can send one, and
most proxies add to it instead of replacing it, so the first address in it may
be made up. Where the host's proxy provides a header visitors can't set, that
header is used instead (CLIENT_IP_HEADER). Otherwise it is the address Uvicorn
worked out (see deployment-guide.md → "Behind a reverse proxy").
"""

from __future__ import annotations

import ipaddress

from fastapi import Request

from app.config import settings


def client_address(request: Request) -> str:
    """The visitor's address; an IPv6 one as its /64 network.

    One household or server usually has a whole /64 to pick addresses from, so
    counting single IPv6 addresses would limit nobody.
    """
    header = settings.client_ip_header_name
    candidate = request.headers.get(header, "") if header else ""
    fallback = request.client.host if request.client else "unknown"
    for value in (candidate, fallback):
        try:
            address = ipaddress.ip_address(value.strip())
        except ValueError:
            continue
        if address.version == 6:
            if address.ipv4_mapped:
                return str(address.ipv4_mapped)
            network = ipaddress.ip_network((int(address), 64), strict=False)
            return str(network.network_address)
        return str(address)
    return fallback
