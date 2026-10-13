from django.utils.translation import get_language
from django.utils.translation import gettext_lazy as _
from django.views.generic import TemplateView

from apps.armory.models import Item, RiotGear, Weapon, WeaponModification
from apps.characters.character_objects import ItemObject, RiotGearObject, WeaponObject
from phasesix.views import MaterialDetailView


class WeaponListView(TemplateView):
    template_name = "characters/character_object_list.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["navigation"] = "weapon_list"
        context["title"] = _("Weapons")
        context["sub_title"] = _("Weapons and their properties")
        context["character_object"] = WeaponObject(self.request, character=None)
        return context


class RiotGearListView(TemplateView):
    template_name = "characters/character_object_list.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["navigation"] = "riot_gear_list"
        context["title"] = _("Armor")
        context["sub_title"] = _("Protective gear and accessories")
        context["character_object"] = RiotGearObject(self.request, character=None)
        return context


class ItemListView(TemplateView):
    template_name = "characters/character_object_list.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["navigation"] = "item_list"
        context["title"] = _("Items")
        context["sub_title"] = _("All sorts of useful things")
        context["character_object"] = ItemObject(self.request, character=None)
        return context


class MaterialOverviewView(TemplateView):
    template_name = "armory/material_overview.html"


class WeaponDetailView(MaterialDetailView):
    model = Weapon
    navigation = "weapon_list"
    list_url_name = "armory:weapon_list"
    list_title = _("Weapons")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["weapon_modifications"] = (
            WeaponModification.objects.filter(
                available_for_weapon_types=self.object.type
            )
            .for_extensions(self.extensions)
            .distinct()
            .order_by("type", f"name_{get_language()}")
        )
        return context


class RiotGearDetailView(MaterialDetailView):
    model = RiotGear
    navigation = "riot_gear_list"
    list_url_name = "armory:riot_gear_list"
    list_title = _("Armor")


class ItemDetailView(MaterialDetailView):
    model = Item
    navigation = "item_list"
    list_url_name = "armory:item_list"
    list_title = _("Items")
