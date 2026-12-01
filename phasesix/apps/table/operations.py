"""The game master's changes to a table, shared by the socket, the views and the MCP.

Every function validates its input with the cleaning functions of the table
protocol, saves and broadcasts the change to the open table sockets, so an
open table updates live whoever made the change. They are synchronous; call
them from a request, a sync consumer or the MCP (see "Transactions").

The caller decides who acts: these functions act as the game master
``user`` of ``table`` and check no role. Check it first with
``require_gm(table, user)`` (the socket fixes the role at connect).

Transactions: the broadcasts and the deletion of files wait until the
transaction commits (``after_commit``), so open tables never show a change
that is rolled back. Callers that run an operation inside their own
transaction wrap it in ``uploads.remove_files_on_error()`` (outside
``transaction.atomic()``), so the files an operation stored are removed
again when the transaction fails later. Outside a transaction (the socket,
the views) everything happens at once.

Errors: ``ProtocolError`` for invalid input (its message is translated and
meant for the user), ``UploadError`` for unusable files, ``ValidationError``
for an invalid table name.

- ``create_campaign_table(campaign, user, name)``: a new campaign table with
  its starting layout (``TableCreateView``).
- ``create_master_table(plot, name)``: a new, empty table of a master plot
  (``MasterTableCreateView``).
- ``update_table(table, patch)``: name, cloth, battlemap defaults, start view
  and the other ``table.update`` settings (``table_settings``).
- ``get_object(table, object_id)``: one object of the table.
- ``create_object(table, user, kind, values)``: an ``object.create`` message
  without its ``type``: a note, token (from ``character_id``,
  ``character_foe_id`` or ``foe_id``), map, measure, prop, path, marker, GM
  info or die, centred on ``x``/``y`` where the kind is (tokens, props, GM
  info, dice), on top of everything unless ``z`` is given.
- ``create_file_object(table, user, content, content_type, x, y, ...)``: an
  image, map, audio or video object from an uploaded file or bytes, centred on
  ``x``/``y`` (``TableUploadView``); the MCP adds size, layer, lock and grid.
- ``update_object(table, object_id, patch)``: an ``object.update`` patch
  (a pet token's health goes to its companion, ``write_pet_health``);
  tokens on a changed battlemap move with it.
- ``change_die(table, object_id, value)``: a die set to ``value``, or rolled
  with ``roll=True`` (``die.set``, ``die.roll``).
- ``delete_object(table, obj)``: the object, its file and its place in combat.
- ``reset_fog(table, obj)``: a battlemap's fog of war explored afresh.
- ``remove_battlemap(table, obj)``: a battlemap made a plain image again.

Fog of war (``fog.py``): creating or moving a player character's token
reveals the fog under it (``reveal_for_token``, after the commit), and a map
whose fog is switched on or whose range grows reveals around the tokens on
it. Every change keeps ``TableObject.fogged`` up to date for the objects it
touched and tells the players about those that went into or came out of the
fog (``broadcast_fog_changes``). Objects made outside these functions go
through ``settle_new_objects``. Each of these transactions takes the table's
fog lock (``fog.lock``) first, so they happen one after the other per table.

The socket passes its players' rules through the ``fields``, ``check`` and
``include_hidden`` arguments of ``create_object`` and ``update_object``;
leave them at their defaults for the game master.
"""

import copy
import functools
import uuid

from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.core.files.base import ContentFile
from django.db import transaction
from django.db.models import Max, Min
from django.utils.translation import gettext as _

from apps.characters.models import CharacterFoe
from apps.table import combat, dice, fog, props, protocol, sources, table_settings
from apps.table.defaults import default_grid, seed_default_table
from apps.table.models import PLOT_ITEM_RELATED, Combatant, Table, TableObject
from apps.table.protocol import ProtocolError
from apps.table.uploads import (
    MEDIA_EXTENSIONS,
    UploadError,
    media_matches_type,
    prepare_image,
    remove_files_on_error,
    save_file,
)

# Uploaded images are shown at most this many px on their longest side.
MAX_IMAGE_SIDE = 1024
# The size audio and video players start with.
# The fields ``create_file_object`` takes besides the file's own.
FILE_FIELDS = ("width", "height", "rotation", "layer", "locked", "data")
DEFAULT_SIZES = {
    TableObject.KIND_VIDEO: (480, 270),
    TableObject.KIND_AUDIO: (320, 112),
}


def after_commit(func, *args, **kwargs):
    """Call ``func`` once the current transaction commits; at once without one."""
    transaction.on_commit(functools.partial(func, *args, **kwargs))


def require_gm(table, user):
    """Raise ``PermissionDenied`` unless ``user`` is the table's game master."""
    if not table.is_gm(user):
        raise PermissionDenied


def _new_table(name, **fields):
    table = Table(name=name, **fields)
    table.full_clean()
    table.save()
    return table


