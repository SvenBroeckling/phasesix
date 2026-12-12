"""Between PhaseSix's records and Taflor's tables (design: .claude-herdr/design-SW3-bridge.md).

- A campaign or a plot that owns tables has one Taflor ``Game`` (``table_links.GameLink``).
- A token that stands for a character, foe, pet or vehicle carries the reference in
  ``TableObject.source`` (``{"provider": "phasesix", "kind": ..., "id": str(pk)}``), and that
  is its only link: the core creates tokens (picker, library, paste, clone) without telling
  the host, so PhaseSix keeps no rows of its own for them.
- An image kept as a handout or location has an ``ObjectLink`` row.

Everything outside the table that asks "which tables does this campaign have" or "which
tokens stand for this character" asks here, not the Taflor models directly. PhaseSix reads
Taflor's models by their label (``table_model``, ``object_model``) and changes tables only
through ``taflor_server.api``.
"""

import time
from dataclasses import dataclass
from functools import reduce
from operator import or_

from django.apps import apps
from django.db import transaction
from taflor_server import api
from taflor_server.api import SourceRef

from apps.table_links.models import (
    PLOT_ITEM_FIELDS,
    PROVIDER,
    GameLink,
    ObjectLink,
)

#: The token source provider's id, and the host id (``meta.phasesix``).
PROVIDER_ID = PROVIDER
#: The records each reference kind names, by model label.
REF_MODELS = {
    "character": "characters.Character",
    "foe": "rules.Foe",
    "pet": "characters.CharacterFoe",
    "vehicle": "characters.CharacterVehicle",
}
#: The reference kind behind a record's field name, for callers that name the records
#: by a field (``repoint("character_foe", ...)``; the retired ``ObjectLink`` fields).
SOURCE_KINDS = {
    "character": "character",
    "foe": "foe",
    "character_foe": "pet",
    "character_vehicle": "vehicle",
}
#: ``ObjectLink`` field of the plot items, by model label.
PLOT_ITEM_MODELS = {"plots.Handout": "handout", "plots.Location": "location"}


def table_model():
    """Taflor's ``table.Table``, by its label (Taflor API "What a host may read"): for
    queries across the links; PhaseSix never imports ``taflor_server.models``."""
    return apps.get_model("table", "Table")


def object_model():
    """Taflor's ``table.TableObject``, by its label (see ``table_model``)."""
    return apps.get_model("table", "TableObject")


# -- scopes and games --------------------------------------------------------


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

    @property
    def is_campaign_plot(self):
        """A plot's game that is no master's: a campaign's plot copy or an orphan
        clone. Nobody plays at its tables (role ``denied``)."""
        return self.plot is not None and not self.is_master

    @property
    def world_extension(self):
        """The campaign's or the plot's world (an ``Extension``), or None."""
        record = self.record
        return None if record is None else record.world_extension

    def plots(self):
        """The campaign's plots, or the plot itself, as a queryset."""
        from apps.plots.models import Plot

        if self.campaign is not None:
            return Plot.objects.filter(campaign=self.campaign)
        if self.plot is not None:
            return Plot.objects.filter(pk=self.plot.pk)
        return Plot.objects.none()


#: How long a table instance keeps what the host read for it (``table_memo``: its scope,
#: foes, plot items). The core keeps a table instance for a request or a websocket
#: message (a connection's lives longer), and one of them asks the host many times: a
#: page load 8 times for the scope, a websocket state once per object.
MEMO_SECONDS = 1.0
#: The attribute of a table instance that holds ``(generation, made at, {name: dict})``.
MEMO_ATTRIBUTE = "_phasesix_memo"
#: Counts the saved and deleted records the memos hold of this process
#: (``table_records_changed``), so a change made here is seen at once, not after
#: ``MEMO_SECONDS``.
_generation = 0


def table_records_changed():
    """A campaign, plot, game link, foe or plot item link was saved or deleted: forget
    every table memo of this process (``signals.scope``). Other processes see the change
    after ``MEMO_SECONDS``."""
    global _generation
    _generation += 1


