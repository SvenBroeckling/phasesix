"""PhaseSix's token sources: characters, NPCs, pets, vehicles, plot and world foes.

``PhaseSixTokens`` is the ``TokenSourceProvider`` of every PhaseSix table (Taflor
docs/reference/host.md, "Token sources"). A token links its source in ``TableObject.source``
as ``{"provider": "phasesix", "kind": ..., "id": str(pk)}``, with the kinds ``character``,
``foe``, ``pet`` (``CharacterFoe``) and ``vehicle`` (``CharacterVehicle``). That reference is
the only link of a token to its source: it is read and written only through ``taflor_server.api``.

What a table draws from is its scope (``bridge.scope_of``): a campaign's player characters,
the NPCs of its plot, the pets of its player characters, the vehicles of its characters, the
foes of its plot (``plot_foe``) and every other foe in its scope (``world_foe``). A master
plot's table draws from the plot: its pregens as characters, its NPCs, their vehicles, the
plot's foes and the lore foes of its world, and it has no pets.

The tokens mirror their source (``mirrored_keys``):

- a character's health, status effects and, on tables where Sternlos is played, its civic
  score. A master plot's table keeps its own health (the plot author's), so there only the
  status effects and the civic score are mirrored. A controller may still set a character
  token's health by hand: it stays on the token until the character's health changes.
- a pet's health and spent protection, on campaign tables. A health change on the table is
  the pet's own (``apply_token_patch``).
- a foe token has no source state: its health and spent protection are its own.

Who may write and see each key is in ``POLICIES``.
"""

import copy
import re
from contextlib import contextmanager
from contextvars import ContextVar

from django.conf import settings
from django.db.models import Q
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy, pgettext
from taflor_server import api
from taflor_server.host import (
    DataKeyPolicy,
    InitiativeSpec,
    SourceBadge,
    SourceEntry,
    SourceFilter,
    SourceKind,
    SourceRecord,
    SourceRef,
)
from transmeta import get_real_fieldname, get_real_fieldname_in_each_language

from apps.plots.models import Plot
from apps.rules.models import Foe
from apps.table_phasesix import bridge
from apps.worlds.shown import NO_VIEWER, Reader, shown_image_owner

PROVIDER_ID = bridge.PROVIDER_ID

#: The references' kinds (``SourceRef.kind``).
REF_CHARACTER = "character"
REF_FOE = "foe"
REF_PET = "pet"
REF_VEHICLE = "vehicle"

#: The picker's kinds (``SourceKind.id``, the entries' ``group``).
KIND_CHARACTER = "character"
KIND_NPC = "npc"
KIND_PET = "pet"
KIND_VEHICLE = "vehicle"
KIND_PLOT_FOE = "plot_foe"
KIND_WORLD_FOE = "world_foe"
FOE_KINDS = (KIND_PLOT_FOE, KIND_WORLD_FOE)

#: At most this many entries per picker kind (the world foes are many).
MAX_ENTRIES = 50

#: Thumbnail of a token picture, cropped around the focal point.
TOKEN_IMAGE_GEOMETRY = "256x256"
#: The whole portrait (``image``), fitted into this box and never enlarged.
PORTRAIT_GEOMETRY = "1600x1600"

#: A new token's border, by picker kind, and its shape (as before the switch).
BORDER_COLORS = {
    KIND_CHARACTER: "#3d8bfd",
    KIND_NPC: "#adb5bd",
    KIND_PET: "#20c997",
    KIND_VEHICLE: "#fd7e14",
    KIND_PLOT_FOE: "#dc3545",
    KIND_WORLD_FOE: "#dc3545",
}
BORDER_WIDTH = 3

#: The world extension whose characters and tables have a civic score.
CIVIC_WORLD = "project2070"

#: The keys a character's tokens mirror, on campaign and on master tables.
CHARACTER_KEYS = ("health", "status_effects", "civic")
MASTER_TABLE_KEYS = ("status_effects", "civic")
#: The keys a pet's tokens mirror (campaign tables only).
PET_KEYS = ("health", "protection_used")

