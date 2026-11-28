from django.core.management.base import BaseCommand, CommandError

from apps.rules.foe_merge import MergeError, merge_foe


class Command(BaseCommand):
    help = (
        "Merge a foe into another: point every reference (scenes, plot pools, "
        "characters' foes, table tokens, copies) at the new foe and delete the "
        "old one, in one transaction (apps.rules.foe_merge)."
    )

    def add_arguments(self, parser):
        parser.add_argument("old", help="The slug of the foe to merge and delete.")
        parser.add_argument("new", help="The slug of the foe that stays.")
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="List what would change, then roll everything back.",
        )

    def handle(self, *args, old, new, dry_run, **options):
        try:
            result = merge_foe(old, new, dry_run=dry_run)
        except MergeError as error:
            raise CommandError(f"{old} -> {new}: {error}") from error
        for line in result.lines():
            self.stdout.write(line)
