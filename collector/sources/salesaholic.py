"""Sales-aholic deals, read from the site's public Telegram channel.

Why not the website: every plain HTTP request to ``sales-aholic.com`` (the /deals
page, ``/api/*``, even ``robots.txt`` and ``sitemap.xml``) is answered with
Vercel's bot challenge - HTTP 429 with ``x-vercel-mitigated: challenge`` and a
"Vercel Security Checkpoint" page that only a JavaScript browser can pass. A
collector running on ``urllib`` in GitHub Actions therefore cannot read /deals.

The same deals are published on the public channel @Salesaholic, whose web
preview (``https://t.me/s/Salesaholic``) is plain HTML with no challenge. Each
deal post looks like::

    $8.49 for Half Circle Front Entry Doormat
    Use Sales-aholic code: U14S53KC
    For more deals, check out our website: https://sales-aholic.com/
    https://link.amazon/B04eDBQkb
    #ad

and is followed by a duplicate post containing only the code, which is skipped.
The ``link.amazon`` short link resolves to ``amazon.com/dp/{ASIN}`` (carrying
Sales-aholic's own Associates tag), so the card is rebuilt from the ASIN with
this site's tag instead. Short-link lookups are cached in ``data/asin_cache.json``
with the DealNews resolutions, so a 30-minute cycle only looks up new posts.
"""

from __future__ import annotations

import html
import os
import re
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from urllib.parse import urljoin

import asin_resolve
import normalize
from .feed import http_get

NAME = "salesaholic"
CHANNEL = "Salesaholic"
PREVIEW_URL = f"https://t.me/s/{CHANNEL}"
SOURCE_LABEL = "sales-aholic"
DEAL_PAGE = "https://sales-aholic.com/deals/telegram-1473315907-{msg_id}"

_HERE = os.path.dirname(os.path.abspath(__file__))
_CACHE_PATH = os.path.join(os.path.dirname(os.path.dirname(_HERE)), "data", "asin_cache.json")

_MSG_SPLIT = re.compile(r'(?=<div class="tgme_widget_message_wrap)')
_POST = re.compile(r'data-post="[^/"]+/(\d+)"')
_TIME = re.compile(r'<time datetime="([^"]+)"')
_TEXT = re.compile(r'<div class="tgme_widget_message_text js-message_text"[^>]*>(.*?)</div>', re.S)
_PHOTO = re.compile(r"background-image:url\('([^']+)'\)")
_SHORT_LINK = re.compile(r"https://link\.amazon/[A-Za-z0-9._-]+")
_CODE_TAG = re.compile(r"<code[^>]*>\s*([A-Za-z0-9][A-Za-z0-9_-]{2,23})\s*</code>")
_CODE_WORD = re.compile(r"\bcode\s*[:：]\s*([A-Za-z0-9][A-Za-z0-9_-]{2,23})", re.I)
_LEAD_PRICE = re.compile(r"^[^\w$]*\$?\s*([\d,]+(?:\.\d{1,2})?)\s+for\s+(.+)$", re.I)
_BOILERPLATE = re.compile(r"\s*for more deals.*?website:\s*\S+\s*$", re.I)
_EMOJI = re.compile(
    "[\U0001F300-\U0001FAFF\U00002600-\U000027BF\U0001F1E6-\U0001F1FF\u2b00-\u2bff]+"
)


def _text_of(block: str) -> str:
    m = _TEXT.search(block)
    if not m:
        return ""
    raw = re.sub(r"<br\s*/?>", "\n", m.group(1))
    raw = re.sub(r"<[^>]+>", "", raw)
    return html.unescape(raw).strip()


