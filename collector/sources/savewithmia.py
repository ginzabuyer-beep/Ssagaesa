"""Save With Mia promo-code deals, read from the public Telegram channel.

The channel's web preview (``https://t.me/s/savewithmia``) is plain HTML, the
same as the Sales-aholic one. Only posts that carry a promo code are used::

    $30.xx - Artificial Olive Trees with Pot
    Code: J0PP7YKZ
    https://www.amazon.com/dp/B0GF93Q9M2?tag=...
    #ad

    Rechargeable Magnetic Work Lights
    40% OFF Code: I9OF678K
    DROPS TO $15.xx!

    $18.xx REG $36.xx
    Smart LED Christmas Angel Tree Toppers
    Code: XU18U8CT

"Clip Coupon" and plain price-drop posts are skipped (no code to hand out).
What is taken from a post is the fact of the deal: the ASIN, the code and the
whole-dollar price. The channel hides the cents ("$30.xx"), so the price is
stored as the dollar figure with ``price_approx`` set and shown as "~$30".
The link is rebuilt from the ASIN with this site's own tag, and the photo,
shelf price and discount come from Amazon's own data (Creators API), never from
the channel's post.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

import normalize
from .feed import http_get
from .salesaholic import _CODE_TAG, _CODE_WORD, _EMOJI, _MSG_SPLIT, _POST, _TIME, _text_of

NAME = "savewithmia"
CHANNEL = "savewithmia"
PREVIEW_URL = f"https://t.me/s/{CHANNEL}"
SOURCE_LABEL = "save-with-mia"

_ASIN_LINK = re.compile(r"amazon\.com/(?:[^\"'\s<>]*?/)?(?:dp|gp/product)/([A-Z0-9]{10})\b")
_PRICE_XX = r"\$\s*([\d,]+)\.(?:xx|\d{2})"
_LEAD = re.compile(r"^\s*" + _PRICE_XX + r"(?:\s+REG\s+" + _PRICE_XX + r")?\s*[-–—:]?\s*(.*)$", re.I)
_DROPS_TO = re.compile(r"\bdrops?\s+to\s+" + _PRICE_XX, re.I)
_NOT_TITLE = re.compile(r"\bcode\s*[:：]|%\s*off\b|\bdrops?\s+to\b|clip\s+coupon|price\s+drop|"
                        r"^https?://|^#ad\b", re.I)


def _dollars(text: Optional[str]) -> Optional[float]:
    try:
        return float(str(text).replace(",", "")) if text else None
    except ValueError:
        return None


def _parse_message(block: str) -> Optional[Dict[str, Any]]:
    """One promo-code post -> raw collector item (None for everything else)."""
    post = _POST.search(block)
    text = _text_of(block)
    link = _ASIN_LINK.search(block)
    if not post or not text or not link:
        return None
    code_match = _CODE_TAG.search(block) or _CODE_WORD.search(text)
    code = code_match.group(1).upper() if code_match else ""
    if not code or not normalize._valid_code(code):
        return None

    lines = [_EMOJI.sub(" ", ln).replace("️", "").strip() for ln in text.split("\n")]
    lines = [ln for ln in lines if ln]
    if not lines:
        return None
    price = list_price = None
    title = ""
    lead = _LEAD.match(lines[0])
    if lead:
        price, list_price = _dollars(lead.group(1)), _dollars(lead.group(2))
        title = lead.group(3).strip(" -–—|!")
        rest = lines[1:]
    else:
        rest = lines
    if not title:
        title = next((ln for ln in rest if not _NOT_TITLE.search(ln)), "").strip(" -–—|!")
    if price is None:
        drops = _DROPS_TO.search(text)
        price = _dollars(drops.group(1)) if drops else None
    if price is None or len(title) < 8:
        return None

    asin = link.group(1)
    published = _TIME.search(block)
    item: Dict[str, Any] = {
        "source": SOURCE_LABEL,
        "title": title,
        "price": price,
        "price_approx": True,  # the channel hides the cents
        "description": f"About ${int(price)} with promo code {code}",
        "code": code,
        "asin": asin,
        "retailer": "Amazon",
        "merchant_url": f"https://www.amazon.com/dp/{asin}",
        "link": f"https://www.amazon.com/dp/{asin}",
        "image": "",  # the picture comes from Amazon's own data, not the post
        "published": published.group(1) if published else "",
        "msg_id": post.group(1),
    }
    if list_price and list_price > price:
        item["list_price"] = list_price
    return item


def parse_preview(page_html: str) -> List[Dict[str, Any]]:
    """All promo-code posts on one web-preview page (pure, used by the tests)."""
    out: List[Dict[str, Any]] = []
    for block in _MSG_SPLIT.split(page_html)[1:]:
        item = _parse_message(block)
        if item:
            out.append(item)
    return out


def fetch(limit: int = 40, timeout: int = 20, pages: int = 8) -> List[Dict[str, Any]]:
    """Promo-code posts from @savewithmia, newest first, one per product."""
    posts: List[Dict[str, Any]] = []
    seen_ids, seen_asins = set(), set()
    url = PREVIEW_URL
    for _ in range(max(1, pages)):
        page_html = http_get(url, timeout=timeout)
        ids = [int(m) for m in _POST.findall(page_html)]
        if not ids:
            break
        for item in reversed(parse_preview(page_html)):  # page lists oldest first
            if item["msg_id"] in seen_ids or item["asin"] in seen_asins:
                continue
            seen_ids.add(item["msg_id"])
            seen_asins.add(item["asin"])
            posts.append(item)
        url = f"{PREVIEW_URL}?before={min(ids)}"
        if len(posts) >= limit:
            break
    return posts[:limit]
