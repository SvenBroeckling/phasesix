from django.contrib import admin
from django.utils.translation import gettext_lazy as _
from unfold.admin import ModelAdmin, TabularInline

from apps.characters.models import (
    Character,
    CharacterReputationAward,
    CharacterTemplate,
    CharacterVehicle,
    CharacterVehicleMachinery,
    CharacterVehicleProtectionUsed,
    Pronoun,
)


class CharacterTemplateInline(TabularInline):
    model = CharacterTemplate


class CharacterReputationAwardInline(TabularInline):
    model = CharacterReputationAward
    fields = ("amount", "reason", "awarded_by", "created_at")
    readonly_fields = ("created_at",)
    raw_id_fields = ("awarded_by",)
    extra = 0


class CharacterVehicleInline(TabularInline):
    """The character's vehicles with their state; their machinery and spent
    protection are on each vehicle's own page (the change link). A vehicle
    added here comes with its mounts' default machinery, as on the sheet."""

    model = CharacterVehicle
    extra = 0
    autocomplete_fields = ("vehicle",)
    show_change_link = True
    fields = (
        "vehicle",
        "name",
        "structure_damage",
        "shields_used",
        "fuel",
        "current_speed",
        "engine_hits",
        "steering_hits",
        "is_burning",
    )


@admin.register(Pronoun)
class PronounAdmin(ModelAdmin):
    list_display = (
        "nominative_de",
        "nominative_en",
        "dative_de",
        "dative_en",
        "possessive_de",
        "possessive_en",
        "copula_verb_de",
        "copula_verb_en",
    )
    search_fields = ("nominative_de", "nominative_en", "dative_de", "dative_en")
    fieldsets = [
        (
            None,
            {
                "fields": (
                    ("nominative_de", "nominative_en"),
                    ("dative_de", "dative_en"),
                    ("possessive_de", "possessive_en"),
                    ("copula_verb_de", "copula_verb_en"),
                )
            },
        )
    ]


@admin.register(Character)
class CharacterAdmin(ModelAdmin):
    list_display = (
        "name",
        "created_by",
        "pronoun",
        "plot",
        "campaign",
        "plot_campaign",
        "may_appear_on_start_page",
    )
    list_editable = ("may_appear_on_start_page",)
    list_filter = "campaign", "extensions", "plot", "plot__campaign", "created_by"
    search_fields = ("name",)
    inlines = [
        CharacterTemplateInline,
        CharacterReputationAwardInline,
        CharacterVehicleInline,
    ]
    filter_horizontal = ("extensions",)
    raw_id_fields = ("wiki_page",)
    readonly_fields = ("in_creation",)
    list_select_related = ("created_by", "pronoun", "plot__campaign", "campaign")
    fieldsets = [
        (
            None,
            {
                "fields": (
                    "name",
                    "slug",
                    "description",
                    ("pronoun", "lineage", "currency_map"),
                    "extensions",
                    ("campaign", "plot"),
                    "wiki_page",
                    "may_appear_on_start_page",
                    "in_creation",
                )
            },
        ),
        (
            _("Character values"),
            {
                "fields": (
                    ("size", "weight", "date_of_birth"),
                    ("entity", "attitude", "grace", "reputation"),
                    ("health", "boost", "arcana"),
                    ("base_stress", "stress"),
                    ("bonus_dice_used", "destiny_dice_used", "rerolls_used"),
                    "latest_initiative",
                )
            },
        ),
        (
            _("Horror"),
            {"fields": (("quirks_gained", "quirks_healed"),), "classes": ("collapse",)},
        ),
        (
            _("Images"),
            {
                "fields": (
                    "image",
                    ("image_copyright", "image_copyright_url"),
                    ("image_focal_x", "image_focal_y"),
                    "backdrop_image",
                    ("backdrop_copyright", "backdrop_copyright_url"),
                    ("backdrop_image_focal_x", "backdrop_image_focal_y"),
                ),
                "classes": ("collapse",),
            },
        ),
        (
            _("Ownership"),
            {
                "fields": (
                    ("created_by", "is_favorite", "archived_at", "cloned_from"),
                ),
                "classes": ("collapse",),
            },
        ),
    ]

    def save_formset(self, request, form, formset, change):
        """New vehicles get their mounts' default machinery (VI1)."""
        new = [
            inline.instance
            for inline in formset.forms
            if formset.model is CharacterVehicle and inline.instance.pk is None
        ]
        if formset.model is CharacterTemplate:
            # Added templates arrive healed, removed ones clamp (TW1).
            with form.instance.counters_following_max():
                super().save_formset(request, form, formset, change)
            return
        super().save_formset(request, form, formset, change)
        for vehicle in new:
            if vehicle.pk is not None:
                vehicle.install_default_machinery()

    @admin.display(description=_("NPC of campaign"), ordering="plot__campaign")
    def plot_campaign(self, obj):
        return obj.npc_campaign


class CharacterVehicleMachineryInline(TabularInline):
    model = CharacterVehicleMachinery
    extra = 0
    autocomplete_fields = ("machinery",)


class CharacterVehicleProtectionUsedInline(TabularInline):
    model = CharacterVehicleProtectionUsed
    extra = 0


@admin.register(CharacterVehicle)
class CharacterVehicleAdmin(ModelAdmin):
    """A character's vehicle and its state in play (extension vehicles)."""

    list_display = (
        "__str__",
        "character",
        "vehicle",
        "structure_damage",
        "fuel",
        "engine_hits",
        "steering_hits",
        "is_burning",
    )
    list_filter = ("fuel", "is_burning")
    search_fields = ("name", "character__name", "vehicle__name_de", "vehicle__name_en")
    autocomplete_fields = ("character", "vehicle")
    inlines = [CharacterVehicleMachineryInline, CharacterVehicleProtectionUsedInline]

    def save_related(self, request, form, formsets, change):
        """A vehicle added here gets its mounts' default machinery, besides
        what the machinery rows install."""
        super().save_related(request, form, formsets, change)
        if not change:
            form.instance.install_default_machinery()

    fields = (
        ("character", "vehicle", "name"),
        ("structure_damage", "shields_used", "fuel"),
        ("current_speed", "engine_hits", "steering_hits", "is_burning"),
    )
