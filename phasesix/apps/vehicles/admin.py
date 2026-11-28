from django.contrib import admin
from django.utils.translation import gettext_lazy as _
from unfold.admin import ModelAdmin, TabularInline

from apps.vehicles.models import (
    Vehicle,
    VehicleMachinery,
    VehicleMachineryProtection,
    VehicleMount,
    VehicleProtection,
    VehicleStation,
    VehicleType,
)
from phasesix.admin_filters import ShortDescriptionListFilter

HOMEBREW_FIELDSET = (
    _("Homebrew"),
    {
        "fields": (
            ("is_homebrew", "keep_as_homebrew"),
            "created_by",
            ("homebrew_campaign", "homebrew_character", "homebrew_plot"),
        ),
        "classes": ("collapse",),
    },
)

IMAGE_FIELDS = (
    "image",
    ("image_copyright", "image_copyright_url"),
    ("image_focal_x", "image_focal_y"),
)


@admin.register(VehicleType)
class VehicleTypeAdmin(ModelAdmin):
    list_display = ("name_de", "name_en", "kind", "ordering")
    list_editable = ("ordering",)
    list_filter = ("kind", "extensions", "is_homebrew")
    search_fields = ("name_de", "name_en")
    filter_horizontal = ("extensions",)
    fieldsets = [
        (
            None,
            {
                "fields": (
                    ("name_de", "name_en"),
                    ("kind", "ordering"),
                    "extensions",
                    ("description_de", "description_en"),
                )
            },
        ),
        (
            _("Homebrew"),
            {
                "fields": (
                    ("is_homebrew", "keep_as_homebrew"),
                    ("homebrew_campaign", "homebrew_character", "homebrew_plot"),
                ),
                "classes": ("collapse",),
            },
        ),
    ]


class VehicleProtectionInline(TabularInline):
    model = VehicleProtection
    extra = 0


class VehicleMountInline(TabularInline):
    model = VehicleMount
    extra = 0
    fields = (
        "name_de",
        "name_en",
        "kind",
        "size",
        "position",
        "default_machinery",
        "ordering",
    )
    autocomplete_fields = ("default_machinery",)


class VehicleStationInline(TabularInline):
    model = VehicleStation
    extra = 0


@admin.register(Vehicle)
class VehicleAdmin(ModelAdmin):
    list_display = (
        "name_de",
        "name_en",
        "type",
        "handling",
        "speed",
        "size",
        "structure",
        "price",
        "rarity",
    )
    list_editable = ("handling", "speed", "size", "structure", "price")
    list_filter = (
        ShortDescriptionListFilter,
        "is_homebrew",
        "extensions",
        "type",
        "drive",
        "rarity",
    )
    search_fields = ("name_de", "name_en")
    filter_horizontal = ("extensions",)
    inlines = [VehicleProtectionInline, VehicleMountInline, VehicleStationInline]
    fieldsets = [
        (
            None,
            {
                "fields": (
                    ("name_de", "name_en"),
                    "type",
                    "extensions",
                    ("description_de", "description_en"),
                )
            },
        ),
        (
            _("Values"),
            {
                "fields": (
                    ("handling", "speed", "size"),
                    ("structure", "shields"),
                    ("sensors", "autopilot"),
                    ("seats", "cargo"),
                    ("drive", "concealment"),
                    ("price", "rarity"),
                )
            },
        ),
        (_("Image"), {"fields": IMAGE_FIELDS, "classes": ("collapse",)}),
        HOMEBREW_FIELDSET,
    ]


class VehicleMachineryProtectionInline(TabularInline):
    model = VehicleMachineryProtection
    extra = 0


@admin.register(VehicleMachinery)
class VehicleMachineryAdmin(ModelAdmin):
    inlines = [VehicleMachineryProtectionInline]
    list_display = ("name_de", "name_en", "kind", "size", "weapon", "item", "price")
    list_editable = ("price",)
    list_filter = ("kind", "size", "extensions", "is_homebrew", "rarity")
    search_fields = ("name_de", "name_en")
    filter_horizontal = ("extensions",)
    autocomplete_fields = ("weapon", "item")
    fieldsets = [
        (
            None,
            {
                "fields": (
                    ("name_de", "name_en"),
                    ("kind", "size"),
                    ("weapon", "item"),
                    ("price", "rarity"),
                    "extensions",
                    ("description_de", "description_en"),
                )
            },
        ),
        (
            _("What it changes on the vehicle"),
            {
                "fields": (
                    ("handling_modifier", "speed_modifier", "size_modifier"),
                    ("structure_modifier", "sensors_modifier", "shields_modifier"),
                ),
                "description": _(
                    "Added to the vehicle's values while installed and working; "
                    "protection below."
                ),
            },
        ),
        (_("Image"), {"fields": IMAGE_FIELDS, "classes": ("collapse",)}),
        HOMEBREW_FIELDSET,
    ]
