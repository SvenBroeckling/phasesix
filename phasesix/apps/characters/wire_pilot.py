"""Kabelpilot / wire pilot (rulebook "Drohnen, Autopilot und Kabelpiloten", the Datenbuchse's rules).

A character with a working data jack (a body modification with ``allows_wire_piloting``, switched on and powered in
``apps.characters.energy``) jacks into one of their vehicles or drones (``CharacterVehicle.jacked_in``). While jacked
in they roll one die more on Driving, the vehicle gets an extra action, and if it crashes the wire pilot gains
Geschockt 2. One vehicle at a time. When the jack stops working (switched off, an energy deficit, ICE switching it
off, removed) the wire pilot is jacked out at once: ``is_jacked_in`` only counts the stored flag while the jack works,
and ``jack_out_if_unplugged`` clears it after body modification changes.
"""

#: One more die on Driving while jacked in.
DRIVING_BONUS = 1


def can_wire_pilot(character):
    """Whether the character has a data jack that works now."""
    power = character.body_modification_power()
    return any(
        power.state(row) == "on"
        for row in character.characterbodymodification_set.select_related(
            "body_modification"
        )
        if row.body_modification.allows_wire_piloting
    )


def is_jacked_in(row, can_pilot=None):
    """Whether the character steers the vehicle ``row`` as a wire pilot now: jacked in, with a working jack.
    ``can_pilot`` is ``can_wire_pilot(row.character)`` when the caller has it already."""
    if not row.jacked_in:
        return False
    return can_wire_pilot(row.character) if can_pilot is None else can_pilot


def jack_in(row):
    """Jack the character into ``row``, and out of any other of their vehicles (one at a time)."""
    row.character.charactervehicle_set.exclude(pk=row.pk).filter(jacked_in=True).update(
        jacked_in=False
    )
    row.jacked_in = True
    row.save(update_fields=["jacked_in"])


def jack_out_if_unplugged(character):
    """Clear the jacked-in vehicles of a character whose jack no longer works (after switching, removing or adding
    a body modification, which can cause an energy deficit)."""
    if character.charactervehicle_set.filter(
        jacked_in=True
    ).exists() and not can_wire_pilot(character):
        character.charactervehicle_set.filter(jacked_in=True).update(jacked_in=False)
