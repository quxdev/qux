"""Where a sign-in flow may send the browser next."""

from django.http import HttpRequest
from django.utils.http import url_has_allowed_host_and_scheme


def safe_next(request: HttpRequest, default: str | None = None) -> str | None:
    """Return the request's ``next`` if it is a same-host target, else ``default``.

    Absolute URLs to other hosts, protocol-relative ``//host`` and non-http schemes
    all fall back to ``default``.
    """
    candidate = request.GET.get("next") or request.POST.get("next")
    if candidate and url_has_allowed_host_and_scheme(
        candidate,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        return candidate
    return default
