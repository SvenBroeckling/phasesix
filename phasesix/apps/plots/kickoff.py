"""The kickoff wizard of an own plot: premise, starting location, NPCs, structure.

A campaign plot without chapters shows the wizard instead of an empty spine;
``kick_off_plot`` turns its answers into chapters with guiding GM notes.
"""

from dataclasses import dataclass

from django import forms
from django.db import models, transaction
from django.utils.translation import gettext_lazy as _

from apps.plots.models import (
    HOLDING_ELEMENT_NAME,
    STUB_PLOT_MARKER,
    Location,
    Plot,
    PlotElement,
)
from apps.plots.npcs import NPC_ROLE_SUGGESTIONS, create_quick_npc
from apps.portal.widgets import BootstrapTextarea

KICKOFF_NPC_ROWS = 3


@dataclass(frozen=True)
class Part:
    name: str
    gm_notes: str


@dataclass(frozen=True)
class Structure:
    label: str
    description: str
    icon: str
    chapters: tuple
    # The starting location also becomes the first part of chapter I.
    location_as_part: bool = False


STRUCTURES = {
    "three_acts": Structure(
        label=_("Three acts"),
        description=_("Setup, confrontation and finale: the classic arc."),
        icon="fas fa-theater-masks",
        chapters=(
            Part(
                _("Setup"),
                _(
                    "Bring the characters together and show the normal world. End with the "
                    "event that pulls them into the story."
                ),
            ),
            Part(
                _("Confrontation"),
                _(
                    "Raise the stakes: obstacles, allies and enemies, a setback. The "
                    "characters learn what they are really up against."
                ),
            ),
            Part(
                _("Finale"),
                _(
                    "The decisive conflict and its consequences. Leave room for the players' "
                    "choices and an epilogue."
                ),
            ),
        ),
    ),
    "five_rooms": Structure(
        label=_("Five-room dungeon"),
        description=_("A compact adventure in five scenes, not only for dungeons."),
        icon="fas fa-dungeon",
        chapters=(
            Part(
                _("Entrance"),
                _("A guardian or obstacle that explains why nobody got here before."),
            ),
            Part(
                _("Puzzle"),
                _(
                    "A riddle, a social challenge or a trap that needs wits rather than "
                    "weapons."
                ),
            ),
            Part(
                _("Setback"),
                _("A twist, a betrayal or a trick that raises the tension."),
            ),
            Part(
                _("Climax"),
                _("The big fight or the decisive confrontation."),
            ),
            Part(
                _("Reward"),
                _("Treasure, revelation or a hook that leads to the next adventure."),
            ),
        ),
    ),
    "sandbox": Structure(
        label=_("Open sandbox"),
        description=_("A starting situation; the players decide where to go."),
        icon="fas fa-map",
        chapters=(
            Part(
                _("Starting situation"),
                _(
                    "Describe the situation, the factions and what happens if the "
                    "characters do nothing. Add places as parts below as they come up."
                ),
            ),
        ),
        location_as_part=True,
    ),
    "single": Structure(
        label=_("Single chapter"),
        description=_("One chapter to start with; add more whenever you need them."),
        icon="fas fa-bookmark",
        chapters=(
            Part(
                _("Chapter one"),
                _("Write down what happens first. Add chapters and parts as you go."),
            ),
        ),
    ),
}
DEFAULT_STRUCTURE = "single"


STEPS = (
    (1, _("Hook")),
    (2, _("Starting location")),
    (3, _("Key NPCs")),
    (4, _("Structure")),
)


def create_own_plot(campaign, user, language):
    """The campaign's own plot, in its epoch and extensions and without chapters.

    Its page then shows the kickoff wizard.
    """
    plot = Plot.objects.create(
        name=campaign.name,
        language=language,
        player_abstract=campaign.abstract or "",
        gm_description="",
        epoch_extension=campaign.epoch_extension,
        world_extension=campaign.world_extension,
        created_by=user,
        campaign=campaign,
    )
    plot.extensions.set(campaign.extensions.all())
    return plot


def needs_kickoff(plot):
    """Whether the plot has no chapters yet (the holding element does not count)."""
    return (
        not plot.plotelement_set.filter(parent=None)
        .exclude(name=HOLDING_ELEMENT_NAME)
        .exists()
    )


