from django.contrib import admin
from unfold.admin import ModelAdmin, TabularInline

from apps.table.models import Table, TableObject


class TableObjectInline(TabularInline):
    model = TableObject
    fields = ("kind", "name", "layer", "hidden", "locked", "z")
    extra = 0
    show_change_link = True


@admin.register(Table)
class TableAdmin(ModelAdmin):
    search_fields = ("name", "campaign__name")
    list_display = ("name", "campaign", "modified_at")
    list_select_related = ("campaign",)
    raw_id_fields = ("campaign",)
    inlines = (TableObjectInline,)


@admin.register(TableObject)
class TableObjectAdmin(ModelAdmin):
    search_fields = ("name", "table__name")
    list_display = ("__str__", "table", "kind", "layer", "hidden", "locked")
    list_filter = ("kind", "layer", "hidden", "locked")
    list_select_related = ("table",)
    raw_id_fields = ("table", "character", "campaign_foe", "created_by")
    filter_horizontal = ("controlled_by",)
