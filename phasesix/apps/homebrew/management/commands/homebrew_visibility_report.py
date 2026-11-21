from django.apps import apps
from django.core.management import BaseCommand
from django.db import connection

from apps.homebrew.models import HomebrewModel
from apps.homebrew.visibility import adopted_copies, has_player_visibility


def _has_flag_column(model):
    with connection.cursor() as cursor:
        columns = connection.introspection.get_table_description(
            cursor, model._meta.db_table
        )
    return any(column.name == "visible_to_players" for column in columns)


def visibility_counts():
    """Per homebrew model: ``(label, adopted, to_hide, hidden)``.

    ``adopted`` counts the adopted lore copies in campaigns
    (``adopted_copies``), ``to_hide`` those of them still visible, which the
    data migration ``homebrew.0002_hide_adopted_copies`` hides, ``hidden``
    the campaign homebrew hidden now. Before the flag's migrations ran,
    every adopted copy is to hide and ``hidden`` is None.
    """
    rows = []
    for model in apps.get_models():
        if not issubclass(model, HomebrewModel) or not has_player_visibility(model):
            continue
        adopted = adopted_copies(model)
        if _has_flag_column(model):
            to_hide = adopted.filter(visible_to_players=True).count()
            hidden = model._base_manager.filter(
                is_homebrew=True,
                homebrew_campaign__isnull=False,
                visible_to_players=False,
            ).count()
        else:
            to_hide, hidden = adopted.count(), None
        rows.append((model._meta.label, adopted.count(), to_hide, hidden))
    return sorted(rows)


class Command(BaseCommand):
    help = (
        "Count per homebrew model the adopted plot lore copies in campaigns, how "
        "many of them the data migration homebrew.0002_hide_adopted_copies would "
        "hide from players, and how much campaign homebrew is hidden now."
    )

    def handle(self, *args, **options):
        self.stdout.write(f"{'model':<40} {'adopted':>8} {'to hide':>8} {'hidden':>8}")
        totals = [0, 0, 0]
        for label, adopted, to_hide, hidden in visibility_counts():
            self.stdout.write(
                f"{label:<40} {adopted:>8} {to_hide:>8} "
                f"{'-' if hidden is None else hidden:>8}"
            )
            totals[0] += adopted
            totals[1] += to_hide
            totals[2] += hidden or 0
        self.stdout.write(f"{'total':<40} {totals[0]:>8} {totals[1]:>8} {totals[2]:>8}")