#: Who writes and sees each key (Taflor ``DataKeyPolicy``; the first per key wins). Health:
#: a token's controllers (the GM, a character's or pet's player). The rest only the server
#: writes: a pet's spent protection and a character's status effects and civic score through
#: ``api.sync_source``, a foe token's own spent protection through ``api.update_object``
#: (the foe panel's spend and restore, SW10). A foe token's spent protection is the GM's to
#: see, a pet's its player's too. The GM's switches ``hide_status`` and ``hide_civic`` hide the status effects and the civic
#: stars from players, and only the GM sees and sets them.
POLICIES = (
    DataKeyPolicy(api.KIND_TOKEN, "health", writable_by="controller"),
    DataKeyPolicy(
        api.KIND_TOKEN,
        "protection_used",
        writable_by="server",
        visible_to="gm",
        when={"source.kind": REF_FOE},
    ),
    DataKeyPolicy(api.KIND_TOKEN, "protection_used", writable_by="server"),
    DataKeyPolicy(
        api.KIND_TOKEN, "status_effects", writable_by="server", hidden_by="hide_status"
    ),
    DataKeyPolicy(api.KIND_TOKEN, "hide_status", writable_by="gm", visible_to="gm"),
    DataKeyPolicy(
        api.KIND_TOKEN, "civic", writable_by="server", hidden_by="hide_civic"
    ),
    DataKeyPolicy(api.KIND_TOKEN, "hide_civic", writable_by="gm", visible_to="gm"),
)


# -- what a scope offers ----------------------------------------------------------------


def number(value):
    """``value`` as a whole number of at most nine ASCII digits (text or int), else None.
    ``str.isdigit`` takes "²" and other digits ``int`` refuses, and a longer number
    overflows the database's integer columns."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if 0 <= value < 10**9 else None
    text = value if isinstance(value, str) else ""
    return int(text) if re.fullmatch(r"[0-9]{1,9}", text) else None


def player_characters(scope):
    """A campaign's player characters; a master plot's pregens, offered as characters."""
    from apps.characters.models import Character

    if scope.campaign is not None:
        return scope.campaign.character_set.all()
    if scope.is_master:
        return scope.plot.plot_npc_set.filter(campaign__isnull=True, is_pregen=True)
    return Character.objects.none()


def character_kind(character, scope):
    """``KIND_CHARACTER`` for one of the scope's ``player_characters`` (a campaign's own,
    a master plot's pregen), else ``KIND_NPC``. Only for a character of either set."""
    if scope.campaign is not None:
        return (
            KIND_CHARACTER if character.campaign_id == scope.campaign.pk else KIND_NPC
        )
    return KIND_CHARACTER if character.is_pregen else KIND_NPC


def npcs(scope):
    """The NPCs of a campaign's plot, or of a master plot."""
    from apps.characters.models import Character

    if scope.campaign is not None:
        return Character.objects.npcs_of(scope.campaign)
    if scope.is_master:
        return scope.plot.plot_npc_set.filter(campaign__isnull=True, is_pregen=False)
    return Character.objects.none()


def pets(scope):
    """The pets of a campaign's player characters (a master plot has none)."""
    from apps.characters.models import CharacterFoe

    if scope.campaign is None:
        return CharacterFoe.objects.none()
    return CharacterFoe.objects.filter(character__campaign=scope.campaign)


def vehicles(scope):
    """The vehicles of the table's characters: player characters and NPCs."""
    from apps.characters.models import Character, CharacterVehicle

    characters = npcs(scope).values("pk").union(player_characters(scope).values("pk"))
    return CharacterVehicle.objects.filter(
        character__in=Character.objects.filter(pk__in=characters)
    )


def campaign_foes(scope, with_hidden=False):
    """Every foe a token of this campaign may link: its plot foes, the foes of its rule
    extensions (and the core) and its own homebrew foes. A master plot (``scope`` a
    ``Plot``, or a ``bridge.Scope`` of one) offers its plot lore foes instead. Foes hidden in the world
    are missing, unless ``with_hidden``: their tokens on a table stay valid."""
    if isinstance(scope, bridge.Scope):
        if scope.campaign is not None:
            scope = scope.campaign
        elif scope.is_master:
            scope = scope.plot
        else:
            return Foe.objects.none()
    if isinstance(scope, Plot):
        return Foe.objects.for_plot(scope, with_hidden=with_hidden)
    return Foe.objects.for_campaign(scope, with_hidden=with_hidden)


def plot_foes(scope):
    """The foes on a campaign's plot (or the master plot), each once."""
    if scope.campaign is not None:
        return Foe.objects.filter(plots__campaign=scope.campaign).distinct()
    if scope.is_master:
        return Foe.objects.filter(plots=scope.plot).distinct()
    return Foe.objects.none()


