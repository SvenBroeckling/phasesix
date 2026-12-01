"""Campaign characters, NPCs, foes and pets as token sources for the virtual table.

This is the only module of the table app that knows the campaign and character
models in depth. ``token_sources`` feeds the GM's token picker,
``get_source`` and ``resolve_source`` look up the source of an
``object.create`` message inside the campaign (never outside of it), and ``token_defaults`` returns the fields the server fills in
when it creates the token object.

The foes of the campaign plot's elements are sources too (``plot_foe``):
they are stateless ``rules.Foe`` templates, so every placed foe token links
the foe and keeps its own health in ``data.health``. Any other foe in the
campaign's scope (its world, epoch and extensions, the core, and its own
homebrew) can be placed the same way (``world_foe``); the GM finds those with
``world_foe_listing``.

A master plot's table draws from the plot instead (``Table.scope``): every
function that takes a ``campaign`` also takes a master plot, which has its
own NPCs (``plot.plot_npc_set``) and plot foes, the foes of its world, epoch
and extensions, and neither player characters nor pets.
"""

import uuid

from django.conf import settings
from django.db.models import F, Q
from sorl.thumbnail import get_thumbnail
from transmeta import get_real_fieldname, get_real_fieldname_in_each_language

from apps.characters.models import (
    Character,
    CharacterFoe,
    CharacterVehicle,
    civic_stars_for,
)
from apps.plots.models import Plot
from apps.rules import protection
from apps.rules.models import Foe

KIND_CHARACTER = "character"
KIND_NPC = "npc"
# A pet (``CharacterFoe``) of one of the campaign's player characters.
KIND_PET = "pet"
# A vehicle (``CharacterVehicle``) of one of the table's characters: the
# campaign's player characters and NPCs, a master plot's NPCs.
KIND_VEHICLE = "vehicle"
# A foe of the campaign plot's elements; each placed token has its own health.
KIND_PLOT_FOE = "plot_foe"
# Another foe in the campaign's scope, placed from the GM's world picker.
KIND_WORLD_FOE = "world_foe"
FOE_KINDS = (KIND_PLOT_FOE, KIND_WORLD_FOE)
KIND_ORDER = (KIND_CHARACTER, KIND_PET, KIND_VEHICLE, KIND_NPC, KIND_PLOT_FOE)
# Handouts and locations of the plot are no token sources; the GM shows their
# image in the showcase from the campaign page ("Show to players").
KIND_HANDOUT = "handout"
KIND_LOCATION = "location"

# Square thumbnail cropped around the image's focal point; the client crops it
# round or square with object-fit: cover.
TOKEN_IMAGE_GEOMETRY = "256x256"
TOKEN_SIZE = 100
# The showcase shows the whole image, fitted into this box and never enlarged.
SHOWCASE_IMAGE_GEOMETRY = "1600x1600"

DEFAULT_BORDER_COLORS = {
    KIND_CHARACTER: "#3d8bfd",
    KIND_NPC: "#adb5bd",
    KIND_PET: "#20c997",
    KIND_VEHICLE: "#fd7e14",
    KIND_PLOT_FOE: "#dc3545",
    KIND_WORLD_FOE: "#dc3545",
}
# The world foe search answers at most this many foes.
WORLD_FOE_LIMIT = 50


def token_image_url(obj, geometry=TOKEN_IMAGE_GEOMETRY):
    """Thumbnail URL of the model's own image, or None without an image.

    The models' ``get_image_url`` falls back to a silhouette; the table client
    shows its own fallback, so that is not wanted here.
    """
    if not obj.image:
        return None
    return obj.get_image_url(geometry=geometry)


def pet_image_url(pet):
    """The pet's own image, else the image of its foe template, or None."""
    return token_image_url(pet) or token_image_url(pet.foe)


