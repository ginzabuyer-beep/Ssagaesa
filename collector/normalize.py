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

import content_policy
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
# "… – $5.69 (50% Off w/ Promo Code)" / "… – $14.98–$16.49 (15% Off Deal)"
_TITLE_PRICE_BLOCK = re.compile(
    r"\s*[\u2013\u2014-]\s*\$\s?[\d,]+(?:\.\d{1,2})?"
    r"(?:\s*[\u2013\u2014-]\s*\$\s?[\d,]+(?:\.\d{1,2})?)?"
    r"\s*(?:\([^)]{0,60}\))?\s*$"
)
# "… $39.90 w/ Promo Code + Free Shipping" / "… $5.21 AC"
_TITLE_PRICE_AND_OFFER = re.compile(
    r"\s+\$\s?[\d,]+(?:\.\d{1,2})?"
    r"(?:\s*[\u2013\u2014-]\s*\$\s?[\d,]+(?:\.\d{1,2})?)?"
    r"\s*(?:\([^)]{0,60}\))?\s*(?:w/\s*.*)?$",
    re.I,
)
_TITLE_OFFER_TAIL = re.compile(
    r"\s+(?:w/\s*)?(?:promo\s*|discount\s*)?(?:code|coupon)\b.*$", re.I
)
_TITLE_PCT_PAREN = re.compile(r"\s*\(\s*\d{1,2}(?:\.\d)?\s*%\s*off[^)]{0,40}\)\s*$", re.I)
_TITLE_AFTER_CODE = re.compile(
    r"\s+\$\s?[\d,]+(?:\.\d{1,2})?\s*(?:AC|A/C|after\s+(?:promo\s*)?code)\b.*$"
    r"|\s+after\s+(?:promo\s*)?code\s*$",
    re.I,
)
# "$6 @ Amazon" / "AC + Subscribe and Save" / "… STARTING" tails of marketplace posts
_TITLE_AT_AMAZON = re.compile(r"\s+(?:\$\s?[\d,]+(?:\.\d{1,2})?\s*)?@\s*amazon(?:\.com)?.*$", re.I)
_TITLE_AC_PLUS = re.compile(r"\s+\bAC\b\s*(?:\+|and\b).*$", re.I)
_TITLE_STARTING = re.compile(r"\s+\bSTARTING\b[^.]*$", re.I)
_TITLE_TAILS = [
    re.compile(r"\s*\+\s*free (?:shipping|s&h|s/h|delivery).*$", re.I),
    re.compile(r"\s+w/\s*\$[\d,.]+\s*(?:purchase|minimum|min|order)?.*$", re.I),
    re.compile(r"\s+w/\s*(?:s&s|subscribe\s*&\s*save).*$", re.I),
    re.compile(r"\s+w/\s*prime.*$", re.I),
    re.compile(r"\s*\+\s*subscribe\s*&\s*save.*$", re.I),
    re.compile(r"\s*\((?:w/|with)\s.*?\)$", re.I),
    re.compile(r"\s+deal ends?\s.*$", re.I),
    re.compile(r"\s+free shipping.*$", re.I),
    _TITLE_PCT_PAREN,
    _TITLE_OFFER_TAIL,
    _TITLE_AC_PLUS,
    _TITLE_AT_AMAZON,
    _TITLE_PRICE_BLOCK,
    _TITLE_PRICE_AND_OFFER,
    _TITLE_AFTER_CODE,
    _TITLE_STARTING,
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
    labelled_price, labelled_list = _labelled_prices(low)

    if _RANGE.search(text):  # "from $70 to $100" is a range, not a product price
        pct = None
        m = re.search(r"(\d{1,2})\s*%\s*off", low)
        if m and _is_own_pct(low, m) and 1 <= int(m.group(1)) <= 95:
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

    if current is None and _plausible_price(labelled_price):
        current = labelled_price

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
        _MONEY + r"\s*(?:list price|msrp|retail price|reg\.? price|regular price)",
        r"(?:was|regularly|originally|normally|usually|retails? (?:for|at)|list price of|"
        r"reg\.?|msrp|compare at|everyday price of)\s+" + _MONEY,
        r"list(?:ed)? (?:at|for)\s+" + _MONEY,
        r"(?:list|retail|msrp|reg\.?)\s*(?:price)?\s+(?:of\s+)?" + _MONEY,
        r"(?:list|retail|regular|original|msrp|reg\.?)\s*(?:price)?\s*[:=]\s*" + _MONEY,
        r"(?:down|cut|drop(?:ped)?) from\s+" + _MONEY,
    ):
        for m in re.finditer(pat, low):
            v = _to_float(m.group(1))
            if _plausible_price(v) and current is not None and v > current * 1.02:
                original = v
                break
        if original:
            break

    if original is None and _plausible_price(labelled_list) and current is not None \
            and labelled_list > current * 1.02:
        original = labelled_list

    # No shelf price in the text: infer it from the amount/percent saved.
    if original is None and current is not None:
        original = _implied_original(low, current)

    pct: Optional[int] = None
    m = re.search(r"(\d{1,2})\s*%\s*off", low)
    if m and _is_own_pct(low, m):
        v = int(m.group(1))
        if 1 <= v <= 95:
            pct = v

    if original and current and original > current:
        computed = int(round((1 - current / original) * 100))
        if 1 <= computed <= 95 and (pct is None or abs(computed - pct) <= 5):
            pct = computed

    return {"price": current, "list_price": original, "discount_pct": pct, "range": False}


