"""Only official sources: the domain allowlist (Implementation task 2.8; EdgeCase SRC-04, INJ-07).

Subdomains count (files.hdfcfund.com, portal.amfiindia.com). A look-alike such as hdfcfund.com.evil.io or
nothdfcfund.com does not. Plain http is refused.
"""

from __future__ import annotations

from urllib.parse import urlparse

ALLOWED_DOMAINS = (
    "hdfcfund.com",
    "amfiindia.com",
    "sebi.gov.in",
    "groww.in",
    "mutualfundssahihai.com",
)


def is_allowed_host(host: str | None) -> bool:
    if not host:
        return False
    host = host.lower().rstrip(".")
    return any(host == domain or host.endswith("." + domain) for domain in ALLOWED_DOMAINS)


def is_allowed_url(url: str) -> bool:
    """True for an https URL whose host is an allowed domain or one of its subdomains."""
    try:
        parsed = urlparse(url.strip())
    except ValueError:
        return False
    return parsed.scheme == "https" and is_allowed_host(parsed.hostname)
