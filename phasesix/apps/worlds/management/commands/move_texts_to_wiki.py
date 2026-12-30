from django.core.management.base import BaseCommand, CommandError

from apps.worlds import approved_openings


class Command(BaseCommand):
    help = (
        "Make approved texts from a file the first paragraphs of the wiki pages of "
        "several foes, and empty the texts at the foes, which then show the page's. "
        "A foe is left as it is, in all languages, if a text isn't the one the file "
        "knows any more, or if it wouldn't show exactly the new text. Images stay. "
        "'saved_texts restore' takes back all of it or single objects."
    )

    def add_arguments(self, parser):
        parser.add_argument("texts", help="The file with the approved texts (JSON).")
        parser.add_argument("backup", help="The new file for the old state.")
        parser.add_argument(
            "--also-elsewhere",
            nargs="+",
            metavar="SLUG",
            default=[],
            help=(
                "Foes to change although they also belong to other worlds, a genre, "
                "an epoch or the core. All others of that kind are left as they are."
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
            slugs = {entry[kind] for kind, entry in entries}
            if unknown := sorted(set(also_elsewhere) - slugs):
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
                    ("old, foe ", own),
                    ("old, page", opening),
                    ("new      ", new),
                ):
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
