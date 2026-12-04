"""Content policy for the 싸게사 board: no books, no adult products.

Two product groups are kept off the site even when they are genuine Amazon
deals: books (they are media, not the household/tech/gift items the board is
about) and adult products (the site is linked from community posts and should
stay safe to open anywhere).

The rules are deliberately narrow. A word such as "book" also appears in
laptop and furniture names, so known compounds (MacBook, Chromebook, Galaxy
Book, bookshelf, …) are removed from the text before the book signals are
checked. The same care applies to massagers: a hand, neck or TENS massager is a
normal deal, so only the explicit adult terms are blocked.
"""

from __future__ import annotations

import re
from typing import Any, Dict, Iterable, List, Optional, Tuple

# --------------------------------------------------------------------------- #
# Books
# --------------------------------------------------------------------------- #

# ISBN-10 ASINs are digits (often ending in X). Amazon's own product IDs start
# with B0, so a purely numeric 10-character ASIN is a printed book.
_ISBN10 = re.compile(r"^\d{9}[\dXx]$")

# Category labels the feeds use for books.
_BOOK_CATEGORIES = {
    "books", "book", "kindle store", "kindle ebooks", "audible", "audiobooks",
    "books & textbooks", "textbooks", "comics & graphic novels",
}

# Compounds that contain a book word but are not books. They are cut out of the
# text before the signal search, so "MacBook Pro" or "bookshelf" never matches.
_BOOK_FALSE_FRIENDS = re.compile(
    r"\b(?:mac\s?book|chrome\s?book|note\s?book|galaxy\s?book|surface\s?book|"
    r"pixel\s?book|zen\s?book|book\s?bag|bookbag|book\s?shelf|bookshelf|"
    r"book\s?case|bookcase|book\s?mark|bookmark|book\s?end|bookend|"
    r"book\s?light|book\s?lamp|book\s?stand|book\s?holder|book\s?rest|"
    r"book\s?sleeve|book\s?cover|book\s?safe|address\s?book|photo\s?book|"
    r"sketch\s?book|sketchbook|hand\s?book|handbook|guide\s?book|"
    r"year\s?book|yearbook|play\s?book|playbook|face\s?book|pocket\s?book|"
    r"reading\s?light|comic\s?book\s?storage|book\s?storage)\b",
    re.I,
)

_BOOK_SIGNALS = re.compile(
    r"\b(?:"
    r"hardcover|hard\s?back|paperback|paper\s?back|softcover|"
    r"kindle(?:\s+(?:edition|ebook|book))?|ebook|e-book|audiobook|audio\s+cd|"
    r"textbook|workbook|study\s+guide|"
    r"coloring\s+book|colouring\s+book|comic\s+book|graphic\s+novel|manga|"
    r"vol(?:ume)?\.?\s*\d+|tractates?|sermons?|devotional|bible\s+study|"
    r"cookbook|cook\s+book|board\s+book|picture\s+book|chapter\s+book|"
    r"children'?s\s+book|novel|memoir|biography|autobiography|"
    r"isbn|spiral[- ]bound|mass\s+market|large\s+print|"
    r"boxed\s+set\s+of\s+books|books?\b"
    r")",
    re.I,
)


def is_isbn_asin(asin: Optional[str]) -> bool:
    """True when the Amazon ASIN is an ISBN-10, i.e. a printed book."""
    return bool(asin and _ISBN10.match(str(asin).strip()))


def is_book_item(text: str = "", asin: Optional[str] = None,
                 source_category: Optional[str] = None) -> bool:
    """True when an item is a book/ebook/audiobook.

    ``text`` is the title plus description as plain text.
    """
    if is_isbn_asin(asin):
        return True
    category = (source_category or "").strip().lower()
    if category in _BOOK_CATEGORIES:
        return True
    haystack = _BOOK_FALSE_FRIENDS.sub(" ", text or "")
    return bool(_BOOK_SIGNALS.search(haystack))


# --------------------------------------------------------------------------- #
# Adult products
# --------------------------------------------------------------------------- #

# Only explicit terms. Generic massage gear (hand/neck/back massager, massage
# gun, TENS/EMS unit) is not in this list and stays on the board.
_ADULT_SIGNALS = re.compile(
    r"\b(?:"
    r"sex\s+toys?|adult\s+toys?|sex\s+dolls?|adult\s+novelt(y|ies)|"
    r"vibrators?|dildos?|masturbat(?:or|ors|ion|ing)|strokers?|"
    r"cock\s+rings?|butt\s+plug|anal\s+plug|anal\s+beads|"
    r"bondage|bdsm|fetish|flogger|nipple\s+clamps?|"
    r"erotic|erotica|porn(?:o|ographic)?|"
    r"prostate\s+massagers?|clitoral|g-?spot|"
    r"penis|vagina|"
    r"personal\s+massagers?"
    r")\b",
    re.I,
)


def is_adult_item(text: str = "") -> bool:
    """True when the text names an explicit adult product."""
    return bool(_ADULT_SIGNALS.search(text or ""))


# --------------------------------------------------------------------------- #
# Combined gate
# --------------------------------------------------------------------------- #

def blocked_reason(text: str = "", asin: Optional[str] = None,
                   source_category: Optional[str] = None) -> Optional[str]:
    """'book', 'adult', or None when the item may be published."""
    if is_adult_item(text):
        return "adult"
    if is_book_item(text, asin=asin, source_category=source_category):
        return "book"
    return None


def filter_blocked_deals(deals: Iterable[Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], Dict[str, int]]:
    """Split stored deals into (publishable, {'book': n, 'adult': n}).

    Applied to the archive on every run so cards collected before the policy
    existed are removed at the next refresh too.
    """
    kept: List[Dict[str, Any]] = []
    dropped = {"book": 0, "adult": 0}
    for deal in deals:
        text = " ".join(
            str(deal.get(field) or "")
            for field in ("title", "description", "summary_ko", "card_line")
        )
        reason = blocked_reason(text, asin=deal.get("asin"),
                                source_category=deal.get("source_category"))
        if reason:
            dropped[reason] += 1
            continue
        kept.append(deal)
    return kept, dropped
