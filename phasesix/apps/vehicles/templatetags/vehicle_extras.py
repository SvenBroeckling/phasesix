from django.template import Library

register = Library()


@register.inclusion_tag("vehicles/_vehicle_widget.html", takes_context=True)
def vehicle_widget(context, vehicle, character=None, link_to_detail=False):
    """A vehicle's card in the sheet's picker (``VehicleObject``), with add and buy."""
    context.update(
        {"vehicle": vehicle, "character": character, "link_to_detail": link_to_detail}
    )
    return context
