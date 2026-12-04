"""Slickdeals public RSS feed ("Hot Deals" search feed).

Each post's ``content:encoded`` block starts with the deal's own product image
(``<img src="https://static.slickdealscdn.com/.../300x300/….thumb">``). The
collector lifts that picture onto the card, so Slickdeals deals show a product
photo instead of the category placeholder.
"""

from __future__ import annotations

import html as html_lib
import re
from typing import Any, Dict, List
from urllib.parse import quote_plus, urlparse

from .feed import http_get, parse_items

URL = "https://slickdeals.net/newsearch.php?rss=1&searcharea=deals&searchin=first"
AMAZON_URL = "https://slickdeals.net/newsearch.php?rss=1&searcharea=deals&searchin=first&q=amazon"
PROMO_URL = "https://slickdeals.net/newsearch.php?rss=1&searcharea=deals&searchin=first&q={q}"
NAME = "slickdeals"

# Queries whose posts carry an actual code; "promo code" alone also matches
# coupon-clip posts in every store, so the Amazon word is part of every query.
PROMO_QUERIES = ("amazon promo code", "amazon code")

_IMG = re.compile(r'<img\b[^>]*?\bsrc=["\']([^"\']+)["\']', re.I)
_IMG_HOSTS = (
    "slickdealscdn.com",
    "media-amazon.com",
    "ssl-images-amazon.com",
    "images.amazon.com",
    "amazon-adsystem.com",
)
_IMG_JUNK = ("1x1", "spacer.gif", "pixel.gif", "blank.gif", "transparent.gif", "feedburner")

_DOMAIN = re.compile(r'data-product-exitWebsite="([^"]+)"')
_ASIN = re.compile(r'data-aps-asin="([A-Z0-9]{10})"')
_AMAZON_TEXT = re.compile(r"\b(?:on|at|from)\s+amazon(?:\.com)?\b", re.I)
_OTHER_STORE = re.compile(
    r"\b(?:walmart|target|best\s?buy|ebay|costco|home\s?depot|lowe'?s|kohl'?s|"
    r"walgreens|cvs|chewy|newegg|wayfair)\b",
    re.I,
)


def fetch(limit: int = 40, timeout: int = 20) -> List[Dict[str, Any]]:
    return _fetch(URL, limit=limit, timeout=timeout)


def fetch_amazon(limit: int = 40, timeout: int = 20) -> List[Dict[str, Any]]:
    """Amazon slice of the Slickdeals hot-deals search feed.

    The search matches the word "amazon", so the caller still needs the strict
    Amazon gate (normalize.is_amazon_item) before keeping these items.
    """
    return _fetch(AMAZON_URL, limit=limit, timeout=timeout)


def fetch_promo(limit: int = 60, timeout: int = 20) -> List[Dict[str, Any]]:
    """Amazon promo-code posts from the Slickdeals search feed.

    Each post's blurb names the deal price, the regular price and the code
    ("now $55.99 (regularly $109.99) when you apply promo code DN8K6R6A"), and
    most carry a "Deal Price / Regular Price" line, so the cards get both the
    sale price and the original one.
    """
    out: List[Dict[str, Any]] = []
    seen = set()
    for query in PROMO_QUERIES:
        try:
            items = _fetch(PROMO_URL.format(q=quote_plus(query)), limit=limit,
                           timeout=timeout, amazon_hint=True)
        except Exception:  # noqa: BLE001 - the other query may still answer
            continue
        for item in items:
            key = item.get("link") or item.get("title", "")
            if key in seen:
                continue
            seen.add(key)
            out.append(item)
            if len(out) >= limit:
                return out
    return out


def asin_from_content(content: str) -> str:
    """ASIN from a Slickdeals post's out-click markup ('' when the post has none)."""
    m = _ASIN.search(content or "")
    return m.group(1).upper() if m else ""


def image_from_content(*parts: str) -> str:
    """Product image URL from a post's description / content:encoded HTML.

    The first usable <img src> wins. Only image hosts we know serve a real
    product photo are accepted, tracking pixels are skipped, and the 300x300
    CDN thumbnail is asked for in 600x600 so the grid stays sharp.
    """
    for part in parts:
        for match in _IMG.finditer(part or ""):
            url = html_lib.unescape(match.group(1)).strip()
            if url.startswith("//"):
                url = "https:" + url
            if not url.lower().startswith(("http://", "https://")):
                continue
            low = url.lower()
            if any(token in low for token in _IMG_JUNK):
                continue
            host = urlparse(url).netloc.lower()
            if not any(host.endswith(name) for name in _IMG_HOSTS):
                continue
            if "slickdealscdn.com" in host and "/300x300/" in url:
                url = url.replace("/300x300/", "/600x600/")
            return url
    return ""


def _fetch(url: str, limit: int = 40, timeout: int = 20,
           amazon_hint: bool = False) -> List[Dict[str, Any]]:
    xml_text = http_get(url, timeout=timeout)
    out: List[Dict[str, Any]] = []
    for item in parse_items(xml_text)[: limit * 2]:
        title = (item.get("title") or "").strip()
        if not title:
            continue
        content = item.get("encoded", "")
        domain = ""
        m = _DOMAIN.search(content)
        if m:
            domain = m.group(1)
        asin_match = _ASIN.search(content)
        asin = asin_match.group(1).upper() if asin_match else ""
        if not domain:
            link = item.get("link", "")
            host = urlparse(link).netloc.replace("www.", "")
            domain = "" if "slickdeals" in host else host
        retailer = _label(domain)
        plain = re.sub(r"<[^>]+>", " ", f"{item.get('description', '')} {content}")
        if not retailer and amazon_hint and not asin \
                and _AMAZON_TEXT.search(plain) and not _OTHER_STORE.search(plain):
            # the promo-code search feed carries no exit markup; its blurb names
            # the store instead ("Get the … on Amazon for $5.69")
            retailer = "Amazon"
        out.append(
            {
                "source": NAME,
                "title": title,
                "link": item.get("link", ""),
                "description": item.get("description", ""),
                "content": content,
                "published": item.get("pubdate", ""),
                "retailer": retailer,
                "source_category": "",
                "expires": "",
                "deal_type": "deal",
                "image": image_from_content(content, item.get("description", "")),
                # the post markup carries the real Amazon ASIN, so the card can link
                # straight to the listing instead of a search page
                "asin": asin,
                "merchant_url": f"https://www.amazon.com/dp/{asin}" if asin else "",
                "currency": "USD",
            }
        )
        if len(out) >= limit:
            break
    return out


def _label(domain: str) -> str:
    if not domain:
        return ""
    host = domain.replace("www.", "").split("/")[0]
    name = host.split(".")[0]
    return name.capitalize()
