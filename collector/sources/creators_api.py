"""Amazon Creators API – the official successor to Product Advertising API 5.0.

Two jobs, both driven by the credential pair L created in Associates Central
(`AMAZON_CREATORS_CREDENTIAL_ID` + `AMAZON_CREATORS_CREDENTIAL_SECRET`):

1. ``fetch()`` – discover real Amazon deals with ``SearchItems`` (a US search for
   $20+ items at least 20% off, across the site's main categories).
2. ``enrich_deals()`` – verify and complete the ASINs already on the board with
   ``GetItems`` (official price / list price / discount / image), and report the
   cards whose only offer is out of stock so the collector can drop them.

Authentication is OAuth 2.0 client_credentials. Amazon issues a credential
*version* together with the id and secret, and that version decides the token
endpoint, the scope spelling and the catalog Authorization header:

    version   auth                token endpoint                                   scope
    3.1 (NA)  Login with Amazon   https://api.amazon.com/auth/o2/token             creatorsapi::default
    3.2 (EU)  Login with Amazon   https://api.amazon.co.uk/auth/o2/token           creatorsapi::default
    3.3 (FE)  Login with Amazon   https://api.amazon.co.jp/auth/o2/token           creatorsapi::default
    2.1 (NA)  Cognito             https://creatorsapi.auth.us-east-1.amazoncognito.com/oauth2/token  creatorsapi/default
    2.2 (EU)  Cognito             https://creatorsapi.auth.eu-south-2.amazoncognito.com/oauth2/token creatorsapi/default
    2.3 (FE)  Cognito             https://creatorsapi.auth.us-west-2.amazoncognito.com/oauth2/token  creatorsapi/default

v3.x sends a JSON body and ``Authorization: Bearer <token>``; v2.x sends a
form-encoded body and ``Authorization: Bearer <token>, Version 2.x``. The catalog
itself is one host for every region: ``https://creatorsapi.amazon`` (endpoints
``/catalog/v1/getItems`` and ``/catalog/v1/searchItems``), with the marketplace
passed in the ``x-marketplace`` header and the ``marketplace`` field.

Nothing here runs unless the credentials are present: a local run without the
secrets simply skips the source and every existing feed keeps working.
"""

from __future__ import annotations

import json
import re
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Sequence, Tuple

NAME = "creators"
SOURCE_LABEL = "amazon-creators"

BASE_URL = "https://creatorsapi.amazon"
GET_ITEMS_PATH = "/catalog/v1/getItems"
SEARCH_ITEMS_PATH = "/catalog/v1/searchItems"
DEFAULT_MARKETPLACE = "www.amazon.com"
DEFAULT_VERSION = "3.1"

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# Credential version -> token endpoint / body encoding / scope / catalog header suffix.
AUTH_SPECS: Dict[str, Dict[str, str]] = {
    "3.1": {"url": "https://api.amazon.com/auth/o2/token", "encoding": "json",
            "scope": "creatorsapi::default", "suffix": ""},
    "3.2": {"url": "https://api.amazon.co.uk/auth/o2/token", "encoding": "json",
            "scope": "creatorsapi::default", "suffix": ""},
    "3.3": {"url": "https://api.amazon.co.jp/auth/o2/token", "encoding": "json",
            "scope": "creatorsapi::default", "suffix": ""},
    "2.1": {"url": "https://creatorsapi.auth.us-east-1.amazoncognito.com/oauth2/token",
            "encoding": "form", "scope": "creatorsapi/default", "suffix": ", Version 2.1"},
    "2.2": {"url": "https://creatorsapi.auth.eu-south-2.amazoncognito.com/oauth2/token",
            "encoding": "form", "scope": "creatorsapi/default", "suffix": ", Version 2.2"},
    "2.3": {"url": "https://creatorsapi.auth.us-west-2.amazoncognito.com/oauth2/token",
            "encoding": "form", "scope": "creatorsapi/default", "suffix": ", Version 2.3"},
}

# What every card needs from the catalog. offersV2 carries the live offer price,
# the shelf/list price and the saving percentage; images.primary.large the card
# picture; itemInfo.classifications the product group the content policy reads.
RESOURCES = (
    "itemInfo.title",
    "itemInfo.classifications",
    "itemInfo.features",
    "itemInfo.productInfo",
    "images.primary.large",
    "offersV2.listings.availability",
    "offersV2.listings.condition",
    "offersV2.listings.isBuyBoxWinner",
    "offersV2.listings.price",
    "offersV2.listings.dealDetails",
    "offersV2.listings.merchantInfo",
)

