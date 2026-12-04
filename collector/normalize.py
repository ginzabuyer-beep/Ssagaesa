"""Normalization of messy deal-feed items into DealPick deal records.

Everything here is pure standard library so the collector runs on any Python 3.9+.
The rules deliberately stay conservative: when a price, a list price or a promo
code cannot be read from the source text we leave the field empty instead of
inventing one.
"""

from __future__ import annotations

import hashlib
import html
import os
import re
import unicodedata
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Iterable, List, Optional
from urllib.parse import urlparse, parse_qsl, urlencode, urlunparse, quote_plus

from classify import classify
from korean import attach_copy

# --------------------------------------------------------------------------- #
# Text helpers
# --------------------------------------------------------------------------- #

_WS = re.compile(r"\s+")
_TAG = re.compile(r"<[^>]+>")
_SCRIPT_STYLE = re.compile(r"<(script|style)[^>]*>.*?</\1>", re.I | re.S)


def strip_html(raw: Optional[str]) -> str:
    """HTML -> plain text (entities decoded, CDATA leftovers removed)."""
    if not raw:
        return ""
    text = re.sub(r"<!\[CDATA\[(.*?)\]\]>", r"\1", raw, flags=re.S)
    text = _SCRIPT_STYLE.sub(" ", text)
    text = re.sub(r"<br\s*/?>", " ", text, flags=re.I)
    text = _TAG.sub(" ", text)
    text = html.unescape(text)
    text = html.unescape(text)  # feeds are frequently double-escaped
    text = text.replace("\u00a0", " ")
    return _WS.sub(" ", text).strip()


_SMALL_WORDS = {
    "a", "an", "and", "as", "at", "but", "by", "for", "from", "in", "into",
    "of", "on", "or", "the", "to", "w", "vs", "with",
}
_KEEP_UPPER = {"usb", "led", "tv", "pc", "hd", "4k", "8k", "ssd", "hdd", "gps", "rgb", "diy"}


def smart_title(text: str) -> str:
    """Title-case an all-lowercase feed title without wrecking brand casing."""
    if not text:
        return text
    letters = [c for c in text if c.isalpha()]
    if not letters:
        return text
    upper_ratio = sum(1 for c in letters if c.isupper()) / len(letters)
    if upper_ratio > 0.15:  # already has intentional casing (Anker, USB-C, mAh...)
        return text
    words = text.split(" ")
    out: List[str] = []
    for i, w in enumerate(words):
        core = w.strip("()[]\",'/")
        if not core:
            out.append(w)
            continue
        if core.lower() in _KEEP_UPPER:
            out.append(w.upper())
        elif core.lower() in _SMALL_WORDS and i not in (0, len(words) - 1):
            out.append(w.lower())
        elif any(ch.isdigit() for ch in core) and len(core) <= 4:
            out.append(w)
        else:
            out.append(w[:1].upper() + w[1:])
    return " ".join(out)


# --------------------------------------------------------------------------- #
# Title / description cleanup
# --------------------------------------------------------------------------- #

_TITLE_PRICE_TAIL = re.compile(
    r"\s+(?:for|only|at|now)\s+(?:from\s+)?\$[\d,]+(?:\.\d{1,2})?\b.*$", re.I
)
# convenience-store feed titles often lead with the price ("$19.99: …", "$39, Amz, …")
_TITLE_PRICE_HEAD = re.compile(r"^\$\s?[\d,]+(?:\.\d{1,2})?\s*\*?\s*[:|,\u2013-]+\s*", re.I)
_TITLE_STORE_HEAD = re.compile(r"^(?:amz|amazon)(?:\.com)?\s*[:,-]\s*", re.I)
_TITLE_STORE_TAIL = re.compile(r"\s+(?:at|on)\s+amazon(?:\.com)?\s*$", re.I)
_TITLE_BARE_PRICE = re.compile(r"\s*\$[\d,]+(?:\.\d{1,2})?\s*$")
_TITLE_TAILS = [
    re.compile(r"\s*\+\s*free (?:shipping|s&h|s/h|delivery).*$", re.I),
    re.compile(r"\s+w/\s*\$[\d,.]+\s*(?:purchase|minimum|min|order)?.*$", re.I),
    re.compile(r"\s+w/\s*(?:s&s|subscribe\s*&\s*save).*$", re.I),
    re.compile(r"\s+w/\s*prime.*$", re.I),
    re.compile(r"\s*\((?:w/|with)\s.*?\)$", re.I),
    re.compile(r"\s+deal ends?\s.*$", re.I),
    re.compile(r"\s+free shipping.*$", re.I),
    _TITLE_BARE_PRICE,
]


