from django.apps import apps
from django.core.management import BaseCommand
from django.db import connection

from apps.homebrew.models import HomebrewModel
from apps.homebrew.visibility import adopted_copies, has_player_visibility

#: Column titles, in the order of ``visibility_counts``' numbers.
COLUMNS = ("copies", "to hide", "copies off", "all off")


def _has_flag_column(model):
    with connection.cursor() as cursor:
        columns = connection.introspection.get_table_description(
            cursor, model._meta.db_table
        )
    return any(column.name == "visible_to_players" for column in columns)


def visibility_counts():
    """Per homebrew model: ``(label, copies, to_hide, copies_off, all_off)``.

    - ``copies``: the adopted lore copies in campaigns (``adopted_copies``),
    - ``to_hide``: those of them with the flag on, which the data migration
      ``homebrew.0002_hide_adopted_copies`` switches off,
    - ``copies_off``: those of them with the flag off,
    - ``all_off``: every campaign homebrew row with the flag off, copies,
      hand-made and player-brewed rows alike (players still see the latter,
      and any a scene shows or a player character holds).

    Before the flag's migrations ran, every copy is to hide and the two
    "off" counts are None.
    """
    rows = []
    for model in apps.get_models():
        if not issubclass(model, HomebrewModel) or not has_player_visibility(model):
            continue
        copies = adopted_copies(model)
        if _has_flag_column(model):
            to_hide = copies.filter(visible_to_players=True).count()
            copies_off = copies.filter(visible_to_players=False).count()
            all_off = model._base_manager.filter(
                is_homebrew=True,
                homebrew_campaign__isnull=False,
                visible_to_players=False,
            ).count()
        else:
            to_hide, copies_off, all_off = copies.count(), None, None
        rows.append((model._meta.label, copies.count(), to_hide, copies_off, all_off))
    return sorted(rows)


class Command(BaseCommand):
    help = (
        "Count per homebrew model the adopted plot lore copies in campaigns "
        "(copies), how many of them the data migration "
        "homebrew.0002_hide_adopted_copies switches off (to hide), how many are "
        "off now (copies off), and every campaign homebrew row with the flag off, "
        "player-brewed ones included (all off). '-': the flag is not migrated yet."
    )

    def handle(self, *args, **options):
        self.stdout.write(
            f"{'model':<40}" + "".join(f"{title:>12}" for title in COLUMNS)
        )
        totals = [0] * len(COLUMNS)
        for label, *numbers in visibility_counts():
            self.stdout.write(
                f"{label:<40}"
                + "".join(f"{'-' if n is None else n:>12}" for n in numbers)
            )
            totals = [
                total + (n or 0) for total, n in zip(totals, numbers, strict=True)
            ]
        self.stdout.write(f"{'total':<40}" + "".join(f"{n:>12}" for n in totals))