# Search categories and keywords for discovery. Only the site's own categories:
# no books, no media, no adult departments.
QUERIES: Tuple[Tuple[str, str], ...] = (
    ("Electronics", "wireless earbuds"),
    ("HomeAndKitchen", "air fryer"),
    ("Fashion", "sneakers"),
    ("SportsAndOutdoors", "yoga mat"),
    ("Beauty", "hair dryer"),
    ("PetSupplies", "dog bed"),
    ("ToysAndGames", "building toys"),
    ("ToolsAndHomeImprovement", "power drill"),
    ("Electronics", "bluetooth speaker"),
    ("HomeAndKitchen", "robot vacuum"),
    ("Fashion", "handbag"),
    ("SportsAndOutdoors", "water bottle"),
    ("Beauty", "skincare set"),
    ("PetSupplies", "cat tree"),
    ("ToysAndGames", "board game"),
    ("ToolsAndHomeImprovement", "tool set"),
    ("Electronics", "usb c charger"),
    ("HomeAndKitchen", "coffee maker"),
    ("Fashion", "winter jacket"),
    ("SportsAndOutdoors", "dumbbells"),
    ("Electronics", "power bank"),
    ("HomeAndKitchen", "blender"),
    ("Electronics", "smart watch"),
    ("HomeAndKitchen", "bed sheets"),
    ("HomeAndKitchen", "space heater"),
    # furniture (the site's 가구 aisle)
    ("HomeAndKitchen", "sofa couch"),
    ("HomeAndKitchen", "office chair"),
    ("HomeAndKitchen", "computer desk"),
    ("HomeAndKitchen", "bed frame"),
    ("HomeAndKitchen", "mattress"),
    ("HomeAndKitchen", "dresser nightstand"),
    ("HomeAndKitchen", "tv stand"),
    ("HomeAndKitchen", "bookshelf"),
    ("HomeAndKitchen", "dining table set"),
    ("HomeAndKitchen", "recliner chair"),
)

IN_STOCK_TYPES = {"IN_STOCK", "IN_STOCK_SCARCE"}
DEAD_TYPES = {"OUT_OF_STOCK", "UNAVAILABLE"}

REQUEST_DELAY = 1.0       # seconds between catalog calls (Amazon rate limits per second)
PER_QUERY_CAP = 5         # keep discovery spread over the categories, not one keyword's page
FURNITURE_QUERY_CAP = 2   # furniture is one aisle among many, not the storefront
FURNITURE_QUERIES = frozenset((
    "sofa couch", "office chair", "computer desk", "bed frame", "mattress",
    "dresser nightstand", "tv stand", "bookshelf", "dining table set", "recliner chair"))
PER_BRAND_CAP = 2         # at most this many cards of one brand from a single search
TOKEN_LEEWAY = 60         # refresh the token this many seconds before it expires

_TOKEN: Dict[str, Any] = {"key": None, "token": "", "expires_at": 0.0}


class CreatorsApiError(RuntimeError):
    """A Creators API call failed (auth, HTTP error, or malformed response)."""

    def __init__(self, message: str, status: Optional[int] = None, body: str = "") -> None:
        super().__init__(message)
        self.status = status
        self.body = body


# --------------------------------------------------------------------------- #
# Configuration
# --------------------------------------------------------------------------- #

def _env(name: str, default: str = "") -> str:
    value = (os.environ.get(name) or "").strip()
    return value or default


def configured() -> bool:
    """True when both credential halves are present (GitHub Actions secrets set)."""
    return bool(_env("AMAZON_CREATORS_CREDENTIAL_ID") and _env("AMAZON_CREATORS_CREDENTIAL_SECRET"))


def marketplace() -> str:
    return _env("AMAZON_CREATORS_MARKETPLACE", DEFAULT_MARKETPLACE).replace("https://", "").strip("/")


def resolve_version() -> str:
    """The credential version from Associates Central, or the best guess.

    Amazon hands the version out with the credential (3.1 NA, 2.1 NA, …). When
    only id+secret were copied, v3 LWA client ids start with ``amzn1.``; anything
    else is treated as the older Cognito credential for the same region.
    """
    raw = _env("AMAZON_CREATORS_VERSION")
    if raw in AUTH_SPECS:
        return raw
    if raw:
        if raw.startswith("3"):
            return "3.1"
        if raw.startswith("2"):
            return "2.1"
    client_id = _env("AMAZON_CREATORS_CREDENTIAL_ID")
    if client_id.startswith("amzn1."):
        return "3.1"
    return "2.1"


