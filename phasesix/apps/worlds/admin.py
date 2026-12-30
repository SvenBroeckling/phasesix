from django import forms
from django.contrib import admin, messages
from django.utils.translation import gettext_lazy as _
from django.utils.translation import ngettext
from unfold.admin import ModelAdmin, StackedInline, TabularInline
from unfold.widgets import UnfoldAdminSelectWidget

from apps.worlds.models import (
    Language,
    LanguageGroup,
    WikiPage,
    WikiPageEmbedding,
    WikiPageFoeResistanceOrWeakness,
    WikiPageFoeType,
    WikiPageGameAction,
    WikiPageGameValues,
    WikiPageImage,
    World,
    WorldLeadImage,
)
from apps.worlds.wiki_page_links import (
    losing_copies_of,
    names_of,
    originals_of,
    release_links,
)


class WikiLinksAdminMixin:
    """Deleting wiki pages, alone or with their world: foes and gods hold on to them
    until their links are released, and the originals of the persons go with them."""

    actions = ("release_wiki_links",)

    def pages_of(self, objs):
        raise NotImplementedError

    @admin.action(
        description=_("Release the links of foes, gods and copied characters"),
        permissions=["change"],
    )
    def release_wiki_links(self, request, queryset):
        released = release_links(self.pages_of(queryset))
        count = sum(released.counts.values())
        if count or not released.kept:
            self.message_user(
                request,
                ngettext(
                    "%(count)d link released. It keeps the text and image it showed.",
                    "%(count)d links released. They keep the texts and images they "
                    "showed.",
                    count,
                )
                % {"count": count},
            )
        if released.kept:
            self.message_user(
                request,
                _(
                    "Still linked: %(names)s. Not everyone can read their wiki page, "
                    "and releasing them would publish its text and image."
                )
                % {"names": names_of(released.kept)},
                messages.WARNING,
            )

    def get_deleted_objects(self, objs, request):
        """Also name the originals, which only the signal deletes, and say how many
        copies end up without their text and image."""
        deleted, counts, perms, protected = super().get_deleted_objects(objs, request)
        pages = self.pages_of(objs)
        losing = len(losing_copies_of(pages))
        if losing:
            deleted = [
                ngettext(
                    "%(count)d copied character loses the text or image it shows, "
                    "because not everyone can read its wiki page.",
                    "%(count)d copied characters lose the text or image they show, "
                    "because not everyone can read their wiki page.",
                    losing,
                )
                % {"count": losing},
                *deleted,
            ]
        originals = originals_of(pages)
        if originals:
            deleted = [
                *deleted,
                _("The originals of the persons on these pages:"),
                [character.name for character in originals],
            ]
        return deleted, counts, perms, protected


class WorldLeadImageInline(TabularInline):
    model = WorldLeadImage
    raw_id_fields = ("character",)


@admin.register(World)
class WorldAdmin(WikiLinksAdminMixin, ModelAdmin):
    list_display = (
        "name_de",
        "name_en",
        "is_active",
        "is_showcase",
        "is_master_world",
        "ordering",
    )
    list_filter = ("is_active", "is_showcase", "is_master_world", "is_core")
    search_fields = ("name_de", "name_en")
    inlines = [WorldLeadImageInline]
    autocomplete_fields = ("members",)
    raw_id_fields = ("persons_page",)
    list_editable = ("is_active", "ordering")
    fieldsets = [
        (
            None,
            {
                "fields": (
                    ("name_de", "name_en"),
                    "slug",
                    ("is_active", "is_default", "ordering"),
                    "extension",
                    ("is_core", "visibility"),
                    ("is_showcase", "is_master_world"),
                    "persons_page",
                )
            },
        ),
        (
            _("Brand"),
            {
                "fields": (
                    ("brand_name_de", "brand_name_en"),
                    ("brand_claim_de", "brand_claim_en"),
                    "brand_logo",
                    "scss_file",
                    "pdf_background",
                )
            },
        ),
        (
            _("Descriptions"),
            {
                "fields": (
                    ("description_1_de", "description_1_en"),
                    ("description_2_de", "description_2_en"),
                    ("description_3_de", "description_3_en"),
                )
            },
        ),
        (
            _("AI images"),
            {"fields": ("image_prompt",), "classes": ("collapse",)},
        ),
        (
            _("Domains and units"),
            {
                "fields": (
                    ("dns_domain_name", "session_cookie_domain"),
                    ("info_name_cm_de", "info_name_cm_en"),
                    ("info_name_kg_de", "info_name_kg_en"),
                ),
                "classes": ("collapse",),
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
            _("Ownership"),
            {"fields": ("created_by", "members"), "classes": ("collapse",)},
        ),
    ]

    def pages_of(self, objs):
        return WikiPage.objects.filter(world__in=objs)


class WikiPageImageInline(TabularInline):
    model = WikiPageImage
    extra = 0


class WikiPageGameValuesInline(StackedInline):
    model = WikiPageGameValues
    extra = 0


class WikiPageGameActionInline(StackedInline):
    model = WikiPageGameAction
    extra = 0


class WikiPageEmbeddingInline(TabularInline):
    model = WikiPageEmbedding
    raw_id_fields = ("character",)
    extra = 0


class WikiPageAdminForm(forms.ModelForm):
    """Asks what happens to the original when the page gets another one or none."""

    # Who keeps an old original (``WikiPageAdmin.get_form``).
    user = None
    KEEP = "keep"

    former_original = forms.ChoiceField(
        label=_("the old original"),
        choices=[
            (WikiPage.DELETE, _("Delete it")),
            (KEEP, _("Keep it as a character of my own")),
        ],
        initial=WikiPage.DELETE,
        required=False,
        widget=UnfoldAdminSelectWidget,
        help_text=_(
            "Only counts if you change or remove the character. If you keep the old "
            "one, it takes over the text and image of this page, and everybody can "
            "see its sheet, even if the world is private."
        ),
    )

    def clean(self):
        cleaned = super().clean()
        if "character" in self.changed_data:
            keep = self.cleaned_data.get("former_original") == self.KEEP
            self.instance.former_original = self.user if keep else WikiPage.DELETE
        return cleaned


@admin.register(WikiPage)
class WikiPageAdmin(WikiLinksAdminMixin, ModelAdmin):
    form = WikiPageAdminForm
    list_display = (
        "name_de",
        "name_en",
        "short_name_de",
        "short_name_en",
        "is_active",
        "parent",
        "ordering",
    )
    list_editable = (
        "is_active",
        "ordering",
        "short_name_de",
        "short_name_en",
    )
    save_as = True
    raw_id_fields = ("character",)
    list_filter = (
        "is_active",
        "is_person",
        "world",
        "wikipagegamevalues__type",
    )
    search_fields = (
        "name_de",
        "world__name_de",
        "name_en",
        "world__name_en",
        "text_de",
        "text_en",
    )
    inlines = (
        WikiPageImageInline,
        WikiPageGameValuesInline,
        WikiPageGameActionInline,
        WikiPageEmbeddingInline,
    )
    fieldsets = [
        (
            None,
            {
                "fields": (
                    ("name_de", "name_en"),
                    ("short_name_de", "short_name_en"),
                    "slug",
                    ("world", "parent"),
                    ("is_active", "ordering"),
                    ("is_person", "character"),
                    "former_original",
                )
            },
        ),
        (_("Content"), {"fields": (("text_de", "text_en"),)}),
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
            _("Backdrop image"),
            {
                "fields": (
                    "backdrop_image",
                    ("backdrop_copyright", "backdrop_copyright_url"),
                    ("backdrop_image_focal_x", "backdrop_image_focal_y"),
                ),
                "classes": ("collapse",),
            },
        ),
        (_("Ownership"), {"fields": ("created_by",), "classes": ("collapse",)}),
    ]

    def pages_of(self, objs):
        return WikiPage.objects.filter(pk__in=[page.pk for page in objs])

    def get_form(self, request, obj=None, change=False, **kwargs):
        form = super().get_form(request, obj, change=change, **kwargs)
        form.user = request.user
        return form


