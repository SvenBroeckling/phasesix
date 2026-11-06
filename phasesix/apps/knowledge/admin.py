from django.contrib import admin
from unfold.admin import ModelAdmin

from apps.knowledge.models import AccessToken


@admin.register(AccessToken)
class AccessTokenAdmin(ModelAdmin):
    """Tokens are issued on the profile page; staff can only look and revoke."""

    search_fields = ("user__username", "name", "prefix")
    list_display = ("user", "name", "prefix", "created_at", "last_used_at")
    list_select_related = ("user",)
    readonly_fields = (
        "user",
        "name",
        "prefix",
        "digest",
        "created_at",
        "last_used_at",
    )

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False
