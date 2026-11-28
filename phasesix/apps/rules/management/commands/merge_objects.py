from django.core.management.base import BaseCommand, CommandError

from phasesix.merge import MergeError, merge_objects, model_for, options_for, resolve


class Command(BaseCommand):
    help = (
        "Merge an object into another of the same model: point every reference "
        "(foreign keys, many-to-many links, copies, text links) at the new object "
        "and delete the old one, in one transaction (phasesix.merge). Models with "
        "own rules (rules.Foe, armory.Item) apply them."
    )

    def add_arguments(self, parser):
        parser.add_argument("model", help="The model, as app.Model (armory.Item).")
        parser.add_argument(
            "old", help="The object to merge and delete: its id (a foe: its slug)."
        )
        parser.add_argument(
            "new", help="The object that stays: its id (a foe: its slug)."
        )
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="List what would change, then roll everything back.",
        )

    def handle(self, *args, model, old, new, dry_run, **options):
        try:
            model_class = model_for(model)
            rules = options_for(model_class)
            lookup = rules.pop("lookup", "pk")
            result = merge_objects(
                resolve(model_class, old, field=lookup),
                resolve(model_class, new, field=lookup),
                dry_run=dry_run,
                **rules,
            )
        except MergeError as error:
            raise CommandError(f"{model} {old} -> {new}: {error}") from error
        for line in result.lines():
            self.stdout.write(line)