def clean_title(raw: str) -> str:
    title = strip_html(raw)
    title = title.replace("\u2019", "'").replace("\u201c", '"').replace("\u201d", '"')
    for _ in range(3):
        before = title
        title = _TITLE_PRICE_TAIL.sub("", title)
        title = _TITLE_PRICE_HEAD.sub("", title)
        title = _TITLE_STORE_HEAD.sub("", title)
        title = _TITLE_STORE_TAIL.sub("", title)
        for pat in _TITLE_TAILS:
            title = pat.sub("", title)
        if title == before:
            break
    title = title.strip(" -–—|,:;.")
    title = _WS.sub(" ", title)
    title = smart_title(title)
    if len(title) > 140:
        title = title[:137].rstrip(" ,;:-") + "..."
    return title


_CTA_SENTENCE = re.compile(r"^(?:buy|shop|see|check out|get)\b.*\b(?:now|at|here)\b", re.I)
_SKIP_SENTENCE = re.compile(
    r"^(?:shipping|ships?|order|orders|available|thumb score|free shipping|deal ends)\b",
    re.I,
)


def clean_description(raw: str, max_len: int = 230) -> str:
    text = strip_html(raw)
    # cut the feed's feature blurb list ("Features ...") which we do not show
    text = re.split(r"\s+Features\s+", text)[0]
    # the call-to-action tail is never part of the copy
    text = re.split(r"\s+(?:Buy|Shop|See|Get) Now at\b", text)[0]
    sentences = re.split(r"(?<=[.!?])\s+", text)
    keep: List[str] = []
    for s in sentences:
        s = s.strip()
        if not s or _CTA_SENTENCE.match(s) or _SKIP_SENTENCE.match(s):
            continue
        keep.append(s)
        if len(" ".join(keep)) >= max_len:
            break
    out = " ".join(keep).strip()
    if not out:
        out = text[:max_len].strip()
    if len(out) > max_len:
        out = out[: max_len - 1].rsplit(" ", 1)[0].rstrip(" ,;:-") + "…"
    return out


# --------------------------------------------------------------------------- #
# Money
# --------------------------------------------------------------------------- #

_MONEY = r"\$ ?([\d,]+(?:\.\d{1,2})?)"
_RANGE = re.compile(r"\$\s?[\d,]+(?:\.\d{1,2})?\s*(?:to|\u2013|-)\s*\$\s?[\d,]+", re.I)
_BAD_AFTER = re.compile(r"^\s*(?:off|coupon|credit|rebate|gift|of\b|each\b)", re.I)
_BAD_BEFORE = re.compile(
    r"(?:save|saving|savings|spend|order of|orders of|extra|total|worth|value of)\s*$", re.I
)


def _to_float(s: str) -> Optional[float]:
    try:
        return float(s.replace(",", ""))
    except (TypeError, ValueError):
        return None


def _plausible_price(v: Optional[float]) -> bool:
    return v is not None and 0.49 <= v <= 50000