def create_campaign_table(campaign, user, name):
    """A new table of ``campaign``, seeded with its starting layout."""
    with remove_files_on_error(), transaction.atomic():
        table = _new_table(name, campaign=campaign)
        seed_default_table(table, user)
    return table


def create_master_table(plot, name):
    """A new, empty table of the master ``plot``."""
    return _new_table(name, plot=plot)


def update_table(table, patch):
    """Apply a ``table.update`` patch and tell everyone; return the saved table."""
    with transaction.atomic():
        table = Table.objects.select_for_update().get(pk=table.pk)
        cleaned = table_settings.clean_table_patch(table, patch)
        table_settings.apply_table_patch(table, cleaned)
    after_commit(table_settings.broadcast_table, table)
    return table


def get_object(table, object_id, queryset=None, include_hidden=True):
    """The object ``object_id`` (a UUID or its text) of ``table``.

    Without ``include_hidden`` an object hidden from players (hidden or in
    unexplored fog) is unknown, as for players.
    """
    try:
        object_id = uuid.UUID(str(object_id))
    except ValueError:
        raise ProtocolError(_("unknown object")) from None
    queryset = queryset if queryset is not None else TableObject.objects.all()
    queryset = queryset.filter(table=table, pk=object_id)
    if not include_hidden:
        queryset = queryset.visible_to_players()
    obj = queryset.select_related(
        "table",
        "character",
        "foe",
        "character_foe__foe",
        "character_foe__character",
        "character_vehicle__vehicle",
        "character_vehicle__character",
        *PLOT_ITEM_RELATED,
    ).first()
    if obj is None:
        raise ProtocolError(_("unknown object"))
    return obj


def marker_patch(patch):
    """A new marker: never linked to a token source, its group and style
    checked, its box valid for its group (``protocol.marker_box``). Its
    colour is the creator's, set by the caller (``check``)."""
    if any(patch.get(link) is not None for link in protocol.SOURCE_LINKS):
        raise ProtocolError(_("markers cannot link to token sources"))
    patch["data"] = protocol.marker_data({}, patch.get("data", {}))
    defaults = {
        "x": 0,
        "y": 0,
        "rotation": 0,
        **protocol.CREATE_DEFAULTS[TableObject.KIND_MARKER],
    }
    return protocol.marker_box(defaults, patch, patch["data"]["group"])


def gminfo_patch(patch):
    """New GM info: hidden whatever the patch says, on the objects layer,
    without controllers or token sources, its data checked and completed
    (``protocol.gminfo_data``) and its box ``GMINFO_SIZE`` square, centred on
    ``x``/``y`` (its anchor)."""
    if any(patch.get(link) is not None for link in protocol.SOURCE_LINKS):
        raise ProtocolError(_("GM info cannot link to token sources"))
    check_gminfo_fields(patch)
    patch["hidden"] = True
    patch["data"] = protocol.gminfo_data(None, patch.get("data", {}))
    size = protocol.GMINFO_SIZE
    x, y = patch.get("x", 0.0), patch.get("y", 0.0)
    patch.update(
        x=protocol.clamp(round(x - size / 2, 2)),
        y=protocol.clamp(round(y - size / 2, 2)),
        width=size,
        height=size,
        rotation=0,
    )
    return patch


def die_patch(patch, skin):
    """A new die: never linked to a token source, its data checked and
    completed in ``skin``, its creator's dice skin (``protocol.die_data``),
    centred on ``x``/``y`` (the drop point) at ``protocol.DIE_SIZE`` unless
    the patch names a size."""
    if any(patch.get(link) is not None for link in protocol.SOURCE_LINKS):
        raise ProtocolError(_("dice cannot link to token sources"))
    patch["data"] = protocol.die_data(None, patch.get("data", {}), default_skin=skin)
    width = patch.get("width", patch.get("height", protocol.DIE_SIZE))
    height = patch.get("height", width)
    x, y = patch.get("x", 0.0), patch.get("y", 0.0)
    patch.update(
        x=protocol.clamp(round(x - width / 2, 2)),
        y=protocol.clamp(round(y - height / 2, 2)),
        width=width,
        height=height,
    )
    return patch


def check_gminfo_fields(patch):
    """Refuse what GM info can't be: on another layer than the objects layer,
    or controlled by anyone. ``hidden: false`` is refused by updates only
    (``clean_object_patch``); a new one is hidden anyway."""
    if patch.get("layer", TableObject.LAYER_OBJECTS) != TableObject.LAYER_OBJECTS:
        raise ProtocolError(_("GM info lies on the objects layer"))
    if patch.get("controlled_by"):
        raise ProtocolError(_("GM info has no controllers"))
    patch.pop("controlled_by", None)


def next_z(table):
    """The ``z`` that puts a new object on top of everything."""
    top = table.tableobject_set.aggregate(top=Max("z"))["top"]
    return 0 if top is None else top + 1


