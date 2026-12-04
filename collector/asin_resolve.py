"""Resolve DealNews outbound links to the Amazon product page they lead to.

DealNews' RSS carries no ASIN: each item points at a DealNews page whose "Buy Now
at Amazon" button goes through a per-deal redirect
(``https://www.dealnews.com/lw/click.html?20,2,{article_id}``). Following that
redirect one hop at a time (without downloading the Amazon page) gives us the
amazon.com/dp/{ASIN} URL behind the deal, so every card can offer a direct
"view on Amazon" button instead of a search link.

Resolutions are cached in ``data/asin_cache.json`` so a 30-minute collection cycle
only looks up the deals it has not seen before.
"""

from __future__ import annotations

import json
import os
import re
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Iterable, List, Optional, Tuple
from urllib.parse import parse_qs, unquote, urljoin, urlparse

import normalize

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/122.0 Safari/537.36"
)
CLICK_URL = "https://www.dealnews.com/lw/click.html?20,2,{article_id}"

_ARTICLE_ID = re.compile(r"/(\d{6,})\.html")
_SCRIPT_URL = re.compile(
    r"(?:location\.replace\(|location(?:\.href)?\s*=|window\.location\s*=)\s*['\"]([^'\"]+)['\"]",
    re.I,
)
_META_REFRESH = re.compile(r"http-equiv=['\"]refresh['\"][^>]*url=([^'\"'>\s]+)", re.I)
_CLICK_IN_PAGE = re.compile(r"click\.html\?20,2,(\d+)")

# Ad networks DealNews sometimes routes a click through. Their landing pages are
# not Amazon listings, so a click that reaches one is treated as unresolved.
_AD_HOSTS = ("doubleclick.net", "aads.me", "googlesyndication", "awin1.com", "impact.com",
             "linksynergy.com", "pjatr.com", "prf.hn")

_POSITIVE_TTL = timedelta(days=30)
_NEGATIVE_TTL = timedelta(hours=20)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_OPENER = urllib.request.build_opener(_NoRedirect)


def article_id(*urls: Optional[str]) -> str:
    """DealNews article id from any of its URLs (empty string when absent)."""
    for url in urls:
        if not url:
            continue
        m = _ARTICLE_ID.search(url)
        if m:
            return m.group(1)
    return ""


def _hop(url: str, referer: str, timeout: int) -> Tuple[str, str]:
    """One redirect hop. Returns (kind, next_url); kind is 'redirect' | 'script' | ''."""
    if urlparse(url).scheme not in ("http", "https"):
        # a Location header can be relative ("/filenotfound") or a non-web scheme
        return "", ""
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9",
            "Referer": referer,
        },
    )
    try:
        with _OPENER.open(req, timeout=timeout) as resp:
            location = resp.headers.get("Location")
            if location:
                return "redirect", location
            body = resp.read(4096).decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        if exc.code in (301, 302, 303, 307, 308):
            return "redirect", exc.headers.get("Location") or ""
        if exc.code in (429, 403):
            raise PermissionError(f"HTTP {exc.code}")
        return "", ""
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise ConnectionError(str(exc))
    m = _SCRIPT_URL.search(body) or _META_REFRESH.search(body)
    return ("script", m.group(1)) if m else ("", "")


def _follow(url: str, referer: str, timeout: int, max_hops: int) -> str:
    """Follow one click URL until an Amazon ASIN appears."""
    for _ in range(max_hops):
        kind, nxt = _hop(url, referer, timeout)
        if not nxt:
            return ""
        if kind == "script":
            nxt = nxt.strip().strip("'\"")
        nxt = urljoin(url, nxt)   # Location headers are often relative
        if urlparse(nxt).scheme not in ("http", "https"):
            return ""
        if normalize.is_amazon_host(nxt):
            asin = normalize.extract_asin(nxt)
            if asin:
                return f"https://www.amazon.com/dp/{asin}"
            # amazon.com/gp/redirect.html?...&location=<real product url>
            inner = parse_qs(urlparse(nxt).query).get("location")
            if inner:
                inner_url = unquote(inner[0])
                if normalize.is_amazon_host(inner_url) and normalize.extract_asin(inner_url):
                    return f"https://www.amazon.com/dp/{normalize.extract_asin(inner_url)}"
                url = inner_url
                continue
            return ""
        host = urlparse(nxt).netloc.lower()
        if any(bad in host for bad in _AD_HOSTS):
            return ""
        url = nxt
    return ""


def click_id_from_page(page_url: str, timeout: int = 20) -> str:
    """The real out-click id inside a DealNews item page (for product-id URLs)."""
    from sources.feed import http_get  # local import keeps this module import-light

    try:
        html_text = http_get(page_url, timeout=timeout)
    except Exception:  # noqa: BLE001 - a missing page is simply unresolved
        return ""
    m = _CLICK_IN_PAGE.search(html_text)
    return m.group(1) if m else ""


def resolve(article: str, referer: str, timeout: int = 12, max_hops: int = 3,
            page_budget: Optional[Dict[str, int]] = None, page_limit: int = 0) -> str:
    """Follow a DealNews click id (or its item page) to an Amazon product URL."""
    found = _follow(CLICK_URL.format(article_id=article), referer, timeout, max_hops)
    if found or not referer or not page_budget:
        return found
    used = page_budget.get("pages", 0)
    if used >= page_limit:
        return ""
    page_budget["pages"] = used + 1
    click = click_id_from_page(referer, timeout=max(timeout, 20))
    if click and click != article:
        return _follow(CLICK_URL.format(article_id=click), referer, timeout, max_hops)
    return ""