def _labelled_prices(low: str) -> tuple:
    """'Deal Price: $55.99' / 'Regular Price: $109.99' pairs (Slickdeals post format)."""
    price = list_price = None
    m = re.search(r"\b(?:deal|sale|now|current)\s*price\s*[:=]\s*\$ ?([\d,]+(?:\.\d{1,2})?)", low)
    if m:
        price = _to_float(m.group(1))
    m = re.search(
        r"\b(?:regular|reg\.?|list|retail|original|msrp|compare at)\s*(?:price)?\s*[:=]\s*"
        r"\$ ?([\d,]+(?:\.\d{1,2})?)", low)
    if m:
        list_price = _to_float(m.group(1))
    return price, list_price


# A saving phrased as money/percent that is NOT this deal's shelf-price drop.
_EXTRA_DISCOUNT = re.compile(
    r"(?:extra|additional|another|coupon|code|subscri\w*|s&s|subscribe|prime|member|"
    r"loyalty|reward)\s*$",
    re.I,
)
_AMOUNT_OFF = re.compile(r"\$\s?([\d,]+(?:\.\d{1,2})?)\s*(?:off|less)\b", re.I)
_PCT_OFF = re.compile(r"(\d{1,2}(?:\.\d)?)\s*%\s*off\b", re.I)


def _is_own_pct(low: str, m: re.Match) -> bool:
    """True when a 'NN% off' describes this deal's own price, not an extra coupon."""
    head = low[max(0, m.start() - 26): m.start()]
    return not _EXTRA_DISCOUNT.search(head)


def _implied_original(low: str, current: float) -> Optional[float]:
    """Reconstruct the shelf price from '$20 off' or '50% off' beside a known price.

    Only an unconditional statement about this deal's own price counts: an extra
    coupon, a code, Subscribe & Save or a membership discount is an additional cut
    on top of the shown price, so it says nothing about the original price.
    """
    for m in _AMOUNT_OFF.finditer(low):
        head = low[max(0, m.start() - 30): m.start()]
        tail = low[m.end(): m.end() + 44]
        if _BAD_BEFORE.search(head) or _EXTRA_DISCOUNT.search(head):
            continue
        if re.match(r"\s*(?:with|w/|when|using|via|for|on|at)\b", tail):
            continue
        amount = _to_float(m.group(1))
        if not amount or amount < 1:
            continue
        candidate = round(current + amount, 2)
        if _plausible_price(candidate) and candidate <= current * 8:
            return candidate
    for m in _PCT_OFF.finditer(low):
        head = low[max(0, m.start() - 26): m.start()]
        tail = low[m.end(): m.end() + 34]
        if _EXTRA_DISCOUNT.search(head) or re.match(r"\s*(?:with|w/|when|using|via|extra|more)\b", tail):
            continue
        pct = float(m.group(1))
        if not (5 <= pct <= 90):
            continue
        candidate = current / (1 - pct / 100.0)
        # a shelf price reads like $263, not $263.16: keep the implied figure clean
        candidate = round(candidate) if candidate >= 20 else round(candidate, 2)
        if _plausible_price(candidate) and candidate <= current * 10:
            return candidate
    return None


