"""Small stdlib RSS/HTTP helper shared by the feed sources."""

from __future__ import annotations

import gzip
import io
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from typing import Dict, Iterable, List, Optional

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/122.0 Safari/537.36"
)


def http_get(url: str, timeout: int = 20) -> str:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "application/rss+xml, application/xml, text/xml, */*",
            "Accept-Language": "en-US,en;q=0.9",
            "Accept-Encoding": "gzip",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read()
        if resp.headers.get("Content-Encoding") == "gzip":
            raw = gzip.GzipFile(fileobj=io.BytesIO(raw)).read()
        charset = resp.headers.get_content_charset() or "utf-8"
        return raw.decode(charset, errors="replace")


def _local(tag: str) -> str:
    return tag.split("}", 1)[-1]


def parse_items(xml_text: str) -> List[Dict[str, str]]:
    """Parse an RSS/Atom document into flat dicts keyed by lower-case local names."""
    root = ET.fromstring(xml_text.strip())
    entries: Iterable[ET.Element] = [el for el in root.iter() if _local(el.tag) in ("item", "entry")]
    items: List[Dict[str, str]] = []
    for el in entries:
        item: Dict[str, str] = {}
        for child in el:
            name = _local(child.tag).lower()
            if name == "content" and child.get("url"):
                item.setdefault("media_url", child.get("url") or "")
                continue
            text = "".join(child.itertext()).strip()
            if name in item and item[name]:
                continue
            item[name] = text
            for k, v in child.attrib.items():
                item.setdefault(f"{name}_{_local(k).lower()}", v)
        # Atom links carry the URL in an attribute
        if not item.get("link"):
            for child in el:
                if _local(child.tag) == "link" and child.get("href"):
                    item["link"] = child.get("href")
                    break
        items.append(item)
    return items
