from django.contrib import admin
from django.utils.translation import gettext_lazy as _
from unfold.admin import ModelAdmin, TabularInline

from apps.vehicles.models import (
    ActiveVehicleStatusEffect,
    FuelType,
    MountPoint,
    Vehicle,
    VehicleMachinery,
    VehicleMountPoint,
    VehicleStatusEffect,
    VehicleType,
)
from phasesix.admin_filters import ShortDescriptionListFilter

HOMEBREW_FIELDSET = (
    _("Homebrew"),
    {
        "fields": (
            ("is_homebrew", "keep_as_homebrew"),
            ("homebrew_campaign", "homebrew_character"),
        ),
        "classes": ("collapse",),
    },
)

IMAGE_FIELDSET = (
    _("Image"),
    {
        "fields": (
            "image",
            ("image_copyright", "image_copyright_url"),
            ("image_focal_x", "image_focal_y"),
        ),
        "classes": ("collapse",),
    },
)


@admin.register(VehicleType)
class VehicleTypeAdmin(ModelAdmin):
    list_display = ("name_de", "name_en", "is_flying", "is_water", "is_space")
    list_editable = ("is_flying", "is_water", "is_space")
    list_filter = (
        ShortDescriptionListFilter,
        "is_flying",
        "is_water",
        "is_space",
        "is_homebrew",
        "extensions",
    )
    search_fields = ("name_de", "name_en")
    filter_horizontal = ("extensions",)
    fieldsets = [
        (
            None,
            {
                "fields": (
                    ("name_de", "name_en"),
                    ("description_de", "description_en"),
                    ("is_flying", "is_water", "is_space"),
                    "extensions",
                )
            },
        ),
        HOMEBREW_FIELDSET,
    ]


@admin.register(MountPoint)
class MountPointAdmin(ModelAdmin):
    list_display = ("name_de", "name_en", "mount_type", "size", "direction")
    list_editable = ("mount_type", "size", "direction")
    list_filter = (
        ShortDescriptionListFilter,
        "mount_type",
        "size",
        "direction",
        "is_homebrew",
        "extensions",
    )
    search_fields = ("name_de", "name_en")
    filter_horizontal = ("extensions",)
    fieldsets = [
        (
            None,
            {
                "fields": (
                    ("name_de", "name_en"),
                    ("description_de", "description_en"),
                    ("mount_type", "size", "direction"),
                    "extensions",
                )
            },
        ),
        HOMEBREW_FIELDSET,
    ]


@admin.register(VehicleMachinery)
class VehicleMachineryAdmin(ModelAdmin):
    list_display = (
        "name_de",
        "name_en",
        "required_mount_type",
        "required_mount_size",
        "power_consumption",
        "weight",
        "price",
    )
    list_editable = ("power_consumption", "weight", "price")
    list_filter = (
        ShortDescriptionListFilter,
        "required_mount_type",
        "required_mount_size",
        "is_homebrew",
        "extensions",
    )
    search_fields = ("name_de", "name_en")
    autocomplete_fields = ("weapon", "item")
    filter_horizontal = ("extensions",)
    fieldsets = [
        (
            None,
            {
                "fields": (
                    ("name_de", "name_en"),
                    ("description_de", "description_en"),
                    ("weapon", "item"),
                    ("required_mount_type", "required_mount_size"),
                    ("power_consumption", "weight", "price"),
                    "extensions",
                )
            },
        ),
        IMAGE_FIELDSET,
        HOMEBREW_FIELDSET,
    ]


@admin.register(FuelType)
class FuelTypeAdmin(ModelAdmin):
    list_display = (
        "name_de",
        "name_en",
        "is_renewable",
        "energy_density",
        "cost_per_unit",
    )
    list_editable = ("is_renewable", "energy_density", "cost_per_unit")
    list_filter = (ShortDescriptionListFilter, "is_renewable", "extensions")
    search_fields = ("name_de", "name_en")
    filter_horizontal = ("extensions",)
    fieldsets = [
        (
            None,
            {
                "fields": (
                    ("name_de", "name_en"),
                    ("description_de", "description_en"),
                    ("is_renewable", "energy_density", "cost_per_unit"),
                    "extensions",
                )
            },
        ),
    ]


class VehicleMountPointInline(TabularInline):
    model = VehicleMountPoint
    autocomplete_fields = ("mount_point", "mounted_machinery")
    extra = 0


class ActiveVehicleStatusEffectInline(TabularInline):
    model = ActiveVehicleStatusEffect
    autocomplete_fields = ("status_effect", "applied_by")
    extra = 0


