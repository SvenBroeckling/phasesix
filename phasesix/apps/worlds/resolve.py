"""The world a campaign, plot or character is set in.

A campaign without a core world has its own world (``Campaign.world``), which
has no extension: its rules stay on the campaign's world extension. Everything
else finds its world through its world extension. Use these for the wiki of a
campaign, plot or character; rules content stays scoped by extensions.
"""

from apps.worlds.models import World


def extension_world(extension_id):
    """The world of a world extension, an active one first, or ``None``."""
    if extension_id is None:
        return None
    return (
        World.objects.filter(extension_id=extension_id)
        .order_by("-is_active", "pk")
        .first()
    )


def campaign_world(campaign):
    """The campaign's own world, else the world of its world extension."""
    if campaign is None:
        return None
    if campaign.world_id:
        return campaign.world
    return extension_world(campaign.world_extension_id)


def plot_world(plot, campaign=None):
    """The world of the plot's campaign (or ``campaign``); a master's by extension."""
    campaign = campaign or (plot.campaign if plot and plot.campaign_id else None)
    if campaign is not None:
        return campaign_world(campaign)
    return extension_world(plot.world_extension_id) if plot else None


def character_world(character):
    """The world of the character's campaign (a plot NPC's: its plot's), else
    of its world extension."""
    campaign = character.pc_or_npc_campaign
    if campaign is not None:
        return campaign_world(campaign)
    extension = character.world
    return extension_world(extension.pk if extension else None)
