"""Providers of characters, campaigns, master plots, forum threads and profiles.

Only what their pages show to anyone who may open them is indexed: never
character notes or contacts, campaign plots or GM texts (decision 2, 3). The
"Mine" group (``owned``) holds the user's own characters, NPCs, campaigns and
master plots.
"""

from django.contrib.auth.models import User
from django.db.models import Q
from django.urls import reverse
from django.utils.translation import gettext_lazy as _

from apps.campaigns.models import Campaign
from apps.characters.models import Character
from apps.characters.models.character import IS_ORIGINAL
from apps.forum.models import Board, Post, Thread
from apps.plots.chronicle import library_plots
from apps.plots.models import Plot
from apps.portal.models import Profile
from apps.search.providers.content import (
    first_paragraph,
    shows_pages,
    visible_pages,
)
from apps.search.registry import Provider, register
from apps.worlds.models import World
from apps.worlds.shown import NO_VIEWER
from phasesix.utils import plain_text


def world_of_extensions(extension_ids):
    """The (non-default) world whose extension is among ``extension_ids``, or None."""
    return World.objects.filter(extension__in=extension_ids, is_default=False).first()


@register
class CharacterProvider(Provider):
    """Player characters (every sheet is public) and plot NPCs (only for those
    who may edit them, ``Character.may_view_sheet``) and the originals of the
    wiki pages (for who finds the page). The index never names a character's
    campaign: a participants-only campaign stays unnamed."""

    kind = "character"
    model = Character
    label = _("Character")
    label_plural = _("Characters")
    icon = "gi-delapouite-person"
    related = shows_pages(Character)

    def index_queryset(self):
        # Visitors' characters are deleted daily: not worth finding.
        return (
            Character.objects.filter(Q(created_by__isnull=False) | IS_ORIGINAL)
            .select_related("lineage", "wiki_page__world")
            .prefetch_related("extensions")
        )

    def document(self, character):
        text = character.shown_text(NO_VIEWER).plain
        pictured = character.shown_image_owner(NO_VIEWER)
        return {
            "title": character.name,
            "lead": first_paragraph(text),
            "body": plain_text(text),
            "context": str(character.lineage or ""),
            "url": character.get_absolute_url(),
            "image": pictured.image if pictured else "",
            # An original is listed under its wiki page, a copy on its own.
            "twin_page": character.wiki_page_id if character.is_original else None,
            "world": character.wiki_page.world_id
            if character.is_original
            else getattr(
                world_of_extensions(
                    [extension.pk for extension in character.extensions.all()]
                ),
                "pk",
                None,
            ),
        }

    def visible(self, user, world):
        public = (Q(plot__isnull=True) | Q(campaign__isnull=False)) & ~IS_ORIGINAL
        public |= IS_ORIGINAL & Q(wiki_page__in=visible_pages(user))
        if not user.is_authenticated:
            return Character.objects.filter(public)
        # A plot NPC: its creator, the game master of the plot's campaign and,
        # for a plot without a campaign (a master's), staff (Plot.may_edit).
        npcs = Q(created_by=user) | Q(plot__campaign__created_by=user)
        if user.is_staff:
            npcs |= Q(plot__isnull=False, plot__campaign__isnull=True)
        return Character.objects.filter(public | npcs)

    def owned(self, user):
        return Character.objects.filter(
            Q(created_by=user)
            | Q(campaign__isnull=True, plot__campaign__created_by=user)
        )


@register
class CampaignProvider(Provider):
    kind = "campaign"
    model = Campaign
    label = _("Campaign")
    label_plural = _("Campaigns")
    icon = "gi-delapouite-round-table"

    def document(self, campaign):
        return {
            "title": campaign.name,
            "lead": first_paragraph(campaign.abstract),
            "body": plain_text(campaign.abstract),
            "url": campaign.get_absolute_url(),
            "image": campaign.image,
            "world": campaign.world_id,
        }

    def visible(self, user, world):
        return Campaign.objects.viewable_by(user)

    def owned(self, user):
        return Campaign.objects.filter(
            Q(created_by=user) | Q(character__created_by=user)
        )


@register
class MasterPlotProvider(Provider):
    """Master plots (the library and the worlds' chronicles): name and player
    abstract only, never the GM description (decision 3)."""

    kind = "plot"
    model = Plot
    label = _("Master plot")
    label_plural = _("Master plots")
    icon = "gi-delapouite-scroll-quill"

    def index_queryset(self):
        return Plot.objects.templates()

    def document(self, plot):
        world = world_of_extensions([plot.world_extension_id])
        return {
            "title": plot.name,
            "lead": first_paragraph(plot.player_abstract),
            "body": plain_text(plot.player_abstract),
            "context": world.name if world else "",
            "url": reverse("plots:library_plot", kwargs={"pk": plot.pk}),
            "image": plot.image,
            "world": world.pk if world else None,
        }

    def visible(self, user, world):
        # The library page's queryset: published masters, own ones, all for
        # staff, of worlds the user may view; on a brand only its world's.
        if world is not None and (world.extension_id is None or world.is_default):
            world = None
        return library_plots(user, world)

    def owned(self, user):
        return Plot.objects.templates().filter(created_by=user)


@register
class ThreadProvider(Provider):
    """Forum threads with the text of their posts; staff-only boards for staff."""

    kind = "thread"
    model = Thread
    label = _("Forum thread")
    label_plural = _("Forum")
    icon = "gi-lorc-conversation"
    related = {
        Post: lambda post: [post.thread_id],
        Board: lambda board: board.thread_set.values_list("pk", flat=True),
    }

    def index_queryset(self):
        return Thread.objects.select_related("board").prefetch_related("post_set")

    def document(self, thread):
        posts = [post.text for post in thread.post_set.all()]
        return {
            "title": thread.name,
            "lead": first_paragraph(posts[0] if posts else ""),
            "body": plain_text("\n\n".join(posts)),
            "context": thread.board.name,
            "url": thread.get_absolute_url(),
        }

    def visible(self, user, world):
        threads = Thread.objects.all()
        if not user.is_staff:
            threads = threads.filter(board__is_staff_only=False)
        return threads


@register
class ProfileProvider(Provider):
    kind = "profile"
    model = Profile
    label = _("Profile")
    label_plural = _("Profiles")
    icon = "gi-delapouite-person"
    related = {
        User: lambda user: Profile.objects.filter(user=user).values_list(
            "pk", flat=True
        )
    }

    def index_queryset(self):
        return Profile.objects.select_related("user")

    def document(self, profile):
        return {
            "title": profile.user.username,
            "lead": first_paragraph(profile.bio),
            "body": plain_text(profile.bio),
            "url": profile.get_absolute_url(),
            "image": profile.image,
        }

    def visible(self, user, world):
        return Profile.objects.filter(user__is_active=True)
