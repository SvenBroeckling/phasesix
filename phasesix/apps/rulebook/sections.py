"""The sections file the rulebook project uploads with an online PDF: the text of
every section of the book with its page, for the search (``WorldBookSections``)."""

import json

FORMAT = 1
MAX_SECTIONS = 5000
MAX_BYTES = 10 * 1024 * 1024


class InvalidSections(ValueError):
    """The file does not follow the format; the message names the reason."""


def _is_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _section(number, data, page_count):
    """The stored fields of one section, checked."""
    if not isinstance(data, dict):
        raise InvalidSections(f"Section {number} is not an object")
    path = data.get("path")
    printed_page = data.get("printed_page")
    for valid, name in (
        (_is_int(data.get("level")) and data["level"] >= 1, "level"),
        (
            isinstance(path, list)
            and path
            and all(isinstance(title, str) and title.strip() for title in path),
            "path",
        ),
        (isinstance(data.get("title"), str) and data["title"].strip(), "title"),
        (
            _is_int(data.get("pdf_page")) and 1 <= data["pdf_page"] <= page_count,
            "pdf_page",
        ),
        (printed_page is None or isinstance(printed_page, str), "printed_page"),
        (isinstance(data.get("text"), str), "text"),
    ):
        if not valid:
            raise InvalidSections(f"Section {number} has an invalid '{name}'")
    return {
        name: data.get(name)
        for name in ("level", "path", "title", "pdf_page", "printed_page", "text")
    }


def parse_sections(raw, *, world_identifier, language, pdf_sha256):
    """The sections of the file ``raw`` (bytes) that belongs to the PDF with
    ``pdf_sha256``. Raises ``InvalidSections`` when anything does not fit."""
    try:
        data = json.loads(raw)
        # PostgreSQL stores neither half surrogate pairs nor NUL characters.
        text = json.dumps(data, ensure_ascii=False)
        text.encode()
    except (ValueError, RecursionError) as error:
        raise InvalidSections("'sections' is not valid JSON in UTF-8") from error
    if "\\u0000" in text:
        raise InvalidSections("'sections' contains a NUL character")
    if not isinstance(data, dict):
        raise InvalidSections("'sections' is not a JSON object")
    if not _is_int(data.get("format")) or data["format"] != FORMAT:
        raise InvalidSections(f"Unknown sections format, expected {FORMAT}")
    for name, expected in (
        ("world_identifier", world_identifier),
        ("language", language),
        ("pdf_sha256", pdf_sha256),
    ):
        if data.get(name) != expected:
            raise InvalidSections(f"'{name}' of the sections does not match the upload")
    page_count, sections = data.get("page_count"), data.get("sections")
    if not _is_int(page_count) or page_count < 1:
        raise InvalidSections("Invalid 'page_count'")
    if not isinstance(sections, list) or len(sections) > MAX_SECTIONS:
        raise InvalidSections(
            f"'sections' must be a list of at most {MAX_SECTIONS} sections"
        )
    return [
        _section(number, section, page_count)
        for number, section in enumerate(sections, 1)
    ]
