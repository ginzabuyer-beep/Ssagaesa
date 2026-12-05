#!/usr/bin/env python3
"""DealPick collector – pull public deal feeds, normalize them, enrich (optionally with
an LLM) and write data/deals.json for the website.

Examples
    python3 collect.py                              # live feeds, rules only if no API key
    python3 collect.py --source dealnews --limit 60
    python3 collect.py --source sample              # offline demo data
    OPENAI_API_KEY=sk-... python3 collect.py --ai-limit 40
"""

from __future__ import annotations

import argparse
import html
import json
import os
import re
import sys
import traceback
import urllib.error
import urllib.request
from datetime import datetime, timezone
from typing import Any, Dict, List

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "sources"))

import ai_enrich  # noqa: E402
import asin_resolve  # noqa: E402
import asin_search  # noqa: E402
import content_policy  # noqa: E402
import korean  # noqa: E402
import normalize  # noqa: E402
from sources import SOURCES, creators_api  # noqa: E402

CONFIG_PATH = os.path.join(ROOT, "config", "site.json")
DATA_DIR = os.path.join(ROOT, "data")
DEALS_PATH = os.path.join(DATA_DIR, "deals.json")
WEB_DATA_PATH = os.path.join(ROOT, "web", "data", "deals.json")  # static-hosting copy
CODES_PATH = os.path.join(DATA_DIR, "promo_codes.json")
CACHE_PATH = os.path.join(DATA_DIR, "ai_cache.json")
ASIN_CACHE_PATH = os.path.join(DATA_DIR, "asin_cache.json")
IMAGE_CACHE_PATH = os.path.join(DATA_DIR, "image_cache.json")
AMAZON_IMAGE = "https://m.media-amazon.com/images/P/{asin}.01._SCLZZZZZZZ_.jpg"
AMAZON_DP = "https://www.amazon.com/dp/{asin}"
IMAGE_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/122.0 Safari/537.36")
LOG_DIR = os.path.join(HERE, "logs")


def log_line(message: str, quiet: bool = False) -> None:
    if not quiet:
        print(message, flush=True)
    try:
        os.makedirs(LOG_DIR, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        with open(os.path.join(LOG_DIR, f"{stamp}.log"), "a", encoding="utf-8") as fh:
            fh.write(f"{datetime.now(timezone.utc).isoformat()} {message}\n")
    except OSError:
        pass


def load_json(path: str, default: Any) -> Any:
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def write_json(path: str, payload: Any) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=1)
        fh.write("\n")
    os.replace(tmp, path)


def refill_amazon(current: List[Dict[str, Any]], args: argparse.Namespace,
                  status: Dict[str, Any], log) -> List[Dict[str, Any]]:
    """Top up a thin Amazon slice from the dedicated Amazon feeds.

    A general feed only carries a few Amazon deals per slice, so when the batch is
    smaller than the target we pull the Amazon store feed (DealNews) and the
    Amazon search slice (Slickdeals) until enough Amazon items are collected.
    """
    target = args.min_items
    plans = (
        ("amazon", "fetch"),
        ("slickdeals", "fetch_amazon"),
    )
    for name, fn_name in plans:
        if len(current) >= target:
            break
        if name in getattr(args, "fetched_sources", set()):
            continue  # that feed was already read this run
        module = SOURCES.get(name)
        fetcher = getattr(module, fn_name, None) if module else None
        if not fetcher:
            continue
        label = f"{name}:{fn_name}"
        log(f"  → refill via {label} (target {target}) …")
        try:
            extra = fetcher(limit=max(args.limit, 100))
        except Exception as exc:  # noqa: BLE001 - a failed refill must not stop the run
            status[label] = {"ok": False, "error": f"{exc.__class__.__name__}: {exc}", "items": 0, "refill": True}
            log(f"  ! refill {label} failed: {exc.__class__.__name__}: {exc}")
            continue
        kept = [raw for raw in extra if normalize.is_amazon_item(raw)]
        known = {_raw_key(raw) for raw in current}
        fresh = [raw for raw in kept if _raw_key(raw) not in known]
        current.extend(fresh)
        status[label] = {"ok": True, "items": len(kept), "added": len(fresh), "refill": True}
        log(f"  {label}: {len(kept)} Amazon items, {len(fresh)} new")
    return current


