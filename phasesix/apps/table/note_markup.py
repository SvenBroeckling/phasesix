"""A note's text is Markdown; the server renders it, so clients never send HTML."""

from functools import lru_cache

from phasesix.utils import MARKUP_ATTRIBUTES, MARKUP_TAGS, markup_html

# No images: a note must not make everyone at the table load an outside picture.
NOTE_TAGS = MARKUP_TAGS - {"img"}
NOTE_ATTRIBUTES = {"a": MARKUP_ATTRIBUTES["a"]}


def note_html(text):
    """``text`` (a note's ``data.text``) as cleaned HTML; "" for none.

    Line breaks stay line breaks, as typed in the note. Links open in a new
    tab. Players write notes too, so everything else is stripped.
    """
    if not isinstance(text, str) or not text.strip():
        return ""
    return _render(text)


@lru_cache(maxsize=512)
def _render(text):
    html = markup_html(
        text,
        tags=NOTE_TAGS,
        attributes=NOTE_ATTRIBUTES,
        strip=True,
        extensions=("tables", "nl2br"),
    )
    # bleach writes every link it keeps as "<a href=..."; text can't hold a raw "<".
    return html.replace("<a ", '<a target="_blank" rel="noopener" ')
