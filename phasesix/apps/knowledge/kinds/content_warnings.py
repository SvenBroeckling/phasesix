"""Content warnings and lines and veils in the documents.

``/content-warnings.md`` is the catalogue, read-only, for everyone. Campaigns
(``CampaignDoc``) and master plots (``PlotConcept``) show their content
warnings to whoever reads them and take ``content_warnings`` from their
editors: the campaign's game master (catalogue topics by id or name, own
topics by name) and staff for a master (catalogue topics only). A campaign
plot shows its campaign's, read-only.

The combined lines and veils of a campaign (``limits.combined_limits``) are
shown to its participants only, in the campaign document and its plot's;
everybody else gets no trace of them. Nobody's own marks are readable or
settable here.
"""

import re

from django.core.exceptions import ValidationError
from django.urls import path

from apps.content_warnings import limits, lists
from apps.content_warnings.models import ContentWarning, catalogue_name_q
from apps.knowledge.docs import Doc, document, link

FIELD = "content_warnings"

LIMITS_NOTE = (
    "Lines and veils are what the participants do not want in the game. "
    "When you help the game master write, keep every line out of the story "
    "entirely, and let veiled topics happen only off-screen: mention that "
    "they happened, never describe them."
)

PROMPT_NOTES = f"""\
Content warnings say what a campaign or master plot may contain. The \
catalogue is /content-warnings.md, with ids and names in German and English. \
A campaign's game master sets them with `content_warnings` in \
/campaigns/<slug>.md (catalogue topics by id or name, or own topics by name); \
staff set a master plot's in /plots/<id>.md (catalogue topics only). Write the \
complete list in order, the most important first: what you leave out is \
removed. A campaign plot shows its campaign's. {LIMITS_NOTE} Participants \
read them in the campaign's and its plot's documents; who chose what is \
never shown."""


def catalogue_path():
    return link("content-warnings")


def campaign_hint():
    return (
        "The complete list of content warnings in order, the most important "
        'first: ids (numbers, also as strings such as "12") or names (German '
        f"or English) of {catalogue_path()}; any other name is an own topic of "
        "this campaign, added if new. An own topic needs a word: digits alone "
        "are always a catalogue id. What you leave out is removed."
    )


def plot_hint():
    return (
        "The complete list of content warnings in order, the most important "
        'first: ids (numbers, also as strings such as "12") or names (German '
        f"or English) of {catalogue_path()}. What you leave out is removed."
    )


def _names(entries):
    return [str(entry.name) for entry in entries]


def warnings_frontmatter(entries):
    """The frontmatter value: the names in order."""
    return _names(entries)


def warnings_section(entries, note=""):
    """The body section listing ``entries`` (catalogue ids, own topics marked)."""
    lines = []
    for entry in entries:
        if entry.warning_id:
            lines.append(f"* {entry.name} (id {entry.warning_id})")
        else:
            lines.append(f"* {entry.name} (own topic)")
    text = "## Content warnings\n\n"
    if note:
        text += f"{note}\n\n"
    return text + ("\n".join(lines) or "None.")


def limits_parts(campaign, user):
    """``(section, frontmatter)`` of the combined lines and veils for a
    participant of ``campaign``; ``(None, {})`` for everybody else."""
    if not limits.may_mark(campaign, user):
        return None, {}
    combined = limits.combined_limits(campaign, user)
    lines = [str(entry.name) for entry in combined if entry.is_line]
    veils = [str(entry.name) for entry in combined if not entry.is_line]
    section = (
        "## Lines and veils\n\n"
        f"{LIMITS_NOTE} The list combines everyone's choices; it never says "
        "who chose what.\n\n"
        "Lines (never in the game):\n\n"
        + ("\n".join(f"* {name}" for name in lines) or "* None")
        + "\n\nVeils (only off-screen):\n\n"
        + ("\n".join(f"* {name}" for name in veils) or "* None")
    )
    return section, {"lines": lines, "veils": veils}


def _catalogue_id(value):
    """The catalogue id ``value`` stands for: an integer or a string of
    digits ("12"); None for anything else, which is a name."""
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    if isinstance(value, str) and re.fullmatch(r"\s*[0-9]{1,18}\s*", value):
        return int(value)
    return None


def _catalogue_choice(value):
    """The catalogue topic with id ``value`` (``_catalogue_id``) or a name in
    any language, or None."""
    pk = _catalogue_id(value)
    if pk is not None:
        return ContentWarning.objects.filter(pk=pk).first()
    if isinstance(value, str) and value.strip():
        name = " ".join(value.split())
        return ContentWarning.objects.filter(catalogue_name_q([name])).first()
    return None


def _check_list(values):
    if not isinstance(values, list):
        raise ValidationError(f"{FIELD}: expected a list of ids or names")


def campaign_targets(campaign, values):
    """The topics ``values`` name for ``campaign``: catalogue topics by id or
    name, otherwise own topics by name (added to the campaign if new)."""
    _check_list(values)
    targets = []
    for value in values:
        if _catalogue_id(value) is not None:
            warning = _catalogue_choice(value)
            if warning is None:
                raise ValidationError(
                    f"{FIELD}: no topic with id {value} in {catalogue_path()}"
                )
            targets.append(warning)
        elif isinstance(value, str):
            try:
                targets.append(lists.get_or_add_topic(campaign, value))
            except ValidationError as error:
                raise ValidationError(
                    f"{FIELD}: {' '.join(error.messages)} ({value!r})"
                ) from error
        else:
            raise ValidationError(f"{FIELD}: expected ids or names, got {value!r}")
    return targets


def plot_warnings(values):
    """The catalogue topics ``values`` name, by id or name in any language."""
    _check_list(values)
    warnings = []
    for value in values:
        warning = _catalogue_choice(value)
        if warning is None:
            raise ValidationError(
                f"{FIELD}: no topic {value!r} in {catalogue_path()}; master plots "
                "take catalogue topics only"
            )
        warnings.append(warning)
    return warnings


class CatalogueDoc(Doc):
    """``/content-warnings.md``: the catalogue by category, with ids."""

    def read(self):
        sections = []
        current, lines = None, []
        for warning in ContentWarning.objects.select_related("category"):
            if warning.category_id != current:
                if lines:
                    sections.append("\n".join(lines))
                current = warning.category_id
                lines = [f"## {warning.category.name}\n"]
            names = " / ".join(
                str(name) for name in (warning.name_de, warning.name_en) if name
            )
            line = f"* {warning.pk}: {names}"
            if warning.is_common:
                line += " (common)"
            if warning.description:
                line += f" - {' '.join(str(warning.description).split())}"
            lines.append(line)
        if lines:
            sections.append("\n".join(lines))
        intro = (
            "Topics a campaign or master plot may contain, by category: id, "
            "then the German and the English name. Write them by id or by "
            "either name. Common topics are the ones most groups talk about."
        )
        return document(
            "content-warnings",
            "Content warnings",
            "\n\n".join([intro, *sections]),
            description="The catalogue of content warnings for campaigns and "
            "master plots.",
            editable=False,
            fields={},
        )


patterns = [
    path("content-warnings.md", CatalogueDoc, name="content-warnings"),
]