def showcase_image_url(obj):
    """URL of the model's whole image (uncropped, at most 1600 px), or None."""
    if not obj.image:
        return None
    return get_thumbnail(
        obj.image, SHOWCASE_IMAGE_GEOMETRY, upscale=False, quality=90
    ).url


def pet_image_owner(pet):
    """The pet itself if it has an image, else its foe template."""
    return pet if pet.image else pet.foe


def vehicle_name(vehicle):
    """A vehicle token's label: the character's own name for it, else the
    vehicle's with its owner's (``Stadtauto (Tilda)``)."""
    if vehicle.name:
        return vehicle.name
    return f"{vehicle.vehicle.name} ({vehicle.character.name})"


def cells_for_size(size):
    """The short side of a vehicle token in grid cells, by the vehicle's
    size: 1 for size 1, 2 for sizes 2 and 3, 3 for sizes 4 and 5."""
    return 1 if size <= 1 else 2 if size <= 3 else 3


#: The long side of a vehicle token per short side (``cells_for_size``), by
#: its type's kind: ships long, ground vehicles and spaceships about 5:3,
#: aircraft and drones square. Other kinds are square.
VEHICLE_LONG_SIDES = {
    "ground": {1: 2, 2: 3, 3: 5},
    "space": {1: 2, 2: 3, 3: 5},
    "water": {1: 2, 2: 4, 3: 6},
}


def footprint_for(kind, size):
    """``(cells across, cells down)`` of a vehicle token: lying on its long
    side, by the vehicle type's ``kind`` and the vehicle's ``size``."""
    short = cells_for_size(size)
    return VEHICLE_LONG_SIDES.get(kind, {}).get(short, short), short


def vehicle_footprint(vehicle):
    """``(cells across, cells down)`` of a character's vehicle's token, by
    its kind and its size with its machinery (``CharacterVehicle.values``)."""
    return footprint_for(vehicle.vehicle.type.kind, vehicle.values().size)


def vehicle_image_url(vehicle, footprint):
    """The catalog vehicle's image cropped to the token's ``footprint``
    around its focal point, or None without an image."""
    across, down = footprint
    return token_image_url(vehicle, geometry=f"{round(256 * across / down)}x256")


def token_portrait_url(token):
    """Whole image of a token's character, foe, pet (else its foe) or
    vehicle, or None."""
    if token.character_vehicle_id:
        return showcase_image_url(token.character_vehicle.vehicle)
    if token.character_id:
        return showcase_image_url(token.character)
    if token.foe_id:
        return showcase_image_url(token.foe)
    if token.character_foe_id:
        return showcase_image_url(pet_image_owner(token.character_foe))
    return None


def showcase(source_kind, obj):
    """What the GM's image showcase shows of a source from ``resolve_source``.

    ``key`` is new for every showcase, so clients can tell a new one (cross
    fade, shown again after a local close) from the same one again.
    """
    image_owner = pet_image_owner(obj) if source_kind == KIND_PET else obj
    if source_kind == KIND_VEHICLE:
        image_owner = obj.vehicle
    return {
        "key": uuid.uuid4().hex,
        "kind": source_kind,
        "name": source_name(source_kind, obj),
        "image_url": showcase_image_url(image_owner),
    }


def source_name(source_kind, obj):
    if source_kind == KIND_VEHICLE:
        return vehicle_name(obj)
    return str(obj) if source_kind == KIND_PET else obj.name


def is_master(campaign):
    """Whether the scope is a master plot rather than a campaign."""
    return isinstance(campaign, Plot)


def player_characters(campaign):
    """The campaign's player characters; a master plot's are its predefined
    characters (pregens), which its table offers as characters too (VH5)."""
    if is_master(campaign):
        return campaign.plot_npc_set.filter(campaign__isnull=True, is_pregen=True)
    return campaign.character_set.all()


def npcs(campaign):
    """The NPCs of the campaign plot, or of the master plot."""
    if is_master(campaign):
        return campaign.plot_npc_set.filter(campaign__isnull=True, is_pregen=False)
    return Character.objects.npcs_of(campaign)


