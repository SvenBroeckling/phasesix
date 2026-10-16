from django.apps import AppConfig


class TableConfig(AppConfig):
    name = "apps.table"

    def ready(self):
        from apps.table import signals  # noqa: F401