def world_foes(scope):
    """The foes in a scope that are not plot foes."""
    return campaign_foes(scope).exclude(pk__in=plot_foes(scope).values("pk"))


def is_player_character(character, scope):
    """Whether ``character`` is one of the scope's characters that a player owns: a
    campaign's player character, a pregen its player claimed included (it keeps
    ``is_pregen``, so it can go back to the plot). The campaign decides, not the pregen
    flag: a free pregen has no campaign, and a master plot's table has none."""
    return (
        scope.campaign is not None
        and character.campaign_id == scope.campaign.pk
        and character.created_by_id is not None
    )


def shows_civic(scope):
    """Whether Sternlos is played in the scope (its world is project2070): only there do
    tokens show civic stars."""
    record = scope.record
    extension = record.world_extension if record is not None else None
    return extension is not None and extension.identifier == CIVIC_WORLD


# -- what a source looks like -----------------------------------------------------------


def table_reader(scope):
    """Who sees what a table shows, for the pictures its records take from their wiki
    pages (``apps.worlds.shown``). Everyone at the table gets the same picture, so only
    pages count that all of them may open: those of public worlds and of the campaign's
    own world."""
    return Reader(NO_VIEWER, campaign=scope.campaign)


def token_image_url(obj, reader=NO_VIEWER, geometry=TOKEN_IMAGE_GEOMETRY):
    """Thumbnail URL of the image the record shows (its own, a pet's foe's or that of
    the wiki page), or None. The models' ``get_image_url`` falls back to a silhouette;
    the table shows its own fallback instead."""
    owner = shown_image_owner(obj, reader)
    return None if owner is None else owner.get_image_url(geometry=geometry)


def portrait_url(obj, reader=NO_VIEWER):
    """URL of the whole image the record shows (at most 1600 px, never enlarged), or
    None."""
    from sorl.thumbnail import get_thumbnail

    owner = shown_image_owner(obj, reader)
    if owner is None:
        return None
    return get_thumbnail(owner.image, PORTRAIT_GEOMETRY, upscale=False, quality=90).url


def vehicle_name(vehicle):
    """A vehicle token's label: the character's own name for it, else the vehicle's with
    its owner's (``Stadtauto (Tilda)``)."""
    if vehicle.name:
        return vehicle.name
    return f"{vehicle.vehicle.name} ({vehicle.character.name})"


def cells_for_size(size):
    """The short side of a vehicle token in grid cells, by the vehicle's size: 1 for size
    1, 2 for sizes 2 and 3, 3 for sizes 4 and 5."""
    return 1 if size <= 1 else 2 if size <= 3 else 3


#: The long side of a vehicle token per short side, by its type's kind: ships long, ground
#: vehicles and spaceships about 5:3, aircraft and drones square.
VEHICLE_LONG_SIDES = {
    "ground": {1: 2, 2: 3, 3: 5},
    "space": {1: 2, 2: 3, 3: 5},
    "water": {1: 2, 2: 4, 3: 6},
}


def footprint_for(kind, size):
    """``(cells across, cells down)`` of a vehicle token, lying on its long side."""
    short = cells_for_size(size)
    return VEHICLE_LONG_SIDES.get(kind, {}).get(short, short), short


def vehicle_footprint(vehicle):
    """The footprint of a character's vehicle, by its kind and its size with its machinery."""
    return footprint_for(vehicle.vehicle.type.kind, vehicle.values().size)


def vehicle_image_url(vehicle, footprint):
    """The catalogue vehicle's image cropped to the token's footprint, or None."""
    across, down = footprint
    return token_image_url(vehicle, geometry=f"{round(256 * across / down)}x256")


def health(value, maximum):
    return {"value": value, "max": maximum}


def character_health(character):
    # max_health needs the lineage and the aspect modifiers (a few queries).
    return health(character.health, character.max_health)


def pet_health(pet):
    return health(pet.health, pet.max_health)


def foe_health(foe):
    """A new foe token's health: the foe's full health."""
    return health(foe.health, foe.health)


def pet_protection_used(pet):
    """A pet's spent protection as its tokens carry it, normalized to the kinds and values
    its foe has (``rules.protection``)."""
    from apps.rules import protection

    return protection.normalized(pet.foe.foeprotection_set.all(), pet.protection_used)