def create_object(
    table,
    user,
    kind,
    values,
    *,
    fields=protocol.CREATE_FIELDS,
    check=None,
    die_skin=None,
):
    """Create an object of ``kind`` from ``values`` and broadcast it.

    ``values`` are the fields of an ``object.create`` message (without
    ``type``, ``kind`` and ``request``), cleaned to ``fields``. ``check``,
    called with the completed values inside the transaction, may refuse
    them or add ``controlled_by``. ``die_skin`` is the skin a new die gets
    unless ``values`` name one; without it, ``user``'s dice skin is read.
    Returns the saved object.
    """
    if kind not in protocol.CREATE_KINDS:
        raise ProtocolError(_("unknown kind"))
    patch = protocol.clean_patch(table, values, fields)
    if patch.get("foe_id") is not None and kind != TableObject.KIND_TOKEN:
        raise ProtocolError(_("only tokens are made from plot foes"))
    with transaction.atomic():
        fog.lock(table)
        if kind == TableObject.KIND_TOKEN:
            patch = token_patch(table, patch)
        if kind == TableObject.KIND_MEASURE:
            patch = measure_patch(patch)
        if kind == TableObject.KIND_PROP:
            patch = prop_patch(table, patch)
        if kind == TableObject.KIND_PATH:
            patch["data"] = protocol.path_data({}, patch.get("data", {}))
        if kind == TableObject.KIND_NOTE and "data" in patch:
            patch["data"] = protocol.note_data(patch["data"])
        if kind == TableObject.KIND_MARKER:
            patch = marker_patch(patch)
        if kind == TableObject.KIND_GMINFO:
            patch = gminfo_patch(patch)
        if kind == TableObject.KIND_DIE:
            patch = die_patch(patch, die_skin or dice.die_skin(user))
        if check is not None:
            check(patch)
        # Saved through apply_patch, which also bounds the size of data.
        related = {"data": patch.pop("data", {})}
        if "controlled_by" in patch:
            related["controlled_by"] = patch.pop("controlled_by")
        if "z" not in patch:
            patch["z"] = next_z(table)
        obj = TableObject(
            table=table,
            kind=kind,
            created_by=user,
            **{**protocol.CREATE_DEFAULTS[kind], **patch},
        )
        protocol.apply_patch(obj, related)
        settle_new_objects(table, [obj])
    after_commit(protocol.broadcast_upserted, obj, was_hidden=True)
    if fog.reveals(obj):
        after_commit(reveal_for_token, obj)
    return obj


def measure_patch(patch):
    """Complete a new measure: checked data on the objects layer."""
    if patch.get("layer", TableObject.LAYER_OBJECTS) != TableObject.LAYER_OBJECTS:
        raise ProtocolError(_("measures lie on the objects layer"))
    patch["data"] = protocol.measure_data({}, patch.get("data", {}))
    return patch


def prop_patch(table, patch):
    """Complete a new prop (GM only): a prop of this campaign, centred on x/y.

    The box is square, ``size`` metres on the grid under the drop point
    (see ``props.box_size``) unless the message names a size; the name
    is the prop's.
    """
    data = props.prop_data(table, {}, patch.get("data", {}))
    prop = props.available_prop(table, data.get("prop"))
    x, y = patch.get("x", 0.0), patch.get("y", 0.0)
    if "width" not in patch and "height" not in patch:
        patch["width"] = patch["height"] = props.box_size(table, prop, x, y)
    width = patch.get("width", patch.get("height"))
    height = patch.get("height", width)
    patch["width"], patch["height"] = width, height
    patch["x"], patch["y"] = x - width / 2, y - height / 2
    patch.setdefault("name", prop.name)
    patch["data"] = data
    return patch


def token_patch(table, patch):
    """Fill a token from its campaign source and centre it on x/y.

    The client sends the drop point. The token takes the cell size of the
    topmost gridded map under that point (else the default size), unless
    the message names a size itself. Other fields of the message win over
    the source's defaults; its data is merged over the default data.

    A foe (``foe_id``, a plot foe or another foe in the campaign's scope)
    token starts at the foe's full health and keeps its own health from
    then on. A pet token (``character_foe_id``) always starts with its
    companion's health, whatever the message's data says (a pasted copy or
    an undone delete of an older state): the companion's is the pet's only
    health (``write_pet_health``).

    ``plot_items.place_scene_foe`` (place N of a scene's foes) builds its
    tokens without this and ``protocol.apply_patch``, from
    ``sources.token_defaults`` and one ``bulk_create``: a change to how a
    token is made here (or in ``apply_patch`` and ``create_object``) has
    to be made there too.
    """
    defaults = {}
    links = protocol.SOURCE_LINKS
    if any(patch.get(field) for field in links):
        try:
            source_kind, source = sources.resolve_source(
                table.scope,
                **{field: patch.get(field) for field in links},
            )
        except LookupError:
            raise ProtocolError(_("unknown token source")) from None
        defaults = sources.token_defaults(source_kind, source, table)
        defaults.pop("kind")
        defaults.pop("url")
    x, y = patch.get("x", 0.0), patch.get("y", 0.0)
    snapped = None
    if "width" not in patch and "height" not in patch:
        # A vehicle spans a rectangle of cells (``sources.vehicle_footprint``),
        # every other source one cell.
        across, down = (
            max(1, round(defaults.get(side, sources.TOKEN_SIZE) / sources.TOKEN_SIZE))
            for side in ("width", "height")
        )
        cell = protocol.grid_cell_at(table, x, y)
        patch["width"] = (cell or sources.TOKEN_SIZE) * across
        patch["height"] = (cell or sources.TOKEN_SIZE) * down
        if cell and max(across, down) > 1:
            # The client snaps a drop into one cell; a bigger token lines up
            # with the grid lines instead, as a moved one does.
            snapped = protocol.snap_drop(table, x, y, patch["width"], patch["height"])
    width = patch.get("width", defaults.get("width", sources.TOKEN_SIZE))
    height = patch.get("height", defaults.get("height", sources.TOKEN_SIZE))
    default_data = defaults.pop("data", {})
    data = {**default_data, **patch.pop("data", {})}
    if "health" in default_data and patch.get("character_foe_id"):
        data["health"] = default_data["health"]
    patch = {**defaults, **patch, "data": data}
    patch["x"], patch["y"] = snapped or (x - width / 2, y - height / 2)
    return patch


