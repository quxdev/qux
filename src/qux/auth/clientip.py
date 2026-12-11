"""The address of the client making a request, as far as it can be trusted."""

import ipaddress

from django.conf import settings
from django.http import HttpRequest


def client_ip(request: HttpRequest) -> str:
    """Return the client address, trusting ``X-Forwarded-For`` only as configured.

    ``QUX_TRUSTED_PROXY_COUNT`` (default 0) is the number of proxies you operate in
    front of the app. With 0 the header is ignored and ``REMOTE_ADDR`` is used. With
    N, the Nth entry from the right is used: each trusted proxy appends the address
    it saw, so entries left of that point are client-supplied.
    """
    remote = request.META.get("REMOTE_ADDR", "")
    count = getattr(settings, "QUX_TRUSTED_PROXY_COUNT", 0)
    if count > 0:
        hops = [
            h.strip() for h in request.META.get("HTTP_X_FORWARDED_FOR", "").split(",") if h.strip()
        ]
        if len(hops) >= count:
            return hops[-count]
    return remote


def recorded_ip(request: HttpRequest) -> str | None:
    """Return ``client_ip`` if it is a real address, else None, for storing in a database.

    A trusted proxy hop can still hold ``unknown`` or ``1.2.3.4:5678``, which an
    address column rejects; the request must not fail because of it.
    """
    try:
        return str(ipaddress.ip_address(client_ip(request)))
    except ValueError:
        return None
