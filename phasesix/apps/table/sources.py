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

from django.db.models import Q
from sorl.thumbnail import get_thumbnail
from transmeta import get_real_fieldname, get_real_fieldname_in_each_language

from apps.characters.models import Character, CharacterFoe
from apps.plots.models import Plot
from apps.rules.models import Extension, Foe

KIND_CHARACTER = "character"
KIND_NPC = "npc"
# A pet (``CharacterFoe``) of one of the campaign's player characters.
KIND_PET = "pet"
# A foe of the campaign plot's elements; each placed token has its own health.
KIND_PLOT_FOE = "plot_foe"
# Another foe in the campaign's scope, placed from the GM's world picker.
KIND_WORLD_FOE = "world_foe"
FOE_KINDS = (KIND_PLOT_FOE, KIND_WORLD_FOE)
KIND_ORDER = (KIND_CHARACTER, KIND_PET, KIND_NPC, KIND_PLOT_FOE)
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
    KIND_PLOT_FOE: "#dc3545",
    KIND_WORLD_FOE: "#dc3545",
}
# The world foe search answers at most this many foes.
WORLD_FOE_LIMIT = 50


def token_image_url(obj):
    """Thumbnail URL of the model's own image, or None without an image.

    The models' ``get_image_url`` falls back to a silhouette; the table client
    shows its own fallback, so that is not wanted here.
    """
    if not obj.image:
        return None
    return obj.get_image_url(geometry=TOKEN_IMAGE_GEOMETRY)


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


def showcase(source_kind, obj):
    """What the GM's image showcase shows of a source from ``resolve_source``.

    ``key`` is new for every showcase, so clients can tell a new one (cross
    fade, shown again after a local close) from the same one again.
    """
    image_owner = obj
    if source_kind == KIND_PET and not obj.image:
        image_owner = obj.foe
    return {
        "key": uuid.uuid4().hex,
        "kind": source_kind,
        "name": source_name(source_kind, obj),
        "image_url": showcase_image_url(image_owner),
    }


def source_name(source_kind, obj):
    return str(obj) if source_kind == KIND_PET else obj.name


def is_master(campaign):
    """Whether the scope is a master plot rather than a campaign."""
    return isinstance(campaign, Plot)


def player_characters(campaign):
    """The campaign's player characters; a master plot has none."""
    if is_master(campaign):
        return Character.objects.none()
    return campaign.character_set.all()


def npcs(campaign):
    """The NPCs of the campaign plot, or of the master plot."""
    if is_master(campaign):
        return campaign.plot_npc_set.filter(campaign__isnull=True)
    return Character.objects.npcs_of(campaign)


def plot_foes(campaign):
    """The foes of the campaign plot's (or master plot's) elements, each once."""
    if is_master(campaign):
        return Foe.objects.filter(plotelement__plot=campaign).distinct()
    return Foe.objects.filter(plotelement__plot__campaign=campaign).distinct()


def rule_extensions(campaign):
    """World, epoch and extensions of the campaign or the master plot."""
    if not is_master(campaign):
        return campaign.rule_extensions()
    return Extension.objects.filter(
        Q(pk__in=[campaign.world_extension_id, campaign.epoch_extension_id])
        | Q(pk__in=campaign.extensions.all())
    )


def campaign_foes(campaign):
    """Every foe a token of this campaign may link: its plot foes, the foes of
    its rule extensions (and the core) and its own homebrew foes. A master
    plot has no homebrew foes of its own."""
    in_scope = (
        Foe.objects.for_extensions(rule_extensions(campaign))
        .without_homebrew()
        .values("pk")
    )
    scope = Q(pk__in=in_scope) | Q(pk__in=plot_foes(campaign).values("pk"))
    if not is_master(campaign):
        scope |= Q(is_homebrew=True, homebrew_campaign=campaign)
    return Foe.objects.filter(scope)


def world_foes(campaign):
    """The campaign's foes that are not plot foes."""
    return campaign_foes(campaign).exclude(pk__in=plot_foes(campaign).values("pk"))


def world_foe_listing(campaign, query=""):
    """World foes for the GM's picker, matching ``query`` in any language, by name.

    At most ``WORLD_FOE_LIMIT``; ``truncated`` says whether there were more.
    """
    foes = world_foes(campaign).select_related("type")
    query = query.strip()
    if query:
        match = Q()
        for field in get_real_fieldname_in_each_language("name"):
            match |= Q(**{f"{field}__icontains": query})
        foes = foes.filter(match)
    foes = list(foes.order_by(get_real_fieldname("name"), "pk")[: WORLD_FOE_LIMIT + 1])
    return {
        "foes": [
            {
                "id": foe.id,
                "name": foe.name,
                "image_url": token_image_url(foe),
                "health": foe.health,
                "type": foe.type.name,
            }
            for foe in foes[:WORLD_FOE_LIMIT]
        ],
        "truncated": len(foes) > WORLD_FOE_LIMIT,
    }


