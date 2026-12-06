"""Rolls made outside the table (character sheets, the GM's panels) on the campaign's tables."""

import uuid

from taflor_server import api

from apps.table_phasesix import bridge


def broadcast_roll(
    roll_obj, user=None, foe_token_id=None, token=None, batch=None, initiative=True
):
    """Show a saved ``campaigns.Roll`` on every table of its campaign.

    TODO(SW-dice): through ``api.broadcast_roll`` with the ``phasesix`` dice system's
    ``RollResult`` (faces in throw order, classes, ``ext.phasesix``), the token's id for a
    token roll and no name of a hidden token for players (Taflor T29, S4-E7). Until then
    sheet rolls reach the campaign page and Discord, not the tables.
    """
    return None


def foe_token_of(campaign, token_id):
    """``token_id`` as a string if it names a foe token on a table of ``campaign``.

    Else None, also for malformed ids (the GM's foe panel sends it as ``foe_token`` with
    its rolls).
    """
    if campaign is None or not isinstance(token_id, str):
        return None
    try:
        token_id = uuid.UUID(token_id)
    except ValueError:
        return None
    exists = (
        bridge.object_model()
        .objects.filter(
            pk=token_id,
            kind=api.KIND_TOKEN,
            phasesix_link__foe__isnull=False,
            table__in=bridge.tables_of(campaign),
        )
        .exists()
    )
    return str(token_id) if exists else None
