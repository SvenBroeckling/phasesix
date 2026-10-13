from django.urls import reverse
from django.utils.translation import gettext_lazy as _
from django.views.generic import DetailView, ListView

from apps.characters.character_objects import FoeObject, TemplateObject
from apps.rules.models import Extension, Foe, FoeType, Template, TemplateCategory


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


class RulesDetailView(DetailView):
    """Full page for one foe or template, scoped like the list pages.

    Only content of the current world's extensions is shown, never homebrew.
    """

    navigation = None
    list_url_name = None
    list_title = None
    related_field = None
    related_limit = 12

    @property
    def extensions(self):
        return Extension.objects.for_world(self.request.world)

    def get_queryset(self):
        return (
            self.model.objects.without_homebrew()
            .for_extensions(self.extensions)
            .distinct()
        )

    def get_related_objects(self):
        """Other objects of the same type or category."""
        return (
            self.get_queryset()
            .filter(**{self.related_field: getattr(self.object, self.related_field)})
            .exclude(pk=self.object.pk)
            .order_by("name")[: self.related_limit]
        )

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        opts = self.object._meta
        context["navigation"] = self.navigation
        context["list_url"] = reverse(self.list_url_name)
        context["list_title"] = self.list_title
        context["related_objects"] = self.get_related_objects()
        context["admin_url"] = reverse(
            f"admin:{opts.app_label}_{opts.model_name}_change", args=[self.object.pk]
        )
        return context


class FoeDetailView(RulesDetailView):
    model = Foe
    navigation = "foe_list"
    list_url_name = "rules:foe_list"
    list_title = _("Foes")
    related_field = "type"

    def get_queryset(self):
        return (
            super()
            .get_queryset()
            .select_related("type", "wiki_page")
            .prefetch_related("resistances", "weaknesses", "foeaction_set")
        )


class TemplateDetailView(RulesDetailView):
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
