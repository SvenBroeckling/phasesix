from django.apps import AppConfig


class TableLinksConfig(AppConfig):
    name = "apps.table_links"
    verbose_name = "Table links"

    def ready(self):
        from apps.table_links import signals  # noqa: F401
