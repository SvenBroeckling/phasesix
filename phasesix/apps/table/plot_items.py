"""Images and texts from the campaign plot, added to the table.

``plot_listing`` feeds the GM's "From adventure" picker with the plot's
elements, their texts and those of their locations and handouts that have
an image or a description. ``get_plot_addition`` resolves what the picker
asked for; ``create_image``, ``create_note`` and ``create_gminfo`` add it as
a plain image object, a note or GM info (an element's GM notes), placed where
it covers nothing.
"""

import uuid
from collections import defaultdict

from django.core.files.base import ContentFile
from django.db.models import Max, Prefetch
from django.utils.translation import gettext as _
from sorl.thumbnail import get_thumbnail

from apps.plots.models import Handout, Location, Plot, PlotElement
from apps.table import operations, placement
from apps.table.models import TableObject
from apps.table.protocol import (
    GMINFO_DEFAULTS,
    GMINFO_MAX_TEXT,
    GMINFO_SIZE,
    MAX_DATA_BYTES,
)
from apps.table.uploads import prepare_image, save_file

# Longest side of a new image object, like an uploaded image.
MAX_IMAGE_SIDE = 1024
THUMBNAIL_GEOMETRY = "160x100"
NOTE_WIDTH = 360
NOTE_HEIGHTS = (200, 600)
# Roughly what fits in one line and the height of a line of a note, in px.
NOTE_LINE_CHARACTERS = 45
NOTE_LINE_HEIGHT = 22
# Four bytes per character at most, so a note stays below the data limit.
MAX_NOTE_CHARACTERS = MAX_DATA_BYTES // 4 - 256
# The plot items the picker offers, by their ``what``.
ITEM_MODELS = {"location": Location, "handout": Handout}
# The listing's last entry, after the elements: the plot's locations and
# handouts that no element links (``Plot.unassigned_locations``, ...).
UNASSIGNED_ELEMENT_ID = 0
WHATS = (
    "location",
    "handout",
    "location_text",
    "handout_text",
    "gm_notes",
    "player_summary",
)


def campaign_plot(campaign):
    """The campaign's plot; a master plot (``Table.scope``) is its own plot."""
    if isinstance(campaign, Plot):
        return campaign
    return Plot.objects.filter(campaign=campaign).first()


def thumbnail_url(item):
    if not item.image:
        return None
    return get_thumbnail(
        item.image, THUMBNAIL_GEOMETRY, crop=item.get_image_crop(), quality=85
    ).url


def _items(items):
    """The items with an image or a description, for the listing."""
    listed = []
    for item in items:
        has_text = _has_text(item.description)
        if item.image or has_text:
            listed.append(
                {
                    "id": item.id,
                    "name": item.name,
                    "image_url": thumbnail_url(item),
                    "has_text": has_text,
                }
            )
    return listed


def _has_text(text):
    return bool(text and text.strip())


def plot_listing(campaign):
    """The campaign plot's elements in tree order with what they offer, or None.

    Every element is listed, so the tree stays whole; locations and
    handouts only when they have an image or a description. Those no
    element links follow as a last top-level entry, "Not in any scene"
    (``UNASSIGNED_ELEMENT_ID``), when there are any to offer.
    """
    plot = campaign_plot(campaign)
    if plot is None:
        return None
    elements = list(
        plot.plotelement_set.prefetch_related(
            Prefetch("locations", Location.objects.order_by("pk")),
            Prefetch("handouts", Handout.objects.order_by("pk")),
        ).order_by("ordering", "pk")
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
                    "has_gm_notes": _has_text(element.gm_notes),
                    "has_player_summary": _has_text(element.player_summary),
                    "locations": _items(element.locations.all()),
                    "handouts": _items(element.handouts.all()),
                }
            )
            walk(element.id, depth + 1)

    walk(None, 0)
    unassigned = {
        "locations": _items(plot.unassigned_locations().order_by("pk")),
        "handouts": _items(plot.unassigned_handouts().order_by("pk")),
    }
    if unassigned["locations"] or unassigned["handouts"]:
        listing.append(
            {
                "id": UNASSIGNED_ELEMENT_ID,
                "name": str(_("Not in any scene")),
                "depth": 0,
                "has_gm_notes": False,
                "has_player_summary": False,
                **unassigned,
            }
        )
    return {"name": plot.name, "elements": listing}


