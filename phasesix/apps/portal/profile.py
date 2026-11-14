"""The character, NPC and campaign lists of a profile page.

``ProfileView`` shows them; the archive toggles (``characters:xhr_archive``,
``campaigns:xhr_archive``) render them again after a change, so a card moves
between a list and its "Archived" section in place.
"""

from django.template.loader import render_to_string

from apps.campaigns.models import Campaign

#: The blocks of the profile's lists, by key: their template, swapped by id
#: (``profile-<key>``), and the ids of their "Archived" sections.
PROFILE_LISTS = {
    "pcs": ("portal/_profile_pcs.html", "archived-characters"),
    "npcs": ("portal/_profile_npcs.html", "archived-npcs"),
    "campaigns": ("portal/_profile_campaigns.html", "archived-campaigns"),
}


def profile_lists(owner, viewer, world):
    """The lists of ``owner``'s profile as ``viewer`` sees them on ``world``'s
    site: each list and its archived part.

    What the owner archived shows to every visitor, in a collapsed "Archived"
    section of each list; it changes nobody's visibility.
    """
    may_edit = viewer == owner
    listed = owner.character_set.for_world(world)
    characters = listed.for_list_widget()
    pcs = characters.pc()
    context = {
        "may_edit": may_edit,
        "pcs": pcs.not_archived(),
        "archived_pcs": pcs.archived(),
        # The list widgets name a participants-only campaign only to who may
        # view it.
        "viewable_campaign_ids": listed.viewable_campaign_ids(viewer),
        # Every "Archived" section starts collapsed.
        "open_sections": set(),
    }
    # Plot NPCs and participants-only campaigns only for those who may open
    # them (Character.may_view_sheet, Campaign.may_view); the owner created
    # every NPC listed here and so sees them all. NPCs of a campaign the owner
    # archived are archived with it.
    npcs = characters.npc()
    archived_campaigns = Campaign.objects.archived_by(owner).values("pk")
    npc_lists = {
        "npcs": npcs.exclude(plot__campaign__in=archived_campaigns),
        "archived_npcs": npcs.filter(plot__campaign__in=archived_campaigns),
    }
    for key, npc_list in npc_lists.items():
        if not may_edit:
            npc_list = [
                npc
                for npc in npc_list.select_related("plot__campaign__created_by")
                if npc.may_view_sheet(viewer)
            ]
        context[key] = npc_list
    campaigns = (
        owner.campaign_set.for_world(world)
        .viewable_by(viewer)
        .select_related("epoch_extension", "world_extension")
        .prefetch_related("character_set")
    )
    context["campaigns"] = campaigns.not_archived_by(owner)
    context["archived_campaigns"] = campaigns.archived_by(owner)
    return context


def render_own_profile_lists(request, keys):
    """The blocks ``keys`` of the requesting user's own profile, as htmx
    out-of-band swaps. "Archived" sections the page had open (the ``open``
    parameters, see ``js/archive.js``) stay open."""
    context = profile_lists(request.user, request.user, request.world)
    context["oob"] = True
    known = {section for _template, section in PROFILE_LISTS.values()}
    context["open_sections"] = set(request.POST.getlist("open")) & known
    return "".join(
        render_to_string(PROFILE_LISTS[key][0], context, request=request)
        for key in keys
    )