@admin.register(WikiPageGameValues)
class WikiPageGameValuesAdmin(ModelAdmin):
    list_display = (
        "wiki_page",
        "actions",
        "minimum_roll",
        "health",
        "walking_range",
        "stress_test_succeeded_stress",
        "stress_test_failed_stress",
    )
    list_editable = (
        "actions",
        "minimum_roll",
        "health",
        "walking_range",
        "stress_test_succeeded_stress",
        "stress_test_failed_stress",
    )
    list_filter = "wiki_page__world", "type"
    search_fields = ("wiki_page__name_de", "wiki_page__name_en")
    filter_horizontal = ("resistances", "weaknesses")
    fieldsets = [
        (
            None,
            {
                "fields": (
                    "wiki_page",
                    "type",
                    ("health", "arcana", "protection", "perception"),
                    ("actions", "quickness", "walking_range", "minimum_roll"),
                    ("stress_test_succeeded_stress", "stress_test_failed_stress"),
                    ("resistances", "weaknesses"),
                )
            },
        ),
    ]


@admin.register(WikiPageGameAction)
class WikiPageGameActionAdmin(ModelAdmin):
    list_display = (
        "wiki_page",
        "name_de",
        "name_en",
        "skill",
        "entity_work_type",
    )
    list_filter = (
        "wiki_page__world",
        "entity_work_type",
    )
    search_fields = ("name_de", "name_en", "wiki_page__name_de", "wiki_page__name_en")
    fieldsets = [
        (
            None,
            {
                "fields": (
                    "wiki_page",
                    ("name_de", "name_en"),
                    "skill",
                    ("effect_de", "effect_en"),
                    "entity_work_type",
                )
            },
        )
    ]


@admin.register(Language)
class LanguageAdmin(ModelAdmin):
    list_display = (
        "name_en",
        "group",
        "extension_string",
        "country_name_en",
        "amount_of_people_speaking",
    )
    search_fields = "name_de", "name_en"
    list_editable = ("group",)
    list_filter = ("extensions",)
    filter_horizontal = ("extensions",)
    fieldsets = [
        (
            None,
            {
                "fields": (
                    ("name_de", "name_en"),
                    ("country_name_de", "country_name_en"),
                    ("group", "amount_of_people_speaking"),
                    "extensions",
                )
            },
        ),
        (
            _("Homebrew"),
            {
                "fields": (
                    ("is_homebrew", "keep_as_homebrew"),
                    ("homebrew_campaign", "homebrew_character"),
                ),
                "classes": ("collapse",),
            },
        ),
    ]

    def extension_string(self, obj):
        return ", ".join(e.name for e in obj.extensions.all())


admin.site.register(WikiPageFoeType, ModelAdmin)
admin.site.register(WikiPageFoeResistanceOrWeakness, ModelAdmin)
admin.site.register(LanguageGroup, ModelAdmin)