def foe_health(foe):
    """A new foe token's health: the foe's full health."""
    return {"value": foe.health, "max": foe.health}


def pet_health(pet):
    return {"value": pet.health, "max": pet.max_health}


def campaign_pets(campaign):
    """The pets of the campaign's player characters, with foe and owner."""
    if is_master(campaign):
        return CharacterFoe.objects.none()
    return CharacterFoe.objects.filter(character__campaign=campaign).select_related(
        "foe", "character"
    )


def character_health(character):
    # max_health needs the lineage and the aspect modifiers (a few queries),
    # so it is only computed for a single token, not for the picker list.
    return {"value": character.health, "max": character.max_health}


def _source(kind, obj_id, name, image_url, owner_user_id=None, health=None):
    return {
        "kind": kind,
        "id": obj_id,
        "name": name,
        "image_url": image_url,
        "owner_user_id": owner_user_id,
        "health": health,
    }


def token_sources(campaign):
    """All token candidates of a campaign, sorted by kind and name."""
    sources = [
        _source(
            KIND_CHARACTER,
            character.id,
            character.name,
            token_image_url(character),
            owner_user_id=character.created_by_id,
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
        Foe.DoesNotExist,
    ) as e:
        raise LookupError("Unknown token source.") from e


def resolve_source(
    campaign,
    character_id=None,
    character_foe_id=None,
    foe_id=None,
):
    """Return ``(kind, obj)`` for a token source of this campaign.

    Exactly one id must be given; ``foe_id`` names a foe in the campaign's
    scope, a ``plot_foe`` if the campaign plot has it, else a ``world_foe``.
    Raises ``LookupError`` for missing ids, malformed ids or sources
    that do not belong to the campaign.
    """
    ids = (character_id, character_foe_id, foe_id)
    if sum(value is not None for value in ids) != 1:
        raise LookupError("Give one of character_id, character_foe_id or foe_id.")
    try:
        if foe_id is not None:
            foe = campaign_foes(campaign).get(pk=int(foe_id))
            in_plot = plot_foes(campaign).filter(pk=foe.pk).exists()
            return (KIND_PLOT_FOE if in_plot else KIND_WORLD_FOE), foe
        if character_foe_id is not None:
            return KIND_PET, campaign_pets(campaign).get(pk=int(character_foe_id))
        character = Character.objects.select_related("lineage", "plot").get(
            pk=int(character_id)
        )
    except (
        TypeError,
        ValueError,
        Character.DoesNotExist,
        CharacterFoe.DoesNotExist,
        Foe.DoesNotExist,
    ) as e:
        raise LookupError("Unknown token source.") from e
    if is_master(campaign):
        if character.campaign_id is None and character.plot_id == campaign.id:
            return KIND_NPC, character
        raise LookupError("Unknown token source.")
    if character.campaign_id == campaign.id:
        return KIND_CHARACTER, character
    if character.npc_campaign_id == campaign.id:
        return KIND_NPC, character
    raise LookupError("Unknown token source.")


def token_defaults(source_kind, obj):
    """Fields of a new token object for a source from ``resolve_source``.

    ``url`` is the token image (or None); the consumer may replace
    ``width``/``height`` with the grid cell size of the map under the drop
    point. A foe token (``plot_foe`` or ``world_foe``) links the foe and starts
    at its full health.
    """
    no_links = {"character_id": None, "foe_id": None, "character_foe_id": None}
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
    elif source_kind in (KIND_CHARACTER, KIND_NPC):
        name = obj.name
        image_url = token_image_url(obj)
        health = character_health(obj)
        links = {**no_links, "character_id": obj.id}
    else:
        raise ValueError(f"Unknown token source kind: {source_kind}")

    controlled_by = []
    # A pet follows its owner's character: the PC's player controls both.
    owner_id = obj.character.created_by_id if source_kind == KIND_PET else None
    if source_kind == KIND_CHARACTER:
        owner_id = obj.created_by_id
    if owner_id is not None:
        controlled_by = [owner_id]

    return {
        "kind": "token",
        "layer": "tokens",
        "name": name,
        "url": image_url,
        "width": TOKEN_SIZE,
        "height": TOKEN_SIZE,
        "controlled_by": controlled_by,
        **links,
        "data": {
            "border": {
                "color": DEFAULT_BORDER_COLORS[source_kind],
                "width": 3,
                "style": "solid",
                "glow": 0,
            },
            "shape": "round",
            "health": health,
        },
    }
