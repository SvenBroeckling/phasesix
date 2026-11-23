from django.apps import AppConfig
from django.utils.translation import gettext_lazy as _


class BaseConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.portal"

    def ready(self):
        from django.db.models import fields

        from apps.portal import signals  # noqa: F401

        # Django 6's empty choice of every select. Django's own German catalog lacks it, so it
        # is set here with the same msgid: makemessages then keeps it in the project's .po.
        fields.BLANK_CHOICE_LABEL = _("- Select an option -")
