"""Amazon promo-code posts from the Slickdeals search feed.

Registered as its own source so a run can ask for the promo-code slice on top of
the general hot-deals feed (see slickdeals.fetch_promo): these posts name the
code, the deal price and the regular price, which is what the promo-code-only
site needs.
"""

from __future__ import annotations

from typing import Any, Dict, List

from . import slickdeals

NAME = "slickdeals-promo"
SOURCE_LABEL = "slickdeals-promo"


def fetch(limit: int = 60, timeout: int = 20) -> List[Dict[str, Any]]:
    return slickdeals.fetch_promo(limit=limit, timeout=timeout)
