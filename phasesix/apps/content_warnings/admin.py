"""The catalogue only: staff extend it here.

A topic that campaigns, master plots or lines and veils use cannot be deleted
(``PROTECT``): deleting it would silently drop everybody's lines on it.
Rename or reword such a topic instead.

The campaigns' and plots' entries, own topics and above all the lines and
veils (``Limit``) get no admin on purpose: a mark's owner must stay unknown,
also to staff who run campaigns themselves.
"""

from django.contrib import admin
from unfold.admin import ModelAdmin

from apps.content_warnings.models import ContentWarning, ContentWarningCategory


@admin.register(ContentWarningCategory)
class ContentWarningCategoryAdmin(ModelAdmin):
    list_display = ("name_de", "name_en", "identifier", "ordering")
    list_editable = ("ordering",)
    search_fields = ("name_de", "name_en", "identifier")
    fieldsets = [
        (None, {"fields": (("name_de", "name_en"), ("identifier", "ordering"))}),
    ]


@admin.register(ContentWarning)
class ContentWarningAdmin(ModelAdmin):
    list_display = ("name_de", "name_en", "category", "is_common", "ordering")
    list_editable = ("is_common", "ordering")
    list_filter = ("category", "is_common")
    search_fields = ("name_de", "name_en", "identifier")
    fieldsets = [
        (
            None,
            {
                "fields": (
                    ("name_de", "name_en"),
                    ("identifier", "category"),
                    ("description_de", "description_en"),
                    ("is_common", "ordering"),
                )
            },
        ),
    ]
