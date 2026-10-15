"""Versioned script tags for the table client (see ``apps.table.importmap``)."""

from django import template
from django.utils.html import format_html
from django.utils.safestring import mark_safe

from apps.table import importmap

register = template.Library()


@register.simple_tag
def table_import_map():
    """The import map; must come before the first module script of the page."""
    return format_html(
        '<script type="importmap">{}</script>', mark_safe(importmap.import_map_json())
    )


@register.simple_tag
def table_module_url(path):
    return importmap.module_url(path)


@register.simple_tag
def table_asset_url(path):
    """Versioned URL of a non-module static file such as ``table/css/table.css``."""
    return importmap.asset_url(path)
