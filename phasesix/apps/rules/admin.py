from django import forms
from django.contrib import admin
from django.core.validators import MaxValueValidator
from django.utils.translation import gettext_lazy as _
from unfold.admin import ModelAdmin, StackedInline, TabularInline

from apps.homebrew.pages import site_url
from apps.rules.models import (
    Attribute,
    Extension,
    Foe,
    FoeAction,
    FoeFeature,
    FoeProtection,
    FoeType,
    Knowledge,
    Lineage,
    Skill,
    StatusEffect,
    Template,
    TemplateCategory,
    TemplateModifier,
    TemplateRequirement,
)
from phasesix.admin_filters import ShortShortDescriptionListFilter


@admin.register(Extension)
class ExtensionAdmin(ModelAdmin):
    filter_horizontal = ("fixed_extensions",)
    list_display = (
        "name_de",
        "name_en",
        "identifier",
        "is_mandatory",
        "fa_icon_class",
        "type",
        "is_active",
        "ordering",
        "image",
    )
    list_filter = ("is_mandatory", "type", "is_active")
    list_editable = ("ordering", "is_active", "type")
    fieldsets = [
        (
            None,
            {
                "fields": (
                    ("name_de", "name_en"),
                    "identifier",
                    ("type", "ordering"),
                    ("is_active", "is_mandatory"),
                    ("year_range_de", "year_range_en"),
                    ("description_de", "description_en"),
                )
            },
        ),
        (
            _("World configuration"),
            {
                "fields": (
                    "currency_map",
                    "fixed_extensions",
                    "fixed_epoch",
                    "exclusive_languages",
                ),
                "classes": ("collapse",),
            },
        ),
        (
            _("Presentation"),
            {
                "fields": (
                    ("fa_icon_class", "fa_icon_latex"),
                    "image",
                    ("image_copyright", "image_copyright_url"),
                    ("image_focal_x", "image_focal_y"),
                ),
                "classes": ("collapse",),
            },
        ),
        (
            _("Image generation"),
            {
                "fields": ("image_prompt_prefix",),
                "classes": ("collapse",),
            },
        ),
    ]


class TemplateModifierInline(TabularInline):
    model = TemplateModifier


class TemplateRequirementInline(TabularInline):
    model = TemplateRequirement
    fk_name = "template"


@admin.register(TemplateCategory)
class TemplateCategoryAdmin(ModelAdmin):
    list_display = (
        "name_de",
        "name_en",
        "bg_color_class",
        "fg_color_class",
        "sort_order",
    )
    list_editable = ("bg_color_class", "fg_color_class", "sort_order")
    search_fields = ("name_de", "name_en", "description_de", "description_en")
    list_filter = ("allow_for_reputation", "allow_at_character_creation")
    fieldsets = [
        (
            None,
            {"fields": (("name_de", "name_en"), ("description_de", "description_en"))},
        ),
        (
            _("Presentation"),
            {"fields": (("bg_color_class", "fg_color_class"), "sort_order")},
        ),
        (
            _("Availability"),
            {"fields": (("allow_for_reputation", "allow_at_character_creation"),)},
        ),
    ]


@admin.register(Template)
class TemplateAdmin(ModelAdmin):
    inlines = [TemplateModifierInline, TemplateRequirementInline]
    search_fields = ("name_de", "name_en", "rules_de", "rules_en")
    filter_horizontal = ("extensions",)
    list_display = (
        "name",
        "cost",
        "category",
        "has_rules",
        "is_mastery",
        "npc_only",
        "show_rules_in_combat",
        "has_quote",
    )
    list_editable = ("category", "cost", "show_rules_in_combat", "is_mastery")
    list_filter = ("extensions", "category", "npc_only")
    save_as = True
    fieldsets = [
        (
            None,
            {
                "fields": (
                    ("name_de", "name_en"),
                    ("category", "cost", "is_mastery"),
                    "npc_only",
                    "extensions",
                )
            },
        ),
        (
            _("Rules"),
            {
                "fields": (
                    ("rules_de", "rules_en"),
                    ("show_rules_in_combat", "show_in_attack_dice_rolls"),
                    ("quote", "quote_author"),
                )
            },
        ),
        (
            _("Homebrew"),
            {
                "fields": (
                    ("is_homebrew", "keep_as_homebrew"),
                    "created_by",
                    ("homebrew_campaign", "homebrew_character"),
                ),
                "classes": ("collapse",),
            },
        ),
    ]