# --------------------------------------------------------------------------- #
# Promo codes
# --------------------------------------------------------------------------- #

_CODE_STOPWORDS = {
    "OFF", "CODE", "ONLY", "SAVE", "AND", "THE", "FOR", "DEAL", "SALE", "SHIP",
    "FREE", "MORE", "OFFER", "COUPON", "PROMO", "NOW", "TODAY", "ORDER", "THIS",
    "DEALNEWS", "AMAZON", "WALMART", "TARGET", "EBAY", "BESTBUY", "STORE", "SITEWIDE",
    "REQUIRED", "NEEDED", "OPTIONAL", "AUTOMATIC", "AUTO", "INSTANT", "CHECKOUT",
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


def amazon_image_url(asin: str) -> str:
    """Amazon's own product image URL for an ASIN (the collector verifies it)."""
    return f"https://m.media-amazon.com/images/P/{str(asin).strip().upper()}.01._SCLZZZZZZZ_.jpg"


def clean_image_url(url: Optional[str]) -> str:
    """Normalise a feed image URL; drop placeholders and unusable values."""
    value = (url or "").strip()
    if not value:
        return ""
    if value.startswith("//"):
        value = "https:" + value
    if not value.lower().startswith(("http://", "https://")):
        return ""
    low = value.lower()
    if any(token in low for token in ("1x1", "spacer.gif", "pixel.gif", "blank.gif", "transparent.gif")):
        return ""
    return value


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


def requires_direct_asin(config: Dict[str, Any]) -> bool:
    """True when every card must link to a product page (/dp/{ASIN}), never a search.

    Shoppers who land on an Amazon search page see a list of look-alikes and the
    card's price no longer means anything, so a card that cannot name its exact
    listing is not published at all (collector.require_direct_asin).
    """
    return bool((config or {}).get("collector", {}).get("require_direct_asin", False))


# An Amazon search result page, or the sitewide search of any Amazon marketplace.
_SEARCH_PATHS = {"/s", "/s/search", "/gp/search", "/search", "/s/ref"}


def is_search_link(url: Optional[str]) -> bool:
    """True when an Amazon URL is a search result page rather than a product page."""
    if not url or not is_amazon_host(url):
        return False
    parts = urlparse(url)
    if parts.path.lower().rstrip("/") in _SEARCH_PATHS:
        return True
    try:
        params = parse_qsl(parts.query, keep_blank_values=True)
    except ValueError:
        return False
    return any(key.lower() in ("k", "field-keywords") for key, _ in params)


def has_direct_listing(deal: Dict[str, Any]) -> bool:
    """True when the card carries a direct Amazon product link (never a search page)."""
    buy_url = (deal or {}).get("buy_url") or ""
    asin = (deal or {}).get("asin") or extract_asin(buy_url)
    if not asin or is_search_link(buy_url):
        return False
    return True


def filter_direct_asin_deals(deals: Iterable[Dict[str, Any]],
                             config: Optional[Dict[str, Any]] = None) -> tuple:
    """Drop cards with no direct Amazon listing (only when the site requires one).

    Applied after the ASIN resolution step, so a card whose product could not be
    identified leaves the board instead of sending shoppers to a search page.
    """
    if config is not None and not requires_direct_asin(config):
        return list(deals), 0
    kept: List[Dict[str, Any]] = []
    dropped = 0
    for d in deals:
        if has_direct_listing(d):
            kept.append(d)
        else:
            dropped += 1
    return kept, dropped


def is_promo_only(config: Dict[str, Any]) -> bool:
    """True when the site publishes promo-code deals only (collector.require_promo_code)."""
    return bool((config or {}).get("collector", {}).get("require_promo_code", False))


def requires_deal_signal(config: Dict[str, Any]) -> bool:
    """True when a deal must justify itself: a promo code or verified price-drop proof.

    The site shows two kinds of cards: promo-code deals and, separately, code-less
    deals whose price drop is backed by a shelf price and a real discount (or a
    price-history feed). A bare "$2.56" card cannot satisfy this, which is what
    keeps unexplained prices off the board.
    """
    return bool((config or {}).get("collector", {}).get("require_deal_signal", False))


# A code-less deal needs at least this much off to count as a real price drop.
MIN_DROP_PCT = 20
# A price-tracking feed measures the drop itself, so a smaller move still qualifies.
MIN_HISTORY_PCT = 15

_LOWEST_EVER = re.compile(
    r"\b(?:all[- ]time low|lowest (?:price )?(?:ever|on record|in history)|"
    r"new (?:all[- ]time )?low|historically low(?:est)?)\b",
    re.I,
)
# "30-day low", "lowest price in a month", "best price in weeks", "lowest since June"
_RECENT_LOW = re.compile(
    r"\b(?:30|60|90)[- ]day low\b"
    r"|\b(?:lowest|best) (?:price )?(?:we'?ve seen )?(?:in|of|since) (?:the |a )?(?:past )?"
    r"(?:\d+ )?(?:days?|weeks?|months?)\b"
    r"|\b(?:lowest|best) (?:price )?(?:of the|in the) (?:year|season)\b",
    re.I,
)
_BELOW_AVERAGE = re.compile(
    r"\b\d{1,2}\s*% below (?:its |the )?(?:\d+[- ]day )?average\b"
    r"|\b(?:below|under|lower than)\s+(?:its\s+|the\s+)?(?:\d+[- ]day\s+)?average"
    r"(?:\s+price)?\b",
    re.I,
)
_PRICE_DROP_WORD = re.compile(
    r"\b(?:price (?:drop|cuts?|slashes?)|dropped? (?:in price|to the lowest)|"
    r"lowest price (?:since|in) (?:\d|a|the))\b",
    re.I,
)


def price_drop_signal(deal: Dict[str, Any], text: str = "", history: bool = False) -> Optional[str]:
    """Why a code-less deal is worth showing, or None when nothing vouches for it.

    The label follows the evidence rather than one blanket claim: a feed that
    literally says "all-time low" gets ``lowest_ever``, a 30-day/“lowest in a
    month” claim gets ``recent_low``, a below-average price gets
    ``below_average``, and a measured drop from a price-tracking feed gets
    ``history``. A plain shelf price with a real discount gets ``discount``.
    """
    try:
        pct = int(deal.get("discount_pct") or 0)
    except (TypeError, ValueError):
        pct = 0
    list_price = deal.get("list_price")
    if text and _LOWEST_EVER.search(text):
        return "lowest_ever"
    if text and _RECENT_LOW.search(text):
        return "recent_low"
    if text and _BELOW_AVERAGE.search(text):
        return "below_average"
    if history and pct >= MIN_HISTORY_PCT:
        return "history"
    if list_price and pct >= MIN_DROP_PCT:
        return "discount"
    if text and _PRICE_DROP_WORD.search(text) and list_price and pct >= 10:
        return "drop"
    return None


def classify_deal_kind(deal: Dict[str, Any], text: str = "", history: bool = False) -> str:
    """Stamp a deal as 'code' or 'drop' (and why), or leave it unclassified."""
    if has_promo_code(deal):
        deal["deal_kind"] = "code"
        deal.pop("price_signal", None)
        return "code"
    signal = price_drop_signal(deal, text, history=history)
    if signal:
        deal["deal_kind"] = "drop"
        deal["price_signal"] = signal
        return "drop"
    deal.pop("deal_kind", None)
    deal.pop("price_signal", None)
    return ""


# --------------------------------------------------------------------------- #
# Age limits
# --------------------------------------------------------------------------- #

def _config_hours(config: Dict[str, Any], key: str) -> Optional[float]:
    """A positive number of hours from collector.<key> (None when unset)."""
    try:
        value = float((config or {}).get("collector", {}).get(key) or 0)
    except (TypeError, ValueError):
        return None
    return value if value > 0 else None


def promo_max_age_hours(config: Dict[str, Any]) -> Optional[float]:
    """How long a promo code may stay on the board (collector.promo_max_age_hours).

    A code older than a few days is almost always dead: the brand ends the sale,
    the code stops applying and the card turns into a wasted click.
    """
    return _config_hours(config, "promo_max_age_hours")


def max_age_hours(config: Dict[str, Any]) -> Optional[float]:
    """The hard ceiling for any card's age, code or price drop (collector.max_age_hours)."""
    return _config_hours(config, "max_age_hours")


def deal_clock(deal: Dict[str, Any]) -> Optional[datetime]:
    """The moment a card's age is measured from: its earliest known timestamp.

    The source's own publication date is used when it is older than the moment we
    first saw the deal, so a code the feed published on Nov 27 is already a week
    old on its first collection instead of looking brand new.
    """
    stamps = [parse_date(deal.get("published_at")), parse_date(deal.get("first_seen"))]
    stamps = [s for s in stamps if s]
    return min(stamps) if stamps else None


def deal_age_hours(deal: Dict[str, Any], now: Optional[datetime] = None) -> Optional[float]:
    """Hours since the deal was published / first seen (None when it has no date)."""
    ref = deal_clock(deal)
    if not ref:
        return None
    now = now or datetime.now(timezone.utc)
    return (now - ref).total_seconds() / 3600.0


def _shopper_confirmed(deal: Dict[str, Any]) -> bool:
    """True when more shoppers said a code works than said it expired."""
    entry = deal.get("feedback") or {}
    try:
        works = int(entry.get("works", 0) or 0)
        expired = int(entry.get("expired", 0) or 0)
    except (TypeError, ValueError):
        return False
    return works > expired


def expire_stale_deals(deals: Iterable[Dict[str, Any]], config: Dict[str, Any],
                       now: Optional[datetime] = None) -> tuple:
    """Drop cards that are too old to be worth showing.

    Promo codes have their own, shorter limit (collector.promo_max_age_hours) and
    every other card follows collector.max_age_hours. A code shoppers confirmed
    still works keeps its place, but only up to the hard ceiling. Returns
    (kept, reason counts).
    """
    now = now or datetime.now(timezone.utc)
    promo_limit = promo_max_age_hours(config)
    hard_limit = max_age_hours(config)
    kept: List[Dict[str, Any]] = []
    dropped = {"promo_age": 0, "max_age": 0}
    for d in deals:
        age = deal_age_hours(d, now)
        if age is not None:
            if has_promo_code(d) and promo_limit and age > promo_limit \
                    and not _shopper_confirmed(d):
                dropped["promo_age"] += 1
                continue
            if hard_limit and age > hard_limit:
                dropped["max_age"] += 1
                continue
        kept.append(d)
    return kept, dropped


def min_deal_price(config: Dict[str, Any]) -> Optional[float]:
    """Lowest price a published card may have (collector.min_price), or None.

    A board of promo codes and price drops is not a dollar-store bin: sub-$20
    trinkets make the grid look like noise, so they stay out.
    """
    try:
        value = float((config or {}).get("collector", {}).get("min_price") or 0)
    except (TypeError, ValueError):
        return None
    return value if value > 0 else None


def filter_min_price(deals: Iterable[Dict[str, Any]], minimum: Optional[float]) -> tuple:
    """Split stored deals into (at or above the price floor, dropped count)."""
    if not minimum:
        return list(deals), 0
    kept: List[Dict[str, Any]] = []
    dropped = 0
    for d in deals:
        try:
            price = float(d.get("price"))
        except (TypeError, ValueError):
            price = 0.0
        if price >= minimum:
            kept.append(d)
        else:
            dropped += 1
    return kept, dropped


# Labels the builder (or the Creators verification) only stamps with real evidence:
# a price-history feed, a feed's own "all-time low"/"below average" wording, or a
# shelf price with a real discount. A stored card keeps its label, so a deal that
# scrolls out of the feed window is not dropped on the next cycle merely because
# its source text is no longer in hand.
STORED_SIGNALS = ("lowest_ever", "recent_low", "below_average", "history", "discount", "drop")


def filter_signal_deals(deals: Iterable[Dict[str, Any]]) -> tuple:
    """Keep only deals that carry a code or verified price-drop evidence.

    Applied to the stored archive on every run, so cards collected before the
    rule existed cannot survive on the site without a code or a real discount.
    """
    kept: List[Dict[str, Any]] = []
    dropped = 0
    for d in deals:
        stored = str(d.get("price_signal") or "")
        history = stored == "history" or bool(d.get("price_history"))
        kind = classify_deal_kind(d, "", history=history)
        if kind:
            kept.append(d)
            continue
        if stored in STORED_SIGNALS and d.get("price"):
            d["deal_kind"] = "drop"
            d["price_signal"] = stored
            kept.append(d)
            continue
        dropped += 1
    return kept, dropped


def has_promo_code(deal: Dict[str, Any]) -> bool:
    return bool(str((deal or {}).get("promo_code") or "").strip())


def filter_promo_deals(deals: Iterable[Dict[str, Any]]) -> tuple:
    """Split stored deals into (with a promo code, dropped count).

    Used to purge the archive when the site switches to promo-code-only mode, so
    a card without a code cannot survive on the site just because it was
    collected before the switch.
    """
    kept: List[Dict[str, Any]] = []
    dropped = 0
    for d in deals:
        if has_promo_code(d):
            kept.append(d)
        else:
            dropped += 1
    return kept, dropped


# --------------------------------------------------------------------------- #
# Dates
# --------------------------------------------------------------------------- #

_MONTHS = {name: index for index, name in enumerate(
    ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), 1)}
