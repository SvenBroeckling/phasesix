"""The adventure library (Taflor ``LibraryProvider`` ``adventure``, SPEC §8.6): the table's
plot on the table, and images of the table kept in the plot.

``browse`` lists the plot's elements as folders, in tree order. An element offers its GM
notes (GM info, which only the GM sees), its player summary (a note), the images and
descriptions of the locations and handouts it links, and its foes. A foe's entry counts
how many the scene has (``PlotElementFoe.count``): ``add`` gives one token of the foe,
and the core places as many as the GM asks, on the grid and numbered ("Wolf 2"). The
plot's locations, handouts and foes no element links follow in a last folder, "Not in
any scene". A search lists what matches below the folder, without folders.

Entry ids (also what the MCP's ``plot_item`` creator takes from sources.md):

- ``gm_notes:<element>``, ``player_summary:<element>``
- ``location:<element>:<pk>`` and ``handout:<element>:<pk>`` (the image),
  ``location_text:<element>:<pk>`` and ``handout_text:<element>:<pk>`` (the description)
- ``foe:<element>:<foe pk>``

``<element>`` is ``0`` for "Not in any scene". A folder's id and ``path`` are
``scene:<element>``.

``keep_as`` keeps an image or map of the table as a handout or location of the table's
plot (the campaign's, made as a stub if it has none, or the master plot), in no scene, so
players don't see it. The item gets a copy of the picture, and an ``ObjectLink`` records
it (``bridge.link_plot_item``). ``extend_object`` shows the GM what an object was kept as
(``meta.phasesix.plot_item``).
"""

import mimetypes
import os
import uuid
from collections import defaultdict
from functools import partial

from django.core.files import File
from django.db import IntegrityError, transaction
from django.db.models import Prefetch
from django.utils.translation import gettext as _
from sorl.thumbnail import get_thumbnail
from taflor_server import api
from transmeta import get_real_fieldname

from apps.table_phasesix import bridge
from apps.table_phasesix.providers.tokens import table_reader
from apps.table_phasesix.wiki_text import without_wiki_images
from apps.worlds.shown import NO_VIEWER

#: A folder entry (Taflor ``LibraryPicker``): the client opens it with its ``path``.
FOLDER = "folder"
#: The element id of "Not in any scene".
UNASSIGNED = 0
#: The picture of an entry in the picker.
THUMBNAIL_GEOMETRY = "160x100"
#: Taflor's limit of an object's data (``protocol.MAX_DATA_BYTES``); a text of a note or
#: GM info stays below it at four bytes per character.
MAX_DATA_BYTES = 64 * 1024
MAX_TEXT = MAX_DATA_BYTES // 4 - 256
#: A note's width and its heights: short texts show whole, long ones scroll.
NOTE_WIDTH = 360
NOTE_HEIGHTS = (200, 600)
#: Roughly the characters of one line and the height of a line of a note, in px.
NOTE_LINE_CHARACTERS = 45
NOTE_LINE_HEIGHT = 22
#: The most tokens of one entry the core places (``operations.MAX_LIBRARY_COUNT``).
MAX_COUNT = 99
#: A name fits the table object and the handout or location alike.
MAX_NAME = 120
#: What ``keep_as`` keeps: the model of each kind, by app label.
KEEP_MODELS = {"handout": "plots.Handout", "location": "plots.Location"}
#: The table objects a handout or location can be made of: pictures with a file.
KEEP_OBJECTS = (api.KIND_IMAGE, api.KIND_MAP)


def has_text(text):
    return bool(text and text.strip())


def thumbnail_url(item):
    """The picker's picture of a handout, location or wiki page, or None."""
    if not item.image:
        return None
    return get_thumbnail(
        item.image, THUMBNAIL_GEOMETRY, crop=item.get_image_crop(), quality=85
    ).url