@admin.register(Attribute)
class AttributeAdmin(ModelAdmin):
    list_display = ("name_de", "name_en", "kind")
    list_editable = ("kind",)
    search_fields = (
        "name_de",
        "name_en",
        "identifier",
        "description_de",
        "description_en",
    )
    list_filter = ("kind",)
    fieldsets = [
        (
            None,
            {
                "fields": (
                    ("name_de", "name_en"),
                    "identifier",
                    "kind",
                    ("description_de", "description_en"),
                )
            },
        ),
    ]


@admin.register(Skill)
class SkillAdmin(ModelAdmin):
    list_display = (
        "name_de",
        "name_en",
        "kind",
        "reference_attribute_1",
        "reference_attribute_2",
    )
    list_editable = ("kind", "reference_attribute_1", "reference_attribute_2")
    search_fields = ("name_de", "name_en", "description_de", "description_en")
    list_filter = ("kind", "is_magical", "extensions")
    filter_horizontal = ("extensions",)
    fieldsets = [
        (
            None,
            {
                "fields": (
                    ("name_de", "name_en"),
                    ("description_de", "description_en"),
                    ("kind", "is_magical"),
                    ("reference_attribute_1", "reference_attribute_2"),
                    "extensions",
                )
            },
        ),
    ]


@admin.register(Knowledge)
class KnowledgeAdmin(ModelAdmin):
    list_display = ("name_de", "name_en", "skill")
    list_editable = ("skill",)
    search_fields = ("name_de", "name_en", "description_de", "description_en")
    list_filter = ("skill", "extensions")
    filter_horizontal = ("extensions",)
    fieldsets = [
        (
            None,
            {
                "fields": (
                    ("name_de", "name_en"),
                    ("description_de", "description_en"),
                    "skill",
                    "extensions",
                )
            },
        ),
    ]


@admin.register(Lineage)
class LineageAdmin(ModelAdmin):
    filter_horizontal = ("extensions",)
    list_display = (
        "name_de",
        "name_en",
        "template_points",
        "template",
        "base_max_stress",
        "npc_only",
    )
    list_editable = ("base_max_stress",)
    list_filter = ("extensions", "npc_only")
    fieldsets = [
        (
            None,
            {
                "fields": (
                    ("name_de", "name_en"),
                    ("description_de", "description_en"),
                    ("template", "template_points"),
                    "npc_only",
                    "extensions",
                )
            },
        ),
        (
            _("Character fundamentals"),
            {
                "fields": (
                    ("base_languages", "base_contacts"),
                    ("base_max_health", "base_max_arcana", "base_spell_points"),
                    ("base_actions", "base_minimum_roll"),
                    ("base_bonus_dice", "base_destiny_dice", "base_rerolls"),
                    ("base_evasion", "base_protection"),
                )
            },
        ),
        (
            _("Stress"),
            {
                "fields": (("base_base_stress", "base_max_stress"),),
            },
        ),
        (
            _("Body modifications"),
            {
                "fields": (
                    ("base_bio_strain", "base_energy"),
                    ("base_sockets_head", "base_sockets_torso"),
                    ("base_sockets_left_arm", "base_sockets_right_arm"),
                    ("base_sockets_left_leg", "base_sockets_right_leg"),
                ),
                "classes": ("collapse",),
            },
        ),
        (
            _("Homebrew"),
            {
                "fields": (
                    ("is_homebrew", "keep_as_homebrew"),
                    "created_by",
                    ("homebrew_campaign", "homebrew_character"),
                ),
                "classes": ("collapse",),
            },
        ),
    ]


