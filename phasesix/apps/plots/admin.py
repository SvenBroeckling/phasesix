from django import forms
from django.contrib import admin, messages
from django.core.exceptions import ValidationError
from django.utils.translation import gettext_lazy as _
from django.utils.translation import pgettext_lazy
from unfold.admin import ModelAdmin, StackedInline, TabularInline

from apps.homebrew.canon import promote
from apps.plots.canon import canon_extensions, flatten, plot_homebrew, report_messages
from apps.plots.forms import drop_own_epoch
from apps.plots.models import (
    Handout,
    Location,
    Plot,
    PlotElement,
    PlotElementFoe,
    PlotElementHandout,
    PlotElementLocation,
    PlotElementNpc,
    PlotFoe,
)


@admin.register(Location)
class LocationAdmin(ModelAdmin):
    list_display = ("name", "plot")
    search_fields = ("name", "description")
    autocomplete_fields = ("plot",)
    fieldsets = [
        (
            None,
            {
                "fields": (
                    "plot",
                    "name",
                    "description",
                    "image",
                    ("image_focal_x", "image_focal_y"),
                )
            },
        )
    ]


@admin.register(Handout)
class HandoutAdmin(ModelAdmin):
    list_display = ("name", "plot")
    search_fields = ("name", "description")
    autocomplete_fields = ("plot",)
    fieldsets = [
        (
            None,
            {
                "fields": (
                    "plot",
                    "name",
                    "description",
                    "image",
                    ("image_focal_x", "image_focal_y"),
                )
            },
        )
    ]


class PlotKindListFilter(admin.SimpleListFilter):
    title = _("kind")
    parameter_name = "kind"

    def lookups(self, request, model_admin):
        return [
            ("published", _("Published template")),
            ("private", _("Private master")),
            ("campaign", _("Campaign plot")),
        ]

    def queryset(self, request, queryset):
        if self.value() == "published":
            return queryset.templates().filter(is_homebrew=False)
        if self.value() == "private":
            return queryset.templates().filter(is_homebrew=True)
        if self.value() == "campaign":
            return queryset.filter(campaign__isnull=False)
        return queryset


class PlotElementInline(StackedInline):
    model = PlotElement


class PlotFoeInline(TabularInline):
    """The plot's foe pool, linked by an element or not."""

    model = PlotFoe
    autocomplete_fields = ("foe",)
    extra = 0


class PlotAdminForm(forms.ModelForm):
    """Leaves the plot's own epoch out of its further epochs, as the site's
    plot forms and the MCP do (``forms.drop_own_epoch``)."""

    def clean(self):
        cleaned_data = super().clean()
        drop_own_epoch(cleaned_data)
        return cleaned_data


@admin.register(Plot)
class PlotAdmin(ModelAdmin):
    form = PlotAdminForm
    list_display = ["name", "kind", "world_extension", "cloned_from", "campaign"]
    list_editable = ("world_extension",)
    list_filter = (
        PlotKindListFilter,
        "language",
        "complexity",
        "world_extension",
        "epoch_extension",
    )
    actions = ("publish_masters", "make_private", "make_masters", "make_homebrew_canon")
    search_fields = ("name", "player_abstract", "gm_description")
    inlines = [PlotFoeInline, PlotElementInline]
    filter_horizontal = ("extensions", "epoch_extensions")
    fieldsets = [
        (
            None,
            {
                "fields": (
                    "name",
                    ("language"),
                    ("epoch_extension", "world_extension"),
                    "extensions",
                    "epoch_extensions",
                    ("campaign", "created_by", "cloned_from"),
                )
            },
        ),
        (_("Content"), {"fields": ("player_abstract", "gm_description")}),
        (_("Scope"), {"fields": ("complexity", ("sessions_min", "sessions_max"))}),
        (
            _("Image"),
            {
                "fields": (
                    "image",
                    ("image_copyright", "image_copyright_url"),
                    ("image_focal_x", "image_focal_y"),
                    "backdrop_image",
                    ("backdrop_image_focal_x", "backdrop_image_focal_y"),
                ),
                "classes": ("collapse",),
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

    @admin.display(description=_("kind"))
    def kind(self, obj):
        if obj.campaign_id:
            return _("Campaign plot")
        if obj.cloned_from_id:
            return pgettext_lazy("a copy", "Copy")
        if obj.is_homebrew:
            return _("Private master")
        return _("Published template")

    @admin.action(description=_("Publish master"), permissions=["change"])
    def publish_masters(self, request, queryset):
        count = queryset.templates().update(is_homebrew=False)
        self.message_user(
            request,
            _("%(count)d templates published.") % {"count": count},
            messages.SUCCESS,
        )

    @admin.action(description=_("Make private"), permissions=["change"])
    def make_private(self, request, queryset):
        count = queryset.templates().update(is_homebrew=True)
        self.message_user(
            request,
            _("%(count)d templates made private.") % {"count": count},
            messages.SUCCESS,
        )

    @admin.action(
        description=_("Make master from this campaign plot"), permissions=["add"]
    )
    def make_masters(self, request, queryset):
        """Master each campaign plot; its homebrew becomes the master's plot lore."""
        plots = queryset.filter(campaign__isnull=False)
        masters = [plot.make_master(request.user) for plot in plots]
        self.message_user(
            request,
            _("%(count)d masters created and published.") % {"count": len(plots)},
            messages.SUCCESS,
        )
        lore = sum(len(master.lore_copies) for master in masters)
        for level, text in report_messages(
            [master.canon for master in masters], lore=lore
        ):
            self.message_user(request, text, level)

    @admin.action(description=_("Make homebrew canon"), permissions=["change"])
    def make_homebrew_canon(self, request, queryset):
        """Make the homebrew of masters canon, as mastering does now.

        For masters made before mastering did; the campaigns playing them
        link the same objects, which are promoted in place.
        """
        reports, result = [], []
        for master in queryset.templates():
            try:
                report = promote(
                    flatten(plot_homebrew(master)),
                    extensions=canon_extensions(master),
                    user=request.user,
                )
            except ValidationError as error:
                text = f"{master}: {' '.join(error.messages)}"
                result.append((messages.ERROR, text))
            else:
                reports.append(report)
        result += report_messages(reports)
        if not result:
            result = [(messages.INFO, _("The selected masters use no homebrew."))]
        for level, text in result:
            self.message_user(request, text, level)


class PlotElementNpcInline(TabularInline):
    model = PlotElementNpc
    autocomplete_fields = ("character",)
    extra = 0


class PlotElementFoeInline(TabularInline):
    model = PlotElementFoe
    autocomplete_fields = ("foe",)
    fields = ("foe", "count", "is_visible")
    extra = 0


class PlotElementHandoutInline(TabularInline):
    model = PlotElementHandout
    autocomplete_fields = ("handout",)
    extra = 0


class PlotElementLocationInline(TabularInline):
    model = PlotElementLocation
    autocomplete_fields = ("location",)
    extra = 0


@admin.register(PlotElement)
class PlotElementAdmin(ModelAdmin):
    list_display = ["name", "plot", "parent", "is_visible"]
    list_editable = ("parent",)
    list_filter = ("plot", "is_visible")
    search_fields = ("name", "gm_notes", "player_summary")
    inlines = [
        PlotElementNpcInline,
        PlotElementFoeInline,
        PlotElementHandoutInline,
        PlotElementLocationInline,
    ]
    fieldsets = [
        (
            None,
            {
                "fields": (
                    ("plot", "parent", "ordering"),
                    "name",
                    "gm_notes",
                    "player_summary",
                    "is_visible",
                )
            },
        )
    ]
