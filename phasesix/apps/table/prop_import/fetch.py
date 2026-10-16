"""Fetching from the free 3D sites without opening the server to SSRF.

Every request is https only, goes to a host on the caller's allowlist and is
refused when the host resolves to a private, loopback, link-local or other
non-public address. Redirects are followed by hand, so every hop is checked
the same way. Bodies are streamed against a size cap and an overall deadline.
API keys travel in headers only; error messages name the URL, never headers.

The address check runs before the connection, and requests resolves the name
again when it connects. That leaves a short window for DNS rebinding, which
the host allowlist (fixed public CDNs, or the one host an admin typed) keeps
small.
"""

import ipaddress
import json
import socket
import time
from urllib.parse import urljoin, urlsplit

import requests
from django.utils.translation import gettext as _

USER_AGENT = "PhaseSix table prop importer (https://phasesix.org)"
MAX_REDIRECTS = 5
CONNECT_TIMEOUT = 5
READ_TIMEOUT = 20
# The whole download, however slowly the bytes trickle in.
DEADLINE_SECONDS = 90
MAX_JSON_BYTES = 4 * 1024 * 1024
CHUNK = 64 * 1024


class FetchError(Exception):
    """A request the importer refused or that failed; the message is for the admin."""


def host_allowed(host, hosts):
    """``hosts`` holds names (``api.poly.pizza``) and suffixes (``.sketchfab.com``);
    ``None`` allows every host (a direct link the admin typed)."""
    if hosts is None:
        return True
    for allowed in hosts:
        if allowed.startswith("."):
            if host.endswith(allowed) or host == allowed[1:]:
                return True
        elif host == allowed:
            return True
    return False


def check_public(host):
    """Raise unless every address ``host`` resolves to is a public one."""
    try:
        infos = socket.getaddrinfo(host, 443, proto=socket.IPPROTO_TCP)
    except (socket.gaierror, UnicodeError):
        raise FetchError(_("Unknown host: %(host)s") % {"host": host}) from None
    for info in infos:
        address = ipaddress.ip_address(info[4][0].split("%", 1)[0])
        if not address.is_global or address.is_multicast:
            raise FetchError(_("%(host)s is not a public address.") % {"host": host})


def check_url(url, hosts):
    parts = urlsplit(url)
    if parts.scheme != "https":
        raise FetchError(_("Only https links can be imported: %(url)s") % {"url": url})
    host = (parts.hostname or "").rstrip(".").lower()
    if not host or parts.username or parts.password:
        raise FetchError(_("Not a valid link: %(url)s") % {"url": url})
    if parts.port not in (None, 443):
        raise FetchError(
            _("Only the standard https port is allowed: %(url)s") % {"url": url}
        )
    if not host_allowed(host, hosts):
        raise FetchError(_("Downloads from %(host)s are not allowed.") % {"host": host})
    check_public(host)


def fetch(url, hosts, max_bytes, headers=None):
    """The body of ``url`` as bytes, after all checks; follows up to 5 redirects."""
    headers = {"User-Agent": USER_AGENT, **(headers or {})}
    deadline = time.monotonic() + DEADLINE_SECONDS
    for _hop in range(MAX_REDIRECTS + 1):
        check_url(url, hosts)
        try:
            response = requests.get(
                url,
                headers=headers,
                stream=True,
                allow_redirects=False,
                timeout=(CONNECT_TIMEOUT, READ_TIMEOUT),
            )
        except requests.RequestException as error:
            raise FetchError(
                _("Could not load %(url)s (%(error)s).")
                % {"url": url, "error": type(error).__name__}
            ) from None
        with response:
            if response.is_redirect:
                location = response.headers.get("Location", "")
                url = urljoin(url, location)
                # An API key is meant for the API host, not wherever it points to.
                headers = {"User-Agent": USER_AGENT}
                continue
            if response.status_code != 200:
                raise FetchError(
                    _("%(url)s answered with status %(status)s.")
                    % {"url": url, "status": response.status_code}
                )
            return _read(response, url, max_bytes, deadline)
    raise FetchError(_("Too many redirects: %(url)s") % {"url": url})


def _read(response, url, max_bytes, deadline):
    too_big = FetchError(
        _("%(url)s is larger than %(size)s MB.")
        % {"url": url, "size": round(max_bytes / 1024 / 1024, 1)}
    )
    length = response.headers.get("Content-Length")
    if length and length.isdigit() and int(length) > max_bytes:
        raise too_big
    body = bytearray()
    for chunk in response.iter_content(CHUNK):
        body += chunk
        if len(body) > max_bytes:
            raise too_big
        if time.monotonic() > deadline:
            raise FetchError(_("Loading %(url)s took too long.") % {"url": url})
    return bytes(body)


def fetch_json(url, hosts, headers=None):
    body = fetch(url, hosts, MAX_JSON_BYTES, headers=headers)
    try:
        return json.loads(body)
    except ValueError:
        raise FetchError(_("%(url)s sent no valid JSON.") % {"url": url}) from None
