import reversion
from django.core.management.base import BaseCommand, CommandError

from apps.worlds import text_backup


class Command(BaseCommand):
    help = (
        "Create the original of the person a wiki page is about, as a copy of an "
        "existing character. The original gets the page's name and has no text and "
        "image of its own, so it shows those of the page. Notes and contacts are not "
        "copied, as they belong to somebody's game. The existing character stays as "
        "it is. 'saved_texts restore' deletes the original again."
    )

    def add_arguments(self, parser):
        parser.add_argument("character", help="The slug of the character to copy.")
        parser.add_argument("page", help="The slug of the wiki page.")
        parser.add_argument("file", help="The new file for the page's old state.")
        parser.add_argument(
            "--dry-run", action="store_true", help="Only say what would happen."
        )

    def handle(self, *args, character, page, file, dry_run, **options):
        try:
            source = text_backup.find(f"character:{character}")
            page = text_backup.find(f"page:{page}")
        except ValueError as error:
            raise CommandError(str(error)) from error
        if page.character_id is not None:
            raise CommandError(f"The page has an original already: {page.character}.")
        if dry_run:
            self.stdout.write(
                f"Would copy {source} ({source.pk}) as the original of {page} "
                f"({page.pk}) in {page.world}."
            )
            return
        try:
            with text_backup.saved(file, page), reversion.create_revision():
                original = self.create(source, page)
                reversion.set_comment(f"Original copied from {source}.")
        except (OSError, ValueError) as error:
            raise CommandError(str(error)) from error
        self.stdout.write(
            f"Created {original.get_absolute_url()} ({original.pk}). The page's old "
            f"state is in {file}."
        )

    def create(self, source, page):
        # Only this instance: the copy starts without them, and no file is copied.
        source.name = page.name
        source.description = None
        source.image = None
        source.wiki_page = None
        original = source.clone(is_pregen=False)
        original.characternote_set.all().delete()
        original.contact_set.all().delete()
        original.created_by = None
        original.wiki_page = page
        original.is_favorite = False
        original.may_appear_on_start_page = False
        original.save()
        page.character = original
        page.is_person = True
        page.save(update_fields=["character", "is_person", "modified_at"])
        return original
