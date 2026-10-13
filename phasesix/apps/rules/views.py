from django.utils.translation import gettext_lazy as _
from django.views.generic import ListView

from apps.characters.character_objects import FoeObject, TemplateObject
from apps.rules.models import Foe, FoeType, Template, TemplateCategory
from phasesix.views import MaterialDetailView


class TemplateListView(ListView):
    model = TemplateCategory

    def get_context_data(self, *, object_list=None, **kwargs):
        context = super().get_context_data(**kwargs)
        context["navigation"] = "template_list"
        context["character_object"] = TemplateObject(self.request, character=None)
        return context


class FoeListView(ListView):
    model = FoeType

    def get_context_data(self, *, object_list=None, **kwargs):
        context = super().get_context_data(**kwargs)
        context["navigation"] = "foe_list"
        context["character_object"] = FoeObject(self.request, character=None)
        return context


class FoeDetailView(MaterialDetailView):
    model = Foe
    navigation = "foe_list"
    list_url_name = "rules:foe_list"
    list_title = _("Foes")

    def get_queryset(self):
        return (
            super()
            .get_queryset()
            .select_related("type", "wiki_page")
            .prefetch_related("resistances", "weaknesses", "foeaction_set")
        )


class TemplateDetailView(MaterialDetailView):
    model = Template
    navigation = "template_list"
    list_url_name = "rules:template_list"
    list_title = _("Character Templates")
    related_field = "category"

    def get_queryset(self):
        return super().get_queryset().select_related("category")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["required_templates"] = self.get_queryset().filter(
            required_template_requirement_set__template=self.object
        )
        return context
