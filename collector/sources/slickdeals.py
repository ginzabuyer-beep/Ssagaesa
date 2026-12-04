"""Slickdeals public RSS feed ("Hot Deals" search feed).

The feed carries no product images, so these cards intentionally fall back to
the site's category placeholder.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List
from urllib.parse import urlparse

from .feed import http_get, parse_items

URL = "https://slickdeals.net/newsearch.php?rss=1&searcharea=deals&searchin=first"
AMAZON_URL = "https://slickdeals.net/newsearch.php?rss=1&searcharea=deals&searchin=first&q=amazon"
NAME = "slickdeals"

_DOMAIN = re.compile(r'data-product-exitWebsite="([^"]+)"')
_ASIN = re.compile(r'data-aps-asin="([A-Z0-9]{10})"')


def fetch(limit: int = 40, timeout: int = 20) -> List[Dict[str, Any]]:
    return _fetch(URL, limit=limit, timeout=timeout)


def fetch_amazon(limit: int = 40, timeout: int = 20) -> List[Dict[str, Any]]:
    """Amazon slice of the Slickdeals hot-deals search feed.

    The search matches the word "amazon", so the caller still needs the strict
    Amazon gate (normalize.is_amazon_item) before keeping these items.
    """
    return _fetch(AMAZON_URL, limit=limit, timeout=timeout)


def asin_from_content(content: str) -> str:
    """ASIN from a Slickdeals post's out-click markup ('' when the post has none)."""
    m = _ASIN.search(content or "")
    return m.group(1).upper() if m else ""


def _fetch(url: str, limit: int = 40, timeout: int = 20) -> List[Dict[str, Any]]:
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
        out.append(
            {
                "source": NAME,
                "title": title,
                "link": item.get("link", ""),
                "description": item.get("description", ""),
                "content": content,
                "published": item.get("pubdate", ""),
                "retailer": _label(domain),
                "source_category": "",
                "expires": "",
                "deal_type": "deal",
                "image": "",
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
