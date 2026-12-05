"""Public deal-feed sources. Each module exposes fetch(limit, timeout) -> list[dict]."""

from . import (  # noqa: F401
    amazon,
    camel,
    creators_api,
    dealnews,
    salesaholic,
    sample,
    savewithmia,
    slickdeals,
    slickdeals_promo,
)

SOURCES = {
    "amazon": amazon,
    "creators": creators_api,
    "dealnews": dealnews,
    "slickdeals": slickdeals,
    "slickdeals-promo": slickdeals_promo,
    "salesaholic": salesaholic,
    "savewithmia": savewithmia,
    "camel": camel,
    "sample": sample,
}
