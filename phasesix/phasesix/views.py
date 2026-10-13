from django.urls import reverse
from django.utils.translation import get_language
from django.views.generic import DetailView

from apps.rules.models import Extension


class MaterialDetailView(DetailView):
    """Full page for one material object, scoped like its list page.

    Only content of the current world's extensions is shown, never homebrew.
    Subclasses set ``model``, ``navigation`` (highlighted toolbar tab), ``list_url_name``
    and ``list_title``. Templates extend ``shared/material_detail.html``.
    """

    navigation = None
    list_url_name = None
    list_title = None
    related_field = "type"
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
        """Other objects sharing ``related_field``, for the "more of this type" list."""
        if self.related_field is None:
            return self.model.objects.none()
        return (
            self.get_queryset()
            .filter(**{self.related_field: getattr(self.object, self.related_field)})
            .exclude(pk=self.object.pk)
            .order_by(f"name_{get_language()}")[: self.related_limit]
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