_EXPIRY_LEAD = (r"\b(?:ends?|ending|expires?|expiring|exp\.?|valid\s+(?:through|thru|until|till|to)"
                r"|good\s+(?:through|thru|until|till)|through|thru|until|till)")
_EXPIRY_NUMERIC = re.compile(
    _EXPIRY_LEAD + r"\s*:?\s*(?:on\s+)?(\d{1,2})/(\d{1,2})(?:/(\d{2,4}))?(?![\d/])", re.I)
_EXPIRY_NAMED = re.compile(
    _EXPIRY_LEAD + r"\s*:?\s*(?:on\s+)?(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+"
    r"(\d{1,2})(?:st|nd|rd|th)?(?:,?\s*(\d{4}))?\b", re.I)
_EXPIRY_RELATIVE = re.compile(
    r"\b(?:ends?|ending|expires?|expiring|exp\.?)\s+(today|tonight|tomorrow)\b", re.I)
_PACIFIC = timezone(timedelta(hours=-8))  # Amazon promotions end at midnight Pacific


def extract_expiry(text: str, published: Optional[datetime] = None) -> Optional[datetime]:
    """End date a deal post states in words ("ends 12/6", "valid through Dec 7",
    "expires tomorrow"), as the moment that day ends on the US west coast.

    Returns None unless the date is plausible: not before the post, and no more
    than 60 days after it.
    """
    text = str(text or "")
    published = published or datetime.now(timezone.utc)
    posted = published.astimezone(_PACIFIC)
    day = None
    m = _EXPIRY_RELATIVE.search(text)
    if m:
        day = posted.date() + timedelta(days=1 if m.group(1).lower() == "tomorrow" else 0)
    else:
        month = number = year = None
        m = _EXPIRY_NUMERIC.search(text)
        if m:
            month, number, year = int(m.group(1)), int(m.group(2)), m.group(3)
        else:
            m = _EXPIRY_NAMED.search(text)
            if m:
                month, number, year = _MONTHS[m.group(1).lower()[:3]], int(m.group(2)), m.group(3)
        if not month:
            return None
        if year:
            year = int(year) + (2000 if int(year) < 100 else 0)
        else:
            year = posted.year
        try:
            day = posted.date().replace(year=year, month=month, day=number)
            if not m.group(3) and day < posted.date() - timedelta(days=30):
                day = day.replace(year=year + 1)  # "ends 1/2" posted in late December
        except ValueError:
            return None
    end = datetime(day.year, day.month, day.day, tzinfo=_PACIFIC) + timedelta(days=1)
    if end < published or end > published + timedelta(days=60):
        return None
    return end.astimezone(timezone.utc)