def character_civic(character):
    """A Sternlos character's civic score (``{"score", "stars"}``), None for a character
    without the world extension project2070."""
    from apps.characters.models import civic_stars_for

    if not character.extension_enabled.get(CIVIC_WORLD):
        return None
    score = character.civic_score
    return {"score": score, "stars": civic_stars_for(score)}


def status_effect_color(color_class):
    """``StatusEffect.color_class`` (``text-danger``) as the colour name the table maps."""
    return color_class.removeprefix("text-") or "white"


def character_status_effects(character):
    """The character's status effects as its tokens carry them: ``[{"name": {lang: name},
    "icon", "color", "value"}, ...]`` in the sheet's order, the name in every site
    language. None without any, so tokens of characters in good shape carry no key."""
    rows = character.characterstatuseffect_set.all()
    if "characterstatuseffect_set" not in getattr(
        character, "_prefetched_objects_cache", {}
    ):
        rows = rows.select_related("status_effect")
    effects = [
        {
            "name": {
                code: getattr(row.status_effect, f"name_{code}", "")
                or row.status_effect.name
                for code, _name in settings.LANGUAGES
            },
            "icon": row.status_effect.fa_icon_class,
            "color": status_effect_color(row.status_effect.color_class),
            "value": row.value,
        }
        for row in rows
    ]
    return effects or None


#: The states computed in the current ``remembered_states`` block, by source.
_STATES = ContextVar("phasesix_token_states", default=None)


@contextmanager
def remembered_states():
    """Within the block, ``character_state``, ``pet_state`` and ``initiative_of`` compute
    each source once: a character save syncs its tokens and then resolves it again for
    each table's broadcast, and each of them would rebuild the health breakdown and the
    attribute values.

    The block also keeps the first instance of each source it meets (``shared``), so the
    record ``resolve`` reads and the one ``initial_data`` reads share what the instance
    caches, the modifier ledger above all.

    The states are keyed by source and ``modified_at`` and live as long as the block, so
    open it only around work that reads its sources fresh at the start and changes none
    of them (``signals.tokens.sync_tokens``, seeding a table). Nested blocks share the
    outer one's states.

    Inside a block a source's state changes only with its ``modified_at``. These
    changes are not seen there: a save that doesn't touch ``modified_at``
    (``update_fields`` without it), a queryset ``update()``, and a change of a related
    row (an attribute, an item, a status effect) that doesn't save the source."""
    if _STATES.get() is not None:
        yield
        return
    token = _STATES.set({})
    try:
        yield
    finally:
        _STATES.reset(token)


def shared(record):
    """Within ``remembered_states``, the instance of ``record`` the block met first if it
    has the same ``modified_at`` (else ``record``, kept from now on); outside, ``record``."""
    states = _STATES.get()
    if states is None:
        return record
    key = (
        "record",
        record._meta.label,
        record.pk,
        getattr(record, "modified_at", None),
    )
    return states.setdefault(key, record)


def _remembered(what, record, compute, *args):
    """``compute(record, *args)``, once per ``remembered_states`` block."""
    states = _STATES.get()
    if states is None:
        return compute(record, *args)
    key = (
        what,
        record._meta.label,
        record.pk,
        getattr(record, "modified_at", None),
        *args,
    )
    if key not in states:
        states[key] = compute(record, *args)
    # Callers merge the state into token data: each gets its own copy.
    return copy.deepcopy(states[key])


def _character_state(character):
    return {
        "health": character_health(character),
        "status_effects": character_status_effects(character),
        "civic": character_civic(character),
    }


def character_state(character):
    """What a character's tokens mirror of it, None where it has none (the key goes)."""
    return _remembered("state", character, _character_state)


def _pet_state(pet):
    return {"health": pet_health(pet), "protection_used": pet_protection_used(pet)}


def pet_state(pet):
    """What a pet's tokens mirror of it."""
    return _remembered("state", pet, _pet_state)


def values_for_table(table, values, scope=None):
    """The mirrored values a character's or pet's tokens on ``table`` get: on a master
    plot's table only the status effects and the civic score (its health is the plot
    author's, and a pet has nothing there), and the civic score only where Sternlos is
    played (None elsewhere, so the key goes)."""
    scope = scope or bridge.scope_of(table)
    if scope.campaign is None:
        values = {
            key: value for key, value in values.items() if key in MASTER_TABLE_KEYS
        }
    if "civic" in values and not shows_civic(scope):
        values = {**values, "civic": None}
    return values


