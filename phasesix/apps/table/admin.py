from django.contrib import admin
from django.utils.html import format_html
from django.utils.translation import gettext_lazy as _
from unfold.admin import ModelAdmin, TabularInline

from apps.table.models import (
    Combat,
    Combatant,
    DicePreferences,
    Table,
    TableObject,
    TableProp,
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


@admin.register(TableProp)
class TablePropAdmin(ModelAdmin):
    """The table's 3D object library: editorial content, per world (extensions)."""

    list_display = (
        "preview_thumbnail",
        "name_de",
        "name_en",
        "identifier",
        "source",
        "size",
        "light_swatch",
        "ordering",
        "is_active",
    )
    list_display_links = ("preview_thumbnail", "name_de")
    list_editable = ("ordering", "is_active")
    list_filter = ("is_active", "procedural", "extensions")
    search_fields = ("name_de", "name_en", "identifier")
    prepopulated_fields = {"identifier": ("name_en",)}
    filter_horizontal = ("extensions",)
    readonly_fields = ("preview_large",)
    fieldsets = [
        (None, {"fields": (("name_de", "name_en"), "identifier", "extensions")}),
        (
            _("Model"),
            {
                "fields": (
                    "procedural",
                    "model_file",
                    "preview",
                    "preview_large",
                    "size",
                )
            },
        ),
        (
            _("Light"),
            {
                "fields": (
                    "light_color",
                    ("light_radius", "light_intensity", "light_flicker"),
                )
            },
        ),
        (None, {"fields": (("ordering", "is_active"),)}),
    ]

    @admin.display(description=_("source"))
    def source(self, obj):
        return obj.get_procedural_display() if obj.procedural else obj.model_file.name

    @admin.display(description=_("preview"))
    def preview_thumbnail(self, obj):
        return self._preview(obj, 48)

    @admin.display(description=_("preview"))
    def preview_large(self, obj):
        return self._preview(obj, 240)

    @admin.display(description=_("light"))
    def light_swatch(self, obj):
        if not obj.light_color:
            return "–"
        return format_html(
            '<span style="display:inline-block;width:1.2em;height:1.2em;'
            "border-radius:50%;background:{};box-shadow:0 0 8px {};"
            'vertical-align:middle"></span> {} m {}',
            obj.light_color,
            obj.light_color,
            obj.light_radius,
            _("(flickers)") if obj.light_flicker else "",
        )

    def _preview(self, obj, size):
        if obj.preview:
            return format_html(
                '<img src="{}" alt="" style="width:{}px;height:{}px;'
                'object-fit:contain;border-radius:6px">',
                obj.preview.url,
                size,
                size,
            )
        if obj.model_file:
            return format_html(
                '<a href="{}" download>{}</a>', obj.model_file.url, _(".glb file")
            )
        return obj.get_procedural_display() if obj.procedural else "–"