def resolve_short_link(url: str, referer: str = "", timeout: int = 12,
                       max_hops: int = 4) -> str:
    """Follow an Amazon short link (link.amazon/xxxx) to amazon.com/dp/{ASIN}.

    Used for feeds that hand out short links instead of product URLs (Sales-aholic
    posts its deals with a link.amazon code). Returns "" when the chain never
    reaches an Amazon product page.
    """
    if not url:
        return ""
    return _follow(url, referer, timeout, max_hops)


def is_fresh(entry: Dict[str, Any], now: Optional[datetime] = None) -> bool:
    """True while a cached resolution is still inside the positive/negative TTL."""
    return _fresh(entry or {}, now or datetime.now(timezone.utc))


# --------------------------------------------------------------------------- #
# cache + batch
# --------------------------------------------------------------------------- #

def load_cache(path: str) -> Dict[str, Any]:
    try:
        with open(path, encoding="utf-8") as fh:
            payload = json.load(fh)
        return payload if isinstance(payload, dict) else {}
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def save_cache(path: str, cache: Dict[str, Any]) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(cache, fh, ensure_ascii=False, indent=1)
        fh.write("\n")
    os.replace(tmp, path)


def _fresh(entry: Dict[str, Any], now: datetime) -> bool:
    try:
        at = datetime.fromisoformat(str(entry.get("at", "")).replace("Z", "+00:00"))
    except ValueError:
        return False
    if at.tzinfo is None:
        at = at.replace(tzinfo=timezone.utc)
    ttl = _POSITIVE_TTL if entry.get("asin") else _NEGATIVE_TTL
    return now - at < ttl


def enrich_items(items: Iterable[Dict[str, Any]], cache_path: str, log=print,
                 limit: int = 60, timeout: int = 12, delay: float = 0.4,
                 page_limit: int = 8) -> Dict[str, int]:
    """Attach ``merchant_url`` (amazon.com/dp/ASIN) to DealNews-sourced Amazon items."""
    cache = load_cache(cache_path)
    now = datetime.now(timezone.utc)
    stats = {"resolved": 0, "cached": 0, "missed": 0, "skipped": 0, "blocked": 0, "pages": 0}
    page_budget = {"pages": 0}
    attempts = 0
    failures = 0

    for raw in items:
        if raw.get("merchant_url") or normalize.extract_asin(raw.get("link") or ""):
            stats["skipped"] += 1
            continue
        aid = article_id(raw.get("link"), raw.get("guid"))
        if not aid:
            stats["skipped"] += 1
            continue
        entry = cache.get(aid)
        if entry and _fresh(entry, now):
            if entry.get("asin"):
                raw["merchant_url"] = f"https://www.amazon.com/dp/{entry['asin']}"
                stats["cached"] += 1
            else:
                stats["skipped"] += 1
            continue
        if attempts >= limit or failures >= 3:
            stats["blocked" if failures >= 3 else "skipped"] += 1
            continue
        attempts += 1
        try:
            resolved = resolve(aid, raw.get("link") or "", timeout=timeout,
                               page_budget=page_budget, page_limit=page_limit)
        except (PermissionError, ConnectionError):
            # rate limited or offline: keep the item (search fallback) and back off
            failures += 1
            stats["missed"] += 1
            time.sleep(2.0)
            continue
        except Exception as exc:  # noqa: BLE001 - one odd page must not stop a whole run
            log(f"→ asin resolve skipped ({type(exc).__name__}: {exc})")
            stats["missed"] += 1
            continue
        failures = 0
        if resolved:
            asin = normalize.extract_asin(resolved)
            cache[aid] = {"asin": asin, "url": resolved, "at": normalize.iso(now)}
            raw["merchant_url"] = resolved
            stats["resolved"] += 1
        else:
            cache[aid] = {"asin": "", "at": normalize.iso(now)}
            stats["missed"] += 1
        time.sleep(delay)

    stats["pages"] = page_budget.get("pages", 0)
    save_cache(cache_path, cache)
    log(f"→ amazon asin resolve: {stats['resolved']} new, {stats['cached']} cached, "
        f"{stats['missed']} unresolved, {stats['blocked']} deferred, {stats['pages']} item pages read")
    return stats


def backfill(deals: List[Dict[str, Any]], tag: str, cache_path: str, log=print,
             limit: int = 60, timeout: int = 12, delay: float = 0.4, page_limit: int = 8) -> int:
    """Give stored deals a direct /dp/{ASIN} link when their source page knows it.

    Runs on the merged archive, so deals collected in earlier cycles (remembered by
    their DealNews article URL) also upgrade from a search link to the product page.
    Returns how many deals were upgraded this run.
    """
    proxies: List[Dict[str, Any]] = []
    for deal in deals:
        if deal.get("asin") and "/dp/" in (deal.get("buy_url") or ""):
            continue
        if not article_id(deal.get("url"), deal.get("buy_url")):
            continue
        proxies.append({"link": deal.get("url") or "", "merchant_url": "", "asin": "",
                        "_deal": deal})
    if not proxies:
        return 0
    enrich_items(proxies, cache_path, log=log, limit=limit, timeout=timeout, delay=delay,
                 page_limit=page_limit)
    upgraded = 0
    for proxy in proxies:
        resolved = proxy.get("merchant_url") or ""
        asin = normalize.extract_asin(resolved)
        if not asin:
            continue
        deal = proxy["_deal"]
        deal["asin"] = asin
        deal["buy_kind"] = "asin"
        deal["buy_url"] = normalize.merge_amazon_tag(resolved, tag)
        deal["amazon_query"] = None
        upgraded += 1
    if upgraded:
        log(f"→ direct Amazon listing links for {upgraded} more deals")
    return upgraded
