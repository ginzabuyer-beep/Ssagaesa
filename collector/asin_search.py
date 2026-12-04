"""Resolve a direct Amazon listing (ASIN) for items that arrive without one.

Promo-code posts (Slickdeals, Sales-aholic) and some DealNews entries name the
product without carrying its product URL, so the card would have to send
shoppers to an Amazon search page. The Creators API's ``SearchItems`` answers
with the listings a shopper would find for that exact title; a match strict
enough — most of the title's words plus every model number — gives the card its
direct ``/dp/{ASIN}`` affiliate link.

Matches are cached by title key in ``data/asin_cache.json`` (the file the
collector already commits), a hit for a month and a miss for half a day, so a
30-minute cycle only pays for the titles it has not seen before.
"""

from __future__ import annotations

import hashlib
import re
import time
import unicodedata
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Iterable, List, Optional, Sequence

import asin_resolve
import normalize
from sources import creators_api

CACHE_PREFIX = "search:"
POSITIVE_TTL = timedelta(days=30)
NEGATIVE_TTL = timedelta(hours=12)

# How many listings to ask for per title, and how many titles per run.
SEARCH_COUNT = 6
MIN_COVERAGE = 0.8      # share of the deal title's words the listing must carry
MIN_SHARED_WORDS = 2
MAX_PRICE_GAP = 4.0     # a match this far from the card's price is another product

_WORD = re.compile(r"[^a-z0-9]+")

# Words that do not identify a product: they appear in half the catalogue.
_STOPWORDS = {
    "the", "and", "for", "with", "without", "from", "into", "your", "you", "our",
    "this", "that", "these", "those", "new", "pack", "pcs", "pc", "set", "piece",
    "pieces", "count", "ct", "inch", "inches", "in", "ft", "cm", "mm", "oz", "lb",
    "lbs", "ml", "w", "v", "up", "to", "of", "by", "on", "at", "as", "or", "an",
    "a", "is", "are", "be", "per", "each", "plus", "premium", "best", "top",
    "deal", "deals", "sale", "free", "shipping", "amazon", "color", "colours",
    "colors", "size", "sizes", "style", "model", "item", "items", "kit", "only",
}


def _ascii(text: str) -> str:
    normalised = unicodedata.normalize("NFKD", text or "")
    return normalised.encode("ascii", "ignore").decode("ascii").lower()


def tokens(text: str) -> List[str]:
    """Identifying words of a product title (lowercase, no stopwords/units)."""
    return [word for word in _WORD.split(_ascii(text))
            if len(word) > 1 and word not in _STOPWORDS]


def _model_tokens(words: Sequence[str]) -> List[str]:
    """Tokens that pin a product variant: 'm20pro', 'a30s', '320', '300w'."""
    return [word for word in words if any(ch.isdigit() for ch in word)]


def keywords(title: str, limit: int = 12) -> str:
    """The search query for a deal title: its own words, longest first kept."""
    words = tokens(title)
    if not words:
        return (title or "").strip()[:80]
    return " ".join(words[:limit])


def match_key(title: str) -> str:
    """Order-insensitive key for caching a title's resolution."""
    return " ".join(sorted(tokens(title)))


def cache_key(title: str) -> str:
    digest = hashlib.sha1(match_key(title).encode("utf-8")).hexdigest()[:16]
    return CACHE_PREFIX + digest


def match_score(deal_title: str, item_title: str) -> float:
    """How well a listing title answers a deal title (0.0 when it cannot).

    A candidate has to carry every model number of the deal (``M20Pro``,
    ``A30s``, ``320``) and at least most of its words: a generated listing title
    usually keeps the product name and drops only the merchandising tail.
    """
    deal_words = tokens(deal_title)
    item_words = set(tokens(item_title))
    if not deal_words or not item_words:
        return 0.0
    unique = list(dict.fromkeys(deal_words))
    shared = [word for word in unique if word in item_words]
    models = _model_tokens(unique)
    if models and any(model not in item_words for model in models):
        return 0.0
    if len(shared) < MIN_SHARED_WORDS:
        return 0.0
    coverage = len(shared) / len(unique)
    return coverage if coverage >= MIN_COVERAGE else 0.0


