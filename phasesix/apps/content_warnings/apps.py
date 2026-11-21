from django.apps import AppConfig
from django.utils.translation import gettext_lazy as _


class ContentWarningsConfig(AppConfig):
    name = "apps.content_warnings"
    verbose_name = _("Content warnings")

    def ready(self):
        from apps.content_warnings import signals  # noqa: F401
