from django.utils.translation import gettext_lazy as _
from django.views.generic import TemplateView

from apps.characters.character_objects import SpellObject
from apps.magic.models import BaseSpell
from phasesix.views import MaterialDetailView


class SpellOriginView(TemplateView):
    template_name = "characters/character_object_list.html"

    def get_context_data(self, *, object_list=None, **kwargs):
        context = super().get_context_data(**kwargs)
        context["navigation"] = "spell_origin_list"
        context["title"] = _("Spell Origins")
        context["sub_title"] = _("Spell origins and their spells")
        context["character_object"] = SpellObject(self.request, character=None)
        return context


class BaseSpellDetailView(MaterialDetailView):
    model = BaseSpell
    navigation = "spell_origin_list"
    list_url_name = "magic:spell_origin_list"
    list_title = _("Spell Origins")
    related_field = "origin"

    def get_queryset(self):
        # Spells have no extensions, so they cannot be scoped to the world.
        return BaseSpell.objects.without_homebrew().select_related(
            "type__reference_attribute", "origin", "variant", "shape"
        )