def prune_codes(deals: Iterable[Dict[str, Any]], feedback: Dict[str, Any],
                config: Dict[str, Any], now: Optional[datetime] = None) -> tuple:
    """Take unreliable promo codes off the board: (kept deals, stats).

    * a promo-code card shoppers reported as not working (collector.vote_hide_threshold
      "expired" votes, and more of them than "works") is dropped;
    * a promo-code card whose votes ran collector.consecutive_expired_limit "expired"
      votes in a row (no "works" vote in between, so the live site still carries the
      run as ``streak``) is dropped even if older votes said it worked;
    * a promo-code card older than collector.code_ttl_days is dropped unless
      shoppers confirm it still works (more "works" than "expired" votes).
    """
    now = now or datetime.now(timezone.utc)
    settings = (config or {}).get("collector", {})
    ttl_days = int(settings.get("code_ttl_days", 0) or 0)
    threshold = int(settings.get("vote_hide_threshold", 0) or 0)
    streak_limit = int(settings.get("consecutive_expired_limit", 0) or 0)
    kept: List[Dict[str, Any]] = []
    stats = {"reported": 0, "streaked": 0, "aged": 0}
    for d in deals:
        entry = (feedback or {}).get(d.get("id")) or d.get("feedback") or {}
        works = int(entry.get("works", 0) or 0)
        expired = int(entry.get("expired", 0) or 0)
        streak = int(entry.get("streak", 0) or 0)
        if streak_limit and has_promo_code(d) and streak >= streak_limit:
            stats["streaked"] += 1
            continue
        if threshold and has_promo_code(d) and expired >= threshold and expired > works:
            stats["reported"] += 1
            continue
        if ttl_days and has_promo_code(d) and works <= expired:
            dates = [parse_date(d.get(key)) for key in ("first_seen", "published_at")]
            dates = [value for value in dates if value]
            if dates and min(dates) < now - timedelta(days=ttl_days):
                stats["aged"] += 1
                continue
        kept.append(d)
    return kept, stats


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

    # Content policy: books and adult products never reach the board.
    raw_asin = (raw.get("asin") or "").strip() or extract_asin(raw.get("link", ""))
    if content_policy.blocked_reason(blob, asin=raw_asin,
                                    source_category=raw.get("source_category")):
        return None
    money = parse_money(plain_title + " " + plain_desc)
    if money["price"] is None:
        money = parse_money(plain_title)

    # A source that already carries structured prices (camelcamelcamel's drop feed)
    # knows them better than the sentence we would parse.
    raw_price = raw.get("price")
    if isinstance(raw_price, (int, float)) and _plausible_price(float(raw_price)):
        money["price"] = float(raw_price)
    raw_list = raw.get("list_price")
    if isinstance(raw_list, (int, float)) and _plausible_price(float(raw_list)) \
            and money["price"] and float(raw_list) > money["price"] * 1.02:
        money["list_price"] = float(raw_list)
        money["discount_pct"] = int(round((1 - money["price"] / float(raw_list)) * 100))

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

    floor = min_deal_price(config)
    if floor and money["price"] < floor:
        return None  # below the site's price floor (collector.min_price)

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
    expires = parse_date(raw.get("expires")) or extract_expiry(
        " ".join([plain_title, plain_desc, plain_content, str(raw.get("body") or "")]), published)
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
    # A card must name its exact listing. A search-page link shows look-alikes at
    # other prices, so when the site requires a direct ASIN an unidentified
    # product is not published at all (the collector tries to resolve it first).
    if requires_direct_asin(config) and not asin:
        return None
    if looks_amazon and not asin:
        # no ASIN in the feed and the gate is off: keep the search fallback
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
        "price_approx": bool(raw.get("price_approx")) or None,  # source hid the cents
        "promo_code": code,
        "code_kind": "promo" if code else None,
        "coupon": coupon,
        "asin": asin or None,
        "amazon_query": None if asin else title,
        "image": clean_image_url(raw.get("image")) or None,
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
        "price_history": bool(raw.get("price_history")),
    }
    if deal["retailer"] and "amazon" in deal["retailer"].lower():
        deal["buy_url"] = merge_amazon_tag(deal["buy_url"], tag)

    # Every card has to say why it is a deal: a promo code, or verified price-drop
    # evidence. A price alone ("$2.56") says nothing and is never published.
    kind = classify_deal_kind(deal, blob, history=deal["price_history"])
    if requires_deal_signal(config) and not kind:
        return None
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


