"""Text helpers of the search: folding, query terms, snippets and highlighting."""

import re
import unicodedata

from django.utils.html import escape
from django.utils.safestring import mark_safe

# Leading articles are left out of the title key, so "Die Silberorchidee"
# matches "silberorchidee" as well as the item "Silberorchidee".
ARTICLES = frozenset(
    {"der", "die", "das", "den", "dem", "des", "ein", "eine", "the", "a", "an"}
)
WORD_RE = re.compile(r"\w+")


def fold(value):
    """``value`` lower case, without accents and with single spaces: "Dämon" -> "damon".

    Indexing and searching fold alike; ``casefold`` turns "ß" into "ss" as
    PostgreSQL's unaccent does.
    """
    decomposed = unicodedata.normalize("NFKD", value or "")
    stripped = "".join(c for c in decomposed if not unicodedata.combining(c))
    return " ".join(stripped.casefold().split())


def title_key(title):
    """The folded title without a leading article, for trigram matching."""
    words = fold(title).split()
    if len(words) > 1 and words[0] in ARTICLES:
        words = words[1:]
    return " ".join(words)


def query_terms(query):
    """The folded words of ``query``, in order, without duplicates."""
    return list(dict.fromkeys(WORD_RE.findall(fold(query))))


def prefix_tsquery(terms):
    """A raw tsquery matching every term as a word prefix: ``'drach':* & 'kon':*``.

    The terms are ``\\w+`` words, so they carry no quotes or operators.
    """
    return " & ".join(f"'{term}':*" for term in terms)


def _matches(word, terms):
    folded = fold(word)
    return any(term in folded for term in terms)


def snippet(text, terms, words=28):
    """About ``words`` words of ``text`` around the first one containing a term.

    Starts at the beginning when no word matches; "…" marks cut ends.
    """
    tokens = (text or "").split()
    if not tokens:
        return ""
    hit = next((i for i, token in enumerate(tokens) if _matches(token, terms)), 0)
    start = max(0, min(hit - words // 3, len(tokens) - words))
    part = " ".join(tokens[start : start + words])
    prefix = "… " if start else ""
    suffix = " …" if start + words < len(tokens) else ""
    return f"{prefix}{part}{suffix}"


def highlight(text, terms):
    """``text`` escaped, with each word that contains a term in ``<mark>``."""
    out = []
    for part in re.split(r"(\w+)", text or ""):
        if part and WORD_RE.fullmatch(part) and _matches(part, terms):
            out.append(f"<mark>{escape(part)}</mark>")
        else:
            out.append(escape(part))
    return mark_safe("".join(out))