@admin.register(Vehicle)
class VehicleAdmin(ModelAdmin):
    list_display = (
        "name_de",
        "name_en",
        "vehicle_type",
        "tech_level",
        "rarity",
        "max_speed",
        "durability",
        "armor",
        "price",
    )
    list_editable = ("tech_level", "rarity", "price")
    list_filter = (
        ShortDescriptionListFilter,
        "vehicle_type",
        "tech_level",
        "rarity",
        "fuel_type",
        "is_homebrew",
        "extensions",
    )
    search_fields = ("name_de", "name_en")
    autocomplete_fields = ("vehicle_type", "fuel_type")
    filter_horizontal = ("extensions",)
    inlines = [VehicleMountPointInline, ActiveVehicleStatusEffectInline]
    fieldsets = [
        (
            None,
            {
                "fields": (
                    ("name_de", "name_en"),
                    ("description_de", "description_en"),
                    ("vehicle_type", "tech_level"),
                    ("rarity", "price"),
                    "extensions",
                )
            },
        ),
        (
            _("Crew and capacity"),
            {"fields": (("crew_required", "passenger_capacity", "cargo_capacity"),)},
        ),
        (
            _("Performance and combat"),
            {
                "fields": (
                    ("max_speed", "acceleration", "handling"),
                    ("durability", "armor"),
                    ("evasion", "stealth"),
                )
            },
        ),
        (
            _("Fuel and power"),
            {
                "fields": (
                    "fuel_type",
                    ("fuel_capacity", "fuel_efficiency", "range"),
                    ("energy_capacity", "power_output"),
                )
            },
        ),
        (
            _("Dimensions"),
            {
                "fields": (("length", "width", "height", "weight"),),
                "classes": ("collapse",),
            },
        ),
        IMAGE_FIELDSET,
        HOMEBREW_FIELDSET,
    ]


@admin.register(VehicleMountPoint)
class VehicleMountPointAdmin(ModelAdmin):
    list_display = (
        "__str__",
        "vehicle",
        "mount_point",
        "mounted_machinery",
        "is_operational",
        "damage_level",
    )
    list_editable = ("is_operational", "damage_level")
    list_filter = ("is_operational", "mount_point__mount_type", "vehicle")
    search_fields = (
        "custom_name",
        "vehicle__name_de",
        "vehicle__name_en",
        "mount_point__name_de",
        "mount_point__name_en",
    )
    autocomplete_fields = ("vehicle", "mount_point", "mounted_machinery")
    fieldsets = [
        (
            None,
            {
                "fields": (
                    ("vehicle", "mount_point"),
                    ("mounted_machinery", "custom_name"),
                    ("is_operational", "damage_level"),
                )
            },
        ),
    ]


@admin.register(VehicleStatusEffect)
class VehicleStatusEffectAdmin(ModelAdmin):
    list_display = (
        "name_de",
        "name_en",
        "is_positive",
        "duration",
        "speed_modifier",
        "handling_modifier",
        "armor_modifier",
        "power_modifier",
        "evasion_modifier",
    )
    list_editable = ("is_positive", "duration")
    list_filter = (ShortDescriptionListFilter, "is_positive")
    search_fields = ("name_de", "name_en")
    fieldsets = [
        (
            None,
            {
                "fields": (
                    ("name_de", "name_en"),
                    ("description_de", "description_en"),
                    ("is_positive", "duration"),
                )
            },
        ),
        (
            _("Modifiers"),
            {
                "fields": (
                    ("speed_modifier", "handling_modifier", "evasion_modifier"),
                    ("armor_modifier", "power_modifier"),
                )
            },
        ),
    ]


@admin.register(ActiveVehicleStatusEffect)
class ActiveVehicleStatusEffectAdmin(ModelAdmin):
    list_display = (
        "status_effect",
        "vehicle",
        "remaining_duration",
        "applied_by",
        "applied_at",
    )
    list_filter = ("status_effect", "applied_at")
    search_fields = (
        "vehicle__name_de",
        "vehicle__name_en",
        "status_effect__name_de",
        "status_effect__name_en",
    )
    autocomplete_fields = ("vehicle", "status_effect", "applied_by")
    readonly_fields = ("applied_at",)
    fieldsets = [
        (
            None,
            {
                "fields": (
                    ("vehicle", "status_effect"),
                    ("remaining_duration", "applied_at"),
                    "applied_by",
                )
            },
        ),
    ]