def _card_score(d: Dict[str, Any]) -> int:
    """Which of two cards for the same product carries more for the shopper."""
    return (
        (4 if d.get("promo_code") else 0)
        + (2 if d.get("discount_pct") else 0)
        + (2 if d.get("list_price") else 0)
        + (1 if d.get("image") else 0)
        + (1 if d.get("asin") else 0)
        + (1 if d.get("price") else 0)
    )


def _absorb(keep: Dict[str, Any], other: Dict[str, Any]) -> None:
    """Fill the surviving card's blanks from the duplicate it replaces."""
    for field in ("promo_code", "code_note", "coupon", "asin", "image", "list_price",
                  "discount_pct", "description", "amazon_query"):
        if not keep.get(field) and other.get(field):
            keep[field] = other[field]
    if keep.get("promo_code") and not keep.get("code_kind"):
        keep["code_kind"] = other.get("code_kind") or "promo"
    if not keep.get("price") and other.get("price"):
        keep["price"] = other["price"]
    if not keep.get("summary_ko") and other.get("summary_ko"):
        keep["summary_ko"] = other["summary_ko"]
    # a direct /dp/ listing beats a search link for the same product
    if (other.get("asin") and "/dp/" in (other.get("buy_url") or "")
            and "/dp/" not in (keep.get("buy_url") or "")):
        keep["buy_url"] = other["buy_url"]
        keep["buy_kind"] = other.get("buy_kind") or "asin"
        keep["amazon_query"] = None


