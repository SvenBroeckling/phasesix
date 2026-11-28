"""The Material pages of the vehicles (VM1): the vehicles by type and the
machinery by mount kind as card lists, and a detail page for each. Only on
brands with the extension ``vehicles`` (and the generic site); canon of the
brand's extensions, homebrew as the card lists show it elsewhere."""

from django.http import Http404
from django.utils.translation import get_language
from django.utils.translation import gettext_lazy as _
from django.views.generic import TemplateView

from apps.characters.card_list import CardListMixin
from apps.characters.character_objects import VehicleMachineryObject, VehicleObject
from apps.vehicles.models import Vehicle, VehicleMachinery
from apps.worlds.templatetags.world_extras import world_has_extension
from phasesix.views import MaterialDetailView


def brand_has_vehicles(world):
    """Vehicles are material only on brands with the extension vehicles (and
    on the generic site); their own extensions filter on top."""
    return world_has_extension(world, VehicleObject.required_extension)


class VehicleGateMixin:
    """404 on brands without the extension vehicles."""

    def dispatch(self, request, *args, **kwargs):
        if not brand_has_vehicles(request.world):
            raise Http404("No vehicles on this site.")
        return super().dispatch(request, *args, **kwargs)


class VehicleListView(VehicleGateMixin, CardListMixin, TemplateView):
    template_name = "vehicles/vehicle_list.html"
    section = "vehicles"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["title"] = _("Vehicles")
        context["sub_title"] = _("Vehicles, ships and drones and their values")
        context["section"] = self.section
        return context

    def get_character_object(self):
        return VehicleObject(self.request, character=None)


class VehicleMachineryListView(VehicleListView):
    section = "machinery"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["sub_title"] = _(
            "Machinery for the mounts: mounted weapons, equipment and armour"
        )
        return context

    def get_character_object(self):
        return VehicleMachineryObject(self.request, character=None)


class VehicleDetailView(VehicleGateMixin, MaterialDetailView):
    model = Vehicle
    list_url_name = "vehicles:vehicle_list"
    list_title = _("Vehicles")

    def get_queryset(self):
        return (
            super()
            .get_queryset()
            .select_related("type")
            .prefetch_related(
                "vehicleprotection_set__protection_type",
                "vehiclemount_set__default_machinery",
                "vehiclestation_set",
            )
        )


class VehicleMachineryDetailView(VehicleGateMixin, MaterialDetailView):
    model = VehicleMachinery
    list_url_name = "vehicles:machinery_list"
    list_title = _("Vehicle machinery")
    related_field = "kind"

    def get_queryset(self):
        return (
            super()
            .get_queryset()
            .select_related("weapon", "item")
            .prefetch_related("vehiclemachineryprotection_set__protection_type")
        )

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        # The canon vehicles of the brand that come with it on a mount.
        context["default_on"] = (
            Vehicle.objects.without_homebrew()
            .for_extensions(self.extensions)
            .filter(vehiclemount__default_machinery=self.object)
            .distinct()
            .order_by(f"name_{get_language()}", "pk")
        )
        return context
