"""The "Open campaign table" action for the campaign and character pages.

Those pages only load this library and include the tags, so they never import
table internals.
"""

from django import template
from django.urls import reverse

from apps.table.models import Table

register = template.Library()


def campaign_table_link(campaign, user, gm_only=False):
    """Where the table action of ``campaign`` leads ``user``, or None to hide it.

    Returns ``{"url", "list_url", "has_table"}``. ``url`` is the
    campaign's most recently modified table; without a table it is the list
    page for the GM (where the create card is) and the action is hidden for
    players. ``gm_only`` hides it from players altogether (NPC pages).
    """
    if campaign is None or not user or not user.is_authenticated:
        return None
    is_gm = campaign.may_edit(user)
    if not is_gm and (gm_only or not campaign.is_player(user)):
        return None
    table_id = (
        Table.objects.filter(campaign=campaign)
        .order_by("-modified_at", "-pk")
        .values_list("pk", flat=True)
        .first()
    )
    if table_id is None and not is_gm:
        return None
    list_url = reverse("table:list", kwargs={"campaign_slug": campaign.slug})
    return {
        "url": list_url
        if table_id is None
        else reverse("table:detail", kwargs={"pk": table_id}),
        "list_url": list_url,
        "has_table": table_id is not None,
    }


def character_table_link(character, user):
    """The table action for a character page: the PC's campaign for its GM and
    players, an NPC's campaign for its GM only."""
    if character.campaign_id:
        return campaign_table_link(character.campaign, user)
    if character.npc_campaign_id:
        return campaign_table_link(character.npc_campaign, user, gm_only=True)
    return None


@register.inclusion_tag("table/_open_table_action.html", takes_context=True)
def campaign_table_action(context, campaign):
    return {"link": campaign_table_link(campaign, context["request"].user)}


@register.inclusion_tag("table/_open_table_action.html", takes_context=True)
def character_table_action(context, character):
    return {"link": character_table_link(character, context["request"].user)}