def auth_spec(version: Optional[str] = None) -> Dict[str, str]:
    version = version or resolve_version()
    return AUTH_SPECS.get(version, AUTH_SPECS[DEFAULT_VERSION])


def partner_tag(explicit: Optional[str] = None) -> str:
    """The Associates tracking id every request must carry (e.g. leahtoyou0e-20)."""
    if explicit and explicit.strip():
        return explicit.strip()
    tag = _env("AMAZON_ASSOC_TAG") or _env("AMAZON_PARTNER_TAG")
    if tag:
        return tag
    try:
        with open(os.path.join(ROOT, "config", "site.json"), encoding="utf-8") as fh:
            config = json.load(fh)
        return str(config.get("amazon_assoc_tag") or config.get("affiliate_tag") or "").strip()
    except (OSError, ValueError):
        return ""


def reset_token_cache() -> None:
    """Forget the cached access token (used by tests and after an auth failure)."""
    _TOKEN.update({"key": None, "token": "", "expires_at": 0.0})


# --------------------------------------------------------------------------- #
# HTTP seam (the only place that touches the network)
# --------------------------------------------------------------------------- #

def _http_post(url: str, body: bytes, headers: Dict[str, str], timeout: float) -> Tuple[int, str]:
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return int(resp.status), resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:  # 4xx/5xx still carries a JSON message
        try:
            return int(exc.code), exc.read().decode("utf-8", "replace")
        except OSError:
            return int(exc.code), ""


def _error_message(status: int, text: str) -> str:
    try:
        data = json.loads(text)
    except ValueError:
        return f"HTTP {status}: {text[:200]}"
    if isinstance(data, dict):
        code = data.get("error")
        detail = data.get("error_description") or data.get("message")
        message = f"{code}: {detail}" if code and detail else (detail or code)
        if message:
            return f"HTTP {status}: {message}"
    return f"HTTP {status}: {text[:200]}"


# --------------------------------------------------------------------------- #
# OAuth 2.0 client_credentials
# --------------------------------------------------------------------------- #

def get_token(timeout: float = 20, force: bool = False) -> str:
    """Fetch (or reuse) the access token. Cached for its full one-hour lifetime."""
    client_id = _env("AMAZON_CREATORS_CREDENTIAL_ID")
    client_secret = _env("AMAZON_CREATORS_CREDENTIAL_SECRET")
    if not client_id or not client_secret:
        raise CreatorsApiError("AMAZON_CREATORS_CREDENTIAL_ID / _SECRET are not set")

    version = resolve_version()
    key = (client_id, client_secret, version)
    now = time.time()
    if not force and _TOKEN.get("key") == key and _TOKEN.get("token") \
            and float(_TOKEN.get("expires_at") or 0) > now:
        return str(_TOKEN["token"])

    spec = auth_spec(version)
    credentials = {
        "grant_type": "client_credentials",
        "client_id": client_id,
        "client_secret": client_secret,
        "scope": spec["scope"],
    }
    if spec["encoding"] == "json":
        body = json.dumps(credentials).encode("utf-8")
        headers = {"Content-Type": "application/json", "Accept": "application/json"}
    else:
        body = urllib.parse.urlencode(credentials).encode("utf-8")
        headers = {"Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json"}

    status, text = _http_post(spec["url"], body, headers, timeout)
    if status != 200:
        raise CreatorsApiError(f"token request failed – {_error_message(status, text)}",
                               status=status, body=text)
    try:
        data = json.loads(text)
        token = str(data["access_token"])
        expires_in = float(data.get("expires_in") or 3600)
    except (ValueError, KeyError, TypeError) as exc:
        raise CreatorsApiError(f"token response not understood: {exc}", status=status, body=text) from exc

    _TOKEN.update({"key": key, "token": token, "expires_at": time.time() + max(expires_in - TOKEN_LEEWAY, 60)})
    return token


# --------------------------------------------------------------------------- #
# Catalog calls
# --------------------------------------------------------------------------- #

