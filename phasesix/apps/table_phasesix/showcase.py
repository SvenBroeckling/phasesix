"""The image showcase on a campaign's tables (Taflor SPEC §6.6): the GM shows a plot item
from the campaign page."""

from taflor_server import api

from apps.table_phasesix import bridge
from apps.table_phasesix.host import showcase_image_url
from apps.worlds.shown import NO_VIEWER, Reader

#: What the showcase calls what it shows.
KIND_NPC = "npc"
KIND_PLOT_FOE = "plot_foe"
KIND_HANDOUT = "handout"
KIND_LOCATION = "location"


def showcase(kind, obj, campaign):
    """The showcase of ``obj`` (an NPC, foe, handout or location) for ``campaign``."""
    return {
        "kind": kind,
        "name": obj.name,
        "image_url": showcase_image_url(obj, Reader(NO_VIEWER, campaign=campaign)),
    }


def show_on_campaign_tables(campaign, item):
    """Show ``item`` (``showcase()``) on every table of ``campaign``."""
    game = bridge.game_of(campaign)
    if game is not None:
        api.show(game, item)


def users_at_tables(campaign):
    """The ids of the users at a table of ``campaign`` now."""
    return {
        person["user_id"]
        for table in bridge.tables_of(campaign)
        for person in api.people(table)
        if person.get("user_id") is not None
    }
