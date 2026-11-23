"""Spent protection of one fighting instance of a foe: a companion or a table token.

A foe's ``FoeProtection`` rows say how many points of each kind of protection
it has. Every instance of the foe spends and restores its own points; what it
has spent is a mapping of the protection type's id, as a string (the way JSON
stores keys), to the points spent:

    {"1": 2, "4": 1}

- A companion keeps it in ``CharacterFoe.protection_used``.
- A foe token on a table keeps it in ``TableObject.data["protection_used"]``,
  beside ``data["health"]``; a missing key means nothing is spent.

Stored mappings only hold kinds the foe has, with 1 up to the foe's value:
``normalized`` drops everything else, and ``spend``, ``restore`` and
``restore_all`` return normalized mappings. A foe whose protection was lowered
or removed after some was spent therefore never shows more spent than it has,
and spent points of a removed kind go with the next write. Reading with
``states`` clamps as well, so a stale mapping is harmless. Token data may
come from any client allowed to write ``data``: a ``used`` that is not a dict
counts as ``{}``, and a count that is not an int (a bool, a float such as
infinity, a string) counts as 0.

Spent protection stays spent until it is restored, as a character's riot gear
does; nothing refreshes it by combat round.

The functions take the foe's protection rows (``foe.foeprotection_set.all()``,
in their order, ``protection_type`` loaded) and never touch the database,
except ``change_companion``, which goes through the companion's own methods.

The endpoints that spend, restore or restore all (a companion's on the
character sheet, a foe token's and a pet token's on the table) share
``ACTIONS``, ``change`` or ``change_companion``, and their JSON answers,
``answer`` and ``refusal``.
"""

from dataclasses import dataclass

from django.utils.translation import gettext

#: What the protection endpoints do, by the ``action`` of their URL.
ACTIONS = ("spend", "restore", "restore-all")


@dataclass(frozen=True)
class ProtectionState:
    """One kind of a foe's protection with the points one instance spent."""

    protection: object  # a FoeProtection
    used: int

    @property
    def protection_type(self):
        return self.protection.protection_type

    @property
    def value(self):
        return self.protection.value

    @property
    def available(self):
        return self.value - self.used


def type_key(protection_type):
    """The mapping key of a ``ProtectionType``, a ``FoeProtection`` or an id."""
    if hasattr(protection_type, "protection_type_id"):
        return str(protection_type.protection_type_id)
    return str(getattr(protection_type, "pk", protection_type))


def _is_count(value):
    # As ``token_health`` reads a token's health: a bool is no number.
    return isinstance(value, int) and not isinstance(value, bool)


def _spent(used, key):
    """The points spent of ``key``; anything but an int in a dict counts as 0."""
    value = used.get(key, 0) if isinstance(used, dict) else 0
    return value if _is_count(value) else 0


def states(protections, used):
    """A ``ProtectionState`` per protection row, its spent points clamped to 0..value."""
    return [
        ProtectionState(
            protection,
            min(max(_spent(used, type_key(protection)), 0), protection.value),
        )
        for protection in protections
    ]


def normalized(protections, used):
    """``used`` with only the foe's kinds and 1 up to each kind's value."""
    return {
        type_key(state.protection): state.used
        for state in states(protections, used)
        if state.used
    }


def _change(protections, used, protection_type, amount, sign):
    if not _is_count(amount) or amount < 1:
        raise ValueError("The amount must be an integer of at least 1")
    key = type_key(protection_type)
    rows = list(protections)
    current = normalized(rows, used)
    if not any(type_key(row) == key for row in rows):
        raise ValueError(f"The foe has no protection of type {key}")
    # From the clamped state: a lowered value restores from what it allows.
    current[key] = current.get(key, 0) + sign * amount
    return normalized(rows, current)


def spend(protections, used, protection_type, amount=1):
    """``used`` after spending ``amount`` points of ``protection_type``, at most
    what is left. ``ValueError`` if the foe has no such protection or the
    amount is not an integer of at least 1 (a bool or a string included)."""
    return _change(protections, used, protection_type, amount, 1)


def restore(protections, used, protection_type, amount=1):
    """``used`` after restoring ``amount`` spent points of ``protection_type``,
    at most what was spent. ``ValueError`` as for ``spend``."""
    return _change(protections, used, protection_type, amount, -1)


def restore_all():
    """The mapping with every point restored."""
    return {}


def change(action, protections, used, protection_type=None):
    """``used`` after the endpoint ``action`` (``ACTIONS``) on one point of
    ``protection_type`` (none for restore-all); ``ValueError`` as for
    ``spend``."""
    if action == "restore-all":
        return restore_all()
    step = spend if action == "spend" else restore
    return step(protections, used, protection_type)


def change_companion(companion, action, protection_type=None):
    """The endpoint ``action`` on a companion (``CharacterFoe``) through its
    ``spend_protection``, ``restore_protection`` or
    ``restore_all_protection``, which save it; returns its new
    ``protection_rows``. Lock the row first, as those methods say."""
    if action == "restore-all":
        return companion.restore_all_protection()
    if action == "spend":
        return companion.spend_protection(protection_type)
    return companion.restore_protection(protection_type)


def answer(rows):
    """The protection endpoints' answer for ``rows`` (``ProtectionState``s):
    ``{"status": "ok", "protection": [{"protection_type", "value", "used",
    "available"}]}``."""
    return {
        "status": "ok",
        "protection": [
            {
                "protection_type": row.protection_type.id,
                "value": row.value,
                "used": row.used,
                "available": row.available,
            }
            for row in rows
        ],
    }


def refusal():
    """Their answer (with status 400) for a kind of protection the foe lacks."""
    return {"error": gettext("This foe has no such protection.")}
