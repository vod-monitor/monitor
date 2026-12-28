"""Fetch a public-only directory via Actions OIDC, before any site probes."""
import ipaddress
import json
import os
import re
import socket
import ssl
from http.client import HTTPConnection, HTTPException, HTTPSConnection
from pathlib import Path
from urllib.parse import urlencode, urlsplit

CACHE = Path("directory.json")
AUDIENCE = "urn:vod-monitor:monitor:sources:read"
HOST = r"(?:[a-zA-Z0-9][a-zA-Z0-9-]{0,62}\.)+[a-zA-Z]{2,63}"
API = re.compile(
    r"https?://" + HOST + r"/(?:api\.php/provide/vod/?|provide/vod/?|api/json\.php|inc/api\.php|api\.php)"
    r"|https://api\.xinlangapi\.com/xinlangapi\.php/provide/vod"
    r"|https://api\.juliang\.live/api/provide/vod/"
    r"|https://api\.1080zyku\.com/inc/api_mac10\.php"
)


# Older API responses and cached directories predate the editable category.
BOOTSTRAP_CATEGORIES = {
    (s["slug"], s["api"]): s["video_category"]
    for s in json.loads(Path(__file__).with_name("sources.json").read_text())
}


def validate(sources):
    if not isinstance(sources, list) or not 1 <= len(sources) <= 500:
        raise ValueError("invalid directory size")
    slugs, urls = set(), set()
    for item in sources:
        if not isinstance(item, dict) or item.keys() - {"slug", "api", "name", "tags", "intro", "sort_order", "video_category"}:
            raise ValueError("unexpected fields")
        slug, api, name, tags = (item[k] for k in ("slug", "api", "name", "tags"))
        item.setdefault("video_category", BOOTSTRAP_CATEGORIES.get((slug, api), "normal"))
        order = item.get("sort_order", 0)
        if (len(slug) > 64 or not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", slug) or slug in slugs
                or len(api) > 255 or not API.fullmatch(api) or api.lower() in urls
                or not isinstance(name, str) or not name.strip() or len(name) > 60
                or not isinstance(tags, list) or len(tags) > 12
                or any(not isinstance(t, str) or not t.strip() or len(t) > 24 for t in tags)
                or not isinstance(item.get("intro", ""), str) or len(item.get("intro", "")) > 500
                or item["video_category"] not in ("normal", "dark")
                or type(order) is not int or not 0 <= order <= 999999):
            raise ValueError("invalid public source")
        slugs.add(slug)
        urls.add(api.lower())
    return sources


def read_sources():
    return validate(json.loads(Path("sources.json").read_text()))


def public_connection(host, secure):
    """Resolve once and connect to that IP. Keep the hostname for Host, SNI and TLS."""
    port = 443 if secure else 80
    addresses = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    ips = [ipaddress.ip_address(addr[4][0]) for addr in addresses]
    if not ips or any(not ip.is_global or ip.is_multicast or ip.is_reserved for ip in ips):
        raise ValueError("blocked target")
    conn = (HTTPSConnection if secure else HTTPConnection)(host, timeout=10)
    conn.auto_open = False
    ips = sorted(ips, key=lambda address: address.version)[:2]
    for i, ip in enumerate(ips):
        try:
            sock = socket.create_connection((str(ip), port), timeout=10)
            break
        except OSError:
            if i == len(ips) - 1:
                raise
    conn.sock = ssl.create_default_context().wrap_socket(sock, server_hostname=host) if secure else sock
    return conn


def authenticated_json(url, bearer):
    parsed = urlsplit(url)
    if parsed.scheme != "https" or not re.fullmatch(HOST, parsed.netloc):
        raise ValueError("invalid HTTPS endpoint")
    conn = public_connection(parsed.hostname, True)
    try:
        conn.request("GET", parsed.path + ("?" + parsed.query if parsed.query else ""),
                     headers={"Authorization": "Bearer " + bearer, "Accept": "application/json"})
        response = conn.getresponse()
        if response.status != 200:
            raise HTTPException(f"HTTP {response.status}")
        body = response.read(1048577)
        if len(body) > 1048576:
            raise ValueError("directory too large")
        return json.loads(body)
    finally:
        conn.close()


def fetch_directory(endpoint):
    if not re.fullmatch("https://" + HOST + "/api/v1/monitor/sources", endpoint):
        raise ValueError("invalid endpoint")
    issuer = os.environ["ACTIONS_ID_TOKEN_REQUEST_URL"]
    url = issuer + ("&" if "?" in issuer else "?") + urlencode({"audience": AUDIENCE})
    identity = authenticated_json(url, os.environ["ACTIONS_ID_TOKEN_REQUEST_TOKEN"])
    print("Actions OIDC identity acquired")
    data = authenticated_json(endpoint, identity["value"])
    print("Read-only directory request succeeded")
    return validate(data["sources"])


def select_sources(production, preview):
    if production or preview:
        try:
            rows = fetch_directory(production or preview)
            if production:
                print("OIDC production directory accepted")
                return rows
            # A test deployment may only confirm the already public bootstrap data.
            original = read_sources()
            expected = [dict(row, intro="", sort_order=i*10) for i, row in enumerate(original, 1)]
            if rows != expected:
                raise ValueError("preview differs")
            print("OIDC preview verified against the public directory")
            return rows
        except (OSError, HTTPException, ValueError, KeyError, TypeError, RecursionError):
            print("::warning::Directory unavailable or invalid. Keeping previous public data.")
    if CACHE.exists():
        return validate(json.loads(CACHE.read_text()))
    if production:
        raise SystemExit("No verified directory cache. Keeping previous Pages deployment.")
    return read_sources()


if __name__ == "__main__":
    sources = select_sources(os.getenv("MONITOR_SOURCES_URL"), os.getenv("MONITOR_PREVIEW_URL"))
    CACHE.write_text(json.dumps(sources, ensure_ascii=False))
