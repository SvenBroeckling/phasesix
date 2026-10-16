from django.contrib import admin
from unfold.admin import ModelAdmin, TabularInline

from apps.table.models import (
    Combat,
    Combatant,
    DicePreferences,
    Table,
    TableObject,
)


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


@admin.register(DicePreferences)
class DicePreferencesAdmin(ModelAdmin):
    search_fields = ("user__username",)
    list_display = ("user", "skin", "modified_at")
    list_select_related = ("user",)
    raw_id_fields = ("user",)


class CombatantInline(TabularInline):
    model = Combatant
    fields = ("token", "initiative", "tiebreak", "joined_round")
    raw_id_fields = ("token",)
    extra = 0


@admin.register(Combat)
class CombatAdmin(ModelAdmin):
    list_display = ("table", "round", "started", "modified_at")
    list_select_related = ("table",)
    raw_id_fields = ("table", "active")
    inlines = (CombatantInline,)