def _catalog(path: str, payload: Dict[str, Any], timeout: float = 20,
             version: Optional[str] = None, retries: int = 1) -> Dict[str, Any]:
    version = version or resolve_version()
    spec = auth_spec(version)
    headers = {
        "Authorization": f"Bearer {get_token(timeout=timeout)}{spec['suffix']}",
        "Content-Type": "application/json",
        "Accept": "application/json",
        "x-marketplace": marketplace(),
    }
    body = json.dumps(payload).encode("utf-8")
    status, text = _http_post(BASE_URL + path, body, headers, timeout)
    if status in (429, 500, 502, 503, 504) and retries > 0:
        time.sleep(1.0)
        return _catalog(path, payload, timeout=timeout, version=version, retries=retries - 1)
    if status == 401:
        reset_token_cache()  # an expired/revoked token: the next run fetches a new one
    if status != 200:
        raise CreatorsApiError(_error_message(status, text), status=status, body=text)
    try:
        data = json.loads(text)
    except ValueError as exc:
        raise CreatorsApiError(f"catalog response not JSON: {text[:200]}", status=status, body=text) from exc
    if not isinstance(data, dict):
        raise CreatorsApiError(f"catalog response not an object: {text[:200]}", status=status, body=text)
    return data


def _items_of(data: Dict[str, Any], *containers: str) -> List[Dict[str, Any]]:
    """Pull the items array out of `itemsResult` / `itemResults` / `searchResult`."""
    for name in containers:
        container = data.get(name)
        if isinstance(container, dict) and isinstance(container.get("items"), list):
            return [item for item in container["items"] if isinstance(item, dict)]
    if isinstance(data.get("items"), list):
        return [item for item in data["items"] if isinstance(item, dict)]
    return []


def _chunks(items: Sequence[str], size: int) -> List[List[str]]:
    return [list(items[i:i + size]) for i in range(0, len(items), size)]


def get_items(asins: Sequence[str], tag: Optional[str] = None, timeout: float = 20,
              batch_size: int = 10, resources: Sequence[str] = RESOURCES,
              version: Optional[str] = None) -> Tuple[Dict[str, Dict[str, Any]], List[Dict[str, Any]]]:
    """Look up ASINs in batches of up to 10. Returns ({ASIN: item}, errors)."""
    tag = partner_tag(tag)
    if not tag:
        raise CreatorsApiError("no partner tag (AMAZON_ASSOC_TAG / config amazon_assoc_tag)")
    wanted: List[str] = []
    seen = set()
    for asin in asins:
        clean = str(asin or "").strip().upper()
        if len(clean) == 10 and clean not in seen:
            seen.add(clean)
            wanted.append(clean)

    items: Dict[str, Dict[str, Any]] = {}
    errors: List[Dict[str, Any]] = []
    first = True
    for batch in _chunks(wanted, max(1, min(batch_size, 10))):
        if not first:
            time.sleep(REQUEST_DELAY)
        first = False
        payload = {
            "itemIds": batch,
            "itemIdType": "ASIN",
            "marketplace": marketplace(),
            "partnerTag": tag,
            "resources": list(resources),
        }
        data = _catalog(GET_ITEMS_PATH, payload, timeout=timeout, version=version)
        for item in _items_of(data, "itemsResult", "itemResults"):
            asin = str(item.get("asin") or "").strip().upper()
            if asin:
                items[asin] = item
        errors.extend(err for err in (data.get("errors") or []) if isinstance(err, dict))
    return items, errors


def search_items(keywords: str, search_index: Optional[str] = None, tag: Optional[str] = None,
                 timeout: float = 20, item_count: int = 10, min_price_cents: int = 2000,
                 min_saving_percent: int = 20, condition: str = "New",
                 resources: Sequence[str] = RESOURCES, version: Optional[str] = None,
                 item_page: int = 1) -> List[Dict[str, Any]]:
    """One SearchItems page: up to 10 items matching a keyword search.

    The price floor and the minimum saving are the deal board's own filters; pass
    ``0`` for either to look a title up as-is (identifying a product that arrived
    without an ASIN, rather than hunting for a bargain).
    """
    tag = partner_tag(tag)
    if not tag:
        raise CreatorsApiError("no partner tag (AMAZON_ASSOC_TAG / config amazon_assoc_tag)")
    payload: Dict[str, Any] = {
        "keywords": keywords,
        "marketplace": marketplace(),
        "partnerTag": tag,
        "condition": condition,
        "availability": "Available",
        "itemCount": max(1, min(int(item_count), 10)),
        "itemPage": max(1, min(int(item_page), 10)),
        "resources": list(resources),
    }
    if int(min_price_cents or 0) > 0:
        payload["minPrice"] = int(min_price_cents)
    if int(min_saving_percent or 0) > 0:
        payload["minSavingPercent"] = int(min_saving_percent)
    if search_index:
        payload["searchIndex"] = search_index
    try:
        data = _catalog(SEARCH_ITEMS_PATH, payload, timeout=timeout, version=version)
    except CreatorsApiError as exc:
        if exc.status == 404:  # ResourceNotFoundException: no results for this query
            return []
        raise
    return _items_of(data, "searchResult")


