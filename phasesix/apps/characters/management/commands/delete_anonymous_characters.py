from datetime import timedelta

from django.core.management import BaseCommand, CommandError
from django.utils import timezone

from apps.characters.models import Character
from apps.table_phasesix import bridge

#: Candidates per token lookup: each one is a jsonb literal in an ``IN`` list.
CHUNK_SIZE = 500


def anonymous_characters(older_than_hours):
    """Characters a visitor created without an account, ``older_than_hours`` ago.

    Only those that nothing else holds on to: not in a campaign, no plot NPC
    (whoever created it), not on the start page, not the original of a wiki page
    or embedded in one and not a token on a table. A deleted account takes its characters with it
    (``created_by`` cascades), so an ownerless character is otherwise a visitor's.
    """
    cutoff = timezone.now() - timedelta(hours=older_than_hours)
    candidates = Character.objects.filter(
        created_by__isnull=True,
        campaign__isnull=True,
        plot__isnull=True,
        plotelementnpc__isnull=True,
        may_appear_on_start_page=False,
        worldleadimage__isnull=True,
        wikipageembedding__isnull=True,
        wiki_page__isnull=True,
        created_at__lt=cutoff,
    ).distinct()
    ids = list(candidates.values_list("pk", flat=True))
    on_tables = set()
    for start in range(0, len(ids), CHUNK_SIZE):
        on_tables |= bridge.sourced_pks(
            "character", ids=ids[start : start + CHUNK_SIZE]
        )
    return candidates.exclude(pk__in=on_tables)


class Command(BaseCommand):
    help = (
        "Delete the characters anonymous visitors created, once they are older "
        "than --older-than hours (default 24). Runs daily (Celery beat)."
    )

    def add_arguments(self, parser):
        parser.add_argument("--older-than", type=int, default=24, metavar="HOURS")
        parser.add_argument(
            "--dry-run", action="store_true", help="Only count what would go."
        )

    def handle(self, *args, **options):
        if options["older_than"] < 1:
            raise CommandError("--older-than must be at least 1 hour.")
        characters = anonymous_characters(options["older_than"])
        ids = list(characters.values_list("pk", flat=True))
        if not options["dry_run"]:
            Character.objects.filter(pk__in=ids).delete()
        verb = "Would delete" if options["dry_run"] else "Deleted"
        self.stdout.write(f"{verb} {len(ids)} anonymous characters.")
