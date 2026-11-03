"""The kickoff wizard of an empty user world: premise, places, factions, people.

A user's world without a description and without pages shows the wizard to its
authors (``World.needs_kickoff``); ``kick_off_world`` turns the answers into the
world's description and a first set of wiki pages: one page per section with a
subpage per entry.
"""

from dataclasses import dataclass

from django import forms
from django.db import transaction
from django.utils import translation
from django.utils.translation import gettext_lazy as _

from apps.portal.widgets import BootstrapTextarea
from apps.worlds.models import WikiPage

ROWS = 3


@dataclass(frozen=True)
class Section:
    key: str
    step: int
    label: str
    help: str
    page_text: str
    empty_entry: str


SECTIONS = (
    Section(
        key="place",
        step=2,
        label=_("Places"),
        help=_("Up to three places that matter: a city, a region, a ruin."),
        page_text=_("The places of the world."),
        empty_entry=_("What makes this place special? Who lives here?"),
    ),
    Section(
        key="faction",
        step=3,
        label=_("Factions"),
        help=_(
            "Up to three powers that pursue their own goals: guilds, cults, houses."
        ),
        page_text=_("The factions of the world and what they want."),
        empty_entry=_("What does this faction want, and what will it do to get it?"),
    ),
    Section(
        key="person",
        step=4,
        label=_("People"),
        help=_("Up to three people everyone in the world has heard of."),
        page_text=_("Important people of the world."),
        empty_entry=_("Who is this person, and why do people talk about them?"),
    ),
)

STEPS = ((1, _("Premise")),) + tuple(
    (section.step, section.label) for section in SECTIONS
)


class WorldKickoffForm(forms.Form):
    name = forms.CharField(label=_("Name"), max_length=80)
    description = forms.CharField(
        label=_("What is your world about?"),
        help_text=_("Its premise, mood and what makes it different. Markdown."),
        widget=BootstrapTextarea({"rows": 5}),
        required=False,
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for section in SECTIONS:
            for index in range(ROWS):
                self.fields[f"{section.key}_{index}_name"] = forms.CharField(
                    label=_("Name"), max_length=120, required=False
                )
                self.fields[f"{section.key}_{index}_text"] = forms.CharField(
                    label=_("In one sentence"), max_length=500, required=False
                )

    def sections(self):
        """Each section with the bound fields of its rows, for the template."""
        return [
            (
                section,
                [
                    (
                        self[f"{section.key}_{index}_name"],
                        self[f"{section.key}_{index}_text"],
                    )
                    for index in range(ROWS)
                ],
            )
            for section in SECTIONS
        ]

    def entries(self, section):
        """(name, text) of every filled-in row of ``section``."""
        rows = []
        for index in range(ROWS):
            name = self.cleaned_data.get(f"{section.key}_{index}_name", "").strip()
            if name:
                text = self.cleaned_data.get(f"{section.key}_{index}_text", "")
                rows.append((name, text.strip()))
        return rows

    def first_error_step(self):
        if "name" in self.errors or "description" in self.errors:
            return 1
        for section in SECTIONS:
            if any(name.startswith(section.key + "_") for name in self.errors):
                return section.step
        return 1

    def clean(self):
        cleaned = super().clean()
        for section in SECTIONS:
            for index in range(ROWS):
                prefix = f"{section.key}_{index}_"
                if cleaned.get(prefix + "text") and not cleaned.get(prefix + "name"):
                    self.add_error(
                        prefix + "name", _("Give it a name, or clear its row.")
                    )
        filled = (cleaned.get("description") or "").strip() or any(
            (cleaned.get(f"{section.key}_{index}_name") or "").strip()
            for section in SECTIONS
            for index in range(ROWS)
        )
        if not self.errors and not filled:
            raise forms.ValidationError(
                _("Describe your world, or add at least one place, faction or person.")
            )
        return cleaned


def _in_both_languages(text):
    """``{"de": ..., "en": ...}`` of a lazy translation."""
    result = {}
    for lang in ("de", "en"):
        with translation.override(lang):
            result[lang] = str(text)
    return result


def _set_text(obj, field, text, language):
    """``text`` in ``language``, and in German while that is empty (as the
    world settings do), since own worlds have no language of their own."""
    setattr(obj, f"{field}_{language}", text)
    if language != "de" and not getattr(obj, f"{field}_de"):
        setattr(obj, f"{field}_de", text)


def kick_off_world(world, form, user, language):
    """Write the wizard's answers into ``world``; returns the created pages."""
    pages = []
    with transaction.atomic():
        name = form.cleaned_data["name"]
        for lang in ("de", "en"):
            setattr(world, f"name_{lang}", name)
            setattr(world, f"brand_name_{lang}", name[:80])
        description = form.cleaned_data["description"].strip()
        if description:
            _set_text(world, "description_1", description, language)
        world.save()

        for ordering, section in enumerate(SECTIONS, start=1):
            entries = form.entries(section)
            if not entries:
                continue
            names = _in_both_languages(section.label)
            texts = _in_both_languages(section.page_text)
            parent = WikiPage.objects.create(
                world=world,
                created_by=user,
                name_de=names["de"],
                name_en=names["en"],
                text_de=texts["de"],
                text_en=texts["en"],
                ordering=ordering * 10,
            )
            pages.append(parent)
            empty = _in_both_languages(section.empty_entry)
            for index, (entry_name, entry_text) in enumerate(entries, start=1):
                page = WikiPage(
                    world=world,
                    parent=parent,
                    created_by=user,
                    name_de=entry_name,
                    name_en=entry_name,
                    ordering=index * 10,
                )
                if entry_text:
                    _set_text(page, "text", entry_text, language)
                else:
                    page.text_de = f"_{empty['de']}_"
                    page.text_en = f"_{empty['en']}_"
                page.save()
                pages.append(page)
    return pages