def library_entry(entry_id, name, kind, label, icon, **extra):
    """A browse entry: ``kind`` the machine word (``gm_notes``, ``location_text``, ...),
    ``label`` what the GM reads for it, ``icon`` one of Taflor's ``LIBRARY_ICONS``."""
    return {
        "id": entry_id,
        "name": name,
        "kind": kind,
        "label": label,
        "icon": icon,
        **extra,
    }


def note_height(text):
    """A height that shows short texts whole and lets long ones scroll."""
    lines = sum(
        max(1, -(-len(line) // NOTE_LINE_CHARACTERS)) for line in text.splitlines()
    )
    low, high = NOTE_HEIGHTS
    return max(low, min(high, 60 + lines * NOTE_LINE_HEIGHT))


def table_text(text):
    """A plot text for a note or GM info: its wiki links stay, which the table shows as
    links (``PhaseSixHost.note_text``), its gallery images go (``wiki_text``)."""
    return without_wiki_images(text)


def note_spec(name, text):
    """A note with ``text``, as tall as it needs up to a limit."""
    text = text.strip()[:MAX_TEXT]
    return {
        "kind": api.KIND_NOTE,
        "name": name[:MAX_NAME],
        "width": NOTE_WIDTH,
        "height": note_height(text),
        "data": {"text": text},
    }


def gminfo_spec(name, text):
    """GM info with ``text``: only the GM ever sees it."""
    return {
        "kind": api.KIND_GMINFO,
        "name": name[:MAX_NAME],
        "hidden": True,
        "data": {"text": text.strip()[:MAX_TEXT]},
    }


def image_spec(name, image):
    """An image object of the picture ``image`` (a file field); the core runs it through
    its upload checks. Its ``file`` is open and not read into memory: a picture kept from
    a table may be as large as ``TABLE_MAX_UPLOAD_MB``. ``ProtocolError`` when the file
    can't be read."""
    try:
        content = image.storage.open(image.name, "rb")
    except OSError:
        raise api.ProtocolError(_("The image file could not be read.")) from None
    content_type = mimetypes.guess_type(image.name)[0] or "application/octet-stream"
    return {
        "kind": api.KIND_IMAGE,
        "name": name[:MAX_NAME],
        "file": content,
        "content_type": content_type,
    }


def table_plot(scope, create=False):
    """The plot of a table's scope: the master plot (or a plot copy), else the
    campaign's plot. With ``create``, a campaign without one gets a stub plot
    (``Campaign.get_or_create_plot``; a stub made at the same moment by another request
    is taken instead)."""
    from apps.plots.models import Plot

    if scope.plot is not None:
        return scope.plot
    campaign = scope.campaign
    if campaign is None:
        return None
    if not create:
        return Plot.objects.filter(campaign=campaign).order_by("pk").first()
    try:
        with transaction.atomic():
            return campaign.get_or_create_plot()
    except IntegrityError:
        plot = Plot.objects.filter(campaign=campaign).order_by("pk").first()
        if plot is None:
            raise
        return plot


def plot_item_shape(item):
    """``{"kind", "id", "name", "url"}`` of a handout or location: ``keep_as``'s answer
    and ``meta.phasesix.plot_item``. ``url`` is the plot's editor."""
    from apps.plots.models import Handout

    return {
        "kind": "handout" if isinstance(item, Handout) else "location",
        "id": item.pk,
        "name": item.name,
        "url": item.plot.get_editor_url(),
    }


def extend_object(obj, for_gm):
    """``meta.phasesix`` of a kept picture, for the GM: ``{"plot_item": ...}``
    (``plot_item_shape``). Nothing for players and for other objects."""
    if not for_gm or obj.kind not in KEEP_OBJECTS:
        return {}
    item = bridge.kept_plot_item(obj)
    return {} if item is None else {"plot_item": plot_item_shape(item)}


class Element:
    """A folder of the listing: a plot element, or "Not in any scene"."""

    def __init__(self, pk, name, parent_id=None):
        self.pk, self.name, self.parent_id = pk, name, parent_id
        self.gm_notes = self.player_summary = None
        self.locations, self.handouts, self.foes = [], [], []
        self.children = []

    @property
    def id(self):
        return f"scene:{self.pk}"

    def folder(self):
        return {
            "id": self.id,
            "name": self.name,
            "kind": FOLDER,
            "icon": FOLDER,
            "path": self.id,
        }

    def offers(self, query="", reader=NO_VIEWER):
        """The entries of the element itself, in the picker's order; with ``query``
        (folded with ``str.casefold``) only those whose name contains it. Pictures are
        made only for the entries listed; ``reader`` is who sees a foe's picture from its
        wiki page."""
        entries = [
            entry
            for entry in self._offers(reader)
            if not query or query in entry["name"].casefold()
        ]
        for entry in entries:
            picture = entry.pop("picture", None)
            if picture is not None:
                entry["image_url"] = picture()
        return entries

    def _offers(self, reader):
        entries = []
        if has_text(self.gm_notes):
            entries.append(
                library_entry(
                    f"gm_notes:{self.pk}", self.name, "gm_notes", _("GM notes"), "text"
                )
            )
        if has_text(self.player_summary):
            entries.append(
                library_entry(
                    f"player_summary:{self.pk}",
                    self.name,
                    "player_summary",
                    _("Player summary"),
                    "note",
                )
            )
        for field, items, label, text_label in (
            ("location", self.locations, _("Location"), _("Location text")),
            ("handout", self.handouts, _("Handout"), _("Handout text")),
        ):
            for item in items:
                if item.image:
                    entries.append(
                        library_entry(
                            f"{field}:{self.pk}:{item.pk}",
                            item.name,
                            field,
                            label,
                            field,
                            picture=partial(thumbnail_url, item),
                        )
                    )
                if has_text(item.description):
                    entries.append(
                        library_entry(
                            f"{field}_text:{self.pk}:{item.pk}",
                            item.name,
                            f"{field}_text",
                            text_label,
                            "note",
                        )
                    )
        for foe, count in self.foes:
            entries.append(
                library_entry(
                    f"foe:{self.pk}:{foe.pk}",
                    foe.name,
                    "foe",
                    _("Foe"),
                    "foe",
                    picture=partial(
                        foe.get_image_url, geometry=THUMBNAIL_GEOMETRY, viewer=reader
                    ),
                    count=min(max(count, 1), MAX_COUNT),
                )
            )
        return entries

    def has_offers(self):
        """Whether ``offers`` lists anything (without making thumbnails)."""
        return (
            has_text(self.gm_notes)
            or has_text(self.player_summary)
            or bool(self.foes)
            or any(
                item.image or has_text(item.description)
                for item in (*self.locations, *self.handouts)
            )
        )

    def walk(self):
        """The element and every element below it, in tree order."""
        yield self
        for child in self.children:
            yield from child.walk()


def plot_tree(plot):
    """``{element id: Element}`` of ``plot``, top-level elements under ``None``: its
    elements in tree order with their links in the order they were made (as the
    campaign plot's chips show them), and "Not in any scene" when it has something to
    offer. A handful of queries, whatever the size of the plot."""
    from apps.plots.models import (
        PlotElementFoe,
        PlotElementHandout,
        PlotElementLocation,
    )

    records = list(
        plot.plotelement_set.prefetch_related(
            Prefetch(
                "plotelementlocation_set",
                PlotElementLocation.objects.select_related("location").order_by("pk"),
            ),
            Prefetch(
                "plotelementhandout_set",
                PlotElementHandout.objects.select_related("handout").order_by("pk"),
            ),
            Prefetch(
                "plotelementfoe_set",
                PlotElementFoe.objects.select_related("foe__wiki_page__world").order_by(
                    "pk"
                ),
            ),
        ).order_by("ordering", "pk")
    )
    root = Element(None, plot.name)
    elements = {None: root}
    for record in records:
        element = Element(record.pk, record.name, record.parent_id)
        element.gm_notes, element.player_summary = (
            record.gm_notes,
            record.player_summary,
        )
        element.locations = [
            link.location for link in record.plotelementlocation_set.all()
        ]
        element.handouts = [
            link.handout for link in record.plotelementhandout_set.all()
        ]
        element.foes = [
            (link.foe, link.count) for link in record.plotelementfoe_set.all()
        ]
        elements[record.pk] = element
    children = defaultdict(list)
    for record in records:
        parent = record.parent_id if record.parent_id in elements else None
        children[parent].append(elements[record.pk])
    for pk, element in elements.items():
        element.children = children[pk]
    unassigned = Element(UNASSIGNED, _("Not in any scene"))
    unassigned.locations = list(plot.unassigned_locations().order_by("pk"))
    unassigned.handouts = list(plot.unassigned_handouts().order_by("pk"))
    unassigned.foes = [
        (foe, 1)
        for foe in plot.unassigned_foes()
        .select_related("wiki_page__world")
        .order_by(get_real_fieldname("name"), "pk")
    ]
    if unassigned.has_offers():
        root.children.append(unassigned)
        elements[UNASSIGNED] = unassigned
    return elements


def parse_entry(entry_id):
    """``(what, element pk, item pk or None)`` of an entry id; ``LookupError`` for a
    malformed one."""
    parts = str(entry_id).split(":")
    what = parts[0]
    count = 2 if what in ("gm_notes", "player_summary") else 3
    if len(parts) != count or not all(
        part.isascii() and part.isdigit() for part in parts[1:]
    ):
        raise LookupError(entry_id)
    numbers = [int(part) for part in parts[1:]]
    return what, numbers[0], numbers[1] if count == 3 else None


class AdventureLibrary:
    """The table's plot as a library (module docstring)."""

    id = "adventure"

    @property
    def label(self):
        return _("Adventure")

    @property
    def keep_kinds(self):
        return [
            {"kind": "handout", "label": _("handout"), "objects": list(KEEP_OBJECTS)},
            {"kind": "location", "label": _("location"), "objects": list(KEEP_OBJECTS)},
        ]

    def browse(self, table, user, query, path):
        scope = bridge.scope_of(table)
        plot = table_plot(scope)
        if plot is None:
            return []
        reader = table_reader(scope)
        elements = plot_tree(plot)
        folder = self._folder(elements, path)
        if folder is None:
            return []
        query = (query or "").strip().casefold()
        if query:
            return [
                entry
                for element in folder.walk()
                for entry in element.offers(query, reader)
            ]
        entries = [child.folder() for child in folder.children]
        return entries + folder.offers(reader=reader)

    @staticmethod
    def _folder(elements, path):
        if not path:
            return elements[None]
        what, _sep, pk = str(path).partition(":")
        if what != "scene" or not pk.isascii() or not pk.isdigit():
            return None
        return elements.get(int(pk))

    def add(self, table, user, entry_id, at):
        """The objects of ``entry_id``; ``user`` isn't needed (the MCP sizes an entry
        without one). ``LookupError`` for an entry the table's plot doesn't offer."""
        what, element_pk, item_pk = parse_entry(entry_id)
        plot = table_plot(bridge.scope_of(table))
        if plot is None:
            raise LookupError(entry_id)
        element = self._element(plot, element_pk)
        if what in ("gm_notes", "player_summary"):
            if element is None or not has_text(getattr(element, what)):
                raise LookupError(entry_id)
            text = table_text(getattr(element, what))
            if what == "gm_notes":
                return [gminfo_spec(element.name, text)]
            return [note_spec(element.name, text)]
        if what == "foe":
            return [self._foe(plot, element, element_pk, item_pk, entry_id)]
        field = what.removesuffix("_text")
        if field not in KEEP_MODELS:
            raise LookupError(entry_id)
        items = (
            getattr(plot, f"unassigned_{field}s")()
            if element_pk == UNASSIGNED
            else getattr(element, f"{field}s").all()
            if element is not None
            else None
        )
        item = None if items is None else items.filter(pk=item_pk).first()
        if item is None:
            raise LookupError(entry_id)
        if what == field:
            if not item.image:
                raise LookupError(entry_id)
            return [image_spec(item.name, item.image)]
        if not has_text(item.description):
            raise LookupError(entry_id)
        return [note_spec(item.name, table_text(item.description))]

    @staticmethod
    def _element(plot, pk):
        if pk == UNASSIGNED:
            return None
        return plot.plotelement_set.filter(pk=pk).first()

    @staticmethod
    def _foe(plot, element, element_pk, foe_pk, entry_id):
        """One token of a scene's foe (or a plot's foe in no scene): the core places
        the entry's count of it."""
        from apps.plots.models import PlotElementFoe

        if element_pk == UNASSIGNED:
            found = plot.unassigned_foes().filter(pk=foe_pk).exists()
        else:
            found = (
                element is not None
                and PlotElementFoe.objects.filter(
                    plotelement=element, foe_id=foe_pk
                ).exists()
            )
        if not found:
            raise LookupError(entry_id)
        return {
            "kind": api.KIND_TOKEN,
            "source": bridge.source_ref("foe", foe_pk).as_dict(),
        }

    def kept(self, table, object_ids):
        """What was kept of the table's objects ``object_ids`` (text ids), for the GM's
        page after a reload: ``{object id: plot_item_shape}`` of the pictures kept as a
        handout or location, as ``keep_as`` answered. Ids of another table count for
        nothing. One query, however many pictures were kept."""
        wanted = {str(object_id) for object_id in object_ids}
        items = bridge.plot_items_on(
            table, related=("handout__plot__campaign", "location__plot__campaign")
        )
        return {
            str(pk): plot_item_shape(item)
            for pk, item in items.items()
            if str(pk) in wanted
        }

    def keep_as(self, table, user, obj, kind, name):
        """Keep the picture ``obj`` as a handout or location (``kind``) named ``name``
        (the object's own name without one) in the table's plot, in no scene, and return
        it (``plot_item_shape``). None for another kind.

        Refuses (``api.KeepRefused``) an object that is no image or map with a file, a
        name that is empty or too long, a table of no campaign or plot and a picture it
        can't read; ``api.AlreadyKept`` for an object kept before, also by a keep that
        ran at the same moment (the table's lock orders them). Its file is stored with
        ``api.save_file``, so it goes when the caller's transaction rolls back.
        """
        from django.apps import apps

        label = KEEP_MODELS.get(kind)
        if label is None:
            return None
        name = (name or "").strip() or (obj.name or "").strip()
        if not name:
            raise api.KeepRefused(_("Give it a name."))
        if len(name) > MAX_NAME:
            raise api.KeepRefused(
                _("The name may have at most %(count)d characters.")
                % {"count": MAX_NAME}
            )
        if obj.kind not in KEEP_OBJECTS or not obj.file:
            raise api.KeepRefused(
                _("Only images can be kept as a handout or location.")
            )
        scope = bridge.scope_of(table)
        if not scope.exists:
            raise api.KeepRefused(_("This table belongs to no campaign or plot."))
        with api.remove_files_on_error(), transaction.atomic():
            # The table's lock: a second keep of the object (a double click) waits
            # here and then finds the first one's link.
            api.table_lock(table)
            existing = bridge.plot_item_of(obj)
            if existing is not None:
                raise api.AlreadyKept(plot_item_shape(existing))
            plot = table_plot(scope, create=True)
            item = apps.get_model(label)(plot=plot, name=name, description="")
            # Not named after the object: players know its id from when they saw it, and
            # the media folder asks nobody for permission.
            extension = os.path.splitext(obj.file.name)[1].lower()
            try:
                with obj.file.open("rb") as source:
                    api.save_file(
                        item.image,
                        f"{uuid.uuid4().hex}{extension}",
                        File(source),
                        save=False,
                    )
            except OSError:
                raise api.KeepRefused(_("The image file could not be read.")) from None
            item.save()
            bridge.link_plot_item(obj, item)
        return plot_item_shape(item)