def table_memo(table, name):
    """A dict named ``name`` that the instance ``table`` keeps for ``MEMO_SECONDS`` at
    most, and until ``table_records_changed``: for what the host reads per table again
    and again within one request or message. Only for records whose changes reach the
    tables through other instances anyway (``api.object_changed`` and the syncs read the
    tables afresh)."""
    now = time.monotonic()
    memos = getattr(table, MEMO_ATTRIBUTE, None)
    if memos is None or memos[0] != _generation or now - memos[1] >= MEMO_SECONDS:
        memos = (_generation, now, {})
        setattr(table, MEMO_ATTRIBUTE, memos)
    return memos[2].setdefault(name, {})


def scope_of(table, fresh=False):
    """The ``Scope`` of ``table`` (an empty one for a game without a link).

    The table instance keeps it (``table_memo``). ``fresh`` reads it again in any case:
    roles (``role_for``, and so ``recheck_role``) always do, so a role change takes
    effect at the next check as before."""
    memo = table_memo(table, "scope")
    if fresh or "scope" not in memo:
        memo["scope"] = scope_of_game(table.game_id)
    return memo["scope"]


def scope_of_game(game_id):
    """The ``Scope`` of the game ``game_id`` (an empty one without a link), read fresh."""
    link = (
        GameLink.objects.select_related("campaign", "plot")
        .filter(game_id=game_id)
        .first()
    )
    if link is None:
        return Scope()
    return Scope(campaign=link.campaign, plot=link.plot)


def _scope_field(record):
    from apps.campaigns.models import Campaign

    return "campaign" if isinstance(record, Campaign) else "plot"


def game_of(record):
    """The ``Game`` of a campaign or plot, or None if it has no tables yet."""
    link = (
        GameLink.objects.select_related("game")
        .filter(**{_scope_field(record): record})
        .first()
    )
    return None if link is None else link.game


def archived_game(record):
    """The ``Game`` of a campaign or plot while its GM has archived it on the management
    screen (``Game.archived_at``, a stable field to read since Taflor 0.9), else None. Its
    tables don't open until the game is restored."""
    game = game_of(record)
    if game is None or game.archived_at is None:
        return None
    return game


def game_screen_url(game):
    """The game's management screen (``/table/manage/games/g/<key>/``), where its GM
    restores an archived game, or None where the screens aren't mounted."""
    from django.urls import NoReverseMatch
    from taflor_server.manage.games.links import screen_url

    try:
        return screen_url(game)
    except NoReverseMatch:
        return None


def game_values(record):
    """The ``Game`` fields that follow ``record``: its name, and whether anyone may watch
    (a public campaign; a plot copy follows its campaign, a master plot never)."""
    from apps.campaigns.models import Campaign

    campaign = record if isinstance(record, Campaign) else record.campaign
    public = campaign is not None and campaign.visibility == Campaign.Visibility.PUBLIC
    return {"name": str(record)[: api.GAME_NAME_MAX_LENGTH], "public_view": public}


def game_for(record):
    """The ``Game`` of a campaign or plot, created with its link if it has none."""
    game = game_of(record)
    if game is not None:
        return game
    field = _scope_field(record)
    values = game_values(record)
    with transaction.atomic():
        game = api.create_game(
            f"{field}-{record.pk}", values["name"], system=PROVIDER_ID
        )
        GameLink.objects.create(game=game, **{field: record})
        if values["public_view"]:
            api.update_game(game, public_view=True)
    return game


def update_game(record):
    """Bring the game of a campaign or plot (if it has one) in step with it: its name and
    ``public_view`` (``api.update_game``). Who may watch is ``PhaseSixHost.role_for``,
    which doesn't read ``public_view``; the core rereads it at every role check, so it
    stays in step. Returns the game, or None."""
    game = game_of(record)
    if game is None:
        return None
    # Both fields, unread: public_view isn't stable for reading (api.md), and
    # the signals call this only when the name or the visibility changed.
    api.update_game(game, **game_values(record))
    return game


