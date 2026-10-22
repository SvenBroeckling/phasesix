import copy
import json
import logging
import posixpath
import time
import uuid
from collections import deque

from asgiref.sync import async_to_sync
from channels.generic.websocket import WebsocketConsumer
from django.conf import settings
from django.core.files.base import ContentFile
from django.db import transaction
from django.db.models import Max
from django.utils import translation
from django.utils.translation import gettext as _
from django.utils.translation import pgettext

from apps.table import (
    combat,
    permissions,
    preferences,
    presence,
    props,
    protocol,
    sources,
    table_settings,
    uploads,
)
from apps.table.models import Table, TableObject
from apps.table.protocol import ProtocolError

logger = logging.getLogger(__name__)

# Close code for users who may not (or no longer) see the table; the client
# shows why instead of reconnecting.
CLOSE_DENIED = 4403
# How often a player's campaign membership is checked again while connected.
MEMBERSHIP_CHECK_SECONDS = 10
# Previews of one object closer together than this are dropped; the client
# sends about 20/s and the final object.update is authoritative anyway.
PREVIEW_MIN_INTERVAL = 0.04
# How long a preview permission check is reused without asking the database.
PREVIEW_CACHE_SECONDS = 2
# Bound for the per-socket preview bookkeeping (ids are client input).
PREVIEW_CACHE_SIZE = 512
# At most PING_LIMIT pings per PING_WINDOW seconds and socket; more are dropped.
PING_LIMIT = 3
# A ruler in progress is sent at most every RULER_MIN_INTERVAL seconds.
RULER_MIN_INTERVAL = 0.05
PING_WINDOW = 2
# A ghost cursor is relayed at most every CURSOR_MIN_INTERVAL seconds per
# socket; the client sends about 16/s, faster updates are dropped silently.
CURSOR_MIN_INTERVAL = 0.05
# How long a socket reuses the sender's cursor style before reading it again,
# so a change in the Appearance settings shows without a query per cursor.
CURSOR_STYLE_SECONDS = 5
# Minimum time between two "bring players here" of one GM socket.
VIEW_PULL_MIN_INTERVAL = 0.5
# What a master plot's table, which has no players, does without.
PLAYER_ONLY_MESSAGES = ("view.pull",)
# What viewers, who change nothing, may still send.
VIEWER_MESSAGES = ("presence.ping",)


