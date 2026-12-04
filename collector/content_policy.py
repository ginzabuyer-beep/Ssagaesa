"""Content policy for the 싸게사 board: no books, no adult products, no men's jackets.

Three product groups are kept off the site even when they are genuine Amazon
deals: books (they are media, not the household/tech/gift items the board is
about), adult products (the site is linked from community posts and should
stay safe to open anywhere) and men's jackets/coats (the board's reader asked
that men's 잠바 be left out).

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
# Men's jackets and coats
# --------------------------------------------------------------------------- #

# The rule needs a male marker *and* an outerwear noun, so "Women's Fleece
# Jacket" stays (women's), and so do men's shirts, shoes and hoodies that are
# not jackets. Outerwear words also live in things that are not clothing, so
# compounds such as "life jacket", "dust jacket", "top coat" (nail polish) and
# "coat hanger" are cut out before the noun search.
_MEN_POSSESSIVE = re.compile(
    r"(?:\bmen'?s'?\b|\bman'?s'?\b|\uB0A8\uC131|\uB0A8\uC790|\uB9E8\uC988)",
    re.I,
)

_MEN_MARKER = re.compile(
    r"(?:\bmen\b|\bman\b|\bmale\b|\bfor\s+men\b"
    r"|\bmen'?s'?\b|\bman'?s'?\b|\uB0A8\uC131|\uB0A8\uC790|\uB9E8\uC988)",
    re.I,
)

_WOMEN_MARKER = re.compile(
    r"(?:\bwom[ae]n(?:'s|s'|s)?\b|\bladies\b|\bgirls?'?\b|\uC5EC\uC131|\uC5EC\uC790|\uC6B0\uB9CC)",
    re.I,
)

_OUTERWEAR_FALSE_FRIENDS = re.compile(
    r"(?:\b(?:life|dust|water|cooling|heat\s?ing)\s+jackets?\b"
    r"|\bjacket\s+potato(?:es)?\b"
    r"|\b(?:base|top|gel|clear|color|colour|primer|sealer)\s+coats?\b"
    r"|\bcoat\s+(?:hangers?|racks?|hooks?|stands?|trees?)\b"
    r"|\bcoat\s+of\s+(?:paint|arms)\b"
    r"|\bpowder\s+coats?\b)",
    re.I,
)

_OUTERWEAR_NOUNS = re.compile(
    r"(?:\b(?:jackets?|coats?|parkas?|anoraks?|windbreakers?|overcoats?|raincoats?|outerwear)\b"
    r"|\uC7A0\uBC14|\uC810\uD37C|\uC790\uCF13|\uC7AC\uD0B7|\uCF54\uD2B8|\uD30C\uCE74|\uD328\uB529|\uBC14\uB78C\uB9C9\uC774)",
    re.I,
)


def _outerwear_text(text: str) -> str:
    return _OUTERWEAR_FALSE_FRIENDS.sub(" ", text or "")


def is_mens_outerwear_item(title: str = "", description: str = "") -> bool:
    """True for a jacket/coat made for men (left off the board on request).

    The garment noun has to be in the title: descriptions of other apparel
    often mention a coat or jacket in passing ("warmer without the bulk of a
    full coat"), and those items belong on the board. A title that names
    women's wear wins over a bare "for Men and Women" in the description.
    """
    head = _outerwear_text(title)
    if not _OUTERWEAR_NOUNS.search(head):
        return False
    if _WOMEN_MARKER.search(head) and not _MEN_POSSESSIVE.search(head):
        return False
    return bool(_MEN_MARKER.search(head)
                or _MEN_MARKER.search(_outerwear_text(description)))


# --------------------------------------------------------------------------- #
# Combined gate
# --------------------------------------------------------------------------- #

def blocked_reason(text: str = "", asin: Optional[str] = None,
                   source_category: Optional[str] = None,
                   title: Optional[str] = None,
                   description: Optional[str] = None) -> Optional[str]:
    """'book', 'adult', 'mens_outerwear', or None when the item may be published.

    ``title``/``description`` are the separate fields when the caller has them;
    without them the combined ``text`` is read as the title, which is fine for
    the word signals but would also let a description decide the men's rule.
    """
    if is_adult_item(text):
        return "adult"
    if is_book_item(text, asin=asin, source_category=source_category):
        return "book"
    if title is None:
        if is_mens_outerwear_item(text):
            return "mens_outerwear"
    elif is_mens_outerwear_item(title, description or ""):
        return "mens_outerwear"
    return None


def filter_blocked_deals(deals: Iterable[Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], Dict[str, int]]:
    """Split stored deals into (publishable, {'book': n, 'adult': n, 'mens_outerwear': n}).

    Applied to the archive on every run so cards collected before the policy
    existed are removed at the next refresh too.
    """
    kept: List[Dict[str, Any]] = []
    dropped = {"book": 0, "adult": 0, "mens_outerwear": 0}
    for deal in deals:
        text = " ".join(
            str(deal.get(field) or "")
            for field in ("title", "description", "summary_ko", "card_line")
        )
        reason = blocked_reason(text, asin=deal.get("asin"),
                                source_category=deal.get("source_category"),
                                title=str(deal.get("title") or ""),
                                description=str(deal.get("description") or ""))
        if reason:
            dropped[reason] += 1
            continue
        kept.append(deal)
    return kept, dropped
