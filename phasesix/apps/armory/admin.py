from django import forms
from django.contrib import admin, messages
from django.contrib.admin import helpers
from django.template.response import TemplateResponse
from django.utils.translation import gettext_lazy as _
from unfold.admin import ModelAdmin, TabularInline

from apps.armory.models import (
    AttackMode,
    CurrencyMap,
    CurrencyMapUnit,
    Item,
    ItemBrewingEffect,
    ItemType,
    Keyword,
    ProtectionType,
    RiotGear,
    RiotGearModifier,
    RiotGearProtection,
    RiotGearType,
    Weapon,
    WeaponKeyword,
    WeaponModification,
    WeaponModificationKeyword,
    WeaponModificationType,
    WeaponType,
)
from phasesix.admin_filters import ShortDescriptionListFilter, ShortRulesListFilter
from phasesix.merge import MergeError, merge_objects, options_for


class WeaponKeywordInline(TabularInline):
    model = WeaponKeyword


@admin.register(Weapon)
class WeaponAdmin(ModelAdmin):
    list_display = (
        "name_de",
        "name_en",
        "rarity",
        "price",
    )
    list_editable = ("rarity",)
    list_filter = (
        ShortDescriptionListFilter,
        "rarity",
        "is_hand_to_hand_weapon",
        "is_homebrew",
        "type",
        "extensions",
    )
    search_fields = "name_en", "name_de"
    inlines = [WeaponKeywordInline]
    filter_horizontal = ("extensions", "attack_modes")
    fieldsets = [
        (
            None,
            {
                "fields": (
                    (
                        "name_de",
                        "name_en",
                        "is_hand_to_hand_weapon",
                        "is_throwing_weapon",
                    ),
                    ("extensions",),
                    ("attack_modes",),
                    ("type", "rarity", "weight", "price"),
                    (
                        "description_de",
                        "description_en",
                    ),
                    ("rules_de", "rules_en"),
                    ("image", "image_copyright", "image_copyright_url"),
                )
            },
        ),
        (
            _("Homebrew"),
            {
                "fields": (
                    (
                        "is_homebrew",
                        "keep_as_homebrew",
                    ),
                    "created_by",
                    (
                        "homebrew_campaign",
                        "homebrew_character",
                    ),
                ),
                "classes": ("collapse",),
            },
        ),
    ]


@admin.register(ProtectionType)
class ProtectionTypeAdmin(ModelAdmin):
    list_display = (
        "name_en",
        "name_de",
        "ordering",
        "letter_de",
        "letter_en",
        "color_class",
        "icon_class",
    )
    list_editable = ("ordering", "color_class", "icon_class", "letter_de", "letter_en")
    fieldsets = [
        (
            None,
            {"fields": (("name_de", "name_en"), ("description_de", "description_en"))},
        ),
        (
            _("Display"),
            {
                "fields": (
                    ("letter_de", "letter_en"),
                    ("color_class", "icon_class"),
                    "ordering",
                )
            },
        ),
    ]


class RiotGearProtectionInline(TabularInline):
    model = RiotGearProtection


class RiotGearModifierInline(TabularInline):
    model = RiotGearModifier


@admin.register(RiotGear)
class RiotGearAdmin(ModelAdmin):
    list_display = (
        "name_de",
        "name_en",
        "type",
        "price",
        "encumbrance",
        "concealment",
        "shield_cover",
        "weight",
    )
    list_editable = (
        "weight",
        "price",
        "encumbrance",
        "shield_cover",
        "concealment",
    )
    inlines = [RiotGearProtectionInline, RiotGearModifierInline]
    list_filter = (
        ShortDescriptionListFilter,
        "is_homebrew",
        "extensions",
        "type",
    )
    filter_horizontal = ("extensions",)
    search_fields = "name_de", "name_en"
    fieldsets = [
        (
            None,
            {
                "fields": (
                    ("name_de", "name_en"),
                    "extensions",
                    ("type", "price", "weight"),
                    ("shield_cover",),
                    ("concealment", "encumbrance"),
                    ("description_de", "description_en"),
                    ("rules_de", "rules_en"),
                    ("image", "image_copyright", "image_copyright_url"),
                )
            },
        ),
        (
            _("Homebrew"),
            {
                "fields": (
                    (
                        "is_homebrew",
                        "keep_as_homebrew",
                    ),
                    "created_by",
                    (
                        "homebrew_campaign",
                        "homebrew_character",
                    ),
                ),
                "classes": ("collapse",),
            },
        ),
    ]