def plot_foes(campaign):
    """The foes on the campaign plot (or master plot), each once: its pool,
    whether a scene links them or not."""
    if is_master(campaign):
        return Foe.objects.filter(plots=campaign).distinct()
    return Foe.objects.filter(plots__campaign=campaign).distinct()


def campaign_foes(campaign):
    """Every foe a token of this campaign may link: its plot foes, the foes of
    its rule extensions (and the core) and its own homebrew foes. A master
    plot offers its plot lore foes instead."""
    if is_master(campaign):
        return Foe.objects.for_plot(campaign)
    return Foe.objects.for_campaign(campaign)


def world_foes(campaign):
    """The campaign's foes that are not plot foes."""
    return campaign_foes(campaign).exclude(pk__in=plot_foes(campaign).values("pk"))


def foe_entry(foe):
    """A foe as the table's pickers list it: ``{id, name, image_url, health,
    type, role, role_display, tier}``; ``role``, ``role_display`` and
    ``tier`` are None when unset. Select ``type`` with the foe."""
    return {
        "id": foe.id,
        "name": foe.name,
        "image_url": token_image_url(foe),
        "health": foe.health,
        "type": foe.type.name,
        "role": foe.role or None,
        "role_display": foe.get_role_display() if foe.role else None,
        "tier": foe.tier,
    }


def clean_foe_filters(role=None, tier=None):
    """The world foe search's filters as ``{lookup: value}``: ``role`` a
    ``Foe.Role`` value, ``tier`` 1 to 4 (as text or int). Unknown or
    malformed values are left out, so they filter nothing."""
    filters = {}
    if isinstance(role, str) and role in Foe.Role.values:
        filters["role"] = role
    if isinstance(tier, str) and tier.strip().isdecimal():
        tier = int(tier)
    if (
        isinstance(tier, int)
        and not isinstance(tier, bool)
        and Foe.TIER_MIN <= tier <= Foe.TIER_MAX
    ):
        filters["tier"] = tier
    return filters


def world_foe_listing(campaign, query="", role=None, tier=None):
    """World foes for the GM's picker, matching ``query`` in any language, by name.

    ``role`` and ``tier`` narrow the list (``clean_foe_filters``; unknown
    values are ignored). Each foe is a ``foe_entry``. At most
    ``WORLD_FOE_LIMIT``; ``truncated`` says whether there were more.
    """
    foes = world_foes(campaign).select_related("type")
    query = query.strip()
    if query:
        match = Q()
        for field in get_real_fieldname_in_each_language("name"):
            match |= Q(**{f"{field}__icontains": query})
        foes = foes.filter(match)
    foes = foes.filter(**clean_foe_filters(role, tier))
    foes = list(foes.order_by(get_real_fieldname("name"), "pk")[: WORLD_FOE_LIMIT + 1])
    return {
        "foes": [foe_entry(foe) for foe in foes[:WORLD_FOE_LIMIT]],
        "truncated": len(foes) > WORLD_FOE_LIMIT,
    }


def foe_health(foe):
    """A new foe token's health: the foe's full health."""
    return {"value": foe.health, "max": foe.health}


def pet_health(pet):
    return {"value": pet.health, "max": pet.max_health}


def pet_protection_used(pet):
    """A pet's spent protection as its tokens carry it in
    ``data.protection_used``: ``CharacterFoe.protection_used`` normalized to
    the kinds and values its foe has (``rules.protection``)."""
    return protection.normalized(pet.foe.foeprotection_set.all(), pet.protection_used)


#: On ``TableObject``: a pet token whose companion's character plays in the
#: campaign of the token's table. Only then may anyone use the pet from the
#: table (its panel, its health); a token left on the table of a campaign
#: the character has left is a picture of the pet.
PET_PLAYS_HERE = Q(
    character_foe__isnull=False,
    table__campaign__isnull=False,
    character_foe__character__campaign_id=F("table__campaign_id"),
)