def initiative_of(source, scope):
    """How a source rolls initiative (``dice.initiative``): Taflor's fallback when the
    dice system (``dice_system.PhaseSixDice.initiative``, the same rule) gives none.
    ``manual`` where the campaign rolls with real dice (``Campaign.roll_on_site`` off)."""
    roll_on_site = scope.campaign is None or scope.campaign.roll_on_site
    return _remembered("initiative", source, _initiative, roll_on_site)


def _initiative(source, roll_on_site):
    from apps.table_phasesix import dice

    fields = dice.initiative(source, roll_on_site=roll_on_site)
    if fields is None:
        return None
    if "tiebreak" in fields:
        fields = {**fields, "tiebreak": tuple(fields["tiebreak"])}
    return InitiativeSpec(**fields)


def ref_of(record):
    """The ``SourceRef`` of a character, foe, pet or vehicle, else None."""
    from apps.characters.models import Character, CharacterFoe, CharacterVehicle

    for model, kind in (
        (Character, REF_CHARACTER),
        (Foe, REF_FOE),
        (CharacterFoe, REF_PET),
        (CharacterVehicle, REF_VEHICLE),
    ):
        if isinstance(record, model):
            return SourceRef(PROVIDER_ID, kind, str(record.pk))
    return None


def start_data(picker_kind, record, scope):
    """The ``data`` a new token of ``record`` (of ``picker_kind``) starts with: its frame
    and shape, and what it mirrors of the source (health, status effects, civic score; a
    pet's spent protection). A master table's token starts with the character's health
    too; only its later changes stay on the table."""
    data = {"border": border(picker_kind), "shape": "round"}
    if picker_kind in (KIND_CHARACTER, KIND_NPC):
        state = character_state(record)
        if not shows_civic(scope):
            state["civic"] = None
        data.update({k: v for k, v in state.items() if v is not None})
    elif picker_kind == KIND_PET:
        data.update(pet_state(record))
    elif picker_kind == KIND_VEHICLE:
        data["shape"] = "square"
    else:
        data["health"] = foe_health(record)
    return data


def border(picker_kind):
    return {"color": BORDER_COLORS[picker_kind], "width": BORDER_WIDTH}


# -- the provider -----------------------------------------------------------------------


def role_filter():
    return SourceFilter("role", gettext_lazy("Role"), tuple(Foe.Role.choices))


def tier_filter():
    return SourceFilter(
        "tier",
        gettext_lazy("Tier"),
        tuple((str(tier), str(tier)) for tier in range(Foe.TIER_MIN, Foe.TIER_MAX + 1)),
    )


def clean_foe_filters(filters):
    """The picker's foe filters as lookups: ``role`` a ``Foe.Role`` value, ``tier``
    ``Foe.TIER_MIN`` to ``Foe.TIER_MAX`` (text or int). Unknown or malformed values filter
    nothing."""
    filters = filters if isinstance(filters, dict) else {}
    lookups = {}
    role = filters.get("role")
    if isinstance(role, str) and role in Foe.Role.values:
        lookups["role"] = role
    tier = number(filters.get("tier"))
    if tier is not None and Foe.TIER_MIN <= tier <= Foe.TIER_MAX:
        lookups["tier"] = tier
    return lookups


def name_matches(query, field="name", translated=False):
    """A ``Q`` for ``field`` containing ``query``, in every language for a translated one."""
    if translated:
        prefix, _dot, name = field.rpartition("__")
        prefix = f"{prefix}__" if prefix else ""
        fields = [
            f"{prefix}{real}" for real in get_real_fieldname_in_each_language(name)
        ]
    else:
        fields = [field]
    match = Q()
    for real in fields:
        match |= Q(**{f"{real}__icontains": query})
    return match


#: What the picker's search looks at, by picker kind: a pet by its own name, else its
#: foe's; a vehicle by its own name, else the catalogue's and its owner's.
SEARCH = {
    KIND_CHARACTER: lambda q: name_matches(q),
    KIND_NPC: lambda q: name_matches(q),
    KIND_PET: lambda q: name_matches(q) | name_matches(q, "foe__name", translated=True),
    KIND_VEHICLE: lambda q: (
        name_matches(q)
        | name_matches(q, "vehicle__name", translated=True)
        | name_matches(q, "character__name")
    ),
    KIND_PLOT_FOE: lambda q: name_matches(q, translated=True),
    KIND_WORLD_FOE: lambda q: name_matches(q, translated=True),
}
#: The picker's order, by picker kind.
ORDER = {
    KIND_CHARACTER: ("name", "pk"),
    KIND_NPC: ("name", "pk"),
    KIND_PET: ("character__name", "pk"),
    KIND_VEHICLE: ("character__name", "pk"),
}


