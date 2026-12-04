"""Offline sample feed, used with `--source sample` for demos and tests."""

from __future__ import annotations

import json
import os
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List

NAME = "sample"
_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "sample_feed.json")


def fetch(limit: int = 30, timeout: int = 0) -> List[Dict[str, Any]]:
    with open(_PATH, encoding="utf-8") as fh:
        data = json.load(fh)
    now = datetime.now(timezone.utc)
    out: List[Dict[str, Any]] = []
    for i, item in enumerate(data.get("items", [])[:limit]):
        out.append(
            {
                "source": NAME,
                "title": item["title"],
                "link": item.get("link", f"https://example.com/sample/{i}"),
                "description": item.get("description", ""),
                "content": "",
                "published": (now - timedelta(minutes=17 * i)).isoformat(),
                "retailer": item.get("retailer", "Amazon"),
                "source_category": item.get("category", ""),
                "expires": (now + timedelta(days=5)).isoformat(),
                "deal_type": "deal",
                "image": item.get("image", ""),
                "merchant_url": item.get("merchant_url", ""),
                "currency": "USD",
                "code": item.get("code"),
            }
        )
    return out