def campaign_pets(campaign):
    """The pets of the campaign's player characters, with foe and owner."""
    if is_master(campaign):
        return CharacterFoe.objects.none()
    return CharacterFoe.objects.filter(character__campaign=campaign).select_related(
        "foe", "character"
    )


def table_vehicles(campaign):
    """The vehicles of the table's characters: the campaign's player
    characters and NPCs (a master plot's NPCs), with vehicle and owner."""
    characters = (
        npcs(campaign).values("pk").union(player_characters(campaign).values("pk"))
    )
    return CharacterVehicle.objects.filter(
        character__in=Character.objects.filter(pk__in=characters)
    ).select_related("vehicle__type", "character")


def character_health(character):
    # max_health needs the lineage and the aspect modifiers (a few queries),
    # so it is only computed for a single token, not for the picker list.
    return {"value": character.health, "max": character.max_health}


# The world extension whose characters and tables have a civic score.
CIVIC_WORLD = "project2070"


def character_civic(character):
    """A Sternlos character's civic score for its tokens' ``data.civic``:
    ``{"score": 0..100, "stars": 0..5}`` (``Character.civic_score``, 0 stars
    is unrated); None for a character without the world extension
    project2070, whose tokens show no stars."""
    if not character.extension_enabled.get(CIVIC_WORLD):
        return None
    score = character.civic_score
    return {"score": score, "stars": civic_stars_for(score)}


def table_shows_civic(table):
    """Whether Sternlos is played at ``table``: its campaign's or master
    plot's world is project2070. Only there tokens show civic stars."""
    scope = table.scope
    extension = scope.world_extension if scope is not None else None
    return extension is not None and extension.identifier == CIVIC_WORLD


# What ``character_status_effects`` reads, to prefetch for many characters.
STATUS_EFFECT_PREFETCH = ("characterstatuseffect_set__status_effect",)


def status_effect_color(color_class):
    """``StatusEffect.color_class`` (``text-danger``) as the colour name the
    table client maps (``danger``)."""
    return color_class.removeprefix("text-") or "white"


def character_status_effects(character):
    """The character's status effects for its tokens' ``data.status_effects``,
    as the sheet shows them (every ``CharacterStatusEffect`` row, in the
    effects' order): ``[{"name": {lang: name}, "icon": "fas fa-tint",
    "color": "danger", "value": 2}, ...]``, the name in every site language
    (one token serves readers of both); None without any, so tokens of
    characters in good shape carry no key."""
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


def _vehicle_source(vehicle, footprint):
    """A vehicle as a token source, ``footprint`` cells large: by the
    catalog's size, without a query per vehicle; a placed token takes the
    size with its machinery (``vehicle_footprint``)."""
    return _source(
        KIND_VEHICLE,
        vehicle.id,
        vehicle_name(vehicle),
        vehicle_image_url(vehicle.vehicle, footprint),
        owner_user_id=(
            None if vehicle.character.is_pregen else vehicle.character.created_by_id
        ),
        cells=footprint[0],
        cells_down=footprint[1],
    )


def _source(kind, obj_id, name, image_url, owner_user_id=None, health=None, **extra):
    return {
        "kind": kind,
        "id": obj_id,
        "name": name,
        "image_url": image_url,
        "owner_user_id": owner_user_id,
        "health": health,
        **extra,
    }


