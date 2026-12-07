"""Safe downloads from the internet (pictures, music search).

  * https only, also after a redirect (no downgrade to http, no file:/ftp:)
  * never this PC or the local network: a site (or a redirect) pointing at 127.0.0.1, 192.168.x.x, 10.x.x.x... is refused,
    so a web answer can't make VinciEdit talk to the Resolve bridge or a router
  * a size limit and a timeout on every read
"""
import ipaddress
import socket
import urllib.error
import urllib.parse
import urllib.request

MAX_REDIRECTS = 5


def _public(host):
    """True if every address the host name resolves to is a public internet address."""
    try:
        infos = socket.getaddrinfo(host, 443, proto=socket.IPPROTO_TCP)
    except OSError:
        raise ValueError(f"can't find {host}")
    for info in infos:
        ip = ipaddress.ip_address(info[4][0].split("%")[0])
        if getattr(ip, "ipv4_mapped", None):
            ip = ip.ipv4_mapped
        if not ip.is_global or ip.is_multicast:
            return False
    return True


def check(url):
    u = urllib.parse.urlsplit(str(url))
    if u.scheme != "https" or not u.hostname:
        raise ValueError("not an https address")
    if u.username or u.password:
        raise ValueError("addresses with a user name are refused")
    if not _public(u.hostname):
        raise ValueError(f"{u.hostname} is not on the public internet")
    return url


class _Redirect(urllib.request.HTTPRedirectHandler):
    max_redirections = MAX_REDIRECTS

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        check(urllib.parse.urljoin(req.full_url, newurl))      # same rules for every hop
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_opener = urllib.request.build_opener(_Redirect())


def get(url, headers=None, timeout=30, limit=25 * 1024 * 1024):
    """The body of an https GET, at most `limit` bytes (ValueError if bigger)."""
    req = urllib.request.Request(check(url), headers=headers or {})
    with _opener.open(req, timeout=timeout) as r:
        data = r.read(limit + 1)
    if len(data) > limit:
        raise ValueError("too big")
    return data


class NoRedirect(urllib.request.HTTPRedirectHandler):
    """For requests that carry a secret (the AI key): never follow a redirect anywhere."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise urllib.error.HTTPError(req.full_url, code, "redirect refused", headers, fp)