def _parse_message(block: str) -> Optional[Dict[str, Any]]:
    """One deal post -> raw collector item (None for code-only/other posts)."""
    post = _POST.search(block)
    text = _text_of(block)
    short = _SHORT_LINK.search(block)
    if not post or not text or not short:
        return None  # the code-only follow-up and channel chatter have no product link
    code_match = _CODE_TAG.search(block) or _CODE_WORD.search(text)
    code = code_match.group(1).upper() if code_match else ""
    if not code or not normalize._valid_code(code):
        return None

    first_line = text.split("\n", 1)[0].strip()
    first_line = _BOILERPLATE.sub("", first_line)
    first_line = _EMOJI.sub(" ", first_line).strip()
    m = _LEAD_PRICE.match(first_line)
    if m:
        price = m.group(1)
        title = m.group(2).strip(" -–—|")
    else:  # no readable price: the site's cards need one, so this post is unusable
        return None
    if len(title) < 3:
        return None

    published = _TIME.search(block)
    photo = _PHOTO.search(block)
    msg_id = post.group(1)
    return {
        "source": SOURCE_LABEL,
        "title": title,
        "price_text": price,
        "description": f"${price} for {title}",
        "body": text,  # full post text: the normalizer reads a stated end date from it
        "code": code,
        "short_link": short.group(0),
        "image": photo.group(1) if photo else "",
        "published": published.group(1) if published else "",
        "deal_page": DEAL_PAGE.format(msg_id=msg_id),
        "msg_id": msg_id,
    }


def parse_preview(page_html: str) -> List[Dict[str, Any]]:
    """All deal posts on one web-preview page (pure function, used by the tests)."""
    out: List[Dict[str, Any]] = []
    for block in _MSG_SPLIT.split(page_html)[1:]:
        item = _parse_message(block)
        if item:
            out.append(item)
    return out


def _resolve(short_link: str, cache: Dict[str, Any], budget: Dict[str, int],
             timeout: int) -> str:
    """ASIN behind a link.amazon short link, remembered in the asin cache."""
    key = f"sa:{short_link.rsplit('/', 1)[-1]}"
    entry = cache.get(key)
    if entry and asin_resolve.is_fresh(entry):
        return entry.get("asin") or ""
    if budget["left"] <= 0:
        return ""
    budget["left"] -= 1
    try:
        resolved = asin_resolve.resolve_short_link(
            short_link, referer=PREVIEW_URL, timeout=timeout, max_hops=4
        )
    except (PermissionError, ConnectionError):
        budget["left"] = 0  # rate limited / offline: stop looking this run
        return ""
    asin = normalize.extract_asin(resolved)
    cache[key] = {"asin": asin, "url": resolved, "at": normalize.iso(datetime.now(timezone.utc))}
    time.sleep(0.25)
    return asin


def fetch(limit: int = 40, timeout: int = 20, pages: int = 4,
          resolve_limit: int = 30) -> List[Dict[str, Any]]:
    """Deal posts from the @Salesaholic channel, newest first."""
    posts: List[Dict[str, Any]] = []
    seen = set()
    url = PREVIEW_URL
    for _ in range(max(1, pages)):
        page_html = http_get(url, timeout=timeout)
        batch = parse_preview(page_html)
        if not batch:
            break
        for item in batch:
            if item["msg_id"] in seen:
                continue
            seen.add(item["msg_id"])
            posts.append(item)
        oldest = min(int(p["msg_id"]) for p in batch)
        url = f"{PREVIEW_URL}?before={oldest}"
        if len(posts) >= limit:
            break

    cache = asin_resolve.load_cache(_CACHE_PATH)
    budget = {"left": resolve_limit}
    out: List[Dict[str, Any]] = []
    for post in posts[:limit]:
        asin = _resolve(post["short_link"], cache, budget, timeout)
        item = dict(post)
        item.pop("short_link", None)
        if asin:
            item["asin"] = asin
            item["merchant_url"] = f"https://www.amazon.com/dp/{asin}"
            item["link"] = f"https://www.amazon.com/dp/{asin}"
        else:
            # never publish the short link itself (it carries their affiliate tag):
            # the deal page stands in as the identity, the card falls back to a
            # tagged Amazon search for the product title.
            item["asin"] = ""
            item["merchant_url"] = ""
            item["link"] = post["deal_page"]
        out.append(item)
    asin_resolve.save_cache(_CACHE_PATH, cache)
    return out
