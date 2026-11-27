from django.utils.translation import get_language
from django.utils.translation import gettext_lazy as _
from django.views.generic import TemplateView

from apps.armory.models import Item, RiotGear, Weapon, WeaponModification
from apps.characters.card_list import CardListMixin
from apps.characters.character_objects import ItemObject, RiotGearObject, WeaponObject
from phasesix.views import MaterialDetailView


class WeaponListView(CardListMixin, TemplateView):
    template_name = "characters/character_object_list.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["title"] = _("Weapons")
        context["sub_title"] = _("Weapons and their properties")
        return context

    def get_character_object(self):
        return WeaponObject(self.request, character=None)


class RiotGearListView(CardListMixin, TemplateView):
    template_name = "characters/character_object_list.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["title"] = _("Armor")
        context["sub_title"] = _("Protective gear and accessories")
        return context

    def get_character_object(self):
        return RiotGearObject(self.request, character=None)


class ItemListView(CardListMixin, TemplateView):
    template_name = "characters/character_object_list.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["title"] = _("Items")
        context["sub_title"] = _("All sorts of useful things")
        return context

    def get_character_object(self):
        return ItemObject(self.request, character=None)


class WeaponDetailView(MaterialDetailView):
    model = Weapon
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
    list_url_name = "armory:riot_gear_list"
    list_title = _("Armor")


class ItemDetailView(MaterialDetailView):
    model = Item
    list_url_name = "armory:item_list"
    list_title = _("Items")
