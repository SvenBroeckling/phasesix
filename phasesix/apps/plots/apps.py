from django.apps import AppConfig


class PlotsConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.plots"

    def ready(self):
        from apps.plots import signals  # noqa: F401
