from django.utils.translation import gettext_lazy as _
from django.views.generic import TemplateView

from apps.armory.views import MaterialDetailView
from apps.body_modifications.models import BodyModification
from apps.characters.character_objects import BodyModificationObject


class BodyModificationTypeListView(TemplateView):
    template_name = "characters/character_object_list.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["navigation"] = "body_modification_type_list"
        context["title"] = _("Body Modifications")
        context["sub_title"] = _("Things you can integrate into your body")
        context["character_object"] = BodyModificationObject(
            self.request, character=None
        )
        return context


class BodyModificationDetailView(MaterialDetailView):
    model = BodyModification
    navigation = "body_modification_type_list"
    list_url_name = "body_modifications:body_modification_type_list"
    list_title = _("Body Modifications")