@admin.register(ItemType)
class ItemTypeAdmin(ModelAdmin):
    list_display = ("name_en", "name_de", "ordering")
    list_editable = ("ordering",)
    fieldsets = [
        (
            None,
            {
                "fields": (
                    ("name_de", "name_en"),
                    ("description_de", "description_en"),
                    "ordering",
                )
            },
        )
    ]


@admin.register(ItemBrewingEffect)
class ItemBrewingEffectAdmin(ModelAdmin):
    list_display = ("name_de", "name_en")
    fieldsets = [(None, {"fields": (("name_de", "name_en"),)})]


class MergeItemForm(forms.Form):
    new = forms.ModelChoiceField(
        queryset=Item.objects.none(),
        label=_("Merge into"),
        help_text=_(
            "The item that stays. Every reference to the selected item moves to "
            "it, then the selected item is deleted."
        ),
    )

    def __init__(self, old, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["new"].queryset = Item.objects.exclude(pk=old.pk).order_by(
            "name_de", "pk"
        )
        self.fields["new"].label_from_instance = lambda item: f"{item} ({item.pk})"


@admin.register(Item)
class ItemAdmin(ModelAdmin):
    actions = ["merge_into"]

    @admin.action(
        description=_("Merge into another item"), permissions=["delete", "change"]
    )
    def merge_into(self, request, queryset):
        """``phasesix.merge`` with the item rules (``apps.armory.item_merge``)
        for one selected item: pick the item that stays, see the dry run, then
        merge."""
        if queryset.count() != 1:
            self.message_user(
                request, _("Select exactly one item to merge."), messages.WARNING
            )
            return None
        old = queryset.get()
        form = MergeItemForm(old, request.POST if "new" in request.POST else None)
        preview = None
        if form.is_bound and form.is_valid():
            new = form.cleaned_data["new"]
            try:
                if request.POST.get("confirm") == f"{old.pk}:{new.pk}":
                    result = merge_objects(old, new, **options_for(Item))
                    self.message_user(request, "; ".join(result.lines()))
                    return None
                preview = merge_objects(old, new, dry_run=True, **options_for(Item))
            except MergeError as error:
                self.message_user(request, str(error), messages.ERROR)
                return None
        return TemplateResponse(
            request,
            "admin/merge_into.html",
            {
                **self.admin_site.each_context(request),
                "title": _("Merge %(item)s into another item") % {"item": old},
                "description": _(
                    "%(item)s is merged into the item you pick: the characters' "
                    "items, recipe ingredients, vehicle machinery, copies and text "
                    "links point at that item, then %(item)s is deleted. The item "
                    "that stays keeps its own name, text and values."
                )
                % {"item": old},
                "opts": self.model._meta,
                "old": old,
                "form": form,
                "preview": preview,
                "confirm": preview and f"{old.pk}:{form.cleaned_data['new'].pk}",
                "action_checkbox_name": helpers.ACTION_CHECKBOX_NAME,
            },
        )

    list_display = (
        "name_de",
        "name_en",
        "type",
        "weight",
        "rarity",
        "price",
        "is_container",
        "skill",
        "concealment",
        "usable_in_combat",
    )
    list_editable = (
        "concealment",
        "type",
        "rarity",
        "is_container",
        "usable_in_combat",
        "skill",
    )
    list_filter = (
        ShortDescriptionListFilter,
        "type",
        "extensions",
    )
    filter_horizontal = ("extensions", "brewing_effects")
    search_fields = (
        "name_de",
        "name_en",
        "description_de",
        "description_en",
        "rules_de",
        "rules_en",
    )
    fieldsets = [
        (
            None,
            {
                "fields": (
                    ("name_en", "name_de"),
                    ("type", "rarity", "price"),
                    ("weight", "concealment", "charges"),
                    ("usable_in_combat", "is_container"),
                    "extensions",
                    ("description_en", "description_de"),
                    ("rules_en", "rules_de"),
                    ("skill", "attribute", "knowledge"),
                    "brewing_effects",
                    "dice_roll_string",
                    ("image", "image_copyright", "image_copyright_url"),
                ),
            },
        ),
        (
            _("Homebrew"),
            {
                "fields": (
                    (
                        "is_homebrew",
                        "keep_as_homebrew",
                    ),
                    "created_by",
                    (
                        "homebrew_campaign",
                        "homebrew_character",
                    ),
                ),
                "classes": ("collapse",),
            },
        ),
    ]


@admin.register(WeaponType)
class WeaponTypeAdmin(ModelAdmin):
    list_display = ("name_en", "name_de", "ordering")
    list_editable = ("ordering",)
    fieldsets = [
        (
            None,
            {
                "fields": (
                    ("name_de", "name_en"),
                    ("description_de", "description_en"),
                    "ordering",
                )
            },
        )
    ]


@admin.register(RiotGearType)
class RiotGearTypeAdmin(ModelAdmin):
    list_display = ("name_en", "name_de", "ordering")
    list_editable = ("ordering",)
    fieldsets = [
        (
            None,
            {
                "fields": (
                    ("name_de", "name_en"),
                    ("description_de", "description_en"),
                    ("is_shield", "ordering"),
                )
            },
        )
    ]


@admin.register(WeaponModificationType)
class WeaponModificationTypeAdmin(ModelAdmin):
    list_display = ("name_de", "name_en", "unique_equip")
    fieldsets = [
        (
            None,
            {
                "fields": (
                    ("name_de", "name_en"),
                    ("description_de", "description_en"),
                    "unique_equip",
                )
            },
        )
    ]


class WeapomModificationKeywordInline(TabularInline):
    model = WeaponModificationKeyword


@admin.register(WeaponModification)
class WeaponModificationAdmin(ModelAdmin):
    list_display = ("name_de", "name_en", "type", "extension_string", "price")
    list_filter = (
        ShortDescriptionListFilter,
        ShortRulesListFilter,
        "type",
    )
    search_fields = "name_de", "name_en"
    filter_horizontal = ("extensions", "available_for_weapon_types")
    inlines = [WeapomModificationKeywordInline]
    fieldsets = [
        (
            None,
            {
                "fields": (
                    ("name_de", "name_en"),
                    ("type", "price"),
                    ("extensions",),
                    ("available_for_weapon_types"),
                    ("description_de", "description_en"),
                    ("rules_de", "rules_en"),
                )
            },
        ),
    ]


@admin.register(AttackMode)
class AttackModeAdmin(ModelAdmin):
    list_display = ("name_de", "name_en", "dice_bonus", "can_crit")
    list_editable = ("dice_bonus", "can_crit")
    fieldsets = [
        (
            None,
            {
                "fields": (
                    ("name_de", "name_en"),
                    ("dice_bonus", "capacity_consumed"),
                    "can_crit",
                )
            },
        )
    ]


class CurrencyMapUnitInline(TabularInline):
    model = CurrencyMapUnit


@admin.register(CurrencyMap)
class CurrencyMapAdmin(ModelAdmin):
    inlines = [CurrencyMapUnitInline]
    list_display = ("name",)
    search_fields = ("name",)
    fieldsets = [(None, {"fields": ("name",)})]


@admin.register(CurrencyMapUnit)
class CurrencyMapUnitAdmin(ModelAdmin):
    list_display = (
        "name_de",
        "name_en",
        "currency_map",
        "ordering",
        "is_common",
        "value",
    )
    list_editable = ("name_en", "ordering", "is_common", "value")
    list_filter = ("currency_map", "is_common")
    fieldsets = [
        (
            None,
            {
                "fields": (
                    "currency_map",
                    ("name_de", "name_en"),
                    ("value", "ordering"),
                    ("is_common", "color_class"),
                    "fa_icon_class",
                )
            },
        )
    ]


@admin.register(Keyword)
class KeywordAdmin(ModelAdmin):
    list_display = (
        "name_de",
        "name_en",
        "is_rare",
        "ordering",
        "is_evergreen",
        "show_in_summary",
    )
    list_editable = ("ordering", "is_rare", "is_evergreen", "show_in_summary")
    fieldsets = [
        (
            None,
            {
                "fields": (
                    ("name_de", "name_en"),
                    "identifier",
                    ("description_de", "description_en"),
                )
            },
        ),
        (
            _("Display"),
            {
                "fields": (
                    ("is_rare", "is_evergreen"),
                    ("show_in_dice_rolls", "show_in_summary"),
                    "ordering",
                )
            },
        ),
    ]
