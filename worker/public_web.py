"""Bounded public web search and retrieval using only Python's standard library."""
from __future__ import annotations

import hashlib
import html
import ipaddress
import json
import socket
from datetime import datetime, timezone
from html.parser import HTMLParser
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode, urljoin, urlsplit
from urllib.request import (
    HTTPSHandler, HTTPRedirectHandler, ProxyHandler, Request, build_opener,
)

ALLOWED_HOSTS = frozenset({"en.wikipedia.org", "www.gov.uk"})
MAX_RESPONSE_BYTES = 512_000
MAX_TEXT_CHARS = 12_000
TIMEOUT_SECONDS = 10


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class _TextExtractor(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.title_parts = []
        self.in_title = False
        self.skip_depth = 0

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style", "noscript", "svg"}:
            self.skip_depth += 1
        elif tag == "title":
            self.in_title = True

    def handle_endtag(self, tag):
        if tag in {"script", "style", "noscript", "svg"} and self.skip_depth:
            self.skip_depth -= 1
        elif tag == "title":
            self.in_title = False

    def handle_data(self, data):
        value = " ".join(data.split())
        if not value or self.skip_depth:
            return
        (self.title_parts if self.in_title else self.parts).append(value)


def _validate_url(url):
    if not isinstance(url, str) or len(url) > 2048:
        raise ValueError("URL must be a string no longer than 2048 characters")
    parsed = urlsplit(url)
    host = (parsed.hostname or "").lower().rstrip(".")
    if parsed.scheme != "https" or host not in ALLOWED_HOSTS:
        raise ValueError("Only HTTPS URLs from en.wikipedia.org and www.gov.uk are allowed")
    if parsed.username or parsed.password or parsed.port not in (None, 443):
        raise ValueError("URL credentials and non-standard ports are not allowed")
    try:
        addresses = {entry[4][0] for entry in socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)}
    except OSError as exc:
        raise ValueError("Approved source host could not be resolved") from exc
    if not addresses or any(not ipaddress.ip_address(item).is_global for item in addresses):
        raise ValueError("Approved source host did not resolve exclusively to public IP addresses")
    return url


def _request(url, *, accept="text/html, text/plain, application/json"):
    _validate_url(url)
    opener = build_opener(ProxyHandler({}), _NoRedirect(), HTTPSHandler())
    request = Request(url, headers={
        "User-Agent": "OSSIN-PublicResearch/0.1",
        "Accept": accept,
    })
    try:
        with opener.open(request, timeout=TIMEOUT_SECONDS) as response:
            if response.status != 200:
                raise ValueError(f"Source returned HTTP {response.status}")
            if response.geturl() != url:
                raise ValueError("Source URL changed; redirects are not followed")
            content_type = response.headers.get("Content-Type", "").lower()
            body = response.read(MAX_RESPONSE_BYTES + 1)
            if len(body) > MAX_RESPONSE_BYTES:
                raise ValueError("Source response exceeds the 512 KB limit")
            return body, content_type
    except HTTPError as exc:
        if 300 <= exc.code < 400:
            raise ValueError("Source redirects are not followed") from None
        raise ValueError(f"Source returned HTTP {exc.code}") from None
    except URLError as exc:
        raise ValueError("Could not retrieve approved public source") from exc


def fetch_public_pages(urls):
    if not isinstance(urls, list) or not 1 <= len(urls) <= 3:
        raise ValueError("Provide between 1 and 3 source URLs")
    pages, provenance = [], []
    for url in urls:
        body, content_type = _request(url)
        if not (content_type.startswith("text/html") or content_type.startswith("text/plain")):
            raise ValueError("Only HTML and plain-text sources are supported")
        charset = "utf-8"
        decoded = body.decode(charset, errors="replace")
        if content_type.startswith("text/html"):
            parser = _TextExtractor()
            parser.feed(decoded)
            title = " ".join(parser.title_parts)[:300]
            text = " ".join(parser.parts)
        else:
            title, text = "", decoded
        pages.append({
            "url": url,
            "title": title,
            "text": text[:MAX_TEXT_CHARS],
            "truncated": len(text) > MAX_TEXT_CHARS,
        })
        provenance.append({
            "source_url": url,
            "collected_at": datetime.now(timezone.utc).isoformat(),
            "content_type": content_type,
            "sha256": hashlib.sha256(body).hexdigest(),
        })
    return {"pages": pages, "_provenance": provenance}


def _gov_result_url(link):
    if not isinstance(link, str) or not link:
        return None
    candidate = urljoin("https://www.gov.uk", link)
    parsed = urlsplit(candidate)
    if parsed.scheme != "https" or parsed.hostname != "www.gov.uk":
        return None
    if parsed.username or parsed.password or parsed.port not in (None, 443):
        return None
    return candidate


def search_public_sources(query, limit=5):
    if not isinstance(query, str):
        raise ValueError("Search query must be text")
    query = " ".join(query.split())
    if not query or len(query) > 300:
        raise ValueError("Search query must contain 1 to 300 characters")
    if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= 10:
        raise ValueError("Result limit must be between 1 and 10")

    providers = [
        ("wikipedia", "https://en.wikipedia.org/w/api.php", {
            "action": "query", "list": "search", "srsearch": query,
            "srlimit": str(limit), "format": "json", "utf8": "1",
        }),
        ("gov_uk", "https://www.gov.uk/api/search.json", {"q": query, "count": str(limit)}),
    ]
    results, provenance = [], []
    for provider, endpoint, params in providers:
        url = endpoint + "?" + urlencode(params)
        body, content_type = _request(url, accept="application/json")
        if "application/json" not in content_type:
            raise ValueError("Search provider did not return JSON")
        try:
            data = json.loads(body)
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise ValueError("Search provider returned invalid JSON") from None
        if not isinstance(data, dict):
            raise ValueError("Search provider returned an invalid response")
        provenance.append({
            "provider": provider,
            "source_url": endpoint,
            "collected_at": datetime.now(timezone.utc).isoformat(),
            "sha256": hashlib.sha256(body).hexdigest(),
        })
        if provider == "wikipedia":
            entries = data.get("query", {}).get("search", [])
            for entry in entries:
                if not isinstance(entry, dict) or not isinstance(entry.get("title"), str):
                    continue
                title = entry["title"]
                results.append({
                    "provider": provider,
                    "title": title[:300],
                    "url": "https://en.wikipedia.org/wiki/" + quote(title.replace(" ", "_"), safe="()_"),
                    "snippet": html.unescape(str(entry.get("snippet", "")))[:1000],
                })
        else:
            for entry in data.get("results", []):
                if not isinstance(entry, dict):
                    continue
                url = _gov_result_url(entry.get("link"))
                title = entry.get("title")
                if not url or not isinstance(title, str) or not title:
                    continue
                results.append({
                    "provider": provider,
                    "title": title[:300],
                    "url": url,
                    "snippet": str(entry.get("description", ""))[:1000],
                })
    return {"query": query, "results": results[:limit * 2], "_provenance": provenance}