# --------------------------------------------------------------------------- #
# Item parsing
# --------------------------------------------------------------------------- #

def _avail_type(listing: Dict[str, Any]) -> str:
    raw = ((listing.get("availability") or {}).get("type") or "").strip().upper()
    return raw.replace(" ", "_")


def _amount(money: Any) -> Optional[float]:
    if not isinstance(money, dict):
        return None
    try:
        value = float(money.get("amount"))
    except (TypeError, ValueError):
        return None
    return value if 0.01 <= value <= 100000 else None


def _percent(value: Any) -> Optional[int]:
    try:
        number = int(round(float(value)))
    except (TypeError, ValueError):
        return None
    return number if 0 < number < 100 else None


def best_listing(item: Dict[str, Any]) -> Dict[str, Any]:
    """The offer a shopper would actually land on: in stock, buy box, new."""
    listings = ((item.get("offersV2") or {}).get("listings") or [])
    listings = [listing for listing in listings if isinstance(listing, dict)]
    if not listings:
        return {}

    def rank(listing: Dict[str, Any]) -> Tuple[int, int, int, int]:
        availability = _avail_type(listing)
        condition = str((listing.get("condition") or {}).get("value") or "").strip().lower()
        return (
            1 if availability in IN_STOCK_TYPES else 0,
            1 if availability not in DEAD_TYPES else 0,
            1 if listing.get("isBuyBoxWinner") else 0,
            1 if condition == "new" else 0,
        )

    return max(listings, key=rank)


def _pricing(listing: Dict[str, Any]) -> Tuple[Optional[float], Optional[float], Optional[int]]:
    """(price, list price, discount %) from an offersV2 listing."""
    price_block = listing.get("price") or {}
    price = _amount(price_block.get("money"))
    basis_block = price_block.get("savingBasis") or {}
    basis = _amount(basis_block.get("money"))
    pct = _percent((price_block.get("savings") or {}).get("percentage"))
    if price and basis and basis >= price * 1.02:
        computed = int(round((1 - price / basis) * 100))
        return price, basis, pct or computed
    return price, None, pct


