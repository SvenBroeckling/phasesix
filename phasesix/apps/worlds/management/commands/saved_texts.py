from cachalot.api import cachalot_disabled
from django.core.management.base import BaseCommand, CommandError

from apps.worlds import text_backup
from apps.worlds.shown import shown_texts


class Command(BaseCommand):
    help = (
        "Save the texts, image names and wiki links of single objects to a file, or "
        "restore them from it. The files that move_texts_to_wiki and "
        "create_person_original write are restored the same way."
    )

    def add_arguments(self, parser):
        actions = parser.add_subparsers(dest="action", required=True)
        save = actions.add_parser("save", help="Write a new file.")
        save.add_argument("file")
        save.add_argument(
            "objects",
            nargs="+",
            help="foe:<slug>, character:<slug>, page:<slug> or entity:<id>.",
        )
        restore = actions.add_parser(
            "restore",
            help=(
                "Put the saved values back. A wiki page that had no original loses "
                "its new one, which is deleted."
            ),
        )
        restore.add_argument("file")
        restore.add_argument(
            "objects",
            nargs="*",
            help="Only these objects of the file, named as for 'save'. A foe and its "
            "page are two objects, and the other one stays as it is.",
        )
        restore.add_argument(
            "--dry-run", action="store_true", help="Only say what would change."
        )
        restore.add_argument(
            "--overwrite",
            action="store_true",
            help=(
                "Also replace what somebody has changed since the command that wrote "
                "the file. Needed for a file of 'save', which knows no later state."
            ),
        )

    # Everything read here gets saved, checked or published: never from the cache,
    # which can lag behind a commit (text_backup.lock).
    @cachalot_disabled()
    def handle(self, *args, action, file, **options):
        try:
            if action == "save":
                objects = [text_backup.find(name) for name in options["objects"]]
                text_backup.write(file, [text_backup.record(obj) for obj in objects])
                self.stdout.write(f"Saved {len(objects)} objects to {file}.")
                return
            records = text_backup.read(file)
            others = []
            if options["objects"]:
                chosen = text_backup.only(records, options["objects"])
                others = text_backup.other_halves(records, chosen)
                records = chosen
        except (OSError, ValueError, KeyError) as error:
            raise CommandError(str(error)) from error
        changes, skipped = text_backup.restore(
            records, overwrite=options["overwrite"], dry_run=options["dry_run"]
        )
        verb = "Would restore" if options["dry_run"] else "Restored"
        self.stdout.write(f"{verb} {len(changes)} values.")
        for line in changes:
            self.stdout.write(f"  {line}")
        if skipped:
            self.stdout.write(f"Left {len(skipped)} as they are:")
            for line in skipped:
                self.stdout.write(f"  {line}")
        for other in others:
            kind = text_backup.kind_of(other)
            self.stdout.write(
                f"\n{kind} {other.pk} ({other}) is in the file too and "
                f"{'would stay' if options['dry_run'] else 'stays'} as it is. "
                "It shows now:"
            )
            for language, text in shown_texts(other).items():
                self.stdout.write(f"  {language}: {text or '(empty)'}")