def max_upload_bytes():
    return settings.TABLE_MAX_UPLOAD_MB * 1024 * 1024


def create_file_object(
    table,
    user,
    content,
    content_type,
    x,
    y,
    name="",
    kind=None,
    hidden=False,
    fields=None,
    keep_as=None,
):
    """Create an image, map, audio or video object from a file and broadcast it.

    ``content`` is a file (an upload, a ``ContentFile``) or bytes, checked
    like an upload: images go through ``prepare_image`` and are shown at
    most ``MAX_IMAGE_SIDE`` px, media must match ``content_type``. An image
    becomes a map with ``kind="map"``: on the map layer, with the table's
    default grid. ``fields`` are more of the object's ``FILE_FIELDS``,
    cleaned like an ``object.update``: ``width``/``height`` replace the size
    (``rotation`` turns the object),
    ``layer`` and ``locked`` the kind's, and ``data`` is merged over the
    kind's data (a map's grid, media playback). The object is centred on
    ``x``/``y`` and put on top. The stored name never comes from the caller,
    so the file is always served with the type that was checked here.

    ``keep_as`` (``"handout"`` or ``"location"``, ``plot_items.KEEP_AS``)
    also keeps an image or map as that item of the table's plot, named
    ``name`` (``plot_items.create_plot_item``), in the same transaction: a
    ``PlotItemError`` leaves neither the object nor the item. Audio and
    video ignore it; the caller tells them apart by the object's kind.
    """
    if isinstance(content, bytes):
        content = ContentFile(content)
    if content.size > max_upload_bytes():
        raise UploadError(
            _("The file is larger than %(size)s MB.")
            % {"size": settings.TABLE_MAX_UPLOAD_MB}
        )
    position = protocol.clean_patch(table, {"x": x, "y": y}, ("x", "y"))
    x, y = position["x"], position["y"]
    content_type = (content_type or "").split(";")[0].strip().lower()
    if kind not in (None, TableObject.KIND_IMAGE, TableObject.KIND_MAP):
        raise ProtocolError(_("unknown kind"))
    extra = protocol.clean_patch(table, fields or {}, FILE_FIELDS)
    fields = {}
    if content_type.startswith("image/"):
        extension, width, height, content = prepare_image(content)
        scale = min(1, MAX_IMAGE_SIDE / max(width, height, 1))
        width, height = width * scale, height * scale
        if kind == TableObject.KIND_MAP:
            fields = {
                "layer": TableObject.LAYER_MAP,
                "data": {"grid": default_grid(table)},
            }
        kind = kind or TableObject.KIND_IMAGE
    elif kind is not None:
        raise UploadError(_("Only images can be maps."))
    elif content_type in MEDIA_EXTENSIONS:
        if not media_matches_type(content, content_type):
            raise UploadError(_("The file content does not match its type."))
        kind = content_type.split("/")[0]
        extension = MEDIA_EXTENSIONS[content_type]
        width, height = DEFAULT_SIZES[kind]
        fields = {"data": {"playback": protocol.default_playback()}}
    else:
        raise UploadError(_("Only images, videos and audio files are allowed."))

    data = {**fields.pop("data", {}), **extra.pop("data", {})}
    width = extra.pop("width", width)
    height = extra.pop("height", height)
    with remove_files_on_error(), transaction.atomic():
        fog.lock(table)
        obj = TableObject(
            table=table,
            kind=kind,
            name=name[: TableObject._meta.get_field("name").max_length],
            x=x - width / 2,
            y=y - height / 2,
            width=width,
            height=height,
            z=next_z(table),
            hidden=hidden,
            created_by=user,
            **{**fields, **extra},
        )
        save_file(obj.file, f"{uuid.uuid4().hex}.{extension}", content, save=False)
        # Saved through apply_patch, which also bounds the size of data.
        protocol.apply_patch(obj, {"data": data})
        settle_new_objects(table, [obj])
        if keep_as is not None and kind in (
            TableObject.KIND_IMAGE,
            TableObject.KIND_MAP,
        ):
            from apps.table.plot_items import create_plot_item

            create_plot_item(obj, keep_as, name)
    after_commit(protocol.broadcast_upserted, obj, was_hidden=True)
    return obj


