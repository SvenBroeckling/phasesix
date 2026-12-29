from django import forms
from django.contrib import admin, messages
from django.contrib.admin import helpers
from django.core.validators import MaxValueValidator
from django.template.response import TemplateResponse
from django.urls import reverse
from django.utils.html import format_html_join
from django.utils.translation import gettext_lazy as _
from unfold.admin import ModelAdmin, StackedInline, TabularInline

from apps.homebrew.pages import site_url
from apps.rules.foe_merge import MergeError, merge_foe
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
    TemplateWorldImage,
)
from phasesix.admin_filters import FoeDescriptionListFilter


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
                    "vehicle_icon",
                    "image",
                    ("image_copyright", "image_copyright_url"),
                    ("image_focal_x", "image_focal_y"),
                ),
                "classes": ("collapse",),
            },
        ),
    ]


class TemplateModifierInline(TabularInline):
    model = TemplateModifier


class TemplateWorldImageFormSet(forms.BaseInlineFormSet):
    def _construct_form(self, i, **kwargs):
        """Saving as new keeps the images: the browser does not send them again."""
        # Read first: the formset clears the ids of a copy.
        original_id = self.data.get(f"{self.prefix}-{i}-id") if self.is_bound else None
        form = super()._construct_form(i, **kwargs)
        if self.save_as_new and original_id:
            original = TemplateWorldImage.objects.filter(pk=original_id).first()
            if original is not None:
                form.initial["image"] = original.image
        return form


class TemplateWorldImageInline(TabularInline):
    model = TemplateWorldImage
    formset = TemplateWorldImageFormSet
    fields = ("world", "image", "image_copyright", "image_copyright_url")
    extra = 0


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
    inlines = [TemplateModifierInline, TemplateWorldImageInline]
    search_fields = ("name_de", "name_en", "rules_de", "rules_en")
    filter_horizontal = ("extensions", "hidden_in_worlds")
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
    list_filter = (
        "extensions",
        "category",
        "npc_only",
        ("variant_of", admin.RelatedOnlyFieldListFilter),
    )
    save_as = True
    fieldsets = [
        (
            None,
            {
                "fields": (
                    ("name_de", "name_en"),
                    ("category", "cost", "is_mastery"),
                    "variant_of",
                    "npc_only",
                    "extensions",
                    "hidden_in_worlds",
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
                    ("image", "image_copyright", "image_copyright_url"),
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
    )
    list_editable = ("kind", "reference_attribute_1")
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
                    "reference_attribute_1",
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
        "variants",
        "base_max_stress",
        "npc_only",
    )
    list_editable = ("base_max_stress",)
    list_filter = ("extensions", "npc_only")
    readonly_fields = ("variants",)
    fieldsets = [
        (
            None,
            {
                "fields": (
                    ("name_de", "name_en"),
                    ("description_de", "description_en"),
                    ("rules_de", "rules_en"),
                    "variants",
                    "template_points",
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

    def get_queryset(self, request):
        return super().get_queryset(request).prefetch_related("variants")

    @admin.display(description=_("variants"))
    def variants(self, obj):
        """The lineage's variants, linked: each template names its lineage."""
        if obj is None or obj.pk is None:
            return "-"
        return (
            format_html_join(
                ", ",
                '<a href="{}">{}</a>',
                (
                    (reverse("admin:rules_template_change", args=[v.pk]), v)
                    for v in sorted(obj.variants.all(), key=lambda v: v.pk)
                ),
            )
            or "-"
        )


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


class MergeFoeForm(forms.Form):
    new = forms.ModelChoiceField(
        queryset=Foe.objects.none(),
        label=_("Merge into"),
        help_text=_(
            "The foe that stays. Every reference to the selected foe moves to "
            "it, then the selected foe is deleted."
        ),
    )

    def __init__(self, old, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["new"].queryset = Foe.objects.exclude(pk=old.pk).order_by(
            "name_de", "slug"
        )
        self.fields["new"].label_from_instance = lambda foe: f"{foe} ({foe.slug})"


@admin.register(Foe)
class FoeAdmin(ModelAdmin):
    form = FoeAdminForm
    inlines = [FoeProtectionInline, FoeFeatureInline, FoeActionInline]
    actions = ["merge_into"]

    @admin.action(
        description=_("Merge into another foe"), permissions=["delete", "change"]
    )
    def merge_into(self, request, queryset):
        """``apps.rules.foe_merge`` for one selected foe: pick the foe that
        stays, see the dry run, then merge."""
        if queryset.count() != 1:
            self.message_user(
                request, _("Select exactly one foe to merge."), messages.WARNING
            )
            return None
        old = queryset.get()
        form = MergeFoeForm(old, request.POST if "new" in request.POST else None)
        preview = None
        if form.is_bound and form.is_valid():
            new = form.cleaned_data["new"]
            try:
                if request.POST.get("confirm") == old.slug + ":" + new.slug:
                    result = merge_foe(old, new)
                    self.message_user(request, "; ".join(result.lines()))
                    return None
                preview = merge_foe(old, new, dry_run=True)
            except MergeError as error:
                self.message_user(request, str(error), messages.ERROR)
                return None
        return TemplateResponse(
            request,
            "admin/rules/foe/merge_into.html",
            {
                **self.admin_site.each_context(request),
                "title": _("Merge %(foe)s into another foe") % {"foe": old},
                "opts": self.model._meta,
                "old": old,
                "form": form,
                "preview": preview,
                "confirm": preview and f"{old.slug}:{preview.new}",
                "action_checkbox_name": helpers.ACTION_CHECKBOX_NAME,
            },
        )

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
        FoeDescriptionListFilter,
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
    filter_horizontal = (
        "extensions",
        "hidden_in_worlds",
        "resistances",
        "weaknesses",
    )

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
                    "hidden_in_worlds",
                    ("resistances", "weaknesses"),
                ),
                "description": _(
                    "Without a short description or an image of its own, the foe "
                    "shows the opening and the image of its wiki page."
                ),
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
