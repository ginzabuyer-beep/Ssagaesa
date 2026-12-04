"""camelcamelcamel's Amazon price-drop feed.

The price-tracking site publishes an RSS list of Amazon items whose price just
fell, measured against its own price history::

    <title>Nevada Light Blue humor - down 50.03% ($7.98) to $7.97 from $15.95</title>
    <link>https://camelcamelcamel.com/product/074140205X</link>
    <pubDate>Thu, 03 Dec 2026 22:18:30 PST</pubDate>

so every item already carries a previous price, the current price and the drop
percentage - the evidence a code-less card needs. Only the feed is read: the
product pages answer 403 to non-browser clients.

Long product names come truncated with an ellipsis in the feed; the title is kept
as the feed gives it rather than guessed at.
"""

from __future__ import annotations

import os
import re
from typing import Any, Dict, List

import normalize
from .feed import http_get, parse_items

NAME = "camel"
SOURCE_LABEL = "camelcamelcamel"
URL = "https://camelcamelcamel.com/top_drops/feed"

_DROP = re.compile(
    r"^(?P<title>.+?)\s*-\s*down\s+(?P<pct>[\d.]+)%\s*\(\s*\$[\d.,]+\s*\)\s*"
    r"to\s+\$(?P<price>[\d,.]+)\s+from\s+\$(?P<list>[\d,.]+)\s*$",
    re.I,
)
_ASIN_IN_LINK = re.compile(r"/product/([A-Za-z0-9]{10})(?:[/?#]|$)")
_TZ = {"PST": "-0800", "PDT": "-0700", "MST": "-0700", "MDT": "-0600",
       "CST": "-0600", "CDT": "-0500", "EST": "-0500", "EDT": "-0400"}


def _num(value: str) -> float:
    return float(value.replace(",", ""))


def _published(value: str) -> str:
    """camelcamelcamel sends 'Thu, 03 Dec 2026 22:18:30 PST'; make it offsets."""
    text = (value or "").strip()
    m = re.search(r"\s([A-Z]{3})$", text)
    if m and m.group(1) in _TZ:
        text = text[: m.start()] + " " + _TZ[m.group(1)]
    return text


def parse_feed(xml_text: str, limit: int = 40) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for item in parse_items(xml_text)[:limit]:
        m = _DROP.match((item.get("title") or "").strip())
        if not m:
            continue
        asin_m = _ASIN_IN_LINK.search(item.get("link") or "")
        asin = asin_m.group(1).upper() if asin_m else ""
        price = _num(m.group("price"))
        list_price = _num(m.group("list"))
        if not normalize._plausible_price(price) or list_price <= price:
            continue
        title = re.sub(r"\s+", " ", m.group("title")).strip(" -–—")
        if len(title) < 8:
            continue
        out.append(
            {
                "source": SOURCE_LABEL,
                "title": title,
                "link": f"https://www.amazon.com/dp/{asin}" if asin else item.get("link", ""),
                "description": f"Price tracked by camelcamelcamel: down {m.group('pct')}% "
                               f"to ${price:,.2f} from ${list_price:,.2f}.",
                "published": _published(item.get("pubdate", "")),
                "retailer": "Amazon",
                "source_category": "",
                "expires": "",
                "deal_type": "deal",
                "image": "",
                "asin": asin,
                "merchant_url": f"https://www.amazon.com/dp/{asin}" if asin else "",
                "currency": "USD",
                "price": price,
                "list_price": list_price,
                "price_history": True,
            }
        )
    return out


def fetch(limit: int = 40, timeout: int = 20) -> List[Dict[str, Any]]:
    xml_text = http_get(URL, timeout=timeout)
    return parse_feed(xml_text, limit=limit)