def is_pet_health_change(obj, patch):
    """Whether ``patch`` (cleaned) sets the health of ``obj``, a pet token."""
    data = patch.get("data")
    return (
        obj.kind == TableObject.KIND_TOKEN
        and obj.character_foe_id is not None
        and isinstance(data, dict)
        and "health" in data
    )


def write_pet_health(obj, patch):
    """Write the health a patch gives ``obj``, a pet token, to its companion.

    A pet's health is its companion's (``CharacterFoe.health``): token,
    pet panel and character sheet show the same. Called inside the update's
    transaction, after the token's row; the companion's row is locked as the
    protection endpoints lock it. ``data.health.value`` (a whole number) is
    kept within 0 and the companion's ``max_health``; a ``max`` the client
    sends is ignored (the companion's stays), and the boost is left as it
    is. Anything else (no number) changes nothing. The token's own
    ``data.health`` in the patch becomes the companion's value, and its
    ``protection_used`` the companion's too (a token placed before tokens
    carried it lacks it), so the mirror (``signals.sync_token_health``)
    finds this token up to date and sends only the pet's other tokens
    again. A patch that sets no health costs nothing; neither does a token
    that is no pet's.

    Only while the companion's character plays in the campaign of the
    token's table (``sources.PET_PLAYS_HERE``, as for the pet's panel and
    its endpoints): once it has left, the old table's game master may no
    longer change it, and the whole update is refused with a
    ``ProtocolError``.
    """
    if not is_pet_health_change(obj, patch):
        return
    pet = CharacterFoe.objects.select_for_update().get(pk=obj.character_foe_id)
    if not TableObject.objects.filter(sources.PET_PLAYS_HERE, pk=obj.pk).exists():
        raise ProtocolError(_("This companion can't be used here any more."))
    health = patch["data"]["health"]
    value = health.get("value") if isinstance(health, dict) else None
    if isinstance(value, int) and not isinstance(value, bool):
        value = min(max(value, 0), max(pet.max_health, 0))
        if value != pet.health:
            pet.health = value
            pet.save(update_fields=["health"])
    patch["data"] = {
        **patch["data"],
        "health": sources.pet_health(pet),
        "protection_used": sources.pet_protection_used(pet),
    }


def update_object(
    table,
    object_id,
    patch,
    *,
    fields=protocol.GM_FIELDS,
    check=None,
    include_hidden=True,
    by=None,
    fling=None,
    roll_check=None,
):
    """Apply an ``object.update`` patch and broadcast the change.

    ``fields`` are the fields the patch may change, or a function of the
    object returning them (it may refuse the object); ``check(obj, patch)``
    sees the cleaned patch before it is applied. Without ``include_hidden``
    objects hidden from players are unknown and stay where they are. Tokens
    on a battlemap move, turn and scale with it, keeping their cells. A player
    character's token that moves (or shows up) reveals fog, a map whose fog
    is switched on or whose range grows reveals around its tokens, and the
    objects the change moved into or out of the fog are told so. ``by`` is the
    id of the user who made the change, sent along with the object and with
    the tokens it carried. Returns the object and the tokens it carried.

    ``fling`` (from ``protocol.clean_fling``) makes it a toss: only a die or
    3D object, a patch of ``x``, ``y`` and ``rotation`` only
    (``protocol.check_fling``), and the upsert carries ``fling: {ms}``. With
    ``roll`` the die is rolled in the same transaction, after
    ``roll_check(obj)`` allowed it (it refuses the whole toss), like
    ``change_die``: the upsert also carries ``die: {action: "roll", value}``.
    """
    die = None
    with transaction.atomic():
        # First, before the object's row: see fog.lock.
        fog.lock(table)
        # Lock only the object row: PostgreSQL refuses FOR UPDATE on the
        # nullable side of the outer joins select_related adds.
        locked = TableObject.objects.select_for_update(of=("self",))
        obj = get_object(table, object_id, locked, include_hidden)
        allowed = fields(obj) if callable(fields) else fields
        if fling is not None:
            protocol.check_fling(obj, patch, fling)
        patch = clean_object_patch(table, obj, patch, allowed)
        if check is not None:
            check(obj, patch)
        write_pet_health(obj, patch)
        if fling is not None and fling["roll"]:
            if roll_check is not None:
                roll_check(obj)
            value = dice.roll_die(protocol.die_sides(obj.data))
            # apply_patch merges it into the stored data.
            patch["data"] = {"value": value}
            die = {"action": protocol.DIE_ROLL, "value": value}
        was_hidden = obj.hidden_from_players
        # apply_patch takes controlled_by out of the patch.
        controllers_changed = "controlled_by" in patch
        # apply_patch replaces data instead of changing it, so the copy
        # keeps the old grid.
        before = copy.copy(obj)
        protocol.apply_patch(obj, patch)
        carried = []
        if protocol.battlemap_changed(before, obj):
            carried = protocol.carry_tokens_on(
                obj, before, include_hidden=include_hidden
            )
        carried_hidden = {token.pk: token.hidden_from_players for token in carried}
        # After the carry, so the tokens stand where they end up.
        reveal_on_map(before, obj)
        changes = refresh_fog(table, before, obj, controllers_changed)
        for token in carried:
            token.fogged = changes.get(token.pk, token.fogged)
    after_commit(
        protocol.broadcast_upserted,
        obj,
        was_hidden=was_hidden,
        by=by,
        die=die,
        fling=None if fling is None else {"ms": fling["ms"]},
    )
    moved = protocol._box(before) != protocol._box(obj)
    if (before.hidden or moved) and fog.reveals(obj):
        # A token that shows up reveals only where it stands.
        after_commit(
            reveal_for_token, obj, None if before.hidden else fog.centre(before)
        )
    if obj.hidden != before.hidden and combat.is_combatant(obj):
        after_commit(combat.broadcast, table, groups=("players",))
    for token in carried:
        after_commit(
            protocol.broadcast_upserted,
            token,
            was_hidden=carried_hidden[token.pk],
            by=by,
        )
    broadcast_fog_changes(table, changes, told={obj.pk, *carried_hidden})
    return obj, carried