def parse_money(text: str) -> Dict[str, Optional[float]]:
    """Read current price, original (list) price and an explicit % off from text."""
    text = text or ""
    low = text.lower()
    current: Optional[float] = None

    if _RANGE.search(text):  # "from $70 to $100" is a range, not a product price
        pct = None
        m = re.search(r"(\d{1,2})\s*%\s*off", low)
        if m and 1 <= int(m.group(1)) <= 95:
            pct = int(m.group(1))
        return {"price": None, "list_price": None, "discount_pct": pct, "range": True}

    def _clean(m: re.Match) -> Optional[float]:
        tail = text[m.end(): m.end() + 14]
        head = text[max(0, m.start() - 16): m.start()]
        if _BAD_AFTER.match(tail) or _BAD_BEFORE.search(head):
            return None
        v = _to_float(m.group(1))
        return v if _plausible_price(v) else None

    for pat in (
        r"\bfor\s+" + _MONEY,
        r"\b(?:only|just|now|at)\s+" + _MONEY,
        r"(?:marked down to|price drop(?:ped)? to|priced at|drops? to)\s+" + _MONEY,
        _MONEY + r"\s*(?:w/|with)\s+(?:s&s|subscribe|prime|coupon|promo|code)",
    ):
        for m in re.finditer(pat, low):
            v = _clean(m)
            if v:
                current = v
                break
        if current:
            break

    # "marked down to $86.32 from $269.74" – prefer the explicit "to" price
    m = re.search(r"down to\s+" + _MONEY, low)
    if m:
        v = _clean(m)
        if v:
            current = v

    if current is None:
        m = re.search(_MONEY, text)
        if m:
            current = _clean(m)

    original: Optional[float] = None
    for pat in (
        r"\bfrom(?: the)?\s+" + _MONEY,
        _MONEY + r"\s*(?:list price|msrp|retail price|reg\.? price)",
        r"(?:was|regularly|originally|retails? (?:for|at)|list price of|reg\.)\s+" + _MONEY,
        r"list(?:ed)? (?:at|for)\s+" + _MONEY,
    ):
        for m in re.finditer(pat, low):
            v = _to_float(m.group(1))
            if _plausible_price(v) and current is not None and v > current * 1.02:
                original = v
                break
        if original:
            break

    pct: Optional[int] = None
    m = re.search(r"(\d{1,2})\s*%\s*off", low)
    if m:
        v = int(m.group(1))
        if 1 <= v <= 95:
            pct = v

    if original and current and original > current:
        computed = int(round((1 - current / original) * 100))
        if 1 <= computed <= 95:
            pct = computed

    return {"price": current, "list_price": original, "discount_pct": pct, "range": False}


# --------------------------------------------------------------------------- #
# Promo codes
# --------------------------------------------------------------------------- #

_CODE_STOPWORDS = {
    "OFF", "CODE", "ONLY", "SAVE", "AND", "THE", "FOR", "DEAL", "SALE", "SHIP",
    "FREE", "MORE", "OFFER", "COUPON", "PROMO", "NOW", "TODAY", "ORDER", "THIS",
    "DEALNEWS", "AMAZON", "WALMART", "TARGET", "EBAY", "BESTBUY", "STORE", "SITEWIDE",
}


def _valid_code(code: str) -> bool:
    code = code.strip(" .,;:!?\"'()[]")
    if not (3 <= len(code) <= 24):
        return False
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", code):
        return False
    up = code.upper()
    if up in _CODE_STOPWORDS:
        return False
    if not any(ch.isdigit() for ch in code) and len(code) < 6:
        return False
    return True


_CODE_PATTERNS = (
    r"promo\s*code[:\s\"']*([A-Za-z0-9][A-Za-z0-9_-]{2,23})",
    r"coupon\s*code[:\s\"']*([A-Za-z0-9][A-Za-z0-9_-]{2,23})",
    r"(?:use|enter|apply|with)\s+(?:the\s+)?code[:\s\"']*([A-Za-z0-9][A-Za-z0-9_-]{2,23})",
    r"code[:\s\"']+([A-Za-z0-9][A-Za-z0-9_-]{2,23})",
)


def extract_code(text: str) -> Optional[str]:
    for pat in _CODE_PATTERNS:
        for m in re.finditer(pat, text, re.I):
            raw = m.group(1)
            # the regex may swallow the next word ("code VIPNOVTAKE8 to get"), trim it
            for candidate in (raw, raw.split("-")[0]):
                if _valid_code(candidate):
                    return candidate.upper()
    return None


# Amazon clippable-coupon indicators found in deal blurbs
_COUPON_PATTERNS = (
    r"clip (?:the |this |an? )?(?:\$?[\d.]+\s*)?(?:%\s*)?coupon",
    r"clippable coupon",
    r"(?:save|extra)\s+(?:\$?[\d.]+|\d{1,2}\s*%)\s+(?:off\s+)?(?:with|w/)\s+(?:the\s+)?coupon",
    r"(?:coupon|voucher)\s+(?:for|worth)\s+\$?\d+",
    r"apply (?:the )?\$?\d+[\d.]*\s*(?:%\s*)?coupon",
)


