from django.template import Library
from django.utils.translation import gettext_lazy as _
from django.utils.translation import pgettext_lazy

register = Library()

#: The vehicle values a machinery changes (``VehicleMachinery.<name>_modifier``), as the sheet names them.
MODIFIER_LABELS = (
    ("handling", _("Handling")),
    ("speed", _("Tempo")),
    ("size", _("Size")),
    ("structure", pgettext_lazy("vehicle", "Structure")),
    ("sensors", _("Sensors")),
    ("shields", _("Shields")),
)


@register.inclusion_tag("vehicles/_vehicle_widget.html", takes_context=True)
def vehicle_widget(context, vehicle, character=None, link_to_detail=False):
    """A vehicle's card in the sheet's picker (``VehicleObject``), with add and buy."""
    context.update(
        {"vehicle": vehicle, "character": character, "link_to_detail": link_to_detail}
    )
    return context


@register.inclusion_tag("vehicles/_machinery_widget.html", takes_context=True)
def machinery_widget(context, machinery, link_to_detail=False):
    """A vehicle machinery's card on the Material page (``VehicleMachineryObject``)."""
    context.update({"machinery": machinery, "link_to_detail": link_to_detail})
    return context


@register.filter
def machinery_modifiers(machinery):
    """``[(label, value)]`` of what ``machinery`` changes on a vehicle, without the zeros."""
    return [
        (label, getattr(machinery, f"{name}_modifier"))
        for name, label in MODIFIER_LABELS
        if getattr(machinery, f"{name}_modifier")
    ]


@register.filter
def uses_fuel(vehicle):
    """Whether ``vehicle`` keeps a fuel gauge (``apps.vehicles.rules.uses_fuel``)."""
    from apps.vehicles.rules import uses_fuel as vehicle_uses_fuel

    return vehicle_uses_fuel(vehicle)
