"""Campaign characters, NPCs and foes as token sources for the virtual table.

This is the only module of the table app that knows the campaign and character
models in depth. ``token_sources`` feeds the GM's token picker,
``get_source`` and ``resolve_source`` look up the source of an
``object.create`` message inside the campaign (never outside of it), and ``token_defaults`` returns the fields the server fills in
when it creates the token object.
"""

import uuid

from sorl.thumbnail import get_thumbnail

from apps.campaigns.models import CampaignFoe
from apps.characters.models import Character

KIND_CHARACTER = "character"
KIND_NPC = "npc"
KIND_FOE = "foe"
KIND_ORDER = (KIND_CHARACTER, KIND_NPC, KIND_FOE)

# Square thumbnail cropped around the image's focal point; the client crops it
# round or square with object-fit: cover.
TOKEN_IMAGE_GEOMETRY = "256x256"
TOKEN_SIZE = 100
# The showcase shows the whole image, fitted into this box and never enlarged.
SHOWCASE_IMAGE_GEOMETRY = "1600x1600"

DEFAULT_BORDER_COLORS = {
    KIND_CHARACTER: "#3d8bfd",
    KIND_NPC: "#adb5bd",
    KIND_FOE: "#dc3545",
}


def token_image_url(obj):
    """Thumbnail URL of the model's own image, or None without an image.

    The models' ``get_image_url`` falls back to a silhouette; the table client
    shows its own fallback, so that is not wanted here.
    """
    if not obj.image:
        return None
    return obj.get_image_url(geometry=TOKEN_IMAGE_GEOMETRY)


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
    image_owner = obj.foe if source_kind == KIND_FOE else obj
    return {
        "key": uuid.uuid4().hex,
        "kind": source_kind,
        "name": obj.foe.name if source_kind == KIND_FOE else obj.name,
        "image_url": showcase_image_url(image_owner),
    }


def _foe_health(campaign_foe):
    return {"value": campaign_foe.health, "max": campaign_foe.foe.health}


def _character_health(character):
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
        for character in campaign.character_set.all()
    ]
    sources += [
        _source(KIND_NPC, npc.id, npc.name, token_image_url(npc))
        for npc in campaign.npc_set.all()
    ]
    sources += [
        _source(
            KIND_FOE,
            campaign_foe.id,
            campaign_foe.foe.name,
            token_image_url(campaign_foe.foe),
            health=_foe_health(campaign_foe),
        )
        for campaign_foe in campaign.campaignfoe_set.select_related("foe")
    ]
    sources.sort(key=lambda s: (KIND_ORDER.index(s["kind"]), s["name"].casefold()))
    return sources


def get_source(campaign, kind, source_id):
    """Return the Character or CampaignFoe of a token source of this campaign.

    ``kind`` is ``character`` (a PC of the campaign), ``npc`` (an NPC of the
    campaign) or ``foe`` (a CampaignFoe of the campaign). Raises
    ``LookupError`` for unknown kinds, malformed ids and sources that do not
    belong to the campaign as that kind; it never returns None.
    """
    querysets = {
        KIND_CHARACTER: campaign.character_set.select_related("lineage"),
        KIND_NPC: campaign.npc_set.select_related("lineage"),
        KIND_FOE: campaign.campaignfoe_set.select_related("foe"),
    }
    if kind not in querysets:
        raise LookupError("Unknown token source kind.")
    try:
        return querysets[kind].get(pk=int(source_id))
    except (
        TypeError,
        ValueError,
        Character.DoesNotExist,
        CampaignFoe.DoesNotExist,
    ) as e:
        raise LookupError("Unknown token source.") from e


def resolve_source(campaign, character_id=None, campaign_foe_id=None):
    """Return ``(kind, obj)`` for a token source of this campaign.

    Exactly one id must be given. Raises ``LookupError`` for missing ids,
    malformed ids or sources that do not belong to the campaign.
    """
    if (character_id is None) == (campaign_foe_id is None):
        raise LookupError("Give either character_id or campaign_foe_id.")
    try:
        if campaign_foe_id is not None:
            campaign_foe = campaign.campaignfoe_set.select_related("foe").get(
                pk=int(campaign_foe_id)
            )
            return KIND_FOE, campaign_foe
        character = Character.objects.select_related("lineage").get(
            pk=int(character_id)
        )
    except (
        TypeError,
        ValueError,
        Character.DoesNotExist,
        CampaignFoe.DoesNotExist,
    ) as e:
        raise LookupError("Unknown token source.") from e
    if character.campaign_id == campaign.id:
        return KIND_CHARACTER, character
    if character.npc_campaign_id == campaign.id:
        return KIND_NPC, character
    raise LookupError("Unknown token source.")


def token_defaults(source_kind, obj):
    """Fields of a new token object for a source from ``resolve_source``.

    ``url`` is the token image (or None); the consumer may replace
    ``width``/``height`` with the grid cell size of the map under the drop
    point.
    """
    if source_kind == KIND_FOE:
        name = obj.foe.name
        image_url = token_image_url(obj.foe)
        health = _foe_health(obj)
        links = {"character_id": None, "campaign_foe_id": obj.id}
    elif source_kind in (KIND_CHARACTER, KIND_NPC):
        name = obj.name
        image_url = token_image_url(obj)
        health = _character_health(obj)
        links = {"character_id": obj.id, "campaign_foe_id": None}
    else:
        raise ValueError(f"Unknown token source kind: {source_kind}")

    controlled_by = []
    if source_kind == KIND_CHARACTER and obj.created_by_id is not None:
        controlled_by = [obj.created_by_id]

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