def refresh_fog(table, before, obj, controllers_changed=False):
    """Update ``fogged`` after ``obj`` changed from ``before``; return the changes.

    A change of a map-layer object that can move the fog (``fog.changes_fog``)
    refreshes everything on the map before and after it; another object
    that moved or got other controllers (the fog spares controlled objects)
    refreshes itself. ``obj`` gets its new flag in memory; the result is
    ``{pk: fogged}`` as from ``fog.refresh_fogged``.
    """
    if fog.changes_fog(before, obj):
        changes = fog.refresh_fogged(table, fog.area_of(before, obj))
        if obj.layer == TableObject.LAYER_MAP and obj.fogged:
            # Battlemaps are never fogged.
            TableObject.objects.filter(pk=obj.pk).update(fogged=False)
            changes[obj.pk] = False
    elif obj.layer != TableObject.LAYER_MAP and (
        controllers_changed
        or before.layer != obj.layer
        or protocol._box(before) != protocol._box(obj)
    ):
        fogged = fog.is_fogged(table, obj)
        changes = {obj.pk: fogged} if fogged != obj.fogged else {}
        if changes:
            TableObject.objects.filter(pk=obj.pk).update(fogged=fogged)
    else:
        changes = {}
    obj.fogged = changes.get(obj.pk, obj.fogged)
    return changes


def settle_new_objects(table, objects):
    """Fog of war for objects just saved: maps with fog on reveal around the
    player characters' tokens on them, and everything in their area gets its
    ``fogged``. The objects get their flag in memory (their callers broadcast
    them as new); other objects that went into the fog are told so. Call
    inside the transaction that saved them, which took ``fog.lock`` before
    saving anything.
    """
    if not objects:
        return
    # Taken again here in case a caller forgot (it should come first).
    fog.lock(table)
    for obj in objects:
        reveal_on_map(None, obj)
    changes = fog.refresh_fogged(table, fog.area_of(*objects))
    for obj in objects:
        obj.fogged = changes.get(obj.pk, obj.fogged)
    broadcast_fog_changes(table, changes, told={obj.pk for obj in objects})


def broadcast_fog_changes(table, changes, told=()):
    """Once committed, tell everyone about the objects that went into or came
    out of the fog: ``changes`` maps their pk to their new ``fogged``.

    Players get ``object.deleted`` for an object now in fog and
    ``object.upserted`` for one that came out (unless the GM hides it). The
    objects in ``told`` are broadcast by the caller. The players' combat
    tracker follows when a combatant changed.
    """
    pks = [pk for pk in changes if pk not in told]
    if pks:

        def send():
            objects = (
                TableObject.objects.filter(pk__in=pks)
                .select_related(
                    "table",
                    "character",
                    "foe",
                    "character_foe__foe",
                    "character_foe__character",
                    "character_vehicle__vehicle",
                    "character_vehicle__character",
                    *PLOT_ITEM_RELATED,
                )
                .prefetch_related("controlled_by")
            )
            for obj in objects:
                was_hidden = obj.hidden or not changes[obj.pk]
                protocol.broadcast_upserted(obj, was_hidden=was_hidden)

        after_commit(send)
    if changes and Combatant.objects.filter(token_id__in=list(changes)).exists():
        after_commit(combat.broadcast, table, groups=("players",))


