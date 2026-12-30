from collections import Counter

from cachalot.api import cachalot_disabled
from django.core.management.base import BaseCommand, CommandError

from apps.worlds import approved_openings


class Command(BaseCommand):
    help = (
        "Compare the texts of all entities that have a wiki page with the page's "
        "first paragraph, per language: same, contained (more than 80 percent of the "
        "words are there, in this order), different, or empty. The file is for "
        "move_texts_to_wiki. Where the texts are the same it is filled in already and "
        "only empties the entity's own text, elsewhere 'new' is null until somebody "
        "writes an approved text there. Changes nothing."
    )

    def add_arguments(self, parser):
        parser.add_argument("file", nargs="?", help="The new file to write (JSON).")

    @cachalot_disabled()
    def handle(self, *args, file, **options):
        compared = approved_openings.compare("entity")
        languages = approved_openings.LANGUAGES
        rows = [("id", "entity", "page", *languages, "notes")]
        for row in compared:
            statuses = [
                status if share is None else f"{status} {share} %"
                for status, share in row.statuses.values()
            ]
            page = f"{row.obj.wiki_page.world.slug}/{row.obj.wiki_page.slug}"
            notes = ". ".join(row.notes)
            rows.append((str(row.obj.pk), str(row.obj), page, *statuses, notes))
        widths = [max(map(len, column)) for column in zip(*rows, strict=True)]
        widths[-1] = 0
        for cells in rows:
            line = "  ".join(map(str.ljust, cells, widths))
            self.stdout.write(line.rstrip())
        self.stdout.write("")
        for language in languages:
            counts = Counter(row.statuses[language][0] for row in compared)
            found = [
                f"{counts[status]} {status}"
                for status in ("same", "contained", "different", "empty")
            ]
            self.stdout.write(f"{language}: {', '.join(found)}, of {len(compared)}.")
        if file:
            try:
                count = approved_openings.write(file, "entity", compared)
            except OSError as error:
                raise CommandError(str(error)) from error
            self.stdout.write(f"{count} entities are in {file}.")