class PlotKickoffForm(forms.Form):
    """All wizard steps in one form; every field may stay empty."""

    name = forms.CharField(label=_("Plot name"), max_length=128, required=False)
    player_abstract = forms.CharField(
        label=_("Premise for everyone"),
        help_text=_("What the players know when the campaign starts."),
        widget=BootstrapTextarea({"rows": 3}),
        required=False,
    )
    gm_description = forms.CharField(
        label=_("The secret truth"),
        help_text=_("What is really going on. Only you see this."),
        widget=BootstrapTextarea({"rows": 3}),
        required=False,
    )
    location_name = forms.CharField(
        label=_("Starting location"), max_length=128, required=False
    )
    location_description = forms.CharField(
        label=_("What the characters find there"),
        widget=BootstrapTextarea({"rows": 3}),
        required=False,
    )
    structure = forms.ChoiceField(
        label=_("Structure"),
        choices=[(key, structure.label) for key, structure in STRUCTURES.items()],
        initial=DEFAULT_STRUCTURE,
        widget=forms.RadioSelect,
        required=False,
    )

    # Which step each field is asked in, so an error opens the right step.
    STEPS = {
        1: ("name", "player_abstract", "gm_description"),
        2: ("location_name", "location_description"),
        3: tuple(
            f"npc_{index}_{field}"
            for index in range(KICKOFF_NPC_ROWS)
            for field in ("name", "role", "note")
        ),
        4: ("structure",),
    }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for index in range(KICKOFF_NPC_ROWS):
            self.fields[f"npc_{index}_name"] = forms.CharField(
                label=_("Name"), max_length=80, required=False
            )
            self.fields[f"npc_{index}_role"] = forms.CharField(
                label=_("Role"),
                max_length=60,
                required=False,
                widget=forms.TextInput(attrs={"list": "plot-kickoff-roles"}),
            )
            self.fields[f"npc_{index}_note"] = forms.CharField(
                label=_("Note"), max_length=500, required=False
            )

    def npc_rows(self):
        """The bound fields of each NPC row, for the template."""
        return [
            [self[f"npc_{index}_{field}"] for field in ("name", "role", "note")]
            for index in range(KICKOFF_NPC_ROWS)
        ]

    def first_error_step(self):
        for step, names in self.STEPS.items():
            if any(name in self.errors for name in names):
                return step
        return 1

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("location_description") and not cleaned.get("location_name"):
            self.add_error(
                "location_name", _("Give the location a name, or clear its text.")
            )
        for index in range(KICKOFF_NPC_ROWS):
            prefix = f"npc_{index}_"
            has_details = cleaned.get(prefix + "role") or cleaned.get(prefix + "note")
            if has_details and not cleaned.get(prefix + "name"):
                self.add_error(
                    prefix + "name", _("Give the NPC a name, or clear its row.")
                )
        if not cleaned.get("structure"):
            cleaned["structure"] = DEFAULT_STRUCTURE
        return cleaned

    def npcs(self):
        """(name, role, note) of every filled-in NPC row."""
        rows = []
        for index in range(KICKOFF_NPC_ROWS):
            prefix = f"npc_{index}_"
            if self.cleaned_data.get(prefix + "name"):
                rows.append(
                    tuple(
                        self.cleaned_data.get(prefix + field, "")
                        for field in ("name", "role", "note")
                    )
                )
        return rows


def kickoff_context(plot, form=None):
    """Context of the wizard form, fresh (prefilled from the plot) or with errors."""
    if form is None:
        gm_description = plot.gm_description
        if gm_description == STUB_PLOT_MARKER:
            gm_description = ""
        form = PlotKickoffForm(
            initial={
                "name": plot.name,
                "player_abstract": plot.player_abstract,
                "gm_description": gm_description,
                "structure": DEFAULT_STRUCTURE,
            }
        )
    return {
        "plot": plot,
        "form": form,
        "step": form.first_error_step() if form.is_bound else 1,
        "steps": STEPS,
        "last_step": len(STEPS),
        "structures": list(STRUCTURES.items()),
        "role_suggestions": NPC_ROLE_SUGGESTIONS,
    }


@transaction.atomic
def kick_off_plot(plot, user, form):
    """Create the plot's chapters, starting location and NPCs from the wizard.

    Empty texts keep what the plot has. The location and the NPCs are linked
    to chapter I, hidden from players like every new link. Returns the new
    chapters.
    """
    data = form.cleaned_data
    changed = [
        field
        for field in ("name", "player_abstract", "gm_description")
        if data.get(field)
    ]
    for field in changed:
        setattr(plot, field, data[field])
    if changed:
        plot.save(update_fields=changed)

    structure = STRUCTURES[data["structure"]]
    # New chapters come first; the holding element (if any) moves behind them.
    plot.plotelement_set.filter(parent=None).update(
        ordering=models.F("ordering") + len(structure.chapters)
    )
    chapters = [
        PlotElement.objects.create(
            plot=plot, name=str(part.name), gm_notes=str(part.gm_notes), ordering=index
        )
        for index, part in enumerate(structure.chapters)
    ]
    first = chapters[0]

    if data.get("location_name"):
        location = Location.objects.create(
            name=data["location_name"],
            description=data.get("location_description", ""),
        )
        first.locations.add(location)
        if structure.location_as_part:
            part = PlotElement.objects.create(
                plot=plot,
                parent=first,
                name=location.name,
                gm_notes=location.description,
            )
            part.locations.add(location)

    for name, role, note in form.npcs():
        create_quick_npc(plot, user, name, role=role, note=note, element=first)
    return chapters
