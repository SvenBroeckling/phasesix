from django.contrib import admin, messages
from django.templatetags.static import static
from django.utils.html import format_html
from django.utils.safestring import mark_safe
from django.utils.translation import gettext_lazy as _
from unfold.admin import ModelAdmin, TabularInline
from unfold.decorators import action
from unfold.enums import ActionVariant

from apps.table import importmap
from apps.table.models import (
    Combat,
    Combatant,
    DicePreferences,
    Table,
    TableObject,
    TablePreferences,
    TableProp,
)
from apps.table.prop_import import views as prop_import_views

# The table's three.js and its GLTFLoader (vendored with the table client).
PREVIEW_THREE = "table/js/vendor/three-0.169.0.module.min.js"
PREVIEW_LOADER = "table/js/vendor/three-0.169.0-GLTFLoader.js"


class TableObjectInline(TabularInline):
    model = TableObject
    fields = ("kind", "name", "layer", "hidden", "locked", "z")
    extra = 0
    show_change_link = True


@admin.register(Table)
class TableAdmin(ModelAdmin):
    search_fields = ("name", "campaign__name", "plot__name")
    list_display = ("name", "campaign", "plot", "modified_at")
    list_select_related = ("campaign", "plot")
    raw_id_fields = ("campaign", "plot")
    inlines = (TableObjectInline,)


@admin.register(TableObject)
class TableObjectAdmin(ModelAdmin):
    search_fields = ("name", "table__name")
    list_display = ("__str__", "table", "kind", "layer", "hidden", "locked")
    list_filter = ("kind", "layer", "hidden", "locked")
    list_select_related = ("table",)
    raw_id_fields = ("table", "character", "foe", "character_foe", "created_by")
    filter_horizontal = ("controlled_by",)


@admin.register(DicePreferences)
class DicePreferencesAdmin(ModelAdmin):
    search_fields = ("user__username",)
    list_display = ("user", "skin", "modified_at")
    list_select_related = ("user",)
    raw_id_fields = ("user",)


@admin.register(TablePreferences)
class TablePreferencesAdmin(ModelAdmin):
    search_fields = ("user__username",)
    list_display = ("user", "token_frame", "ping_style", "color", "modified_at")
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
    """The table's 3D object library: editorial content, per world (extensions).

    "Import" (top of the list) brings models in from Poly Pizza, Poly Haven,
    Sketchfab, .glb links or an upload; see ``prop_import``. Imported props
    start inactive and are switched on after a look at the live preview.
    """

    list_display = (
        "preview_thumbnail",
        "name_de",
        "name_en",
        "identifier",
        "model_kind",
        "credit_line",
        "size",
        "light_swatch",
        "ordering",
        "is_active",
    )
    list_display_links = ("preview_thumbnail", "name_de")
    list_editable = ("ordering", "is_active")
    list_filter = ("is_active", "source", "license", "procedural", "extensions")
    search_fields = ("name_de", "name_en", "identifier", "author", "source_url")
    prepopulated_fields = {"identifier": ("name_en",)}
    filter_horizontal = ("extensions",)
    readonly_fields = ("preview_large",)
    actions = ("activate", "deactivate")
    actions_list = ("import_props",)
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
        (
            _("Credits"),
            {
                "description": _(
                    "Shown to everyone at the table. Only CC0, CC-BY and CC-BY-SA "
                    "models may be used."
                ),
                "fields": (
                    ("source", "license"),
                    "source_url",
                    ("author", "author_url"),
                ),
            },
        ),
        (None, {"fields": (("ordering", "is_active"),)}),
    ]

    @admin.display(description=_("model"))
    def model_kind(self, obj):
        return obj.get_procedural_display() if obj.procedural else obj.model_file.name

    @admin.display(description=_("credits"))
    def credit_line(self, obj):
        credit = obj.credit()
        if credit is None:
            return "–"
        parts = [credit["license"], credit["author"], credit["source"]]
        return " · ".join(part for part in parts if part)

    @admin.display(description=_("preview"))
    def preview_thumbnail(self, obj):
        return self._preview(obj, 48)

    @admin.display(description=_("preview"))
    def preview_large(self, obj):
        if not obj.model_file:
            return self._preview(obj, 240)
        return format_html(
            '<div class="table-prop-preview" data-model-url="{}" data-size="{}" '
            'data-three="{}" data-loader="{}" data-label-size="{}">'
            '<canvas class="table-prop-preview__canvas" width="360" height="280"></canvas>'
            '<div class="table-prop-preview__info"></div></div>'
            '<script type="importmap">{}</script>'
            '<link rel="stylesheet" href="{}">'
            '<script type="module" src="{}"></script>',
            obj.model_file.url,
            obj.size,
            static(PREVIEW_THREE),
            static(PREVIEW_LOADER),
            _("Size: {size} m (model: {model} m)"),
            mark_safe(importmap.import_map_json()),
            importmap.asset_url("table/admin/prop-admin.css"),
            importmap.asset_url("table/admin/prop-preview.js"),
        )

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

    @admin.action(description=_("Activate"))
    def activate(self, request, queryset):
        count = queryset.update(is_active=True)
        self.message_user(
            request,
            _("%(count)d props activated.") % {"count": count},
            messages.SUCCESS,
        )

    @admin.action(description=_("Deactivate"))
    def deactivate(self, request, queryset):
        count = queryset.update(is_active=False)
        self.message_user(
            request,
            _("%(count)d props deactivated.") % {"count": count},
            messages.SUCCESS,
        )

    @action(
        description=_("Import"),
        url_path="import",
        icon="download",
        variant=ActionVariant.PRIMARY,
        permissions=["add"],
    )
    def import_props(self, request):
        return prop_import_views.import_page(self, request)