def fetch_site_feedback(domain: str, log, timeout: int = 10) -> Dict[str, Dict[str, int]]:
    """Vote counts from the live site's /api/feedback ({} when it is not set up).

    Each entry carries ``works``, ``expired`` and ``streak`` — how many "안 돼요"
    votes came in a row with no "됐어요" in between.
    """
    domain = str(domain or "").strip().rstrip("/")
    if not domain.startswith("https://"):
        return {}
    req = urllib.request.Request(domain + "/api/feedback",
                                 headers={"Accept": "application/json", "User-Agent": "ssagaesa-collector"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read(2_000_000).decode("utf-8"))
    except Exception as exc:  # not configured (503), offline, bad JSON: votes are optional
        log(f"  feedback: not available ({exc.__class__.__name__})")
        return {}
    out: Dict[str, Dict[str, int]] = parse_feedback_payload(data)
    log(f"  feedback: votes on {len(out)} deals")
    return out


def parse_feedback_payload(data: Any) -> Dict[str, Dict[str, int]]:
    """``{"<id>": {works, expired, streak}}`` from an /api/feedback answer."""
    out: Dict[str, Dict[str, int]] = {}
    if isinstance(data, dict):
        for deal_id, entry in data.items():
            if isinstance(entry, dict):
                try:
                    out[str(deal_id)] = {"works": max(0, int(entry.get("works") or 0)),
                                         "expired": max(0, int(entry.get("expired") or 0)),
                                         "streak": max(0, int(entry.get("streak") or 0))}
                except (TypeError, ValueError):
                    continue
    return out


def verify_with_creators(deals: List[Dict[str, Any]], tag: str, log,
                         min_price: float = 20.0) -> Dict[str, Any]:
    """Check archived ASINs against the official Creators API.

    Fills blank prices/list prices/discounts/images from OffersV2 + Images and
    reports the cards that are no longer sellable or no longer a deal, so the
    caller can drop them. A failure here must never stop the run: the feeds
    already delivered their items and the site keeps working with what it has.
    """
    log("→ Amazon Creators API: verifying ASINs (OffersV2 + Images) …")
    try:
        stats = creators_api.enrich_deals(deals, tag, min_price=min_price)
    except Exception as exc:  # noqa: BLE001 - verification is a bonus, not a dependency
        log(f"  ! creators verification failed: {exc.__class__.__name__}: {exc}")
        return {"ok": False, "error": f"{exc.__class__.__name__}: {exc}"}
    dropped = stats.get("dropped") or []
    log(f"  creators: {stats.get('items', 0)}/{stats.get('checked', 0)} ASINs answered, "
        f"{stats.get('updated', 0)} cards updated, {len(dropped)} cards dropped")
    return stats


def _raw_key(raw: Dict[str, Any]) -> str:
    return normalize.canonical_url(raw.get("link") or "") or (raw.get("title") or "").strip().lower()


def attach_amazon_images(deals: List[Dict[str, Any]], log, limit: int = 80,
                         timeout: int = 8, page_limit: int = 12) -> int:
    """Fill a missing card image from Amazon, using the ASIN.

    Amazon's image host answers a 1x1 pixel for ASINs for which the /images/P/
    path has no picture (most new listings), so every candidate is verified
    before it reaches a card. When the plain path fails, the product page's own
    main image (og:image / landingImage hiRes URL) is tried, which covers those
    newer ASINs. Results are cached; the site still serves Amazon's URL, never a
    copy. Returns the number of cards filled.
    """
    cache = load_json(IMAGE_CACHE_PATH, {})
    now = datetime.now(timezone.utc)
    added = 0
    checks = 0
    page_checks = 0
    for d in deals:
        if d.get("image") or not d.get("asin"):
            continue
        asin = str(d["asin"]).upper()
        entry = cache.get(asin)
        fresh = bool(entry) and entry.get("v") == 2
        if fresh and entry.get("ok"):
            d["image"] = entry.get("src") or AMAZON_IMAGE.format(asin=asin)
            added += 1
            continue
        if fresh:
            continue  # already checked under the current rules, no picture
        if checks >= limit:
            continue
        checks += 1
        src = ""
        if _image_url_ok(AMAZON_IMAGE.format(asin=asin), timeout):
            src = AMAZON_IMAGE.format(asin=asin)
        elif page_checks < page_limit:
            page_checks += 1
            src = _amazon_page_image(asin, timeout)
        cache[asin] = {"v": 2, "ok": bool(src), "src": src, "at": normalize.iso(now)}
        if src:
            d["image"] = src
            added += 1
    if checks:
        write_json(IMAGE_CACHE_PATH, cache)
    if added:
        log(f"→ amazon images attached to {added} cards")
    return added


def _amazon_image_exists(asin: str, timeout: int) -> bool:
    return _image_url_ok(AMAZON_IMAGE.format(asin=asin), timeout)


def _image_url_ok(url: str, timeout: int) -> bool:
    """True when the URL is a real picture, not Amazon's 1x1 placeholder."""
    req = urllib.request.Request(url, headers={"User-Agent": IMAGE_UA})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if resp.status != 200:
                return False
            length = resp.headers.get("Content-Length")
            if length and int(length) <= 1000:
                return False
            if length and int(length) > 1000:
                return True
            return len(resp.read(2048)) > 1000
    except (urllib.error.URLError, TimeoutError, OSError, ValueError):
        return False


_HI_RES = re.compile(r'"hiRes":"(https://m\.media-amazon\.com/images/I/[^"]+)"')
_LANDING_IMAGE = re.compile(r'id="landingImage"[^>]*data-a-dynamic-image="([^"]+)"')


def _amazon_page_image(asin: str, timeout: int) -> str:
    """The product page's own main image for an ASIN ('' when not found)."""
    url = AMAZON_DP.format(asin=asin)
    req = urllib.request.Request(
        url,
        headers={"User-Agent": IMAGE_UA, "Accept-Language": "en-US,en;q=0.9"},
    )
    try:
        with urllib.request.urlopen(req, timeout=max(timeout, 10)) as resp:
            if resp.status != 200:
                return ""
            page = resp.read(900_000).decode("utf-8", errors="replace")
    except (urllib.error.URLError, TimeoutError, OSError, ValueError):
        return ""
    # The page's own main image is the most reliable: landingImage keeps the
    # gallery's primary picture in its data-a-dynamic-image JSON. The first
    # hiRes entry is the fallback (page layouts differ by variant).
    src = ""
    landing = _LANDING_IMAGE.search(page)
    if landing:
        decoded = html.unescape(landing.group(1))
        inner = re.search(r'"(https://m\.media-amazon\.com/images/I/[^"]+)"', decoded)
        if inner:
            src = inner.group(1)
    if not src:
        match = _HI_RES.search(page)
        if match:
            src = match.group(1)
    if not src:
        return ""
    src = src.replace("\\/", "/")
    return src if _image_url_ok(src, timeout) else ""


def run(args: argparse.Namespace) -> int:
    os.makedirs(DATA_DIR, exist_ok=True)
    config = load_json(CONFIG_PATH, {})
    if not config:
        log_line(f"! config not found at {CONFIG_PATH}")
        return 2

    existing_payload = load_json(DEALS_PATH, {})
    archived: List[Dict[str, Any]] = existing_payload.get("deals", [])
    existing, non_amazon_archived = normalize.filter_amazon_deals(archived)
    if non_amazon_archived:
        log_line(f"→ amazon-only: dropped {non_amazon_archived} archived non-Amazon deals")
    existing, blocked_archived = content_policy.filter_blocked_deals(existing)
    if blocked_archived["book"] or blocked_archived["adult"] or blocked_archived["mens_outerwear"]:
        log_line(f"→ content policy: dropped {blocked_archived['book']} book + "
                 f"{blocked_archived['adult']} adult + "
                 f"{blocked_archived['mens_outerwear']} men's jacket deals from the archive")
    promo_only = normalize.is_promo_only(config)
    signal_gate = normalize.requires_deal_signal(config)
    no_code_archived = 0
    if promo_only:
        existing, no_code_archived = normalize.filter_promo_deals(existing)
        if no_code_archived:
            log_line(f"→ promo-code-only: dropped {no_code_archived} archived deals without a code")
    elif signal_gate:
        existing, no_code_archived = normalize.filter_signal_deals(existing)
        if no_code_archived:
            log_line(f"→ evidence gate: dropped {no_code_archived} archived deals with no code "
                     f"and no verified price drop")
    floor = normalize.min_deal_price(config)
    under_floor = 0
    if floor:
        existing, under_floor = normalize.filter_min_price(existing, floor)
        if under_floor:
            log_line(f"→ price floor ${floor:,.0f}: dropped {under_floor} archived deals below it")

    # Promo codes go stale: a code from last week is a wasted click. Measured from
    # the source's own publication date when it is the older of the two stamps.
    stale: Dict[str, int] = {"promo_age": 0, "max_age": 0}
    existing, stale_existing = normalize.expire_stale_deals(existing, config)
    for key, value in stale_existing.items():
        stale[key] += value
    if stale_existing["promo_age"] or stale_existing["max_age"]:
        log_line(f"→ age limits: dropped {stale_existing['promo_age']} archived promo codes older "
                 f"than {normalize.promo_max_age_hours(config) or 0:g}h and "
                 f"{stale_existing['max_age']} deals older than "
                 f"{normalize.max_age_hours(config) or 0:g}h")

    tag = (
        os.environ.get("AMAZON_ASSOC_TAG", "").strip()
        or config.get("amazon_assoc_tag", "").strip()
        or config.get("affiliate_tag", "")
    )
    direct_gate = normalize.requires_direct_asin(config)
    asin_stats: Dict[str, Any] = {}

    sources = [s.strip() for s in args.source.split(",") if s.strip()]
    args.fetched_sources = set(sources)
    offline_only = sources == ["sample"]  # demo/test run: no extra network pulls
    source_status: Dict[str, Any] = {}
    raw_items: List[Dict[str, Any]] = []

    for name in sources:
        module = SOURCES.get(name)
        if not module:
            log_line(f"! unknown source '{name}' (have: {', '.join(SOURCES)})")
            source_status[name] = {"ok": False, "error": "unknown source", "items": 0}
            continue
        # A source that needs credentials (the Creators API) reports itself
        # unready instead of failing: local runs and forks have no secrets.
        readiness = getattr(module, "configured", None)
        if callable(readiness) and not readiness():
            log_line(f"  {name}: skipped (credentials not configured)")
            source_status[name] = {"ok": True, "items": 0, "skipped": "not configured"}
            continue
        log_line(f"→ fetching {name} …")
        try:
            items = module.fetch(limit=args.limit)
            raw_items.extend(items)
            source_status[name] = {"ok": True, "items": len(items)}
            log_line(f"  {name}: {len(items)} items")
        except Exception as exc:  # noqa: BLE001 - one bad feed must not stop a run
            source_status[name] = {"ok": False, "error": f"{exc.__class__.__name__}: {exc}", "items": 0}
            log_line(f"  ! {name} failed: {exc.__class__.__name__}: {exc}")
            if args.verbose:
                traceback.print_exc()

    if args.fallback_sample and not raw_items:
        log_line("→ no live items, falling back to the offline sample feed")
        raw_items = SOURCES["sample"].fetch(limit=args.limit)
        source_status["sample"] = {"ok": True, "items": len(raw_items), "fallback": True}
        offline_only = True

    # --- Amazon-only gate ------------------------------------------------- #
    # Feeds mix stores; only Amazon listings may reach the site.
    other_count = sum(1 for raw in raw_items if not normalize.is_amazon_item(raw))
    raw_items = [raw for raw in raw_items if normalize.is_amazon_item(raw)]
    if other_count:
        log_line(f"→ amazon-only filter: dropped {other_count} non-Amazon items, kept {len(raw_items)}")

    min_items = args.min_items
    if min_items is None:
        min_items = int(config.get("collector", {}).get("min_amazon_items", 40) or 40)
    args.min_items = min_items
    if len(raw_items) < min_items and not offline_only and not (promo_only or signal_gate):
        log_line(f"→ only {len(raw_items)} Amazon items (< {min_items}); refilling from the Amazon feeds …")
        raw_items = refill_amazon(raw_items, args, source_status, log_line)
        log_line(f"→ amazon refill finished with {len(raw_items)} raw Amazon items")

    incoming: List[Dict[str, Any]] = []
    skipped = 0
    if direct_gate and not offline_only and creators_api.configured():
        # A card must name its exact listing: try to identify the products the
        # feeds named without a product URL before the gate drops them.
        log_line("→ direct ASIN: identifying products the feeds left unidentified …")
        try:
            asin_stats["items"] = asin_search.resolve_items(
                raw_items, log=log_line, tag=tag, limit=args.asin_search_limit,
                cache_path=ASIN_CACHE_PATH,
            )
        except Exception as exc:  # noqa: BLE001 - resolution is a bonus, not a dependency
            log_line(f"  ! asin search failed: {exc.__class__.__name__}: {exc}")
            asin_stats["items"] = {"error": f"{exc.__class__.__name__}: {exc}"}
    for raw in raw_items:
        deal = normalize.build_deal(raw, config)
        if deal:
            incoming.append(deal)
        else:
            skipped += 1
    if promo_only:
        log_line(f"→ normalized {len(incoming)} promo-code deals "
                 f"({skipped} skipped: no usable price or no promo code)")
    else:
        codes_in = sum(1 for d in incoming if d.get("deal_kind") == "code")
        drops_in = sum(1 for d in incoming if d.get("deal_kind") == "drop")
        log_line(f"→ normalized {len(incoming)} deals ({codes_in} promo-code, {drops_in} price-drop; "
                 f"{skipped} skipped: no price, no code and no price-drop proof)")
    merged = normalize.merge_deals(existing, incoming, config)

    # shoppers' "works / didn't work" votes live with the site; pull them in so
    # reported and aged-out promo codes leave the board
    fb_path = os.path.join(DATA_DIR, "feedback.json")
    fb_store = load_json(fb_path, {})
    if not offline_only:
        remote = fetch_site_feedback(config.get("domain", ""), log_line)
        if remote:
            fb_store = remote
            if not args.dry_run:
                write_json(fb_path, fb_store)
    merged, pruned = normalize.prune_codes(merged, fb_store, config)
    if pruned["reported"] or pruned["aged"] or pruned["streaked"]:
        streak_limit = int((config.get("collector") or {}).get("consecutive_expired_limit", 0) or 0)
        log_line(f"→ promo codes: {pruned['reported']} dropped after shopper reports, "
                 f"{pruned['streaked']} dropped after {streak_limit} \"안 돼요\" in a row, "
                 f"{pruned['aged']} aged out")
    merged, siblings = creators_api.dedupe_families(merged)
    if siblings:
        log_line(f"→ creators: {siblings} colour/size siblings of cards already on the board dropped")
    for aisle, cap in ((config.get("collector") or {}).get("category_caps") or {}).items():
        merged, over = normalize.cap_category(merged, aisle, int(cap or 0))
        if over:
            log_line(f"→ {aisle}: {over} cards over the cap of {cap} dropped")
    log_line(f"→ archive now holds {len(merged)} live deals")

    merged, stale_merged = normalize.expire_stale_deals(merged, config)
    for key, value in stale_merged.items():
        stale[key] += value
    if stale_merged["promo_age"] or stale_merged["max_age"]:
        log_line(f"→ age limits: dropped {stale_merged['promo_age']} promo codes and "
                 f"{stale_merged['max_age']} deals that are too old")

    creators_stats: Dict[str, Any] = {}
    if creators_api.configured() and not offline_only:
        creators_stats = verify_with_creators(merged, tag, log_line, min_price=floor or 20.0)
        dropped_ids = set(creators_stats.pop("dropped", []) or [])
        if dropped_ids:
            before = len(merged)
            merged = [d for d in merged if d["id"] not in dropped_ids]
            creators_stats["dropped_cards"] = before - len(merged)
            log_line(f"→ creators: {before - len(merged)} cards dropped (out of stock / no longer a deal)")
        elif creators_stats.get("ok"):
            creators_stats["dropped_cards"] = 0
    if args.resolve_asins and normalize.is_amazon_only(config) and not offline_only:
        log_line("→ linking deals to their Amazon product page …")
        asin_resolve.backfill(merged, tag, ASIN_CACHE_PATH, log=log_line,
                              limit=args.asin_limit, delay=0.6,
                              page_limit=args.asin_page_limit)
    if direct_gate and not offline_only and creators_api.configured():
        # Archived cards that still point at a search page get one more chance to
        # name their listing before the gate takes them off the board.
        try:
            asin_stats["cards"] = asin_search.resolve_deals(
                merged, log=log_line, tag=tag, limit=args.asin_search_limit,
                cache_path=ASIN_CACHE_PATH,
            )
        except Exception as exc:  # noqa: BLE001 - a failed lookup must not stop the run
            log_line(f"  ! asin search failed: {exc.__class__.__name__}: {exc}")
    dropped_no_link = 0
    if direct_gate:
        before = len(merged)
        merged, dropped_no_link = normalize.filter_direct_asin_deals(merged, config)
        if dropped_no_link:
            log_line(f"→ direct-link gate: dropped {dropped_no_link} of {before} cards with no "
                     f"Amazon product page (the site never links to a search page)")

    overlay = load_json(CODES_PATH, {"codes": []})
    added_codes = normalize.apply_code_overlay(merged, overlay)
    if added_codes:
        log_line(f"→ curated promo codes applied to {added_codes} deals")

    ai_count = 0
    ai_mode = "off"
    warnings: List[str] = []
    brand_ko = config.get("brand_local") or config.get("brand", "싸게사")
    domain = (config.get("domain") or "ssagaesa.com").replace("https://", "").replace("http://", "").strip("/")
    if args.ai:
        cache = ai_enrich.load_cache(CACHE_PATH)
        log_line(f"→ AI 보강 (model={os.environ.get('OPENAI_MODEL', ai_enrich.DEFAULT_MODEL)}) …")
        ai_count, warnings = ai_enrich.enrich(
            merged,
            config.get("categories", []),
            cache,
            limit=args.ai_limit,
            brand=brand_ko,
            domain=domain,
            log=log_line,
        )
        ai_enrich.save_cache(CACHE_PATH, cache)
        ai_mode = "openai" if ai_count else ("unavailable" if warnings else "off")
        if ai_count:
            log_line(f"→ AI 보강된 딜 {ai_count}개")

    # id-dependent fields are rebuilt only for new/renamed items so links stay stable
    # keep the public vote counters inside deals.json as well, so static hosting shows them
    if not offline_only:
        attach_amazon_images(merged, log_line)
    for d in merged:
        d["slug"] = f"{normalize.slugify(d['title'])}-{d['id'][:4]}"
        # re-tag every Amazon link, archived cards included, so a tag change propagates
        d["buy_url"] = normalize.merge_amazon_tag(d.get("buy_url") or "", tag)
        if args.refresh_copy and d.get("enriched_by") != "openai":
            d.pop("summary_ko", None)
            d.pop("threads_post", None)
        korean.attach_copy(d, brand_ko, domain)
        entry = fb_store.get(d["id"]) or {}
        d["feedback"] = {
            "works": int(entry.get("works", 0) or 0),
            "expired": int(entry.get("expired", 0) or 0),
            "streak": int(entry.get("streak", 0) or 0),
        }

    with_codes = sum(1 for d in merged if normalize.has_promo_code(d))
    with_drops = sum(1 for d in merged if d.get("deal_kind") == "drop")
    with_pct = sum(1 for d in merged if d.get("discount_pct"))
    with_asin = sum(1 for d in merged if d.get("asin"))
    search_links = sum(1 for d in merged
                       if normalize.is_search_link(d.get("buy_url") or "")
                       or not normalize.has_direct_listing(d))
    payload = {
        "meta": {
            "brand": config.get("brand", "SSAGAESA"),
            "brand_local": config.get("brand_local", "싸게사"),
            "tagline": config.get("tagline", ""),
            "domain": config.get("domain", "https://ssagaesa.com"),
            "categories": config.get("categories", []),
            "generated_at": normalize.iso(datetime.now(timezone.utc)),
            "refresh_minutes": config.get("collector", {}).get("refresh_minutes", 30),
            "sources": source_status,
            "filter": {
                "amazon_only": normalize.is_amazon_only(config),
                "promo_code_only": promo_only,
                "require_deal_signal": signal_gate,
                "min_drop_percent": normalize.MIN_DROP_PCT,
                "min_price": floor or 0,
                "dropped_non_amazon": non_amazon_archived + other_count,
                "dropped_no_evidence": no_code_archived,
                "dropped_under_price": under_floor,
                "dropped_books": blocked_archived["book"],
                "dropped_adult": blocked_archived["adult"],
                "dropped_mens_outerwear": blocked_archived["mens_outerwear"],
                "dropped_unusable": skipped,
                "require_direct_asin": direct_gate,
                "promo_max_age_hours": normalize.promo_max_age_hours(config) or 0,
                "max_age_hours": normalize.max_age_hours(config) or 0,
                "dropped_no_direct_link": dropped_no_link,
                "dropped_stale_codes": stale["promo_age"],
                "dropped_reported_codes": pruned["reported"],
                "dropped_streak_codes": pruned["streaked"],
                "dropped_stale": stale["max_age"],
            },
            "creators_api": creators_stats,
            "asin_search": asin_stats,
            "counts": {
                "deals": len(merged),
                "amazon_deals": sum(1 for d in merged if normalize.is_amazon_deal(d)),
                "direct_asin_links": with_asin,
                "search_links": search_links,
                "promo_codes": with_codes,
                "price_drops": with_drops,
                "discounts": with_pct,
                "ai_enriched": ai_count,
            },
            "ai_mode": ai_mode,
            "warnings": warnings,
        },
        "deals": merged,
    }

    if args.dry_run:
        log_line("→ dry run: nothing written")
    else:
        write_json(DEALS_PATH, payload)
        # a copy inside web/ so the folder can be published as a static site as-is
        write_json(WEB_DATA_PATH, payload)
        write_json(os.path.join(ROOT, "web", "data", "feedback.json"), load_json(os.path.join(DATA_DIR, "feedback.json"), {}))
        write_json(os.path.join(ROOT, "web", "data", "runtime.json"),
                   {"api": False, "generated_at": payload["meta"]["generated_at"]})
        log_line(f"→ wrote {DEALS_PATH} ({len(merged)} deals, {with_codes} with codes, "
                 f"{with_drops} verified price drops)")

    ok_sources = [n for n, s in source_status.items() if s.get("ok")]
    if not merged:
        log_line("! no deals collected")
        return 1
    if not ok_sources and not existing:
        return 1
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Collect and normalize deal-feed items.")
    parser.add_argument("--source", default="amazon,dealnews,slickdeals-promo,salesaholic,savewithmia,camel,creators",
                        help="comma separated: " + ", ".join(SOURCES))
    parser.add_argument("--limit", type=int, default=100, help="raw items per source")
    parser.add_argument("--min-items", type=int, default=None,
                        help="keep pulling the Amazon feeds until this many Amazon items are collected "
                             "(default: collector.min_amazon_items in config, else 40)")
    parser.add_argument("--ai", dest="ai", action="store_true", default=True,
                        help="AI enrichment when OPENAI_API_KEY is set (default: on)")
    parser.add_argument("--no-ai", dest="ai", action="store_false")
    parser.add_argument("--ai-limit", type=int, default=40, help="max deals sent to the AI per run")
    parser.add_argument("--fallback-sample", action="store_true",
                        help="use the offline sample feed when every live source fails")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--refresh-copy", action="store_true",
                        help="regenerate the rule-based Korean summary/Threads copy for archived deals")
    parser.add_argument("--asin-limit", type=int, default=60,
                        help="max DealNews click links to resolve to Amazon ASINs per run")
    parser.add_argument("--asin-page-limit", type=int, default=8,
                        help="max DealNews item pages to read when a click id alone is not enough")
    parser.add_argument("--no-asin-resolve", dest="resolve_asins", action="store_false", default=True,
                        help="skip the ASIN lookup (a card that then has no product page is dropped)")
    parser.add_argument("--asin-search-limit", type=int, default=15,
                        help="max Creators SearchItems lookups per run when a deal has no ASIN")
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args()
    return run(args)


if __name__ == "__main__":
    raise SystemExit(main())
