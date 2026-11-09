"""Named views a user saves on a table, each only for themselves.

The GM and every player keep up to ``MAX_SAVED_VIEWS`` views per table:
``{id, name, x, y, scale}``, where ``id`` is the client's key and x, y and
scale are cleaned like the table's start view. The client replaces its whole
list with ``saved_views.set``; every socket of that user at the table (their
other tabs too), and nobody else, gets ``saved_views.updated``. Viewers have
none. The state message carries the user's list as ``saved_views``.
"""

import re

from django.db import transaction
from django.utils.translation import gettext as _

from apps.table.models import SavedView, Table
from apps.table.operations import after_commit
from apps.table.protocol import ProtocolError, group_send
from apps.table.table_settings import clean_start_view

MAX_SAVED_VIEWS = 24
MAX_NAME = SavedView._meta.get_field("name").max_length
KEY_RE = re.compile(r"[0-9A-Za-z_-]{1,32}")


def clean_saved_view(value):
    """One view ``{id, name, x, y, scale}``, name stripped, numbers rounded."""
    if not isinstance(value, dict) or set(value) != {"id", "name", "x", "y", "scale"}:
        raise ProtocolError(
            _("a saved view must be an object with id, name, x, y and scale")
        )
    key = value["id"]
    if not isinstance(key, str) or not KEY_RE.fullmatch(key):
        raise ProtocolError(_("a saved view needs a short id"))
    name = value["name"].strip() if isinstance(value["name"], str) else ""
    if not 1 <= len(name) <= MAX_NAME:
        raise ProtocolError(
            _("a saved view's name must have 1 to %(max)s characters")
            % {"max": MAX_NAME}
        )
    view = clean_start_view({axis: value[axis] for axis in ("x", "y", "scale")})
    return {"id": key, "name": name, **view}


def clean_saved_views(value):
    """A user's whole list of views, in their order."""
    if not isinstance(value, list):
        raise ProtocolError(_("saved_views must be a list"))
    if len(value) > MAX_SAVED_VIEWS:
        raise ProtocolError(
            _("you can keep at most %(max)s saved views on a table")
            % {"max": MAX_SAVED_VIEWS}
        )
    views = [clean_saved_view(view) for view in value]
    if len({view["id"] for view in views}) != len(views):
        raise ProtocolError(_("saved views must have different ids"))
    return views


def saved_views(table, user):
    """``user``'s views on ``table``, always a list (empty for anonymous viewers)."""
    if user is None or not user.is_authenticated:
        return []
    return [view.as_dict() for view in table.saved_views.filter(user=user)]


def replace_saved_views(table, user, value):
    """Replace ``user``'s views on ``table`` and tell that user's sockets."""
    views = clean_saved_views(value)
    with transaction.atomic():
        # One user's tabs replace their list one after the other.
        Table.objects.select_for_update().filter(pk=table.pk).exists()
        SavedView.objects.filter(table=table, user=user).delete()
        SavedView.objects.bulk_create(
            SavedView(
                table=table,
                user=user,
                key=view["id"],
                name=view["name"],
                x=view["x"],
                y=view["y"],
                scale=view["scale"],
                position=position,
            )
            for position, view in enumerate(views)
        )
        after_commit(broadcast_saved_views, table, user.pk, views)
    return views


def broadcast_saved_views(table, user_id, views):
    group_send(
        table.user_group(user_id),
        {"type": "saved_views.updated", "saved_views": views},
    )
