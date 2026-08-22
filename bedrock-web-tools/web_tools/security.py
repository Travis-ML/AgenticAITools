"""URL validation, SSRF protection, redirect policy, and domain filtering.

This module is the local replacement for Claude Code's ``claude.ai/api/web/
domain_info`` preflight. That endpoint is a hosted allow/deny service; on
Bedrock (and on any locked-down corporate network) it is frequently
unreachable, which makes native WebFetch fail with DomainCheckFailedError.

Instead of calling out, we enforce policy locally:

  * the same syntactic URL checks native WebFetch performs (``ax5``)
  * SSRF protection by resolving the hostname and rejecting private,
    loopback, link-local, and cloud-metadata addresses
  * operator-supplied allow/deny lists
  * the same-host redirect predicate (``rx5``)
"""

from __future__ import annotations

import ipaddress
import socket
from dataclasses import dataclass
from urllib.parse import urlparse, urlunparse


class URLValidationError(ValueError):
    """Raised when a URL fails syntactic validation."""


class DomainBlockedError(PermissionError):
    """Raised when policy forbids fetching a URL."""


# Cloud instance-metadata endpoints. Reaching these from a fetch tool is the
# canonical SSRF escalation, so they are blocked even if the operator has
# allowed private addresses.
METADATA_HOSTS = frozenset(
    {
        "169.254.169.254",
        "fd00:ec2::254",
        "metadata.google.internal",
        "metadata.goog",
    }
)


def validate_url_syntax(url: str) -> None:
    """Mirror of native WebFetch's ``ax5`` pre-validation.

    Native returns a bare ``Invalid URL`` error; we raise with the reason so the
    agent gets an actionable message (per Anthropic's tool-writing guidance).
    """
    from .config import MAX_URL_LENGTH

    if not url or not url.strip():
        raise URLValidationError("Error: Invalid URL. The URL is empty.")

    if len(url) > MAX_URL_LENGTH:
        raise URLValidationError(
            f'Error: Invalid URL "{url[:120]}...". URLs must be at most '
            f"{MAX_URL_LENGTH} characters; this one is {len(url)}."
        )

    try:
        parsed = urlparse(url)
    except Exception as exc:  # pragma: no cover - urlparse is very permissive
        raise URLValidationError(
            f'Error: Invalid URL "{url}". The URL provided could not be parsed.'
        ) from exc

    if parsed.scheme not in ("http", "https"):
        raise URLValidationError(
            f'Error: Invalid URL "{url}". Only http and https URLs can be '
            f'fetched; got scheme "{parsed.scheme or "(none)"}".'
        )

    if parsed.username or parsed.password:
        raise URLValidationError(
            f'Error: Invalid URL "{url}". URLs containing credentials '
            "(user:password@host) are rejected. Use an authenticated MCP tool "
            "or the gh CLI for private resources."
        )

    hostname = parsed.hostname
    if not hostname:
        raise URLValidationError(
            f'Error: Invalid URL "{url}". The URL provided could not be parsed.'
        )

    # Native requires at least two dot-separated labels, which rejects bare
    # hostnames like "localhost" or "intranet".
    if len(hostname.split(".")) < 2 and not _is_ip_literal(hostname):
        raise URLValidationError(
            f'Error: Invalid URL "{url}". The hostname "{hostname}" is not a '
            "fully-qualified domain name."
        )


def _is_ip_literal(host: str) -> bool:
    try:
        ipaddress.ip_address(host.strip("[]"))
        return True
    except ValueError:
        return False


def upgrade_to_https(url: str) -> str:
    """HTTP URLs are automatically upgraded to HTTPS, as native does."""
    parsed = urlparse(url)
    if parsed.scheme == "http":
        parsed = parsed._replace(scheme="https")
        # Drop an explicit :80 that would now be wrong for https.
        if parsed.port == 80:
            netloc = parsed.hostname or ""
            if ":" in netloc:
                netloc = f"[{netloc}]"
            parsed = parsed._replace(netloc=netloc)
        return urlunparse(parsed)
    return url


def _normalize_domain(entry: str) -> tuple[str, str]:
    """Split a filter entry into (host, path_prefix).

    Matches the server-side web_search/web_fetch convention where an entry may
    be a bare domain (``example.com``) or a domain with a path prefix
    (``example.com/blog``). A scheme, if present, is ignored.
    """
    entry = entry.strip().lower()
    for prefix in ("https://", "http://"):
        if entry.startswith(prefix):
            entry = entry[len(prefix) :]
    entry = entry.lstrip("*.").lstrip(".")
    if "/" in entry:
        host, _, path = entry.partition("/")
        return host, "/" + path
    return entry, ""


