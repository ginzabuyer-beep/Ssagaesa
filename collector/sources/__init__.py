"""Public deal-feed sources. Each module exposes fetch(limit, timeout) -> list[dict]."""

from . import (  # noqa: F401
    amazon,
    camel,
    dealnews,
    salesaholic,
    sample,
    slickdeals,
    slickdeals_promo,
)

SOURCES = {
    "amazon": amazon,
    "dealnews": dealnews,
    "slickdeals": slickdeals,
    "slickdeals-promo": slickdeals_promo,
    "salesaholic": salesaholic,
    "camel": camel,
    "sample": sample,
}