class TableConsumer(WebsocketConsumer):
    """Server-authoritative sync of one table.

    Every change is validated, permission checked and persisted here before it
    is broadcast. The GM socket joins the ``gm`` group, player sockets join the
    ``players`` group, which never receives hidden objects.

    The role is fixed at connect; the GM is the campaign's creator and stays
    one. A master plot's table has only a GM (staff), no players and no
    combat. A player's membership is checked again (at most every
    ``MEMBERSHIP_CHECK_SECONDS``) for every message they send and every
    broadcast they would receive, and the socket is closed once their
    character has left the campaign.
    """

    def get_language(self):
        """The viewer's language, chosen like LocaleMiddleware does.

        Error messages are shown to the user, but a socket has no request:
        the language cookie wins, then the Accept-Language header.
        """
        code = self.scope.get("cookies", {}).get(settings.LANGUAGE_COOKIE_NAME)
        headers = dict(self.scope.get("headers", []))
        accept = headers.get(b"accept-language", b"").decode("latin-1")
        candidates = [code] if code else []
        candidates += [
            lang
            for lang, _q in translation.trans_real.parse_accept_lang_header(accept)
            if lang != "*"
        ]
        for candidate in candidates:
            try:
                return translation.get_supported_language_variant(candidate)
            except LookupError:
                continue
        return settings.LANGUAGE_CODE

    def connect(self):
        self.language = self.get_language()
        self.table = None
        user = self.scope.get("user")
        table = (
            Table.objects.openable()
            .select_related("campaign", "plot")
            .filter(pk=self.scope["url_route"]["kwargs"]["table_id"])
            .first()
        )
        role = table.role_for(user) if table is not None else Table.ROLE_DENIED
        if role == Table.ROLE_DENIED:
            # Accept first, so the browser sees the close code and stops reconnecting.
            self.accept()
            self.close(code=CLOSE_DENIED)
            return

        self.table = table
        self.user = user
        self.role = role
        self.is_gm = role == Table.ROLE_GM
        self.is_viewer = role == Table.ROLE_VIEWER
        self.is_master = table.is_master
        self.membership_checked_at = time.monotonic()
        self.removed = False
        # object id -> monotonic time of the last accepted preview
        self.preview_times = {}
        # object id -> (expires, hidden, error message or None)
        self.preview_checks = {}
        # monotonic times of the last accepted pings
        self.ping_times = deque(maxlen=PING_LIMIT)
        self.ruler_at = None
        self.view_pulled_at = None
        # Ghost cursors: whether the table shares them (kept current from
        # ``table.updated``), when this socket's last one was relayed and
        # whether others may still show it.
        self.cursors = table_settings.cursors_enabled(table)
        self.cursor_at = None
        self.cursor_shown = False
        # (monotonic time it was read, style) of this user's cursor style
        self.cursor_style = None
        # Viewers see exactly what players see.
        self.group = table.gm_group if self.is_gm else table.players_group
        async_to_sync(self.channel_layer.group_add)(self.group, self.channel_name)
        # Who is at the table: this socket joins the list everyone else hears.
        self.presence = presence.entry_for(user, role)
        self.presence_at = None
        people = presence.join(table, self.channel_name, self.presence)
        self.accept()
        self.send_state(people)
        presence.broadcast(table, people, exclude=self.channel_name)

    def disconnect(self, code):
        if self.table is not None:
            presence.broadcast(
                self.table, presence.leave(self.table, self.channel_name)
            )
        if self.table is not None and self.cursor_shown:
            self.cursor_shown = False
            protocol.broadcast_cursor(
                self.table,
                {"type": "cursor.leave", "by": self.user.pk},
                exclude=self.channel_name,
            )
        if self.table is not None:
            async_to_sync(self.channel_layer.group_discard)(
                self.group, self.channel_name
            )

    def send_json(self, content):
        self.send(text_data=json.dumps(content))

    def send_state(self, people):
        objects = self.table.tableobject_set.select_related(
            "character",
            "foe",
            "character_foe__foe",
            "character_foe__character",
        ).prefetch_related("controlled_by")
        if not self.is_gm:
            objects = objects.filter(hidden=False)
        self.send_json(
            {
                "type": "state",
                "server_time": protocol.server_time(),
                "me": {
                    "user_id": self.user.pk if self.user else None,
                    "is_gm": self.is_gm,
                    "role": self.role,
                    "presence_key": self.presence["key"],
                },
                "table": self.table.as_dict(),
                "objects": [obj.as_dict() for obj in objects],
                "showcase": protocol.get_showcase(self.table),
                "combat": combat.snapshot(combat.get_combat(self.table), self.is_gm),
                "props": props.state_props(self.table),
                "looks": preferences.table_looks(self.table),
                "presence": people,
            }
        )

    def send_error(self, message, object_id=None, code=None):
        error = {"type": "error", "message": message}
        if object_id is not None:
            error["id"] = object_id
        if code is not None:
            error["code"] = code
        self.send_json(error)

    handlers = {
        "object.update": "update_object",
        "object.preview": "preview_object",
        "object.create": "create_object",
        "object.delete": "delete_object",
        "object.duplicate": "duplicate_objects",
        "ping": "ping",
        "presence.ping": "presence_ping",
        "view.pull": "pull_view",
        "showcase.show": "show_showcase",
        "showcase.hide": "hide_showcase",
        "table.update": "update_table",
        "ruler": "ruler",
        "cursor": "cursor",
        "cursor.leave": "leave_cursor",
        "combat.add": "add_to_combat",
        "combat.remove": "remove_from_combat",
        "combat.roll": "roll_initiative",
        "combat.set_initiative": "set_initiative",
        "combat.begin": "begin_combat",
        "combat.next": "next_turn",
        "combat.prev": "previous_turn",
        "combat.activate": "activate_combatant",
        "combat.end": "end_combat",
    }

    def is_still_member(self):
        """Check the player's membership (a viewer's: the campaign's visibility)
        again, closing the socket if it ended.

        Throttled to one query per ``MEMBERSHIP_CHECK_SECONDS``, so previews
        at ~20/s stay cheap. Once removed, everything is dropped until the
        socket is gone. A viewer who becomes a player keeps viewing until they
        reconnect; a player who left a world viewable campaign is closed with
        an ordinary code, so the client reconnects as a viewer.
        """
        if self.is_gm:
            return True
        if self.removed:
            return False
        now = time.monotonic()
        if now - self.membership_checked_at < MEMBERSHIP_CHECK_SECONDS:
            return True
        self.membership_checked_at = now
        campaign = self.table.campaign
        campaign.refresh_from_db(fields=["visibility"])
        public = campaign.visibility == campaign.Visibility.PUBLIC
        if self.is_viewer and public:
            return True
        if not self.is_viewer and campaign.is_player(self.user):
            return True
        self.removed = True
        with translation.override(self.language):
            self.send_error(_("not a member of this campaign"))
        # A former player of a world viewable campaign reconnects as a viewer.
        self.close(code=None if public else CLOSE_DENIED)
        return False

    def receive(self, text_data=None, bytes_data=None):
        with translation.override(self.language):
            self.handle(text_data)

    def handle(self, text_data):
        if not self.is_still_member():
            return
        try:
            content = json.loads(text_data or "")
        except (ValueError, RecursionError):
            self.send_error(_("invalid json"))
            return
        message_type = content.get("type") if isinstance(content, dict) else None
        if not isinstance(message_type, str) or message_type not in self.handlers:
            self.send_error(_("unknown message type"))
            return

        object_id = content.get("id")
        if not isinstance(object_id, str) or len(object_id) > 64:
            object_id = None
        if self.is_viewer and message_type not in VIEWER_MESSAGES:
            self.send_error(_("viewers cannot change the table"), object_id)
            return
        if self.is_master and (
            message_type.startswith("combat.") or message_type in PLAYER_ONLY_MESSAGES
        ):
            self.send_error(_("a master table has no players or combat"), object_id)
            return
        try:
            getattr(self, self.handlers[message_type])(content)
        except ProtocolError as error:
            self.send_error(str(error), object_id)
        except Exception:
            # A malformed message must never take the socket down.
            logger.exception(
                "Table %s: failed to handle %s", self.table.pk, message_type
            )
            self.send_error(_("invalid message"), object_id)

    def get_object(self, content, queryset=None):
        """The object named by ``content["id"]`` as far as this user may see it."""
        try:
            object_id = uuid.UUID(str(content.get("id")))
        except ValueError:
            raise ProtocolError(_("unknown object")) from None
        queryset = queryset if queryset is not None else TableObject.objects.all()
        queryset = queryset.filter(table=self.table, pk=object_id)
        if not self.is_gm:
            queryset = queryset.filter(hidden=False)
        obj = queryset.select_related(
            "table",
            "character",
            "foe",
            "character_foe__foe",
            "character_foe__character",
        ).first()
        if obj is None:
            raise ProtocolError(_("unknown object"))
        return obj

    def require_gm(self):
        if not self.is_gm:
            raise ProtocolError(_("only the game master may do this"))

    def check_player_may_move(self, obj, allowed=None):
        """Refuse unless this user may move ``obj``: the GM any, a player the
        unlocked objects they control, or every unlocked one while the GM lets
        players edit everything (``allowed``: their permissions, read if None).
        """
        if self.is_gm:
            return
        if not obj.locked and obj.is_controlled_by(self.user):
            return
        if obj.locked or not permissions.edits_all(
            allowed or permissions.current_permissions(self.table)
        ):
            raise ProtocolError(_("not allowed to move this object"))

    def update_object(self, content):
        with transaction.atomic():
            # Lock only the object row: PostgreSQL refuses FOR UPDATE on the
            # nullable side of the outer joins select_related adds.
            locked = TableObject.objects.select_for_update(of=("self",))
            obj = self.get_object(content, locked)
            allowed = (
                None if self.is_gm else permissions.current_permissions(self.table)
            )
            self.check_player_may_move(obj, allowed)
            edits_all = allowed is not None and permissions.edits_all(allowed)
            is_measure = obj.kind == TableObject.KIND_MEASURE
            is_path = obj.kind == TableObject.KIND_PATH
            if self.is_gm:
                fields = protocol.GM_FIELDS
            elif edits_all:
                fields = protocol.PLAYER_EDIT_FIELDS
            elif is_measure:
                fields = protocol.PLAYER_MEASURE_FIELDS
            elif is_path:
                fields = protocol.PLAYER_PATH_FIELDS
            elif obj.kind == TableObject.KIND_NOTE:
                fields = protocol.PLAYER_NOTE_FIELDS
            else:
                fields = protocol.PLAYER_FIELDS
            patch = protocol.clean_patch(self.table, content.get("patch"), fields)
            if is_measure:
                if patch.get("layer", obj.layer) != TableObject.LAYER_OBJECTS:
                    raise ProtocolError(_("measures lie on the objects layer"))
                if "data" in patch:
                    patch["data"] = protocol.measure_data(obj.data, patch["data"])
            if is_path and "data" in patch:
                patch["data"] = protocol.path_data(obj.data, patch["data"])
            if obj.kind == TableObject.KIND_PROP and "data" in patch:
                patch["data"] = props.prop_data(self.table, obj.data, patch["data"])
            if obj.kind == TableObject.KIND_NOTE and "data" in patch:
                patch["data"] = protocol.note_data(patch["data"])
            if not self.is_gm and not edits_all:
                permissions.check_update(
                    allowed,
                    obj,
                    patch.get("name", obj.name),
                    # apply_patch merges data into the stored data.
                    {**(obj.data or {}), **patch.get("data", {})},
                )
            was_hidden = obj.hidden
            # apply_patch replaces data instead of changing it, so the copy
            # keeps the old grid.
            before = copy.copy(obj)
            protocol.apply_patch(obj, patch)
            # Tokens on a battlemap move, turn and scale with it, keeping their
            # cells; players never shift hidden ones.
            carried = []
            if protocol.battlemap_changed(before, obj):
                carried = protocol.carry_tokens_on(
                    obj, before, include_hidden=self.is_gm
                )
                self.preview_checks.pop(obj.pk, None)
        protocol.broadcast_upserted(obj, was_hidden=was_hidden)
        if obj.hidden != was_hidden and combat.is_combatant(obj):
            combat.broadcast(self.table, groups=("players",))
        for token in carried:
            self.preview_checks.pop(token.pk, None)
            protocol.broadcast_upserted(token, was_hidden=token.hidden)

    def preview_object(self, content):
        """Forward a drag preview, throttled and without a query per message.

        The permission check is cached for ``PREVIEW_CACHE_SECONDS`` and
        dropped whenever this socket hears that the object changed, so a
        player's previews may follow a switched ``edit_all`` that much late;
        the final ``object.update`` reads it afresh.
        """
        try:
            object_id = uuid.UUID(str(content.get("id")))
        except ValueError:
            raise ProtocolError(_("unknown object")) from None
        now = time.monotonic()
        # Refused previews always get their error; only allowed ones are
        # thinned out.
        hidden, kind = self.check_preview(object_id, now)
        last = self.preview_times.get(object_id)
        if last is not None and now - last < PREVIEW_MIN_INTERVAL:
            return
        patch = content.get("patch")
        # A path's previews may carry its nodes, so others see vertex drags live.
        nodes = None
        if (
            kind == TableObject.KIND_PATH
            and isinstance(patch, dict)
            and "data" in patch
        ):
            patch = dict(patch)
            data = patch.pop("data")
            if not isinstance(data, dict) or set(data) != {"nodes"}:
                raise ProtocolError(_("previews may only change a path's nodes"))
            nodes = protocol.path_nodes(data["nodes"])
        patch = protocol.clean_patch(self.table, patch, protocol.TRANSFORM_FIELDS)
        if nodes is not None:
            patch["data"] = {"nodes": nodes}
        if len(self.preview_times) >= PREVIEW_CACHE_SIZE:
            self.preview_times.clear()
        self.preview_times[object_id] = now
        protocol.broadcast_preview(
            self.table, object_id, hidden, patch, self.user.pk, self.channel_name
        )

    def check_preview(self, object_id, now):
        """The object's hidden flag and kind; raise if this user may not move it."""
        check = self.preview_checks.get(object_id)
        if check is None or check[0] < now:
            try:
                obj = self.get_object({"id": str(object_id)})
                self.check_player_may_move(obj)
                check = (now + PREVIEW_CACHE_SECONDS, obj.hidden, obj.kind, None)
            except ProtocolError as error:
                check = (now + PREVIEW_CACHE_SECONDS, False, None, str(error))
            if len(self.preview_checks) >= PREVIEW_CACHE_SIZE:
                self.preview_checks.clear()
            self.preview_checks[object_id] = check
        _expires, hidden, kind, error = check
        if error is not None:
            raise ProtocolError(error)
        return hidden, kind

    def create_object(self, content):
        """Create an object; with a ``request`` tag the sender alone also hears
        ``object.created`` with the new id, after the upsert."""
        kind = content.get("kind")
        # Players may create measures (and, if the GM allows, notes and paths,
        # or every kind), which they then control; ``permissions.check_create``
        # checks below.
        allowed = None if self.is_gm else permissions.current_permissions(self.table)
        edits_all = allowed is not None and permissions.edits_all(allowed)
        if allowed is not None and not (
            edits_all or permissions.may_create(allowed, kind)
        ):
            self.require_gm()
        if kind not in protocol.CREATE_KINDS:
            raise ProtocolError(_("unknown kind"))
        request = None
        if "request" in content:
            request = protocol.clean_request_id(content["request"])
        values = {
            key: value
            for key, value in content.items()
            if key not in ("type", "kind", "request")
        }
        if self.is_gm:
            fields = protocol.CREATE_FIELDS
        elif edits_all:
            fields = protocol.PLAYER_EDIT_FIELDS
        else:
            fields = protocol.PLAYER_CREATE_FIELDS
        patch = protocol.clean_patch(self.table, values, fields)
        if patch.get("foe_id") is not None and kind != TableObject.KIND_TOKEN:
            raise ProtocolError(_("only tokens are made from plot foes"))
        with transaction.atomic():
            if kind == TableObject.KIND_TOKEN:
                patch = self.token_patch(patch)
            if kind == TableObject.KIND_MEASURE:
                patch = self.measure_patch(patch)
            if kind == TableObject.KIND_PROP:
                patch = self.prop_patch(patch)
            if kind == TableObject.KIND_PATH:
                patch["data"] = protocol.path_data({}, patch.get("data", {}))
            if kind == TableObject.KIND_NOTE and "data" in patch:
                patch["data"] = protocol.note_data(patch["data"])
            if not self.is_gm:
                if not edits_all:
                    permissions.check_create(
                        allowed,
                        kind,
                        patch.get("name", ""),
                        patch.get("data", {}),
                    )
                patch["controlled_by"] = [self.user]
            # Saved through apply_patch, which also bounds the size of data.
            related = {"data": patch.pop("data", {})}
            if "controlled_by" in patch:
                related["controlled_by"] = patch.pop("controlled_by")
            if "z" not in patch:
                top = self.table.tableobject_set.aggregate(top=Max("z"))["top"]
                patch["z"] = 0 if top is None else top + 1
            obj = TableObject(
                table=self.table,
                kind=kind,
                created_by=self.user,
                **{**protocol.CREATE_DEFAULTS[kind], **patch},
            )
            protocol.apply_patch(obj, related)
        protocol.broadcast_upserted(obj, was_hidden=True)
        if request is not None:
            self.reply_after_broadcasts(
                {"type": "object.created", "request": request, "id": str(obj.pk)}
            )

    def reply_after_broadcasts(self, message):
        """Send ``message`` to this socket through the channel layer, so it
        arrives after the broadcasts just sent."""
        async_to_sync(self.channel_layer.send)(
            self.channel_name, {"type": "table.message", "message": message}
        )

    def duplicate_objects(self, content):
        """Copy objects of this table, centred on x/y, on top of everything.

        The copies keep their offsets to each other, their look, links and
        controllers, and get their own copy of any uploaded file (deleting an
        object deletes its file). Players copy what they may move and delete
        (``player_may_copy_or_delete``) but no object with an uploaded file, so
        they can't multiply what the table stores; their copies are theirs.
        Combat state is not copied. The sender alone hears the new ids, in the
        order of ``ids``, after the upserts.
        """
        ids = protocol.clean_object_ids(content.get("ids"), protocol.MAX_DUPLICATE)
        point = protocol.clean_point(content)
        request = protocol.clean_request_id(content.get("request"))
        originals = self.table.tableobject_set.filter(pk__in=ids)
        if not self.is_gm:
            originals = originals.filter(hidden=False)
        originals = {
            obj.pk: obj
            for obj in originals.select_related(
                "character", "foe", "character_foe__foe", "character_foe__character"
            ).prefetch_related("controlled_by")
        }
        if len(originals) != len(ids):
            raise ProtocolError(_("unknown object"))
        if not self.is_gm:
            allowed = permissions.current_permissions(self.table)
            for obj in originals.values():
                if not self.player_may_copy_or_delete(allowed, obj):
                    self.require_gm()
                self.check_player_may_move(obj, allowed)
                if obj.file:
                    raise ProtocolError(
                        _("only the game master may copy uploaded files")
                    )
        dx = (
            point["x"]
            - (
                min(obj.x for obj in originals.values())
                + max(obj.x + obj.width for obj in originals.values())
            )
            / 2
        )
        dy = (
            point["y"]
            - (
                min(obj.y for obj in originals.values())
                + max(obj.y + obj.height for obj in originals.values())
            )
            / 2
        )
        copies = []
        with uploads.remove_files_on_error(), transaction.atomic():
            top = self.table.tableobject_set.aggregate(top=Max("z"))["top"]
            stacked = sorted(
                originals.values(), key=lambda obj: (obj.z, obj.created_at)
            )
            z = {obj.pk: (top or 0) + 1 + index for index, obj in enumerate(stacked)}
            for object_id in ids:
                source = originals[object_id]
                obj = TableObject(
                    table=self.table,
                    kind=source.kind,
                    name=source.name,
                    x=protocol.clamp(source.x + dx),
                    y=protocol.clamp(source.y + dy),
                    width=source.width,
                    height=source.height,
                    rotation=source.rotation,
                    z=z[object_id],
                    layer=source.layer,
                    hidden=source.hidden,
                    locked=source.locked,
                    character=source.character,
                    foe=source.foe,
                    character_foe=source.character_foe,
                    data=copy.deepcopy(source.data),
                    created_by=self.user,
                )
                if source.file:
                    with source.file.open("rb") as file:
                        uploads.save_file(
                            obj.file,
                            posixpath.basename(source.file.name),
                            ContentFile(file.read()),
                            save=False,
                        )
                obj.save()
                obj.controlled_by.set(
                    source.controlled_by.all() if self.is_gm else [self.user]
                )
                copies.append(obj)
        for obj in copies:
            protocol.broadcast_upserted(obj, was_hidden=True)
        self.reply_after_broadcasts(
            {
                "type": "object.duplicated",
                "request": request,
                "ids": [str(obj.pk) for obj in copies],
            }
        )

    @staticmethod
    def player_may_copy_or_delete(allowed, obj):
        """Whether a player may copy or delete ``obj`` (if they may move it):
        measures always, the kinds they may create, everything while they edit
        everything."""
        return (
            obj.kind == TableObject.KIND_MEASURE
            or permissions.edits_all(allowed)
            or permissions.may_create(allowed, obj.kind)
        )

    def measure_patch(self, patch):
        """Complete a new measure: checked data, the objects layer, a controller."""
        if patch.get("layer", TableObject.LAYER_OBJECTS) != TableObject.LAYER_OBJECTS:
            raise ProtocolError(_("measures lie on the objects layer"))
        patch["data"] = protocol.measure_data({}, patch.get("data", {}))
        if not self.is_gm:
            patch["controlled_by"] = [self.user]
        return patch

    def prop_patch(self, patch):
        """Complete a new prop (GM only): a prop of this campaign, centred on x/y.

        The box is square, ``size`` metres on the grid under the drop point
        (see ``props.box_size``) unless the message names a size; the name
        is the prop's.
        """
        data = props.prop_data(self.table, {}, patch.get("data", {}))
        prop = props.available_prop(self.table, data.get("prop"))
        x, y = patch.get("x", 0.0), patch.get("y", 0.0)
        if "width" not in patch and "height" not in patch:
            patch["width"] = patch["height"] = props.box_size(self.table, prop, x, y)
        width = patch.get("width", patch.get("height"))
        height = patch.get("height", width)
        patch["width"], patch["height"] = width, height
        patch["x"], patch["y"] = x - width / 2, y - height / 2
        patch.setdefault("name", prop.name)
        patch["data"] = data
        return patch

    def token_patch(self, patch):
        """Fill a token from its campaign source and centre it on x/y.

        The client sends the drop point. The token takes the cell size of the
        topmost gridded map under that point (else the default size), unless
        the message names a size itself. Other fields of the message win over
        the source's defaults; its data is merged over the default data.

        A foe (``foe_id``, a plot foe or another foe in the campaign's scope)
        token starts at the foe's full health and keeps its own health from
        then on.
        """
        defaults = {}
        links = protocol.SOURCE_LINKS
        if any(patch.get(field) for field in links):
            try:
                source_kind, source = sources.resolve_source(
                    self.table.scope,
                    **{field: patch.get(field) for field in links},
                )
            except LookupError:
                raise ProtocolError(_("unknown token source")) from None
            defaults = sources.token_defaults(source_kind, source)
            defaults.pop("kind")
            defaults.pop("url")
        x, y = patch.get("x", 0.0), patch.get("y", 0.0)
        if "width" not in patch and "height" not in patch:
            size = protocol.grid_cell_at(self.table, x, y) or sources.TOKEN_SIZE
            patch["width"] = patch["height"] = size
        width = patch.get("width", defaults.get("width", sources.TOKEN_SIZE))
        height = patch.get("height", defaults.get("height", sources.TOKEN_SIZE))
        data = {**defaults.pop("data", {}), **patch.pop("data", {})}
        patch = {**defaults, **patch, "data": data}
        patch["x"], patch["y"] = x - width / 2, y - height / 2
        return patch

    def show_showcase(self, content):
        """Show a campaign source's whole image to everyone (GM only).

        The image is looked up here from ``character_id``,
        ``character_foe_id`` or ``foe_id`` (a foe in its scope) within the campaign;
        the client never names a URL.
        """
        self.require_gm()
        links = protocol.SOURCE_LINKS
        ids = {
            field: content[field] for field in links if content.get(field) is not None
        }
        ids = protocol.clean_patch(self.table, ids, links)
        try:
            source_kind, source = sources.resolve_source(self.table.scope, **ids)
        except LookupError:
            raise ProtocolError(_("unknown token source")) from None
        protocol.set_showcase(self.table, sources.showcase(source_kind, source))

    def hide_showcase(self, content):
        self.require_gm()
        protocol.set_showcase(self.table, None)

    def delete_object(self, content):
        obj = self.get_object(content)
        # Players may delete the measures they control, like they move them,
        # the notes and paths they control while they may create those, and
        # every object they may move while they edit everything.
        if not self.is_gm:
            allowed = permissions.current_permissions(self.table)
            if not self.player_may_copy_or_delete(allowed, obj):
                self.require_gm()
            self.check_player_may_move(obj, allowed)
        object_id, was_hidden = obj.pk, obj.hidden
        in_combat = combat.forget_token(self.table, obj)
        obj.delete()
        if obj.file:
            obj.file.delete(save=False)
        protocol.broadcast_deleted(self.table, object_id, was_hidden)
        if in_combat:
            combat.broadcast(self.table)

    def ping(self, content):
        """Show a world position to everyone, GM and players alike.

        Pings beyond ``PING_LIMIT`` per ``PING_WINDOW`` are dropped without
        an error, like thinned-out previews; the client throttles the same way.
        """
        if not self.is_gm and not permissions.current_permissions(self.table)["ping"]:
            raise ProtocolError(_("The game master has switched pings off."))
        point = protocol.clean_point(content)
        now = time.monotonic()
        if (
            len(self.ping_times) == PING_LIMIT
            and now - self.ping_times[0] < PING_WINDOW
        ):
            return
        self.ping_times.append(now)
        protocol.broadcast_ping(
            self.table,
            {
                **point,
                "by": self.user.pk,
                "name": self.user.get_username(),
                "gm": self.is_gm,
                "style": preferences.ping_style(self.user),
            },
            exclude=self.channel_name,
        )

    def presence_ping(self, content):
        """A heartbeat: answer ``presence.pong`` with the client's ``t`` at once,
        keep this socket at the table and store the round trip time the client
        measured last (``rtt``, ms). Pings closer than
        ``presence.PING_MIN_INTERVAL`` are dropped without an answer.
        """
        stamp = content.get("t")
        if (
            isinstance(stamp, bool)
            or not isinstance(stamp, int | float)
            or not abs(stamp) < 1e15
        ):
            raise ProtocolError(_("t must be a number"))
        rtt = presence.clean_rtt(content.get("rtt"))
        now = time.monotonic()
        if (
            self.presence_at is not None
            and now - self.presence_at < presence.PING_MIN_INTERVAL
        ):
            return
        self.presence_at = now
        self.send_json({"type": "presence.pong", "t": stamp})
        people = presence.heartbeat(self.table, self.channel_name, self.presence, rtt)
        if people is not None:
            presence.broadcast(self.table, people)

    def ruler(self, content):
        """Show a measurement in progress to everyone else; nothing is stored.

        ``from``/``to`` are world points; ``clear`` ends the measurement.
        Updates closer than ``RULER_MIN_INTERVAL`` are dropped silently, a
        clear always passes.
        """
        message = {
            "by": self.user.pk,
            "name": self.user.get_username(),
            "gm": self.is_gm,
        }
        if content.get("clear") is True:
            message["clear"] = True
            self.ruler_at = None
        else:
            start, end = content.get("from"), content.get("to")
            if not isinstance(start, dict) or not isinstance(end, dict):
                raise ProtocolError(_("from and to must be points"))
            message["from"] = protocol.clean_point(start)
            message["to"] = protocol.clean_point(end)
            now = time.monotonic()
            if self.ruler_at is not None and now - self.ruler_at < RULER_MIN_INTERVAL:
                return
            self.ruler_at = now
        protocol.broadcast_ruler(self.table, message, exclude=self.channel_name)

    def cursor(self, content):
        """Show this user's mouse pointer to everyone else; nothing is stored.

        Dropped silently while the GM has switched ghost cursors off, and
        when it comes sooner than ``CURSOR_MIN_INTERVAL`` after the last one.
        """
        if not self.cursors:
            return
        point = protocol.clean_point(content)
        now = time.monotonic()
        if self.cursor_at is not None and now - self.cursor_at < CURSOR_MIN_INTERVAL:
            return
        self.cursor_at = now
        self.cursor_shown = True
        protocol.broadcast_cursor(
            self.table,
            {
                "type": "cursor",
                **point,
                "by": self.user.pk,
                "name": self.user.get_username(),
                "gm": self.is_gm,
                "style": self.current_cursor_style(now),
            },
            exclude=self.channel_name,
        )

    def current_cursor_style(self, now):
        """The user's cursor style, read again every ``CURSOR_STYLE_SECONDS``."""
        if (
            self.cursor_style is None
            or now - self.cursor_style[0] > CURSOR_STYLE_SECONDS
        ):
            self.cursor_style = (now, preferences.cursor_style(self.user))
        return self.cursor_style[1]

    def leave_cursor(self, content):
        """The pointer left the table (or the tab was hidden): others drop it."""
        if not self.cursor_shown:
            return
        self.cursor_shown = False
        self.cursor_at = None
        protocol.broadcast_cursor(
            self.table,
            {"type": "cursor.leave", "by": self.user.pk},
            exclude=self.channel_name,
        )

    def pull_view(self, content):
        """Bring every player's camera to the rectangle the GM sees.

        With ``x`` and ``y`` (a point the GM picked, e.g. by right-click)
        the rectangle keeps its size but is centred on that point.
        """
        self.require_gm()
        rect = protocol.clean_rect(content.get("rect"))
        if "x" in content or "y" in content:
            rect = protocol.centre_rect(rect, content.get("x"), content.get("y"))
        now = time.monotonic()
        if (
            self.view_pulled_at is not None
            and now - self.view_pulled_at < VIEW_PULL_MIN_INTERVAL
        ):
            return
        self.view_pulled_at = now
        protocol.broadcast_view_pull(self.table, rect, self.user.pk)

    def update_table(self, content):
        """GM: change the table's name, cloth, battlemap defaults or start view."""
        self.require_gm()
        with transaction.atomic():
            table = Table.objects.select_for_update().get(pk=self.table.pk)
            cleaned = table_settings.clean_table_patch(table, content.get("patch"))
            table_settings.apply_table_patch(table, cleaned)
        self.table = table
        self.cursors = table_settings.cursors_enabled(table)
        table_settings.broadcast_table(table)

    def add_to_combat(self, content):
        combat.add(self.table, content.get("token_ids"), self.user, self.is_gm)

    def remove_from_combat(self, content):
        combat.remove(self.table, content.get("token_ids"), self.user, self.is_gm)

    def roll_initiative(self, content):
        """Roll initiative through the campaign's dice, like the sheet does.

        The rolls show in the dice tray, the log and on Discord. When the
        campaign rolls with real dice nothing is stored, and the client is
        asked for a manual entry (error code ``combat.manual``). That is
        decided by ``send_roll`` on the current campaign, not by the copy
        this socket loaded at connect.
        """
        from apps.campaigns.consumers import send_roll

        combatants = combat.combatants_to_roll(
            self.table, content, self.user, self.is_gm
        )
        # The rolls of one request share a card in the dice tray.
        batch = str(uuid.uuid4()) if len(combatants) > 1 else None
        for combatant in combatants:
            token = combatant.token
            dice = combat.initiative_dice(token)
            roll_obj = None
            if dice is not None:
                roll_obj = self.roll_for(
                    send_roll, token, f"{max(dice, 1)}d6", batch=batch
                )
            if roll_obj is None:
                self.send_error(
                    pgettext("table", "Roll your dice and enter the result"),
                    code=combat.MANUAL,
                )
                # Real dice: the client enters the rest by hand as well.
                if dice is not None:
                    return
                continue
            combat.store_initiative(self.table, token.pk, roll_obj.get_sum())

    def roll_for(self, send_roll, token, roll_string, batch=None):
        if token.character_id:
            return send_roll(
                token.character_id,
                roll_string,
                _("Initiative"),
                _("Initiative (*Quickness*d6)"),
                save_to="initiative",
                user=self.user,
                token=token,
                batch=batch,
            )
        if token.character_foe_id:
            # A pet rolls as its owner's character, and lands on its token.
            pet = token.character_foe
            return send_roll(
                pet.character_id,
                roll_string,
                f"{pet}: {_('Initiative')}",
                _("Initiative (*Dexterity*d6)"),
                user=self.user,
                token=token,
                batch=batch,
                character_foe_id=pet.pk,
            )
        # A foe rolls as the campaign; the dice land on ``token``.
        return send_roll(
            None,
            roll_string,
            f"{token.foe.name}: {_('Initiative')}",
            _("Initiative (*Dexterity*d6)"),
            campaign_id=self.table.campaign_id,
            user=self.user,
            token=token,
            batch=batch,
        )

    def set_initiative(self, content):
        combat.set_initiative(self.table, content, self.user, self.is_gm)

    def begin_combat(self, content):
        combat.begin(self.table, self.is_gm)

    def next_turn(self, content):
        combat.step(self.table, 1, self.user, self.is_gm)

    def previous_turn(self, content):
        combat.step(self.table, -1, self.user, self.is_gm)

    def activate_combatant(self, content):
        combat.activate(self.table, content.get("token_id"), self.is_gm)

    def end_combat(self, content):
        combat.end(self.table, self.is_gm)

    def table_message(self, event):
        if event.get("exclude") == self.channel_name:
            return
        if not self.is_still_member():
            return
        message = event["message"]
        if message["type"] == "table.updated":
            self.cursors = message["table"].get("cursors", True) is not False
        elif message["type"] == "cursor" and not self.cursors:
            return
        changed = None
        if message["type"] == "object.upserted":
            changed = message["object"]["id"]
        elif message["type"] == "object.deleted":
            changed = message["id"]
        if changed is not None:
            self.preview_checks.pop(uuid.UUID(changed), None)
        self.send_json(message)