def tables_of(record):
    """The tables of a campaign or plot, as a queryset ordered by name."""
    return api.tables(
        GameLink.objects.filter(**{_scope_field(record): record}).values("game")
    )


def newest_table(record):
    """The most recently saved table of a campaign or plot, or None (``modified_at`` is
    stable for reading since Taflor G15: the last ``save()``, not the last activity)."""
    return tables_of(record).order_by("-modified_at", "-pk").first()


def master_table_url(plot):
    """The page of the master plot's newest table on the curators desk
    (``host.master_table_url``), or None without one."""
    from apps.table_phasesix.host import master_table_url as desk_url

    table = newest_table(plot)
    if table is None:
        return None
    return desk_url(plot, table)


# -- token sources -----------------------------------------------------------


def source_ref(kind, pk):
    """The ``SourceRef`` of a PhaseSix record: ``kind`` one of ``REF_MODELS``."""
    return SourceRef(PROVIDER_ID, kind, str(pk))


def kind_of(record):
    """The reference kind of a character, foe, pet or vehicle; None for anything else."""
    label = record._meta.label
    return next((kind for kind, name in REF_MODELS.items() if name == label), None)


def ref_of(record):
    """The ``SourceRef`` of a character, foe, pet or vehicle; None for anything else."""
    kind = kind_of(record)
    return None if kind is None or record.pk is None else source_ref(kind, record.pk)


def record_of(ref):
    """The record a PhaseSix reference names (no scope check), or None for another
    provider, an unknown kind, a malformed id or a record that is gone."""
    if ref is None or ref.provider != PROVIDER_ID or ref.kind not in REF_MODELS:
        return None
    if not ref.id.isascii() or not ref.id.isdigit():
        return None
    model = apps.get_model(REF_MODELS[ref.kind])
    return model.objects.filter(pk=int(ref.id)).first()


def tokens_of_kind(kind, ids=None, tables=None):
    """The tokens that link a record of ``kind`` (``REF_MODELS``), of the records with a
    pk in ``ids`` and on ``tables`` (tables, pks or a queryset) only if given: a
    ``TableObject`` queryset (``api.objects_with_sources``). Without ``ids`` and
    ``tables`` it reads every token of the kind."""
    if ids is not None:
        ids = [str(pk) for pk in ids]
    return api.objects_with_sources(PROVIDER_ID, kind, ids, tables=tables)


def sourced_pks(kind, ids=None, tables=None):
    """The pks of the records of ``kind`` that tokens link, a set; ``ids`` and ``tables``
    as for ``tokens_of_kind``. A source whose id isn't a pk names no record and is left
    out."""
    pks = set()
    for token in tokens_of_kind(kind, ids, tables).iterator():
        ref = api.source_of(token)
        if ref is not None and ref.id.isascii() and ref.id.isdigit():
            pks.add(int(ref.id))
    return pks


# -- objects of a record -----------------------------------------------------


def objects_of(record, tables=None):
    """The table objects that stand for ``record``: the tokens of a character, foe, pet or
    vehicle (``TableObject.source``), the kept images of a handout or location
    (``ObjectLink``). On ``tables`` (tables, pks or a queryset) only if given. A
    ``TableObject`` queryset, empty for any other record."""
    TableObject = object_model()
    ref = ref_of(record)
    if ref is not None:
        objects = api.objects_with_source(ref)
    else:
        field = PLOT_ITEM_MODELS.get(record._meta.label)
        if field is None or record.pk is None:
            return TableObject.objects.none()
        objects = TableObject.objects.filter(
            pk__in=ObjectLink.objects.filter(**{field: record}).values("table_object")
        )
    if tables is not None:
        objects = objects.filter(table__in=tables)
    return objects


def objects_of_any(records, tables=None):
    """``objects_of`` for several records at once (one queryset)."""
    querysets = [objects_of(record, tables) for record in records]
    if not querysets:
        return object_model().objects.none()
    return reduce(or_, querysets)


