"""The game master's getting-started checklist on the campaign's plot page.

Every step is read from data the campaign already has, so it ticks itself
off: a player character, a chapter of the plot, an NPC, a location or
handout on the plot (in a scene or not), a first wiki page of the campaign's own world
(only for a world without rules of its own) and a table. The template
(``campaigns/plot/_getting_started.html``) knows each step's action.
"""

from dataclasses import dataclass

from django.utils.functional import cached_property
from django.utils.translation import gettext_lazy as _

from apps.plots.kickoff import needs_kickoff
from apps.plots.models import Plot, PlotElementNpc
from apps.plots.visibility import register_add_target
from apps.table_phasesix import bridge


@dataclass(frozen=True)
class Step:
    key: str
    label: str
    done: bool


class GettingStarted:
    def __init__(self, campaign, plot=None):
        self.campaign = campaign
        self.plot = plot or Plot.objects.filter(campaign=campaign).first()
        self.steps = self._steps()

    def _has_npc(self):
        """An NPC of the plot's own, or any character a part of it links."""
        if self.plot is None:
            return False
        return (
            self.plot.plot_npc_set.filter(
                campaign__isnull=True, is_pregen=False
            ).exists()
            or PlotElementNpc.objects.filter(plotelement__plot=self.plot).exists()
        )

    def _has_material(self):
        if self.plot is None:
            return False
        return self.plot.locations.exists() or self.plot.handouts.exists()

    def _steps(self):
        has_chapter = self.plot is not None and not self.needs_kickoff
        return [
            Step(
                "invite",
                _("Invite players"),
                self.campaign.character_set.exists(),
            ),
            Step("chapter", _("Create the first chapter"), has_chapter),
            Step("npc", _("Add an NPC"), self._has_npc()),
            Step("material", _("Add a location or handout"), self._has_material()),
            *self._world_steps(),
            # Opening the table for the first time creates it.
            Step(
                "table", _("Open the table"), bridge.tables_of(self.campaign).exists()
            ),
        ]

    def _world_steps(self):
        """The first wiki page of an own world the game master started empty."""
        world = self.campaign.world
        if world is None or world.is_core or world.extension_id is not None:
            return []
        if world.created_by_id != self.campaign.created_by_id:
            return []
        return [
            Step(
                "world",
                _("Write the first page of your world"),
                world.wikipage_set.exists(),
            )
        ]

    @cached_property
    def needs_kickoff(self):
        """Whether the plot page shows the kickoff wizard: the plot has no
        chapter yet. The checklist then points to the wizard instead of
        creating a chapter past it."""
        return self.plot is not None and needs_kickoff(self.plot)

    @cached_property
    def add_target(self):
        """The element the checklist's add buttons link to, like the register's."""
        return register_add_target(self.plot) if self.plot else None

    @property
    def done_count(self):
        return sum(step.done for step in self.steps)

    @property
    def is_shown(self):
        """Until every step is done or the game master hides the checklist."""
        return not self.campaign.getting_started_hidden and self.done_count < len(
            self.steps
        )