@admin.register(StatusEffect)
class StatusEffectAdmin(ModelAdmin):
    list_display = ("name_de", "name_en", "fa_icon_class", "is_active")
    list_editable = ("is_active",)
    search_fields = ("name_de", "name_en", "rules_de", "rules_en")
    list_filter = ("is_active", "color_class", "extensions")
    filter_horizontal = ("extensions",)
    fieldsets = [
        (
            None,
            {
                "fields": (
                    ("name_de", "name_en"),
                    ("rules_de", "rules_en"),
                    ("is_active", "ordering"),
                    ("fa_icon_class", "color_class"),
                    "extensions",
                )
            },
        ),
    ]


@admin.register(FoeType)
class FoeTypeAdmin(ModelAdmin):
    list_display = ("name_de", "name_en")
    search_fields = ("name_de", "name_en")
    fieldsets = [(None, {"fields": (("name_de", "name_en"),)})]


class FoeActionInline(StackedInline):
    model = FoeAction
    extra = 0
    fields = ("name_de", "name_en", "skill", "effect_de", "effect_en")
    classes = ("collapse",)


class FoeFeatureInline(StackedInline):
    model = FoeFeature
    extra = 0
    fields = (
        ("name_de", "name_en"),
        ("kind", "ordering"),
        "description_de",
        "description_en",
    )
    classes = ("collapse",)


class FoeProtectionInline(TabularInline):
    model = FoeProtection
    extra = 0
    fields = ("protection_type", "value")


class FoeAdminForm(forms.ModelForm):
    """Staff get an error for a group size above ``Foe.GROUP_SIZE_MAX`` or on
    a role outside ``Foe.GROUP_SIZE_ROLES``, where the site's forms drop it
    and the MCP refuses it."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        field = self.fields.get("group_size")
        if field is not None:
            field.validators.append(MaxValueValidator(Foe.GROUP_SIZE_MAX))

    def clean(self):
        cleaned_data = super().clean()
        role = cleaned_data.get("role", self.instance.role)
        if (
            cleaned_data.get("group_size") is not None
            and role not in Foe.GROUP_SIZE_ROLES
        ):
            self.add_error(
                "group_size", _("Only a minion or a horde has a group size.")
            )
        return cleaned_data


@admin.register(Foe)
class FoeAdmin(ModelAdmin):
    form = FoeAdminForm
    inlines = [FoeProtectionInline, FoeFeatureInline, FoeActionInline]

    def view_on_site(self, obj):
        # A homebrew foe has no rules page; its campaign's or master's page,
        # unchecked: the admin is for staff.
        return site_url(obj, None)

    list_display = (
        "name_de",
        "name_en",
        "type",
        "role",
        "tier",
        "health",
        "actions",
        "movement",
        "strength",
        "dexterity",
        "mind",
    )
    list_filter = (
        ShortShortDescriptionListFilter,
        "type",
        "role",
        "tier",
        "extensions",
        "is_homebrew",
    )
    search_fields = (
        "name_de",
        "name_en",
        "short_description_de",
        "short_description_en",
    )
    prepopulated_fields = {"slug": ("name_de",)}
    filter_horizontal = ("extensions", "resistances", "weaknesses")

    fieldsets = [
        (
            None,
            {
                "fields": (
                    ("name_de", "name_en"),
                    "slug",
                    "short_description_de",
                    "short_description_en",
                    "type",
                    "wiki_page",
                    "extensions",
                    ("resistances", "weaknesses"),
                )
            },
        ),
        (
            _("Stats"),
            {
                "fields": (
                    ("health", "movement", "actions"),
                    ("strength", "dexterity", "mind"),
                    ("stress_test_succeeded_stress", "stress_test_failed_stress"),
                )
            },
        ),
        (
            _("Encounter"),
            {
                "fields": (
                    ("role", "tier", "group_size"),
                    "motives_and_tactics_de",
                    "motives_and_tactics_en",
                )
            },
        ),
        (
            _("Image"),
            {
                "fields": (
                    "image",
                    ("image_copyright", "image_copyright_url"),
                    ("image_focal_x", "image_focal_y"),
                ),
                "classes": ("collapse",),
            },
        ),
        (
            _("Homebrew"),
            {
                "fields": (
                    ("is_homebrew", "keep_as_homebrew"),
                    "created_by",
                    ("homebrew_campaign", "homebrew_character"),
                ),
                "classes": ("collapse",),
            },
        ),
    ]
