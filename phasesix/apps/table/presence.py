"""Who is at a table right now: the GM, players and viewers, with their latency.

Every socket has an entry in the table's presence list, kept in the cache
(not in process memory), so it would hold with several websocket processes.
An entry carries the user, their role, the colour they chose and the round
trip time the client measures with ``presence.ping``. An entry whose socket
stopped sending heartbeats for ``STALE_SECONDS`` (a process died without a
disconnect) is dropped by the next change.

Clients get the list grouped by person (``people``): a user's sockets (two
tabs) are one person with their best latency and ``count``; every anonymous
viewer socket is a visitor of its own. The list is sent in ``state`` and as
``presence`` to the table's groups whenever it changes noticeably.
"""

import time
import uuid

from django.core.cache import cache
from django.utils.translation import gettext as _

from apps.table import preferences, protocol

# A visible client pings every 15 s, a hidden one (throttled timers) about
# every minute; an entry without a heartbeat for this long is dropped.
STALE_SECONDS = 150
# Pings closer together than this are dropped without a pong.
PING_MIN_INTERVAL = 5
# A round trip time is stored (and broadcast) only when it moved into
# another quality band or changed by more than this share and ``RTT_MIN_STEP`` ms.
RTT_CHANGE = 0.2
RTT_MIN_STEP = 10
# Quality bands the client shows: good below the first, fair below the second.
RTT_BANDS = (150, 400)
MAX_RTT = 60_000
# The read-modify-write of a table's list is short; a lock older than this
# belongs to a dead worker.
LOCK_SECONDS = 2
LOCK_ATTEMPTS = 200


def _key(table_id):
    return f"table-presence-{table_id}"


def _campaign_key(campaign_id):
    return f"table-presence-campaign-{campaign_id}"


def _locked(key, change):
    """Apply ``change(value)`` to a presence cache key under a short lock."""
    lock = f"{key}-lock"
    token = uuid.uuid4().hex
    for _attempt in range(LOCK_ATTEMPTS):
        if cache.add(lock, token, timeout=LOCK_SECONDS):
            break
        time.sleep(0.01)
    try:
        entries = cache.get(key) or {}
        entries = change(entries)
        cache.set(key, entries, timeout=STALE_SECONDS)
        return entries
    finally:
        if cache.get(lock) == token:
            cache.delete(lock)


def _fresh(entries, now):
    return {
        channel: entry
        for channel, entry in entries.items()
        if now - entry["seen"] <= STALE_SECONDS
    }


def entry_for(user, role):
    """A new socket's entry; anonymous viewers get a key of their own."""
    anonymous = user is None or not user.is_authenticated
    color = "" if anonymous else preferences.preferences(user)["color"]
    return {
        "key": f"a{uuid.uuid4().hex[:12]}" if anonymous else f"u{user.pk}",
        "user_id": None if anonymous else user.pk,
        "name": None if anonymous else user.get_username(),
        "role": role,
        "color": color or None,
        "rtt": None,
        "seen": time.time(),
    }


def _register_campaign_table(table):
    """Keep joined Tables discoverable after a reveal event has been sent.

    Old IDs expire individually. Each lookup still checks the table's fresh
    socket entries, so a disconnect never suppresses a reveal.
    """
    if table.campaign_id:
        now = time.time()

        def change(table_ids):
            return {
                **{
                    table_id: seen
                    for table_id, seen in table_ids.items()
                    if now - seen <= STALE_SECONDS
                },
                table.pk: now,
            }

        _locked(
            _campaign_key(table.campaign_id),
            change,
        )


def join(table, channel, entry):
    """Add a socket's entry; the people now at the table."""

    def change(entries):
        entries = _fresh(entries, entry["seen"])
        entries[channel] = entry
        return entries

    joined = people(_locked(_key(table.pk), change))
    _register_campaign_table(table)
    return joined


def leave(table, channel):
    """Drop a socket's entry; the people still at the table."""

    def change(entries):
        entries = _fresh(entries, time.time())
        entries.pop(channel, None)
        return entries

    return people(_locked(_key(table.pk), change))


