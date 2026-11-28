from django.apps import AppConfig


class CharactersConfig(AppConfig):
    name = "apps.characters"

    def ready(self):
        from apps.characters import signals

        signals.connect()
