from django.core.management.base import BaseCommand, CommandError

from apps.worlds import approved_openings


class Command(BaseCommand):
    help = (
        "Make approved texts from a file the first paragraphs of the wiki pages of "
        "several foes or entities, and empty their own texts, so that they show the "
        "page's. One is left as it is, in all languages, if a text isn't the one the file "
        "knows any more, or if it wouldn't show exactly the new text. Those that share a "
        "page are changed together or not at all. Images stay. "
        "'saved_texts restore' takes back all of it or single objects."
    )

    def add_arguments(self, parser):
        parser.add_argument("texts", help="The file with the approved texts (JSON).")
        parser.add_argument("backup", help="The new file for the old state.")
        parser.add_argument(
            "--also-elsewhere",
            nargs="+",
            metavar="NAME",
            default=[],
            help=(
                "What to change although it also belongs to other worlds, a genre, an "
                "epoch or the core: the slug of a foe or entity:<id>. All others of "
                "that kind are left as they are."
            ),
        )
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Change nothing, only show the old and new texts.",
        )

    def handle(self, *args, texts, backup, also_elsewhere, dry_run, **options):
        try:
            entries = approved_openings.read(texts)
            also_elsewhere = {
                name if ":" in name else f"foe:{name}" for name in also_elsewhere
            }
            names = {approved_openings.name_of(*entry) for entry in entries}
            if unknown := sorted(also_elsewhere - names):
                raise ValueError(f"Not in the file: {', '.join(unknown)}.")
            changes = approved_openings.move(
                entries, backup, elsewhere=also_elsewhere, dry_run=dry_run
            )
        except (OSError, ValueError) as error:
            raise CommandError(str(error)) from error

        skipped = [change for change in changes if change.skipped]
        done = [change for change in changes if change.done]
        moved = [c for c in changes if not c.skipped and not c.done]
        for change in moved:
            self.stdout.write(f"\n{change.label}")
            for language, own, opening, new in change.texts:
                for name, text in (
                    (f"old, {change.kind}", own),
                    ("old, page", opening),
                    ("new", new),
                ):
                    name = name.ljust(len("old, entity"))
                    self.stdout.write(
                        f"  {language}, {name}: {text.strip() or '(empty)'}"
                    )
            if change.also_shown:
                self.stdout.write(f"  Also linked to the page: {change.also_shown}")
        for title, group in (
            ("Nothing to change:", done),
            ("Left as they are:", skipped),
        ):
            if group:
                self.stdout.write(f"\n{title}")
            for change in group:
                reason = f": {change.skipped}" if change.skipped else ""
                self.stdout.write(f"  {change.label}{reason}")
        self.stdout.write(
            f"\n{'Would change' if dry_run else 'Changed'} {len(moved)}, nothing to "
            f"change at {len(done)}, left {len(skipped)}, of {len(changes)}."
        )
        if moved and not dry_run:
            self.stdout.write(f"The old state is in {backup}.")