def domain_matches(url: str, entry: str) -> bool:
    """True if ``url`` falls under the filter ``entry``.

    Subdomains match their parent: ``docs.example.com`` matches ``example.com``.
    """
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    path = parsed.path or "/"
    ent_host, ent_path = _normalize_domain(entry)
    if not ent_host:
        return False
    if host != ent_host and not host.endswith("." + ent_host):
        return False
    if ent_path and not path.startswith(ent_path):
        return False
    return True


def filter_by_domains(
    urls: list[str],
    allowed: list[str] | None,
    blocked: list[str] | None,
) -> list[bool]:
    """Return a keep/drop mask for ``urls``."""
    mask = []
    for url in urls:
        keep = True
        if allowed:
            keep = any(domain_matches(url, a) for a in allowed)
        if keep and blocked:
            keep = not any(domain_matches(url, b) for b in blocked)
        mask.append(keep)
    return mask


def resolve_addresses(hostname: str) -> list[ipaddress._BaseAddress]:
    """Resolve every A/AAAA record for ``hostname``."""
    if _is_ip_literal(hostname):
        return [ipaddress.ip_address(hostname.strip("[]"))]
    try:
        infos = socket.getaddrinfo(hostname, None, proto=socket.IPPROTO_TCP)
    except socket.gaierror as exc:
        raise DomainBlockedError(
            f"Claude Code is unable to fetch from {hostname}: DNS resolution "
            f"failed ({exc.strerror or exc})."
        ) from exc
    out = []
    for info in infos:
        addr = info[4][0]
        try:
            out.append(ipaddress.ip_address(addr))
        except ValueError:
            continue
    return out


def _address_is_forbidden(addr: ipaddress._BaseAddress) -> str | None:
    if addr.is_loopback:
        return "loopback"
    if addr.is_private:
        return "private"
    if addr.is_link_local:
        return "link-local"
    if addr.is_multicast:
        return "multicast"
    if addr.is_reserved:
        return "reserved"
    if addr.is_unspecified:
        return "unspecified"
    return None


@dataclass
class DomainPolicy:
    """Local stand-in for the claude.ai domain_info safety preflight."""

    allowed: list[str]
    blocked: list[str]
    allow_private: bool

    def check(self, url: str) -> None:
        """Raise DomainBlockedError if ``url`` may not be fetched."""
        parsed = urlparse(url)
        hostname = (parsed.hostname or "").lower()

        if hostname in METADATA_HOSTS:
            raise DomainBlockedError(
                f"Claude Code is unable to fetch from {hostname}: cloud "
                "instance-metadata endpoints are always blocked."
            )

        if self.allowed and not any(domain_matches(url, a) for a in self.allowed):
            raise DomainBlockedError(
                f"Claude Code is unable to fetch from {hostname}: the host is "
                "not in WEB_TOOLS_ALLOWED_DOMAINS."
            )

        if self.blocked and any(domain_matches(url, b) for b in self.blocked):
            raise DomainBlockedError(
                f"Claude Code is unable to fetch from {hostname}: the host is "
                "in WEB_TOOLS_BLOCKED_DOMAINS."
            )

        if self.allow_private:
            return

        for addr in resolve_addresses(hostname):
            reason = _address_is_forbidden(addr)
            if reason:
                raise DomainBlockedError(
                    f"Claude Code is unable to fetch from {hostname}: it "
                    f"resolves to a {reason} address ({addr}). Set "
                    "WEB_TOOLS_ALLOW_PRIVATE_ADDRESSES=1 to permit this."
                )
            if str(addr) in METADATA_HOSTS:
                raise DomainBlockedError(
                    f"Claude Code is unable to fetch from {hostname}: it "
                    "resolves to a cloud instance-metadata address."
                )


def _strip_www(hostname: str) -> str:
    return hostname[4:] if hostname.startswith("www.") else hostname


def is_same_host_redirect(current: str, target: str) -> bool:
    """Faithful port of native WebFetch's ``rx5`` predicate.

    Same-host redirects are followed transparently. Anything else is surfaced
    to the agent as a REDIRECT DETECTED message so it can decide whether to
    follow, which is a deliberate prompt-injection guard.
    """
    try:
        cur = urlparse(current)
        nxt = urlparse(target)
    except Exception:
        return False
    if nxt.scheme != cur.scheme:
        return False
    if nxt.port != cur.port:
        return False
    if nxt.username or nxt.password:
        return False
    cur_host = _strip_www((cur.hostname or "").lower())
    nxt_host = _strip_www((nxt.hostname or "").lower())
    if not cur_host or not nxt_host:
        return False
    return cur_host == nxt_host