def foe_badges(foe):
    """A foe's role and tier as the picker's badges, as the site's foe badges show them
    (``rules/_foe_badges.html``): the role's name, and the tier as rising bars with "Tier
    N", which screen readers hear as "Tier N of 4". None of either when the foe has none."""
    badges = []
    if foe.role:
        badges.append(SourceBadge(str(foe.get_role_display())))
    if foe.tier:
        values = {"tier": foe.tier, "maximum": Foe.TIER_MAX}
        badges.append(
            SourceBadge(
                _("Tier %(tier)s") % values,
                title=_("Tier %(tier)s of %(maximum)s") % values,
                meter=(foe.tier, Foe.TIER_MAX),
            )
        )
    return tuple(badges)


class PhaseSixTokens:
    """PhaseSix's characters, NPCs, pets, vehicles and foes as token sources."""

    id = PROVIDER_ID

    def kinds(self, table):
        scope = bridge.scope_of(table)
        if not scope.exists or not (scope.campaign or scope.is_master):
            return []
        foe_filters = (role_filter(), tier_filter())
        kinds = [
            SourceKind(KIND_CHARACTER, _("Player characters"), group="people"),
            SourceKind(KIND_NPC, _("NPCs"), group="people"),
        ]
        if scope.campaign is not None:
            kinds.append(SourceKind(KIND_PET, _("Pets"), group="people"))
        kinds += [
            SourceKind(KIND_VEHICLE, _("Vehicles"), group="things"),
            SourceKind(
                KIND_PLOT_FOE,
                pgettext("table", "Adventure foes"),
                group="foes",
                filters=foe_filters,
            ),
            SourceKind(
                KIND_WORLD_FOE, _("World foes"), group="foes", filters=foe_filters
            ),
        ]
        return kinds

    def _records(self, scope, picker_kind):
        """The records of one picker kind, with what their line needs."""
        if picker_kind == KIND_CHARACTER:
            return player_characters(scope).select_related("wiki_page__world")
        if picker_kind == KIND_NPC:
            return npcs(scope).select_related("wiki_page__world")
        if picker_kind == KIND_PET:
            return pets(scope).select_related("foe__wiki_page__world", "character")
        if picker_kind == KIND_VEHICLE:
            return vehicles(scope).select_related("vehicle__type", "character")
        if picker_kind == KIND_PLOT_FOE:
            return plot_foes(scope).select_related("type", "wiki_page__world")
        if picker_kind == KIND_WORLD_FOE:
            return world_foes(scope).select_related("type", "wiki_page__world")
        return None

    def list(self, table, user, query, kind, filters):
        scope = bridge.scope_of(table)
        reader = table_reader(scope)
        offered = [k.id for k in self.kinds(table)]
        query = (query or "").strip()
        entries = []
        for picker_kind in offered:
            if kind is not None and kind != picker_kind:
                continue
            records = self._records(scope, picker_kind)
            if picker_kind in FOE_KINDS:
                records = records.filter(**clean_foe_filters(filters))
            if query:
                records = records.filter(SEARCH[picker_kind](query))
            order = ORDER.get(picker_kind, (get_real_fieldname("name"), "pk"))
            entries += [
                self._entry(picker_kind, record, reader)
                for record in records.order_by(*order)[:MAX_ENTRIES]
            ]
        return entries

    @staticmethod
    def _entry(picker_kind, record, reader):
        if picker_kind in FOE_KINDS:
            return SourceEntry(
                ref=ref_of(record),
                name=record.name,
                image_url=token_image_url(record, reader),
                group=picker_kind,
                type=record.type.name,
                badges=foe_badges(record),
                health=(record.health, record.health),
            )
        if picker_kind == KIND_PET:
            return SourceEntry(
                ref=ref_of(record),
                name=str(record),
                image_url=token_image_url(record, reader),
                group=picker_kind,
                detail=record.character.name,
                health=(record.health, record.max_health),
            )
        if picker_kind == KIND_VEHICLE:
            footprint = footprint_for(record.vehicle.type.kind, record.vehicle.size)
            return SourceEntry(
                ref=ref_of(record),
                name=vehicle_name(record),
                image_url=vehicle_image_url(record.vehicle, footprint),
                group=picker_kind,
                detail=record.character.name,
            )
        return SourceEntry(
            ref=ref_of(record),
            name=record.name,
            image_url=token_image_url(record, reader),
            group=picker_kind,
        )

    def _get(self, scope, ref):
        """The record of ``ref`` in ``scope``, with its picker kind; LookupError without.
        Read fresh, then ``shared``."""
        picker_kind, record = self._find(scope, ref)
        return picker_kind, shared(record)

    def _find(self, scope, ref):
        if not isinstance(ref, SourceRef) or ref.provider != self.id:
            raise LookupError(ref)
        pk = number(ref.id)
        if pk is None:
            raise LookupError(ref)
        if ref.kind == REF_CHARACTER:
            # One query for both picker kinds; the record tells which one it is.
            character = (
                (player_characters(scope) | npcs(scope))
                .select_related("lineage", "wiki_page__world")
                .filter(pk=pk)
                .first()
            )
            if character is not None:
                return character_kind(character, scope), character
        elif ref.kind == REF_PET:
            pet = (
                pets(scope)
                .select_related("foe__wiki_page__world", "character")
                .filter(pk=pk)
                .first()
            )
            if pet is not None:
                return KIND_PET, pet
        elif ref.kind == REF_VEHICLE:
            vehicle = (
                vehicles(scope)
                .select_related("vehicle__type", "character")
                .filter(pk=pk)
                .first()
            )
            if vehicle is not None:
                return KIND_VEHICLE, vehicle
        elif ref.kind == REF_FOE:
            foe = (
                campaign_foes(scope, with_hidden=True)
                .select_related("wiki_page__world")
                .filter(pk=pk)
                .first()
            )
            if foe is not None:
                in_plot = plot_foes(scope).filter(pk=pk).exists()
                return (KIND_PLOT_FOE if in_plot else KIND_WORLD_FOE), foe
        raise LookupError(ref)

    def resolve(self, table, ref):
        scope = bridge.scope_of(table)
        picker_kind, record = self._get(scope, ref)
        # No ``data`` and no ``initiative``: Taflor asks ``initial_data`` only when it
        # creates or copies a token and ``initiative`` only for the combat, so a table's
        # state and its shapes skip the health breakdown and the attributes.
        fields = {}
        reader = table_reader(scope)
        if picker_kind in (KIND_CHARACTER, KIND_NPC):
            mirrored = values_for_table(
                table, dict.fromkeys(CHARACTER_KEYS), scope
            ).keys()
            owner = record.created_by_id if is_player_character(record, scope) else None
            fields = {
                "name": record.name,
                "image_url": token_image_url(record, reader),
                "mirrored_keys": tuple(mirrored),
                "owner_user_ids": (owner,) if owner else (),
                "frame_user_id": owner,
            }
        elif picker_kind == KIND_PET:
            owner = (
                record.character.created_by_id
                if is_player_character(record.character, scope)
                else None
            )
            fields = {
                "name": str(record),
                "image_url": token_image_url(record, reader),
                "mirrored_keys": PET_KEYS,
                "owner_user_ids": (owner,) if owner else (),
                "frame_user_id": owner,
                # Pets, vehicles and foes explore nothing: only characters reveal fog.
                "reveals_fog": False,
            }
        elif picker_kind == KIND_VEHICLE:
            footprint = vehicle_footprint(record)
            owner = (
                record.character.created_by_id
                if is_player_character(record.character, scope)
                else None
            )
            fields = {
                "name": vehicle_name(record),
                "image_url": vehicle_image_url(record.vehicle, footprint),
                "footprint": footprint,
                "owner_user_ids": (owner,) if owner else (),
                "frame_user_id": owner,
                "reveals_fog": False,
            }
        else:
            fields = {
                "name": record.name,
                "image_url": token_image_url(record, reader),
                "reveals_fog": False,
            }
        return SourceRecord(ref=ref, **fields)

    def initiative(self, table, ref):
        """How a token of ``ref`` rolls initiative (``initiative_of``), None for a vehicle.
        ``resolve`` leaves it out, as a character's needs its attributes: Taflor asks only
        when a token joins the combat or rolls initiative (since 0.8.0), never for a
        table's state. LookupError as ``resolve``."""
        scope = bridge.scope_of(table)
        picker_kind, record = self._get(scope, ref)
        if picker_kind == KIND_VEHICLE:
            return None
        return initiative_of(record, scope)

    def initial_data(self, table, ref):
        """The ``data`` a new token of ``ref`` or a copy starts with (``start_data``):
        Taflor asks for it only then (since 0.7.1). LookupError as ``resolve``."""
        scope = bridge.scope_of(table)
        picker_kind, record = self._get(scope, ref)
        return start_data(picker_kind, record, scope)

    def image(self, table, ref, user, size):
        """The source's whole picture. The core shows it only to whoever sees the token."""
        scope = bridge.scope_of(table)
        try:
            picker_kind, record = self._get(scope, ref)
        except LookupError:
            return None
        if picker_kind == KIND_VEHICLE:
            record = record.vehicle
        return portrait_url(record, table_reader(scope))

    def apply_token_patch(self, token, patch):
        """A pet token's health is its pet's: written to the ``CharacterFoe`` (within 0 and
        its maximum) while the pet's character plays in the table's campaign, and the token
        takes the pet's health and spent protection. A character token's health stays on
        the token. The mirrored keys only the server writes never come from a patch, but a
        foe token's own spent protection does (``api.update_object``)."""

        data = patch.get("data")
        ref = api.source_of(token)
        if not isinstance(data, dict) or ref is None or ref.provider != self.id:
            return patch
        mirrored = {"status_effects", "civic"}
        if ref.kind != REF_FOE:
            mirrored.add("protection_used")
        kept = {key: value for key, value in data.items() if key not in mirrored}
        if ref.kind == REF_PET and "health" in data:
            scope = bridge.scope_of(token.table)
            pet = (
                pets(scope)
                .select_for_update(of=("self",))
                .select_related("foe")
                .filter(pk=number(ref.id))
                .first()
            )
            if pet is None:
                raise api.ProtocolError(
                    _("This companion can't be used here any more.")
                )
            value = (
                data["health"].get("value")
                if isinstance(data["health"], dict)
                else None
            )
            if isinstance(value, int) and not isinstance(value, bool):
                value = min(max(value, 0), max(pet.max_health, 0))
                if value != pet.health:
                    pet.health = value
                    pet.save(update_fields=["health"])
            kept.update(pet_state(pet))
        return {**patch, "data": kept}

    def policies(self):
        return list(POLICIES)


