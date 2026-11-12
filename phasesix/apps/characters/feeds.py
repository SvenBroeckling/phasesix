import itertools

from django.contrib.syndication.views import Feed
from django.http import Http404
from django.urls import reverse
from django.utils.translation import gettext_lazy as _

from apps.armory.models import (
    Item,
    ItemType,
    RiotGear,
    Weapon,
    WeaponModification,
    WeaponType,
)
from apps.body_modifications.models import BodyModification
from apps.horror.models import Quirk
from apps.magic.models import BaseSpell
from apps.potions.models import Recipe
from apps.rules.models import Extension, Foe, Knowledge, Lineage, Template
from apps.worlds.models import Language


class LatestNewAdmin(Feed):
    """Recent rule content with links into the admin, for staff only: the models
    include homebrew and the extensions and foes of private user worlds."""

    link = "/"

    def __call__(self, request, *args, **kwargs):
        if not request.user.is_staff:
            raise Http404()
        return super().__call__(request, *args, **kwargs)

    def title(self):
        return _("Phase Six latest additions")

    def description(self):
        return _("New Items, Templates and other things from Phase Six")

    def items(self):
        return itertools.chain(
            Lineage.objects.order_by("-created_at")[:30],
            Knowledge.objects.order_by("-created_at")[:30],
            Extension.objects.order_by("-created_at")[:30],
            Template.objects.order_by("-created_at")[:30],
            ItemType.objects.order_by("-created_at")[:30],
            Item.objects.order_by("-created_at")[:30],
            BaseSpell.objects.order_by("-created_at")[:30],
            WeaponType.objects.order_by("-created_at")[:30],
            Weapon.objects.order_by("-created_at")[:30],
            WeaponModification.objects.order_by("-created_at")[:30],
            RiotGear.objects.order_by("-created_at")[:30],
            BodyModification.objects.order_by("-created_at")[:30],
            Quirk.objects.order_by("-created_at")[:30],
            Recipe.objects.order_by("-created_at")[:30],
            Language.objects.order_by("-created_at")[:30],
            Foe.objects.order_by("-created_at")[:30],
        )

    def item_link(self, item):
        url = reverse(
            f"admin:{item._meta.app_label}_{item._meta.model_name}_change",
            args=(item.id,),
        )
        return "http://phasesix.org" + url

    def item_title(self, item):
        return f"{item.__class__.__name__}: {item}"

    def item_pubdate(self, item):
        return item.created_at


class LatestModifiedAdmin(LatestNewAdmin):
    def title(self):
        return _("Phase Six latest updates")

    def items(self):
        return itertools.chain(
            Lineage.objects.order_by("-modified_at")[:30],
            Knowledge.objects.order_by("-modified_at")[:30],
            Extension.objects.order_by("-modified_at")[:30],
            Template.objects.order_by("-modified_at")[:30],
            BaseSpell.objects.order_by("-modified_at")[:30],
            ItemType.objects.order_by("-modified_at")[:30],
            Item.objects.order_by("-modified_at")[:30],
            WeaponType.objects.order_by("-modified_at")[:30],
            Weapon.objects.order_by("-modified_at")[:30],
            WeaponModification.objects.order_by("-modified_at")[:30],
            RiotGear.objects.order_by("-modified_at")[:30],
            BodyModification.objects.order_by("-modified_at")[:30],
            Quirk.objects.order_by("-modified_at")[:30],
            Recipe.objects.order_by("-modified_at")[:30],
            Language.objects.order_by("-modified_at")[:30],
            Foe.objects.order_by("-modified_at")[:30],
        )

    def item_pubdate(self, item):
        return item.modified_at