def extract_coupon(text: str) -> Optional[str]:
    """Return the coupon phrase when a clippable/on-page coupon is mentioned."""
    for pat in _COUPON_PATTERNS:
        m = re.search(pat, text, re.I)
        if m:
            return _WS.sub(" ", m.group(0)).strip()[:80]
    return None


# --------------------------------------------------------------------------- #
# URLs, ids
# --------------------------------------------------------------------------- #

_TRACKING_PARAMS = {
    "utm_source", "utm_medium", "utm_campaign", "utm_content", "utm_term",
    "iref", "ref", "ref_", "tag", "ascsubtag", "linkid", "th", "psc", "pd_rd_r",
    "pd_rd_w", "pd_rd_wg", "sdtid", "trd", "lno", "pv", "au",
}


def canonical_url(url: str) -> str:
    if not url:
        return ""
    p = urlparse(url.strip())
    q = [(k, v) for k, v in parse_qsl(p.query, keep_blank_values=True)
         if k.lower() not in _TRACKING_PARAMS]
    return urlunparse((p.scheme, p.netloc.lower(), p.path, "", urlencode(q), ""))


def stable_id(url: str, title: str) -> str:
    basis = canonical_url(url) or title.lower()
    return hashlib.sha1(basis.encode("utf-8")).hexdigest()[:10]


def slugify(text: str, limit: int = 60) -> str:
    text = unicodedata.normalize("NFKD", text)
    text = text.encode("ascii", "ignore").decode("ascii").lower()
    text = re.sub(r"[^a-z0-9]+", "-", text).strip("-")
    return text[:limit].rstrip("-") or "deal"


def merge_amazon_tag(url: str, tag: str) -> str:
    """Rewrite an Amazon link into an affiliate link that carries only our tag.

    > any existing tag parameter is removed
    > when an ASIN is found the link is normalised to /dp/{ASIN}
    > the caller's Associates tag is appended as ?tag=
    Non-Amazon links are returned untouched.
    """
    if not url:
        return url
    host = urlparse(url).netloc.lower()
    if "amazon." not in host:
        return url

    asin = extract_asin(url)
    clean_host = host if "amazon." in host else "www.amazon.com"
    p = urlparse(url)
    q = [(k, v) for k, v in parse_qsl(p.query, keep_blank_values=True) if k.lower() != "tag"]

    if asin:
        base = f"{p.scheme or 'https'}://{clean_host}/dp/{asin}"
    else:
        base = urlunparse((p.scheme, p.netloc, p.path, "", urlencode(q), ""))

    if not tag or tag.upper().startswith("YOUR_TAG"):
        return base
    sep = "&" if "?" in base else "?"
    return f"{base}{sep}tag={tag}"


_ASIN_PATTERNS = (
    r"/dp/([A-Z0-9]{10})(?:[/?#]|$)",
    r"/gp/product/([A-Z0-9]{10})(?:[/?#]|$)",
    r"/gp/aw/d/([A-Z0-9]{10})(?:[/?#]|$)",
    r"/product/([A-Z0-9]{10})(?:[/?#]|$)",
    r"/ASIN/([A-Z0-9]{10})(?:[/?#]|$)",
    r"[?&]asin=([A-Z0-9]{10})(?:&|$)",
)


def extract_asin(*urls: str) -> str:
    """Find an Amazon ASIN in any of the given URLs (empty string when absent)."""
    for url in urls:
        if not url:
            continue
        for pat in _ASIN_PATTERNS:
            m = re.search(pat, url, re.I)
            if m:
                return m.group(1).upper()
    return ""


# --------------------------------------------------------------------------- #
# Amazon-only filter
# --------------------------------------------------------------------------- #

# Store labels a feed uses for Amazon itself. "Woot (An Amazon Company)" is NOT
# in this set: it is an Amazon-owned shop that sells on its own site, so its deals
# are not Amazon listings.
_AMAZON_STORE_NAMES = {
    "amazon", "amazon.com", "amazon.co.uk", "amazon.ca", "amazon.de", "amazon.co.jp",
    "amazon warehouse", "amazon renewed", "amazon resale", "amazon fresh", "amazon business",
}

_AMAZON_HOST = re.compile(
    r"(?:^|\.)amazon\.(?:com|ca|com\.mx|com\.br|co\.uk|de|fr|it|es|nl|se|pl|jp|in|sg|ae|sa|com\.au|com\.tr|eg)$",
    re.I,
)


