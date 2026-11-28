"""The power of a character's body modifications: what draws and what goes offline.

The rule (rulebook "Energie", decided 2026-11-28 as a brownout):

- Passive modifications are always switched on; activatable ones only when
  the player switches them on.
- The supply is the lineage's energy, the energy modifiers and what the
  switched-on producers (a negative consumption) feed in.
- While the switched-on consumers want more than the supply, consumers go
  offline. In keep order (``power_priority`` high to low, then the oldest
  installed first, so the newest goes offline first) each consumer stays
  powered when it still fits into what is left, otherwise it is offline.
- Producers and neutral modifications never go offline.
- An offline modification draws nothing, its modifiers don't count and its
  rolls are off, like a switched-off one; its bio strain still counts.

``body_modification_power`` is the one place this is computed; the sheet, the
sidebars, the PDF and the MCP read its ``Power`` through
``Character.body_modification_power``.
"""

from dataclasses import dataclass, field

ON = "on"
OFF = "off"
OFFLINE = "offline"


def starts_switched_on(body_modification):
    """A new row is on for a passive modification and off for an activatable
    one, which has to be activated first."""
    return body_modification.activation == "p"


def is_switched_on(row):
    """Passive modifications are always on, activatable ones when switched on."""
    return row.body_modification.activation == "p" or row.is_active


def energy_use(row):
    """The modification's consumption in mA; negative when it produces."""
    return row.body_modification.energy_consumption_ma or 0


def keep_order_key(row):
    """Kept powered first: high priority, then the oldest installed."""
    return (-row.power_priority, row.created_at, row.pk)


@dataclass(frozen=True)
class Power:
    """The energy balance of a character's body modifications.

    ``supply`` is what the lineage, the modifiers and the producers give;
    ``demand`` what the powered consumers draw; ``wanted`` what every
    switched-on consumer would draw. ``offline`` are the rows without power,
    in keep order.
    """

    supply: int = 0
    demand: int = 0
    wanted: int = 0
    states: dict = field(default_factory=dict)
    offline: tuple = ()

    @property
    def balance(self):
        """What is left of the supply after the powered consumers."""
        return self.supply - self.demand

    @property
    def shortfall(self):
        """How much the switched-on consumers lack (0 without a deficit)."""
        return max(self.wanted - self.supply, 0)

    @property
    def offline_ids(self):
        return frozenset(row.pk for row in self.offline)

    def state(self, row):
        """``ON``, ``OFF`` (switched off) or ``OFFLINE`` (switched on, no power)."""
        return self.states.get(row.pk, ON if is_switched_on(row) else OFF)

    def is_powered(self, row):
        return self.state(row) == ON


def body_modification_power(rows, base_supply=0):
    """The ``Power`` of the body modification ``rows`` with ``base_supply`` mA
    from the lineage and the energy modifiers."""
    states = {}
    supply = base_supply
    consumers = []
    for row in rows:
        if not is_switched_on(row):
            states[row.pk] = OFF
            continue
        states[row.pk] = ON
        if energy_use(row) < 0:
            supply -= energy_use(row)
        elif energy_use(row) > 0:
            consumers.append(row)

    left = supply
    offline = []
    for row in sorted(consumers, key=keep_order_key):
        if energy_use(row) <= left:
            left -= energy_use(row)
        else:
            states[row.pk] = OFFLINE
            offline.append(row)
    wanted = sum(energy_use(row) for row in consumers)
    return Power(
        supply=supply,
        demand=supply - left,
        wanted=wanted,
        states=states,
        offline=tuple(offline),
    )