def merge_deals(existing: Iterable[Dict[str, Any]], incoming: Iterable[Dict[str, Any]],
                config: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Merge new deals into the existing archive, keeping one card per product.

    Two cards are the same product when they share the Amazon ASIN or, failing
    that, when their titles reduce to the same key. The card that carries more
    (promo code, discount, picture, direct listing) wins the slot and inherits
    the useful fields of the one it displaced.
    """
    now = datetime.now(timezone.utc)
    retention = timedelta(days=int(config.get("collector", {}).get("retention_days", 7)))

    by_id: Dict[str, Dict[str, Any]] = {}
    by_key: Dict[str, str] = {}
    by_asin: Dict[str, str] = {}

    for d in existing:
        by_id[d["id"]] = d
        by_key.setdefault(_title_key(d["title"]), d["id"])
        asin = (d.get("asin") or "").upper()
        if asin:
            by_asin.setdefault(asin, d["id"])

    for d in incoming:
        key = _title_key(d["title"])
        asin = (d.get("asin") or "").upper()
        dup_id = (by_asin.get(asin) if asin else None) or by_key.get(key)

        if dup_id and dup_id != d["id"] and dup_id in by_id:
            kept = by_id[dup_id]
            winner, loser = (d, kept) if _card_score(d) > _card_score(kept) else (kept, d)
            _absorb(winner, loser)
            fb_w = winner.get("feedback") or {}
            fb_l = loser.get("feedback") or {}
            winner["feedback"] = {k: max(int(fb_w.get(k) or 0), int(fb_l.get(k) or 0))
                                  for k in ("works", "expired")}
            older = min([p for p in (kept.get("published_at"), d.get("published_at")) if p] or [""])
            winner["first_seen"] = (kept.get("first_seen") or d.get("first_seen")
                                    or older or winner.get("published_at"))
            if winner is d:
                by_id.pop(dup_id, None)
                by_id[d["id"]] = d
                by_key[key] = d["id"]
                by_key[_title_key(kept["title"])] = d["id"]
                if kept.get("asin"):
                    by_asin[kept["asin"].upper()] = d["id"]
                if asin:
                    by_asin[asin] = d["id"]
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
        if asin:
            by_asin.setdefault(asin, d["id"])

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
            d["deal_kind"] = "code"
            d.pop("price_signal", None)
            added += 1
    return added


def cap_category(deals: List[Dict[str, Any]], category: str, limit: int):
    """Keep at most ``limit`` cards of one aisle so it cannot crowd the board.

    Promo-code cards go first (they are what the site is for), then the biggest
    discounts. Returns (kept, dropped_count); order of the kept cards is unchanged.
    """
    if limit <= 0:
        return deals, 0
    mine = [d for d in deals if d.get("category") == category]
    if len(mine) <= limit:
        return deals, 0
    mine.sort(key=lambda d: (0 if d.get("promo_code") else 1, -(d.get("discount_pct") or 0)))
    drop = {id(d) for d in mine[limit:]}
    return [d for d in deals if id(d) not in drop], len(drop)
