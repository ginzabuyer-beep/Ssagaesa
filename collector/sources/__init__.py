"""Public deal-feed sources. Each module exposes fetch(limit, timeout) -> list[dict]."""

from . import amazon, dealnews, sample, slickdeals  # noqa: F401

SOURCES = {
    "amazon": amazon,
    "dealnews": dealnews,
    "slickdeals": slickdeals,
    "sample": sample,
}