def is_amazon_only(config: Dict[str, Any]) -> bool:
    """The site shows Amazon deals only unless config turns the gate off."""
    return bool((config or {}).get("collector", {}).get("amazon_only", True))


def is_amazon_store(name: Optional[str]) -> bool:
    """True when a feed's retailer label means Amazon the store."""
    clean = _WS.sub(" ", (name or "").strip()).strip(" .").lower()
    return clean in _AMAZON_STORE_NAMES


def is_amazon_host(url: Optional[str]) -> bool:
    """True when the URL points at an Amazon storefront (any country)."""
    if not url:
        return False
    candidate = url.strip()
    if "//" not in candidate:
        candidate = "https://" + candidate
    try:
        host = urlparse(candidate).netloc.lower().split("@")[-1].split(":")[0]
    except ValueError:
        return False
    return bool(_AMAZON_HOST.search(host))


def is_amazon_item(raw: Dict[str, Any]) -> bool:
    """Strict Amazon gate for a raw feed item.

    An item qualifies only when the feed names Amazon as the store, or the item
    links to an Amazon page / carries an Amazon ASIN. Merchant feeds for eBay,
    Walmart, Best Buy, Target and every other shop fail this test.
    """
    link = raw.get("link") or ""
    merchant = raw.get("merchant_url") or ""
    asin = (raw.get("asin") or "").strip().upper()
    return bool(
        is_amazon_store(raw.get("retailer"))
        or is_amazon_host(link)
        or is_amazon_host(merchant)
        or extract_asin(link, merchant)
        or (len(asin) == 10 and asin.isalnum())
    )


def is_amazon_deal(deal: Dict[str, Any]) -> bool:
    """Strict Amazon gate for a stored deal record (used to purge old archives)."""
    return bool(
        is_amazon_store(deal.get("retailer"))
        or is_amazon_host(deal.get("buy_url"))
        or is_amazon_host(deal.get("url"))
        or deal.get("asin")
    )


def filter_amazon_deals(deals: Iterable[Dict[str, Any]]) -> tuple:
    """Split stored deals into (Amazon only, dropped count)."""
    kept: List[Dict[str, Any]] = []
    dropped = 0
    for d in deals:
        if is_amazon_deal(d):
            kept.append(d)
        else:
            dropped += 1
    return kept, dropped


# --------------------------------------------------------------------------- #
# Dates
# --------------------------------------------------------------------------- #

def parse_date(value: Optional[str]) -> Optional[datetime]:
    if not value:
        return None
    value = value.strip()
    m = re.match(r"^(\d{4}-\d{2}-\d{2})T(\d{2}:\d{2}:\d{2})([+-]\d{2}):(\d{2})$", value)
    if m:  # some feeds use +05:00 style that fromisoformat handles natively
        try:
            return datetime.fromisoformat(f"{m.group(1)}T{m.group(2)}{m.group(3)}:{m.group(4)}")
        except ValueError:
            pass
    for fmt in ("%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%dT%H:%M:%SZ", "%Y-%m-%dT%H:%M:%S",
                "%a, %d %b %Y %H:%M:%S %z", "%a, %d %b %Y %H:%M:%S %Z"):
        try:
            dt = datetime.strptime(value, fmt)
            return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def iso(dt: Optional[datetime]) -> Optional[str]:
    if not dt:
        return None
    return dt.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


# --------------------------------------------------------------------------- #
# Record builder
# --------------------------------------------------------------------------- #