def item_to_raw(item: Dict[str, Any], now: Optional[datetime] = None) -> Optional[Dict[str, Any]]:
    """Turn a Creators API item into the raw-feed shape `normalize.build_deal` expects."""
    asin = str(item.get("asin") or "").strip().upper()
    info = item.get("itemInfo") or {}
    title = str((info.get("title") or {}).get("displayValue") or "").strip()
    adult = ((info.get("productInfo") or {}).get("isAdultProduct") or {}).get("displayValue")
    if adult is True or str(adult).strip().lower() == "true":
        return None  # the site never carries adult products, whatever the title says
    listing = best_listing(item)
    price, list_price, pct = _pricing(listing)
    if not asin or not title or not price:
        return None

    features = (info.get("features") or {}).get("displayValues") or []
    description = " ".join(str(feature) for feature in features[:3] if feature)
    group = str(((info.get("classifications") or {}).get("productGroup") or {}).get("displayValue") or "")
    image = (((item.get("images") or {}).get("primary") or {}).get("large") or {}).get("url") or ""
    stamp = (now or datetime.now(timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ")
    link = item.get("detailPageURL") or f"https://{marketplace()}/dp/{asin}"

    return {
        "source": SOURCE_LABEL,
        "title": title,
        "link": link,
        "description": description,
        "price": price,
        "list_price": list_price,
        "discount_pct": pct,
        "image": image,
        "asin": asin,
        "retailer": "Amazon",
        "source_category": group,
        "published": stamp,
        "availability": _avail_type(listing),
    }


# --------------------------------------------------------------------------- #
# Discovery (the source's fetch)
# --------------------------------------------------------------------------- #

def _int_env(name: str, default: int) -> int:
    try:
        return int(float(_env(name, str(default))))
    except ValueError:
        return default


def _title_words(title: str) -> List[str]:
    return re.findall(r"[a-z0-9]+", str(title or "").lower())


def family_key(title: str) -> str:
    """First six words of a title: one product ("owala freesip stainless steel water bottle").

    Colour and size variations of one product share it, so a search adds the
    product once instead of filling the board with near-identical cards, while
    different models of one brand ("new balance women s 608" / "... 515") stay apart.
    """
    return " ".join(_title_words(title)[:6])


def dedupe_families(deals: List[Dict[str, Any]]) -> tuple:
    """Keep one discovered card per product family across runs: (kept, dropped count).

    ``fetch`` already skips colour/size variations inside a run, but a later run
    can surface a sibling of a card that is on the board. The card seen first
    stays, so links people already shared keep working.
    """
    first: Dict[str, Dict[str, Any]] = {}
    for d in deals:
        if d.get("source") != SOURCE_LABEL:
            continue
        key = family_key(d.get("title") or "")
        if not key:
            continue
        seen = str(d.get("first_seen") or d.get("published_at") or "")
        best = first.get(key)
        if best is None or seen < str(best.get("first_seen") or best.get("published_at") or ""):
            first[key] = d
    keep_ids = {id(d) for d in first.values()}
    kept = [d for d in deals
            if d.get("source") != SOURCE_LABEL or not family_key(d.get("title") or "") or id(d) in keep_ids]
    return kept, len(deals) - len(kept)


def brand_key(title: str) -> str:
    words = _title_words(title)
    return words[0] if words else ""


def fetch(limit: int = 40, timeout: int = 20) -> List[Dict[str, Any]]:
    """Discover official Amazon deals across the board's categories.

    Returns [] (without any network call) when the Creators credentials are not
    configured, so a local run or a fork without the secrets keeps working.
    """
    if not configured():
        return []
    tag = partner_tag()
    if not tag:
        return []

    # Discovery is a supplement to the curated feeds, not a takeover: a run adds
    # a few cards from each category, and the board stays balanced.
    # Discovery keeps its own budget: the collector's per-source --limit is sized
    # for the feeds, and capping at it would stop before the last searches run.
    budget = _int_env("AMAZON_CREATORS_MAX_ITEMS", 175)
    limit = max(1, budget)
    min_saving = _int_env("AMAZON_CREATORS_MIN_SAVING_PERCENT", 20)
    min_price_cents = _int_env("AMAZON_CREATORS_MIN_PRICE_CENTS", 2000)
    floor = min_price_cents / 100.0
    out: List[Dict[str, Any]] = []
    seen = set()
    families = set()
    last_error: Optional[Exception] = None
    first = True

    for search_index, keywords in QUERIES:
        if len(out) >= limit:
            break
        if not first:
            time.sleep(REQUEST_DELAY)
        first = False
        try:
            items = search_items(
                keywords,
                search_index=search_index,
                tag=tag,
                timeout=timeout,
                min_price_cents=min_price_cents,
                min_saving_percent=min_saving,
            )
        except CreatorsApiError as exc:
            last_error = exc
            if exc.status in (401, 403, 429):
                break  # auth/quota problem – do not burn the rest of the calls
            continue
        added_here = 0
        brands: Dict[str, int] = {}
        for item in items:
            raw = item_to_raw(item)
            if not raw or raw["asin"] in seen:
                continue
            family, brand = family_key(raw["title"]), brand_key(raw["title"])
            if family in families or brands.get(brand, 0) >= PER_BRAND_CAP:
                continue
            if raw.get("availability") not in IN_STOCK_TYPES:
                continue
            if not raw.get("price") or raw["price"] < floor:
                continue
            if not raw.get("list_price") or int(raw.get("discount_pct") or 0) < min_saving:
                continue
            seen.add(raw["asin"])
            families.add(family)
            brands[brand] = brands.get(brand, 0) + 1
            out.append(raw)
            added_here += 1
            if len(out) >= limit or added_here >= (
                    FURNITURE_QUERY_CAP if keywords in FURNITURE_QUERIES else PER_QUERY_CAP):
                break

    if not out and last_error is not None:
        raise last_error
    return out


# --------------------------------------------------------------------------- #
# Enrichment of the cards already on the board
# --------------------------------------------------------------------------- #

def enrich_deals(deals: List[Dict[str, Any]], tag: Optional[str] = None, timeout: float = 20,
                 batch_size: int = 10, min_saving: int = 20,
                 min_price: float = 20.0) -> Dict[str, Any]:
    """Verify archived ASINs and fill what the feeds left blank.

    - fills a missing price / list price / discount percent / card image from the
      official offer (OffersV2 + Images)
    - keeps cards this source discovered current: their price, list price and
      discount are replaced by the official offer, and a card that stopped being
      a deal (back to full price, below the $ floor) is dropped
    - collects the ids of cards whose only offer is out of stock / unavailable, so
      the caller can drop them from the board

    Cards from other feeds and ASINs the API does not answer for are left alone.
    Returns ``{"ok", "checked", "items", "updated", "dropped": [ids], "errors"}``.
    """
    result: Dict[str, Any] = {"ok": True, "checked": 0, "items": 0, "updated": 0,
                              "dropped": [], "errors": 0}
    if not configured():
        result["ok"] = False
        result["skipped"] = "not configured"
        return result

    asins = sorted({str(deal.get("asin") or "").strip().upper()
                    for deal in deals if str(deal.get("asin") or "").strip()})
    asins = [asin for asin in asins if len(asin) == 10]
    if not asins:
        return result

    items, errors = get_items(asins, tag=tag, timeout=timeout, batch_size=batch_size)
    result["checked"] = len(asins)
    result["items"] = len(items)
    result["errors"] = len(errors)

    for deal in deals:
        asin = str(deal.get("asin") or "").strip().upper()
        item = items.get(asin) if asin else None
        if not item:
            continue
        listing = best_listing(item)
        if _avail_type(listing) in DEAD_TYPES:
            result["dropped"].append(deal.get("id") or asin)
            continue

        price, list_price, pct = _pricing(listing)
        image = (((item.get("images") or {}).get("primary") or {}).get("large") or {}).get("url") or ""
        changed = False

        if str(deal.get("source") or "") == SOURCE_LABEL and price:
            # A card this source found: the official offer is the truth, so a price
            # that has moved is replaced and a deal that ended leaves the board.
            new_list = list_price if (list_price and list_price >= price * 1.02) else None
            new_pct = int(round((1 - price / new_list) * 100)) if new_list else None
            if not new_list or (new_pct or 0) < min_saving or price < min_price:
                result["dropped"].append(deal.get("id") or asin)
                continue
            old = (round(_positive(deal.get("price")) or 0, 2),
                   round(_positive(deal.get("list_price")) or 0, 2) or None,
                   int(deal.get("discount_pct") or 0) or None)
            new = (round(price, 2), round(new_list, 2), new_pct)
            if old != new:
                deal["price"] = price
                deal["list_price"] = new_list
                deal["discount_pct"] = new_pct
                changed = True
        else:
            if not _positive(deal.get("price")) and price:
                deal["price"] = price
                changed = True
            card_price = _positive(deal.get("price")) or price
            if not _positive(deal.get("list_price")) and list_price and card_price \
                    and list_price >= card_price * 1.02:
                deal["list_price"] = list_price
                changed = True
            # A promo-code card with no shelf price: Amazon's price right now is
            # the price before the code, so it is the honest "was" figure.
            if not _positive(deal.get("list_price")) and deal.get("promo_code") \
                    and card_price and price and card_price * 1.05 <= price <= card_price * 10:
                deal["list_price"] = price
                changed = True
            if not _positive(deal.get("discount_pct")):
                card_list = _positive(deal.get("list_price"))
                if card_price and card_list and card_list > card_price * 1.02:
                    deal["discount_pct"] = int(round((1 - card_price / card_list) * 100))
                    changed = True
                elif pct:
                    deal["discount_pct"] = pct
                    changed = True
        if image and not deal.get("image"):
            deal["image"] = image
            changed = True
        # the card keeps whatever picture it came with; Amazon's own product
        # photo is kept beside it for the channel posts and the email, where a
        # copy hosted by another deal site or channel should not be re-sent
        if image and deal.get("amazon_image") != image:
            deal["amazon_image"] = image  # not a card change: the count stays as is
        if changed:
            result["updated"] += 1

    return result


def _positive(value: Any) -> Optional[float]:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None