def objects_linked_to(**target):
    """``objects_of`` by keyword, e.g. ``objects_linked_to(character=c)`` (SW2's callers)."""
    ((_field, record),) = target.items()
    return objects_of(record)


def link_plot_item(obj, item):
    """Record that the table object ``obj`` was kept as the handout or location ``item``.
    Returns the ``ObjectLink``."""
    field = PLOT_ITEM_MODELS[item._meta.label]
    return ObjectLink.objects.create(table_object=obj, **{field: item})


def plot_item_of(obj):
    """The handout or location ``obj`` was kept as, or None."""
    link = (
        ObjectLink.objects.filter(table_object_id=obj.pk)
        .select_related(*PLOT_ITEM_FIELDS)
        .first()
    )
    if link is None:
        return None
    return link.handout if link.handout_id is not None else link.location


def kept_plot_item(obj):
    """``plot_item_of(obj)`` from one query for all of its table's objects (kept in the
    ``table_memo`` of ``obj.table``, with the plots and campaigns ``plot_item_shape``
    reads): for shaping a whole table. Changes go through ``plot_item_of``."""
    memo = table_memo(obj.table, "plot_items")
    if "items" not in memo:
        memo["items"] = plot_items_on(
            obj.table,
            related=(f"{field}__plot__campaign" for field in PLOT_ITEM_FIELDS),
        )
    return memo["items"].get(obj.pk)


def plot_items_on(table, related=()):
    """``{object pk: handout or location}`` of the objects on ``table`` kept as plot
    items, in one query. ``related`` adds ``select_related`` paths, e.g.
    ``"handout__plot"``."""
    links = (
        ObjectLink.objects.filter(table_object__table=table)
        .exclude(handout=None, location=None)
        .select_related(*PLOT_ITEM_FIELDS, *related)
    )
    return {
        link.table_object_id: link.handout if link.handout_id else link.location
        for link in links
    }


# -- repointing --------------------------------------------------------------


def _ref_kind(kind_or_field):
    return SOURCE_KINDS.get(kind_or_field, kind_or_field)


def repoint(kind_or_field, pairs, tables=None):
    """Point the objects that stand for one record to another, ``pairs`` being
    ``{old pk: new pk or None}`` of records of ``kind_or_field``: a reference kind
    (``character``, ``foe``, ``pet``, ``vehicle``), an ``ObjectLink`` field
    (``character_foe``, ...) or a plot item field (``handout``, ``location``).

    Tokens change their ``source`` (``api.repoint_sources``; None unlinks them and they
    keep their data), kept images their ``ObjectLink`` (None deletes it). On ``tables``
    only if given. One transaction; returns how many objects changed."""
    pairs = {old: new for old, new in pairs.items() if old != new}
    if not pairs:
        return 0
    if kind_or_field in PLOT_ITEM_FIELDS:
        with transaction.atomic():
            links = ObjectLink.objects.filter(
                **{f"{kind_or_field}_id__in": list(pairs)}
            )
            if tables is not None:
                links = links.filter(table_object__table__in=tables)
            changed = 0
            for link in links.select_for_update():
                new = pairs[getattr(link, f"{kind_or_field}_id")]
                if new is None:
                    link.delete()
                else:
                    setattr(link, f"{kind_or_field}_id", new)
                    link.save(update_fields=[kind_or_field])
                changed += 1
        return changed
    kind = _ref_kind(kind_or_field)
    if kind not in REF_MODELS:
        raise ValueError(f"No source kind or plot item field: {kind_or_field!r}")
    mapping = {
        source_ref(kind, old): None if new is None else source_ref(kind, new)
        for old, new in pairs.items()
    }
    return len(api.repoint_sources(mapping, tables=tables))


def relink(objects, field, pairs):
    """``repoint`` on the tables of ``objects`` (a ``TableObject`` queryset), SW2's
    signature (plots.lore)."""
    tables = objects.values("table_id").distinct()
    return repoint(field, pairs, tables=tables)