def token_sources(campaign):
    """All token candidates of a campaign, sorted by kind and name."""
    sources = [
        _source(
            KIND_CHARACTER,
            character.id,
            character.name,
            token_image_url(character),
            owner_user_id=None if character.is_pregen else character.created_by_id,
        )
        for character in player_characters(campaign)
    ]
    sources += [
        _source(
            KIND_PET,
            pet.id,
            str(pet),
            pet_image_url(pet),
            owner_user_id=pet.character.created_by_id,
            health=pet_health(pet),
        )
        for pet in campaign_pets(campaign)
    ]
    sources += [
        _vehicle_source(
            vehicle, footprint_for(vehicle.vehicle.type.kind, vehicle.vehicle.size)
        )
        for vehicle in table_vehicles(campaign)
    ]
    sources += [
        _source(KIND_NPC, npc.id, npc.name, token_image_url(npc))
        for npc in npcs(campaign)
    ]
    sources += [
        _source(
            KIND_PLOT_FOE,
            foe.id,
            foe.name,
            token_image_url(foe),
            health=foe_health(foe),
            role=foe.role or None,
            role_display=foe.get_role_display() if foe.role else None,
            tier=foe.tier,
        )
        for foe in plot_foes(campaign)
    ]
    sources.sort(key=lambda s: (KIND_ORDER.index(s["kind"]), s["name"].casefold()))
    return sources


def get_source(campaign, kind, source_id):
    """Return the Character, CharacterFoe or Foe of a token source.

    ``kind`` is ``character`` (a PC of the campaign), ``npc`` (an NPC of the
    campaign), ``pet`` (a CharacterFoe of one of its PCs), ``plot_foe`` (a
    Foe of the campaign plot) or ``world_foe`` (another Foe in the campaign's
    scope). Raises
    ``LookupError`` for unknown kinds, malformed ids and sources that do not
    belong to the campaign as that kind; it never returns None.
    """
    querysets = {
        KIND_CHARACTER: player_characters(campaign).select_related("lineage"),
        KIND_NPC: npcs(campaign).select_related("lineage"),
        KIND_PET: campaign_pets(campaign),
        KIND_VEHICLE: table_vehicles(campaign),
        KIND_PLOT_FOE: plot_foes(campaign),
        KIND_WORLD_FOE: world_foes(campaign),
    }
    if kind not in querysets:
        raise LookupError("Unknown token source kind.")
    try:
        return querysets[kind].get(pk=int(source_id))
    except (
        TypeError,
        ValueError,
        Character.DoesNotExist,
        CharacterFoe.DoesNotExist,
        CharacterVehicle.DoesNotExist,
        Foe.DoesNotExist,
    ) as e:
        raise LookupError("Unknown token source.") from e


def resolve_source(
    campaign,
    character_id=None,
    character_foe_id=None,
    foe_id=None,
    character_vehicle_id=None,
):
    """Return ``(kind, obj)`` for a token source of this campaign.

    Exactly one id must be given; ``foe_id`` names a foe in the campaign's
    scope, a ``plot_foe`` if the campaign plot has it, else a ``world_foe``.
    Raises ``LookupError`` for missing ids, malformed ids or sources
    that do not belong to the campaign.
    """
    ids = (character_id, character_foe_id, foe_id, character_vehicle_id)
    if sum(value is not None for value in ids) != 1:
        raise LookupError(
            "Give one of character_id, character_foe_id, foe_id or "
            "character_vehicle_id."
        )
    try:
        if foe_id is not None:
            foe = campaign_foes(campaign).get(pk=int(foe_id))
            in_plot = plot_foes(campaign).filter(pk=foe.pk).exists()
            return (KIND_PLOT_FOE if in_plot else KIND_WORLD_FOE), foe
        if character_foe_id is not None:
            return KIND_PET, campaign_pets(campaign).get(pk=int(character_foe_id))
        if character_vehicle_id is not None:
            return KIND_VEHICLE, table_vehicles(campaign).get(
                pk=int(character_vehicle_id)
            )
        character = Character.objects.select_related("lineage", "plot").get(
            pk=int(character_id)
        )
    except (
        TypeError,
        ValueError,
        Character.DoesNotExist,
        CharacterFoe.DoesNotExist,
        CharacterVehicle.DoesNotExist,
        Foe.DoesNotExist,
    ) as e:
        raise LookupError("Unknown token source.") from e
    if is_master(campaign):
        if character.campaign_id is None and character.plot_id == campaign.id:
            return (KIND_CHARACTER if character.is_pregen else KIND_NPC), character
        raise LookupError("Unknown token source.")
    if character.campaign_id == campaign.id:
        return KIND_CHARACTER, character
    if character.npc_campaign_id == campaign.id:
        return KIND_NPC, character
    raise LookupError("Unknown token source.")


