from django import template

from apps.search import text

register = template.Library()


@register.filter
def highlight(value, terms):
    """``value`` escaped, with the words matching the query's ``terms`` in ``<mark>``."""
    return text.highlight(value, terms or [])
