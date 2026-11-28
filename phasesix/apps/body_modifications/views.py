from django.http import Http404
from django.utils.translation import gettext_lazy as _
from django.views.generic import TemplateView

from apps.armory.views import MaterialDetailView
from apps.body_modifications.models import BodyModification
from apps.characters.card_list import CardListMixin
from apps.characters.character_objects import BodyModificationObject
from apps.worlds.templatetags.world_extras import world_has_extension


def brand_has_body_modifications(world):
    """Body modifications are material only on brands with the extension
    bodymod (and on the generic site); their own extensions filter on top."""
    return world_has_extension(world, BodyModificationObject.required_extension)


class BodyModificationTypeListView(CardListMixin, TemplateView):
    template_name = "characters/character_object_list.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["title"] = _("Body Modifications")
        context["sub_title"] = _("Things you can integrate into your body")
        return context

    def dispatch(self, request, *args, **kwargs):
        if not brand_has_body_modifications(request.world):
            raise Http404("No body modifications on this site.")
        return super().dispatch(request, *args, **kwargs)

    def get_character_object(self):
        return BodyModificationObject(self.request, character=None)


class BodyModificationDetailView(MaterialDetailView):
    model = BodyModification
    list_url_name = "body_modifications:body_modification_type_list"
    list_title = _("Body Modifications")

    def get_queryset(self):
        if not brand_has_body_modifications(self.request.world):
            return self.model.objects.none()
        return super().get_queryset()
