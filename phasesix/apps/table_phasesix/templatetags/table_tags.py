"""The "Open campaign table" action for the campaign and character pages, and
"Watch table" for viewers of a world viewable campaign.

Those pages only load this library and include the tags, so they never import
table internals.
"""

from django import template
from django.urls import reverse

from apps.table_phasesix import bridge

register = template.Library()


@register.filter
def has_tables(record):
    """Whether a campaign or plot has a table."""
    return bridge.tables_of(record).exists()


def campaign_table_link(campaign, user, gm_only=False, viewers=False):
    """Where the table action of ``campaign`` leads ``user``, or None to hide it.

    Returns ``{"url", "open_url", "list_url", "has_table", "campaign_id"}``. While the
    campaign's game is archived, its GM and players get ``{"archived": True, "list_url",
    "manage_url", "campaign_id"}`` instead, ``manage_url`` (the game's management screen,
    where it is restored) for the GM only, and viewers get nothing.
    ``url`` is the campaign's most recently modified table, or None when the
    campaign has none yet: then the button posts to ``open_url``, which
    creates the first table. ``gm_only`` hides the action from players (NPC
    pages). With ``viewers``, anyone else gets ``{"url", "has_table",
    "viewer", "campaign_id"}`` to watch the newest table of a world viewable
    campaign; without a table they get nothing, they never create one.
    """
    if campaign is None:
        return None
    participant = bool(user and user.is_authenticated) and (
        campaign.may_edit(user) or (not gm_only and campaign.is_player(user))
    )
    if not participant and not (
        viewers and campaign.visibility == campaign.Visibility.PUBLIC
    ):
        return None
    archived = bridge.archived_game(campaign)
    if archived is not None:
        if not participant:
            return None
        is_gm = campaign.may_edit(user)
        return {
            "archived": True,
            "list_url": reverse("table:list", kwargs={"campaign_slug": campaign.slug}),
            "manage_url": bridge.game_screen_url(archived) if is_gm else None,
            "campaign_id": campaign.pk,
        }
    table = bridge.newest_table(campaign)
    table_id = table.pk if table is not None else None
    if not participant:
        if table_id is None:
            return None
        return {
            "url": reverse("table:detail", kwargs={"pk": table_id}),
            "has_table": True,
            "viewer": True,
            "campaign_id": campaign.pk,
        }
    return {
        "url": None
        if table_id is None
        else reverse("table:detail", kwargs={"pk": table_id}),
        "open_url": reverse("table:open", kwargs={"campaign_slug": campaign.slug}),
        "list_url": reverse("table:list", kwargs={"campaign_slug": campaign.slug}),
        "has_table": table_id is not None,
        "campaign_id": campaign.pk,
    }


def character_table_link(character, user):
    """The table action for a character page: the PC's campaign for its GM and
    players, an NPC's campaign for its GM only."""
    if character.campaign_id:
        return campaign_table_link(character.campaign, user)
    if character.npc_campaign_id:
        return campaign_table_link(character.npc_campaign, user, gm_only=True)
    return None


@register.inclusion_tag("table_phasesix/_open_table_action.html", takes_context=True)
def campaign_table_action(context, campaign):
    return {
        "link": campaign_table_link(campaign, context["request"].user, viewers=True),
        "csrf_token": context.get("csrf_token"),
    }


@register.inclusion_tag("table_phasesix/_open_table_action.html", takes_context=True)
def character_table_action(context, character):
    return {
        "link": character_table_link(character, context["request"].user),
        "csrf_token": context.get("csrf_token"),
    }