def _snippet(item: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """The parts of a Creators item a card needs, or None when it has no ASIN."""
    asin = str(item.get("asin") or "").strip().upper()
    if len(asin) != 10:
        return None
    raw = creators_api.item_to_raw(item) or {}
    info_title = str(((item.get("itemInfo") or {}).get("title") or {}).get("displayValue") or "")
    image = ((((item.get("images") or {}).get("primary") or {}).get("large") or {}).get("url") or "")
    return {
        "asin": asin,
        "title": raw.get("title") or info_title,
        "price": raw.get("price"),
        "list_price": raw.get("list_price"),
        "image": raw.get("image") or image,
        "url": raw.get("link") or f"https://www.amazon.com/dp/{asin}",
    }


def best_match(title: str, items: Iterable[Dict[str, Any]],
               price: Optional[float] = None) -> Optional[Dict[str, Any]]:
    """The listing that is unmistakably this product, or None."""
    best: Optional[Dict[str, Any]] = None
    best_rank = (0.0, float("inf"))
    for item in items:
        snippet = _snippet(item)
        if not snippet:
            continue
        score = match_score(title, snippet.get("title") or "")
        if not score:
            continue
        gap = _price_gap(price, snippet.get("price"))
        if gap > MAX_PRICE_GAP:
            continue
        rank = (score, gap)
        if best is None or rank[0] > best_rank[0] or (rank[0] == best_rank[0] and rank[1] < best_rank[1]):
            best = snippet
            best_rank = rank
    return best


def _price_gap(deal_price: Optional[float], item_price: Optional[float]) -> float:
    """How far apart two prices are, as a ratio (1.0 = equal, inf = unknown)."""
    try:
        left, right = float(deal_price), float(item_price)
    except (TypeError, ValueError):
        return 1.0
    if left <= 0 or right <= 0:
        return 1.0
    return max(left / right, right / left)


def _lookup(title: str, search, tag: Optional[str]) -> Optional[Dict[str, Any]]:
    """One SearchItems call, matched strictly to the deal title."""
    items = search(keywords(title), tag=tag, item_count=SEARCH_COUNT,
                   min_price_cents=0, min_saving_percent=0)
    return best_match(title, items or [])


def _fresh(entry: Dict[str, Any], now: datetime) -> bool:
    try:
        at = datetime.fromisoformat(str(entry.get("at", "")).replace("Z", "+00:00"))
    except ValueError:
        return False
    if at.tzinfo is None:
        at = at.replace(tzinfo=timezone.utc)
    ttl = POSITIVE_TTL if entry.get("asin") else NEGATIVE_TTL
    return now - at < ttl


def resolve_items(items: List[Dict[str, Any]], log=print, tag: Optional[str] = None,
                  limit: int = 15, delay: float = 0.4, cache_path: Optional[str] = None,
                  search=None, now: Optional[datetime] = None) -> Dict[str, int]:
    """Give raw feed items without an ASIN its direct Amazon listing.

    Sets ``asin`` and ``merchant_url`` on the item so ``normalize.build_deal``
    rebuilds the card's link as ``/dp/{ASIN}``. Items that already have a listing
    id are left alone; a lookup that finds no trustworthy match is cached as a
    miss and the item keeps no ASIN (the site's gate then decides its fate).
    """
    cache = asin_resolve.load_cache(cache_path) if cache_path else {}
    now = now or datetime.now(timezone.utc)
    stats = {"resolved": 0, "cached": 0, "missed": 0, "skipped": 0, "attempts": 0}
    for raw in items:
        if raw.get("asin") or normalize.extract_asin(raw.get("merchant_url") or "",
                                                      raw.get("link") or ""):
            stats["skipped"] += 1
            continue
        title = normalize.clean_title((raw.get("title") or "").strip())
        if len(title) < 8:
            stats["skipped"] += 1
            continue
        entry = cache.get(cache_key(title))
        if entry and _fresh(entry, now):
            if entry.get("asin"):
                _attach(raw, entry["asin"], entry.get("url"), entry.get("image"))
                stats["cached"] += 1
            else:
                stats["missed"] += 1
            continue
        if stats["attempts"] >= limit:
            stats["skipped"] += 1
            continue
        stats["attempts"] += 1
        try:
            snippet = _lookup(title, search or creators_api.search_items, tag)
        except Exception as exc:  # noqa: BLE001 - one lookup must not stop a run
            log(f"  ! asin search failed ({type(exc).__name__}: {exc})")
            stats["missed"] += 1
            time.sleep(1.0)
            continue
        if snippet:
            cache[cache_key(title)] = {"asin": snippet["asin"], "url": snippet.get("url") or "",
                                       "image": snippet.get("image") or "", "title": snippet.get("title") or "",
                                       "at": normalize.iso(now)}
            _attach(raw, snippet["asin"], snippet.get("url"), snippet.get("image"))
            stats["resolved"] += 1
        else:
            cache[cache_key(title)] = {"asin": "", "at": normalize.iso(now)}
            stats["missed"] += 1
        if delay:
            time.sleep(delay)
    if cache_path:
        asin_resolve.save_cache(cache_path, cache)
    log(f"→ asin search: {stats['resolved']} new, {stats['cached']} cached, "
        f"{stats['missed']} unresolved, {stats['attempts']} lookups")
    return stats


def _attach(raw: Dict[str, Any], asin: str, url: Optional[str], image: Optional[str]) -> None:
    raw["asin"] = asin
    raw["merchant_url"] = url or f"https://www.amazon.com/dp/{asin}"
    if image and not raw.get("image"):
        raw["image"] = image


def resolve_deals(deals: List[Dict[str, Any]], log=print, tag: Optional[str] = None,
                  limit: int = 15, delay: float = 0.4, cache_path: Optional[str] = None,
                  search=None, now: Optional[datetime] = None) -> int:
    """Upgrade archived cards that still link to a search page to their listing.

    Runs on the merged board, so a card collected before this rule existed also
    gets its direct link (and the picture / price it was missing). Returns how
    many cards were upgraded.
    """
    targets = [d for d in deals if not normalize.has_direct_listing(d)]
    if not targets:
        return 0
    upgraded = 0
    pending: List[Dict[str, Any]] = []
    for deal in targets:
        # the product id may already sit in the stored source URL
        asin = normalize.extract_asin(deal.get("url") or "", deal.get("buy_url") or "")
        if asin:
            deal["asin"] = asin
            deal["buy_kind"] = "asin"
            deal["buy_url"] = normalize.merge_amazon_tag(
                f"https://www.amazon.com/dp/{asin}", tag or "")
            deal["amazon_query"] = None
            upgraded += 1
        else:
            pending.append(deal)
    proxies: List[Dict[str, Any]] = []
    for deal in pending:
        proxies.append({"title": deal.get("title") or "", "link": deal.get("url") or "",
                        "image": deal.get("image") or "", "_deal": deal})
    resolve_items(proxies, log=log, tag=tag, limit=limit, delay=delay,
                  cache_path=cache_path, search=search, now=now)
    for proxy in proxies:
        asin = str(proxy.get("asin") or "").strip().upper()
        if not asin:
            continue
        deal = proxy["_deal"]
        deal["asin"] = asin
        deal["buy_kind"] = "asin"
        deal["buy_url"] = normalize.merge_amazon_tag(
            proxy.get("merchant_url") or f"https://www.amazon.com/dp/{asin}", tag or "")
        deal["amazon_query"] = None
        if not deal.get("image") and proxy.get("image"):
            deal["image"] = proxy["image"]
        upgraded += 1
    if upgraded:
        log(f"→ direct Amazon listings resolved for {upgraded} cards")
    return upgraded
