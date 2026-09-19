from django.apps import AppConfig


class BaseConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.portal"

    def ready(self):
        from apps.portal import signals  # noqa: F401
