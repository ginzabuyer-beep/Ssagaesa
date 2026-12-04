"""DealNews public RSS feed (structured retailer/category/expiry fields, product images)."""

from __future__ import annotations

import re
from typing import Any, Dict, List

from .feed import http_get, parse_items

URL = "https://www.dealnews.com/?rss=1&sort=time"
NAME = "dealnews"


def parse_feed(xml_text: str, limit: int = 60, source: str = NAME) -> List[Dict[str, Any]]:
    """Turn a DealNews RSS document into raw collector items."""
    out: List[Dict[str, Any]] = []
    for item in parse_items(xml_text)[:limit]:
        title = item.get("title", "")
        if not title:
            continue
        image = item.get("media_url") or ""
        if not image:
            m = re.search(r"<img[^>]+src=['\"]([^'\"]+)['\"]", item.get("description", ""))
            if m:
                image = m.group(1)
        out.append(
            {
                "source": source,
                "title": title,
                "link": item.get("link", ""),
                "guid": item.get("guid", ""),
                "description": item.get("description", ""),
                "content": item.get("encoded", ""),
                "published": item.get("pubdate", ""),
                "retailer": item.get("retailer", ""),
                "source_category": item.get("category", ""),
                "expires": item.get("expires", ""),
                "deal_type": (item.get("dealtype") or "").lower() or None,
                "image": image,
                "merchant_url": "",
                "currency": item.get("price_currency") or "USD",
            }
        )
    return out


def fetch(limit: int = 60, timeout: int = 20) -> List[Dict[str, Any]]:
    xml_text = http_get(URL, timeout=timeout)
    return parse_feed(xml_text, limit=limit, source=NAME)