def hand_tokens_over(records, previous_owner_id, user_id):
    """The tokens of ``records`` (a character and its pets) change hands: the previous
    owner leaves their ``controlled_by``, ``user_id`` (None: nobody) joins it. Controllers
    the GM added stay while they are members of the table. Through Taflor's
    ``update_object``, table by table in pk order (api.md)."""
    from taflor_server.host import ROLE_GM, ROLE_PLAYER

    from apps.table_phasesix.host import PhaseSixHost

    tokens = []
    for record in records:
        tokens += api.objects_with_source(ref_of(record)).select_related("table")
    host = PhaseSixHost()
    members = {}
    for token in sorted(tokens, key=lambda token: (token.table_id, token.pk)):
        if token.table_id not in members:
            members[token.table_id] = {
                member.user_id
                for member in host.members(token.table)
                if member.role in (ROLE_GM, ROLE_PLAYER)
            }
        current = set(token.controller_ids())
        wanted = (current - {previous_owner_id}) | ({user_id} - {None})
        wanted &= members[token.table_id]
        if wanted != current:
            api.update_object(token.table, token.pk, {"controlled_by": sorted(wanted)})


def extend_object(obj, for_gm):
    """What a foe token adds to its shape (``meta.phasesix``): ``{"foe": {"role", "tier"}}``,
    role and tier None when unset. Other objects add nothing."""
    ref = api.source_of(obj)
    if ref is None or ref.provider != PROVIDER_ID or ref.kind != REF_FOE:
        return {}
    pk = number(ref.id)
    # A table holds a foe's tokens several times, and Taflor extends each object once
    # per role it shapes it for: one query per foe and table instance.
    foes = bridge.table_memo(obj.table, "foes")
    if pk not in foes:
        foes[pk] = Foe.objects.filter(pk=pk).values("role", "tier").first()
    foe = foes[pk]
    if foe is None:
        return {}
    return {"foe": {"role": foe["role"] or None, "tier": foe["tier"]}}
