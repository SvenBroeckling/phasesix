"""3D props on the table: the library per campaign, prop objects' data and size.

The library (``TableProp``) is editorial content kept in the admin; a campaign
sees the active props of its world, epoch and extensions plus the core
(``TablePropQuerySet.for_campaign``); a master plot's table those of the plot. A table object of kind ``prop`` names
one by ``data.prop``; ``data.light`` (default true) switches its light off.
See "3D props" in README.md.
"""

from django.db.models import Q
from django.utils.translation import gettext as _

from apps.table import protocol
from apps.table.models import TableObject, TableProp
from apps.table.protocol import ProtocolError

# A prop off any grid, and the smallest one on a grid, in px.
DEFAULT_SIZE = 64
MIN_SIZE = 24
FEET_PER_METRE = 1 / 0.3048
DATA_KEYS = ("prop", "light")


def library(campaign):
    """The props a campaign's GM picks from, in library order."""
    return [prop.as_dict() for prop in TableProp.objects.for_campaign(campaign)]


def state_props(table):
    """``state.props``: the campaign's props plus every prop an object of the table uses.

    Props used on the table come along even when they are no longer active
    or belong to another world, so what lies on the table still renders.
    """
    used = {
        data.get("prop")
        for data in table.tableobject_set.filter(
            kind=TableObject.KIND_PROP
        ).values_list("data", flat=True)
        if isinstance(data, dict)
    }
    available = TableProp.objects.for_campaign(table.scope).values("pk")
    props = TableProp.objects.filter(
        Q(pk__in=available) | Q(identifier__in=used - {None})
    )
    return {prop.identifier: prop.as_dict() for prop in props}


def available_prop(table, identifier):
    """The active prop ``identifier`` of the table's campaign; raise if there is none."""
    if not isinstance(identifier, str):
        raise ProtocolError(_("unknown prop"))
    prop = (
        TableProp.objects.for_campaign(table.scope)
        .filter(identifier=identifier)
        .first()
    )
    if prop is None:
        raise ProtocolError(_("unknown prop"))
    return prop


def prop_data(table, current, patch):
    """Check a prop object's ``data`` patch; a changed ``prop`` must be available."""
    unknown = sorted(set(patch) - set(DATA_KEYS))
    if unknown:
        raise ProtocolError(
            _("unknown prop data %(keys)s") % {"keys": ", ".join(unknown)}
        )
    if "light" in patch and not isinstance(patch["light"], bool):
        raise ProtocolError(_("light must be a boolean"))
    if "prop" in patch and patch["prop"] != (current or {}).get("prop"):
        available_prop(table, patch["prop"])
    return patch


def box_size(table, prop, x, y):
    """The square box (px) of ``prop`` dropped at x/y.

    On a battlemap: ``size`` metres in the grid's unit, divided by the cell's
    ``amount`` and times its ``size`` in px, at least ``MIN_SIZE``. Off the
    maps: ``DEFAULT_SIZE``.
    """
    battlemap = protocol.battlemap_at(protocol._battlemaps(table), x, y)
    if battlemap is None:
        return DEFAULT_SIZE
    grid = battlemap.data.get("grid") or {}
    try:
        amount = protocol.clean_amount(grid.get("amount", 1))
        unit = protocol.clean_unit(grid.get("unit", "m"))
    except ProtocolError:
        amount, unit = 1, "m"
    length = prop.size * FEET_PER_METRE if unit == "ft" else prop.size
    px = length / amount * protocol._grid_size(battlemap)
    return max(MIN_SIZE, round(px, 2))