def token_defaults(source_kind, obj, table=None):
    """Fields of a new token object for a source from ``resolve_source``.

    ``url`` is the token image (or None); the consumer may replace
    ``width``/``height`` with the grid cell size of the map under the drop
    point. A foe token (``plot_foe`` or ``world_foe``) links the foe and starts
    at its full health with nothing of its protection spent (no
    ``protection_used``). A pet token carries its companion's spent
    protection (``pet_protection_used``), which it follows from then on
    (``signals``). A character's token carries its status effects
    (``character_status_effects``) and, for a Sternlos character on a table
    where Sternlos is played (``table_shows_civic``; without ``table`` that
    is not checked), its civic score (``character_civic``), followed the
    same way.
    """
    no_links = {
        "character_id": None,
        "foe_id": None,
        "character_foe_id": None,
        "character_vehicle_id": None,
    }
    extra_data = {}
    shape = "round"
    size = TOKEN_SIZE
    height = None
    if source_kind in FOE_KINDS:
        name = obj.name
        image_url = token_image_url(obj)
        health = foe_health(obj)
        links = {**no_links, "foe_id": obj.id}
    elif source_kind == KIND_PET:
        name = str(obj)
        image_url = pet_image_url(obj)
        health = pet_health(obj)
        links = {**no_links, "character_foe_id": obj.id}
        extra_data = {"protection_used": pet_protection_used(obj)}
    elif source_kind == KIND_VEHICLE:
        # A rectangle of cells by its kind and size (``vehicle_footprint``);
        # no health bar: its structure is the vehicle's (VT1b shows it).
        footprint = vehicle_footprint(obj)
        name = vehicle_name(obj)
        image_url = vehicle_image_url(obj.vehicle, footprint)
        health = None
        links = {**no_links, "character_vehicle_id": obj.id}
        shape = "square"
        size = TOKEN_SIZE * footprint[0]
        height = TOKEN_SIZE * footprint[1]
    elif source_kind in (KIND_CHARACTER, KIND_NPC):
        name = obj.name
        image_url = token_image_url(obj)
        health = character_health(obj)
        links = {**no_links, "character_id": obj.id}
        civic = character_civic(obj)
        if civic is not None and (table is None or table_shows_civic(table)):
            extra_data["civic"] = civic
        status_effects = character_status_effects(obj)
        if status_effects is not None:
            extra_data["status_effects"] = status_effects
    else:
        raise ValueError(f"Unknown token source kind: {source_kind}")

    controlled_by = []
    # A pet or vehicle follows its owner's character: the PC's player
    # controls them all.
    owner_id = (
        obj.character.created_by_id if source_kind in (KIND_PET, KIND_VEHICLE) else None
    )
    if source_kind == KIND_CHARACTER:
        owner_id = obj.created_by_id
    # A master plot's pregen has no player yet (its creator is the master's
    # author): neither it nor its vehicle gets a controller, as its NPCs.
    character = (
        obj if source_kind == KIND_CHARACTER else getattr(obj, "character", None)
    )
    if character is not None and character.is_pregen:
        owner_id = None
    if owner_id is not None:
        controlled_by = [owner_id]

    return {
        "kind": "token",
        "layer": "tokens",
        "name": name,
        "url": image_url,
        "width": size,
        "height": height or size,
        "controlled_by": controlled_by,
        **links,
        "data": {
            "border": {
                "color": DEFAULT_BORDER_COLORS[source_kind],
                "width": 3,
            },
            "shape": shape,
            **({"health": health} if health is not None else {}),
            **extra_data,
        },
    }
