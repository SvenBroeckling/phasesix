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
    convert,
    dice,
    fog,
    operations,
    permissions,
    preferences,
    presence,
    props,
    protocol,
    saved_views,
    sources,
    table_settings,
    uploads,
)
from apps.table.models import PLOT_ITEM_RELATED, Table, TableObject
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
# At most DIE_LIMIT sets and rolls of dice per DIE_WINDOW seconds and socket;
# more are refused with the error code DIE_THROTTLED, so the client puts the
# die back.
DIE_LIMIT = 5
DIE_WINDOW = 2
DIE_THROTTLED = "die.throttled"
# At most FLING_LIMIT tossed objects (``object.update`` with ``fling``) per
# FLING_WINDOW seconds and socket, apart from DIE_LIMIT: a handful of a dozen
# rolling dice passes. More are refused with the error code FLING_THROTTLED.
FLING_LIMIT = 24
FLING_WINDOW = 2
FLING_THROTTLED = "fling.throttled"
# What a master plot's table, which has no players, does without.
PLAYER_ONLY_MESSAGES = ("view.pull",)
# What viewers, who change nothing, may still send.
VIEWER_MESSAGES = ("presence.ping",)


class TableConsumer(WebsocketConsumer):
    """Server-authoritative sync of one table.

    Every change is validated, permission checked and persisted here before it
    is broadcast. The GM socket joins the ``gm`` group, player sockets join the
    ``players`` group, which never receives hidden objects (hidden by the GM
    or in unexplored fog of war).

    The role is fixed at connect; the GM is the campaign's creator and stays
    one. A master plot's table has a GM (staff), no players, no viewers (they
    get a snapshot, ``apps.table.preview``) and no combat. A player's
    membership is checked again (at most every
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
        # Table JavaScript of another version (a tab from before a deploy, or
        # newer than a rolled back server): it learns the server's version and
        # is closed without state, groups or presence, and reloads the page.
        # A client that names no version was loaded before versions existed and
        # is served as before; that tolerance can go once version 2 has shipped.
        client_version = protocol.client_protocol_version(
            self.scope.get("query_string")
        )
        if client_version not in (None, protocol.PROTOCOL_VERSION):
            self.accept()
            self.send_protocol_version()
            self.close(code=protocol.CLOSE_PROTOCOL)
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
        # object id -> (expires, hidden from players, kind, error message or None)
        self.preview_checks = {}
        # monotonic times of the last accepted pings
        self.ping_times = deque(maxlen=PING_LIMIT)
        # monotonic times of the last accepted die sets and rolls
        self.die_times = deque(maxlen=DIE_LIMIT)
        # monotonic times of the last accepted tosses, one per object
        self.fling_times = deque(maxlen=FLING_LIMIT)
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
        # The user's own saved views reach all their sockets here; viewers have none.
        self.views_group = None if self.is_viewer else table.user_group(user.pk)
        if self.views_group:
            async_to_sync(self.channel_layer.group_add)(
                self.views_group, self.channel_name
            )
        # Who is at the table: this socket joins the list everyone else hears.
        self.presence = presence.entry_for(user, role)
        self.presence_at = None
        people = presence.join(table, self.channel_name, self.presence)
        self.accept()
        self.send_protocol_version()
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
        if self.table is not None and self.views_group:
            async_to_sync(self.channel_layer.group_discard)(
                self.views_group, self.channel_name
            )

    def send_json(self, content):
        self.send(text_data=json.dumps(content))

    def send_protocol_version(self):
        """The first message of every connection: what this server speaks."""
        self.send_json({"type": "protocol", "version": protocol.PROTOCOL_VERSION})

    def send_state(self, people):
        # Only the GM learns which images are kept as plot items.
        objects = self.table.tableobject_set.for_state(for_gm=self.is_gm)
        if not self.is_gm:
            objects = objects.visible_to_players()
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
                "objects": [obj.as_dict(for_gm=self.is_gm) for obj in objects],
                "showcase": protocol.get_showcase(self.table),
                "combat": combat.snapshot(combat.get_combat(self.table), self.is_gm),
                "props": props.state_props(self.table),
                "looks": preferences.table_looks(self.table),
                "presence": people,
                "saved_views": []
                if self.is_viewer
                else saved_views.saved_views(self.table, self.user),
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
        "object.convert": "convert_objects",
        "die.set": "set_die",
        "die.roll": "roll_die",
        "tokens.gather": "gather_character_tokens",
        "ping": "ping",
        "presence.ping": "presence_ping",
        "view.pull": "pull_view",
        "showcase.show": "show_showcase",
        "showcase.hide": "hide_showcase",
        "table.update": "update_table",
        "saved_views.set": "set_saved_views",
        "fog.reset": "reset_fog",
        "battlemap.remove": "remove_battlemap",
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
        # A socket that was refused in ``connect`` (no access, another protocol
        # version) has no table and changes nothing.
        if self.table is None:
            return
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
        return operations.get_object(
            self.table, content.get("id"), queryset, include_hidden=self.is_gm
        )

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
        if obj.kind == TableObject.KIND_MARKER:
            if permissions.may_edit_marker(obj, self.user, False):
                return
            raise ProtocolError(_("not allowed to move this object"))
        if not obj.locked and obj.is_controlled_by(self.user):
            return
        if obj.locked or not permissions.edits_all(
            allowed or permissions.current_permissions(self.table)
        ):
            raise ProtocolError(_("not allowed to move this object"))

    def update_object(self, content):
        """``object.update``; with ``fling`` a toss (``protocol.clean_fling``,
        ``operations.update_object``): it moves like any update, rolls a die
        only where ``die.roll`` would (``check_die_change``) and counts
        against the toss budget, not ``DIE_LIMIT``.
        """
        fling = None
        now = time.monotonic()
        if "fling" in content:
            fling = protocol.clean_fling(content["fling"])
            if (
                len(self.fling_times) == FLING_LIMIT
                and now - self.fling_times[0] < FLING_WINDOW
            ):
                object_id = content.get("id")
                self.send_error(
                    _("Not so fast: wait a moment before you toss again."),
                    object_id
                    if isinstance(object_id, str) and len(object_id) <= 64
                    else None,
                    code=FLING_THROTTLED,
                )
                return
        # The player's permissions, read once the object is locked.
        allowed = None

        def fields(obj):
            nonlocal allowed
            if self.is_gm:
                return protocol.GM_FIELDS
            allowed = permissions.current_permissions(self.table)
            self.check_player_may_move(obj, allowed)
            if obj.kind == TableObject.KIND_MARKER:
                return protocol.PLAYER_MARKER_FIELDS
            if permissions.edits_all(allowed):
                return protocol.PLAYER_EDIT_FIELDS
            return {
                TableObject.KIND_MEASURE: protocol.PLAYER_MEASURE_FIELDS,
                TableObject.KIND_PATH: protocol.PLAYER_PATH_FIELDS,
                TableObject.KIND_NOTE: protocol.PLAYER_NOTE_FIELDS,
                TableObject.KIND_DIE: protocol.PLAYER_DIE_FIELDS,
            }.get(obj.kind, protocol.PLAYER_FIELDS)

        def check(obj, patch):
            # A pet's health is its companion's (``operations.write_pet_health``):
            # besides the game master only who may edit the companion's
            # character changes it, even where players may edit everything.
            if (
                not self.is_gm
                and operations.is_pet_health_change(obj, patch)
                and not obj.character_foe.may_edit(self.user)
            ):
                raise ProtocolError(
                    _(
                        "only its owner or the game master may change a companion's health"
                    )
                )
            if not self.is_gm:
                protocol.strip_gm_data(patch)
            # A marker's data is checked by ``operations``; its owner may
            # change it whatever the table's permissions.
            if obj.kind == TableObject.KIND_MARKER:
                return
            if allowed is not None and not permissions.edits_all(allowed):
                permissions.check_update(
                    allowed,
                    obj,
                    patch.get("name", obj.name),
                    # apply_patch merges data into the stored data.
                    {**(obj.data or {}), **patch.get("data", {})},
                )

        obj, carried = operations.update_object(
            self.table,
            content.get("id"),
            content.get("patch"),
            fields=fields,
            check=check,
            include_hidden=self.is_gm,
            by=self.user.pk if self.user else None,
            fling=fling,
            roll_check=lambda obj: self.check_die_change(obj, allowed),
        )
        if fling is not None:
            self.fling_times.append(now)
        if carried:
            self.preview_checks.pop(obj.pk, None)
        for token in carried:
            self.preview_checks.pop(token.pk, None)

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
        """Whether players can't see the object, and its kind; raise if this user
        may not move it."""
        check = self.preview_checks.get(object_id)
        if check is None or check[0] < now:
            try:
                obj = self.get_object({"id": str(object_id)})
                self.check_player_may_move(obj)
                check = (
                    now + PREVIEW_CACHE_SECONDS,
                    obj.hidden_from_players,
                    obj.kind,
                    None,
                )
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
        # Players may create measures, markers and dice (and, if the GM allows,
        # notes and paths, or every kind). The marker's creator owns it; the
        # other kinds use controllers and ``permissions.check_create`` below.
        if kind == TableObject.KIND_GMINFO:
            # Never a player's, not even while they edit everything.
            self.require_gm()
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
        # Read once: the new die's default skin and the player's check use it.
        die_skin = dice.die_skin(self.user) if kind == TableObject.KIND_DIE else None

        def check(patch):
            if kind == TableObject.KIND_MARKER:
                # ``operations`` checked the data; the colour is the creator's.
                patch["data"]["color"] = protocol.marker_color(self.user)
            if self.is_gm:
                return
            protocol.strip_gm_data(patch)
            if kind == TableObject.KIND_MARKER:
                # Its creator owns it (``may_edit_marker``), no controllers.
                return
            if not edits_all:
                defaults = None
                if kind == TableObject.KIND_DIE:
                    # Any sides; the value and skin it shows unless chosen.
                    defaults = protocol.die_data(
                        None,
                        {"sides": patch["data"]["sides"]},
                        default_skin=die_skin,
                    )
                permissions.check_create(
                    allowed,
                    kind,
                    patch.get("name", ""),
                    patch.get("data", {}),
                    defaults=defaults,
                )
            # A player controls what they create, a die too.
            patch["controlled_by"] = [self.user]

        obj = operations.create_object(
            self.table,
            self.user,
            kind,
            values,
            fields=fields,
            check=check,
            die_skin=die_skin,
        )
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
        object deletes its file). A copy of an image kept as a handout or
        location links the same item: it is the same picture, so no second
        handout is made from it. Players copy what they may move and delete
        (``player_may_copy_or_delete``) but no object with an uploaded file, so
        they can't multiply what the table stores; their copies are theirs.
        Combat state and explored fog of war are not copied. The sender alone
        hears the new ids, in the order of ``ids``, after the upserts.
        """
        ids = protocol.clean_object_ids(content.get("ids"), protocol.MAX_DUPLICATE)
        point = protocol.clean_point(content)
        request = protocol.clean_request_id(content.get("request"))
        originals = self.table.tableobject_set.filter(pk__in=ids)
        if not self.is_gm:
            originals = originals.visible_to_players()
        originals = {
            obj.pk: obj
            for obj in originals.select_related(
                "character",
                "foe",
                "character_foe__foe",
                "character_foe__character",
                "character_vehicle__vehicle",
                "character_vehicle__character",
                *PLOT_ITEM_RELATED,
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
            # Before the copies are saved: see fog.lock.
            fog.lock(self.table)
            top = self.table.tableobject_set.aggregate(top=Max("z"))["top"]
            stacked = sorted(
                originals.values(), key=lambda obj: (obj.z, obj.created_at)
            )
            z = {obj.pk: (top or 0) + 1 + index for index, obj in enumerate(stacked)}
            for object_id in ids:
                source = originals[object_id]
                data = copy.deepcopy(source.data)
                if source.character_foe is not None:
                    # A pet's copy is the pet: its companion's health and
                    # spent protection, as on every token of it (signals).
                    data["health"] = sources.pet_health(source.character_foe)
                    data["protection_used"] = sources.pet_protection_used(
                        source.character_foe
                    )
                if source.character is not None:
                    # A character's copy shows its civic score (only where
                    # Sternlos is played) and status effects as they are now.
                    data.pop("civic", None)
                    data.pop("status_effects", None)
                    civic = sources.character_civic(source.character)
                    if civic is not None and sources.table_shows_civic(self.table):
                        data["civic"] = civic
                    status_effects = sources.character_status_effects(source.character)
                    if status_effects is not None:
                        data["status_effects"] = status_effects
                if source.kind == TableObject.KIND_MARKER:
                    # A copy is the copier's marker, in their colour.
                    data = protocol.marker_data(
                        {},
                        {
                            key: data[key]
                            for key in ("group", "style", "navigation")
                            if key in data
                        },
                    )
                    data["color"] = protocol.marker_color(self.user)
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
                    handout=source.handout,
                    location=source.location,
                    data=data,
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
                # A marker copy belongs to its creator alone (``may_edit_marker``).
                if source.kind != TableObject.KIND_MARKER:
                    obj.controlled_by.set(
                        source.controlled_by.all() if self.is_gm else [self.user]
                    )
                copies.append(obj)
            # Copied maps reveal around the tokens on them, copies in fog are fogged.
            operations.settle_new_objects(self.table, copies)
        for obj in copies:
            protocol.broadcast_upserted(obj, was_hidden=True)
        self.reply_after_broadcasts(
            {
                "type": "object.duplicated",
                "request": request,
                "ids": [str(obj.pk) for obj in copies],
            }
        )

    def convert_objects(self, content):
        """GM: turn notes into GM info or GM info into hidden notes, in place
        (``convert.convert_objects``). With a ``request`` tag the sender alone
        also hears ``object.converted`` with the ids, after the upserts."""
        self.require_gm()
        ids = protocol.clean_object_ids(content.get("ids"), convert.MAX_CONVERT)
        request = None
        if "request" in content:
            request = protocol.clean_request_id(content["request"])
        objects = convert.convert_objects(self.table, ids, content.get("to"))
        if request is not None:
            self.reply_after_broadcasts(
                {
                    "type": "object.converted",
                    "request": request,
                    "ids": [str(obj.pk) for obj in objects],
                }
            )

    def gather_character_tokens(self, content):
        """GM: place the existing PC and pet tokens around a world point atomically.

        On a battlemap that snaps they take its grid and cells
        (``protocol.gather_boxes``), so it carries them from then on."""
        self.require_gm()
        point = protocol.clean_point(content)
        with transaction.atomic():
            # Keep the same lock order as every table object update: fog, then rows.
            fog.lock(self.table)
            tokens = list(
                permissions.gatherable_character_tokens(self.table)
                .select_for_update(of=("self",))
                .order_by("pk")
            )
            locked = [token for token in tokens if token.locked]
            movable = [token for token in tokens if not token.locked]
            positions = protocol.gather_boxes(self.table, movable, point, locked)
            for token in movable:
                operations.update_object(
                    self.table,
                    token.pk,
                    positions[token.pk],
                    fields=("x", "y", "width", "height"),
                    include_hidden=True,
                    by=self.user.pk,
                )
        self.reply_after_broadcasts(
            {"type": "tokens.gathered", "moved": len(movable), "locked": len(locked)}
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
        operations.delete_object(self.table, obj)

    def set_die(self, content):
        """Turn a die to ``value`` (1 to its sides); see ``change_die``."""
        self.change_die(content, roll=False)

    def roll_die(self, content):
        """Roll a die: the server draws its value; see ``change_die``."""
        self.change_die(content, roll=True)

    def change_die(self, content, roll):
        """``die.set`` and ``die.roll`` of the die ``id``.

        The GM sets and rolls every die. A player only the unlocked dice they
        see and control (``check_player_may_move``: they placed it, or the GM
        made them a controller; every unlocked die with ``edit_all``) while
        the dice's ``value`` switch is on. Everyone who sees the die hears
        ``object.upserted`` with ``die: {action, value}``
        (``operations.change_die``). More than ``DIE_LIMIT`` per
        ``DIE_WINDOW`` are refused with the code ``DIE_THROTTLED``.
        """
        now = time.monotonic()
        if len(self.die_times) == DIE_LIMIT and now - self.die_times[0] < DIE_WINDOW:
            object_id = content.get("id")
            self.send_error(
                _("Not so fast: wait a moment before you set or roll a die again."),
                object_id
                if isinstance(object_id, str) and len(object_id) <= 64
                else None,
                code=DIE_THROTTLED,
            )
            return
        allowed = None if self.is_gm else permissions.current_permissions(self.table)
        operations.change_die(
            self.table,
            content.get("id"),
            None if roll else content.get("value"),
            roll=roll,
            check=lambda obj: self.check_die_change(obj, allowed),
            include_hidden=self.is_gm,
            by=self.user.pk,
        )
        self.die_times.append(now)

    def check_die_change(self, obj, allowed):
        """Refuse unless this user may set or roll the die ``obj`` (``allowed``:
        a player's permissions): the GM every die, a player the unlocked dice
        they control while the dice's ``value`` switch is on; with ``edit_all``
        every unlocked die they see, whatever the switch."""
        if self.is_gm:
            return
        if obj.locked:
            raise ProtocolError(_("This die is locked."))
        try:
            self.check_player_may_move(obj, allowed)
        except ProtocolError:
            raise ProtocolError(
                _("Only the game master and whoever controls a die may set or roll it.")
            ) from None
        permissions.check_die_change(allowed)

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
        self.table = operations.update_table(self.table, content.get("patch"))
        self.cursors = table_settings.cursors_enabled(self.table)

    def set_saved_views(self, content):
        """Replace this user's own saved views; their sockets get them back."""
        saved_views.replace_saved_views(
            self.table, self.user, content.get("saved_views")
        )

    def reset_fog(self, content):
        """GM: explore a battlemap's fog of war afresh (see ``fog.py``)."""
        self.require_gm()
        operations.reset_fog(self.table, self.get_object(content))

    def remove_battlemap(self, content):
        """GM: make a battlemap a plain image again (``operations.remove_battlemap``)."""
        self.require_gm()
        operations.remove_battlemap(self.table, self.get_object(content))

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
        combatants = combat.combatants_to_roll(
            self.table, content, self.user, self.is_gm
        )
        # The rolls of one request share a card in the dice tray.
        batch = str(uuid.uuid4()) if len(combatants) > 1 else None
        for combatant in combatants:
            token = combatant.token
            count = combat.initiative_dice(token)
            roll_obj = None
            if count is not None:
                roll_obj = dice.roll_for_token(
                    token, self.user, f"{max(count, 1)}d6", batch=batch
                )
            if roll_obj is None:
                self.send_error(
                    pgettext("table", "Roll your dice and enter the result"),
                    code=combat.MANUAL,
                )
                # Real dice: the client enters the rest by hand as well.
                if count is not None:
                    return
                continue
            combat.store_initiative(self.table, token.pk, roll_obj.get_sum())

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
