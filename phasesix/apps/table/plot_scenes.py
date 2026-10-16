"""Scenes from the campaign plot's locations, from an own image, or empty.

``plot_listing`` feeds the GM's scene picker with the plot's elements and
their locations. ``create_scene`` adds a scene (sized to its image, placed
where it covers nothing) and, for a plot element, a hidden token for each of
the element's NPCs and foes inside it, like the starting scene of a new
table.
"""

import uuid
from collections import defaultdict

from django.db.models import Max
from sorl.thumbnail import get_thumbnail

from apps.campaigns.models import CampaignFoe
from apps.plots.models import Location, Plot, PlotElement
from apps.table import placement, sources
from apps.table.defaults import token_object
from apps.table.models import TableObject
from apps.table.uploads import save_file

# Long side of a scene with an image; the short side follows its aspect.
SCENE_LONG_SIDE = 1600
SCENE_SIZE = (1600, 1000)
TOKEN_GAP = 20
TOKEN_MARGIN = 40
THUMBNAIL_GEOMETRY = "160x100"


def campaign_plot(campaign):
    return Plot.objects.filter(campaign=campaign).first()


def _element_npcs(element, campaign):
    """The element's characters that belong to the campaign, as token sources.

    A plot is cloned into its campaign with the NPCs, so other characters
    would only show up through a broken plot; they are left out.
    """
    npcs = []
    for character in element.npc.all():
        if character.npc_campaign_id == campaign.id:
            npcs.append((sources.KIND_NPC, character))
        elif character.campaign_id == campaign.id:
            npcs.append((sources.KIND_CHARACTER, character))
    return npcs


def _thumbnail_url(location):
    if not location.image:
        return None
    return get_thumbnail(
        location.image, THUMBNAIL_GEOMETRY, crop=location.get_image_crop(), quality=85
    ).url


def plot_listing(campaign):
    """The campaign plot's elements in tree order, with their locations, or None."""
    plot = campaign_plot(campaign)
    if plot is None:
        return None
    elements = list(
        plot.plotelement_set.prefetch_related("locations", "npc", "foes").order_by(
            "ordering", "pk"
        )
    )
    children = defaultdict(list)
    for element in elements:
        children[element.parent_id].append(element)
    listing = []

    def walk(parent_id, depth):
        for element in children[parent_id]:
            listing.append(
                {
                    "id": element.id,
                    "name": element.name,
                    "depth": depth,
                    "npc_count": len(_element_npcs(element, campaign)),
                    "foe_count": len(element.foes.all()),
                    "locations": [
                        {
                            "id": location.id,
                            "name": location.name,
                            "image_url": _thumbnail_url(location),
                        }
                        for location in element.locations.all()
                    ],
                }
            )
            walk(element.id, depth + 1)

    walk(None, 0)
    return {"name": plot.name, "elements": listing}


def get_plot_location(campaign, element_id, location_id):
    """The element and location of this campaign's plot named by the ids.

    Raises ``LookupError`` for malformed ids and for elements or locations
    outside the campaign's plot.
    """
    plot = campaign_plot(campaign)
    if plot is None:
        raise LookupError("The campaign has no plot.")
    try:
        element = plot.plotelement_set.prefetch_related("npc", "foes").get(
            pk=int(element_id)
        )
        location = element.locations.get(pk=int(location_id))
    except (TypeError, ValueError, PlotElement.DoesNotExist) as e:
        raise LookupError("Unknown plot element.") from e
    except Location.DoesNotExist as e:
        raise LookupError("Unknown location.") from e
    return element, location


def campaign_foe(campaign, foe):
    """The campaign's CampaignFoe of a rules Foe, created with full health if missing."""
    existing = campaign.campaignfoe_set.filter(foe=foe).order_by("pk").first()
    if existing is not None:
        return existing
    return CampaignFoe.objects.create(campaign=campaign, foe=foe, health=foe.health)


def element_sources(element, campaign):
    """Token sources for every NPC and foe of a plot element (duplicates allowed)."""
    return _element_npcs(element, campaign) + [
        (sources.KIND_FOE, campaign_foe(campaign, foe)) for foe in element.foes.all()
    ]


def create_scene(table, user, name, x, y, image=None, token_sources=()):
    """Create a scene centred on x/y (or the nearest free spot) and its tokens.

    ``image`` is ``prepare_image``'s result or None. ``token_sources`` are
    ``(kind, source)`` pairs, placed as hidden tokens in rows inside the
    scene. Call inside ``remove_files_on_error()`` and ``transaction.atomic()``;
    returns the scene and the tokens.
    """
    if image is not None:
        extension, image_width, image_height, content = image
        scale = SCENE_LONG_SIDE / max(image_width, image_height, 1)
        width, height = image_width * scale, image_height * scale
    else:
        width, height = SCENE_SIZE
    left, top = placement.place_scene(
        table, x - width / 2, y - height / 2, width, height
    )
    z = table.tableobject_set.aggregate(top=Max("z"))["top"]
    z = 0 if z is None else z + 1
    scene = TableObject(
        table=table,
        kind=TableObject.KIND_SCENE,
        name=name[: TableObject._meta.get_field("name").max_length],
        x=left,
        y=top,
        width=width,
        height=height,
        z=z,
        layer=TableObject.LAYER_MAP,
        created_by=user,
    )
    if image is not None:
        save_file(scene.file, f"{uuid.uuid4().hex}.{extension}", content, save=False)
    scene.save()

    step = sources.TOKEN_SIZE + TOKEN_GAP
    columns = max(1, int((width - 2 * TOKEN_MARGIN + TOKEN_GAP) // step))
    tokens = []
    for index, (kind, source) in enumerate(token_sources):
        row, column = divmod(index, columns)
        token, _controlled_by = token_object(
            table,
            user,
            kind,
            source,
            x=left + TOKEN_MARGIN + column * step,
            y=top + TOKEN_MARGIN + row * step,
            hidden=True,
        )
        # Hidden tokens wait for the GM: nobody controls them yet.
        token.z = z + 1 + index
        tokens.append(token)
    TableObject.objects.bulk_create(tokens)
    return scene, tokens