def build_deal(raw: Dict[str, Any], config: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Turn one source item into a site deal record (or None if unusable)."""
    title_raw = raw.get("title") or ""
    desc_raw = raw.get("description") or ""
    content_raw = raw.get("content") or ""

    title = clean_title(title_raw)
    if len(title) < 8:
        return None

    # Amazon-only site: everything else (eBay, Walmart, Best Buy, Target …) is dropped.
    if is_amazon_only(config) and not is_amazon_item(raw):
        return None

    plain_title = strip_html(title_raw)
    plain_desc = strip_html(desc_raw)
    plain_content = strip_html(content_raw)
    blob = " ".join([plain_title, plain_desc, plain_content])

    money = parse_money(plain_title + " " + plain_desc)
    if money["price"] is None:
        money = parse_money(plain_title)

    # Sitewide sale / "up to X% off" landing pages are not product cards: no single price.
    sale_page = bool(
        re.search(r"\b(?:sale|deals?)\b\s*[:\u2013-]", plain_title, re.I)
        or re.search(r"\b(?:up to|starting at|extra)\s+\d{1,2}\s*%", plain_title, re.I)
        or money.get("range")
    )
    if sale_page:
        money = {"price": None, "list_price": None, "discount_pct": money.get("discount_pct"), "range": True}

    if money["price"] is None:
        return None  # the grid only shows priced product deals

    path = urlparse(raw.get("link", "")).path.lower()
    is_sale = False

    code = raw.get("code") or extract_code(plain_title + " " + plain_desc)
    if not code:
        code = extract_code(plain_content)
    coupon = raw.get("coupon") or extract_coupon(plain_title + " " + plain_desc)

    category = classify(
        " ".join([title, raw.get("source_category", ""), raw.get("retailer", "")]),
        source_category=raw.get("source_category", ""),
    )

    published = parse_date(raw.get("published")) or datetime.now(timezone.utc)
    expires = parse_date(raw.get("expires"))
    free_ship = bool(
        re.search(r"free (?:shipping|delivery)|ships? free|no shipping", plain_title + " " + plain_desc, re.I)
    ) and not re.search(
        r"free (?:shipping|delivery)[^.]{0,40}(?:prime|orders? (?:of|over)|w/ \$|\$\d+\+)"
        r"|(?:prime|orders? (?:of|over)|w/ \$)[^.]{0,40}free (?:shipping|delivery)",
        plain_title + " " + plain_desc,
        re.I,
    )

    url = canonical_url(raw.get("link", ""))
    deal_id = stable_id(url, title)
    retailer = (raw.get("retailer") or "").strip()

    # Amazon links are always rebuilt with only our own Associates tag.
    tag = (
        os.environ.get("AMAZON_ASSOC_TAG", "").strip()
        or config.get("amazon_assoc_tag", "").strip()
        or config.get("affiliate_tag", "")
    )
    link_host = urlparse(raw.get("link", "")).netloc.lower()
    looks_amazon = "amazon" in retailer.lower() or "amazon." in link_host
    candidate = raw.get("merchant_url") or (raw.get("link", "") if looks_amazon else "")
    asin = extract_asin(candidate, raw.get("link", ""), plain_desc) or (raw.get("asin") or "")
    if asin and (looks_amazon or not candidate):
        candidate = f"https://www.amazon.com/dp/{asin}"
    buy_kind = "external"
    if asin or looks_amazon:
        buy_kind = "asin" if asin else "search"
    if looks_amazon and not asin:
        # no ASIN in the feed: send shoppers to an Amazon search for this product
        candidate = "https://www.amazon.com/s?k=" + quote_plus(title)
    buy_url = merge_amazon_tag(candidate, tag) if candidate else url

    deal = {
        "id": deal_id,
        "slug": f"{slugify(title)}-{deal_id[:4]}",
        "title": title,
        "description": clean_description(desc_raw or content_raw),
        "price": money["price"],
        "list_price": money["list_price"],
        "discount_pct": money["discount_pct"],
        "currency": raw.get("currency") or "USD",
        "promo_code": code,
        "code_kind": "promo" if code else None,
        "coupon": coupon,
        "asin": asin or None,
        "amazon_query": None if asin else title,
        "image": raw.get("image") or None,
        "url": url,
        "buy_url": buy_url,
        "buy_kind": buy_kind,
        "retailer": retailer or _host_label(url),
        "category": category,
        "source": raw.get("source", "unknown"),
        "source_category": raw.get("source_category") or None,
        "published_at": iso(published),
        "expires_at": iso(expires),
        "deal_type": raw.get("deal_type") or ("sale" if is_sale else "deal"),
        "is_sale": is_sale,
        "tags": list(raw.get("tags") or [])[:4],
        "free_shipping": free_ship,
        "enriched_by": "rules",
    }
    if deal["retailer"] and "amazon" in deal["retailer"].lower():
        deal["buy_url"] = merge_amazon_tag(deal["buy_url"], tag)

    domain = (config.get("domain") or "ssagaesa.com").replace("https://", "").replace("http://", "").strip("/")
    brand_ko = config.get("brand_local") or config.get("brand", "싸게사")
    attach_copy(deal, brand_ko, domain)
    return deal


def _host_label(url: str) -> str:
    host = urlparse(url).netloc.lower().replace("www.", "")
    if not host:
        return "Store"
    root = ".".join(host.split(".")[:-1]) or host
    return root.split(".")[-1].capitalize()


# --------------------------------------------------------------------------- #
# Dedupe / merge across sources
# --------------------------------------------------------------------------- #

def _title_key(title: str) -> str:
    t = re.sub(r"[^a-z0-9 ]", " ", title.lower())
    tokens = [w for w in t.split() if len(w) > 2]
    return " ".join(sorted(set(tokens))[:8])


def merge_deals(existing: Iterable[Dict[str, Any]], incoming: Iterable[Dict[str, Any]],
                config: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Merge new deals into the existing archive, keeping one card per product."""
    by_id: Dict[str, Dict[str, Any]] = {}
    by_key: Dict[str, str] = {}
    for d in existing:
        by_id[d["id"]] = d
        by_key.setdefault(_title_key(d["title"]), d["id"])

    now = datetime.now(timezone.utc)
    retention = timedelta(days=int(config.get("collector", {}).get("retention_days", 7)))

    for d in incoming:
        key = _title_key(d["title"])
        dup_id = by_key.get(key)
        if dup_id and dup_id != d["id"]:
            kept = by_id[dup_id]
            # keep the better card: prefer one with an image / a real price
            if (d.get("image") and not kept.get("image")) or (
                d.get("price") and not kept.get("price")
            ):
                d["feedback"] = kept.get("feedback", {"works": 0, "expired": 0})
                d["first_seen"] = kept.get("first_seen") or d["published_at"]
                by_id[d["id"]] = d
                by_key[key] = d["id"]
                by_id.pop(dup_id, None)
            continue
        if d["id"] in by_id:
            old = by_id[d["id"]]
            d["first_seen"] = old.get("first_seen") or d["published_at"]
            d["feedback"] = old.get("feedback", {"works": 0, "expired": 0})
            if old.get("enriched_by") == "openai":
                # AI copy costs money: keep it once written
                d["title"] = old.get("title", d["title"])
                d["description"] = old.get("description", d["description"])
                d["category"] = old.get("category", d["category"])
                d["summary_ko"] = old.get("summary_ko", d.get("summary_ko"))
                d["threads_post"] = old.get("threads_post", d.get("threads_post"))
                d["tags_ko"] = old.get("tags_ko", d.get("tags_ko"))
                d["enriched_by"] = "openai"
        else:
            d["first_seen"] = d["published_at"]
        d.setdefault("feedback", {"works": 0, "expired": 0})
        by_id[d["id"]] = d
        by_key.setdefault(key, d["id"])

    # mark expiry + drop stale cards
    live: List[Dict[str, Any]] = []
    for d in by_id.values():
        exp = parse_date(d.get("expires_at"))
        pub = parse_date(d.get("published_at")) or now
        d["expired"] = bool(exp and exp < now)
        if exp and exp < now - timedelta(days=1):
            continue
        if pub < now - retention:
            continue
        live.append(d)

    live.sort(key=lambda d: d.get("published_at") or "", reverse=True)
    max_items = int(config.get("collector", {}).get("max_items", 120))
    return live[:max_items]


def apply_code_overlay(deals: List[Dict[str, Any]], overlay: Dict[str, Any]) -> int:
    """Attach manually curated promo codes from data/promo_codes.json."""
    added = 0
    for entry in (overlay or {}).get("codes", []):
        code = (entry.get("code") or "").strip().upper()
        if not code:
            continue
        keyword = (entry.get("keyword") or "").lower()
        retailer = (entry.get("retailer") or "").lower()
        for d in deals:
            if d.get("promo_code"):
                continue
            hay = f"{d.get('title','')} {d.get('retailer','')}".lower()
            if retailer and retailer not in d.get("retailer", "").lower():
                continue
            if keyword and keyword not in hay:
                continue
            if not retailer and not keyword:
                continue
            d["promo_code"] = code
            d["code_kind"] = entry.get("kind") or "promo"
            d["code_note"] = entry.get("note")
            added += 1
    return added