def get_plot_addition(campaign, element_id, what, item_id=None):
    """What the picker asked for: ``("image", item)``, ``("note", name, text,
    hidden)`` or, for an element's GM notes, ``("gminfo", name, text, True)``.

    Raises ``LookupError`` for an unknown ``what``, malformed ids, elements
    or items outside the campaign's plot and for an image or text that is
    missing.
    """
    if what not in WHATS:
        raise LookupError("Unknown addition.")
    plot = campaign_plot(campaign)
    if plot is None:
        raise LookupError("The campaign has no plot.")
    try:
        element_id = int(element_id)
        element = (
            None
            if element_id == UNASSIGNED_ELEMENT_ID
            else plot.plotelement_set.get(pk=element_id)
        )
    except (TypeError, ValueError, PlotElement.DoesNotExist) as e:
        raise LookupError("Unknown plot element.") from e
    if element is None and what in ("gm_notes", "player_summary"):
        raise LookupError("Unknown plot element.")
    if what == "gm_notes":
        if not _has_text(element.gm_notes):
            raise LookupError("The element has no GM notes.")
        return "gminfo", element.name, element.gm_notes, True
    if what == "player_summary":
        if not _has_text(element.player_summary):
            raise LookupError("The element has no player summary.")
        return "note", element.name, element.player_summary, False
    field = what.removesuffix("_text")
    items = (
        getattr(plot, f"unassigned_{field}s")()
        if element is None
        else getattr(element, f"{field}s")
    )
    try:
        item = items.get(pk=int(item_id))
    except (TypeError, ValueError, ITEM_MODELS[field].DoesNotExist) as e:
        raise LookupError(f"Unknown {field}.") from e
    if what == field:
        if not item.image:
            raise LookupError(f"The {field} has no image.")
        return "image", item
    if not _has_text(item.description):
        raise LookupError(f"The {field} has no description.")
    return "note", item.name, item.description, False


def item_image(item):
    """The item's image through the upload pipeline, as ``prepare_image`` returns it.

    Raises ``OSError`` or ``UploadError`` for a missing or unusable file.
    """
    with item.image.open("rb") as source:
        extension, width, height, content = prepare_image(source)
        # The content may be the source itself, which closes here.
        content.seek(0)
        return extension, width, height, ContentFile(content.read())


def _placed(table, user, kind, name, x, y, width, height, **fields):
    """A new object centred on x/y or the nearest free spot, on top; unsaved."""
    left, top = placement.place_free(
        table, x - width / 2, y - height / 2, width, height
    )
    z = table.tableobject_set.aggregate(top=Max("z"))["top"]
    return TableObject(
        table=table,
        kind=kind,
        name=name[: TableObject._meta.get_field("name").max_length],
        x=left,
        y=top,
        width=width,
        height=height,
        z=0 if z is None else z + 1,
        created_by=user,
        **fields,
    )


def create_image(table, user, name, x, y, image, hidden=False):
    """Create an image object from ``prepare_image``'s result.

    Call inside ``remove_files_on_error()`` and ``transaction.atomic()``.
    """
    extension, image_width, image_height, content = image
    scale = min(1, MAX_IMAGE_SIDE / max(image_width, image_height, 1))
    obj = _placed(
        table,
        user,
        TableObject.KIND_IMAGE,
        name,
        x,
        y,
        image_width * scale,
        image_height * scale,
        hidden=hidden,
    )
    save_file(obj.file, f"{uuid.uuid4().hex}.{extension}", content)
    operations.settle_new_objects(table, [obj])
    return obj


def note_height(text):
    """A height that shows short texts whole and lets long ones scroll."""
    lines = sum(
        max(1, -(-len(line) // NOTE_LINE_CHARACTERS)) for line in text.splitlines()
    )
    low, high = NOTE_HEIGHTS
    return max(low, min(high, 60 + lines * NOTE_LINE_HEIGHT))


def create_note(table, user, name, text, x, y, hidden=False):
    """Create a note with ``text``; call inside ``transaction.atomic()``."""
    text = text.strip()[:MAX_NOTE_CHARACTERS]
    obj = _placed(
        table,
        user,
        TableObject.KIND_NOTE,
        name,
        x,
        y,
        NOTE_WIDTH,
        note_height(text),
        hidden=hidden,
        data={"text": text},
    )
    obj.save()
    operations.settle_new_objects(table, [obj])
    return obj


def create_gminfo(table, user, name, text, x, y):
    """Create GM info with ``text`` (always hidden); call inside
    ``transaction.atomic()``."""
    obj = _placed(
        table,
        user,
        TableObject.KIND_GMINFO,
        name,
        x,
        y,
        GMINFO_SIZE,
        GMINFO_SIZE,
        hidden=True,
        data={**GMINFO_DEFAULTS, "text": text.strip()[:GMINFO_MAX_TEXT]},
    )
    obj.save()
    operations.settle_new_objects(table, [obj])
    return obj
