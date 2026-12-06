from django.apps import AppConfig
from django.utils.translation import gettext_lazy as _


class TablePhaseSixConfig(AppConfig):
    """PhaseSix's host for the Taflor table (Taflor SPEC §12.2): ``host.PhaseSixHost``."""

    name = "apps.table_phasesix"
    label = "table_phasesix"
    verbose_name = _("Virtual table")

    def ready(self):
        from apps.table_phasesix import docs
        from apps.table_phasesix.signals import (  # noqa: F401
            links,
            plot_items,
            scope,
            tokens,
        )

        docs.install()
