"""PhaseSix's links to the table's records (the Taflor switch, SPEC §14.3, §12.2).

Taflor's models have no foreign keys into a host's content. PhaseSix keeps them
here: which campaign or plot a ``Game`` belongs to, what a table object stands
for, and which extensions a prop belongs to. The targets are the table models
by their Django label (``table.Game``, ``table.TableObject``, ``table.TableProp``),
so this app never imports the table app's code. Pass 1 of the switch fills it
(``table`` 0036_pass1_backfill). The design: .claude-herdr/design-SW1-links.md.
"""

from django.db import models
from django.db.models import Q
from django.utils.translation import gettext_lazy as _

#: ``TableObject.source["provider"]`` of every PhaseSix token source.
PROVIDER = "phasesix"

#: ``ObjectLink`` field -> ``source["kind"]``. Handouts and locations are plot
#: items, no token sources: they have no ``source``.
SOURCE_KINDS = {
    "character": "character",
    "foe": "foe",
    "character_foe": "pet",
    "character_vehicle": "vehicle",
}
PLOT_ITEM_FIELDS = ("handout", "location")
TARGET_FIELDS = (*SOURCE_KINDS, *PLOT_ITEM_FIELDS)


def source_ref(kind, pk):
    """The ``source`` of a token that stands for the record ``pk`` of ``kind``."""
    return {"provider": PROVIDER, "kind": kind, "id": str(pk)}


def exactly_one(fields):
    """A condition: exactly one of ``fields`` is set."""
    return Q.create(
        [
            Q(**{f"{field}__isnull": field != chosen for field in fields})
            for chosen in fields
        ],
        connector=Q.OR,
    )


class GameLink(models.Model):
    """The campaign or plot a table ``Game`` belongs to: one game per
    campaign with tables, per master plot with tables, and per other plot
    with tables (OQ-2)."""

    game = models.OneToOneField(
        "table.Game",
        on_delete=models.CASCADE,
        related_name="phasesix_scope",
        verbose_name=_("game"),
    )
    campaign = models.OneToOneField(
        "campaigns.Campaign",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="table_game_link",
        verbose_name=_("campaign"),
    )
    plot = models.OneToOneField(
        "plots.Plot",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="table_game_link",
        verbose_name=_("plot"),
    )

    class Meta:
        verbose_name = _("game link")
        verbose_name_plural = _("game links")
        constraints = [
            models.CheckConstraint(
                condition=exactly_one(("campaign", "plot")),
                name="table_links_gamelink_one_scope",
            )
        ]

    def __str__(self):
        return f"{self.game_id}: {self.scope}"

    @property
    def scope(self):
        return self.campaign if self.campaign_id else self.plot


class ObjectLink(models.Model):
    """What a table object stands for: a token's source (a character, a foe,
    a pet, a vehicle; also in ``TableObject.source``) or the plot item an image
    was kept as (a handout, a location). Exactly one. Deleting the target
    deletes the link; the token stays."""

    table_object = models.OneToOneField(
        "table.TableObject",
        on_delete=models.CASCADE,
        related_name="phasesix_link",
        verbose_name=_("table object"),
    )
    character = models.ForeignKey(
        "characters.Character",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="table_object_links",
        verbose_name=_("character"),
    )
    foe = models.ForeignKey(
        "rules.Foe",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="table_object_links",
        verbose_name=_("foe"),
    )
    character_foe = models.ForeignKey(
        "characters.CharacterFoe",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="table_object_links",
        verbose_name=_("pet"),
    )
    character_vehicle = models.ForeignKey(
        "characters.CharacterVehicle",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="table_object_links",
        verbose_name=_("vehicle"),
    )
    handout = models.ForeignKey(
        "plots.Handout",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="table_object_links",
        verbose_name=_("handout"),
    )
    location = models.ForeignKey(
        "plots.Location",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="table_object_links",
        verbose_name=_("location"),
    )

    class Meta:
        verbose_name = _("object link")
        verbose_name_plural = _("object links")
        constraints = [
            models.CheckConstraint(
                condition=exactly_one(TARGET_FIELDS),
                name="table_links_objectlink_one_target",
            )
        ]

    def __str__(self):
        return f"{self.table_object_id}: {self.target}"

    @property
    def target_field(self):
        return next(f for f in TARGET_FIELDS if getattr(self, f"{f}_id") is not None)

    @property
    def target(self):
        return getattr(self, self.target_field)

    def source(self):
        """The ``source`` this link gives its object, or None for a plot item."""
        kind = SOURCE_KINDS.get(self.target_field)
        if kind is None:
            return None
        return source_ref(kind, getattr(self, f"{self.target_field}_id"))


class PropExtension(models.Model):
    """A prop of the table's library belongs to an extension (world, epoch,
    genre). The rows were ``TableProp.extensions``; the model took over their
    table unchanged (pass 1, P1-g)."""

    prop = models.ForeignKey(
        "table.TableProp",
        on_delete=models.CASCADE,
        db_column="tableprop_id",
        related_name="phasesix_extensions",
        verbose_name=_("prop"),
    )
    extension = models.ForeignKey(
        "rules.Extension",
        on_delete=models.CASCADE,
        db_column="extension_id",
        related_name="+",
        verbose_name=_("extension"),
    )

    class Meta:
        db_table = "table_tableprop_extensions"
        unique_together = [("prop", "extension")]
        verbose_name = _("prop extension")
        verbose_name_plural = _("prop extensions")

    def __str__(self):
        return f"{self.prop_id}: {self.extension_id}"
