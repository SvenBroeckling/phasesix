from django.contrib import admin
from django.contrib.auth.admin import GroupAdmin as BaseGroupAdmin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin
from django.contrib.auth.models import Group, User
from django.utils.translation import gettext_lazy as _
from unfold.admin import ModelAdmin, StackedInline
from unfold.forms import AdminPasswordChangeForm, UserChangeForm, UserCreationForm

from apps.portal.models import Profile


class ProfileInline(StackedInline):
    model = Profile


class UserAdmin(BaseUserAdmin, ModelAdmin):
    form = UserChangeForm
    add_form = UserCreationForm
    change_password_form = AdminPasswordChangeForm
    inlines = [ProfileInline]


class GroupAdmin(BaseGroupAdmin, ModelAdmin):
    fieldsets = [(None, {"fields": ("name", "permissions")})]


admin.site.unregister(User)
admin.site.unregister(Group)
admin.site.register(User, UserAdmin)
admin.site.register(Group, GroupAdmin)


@admin.register(Profile)
class ProfileAdmin(ModelAdmin):
    list_display = ("user", "may_use_ai", "hide_credits", "created_at", "updated_at")
    list_filter = ("may_use_ai", "hide_credits")
    fieldsets = [
        (
            None,
            {
                "fields": (
                    "user",
                    "slug",
                    "bio",
                    "api_key",
                    ("may_use_ai", "hide_credits"),
                )
            },
        ),
        (
            _("Preferences"),
            {
                "fields": (
                    ("settings_protection_display", "settings_reduce_images"),
                    (
                        "settings_show_image_focus_button",
                        "settings_language_preference",
                    ),
                )
            },
        ),
        (
            _("Profile image"),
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
        (
            _("Last wiki image"),
            {
                "fields": (
                    ("last_wiki_image_copyright", "last_wiki_image_copyright_url"),
                ),
                "classes": ("collapse",),
            },
        ),
    ]
