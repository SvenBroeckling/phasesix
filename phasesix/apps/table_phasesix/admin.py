"""The extensions of a prop on Taflor's ``TableProp`` admin (``table_links.PropExtension``)."""

from django.apps import apps
from django.contrib import admin

from apps.table_links.models import PropExtension


class PropExtensionInline(admin.TabularInline):
    model = PropExtension
    extra = 0
    raw_id_fields = ("extension",)
    verbose_name = PropExtension._meta.verbose_name
    verbose_name_plural = PropExtension._meta.verbose_name_plural


def _with_extensions(model):
    """Register ``model`` again with its admin's inlines plus ``PropExtensionInline``."""
    base = type(admin.site.get_model_admin(model))
    extended = type(
        base.__name__,
        (base,),
        {"inlines": (*base.inlines, PropExtensionInline), "__module__": __name__},
    )
    admin.site.unregister(model)
    admin.site.register(model, extended)


TableProp = apps.get_model("table", "TableProp")
if admin.site.is_registered(TableProp):
    _with_extensions(TableProp)
