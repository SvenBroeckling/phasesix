from django.template import Library
from django.utils.translation import gettext as _

register = Library()


@register.simple_tag
def bio_strain_display(bio_strain):
    if bio_strain > 0:
        return _("Causes %(amount)s biostrain") % {"amount": bio_strain}
    elif bio_strain < 0:
        return _("Reduces %(amount)s biostrain") % {"amount": abs(bio_strain)}
    return _("Neutral biostrain")


@register.simple_tag
def energy_display(energy):
    if energy > 0:
        return _("Consumes %(amount)s mA energy") % {"amount": energy}
    elif energy < 0:
        return _("Produces %(amount)s mA energy") % {"amount": abs(energy)}
    return _("Neutral energy")


@register.inclusion_tag(
    "body_modifications/_body_modification_widget.html", takes_context=True
)
def body_modification_widget(
    context, body_modification, character=None, add_button=False, link_to_detail=False
):
    context.update(
        {
            "body_modification": body_modification,
            "character": character,
            "add_button": add_button,
            "link_to_detail": link_to_detail,
        }
    )
    return context


@register.filter
def socket_for(body_modification, identifier):
    """The modification's ``BodyModificationSocketLocation`` at the socket location
    ``identifier`` (the body tab opens the list for one socket, ``?socket=``), or
    None when it doesn't fit there. Reads the prefetched socket locations."""
    if not identifier:
        return None
    for socket in body_modification.bodymodificationsocketlocation_set.all():
        if socket.socket_location.identifier == identifier:
            return socket
    return None
