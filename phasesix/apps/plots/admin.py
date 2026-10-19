from django.contrib import admin, messages
from django.utils.translation import gettext_lazy as _
from unfold.admin import ModelAdmin, StackedInline, TabularInline

from apps.plots.models import (
    Handout,
    Location,
    Plot,
    PlotElement,
    PlotElementFoe,
    PlotElementHandout,
    PlotElementLocation,
    PlotElementNpc,
)


@admin.register(Location)
class LocationAdmin(ModelAdmin):
    list_display = ("name", "description")
    search_fields = ("name", "description")
    fieldsets = [
        (
            None,
            {
                "fields": (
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
    list_display = ("name", "description")
    search_fields = ("name", "description")
    fieldsets = [
        (
            None,
            {
                "fields": (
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


@admin.register(Plot)
class PlotAdmin(ModelAdmin):
    list_display = ["name", "kind", "world_extension", "cloned_from", "campaign"]
    list_editable = ("world_extension",)
    list_filter = (PlotKindListFilter, "language", "world_extension", "epoch_extension")
    actions = ("publish_masters", "make_private", "make_masters")
    search_fields = ("name", "player_abstract", "gm_description")
    inlines = [PlotElementInline]
    filter_horizontal = ("extensions",)
    fieldsets = [
        (
            None,
            {
                "fields": (
                    "name",
                    ("language"),
                    ("epoch_extension", "world_extension"),
                    "extensions",
                    ("campaign", "created_by", "cloned_from"),
                )
            },
        ),
        (_("Content"), {"fields": ("player_abstract", "gm_description")}),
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
            return _("Copy")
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
        plots = queryset.filter(campaign__isnull=False)
        for plot in plots:
            plot.make_master(request.user)
        self.message_user(
            request,
            _("%(count)d masters created and published.") % {"count": len(plots)},
            messages.SUCCESS,
        )


class PlotElementNpcInline(TabularInline):
    model = PlotElementNpc
    autocomplete_fields = ("character",)
    extra = 0


class PlotElementFoeInline(TabularInline):
    model = PlotElementFoe
    autocomplete_fields = ("foe",)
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
