"""Between PhaseSix's records and Taflor's tables, through the links of ``apps.table_links``.

A campaign or a plot that owns tables is linked to one Taflor ``Game`` (``GameLink``); a table
object that stands for a character, foe, pet, vehicle, handout or location has an
``ObjectLink``. The token sources also sit in ``TableObject.source`` as
``{"provider": "phasesix", "kind": ..., "id": str(pk)}``.

Everything outside the table that asks "which tables does this campaign have" or "which tokens
stand for this character" asks here, not the Taflor models directly.
"""

from dataclasses import dataclass

from django.apps import apps
from taflor_server import api
from taflor_server.api import SourceRef

from apps.table_links.models import GameLink, ObjectLink

#: The token source provider's id, and the host id (``meta.phasesix``).
PROVIDER_ID = "phasesix"
#: The source kinds, by the ``ObjectLink`` field that holds the record.
SOURCE_KINDS = {
    "character": "character",
    "foe": "foe",
    "character_foe": "pet",
    "character_vehicle": "vehicle",
}


def table_model():
    """Taflor's ``table.Table``, by its label (Taflor API "What a host may read"): for
    queries across the links; PhaseSix never imports ``taflor_server.models``."""
    return apps.get_model("table", "Table")


def object_model():
    """Taflor's ``table.TableObject``, by its label (see ``table_model``)."""
    return apps.get_model("table", "TableObject")


@dataclass(frozen=True)
class Scope:
    """What a table's game belongs to: a campaign or a plot (exactly one)."""

    campaign: object = None
    plot: object = None

    @property
    def exists(self):
        return self.campaign is not None or self.plot is not None

    @property
    def record(self):
        """The campaign, else the plot, whose characters, foes and world the table draws from."""
        return self.campaign if self.campaign is not None else self.plot

    @property
    def is_master(self):
        """Whether the game is a master plot's: a template no campaign plays on."""
        plot = self.plot
        return (
            plot is not None
            and plot.campaign_id is None
            and plot.cloned_from_id is None
        )


def scope_of(table):
    """The ``Scope`` of ``table`` (an empty one for a game without a link)."""
    link = (
        GameLink.objects.select_related("campaign", "plot")
        .filter(game_id=table.game_id)
        .first()
    )
    if link is None:
        return Scope()
    return Scope(campaign=link.campaign, plot=link.plot)


def _scope_filter(record, prefix="game__phasesix_scope__"):
    from apps.campaigns.models import Campaign

    field = "campaign" if isinstance(record, Campaign) else "plot"
    return {f"{prefix}{field}": record}


def game_of(record):
    """The ``Game`` of a campaign or plot, or None if it has no tables yet."""
    link = (
        GameLink.objects.select_related("game")
        .filter(**_scope_filter(record, ""))
        .first()
    )
    return None if link is None else link.game


def game_for(record):
    """The ``Game`` of a campaign or plot, created with its link if it has none."""
    game = game_of(record)
    if game is not None:
        return game
    from apps.campaigns.models import Campaign

    prefix = "campaign" if isinstance(record, Campaign) else "plot"
    # Who may watch is the host's role_for (public campaigns), not Game.public_view.
    # TODO(SW-host): the length of ``Game.name`` is not documented; ask Taflor.
    name_length = apps.get_model("table", "Game")._meta.get_field("name").max_length
    game = api.create_game(
        f"{prefix}-{record.pk}", str(record)[:name_length], system=PROVIDER_ID
    )
    GameLink.objects.create(game=game, **{prefix: record})
    return game


def tables_of(record):
    """The tables of a campaign or plot, as a queryset."""
    return api.tables(
        GameLink.objects.filter(**_scope_filter(record, "")).values("game")
    )


def newest_table(record):
    """The most recently modified table of a campaign or plot, or None."""
    # TODO(SW-host): ``Table.modified_at`` is no stable read field (api.md); ask Taflor.
    return tables_of(record).order_by("-modified_at", "-pk").first()


def source_ref(kind, pk):
    """The ``SourceRef`` of a PhaseSix record: ``kind`` one of ``SOURCE_KINDS``' values."""
    return SourceRef(PROVIDER_ID, kind, str(pk))


def objects_linked_to(**target):
    """The table objects linked to a record, e.g. ``objects_linked_to(character=c)``."""
    return object_model().objects.filter(
        pk__in=ObjectLink.objects.filter(**target).values("table_object")
    )


def relink(objects, field, pairs):
    """Point the links of ``objects`` (table objects) in ``field`` (an ``ObjectLink`` field,
    e.g. ``"foe"``) from the old pks of ``pairs`` to the new ones; a token source's
    ``TableObject.source`` follows its link (OQ-3). Returns the number of links changed."""
    if not pairs:
        return 0
    links = list(
        ObjectLink.objects.filter(
            table_object__in=objects, **{f"{field}_id__in": list(pairs)}
        ).select_related("table_object")
    )
    kind = SOURCE_KINDS.get(field)
    # TODO(SW-tokens): writes ``TableObject.source``, no stable field; ask Taflor for an
    # operation that relinks a token (G2/G3).
    for link in links:
        new = pairs[getattr(link, f"{field}_id")]
        setattr(link, f"{field}_id", new)
        link.save(update_fields=[field])
        if kind is not None:
            obj = link.table_object
            obj.source = source_ref(kind, new).as_dict()
            obj.save(update_fields=["source"])
    return len(links)


def resync_sources(field, pk):
    """Write ``TableObject.source`` again for the objects whose link's ``field`` (an
    ``ObjectLink`` field) is ``pk``, after the link was repointed without ``relink`` (a
    generic merge, ``phasesix.merge``)."""
    kind = SOURCE_KINDS.get(field)
    if kind is None:
        return 0
    # TODO(SW-tokens): ``source`` is no stable field; ask Taflor for an operation that
    # relinks a token (G2/G3), as for ``relink``.
    return (
        object_model()
        .objects.filter(
            pk__in=ObjectLink.objects.filter(**{f"{field}_id": pk}).values(
                "table_object"
            )
        )
        .update(source=source_ref(kind, pk).as_dict())
    )