def current(table):
    """The people at the table, without the stale entries."""
    return people(_fresh(cache.get(_key(table.pk)) or {}, time.time()))


def user_at_any_table(user_id, table_ids, campaign_id=None):
    """Whether a user has a fresh socket at any of these tables.

    The sender's table IDs cover existing tables; the campaign cache adds any
    table joined since send. Delivery needs cache reads, never a database query.
    """
    if user_id is None:
        return False
    table_ids = dict.fromkeys(table_ids)
    if campaign_id is not None:
        now = time.time()
        table_ids.update(
            {
                table_id: None
                for table_id, seen in (
                    cache.get(_campaign_key(campaign_id)) or {}
                ).items()
                if now - seen <= STALE_SECONDS
            }
        )
    if not table_ids:
        return False
    entries_by_table = cache.get_many([_key(table_id) for table_id in table_ids])
    now = time.time()
    return any(
        entry["user_id"] == user_id
        for entries in entries_by_table.values()
        for entry in _fresh(entries, now).values()
    )


def heartbeat(table, channel, entry, rtt):
    """Refresh a socket's entry with its latest round trip time (or None).

    Returns the people at the table when the list changed noticeably (a new
    rtt band, someone dropped as stale, the entry was missing), else None.
    """
    now = time.time()
    changed = False

    def change(entries):
        nonlocal changed
        fresh = _fresh(entries, now)
        changed = len(fresh) != len(entries)
        stored = fresh.get(channel)
        if stored is None:
            stored = dict(entry)
            changed = True
        if rtt is not None and noticeable(stored["rtt"], rtt):
            stored["rtt"] = rtt
            changed = True
        stored["seen"] = now
        fresh[channel] = stored
        return fresh

    entries = _locked(_key(table.pk), change)
    _register_campaign_table(table)
    return people(entries) if changed else None


def band(rtt):
    return sum(rtt >= limit for limit in RTT_BANDS)


def noticeable(before, after):
    """Whether a new round trip time is worth a broadcast."""
    if before is None:
        return True
    if band(before) != band(after):
        return True
    step = abs(after - before)
    return step >= RTT_MIN_STEP and step > before * RTT_CHANGE


def clean_rtt(value):
    """The client's round trip time in whole ms, or None when it sent none."""
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise protocol.ProtocolError(_("rtt must be a number"))
    if not 0 <= value <= MAX_RTT:
        raise protocol.ProtocolError(_("rtt is out of range"))
    return round(value)


ROLE_ORDER = {"gm": 0, "player": 1, "viewer": 2}


def people(entries):
    """The entries grouped by person: GM first, then players, then viewers,
    by name; visitors last."""
    grouped = {}
    for entry in entries.values():
        person = grouped.get(entry["key"])
        if person is None:
            grouped[entry["key"]] = {
                key: entry[key]
                for key in ("key", "user_id", "name", "role", "color", "rtt")
            } | {"count": 1}
            continue
        person["count"] += 1
        if entry["rtt"] is not None and (
            person["rtt"] is None or entry["rtt"] < person["rtt"]
        ):
            person["rtt"] = entry["rtt"]
        # One user's sockets share a role, except a player still viewing in an
        # old tab: the stronger role wins.
        if ROLE_ORDER.get(entry["role"], 3) < ROLE_ORDER.get(person["role"], 3):
            person["role"] = entry["role"]
    return sorted(
        grouped.values(),
        key=lambda person: (
            ROLE_ORDER.get(person["role"], 3),
            person["name"] is None,
            (person["name"] or "").lower(),
            person["key"],
        ),
    )


def broadcast(table, people_list, exclude=None):
    """Send the list to everyone at the table (viewers are in the players group)."""
    message = {"type": "presence", "people": people_list}
    protocol.group_send(table.gm_group, message, exclude=exclude)
    protocol.group_send(table.players_group, message, exclude=exclude)