def reveal_on_map(before, obj):
    """Reveal around the tokens on ``obj`` when its fog just became active or
    its range grew (``before``: the map before the change, None for a new
    one); save the mask. Call inside the transaction that saved ``obj``.
    """
    if fog.newly_revealing(before, obj) and fog.reveal_present(obj):
        obj.save(update_fields=["fog_explored"])


def reveal_for_token(token, start=None):
    """Reveal the fog a player character's token explored on its way; tell everyone.

    The token now stands at its box; ``start`` is its centre before the
    move (None: it was just placed or shown). On the fog map under its new
    centre (``fog.fog_map_at``) it reveals the capsule from ``start`` to its
    new centre, with the map's reveal range plus half its width as radius;
    only around the new centre when ``start`` was not on that map.

    Call it once the token's change has committed (``after_commit``): in a
    transaction of its own it takes the fog lock and then the map, so it never
    holds the token while waiting for the map, which a map change locks
    before the tokens it carries. Objects in the revealed area come out of
    the fog.
    """
    table = token.table
    end = fog.centre(token)
    maps = protocol._battlemaps(table)
    battlemap = fog.fog_map_at(maps, *end, exclude=token.pk)
    if battlemap is None:
        return
    if (
        start is None
        or protocol.battlemap_at(maps, *start, exclude=token.pk) is not battlemap
    ):
        start = end
    with transaction.atomic():
        fog.lock(table)
        seen = battlemap
        battlemap = (
            TableObject.objects.select_for_update().filter(pk=battlemap.pk).first()
        )
        if battlemap is None or not fog.is_active(battlemap):
            return
        battlemap.table = table
        if protocol._box(battlemap) != protocol._box(seen):
            # A map change committed before the lock carried the token
            # along: its way keeps its place on the map.
            start, end = (fog.carried_point(seen, battlemap, p) for p in (start, end))
        mask = fog.Mask.of(battlemap)
        radius = fog.range_px(battlemap) + token.width / 2
        if not mask.reveal(battlemap, start, end, radius):
            return
        battlemap.fog_explored = mask.encode()
        battlemap.save(update_fields=["fog_explored", "modified_at"])
        after_commit(
            protocol.broadcast_upserted,
            battlemap,
            was_hidden=battlemap.hidden_from_players,
        )
        (sx, sy), (ex, ey) = start, end
        area = (
            min(sx, ex) - radius,
            min(sy, ey) - radius,
            max(sx, ex) + radius,
            max(sy, ey) + radius,
        )
        broadcast_fog_changes(table, fog.refresh_fogged(table, area))


def reset_fog(table, obj):
    """Clear the explored fog of the map ``obj`` and tell everyone; return the map.

    The player characters' tokens on it reveal around them again at once;
    the objects on it outside that go back into the fog.
    """
    with transaction.atomic():
        fog.lock(table)
        locked = TableObject.objects.select_for_update(of=("self",))
        obj = get_object(table, obj.pk, locked)
        if obj.layer != TableObject.LAYER_MAP:
            raise ProtocolError(_("only battlemaps have fog of war"))
        obj.fog_explored = b""
        fog.reveal_present(obj)
        obj.save(update_fields=["fog_explored", "modified_at"])
        after_commit(
            protocol.broadcast_upserted, obj, was_hidden=obj.hidden_from_players
        )
        broadcast_fog_changes(table, fog.refresh_fogged(table, fog.area_of(obj)))
    return obj


def remove_battlemap(table, obj):
    """Turn the battlemap ``obj`` back into a plain image and tell everyone; return it.

    It leaves the map layer for the objects layer, below everything there, so
    it stays under what lay on it, and loses its grid, its fog settings and
    its explored fog. The tokens on it stay where they are, and the objects
    its fog hid come out of it. ``obj`` is read again under the fog lock.
    """
    with transaction.atomic():
        fog.lock(table)
        locked = TableObject.objects.select_for_update(of=("self",))
        obj = get_object(table, obj.pk, locked)
        if obj.kind not in (TableObject.KIND_IMAGE, TableObject.KIND_MAP):
            raise ProtocolError(_("only images can be battlemaps"))
        data = obj.data if isinstance(obj.data, dict) else {}
        if obj.layer != TableObject.LAYER_MAP and not (
            {"grid", "fog"} & set(data) or obj.fog_explored
        ):
            raise ProtocolError(_("this image is no battlemap"))
        was_hidden = obj.hidden_from_players
        before = copy.copy(obj)
        bottom = (
            table.tableobject_set.filter(layer=TableObject.LAYER_OBJECTS)
            .exclude(pk=obj.pk)
            .aggregate(bottom=Min("z"))["bottom"]
        )
        if bottom is not None and bottom <= obj.z:
            obj.z = max(-protocol.MAX_Z, bottom - 1)
        obj.layer = TableObject.LAYER_OBJECTS
        obj.data = {
            key: value for key, value in data.items() if key not in ("grid", "fog")
        }
        obj.fog_explored = b""
        obj.save()
        changes = refresh_fog(table, before, obj)
    after_commit(protocol.broadcast_upserted, obj, was_hidden=was_hidden)
    broadcast_fog_changes(table, changes, told={obj.pk})
    return obj


