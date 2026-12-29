from django.apps import AppConfig


class WorldConfig(AppConfig):
    name = "apps.worlds"

    def ready(self):
        from apps.worlds import signals  # noqa: F401
