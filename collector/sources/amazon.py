"""Amazon-only deal feeds.

The general DealNews RSS carries only a handful of Amazon deals per slice, so the
site's Amazon-only build pulls DealNews' dedicated Amazon store feed as its own
source. Two sorts are combined (newest first + the editor's hot list) because each
one exposes a different set of live Amazon deals.

Both feeds are Amazon storefront deals, so every item that survives normalization
is an Amazon listing (the collector still re-checks each item with the strict
Amazon gate in normalize.is_amazon_item).
"""

from __future__ import annotations

from typing import Any, Dict, List

from . import dealnews
from .feed import http_get

URL = "https://www.dealnews.com/s313/Amazon/?rss=1&sort=time"
HOT_URL = "https://www.dealnews.com/s313/Amazon/?rss=1&sort=hotness"
NAME = "amazon"
SOURCE_LABEL = "dealnews-amazon"


def fetch(limit: int = 60, timeout: int = 20) -> List[Dict[str, Any]]:
    """Amazon deals from the DealNews Amazon store feed (newest + hot slices)."""
    out: List[Dict[str, Any]] = []
    seen = set()
    last_error: Exception | None = None
    seen_ok = False
    for url in (URL, HOT_URL):
        try:
            xml_text = http_get(url, timeout=timeout)
        except Exception as exc:  # noqa: BLE001 - the second slice may still work
            last_error = exc
            continue
        seen_ok = True
        for item in dealnews.parse_feed(xml_text, limit=max(limit, 1), source=SOURCE_LABEL):
            key = item.get("link") or item.get("title", "")
            if key in seen:
                continue
            seen.add(key)
            out.append(item)
            if len(out) >= limit:
                return out
    if not seen_ok and last_error is not None:
        raise last_error
    return out
