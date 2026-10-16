"""Context for the Unfold admin index (``UNFOLD["DASHBOARD_CALLBACK"]``)."""

from datetime import timedelta

from django.contrib.auth.models import User
from django.db.models import Count, Q
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from apps.campaigns.models import Campaign
from apps.characters.models import Character
from apps.worlds.models import World

NEW_SINCE_DAYS = 7
ACTIVE_SINCE_DAYS = 30
RECENT_LIMIT = 6

# (title, Material Symbols icon, "app_label.model_name")
QUICK_LINKS = (
    (_("Items"), "inventory_2", "armory.item"),
    (_("Weapons"), "swords", "armory.weapon"),
    (_("Base spells"), "auto_fix_high", "magic.basespell"),
    (_("Lineages"), "family_history", "rules.lineage"),
    (_("Character templates"), "assignment_ind", "rules.template"),
    (_("Foes"), "skull", "rules.foe"),
    (_("Extensions"), "extension", "rules.extension"),
    (_("Chapters"), "menu_book", "rulebook.chapter"),
    (_("Wiki pages"), "article", "worlds.wikipage"),
)


def _can_view(user, label):
    app_label, model_name = label.split(".")
    return user.has_perm(f"{app_label}.view_{model_name}")


def _changelist(label):
    app_label, model_name = label.split(".")
    return reverse(f"admin:{app_label}_{model_name}_changelist")


def _change(label, pk):
    app_label, model_name = label.split(".")
    return reverse(f"admin:{app_label}_{model_name}_change", args=[pk])


def _stats(queryset, created_field, new_since):
    return queryset.aggregate(
        total=Count("pk"),
        new=Count("pk", filter=Q(**{f"{created_field}__gte": new_since})),
    )


def _kpis(user, now):
    new_since = now - timedelta(days=NEW_SINCE_DAYS)
    kpis = []

    if _can_view(user, "auth.user"):
        users = User.objects.aggregate(
            total=Count("pk"),
            new=Count("pk", filter=Q(date_joined__gte=new_since)),
            active=Count(
                "pk",
                filter=Q(last_login__gte=now - timedelta(days=ACTIVE_SINCE_DAYS)),
            ),
        )
        kpis.append(
            {
                "title": _("Users"),
                "icon": "group",
                "total": users["total"],
                "new": users["new"],
                "extra": _("%(count)s active in the last %(days)s days")
                % {"count": users["active"], "days": ACTIVE_SINCE_DAYS},
                "link": _changelist("auth.user"),
            }
        )

    if _can_view(user, "characters.character"):
        characters = _stats(Character.objects.all(), "created_at", new_since)
        kpis.append(
            {
                "title": _("Characters"),
                "icon": "person",
                **characters,
                "link": _changelist("characters.character"),
            }
        )

    if _can_view(user, "campaigns.campaign"):
        campaigns = _stats(Campaign.objects.all(), "created_at", new_since)
        kpis.append(
            {
                "title": _("Campaigns"),
                "icon": "map",
                **campaigns,
                "link": _changelist("campaigns.campaign"),
            }
        )

    if _can_view(user, "worlds.world"):
        worlds = _stats(World.objects.all(), "created_at", new_since)
        kpis.append(
            {
                "title": _("Worlds"),
                "icon": "public",
                **worlds,
                "link": _changelist("worlds.world"),
            }
        )

    return kpis


def _recent_characters(user):
    if not _can_view(user, "characters.character"):
        return None

    characters = (
        Character.objects.select_related("created_by")
        .only("pk", "name", "modified_at", "created_by__username")
        .order_by("-modified_at")[:RECENT_LIMIT]
    )
    return [
        {
            "name": character.name,
            "owner": character.created_by.username if character.created_by else "",
            "time": character.modified_at,
            "link": _change("characters.character", character.pk),
        }
        for character in characters
    ]


def _recent_campaigns(user):
    if not _can_view(user, "campaigns.campaign"):
        return None

    campaigns = (
        Campaign.objects.select_related("created_by")
        .only("pk", "name", "created_at", "created_by__username")
        .order_by("-created_at")[:RECENT_LIMIT]
    )
    return [
        {
            "name": campaign.name,
            "owner": campaign.created_by.username if campaign.created_by else "",
            "time": campaign.created_at,
            "link": _change("campaigns.campaign", campaign.pk),
        }
        for campaign in campaigns
    ]


def _new_users(user):
    if not _can_view(user, "auth.user"):
        return None

    users = User.objects.only("pk", "username", "date_joined").order_by("-date_joined")[
        :RECENT_LIMIT
    ]
    return [
        {
            "name": new_user.username,
            "time": new_user.date_joined,
            "link": _change("auth.user", new_user.pk),
        }
        for new_user in users
    ]


def dashboard_callback(request, context):
    user = request.user
    context.update(
        {
            "dashboard_kpis": _kpis(user, timezone.now()),
            "dashboard_new_since_days": NEW_SINCE_DAYS,
            "dashboard_recent_characters": _recent_characters(user),
            "dashboard_recent_campaigns": _recent_campaigns(user),
            "dashboard_new_users": _new_users(user),
            "dashboard_quick_links": [
                {"title": title, "icon": icon, "link": _changelist(label)}
                for title, icon, label in QUICK_LINKS
                if _can_view(user, label)
            ],
        }
    )
    return context
