import json
import logging
import uuid

from asgiref.sync import async_to_sync
from channels.generic.websocket import WebsocketConsumer
from django.db import transaction
from django.db.models import Max

from apps.table import protocol
from apps.table.models import Table, TableObject
from apps.table.protocol import ProtocolError

logger = logging.getLogger(__name__)


class TableConsumer(WebsocketConsumer):
    """Server-authoritative sync of one table.

    Every change is validated, permission checked and persisted here before it
    is broadcast. The GM socket joins the ``gm`` group, player sockets join the
    ``players`` group, which never receives hidden objects.
    """

    def connect(self):
        self.table = None
        user = self.scope.get("user")
        table = (
            Table.objects.select_related("campaign")
            .filter(pk=self.scope["url_route"]["kwargs"]["table_id"])
            .first()
        )
        if table is None or not table.may_view(user):
            self.close()
            return

        self.table = table
        self.user = user
        self.is_gm = table.is_gm(user)
        self.group = table.gm_group if self.is_gm else table.players_group
        async_to_sync(self.channel_layer.group_add)(self.group, self.channel_name)
        self.accept()
        self.send_state()

    def disconnect(self, code):
        if self.table is not None:
            async_to_sync(self.channel_layer.group_discard)(
                self.group, self.channel_name
            )

    def send_json(self, content):
        self.send(text_data=json.dumps(content))

    def send_state(self):
        objects = self.table.tableobject_set.prefetch_related("controlled_by")
        if not self.is_gm:
            objects = objects.filter(hidden=False)
        self.send_json(
            {
                "type": "state",
                "server_time": protocol.server_time(),
                "me": {"user_id": self.user.pk, "is_gm": self.is_gm},
                "table": self.table.as_dict(),
                "objects": [obj.as_dict() for obj in objects],
            }
        )

    def send_error(self, message, object_id=None):
        error = {"type": "error", "message": message}
        if object_id is not None:
            error["id"] = object_id
        self.send_json(error)

    handlers = {
        "object.update": "update_object",
        "object.preview": "preview_object",
        "object.create": "create_object",
        "object.delete": "delete_object",
    }

    def receive(self, text_data=None, bytes_data=None):
        try:
            content = json.loads(text_data or "")
        except (ValueError, RecursionError):
            self.send_error("invalid json")
            return
        message_type = content.get("type") if isinstance(content, dict) else None
        if not isinstance(message_type, str) or message_type not in self.handlers:
            self.send_error("unknown message type")
            return

        object_id = content.get("id")
        if not isinstance(object_id, str) or len(object_id) > 64:
            object_id = None
        try:
            getattr(self, self.handlers[message_type])(content)
        except ProtocolError as error:
            self.send_error(str(error), object_id)
        except Exception:
            # A malformed message must never take the socket down.
            logger.exception(
                "Table %s: failed to handle %s", self.table.pk, message_type
            )
            self.send_error("invalid message", object_id)

    def get_object(self, content, queryset=None):
        """The object named by ``content["id"]`` as far as this user may see it."""
        try:
            object_id = uuid.UUID(str(content.get("id")))
        except ValueError:
            raise ProtocolError("unknown object") from None
        queryset = queryset if queryset is not None else TableObject.objects.all()
        queryset = queryset.filter(table=self.table, pk=object_id)
        if not self.is_gm:
            queryset = queryset.filter(hidden=False)
        obj = queryset.select_related("table", "character").first()
        if obj is None:
            raise ProtocolError("unknown object")
        return obj

    def require_gm(self):
        if not self.is_gm:
            raise ProtocolError("only the game master may do this")

    def check_player_may_move(self, obj):
        if self.is_gm:
            return
        if obj.locked or not obj.is_controlled_by(self.user):
            raise ProtocolError("not allowed to move this object")

    def update_object(self, content):
        fields = protocol.GM_FIELDS if self.is_gm else protocol.PLAYER_FIELDS
        with transaction.atomic():
            # Lock only the object row: PostgreSQL refuses FOR UPDATE on the
            # nullable side of the outer joins select_related adds.
            locked = TableObject.objects.select_for_update(of=("self",))
            obj = self.get_object(content, locked)
            self.check_player_may_move(obj)
            patch = protocol.clean_patch(self.table, content.get("patch"), fields)
            was_hidden = obj.hidden
            protocol.apply_patch(obj, patch)
        protocol.broadcast_upserted(obj, was_hidden=was_hidden)

    def preview_object(self, content):
        obj = self.get_object(content)
        self.check_player_may_move(obj)
        patch = protocol.clean_patch(
            self.table, content.get("patch"), protocol.TRANSFORM_FIELDS
        )
        protocol.broadcast_preview(obj, patch, self.user.pk, exclude=self.channel_name)

    def create_object(self, content):
        self.require_gm()
        kind = content.get("kind")
        if kind not in protocol.CREATE_KINDS:
            raise ProtocolError("unknown kind")
        values = {
            key: value for key, value in content.items() if key not in ("type", "kind")
        }
        patch = protocol.clean_patch(self.table, values, protocol.CREATE_FIELDS)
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

    def delete_object(self, content):
        self.require_gm()
        obj = self.get_object(content)
        object_id, was_hidden = obj.pk, obj.hidden
        obj.delete()
        if obj.file:
            obj.file.delete(save=False)
        protocol.broadcast_deleted(self.table, object_id, was_hidden)

    def table_message(self, event):
        if event.get("exclude") == self.channel_name:
            return
        self.send_json(event["message"])