def clean_object_patch(table, obj, patch, fields):
    """``patch`` for ``obj`` cleaned to ``fields``, its data checked by kind."""
    patch = protocol.clean_patch(table, patch, fields)
    if obj.kind == TableObject.KIND_MEASURE:
        if patch.get("layer", obj.layer) != TableObject.LAYER_OBJECTS:
            raise ProtocolError(_("measures lie on the objects layer"))
        if "data" in patch:
            patch["data"] = protocol.measure_data(obj.data, patch["data"])
    if obj.kind == TableObject.KIND_PATH and "data" in patch:
        patch["data"] = protocol.path_data(obj.data, patch["data"])
    if obj.kind == TableObject.KIND_PROP and "data" in patch:
        patch["data"] = props.prop_data(table, obj.data, patch["data"])
    if obj.kind == TableObject.KIND_NOTE and "data" in patch:
        patch["data"] = protocol.note_data(patch["data"])
    if obj.kind == TableObject.KIND_MARKER:
        if "data" in patch:
            patch["data"] = protocol.marker_data(obj.data, patch["data"])
        box = {key: getattr(obj, key) for key in protocol.TRANSFORM_FIELDS}
        patch = protocol.marker_box(box, patch, protocol.marker_group(obj.data, patch))
    if obj.kind == TableObject.KIND_GMINFO:
        if patch.get("hidden") is False:
            raise ProtocolError(_("GM info is never shown to players"))
        check_gminfo_fields(patch)
        if "data" in patch:
            patch["data"] = protocol.gminfo_data(obj.data, patch["data"])
        box = {key: getattr(obj, key) for key in protocol.TRANSFORM_FIELDS}
        patch = protocol.fixed_box(box, patch, protocol.GMINFO_SIZE)
    if obj.kind == TableObject.KIND_DIE and "data" in patch:
        patch["data"] = protocol.die_data(obj.data, patch["data"])
    return patch


def change_die(
    table,
    object_id,
    value=None,
    *,
    roll=False,
    check=None,
    include_hidden=True,
    by=None,
):
    """Set the die ``object_id`` to ``value``, or roll it (``roll``): the
    server draws 1 to its sides (``dice.roll_die``). Return the die.

    ``check(obj)`` may refuse the locked die before it changes; without
    ``include_hidden`` a die hidden from players is unknown. Everyone who
    sees the die hears ``object.upserted`` with ``by`` and
    ``die: {action, value}`` (``protocol.DIE_SET`` or ``DIE_ROLL``), so a
    client turns a set die to its face and lets a rolled one tumble. Only the
    die's ``data.value`` changes; there is no ``Roll``, no log entry and no
    exploding.
    """
    with transaction.atomic():
        # Only the die's value changes, never its box or visibility, so no
        # fog lock: the die's row is the one lock this takes.
        locked = TableObject.objects.select_for_update(of=("self",))
        obj = get_object(table, object_id, locked, include_hidden)
        if obj.kind != TableObject.KIND_DIE:
            raise ProtocolError(_("only dice can be set or rolled"))
        if check is not None:
            check(obj)
        sides = protocol.die_sides(obj.data)
        if roll:
            value = dice.roll_die(sides)
        else:
            value = protocol.die_value(value, sides)
        obj.data = {**obj.data, "value": value}
        obj.save(update_fields=["data", "modified_at"])
    action = protocol.DIE_ROLL if roll else protocol.DIE_SET
    after_commit(
        protocol.broadcast_upserted,
        obj,
        was_hidden=obj.hidden_from_players,
        by=by,
        die={"action": action, "value": value},
    )
    return obj


def delete_object(table, obj):
    """Delete ``obj`` with its file, take it out of combat and tell everyone.

    The objects under a deleted battlemap come out of its fog. ``obj`` is
    read again under the fog lock, so a change committed since it was loaded
    (a map moved or put on another layer) decides what comes out. A plain
    read is enough there (the fog lock serialises those changes); locking
    the row before ``combat.forget_token`` locks the combat would invert
    ``combat.add``'s order (combat, then the token's key share).
    """
    with transaction.atomic():
        fog.lock(table)
        obj = get_object(table, obj.pk)
        battlemap = obj.layer == TableObject.LAYER_MAP
        object_id, was_hidden = obj.pk, obj.hidden_from_players
        in_combat = combat.forget_token(table, obj)
        obj.delete()
        if obj.file:
            # The row comes back if the caller's transaction rolls back, so
            # the file must stay until it commits.
            after_commit(obj.file.storage.delete, obj.file.name)
        after_commit(protocol.broadcast_deleted, table, object_id, was_hidden)
        if in_combat:
            after_commit(combat.broadcast, table)
        if battlemap:
            changes = fog.refresh_fogged(table, fog.area_of(obj))
            broadcast_fog_changes(table, changes)
