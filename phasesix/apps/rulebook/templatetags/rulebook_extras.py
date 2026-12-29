from django.template import Library

from apps.rulebook.font_utils import get_accumulated_fonts_css

register = Library()


@register.simple_tag
def font_kits():
    """The @font-face rules of every book font, for the character sheet PDF."""
    return get_accumulated_fonts_css()
