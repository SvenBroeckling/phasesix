import reversion
from cachalot.api import cachalot_disabled
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.characters.originals import EXTRAS, copy_as_original, readable_facts
from apps.pantheon.models import Entity
from apps.worlds import text_backup


class Command(BaseCommand):
    help = (
        "Create the original of the person a wiki page is about, as a fresh copy of "
        "an existing character. EVERYONE who can read the page can read the "
        "original's sheet, also if the character belongs to a closed plot; "
        "--dry-run lists all of it. The original gets the page's name and shows the "
        "page's text and image. What play has changed and what belongs to somebody's "
        "game is left out: damage, notes, contacts, status effects, quirks, "
        "reputation and money. Homebrew and companions stop the command. The "
        "existing character stays as it is. 'saved_texts restore' deletes the "
        "original again."
    )

    def add_arguments(self, parser):
        parser.add_argument("character", help="The slug of the character to copy.")
        parser.add_argument("page", help="The slug of the wiki page.")
        parser.add_argument("file", help="The new file for the page's old state.")
        parser.add_argument(
            "--with",
            dest="extras",
            nargs="+",
            choices=EXTRAS,
            default=[],
            help="What the original takes along, and so publishes, besides.",
        )
        parser.add_argument(
            "--entity",
            type=int,
            metavar="ID",
            help="The entity the original follows, instead of the character's own.",
        )
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Change nothing, only list what everyone could read afterwards.",
        )

    # Everything read here gets saved, checked or published: never from the cache,
    # which can lag behind a commit (text_backup.lock).
    @cachalot_disabled()
    def handle(self, *args, character, page, file, extras, entity, dry_run, **options):
        try:
            source = text_backup.find(f"character:{character}")
            page = text_backup.find(f"page:{page}")
            if entity is not None:
                entity = self.find_entity(entity)
            if dry_run:
                facts = self.try_out(source, page, extras, entity)
            else:
                with text_backup.saved(file, page), reversion.create_revision():
                    original = copy_as_original(source, page, extras, entity)
                    reversion.set_comment(f"Original copied from {source}.")
                facts = readable_facts(original)
        except ValidationError as error:
            raise CommandError(" ".join(error.messages)) from error
        except (OSError, ValueError) as error:
            raise CommandError(str(error)) from error

        if entity is not None:
            # Doesn't name the other one: this output may be shown around.
            compared = (
                "the same as" if entity.pk == source.entity_id else "not the one of"
            )
            self.stdout.write(
                f"The original follows {entity} ({entity.pk}), {compared} the "
                "copied character."
            )
        verb = "Would copy" if dry_run else "Copied"
        self.stdout.write(
            f"{verb} {source} ({source.pk}) as the original of {page} ({page.pk}) in "
            f"{page.world}. Everyone who can read the page can read:"
        )
        for label, text in facts:
            self.stdout.write(f"  {label}: {text}")
        if not dry_run:
            self.stdout.write(
                f"Created {original.get_absolute_url()} ({original.pk}). The page's "
                f"old state is in {file}."
            )

    def find_entity(self, pk):
        entity = Entity.objects.filter(pk=pk).first()
        if entity is None:
            raise ValueError(f"There is no entity {pk}.")
        return entity

    def try_out(self, source, page, extras, entity):
        """Create the original, look at it and take everything back."""
        with transaction.atomic():
            original = copy_as_original(source, page, extras, entity)
            facts = readable_facts(original)
            # The database forgets the copied files, the disk doesn't.
            for file in (
                original.backdrop_image,
                *(foe.image for foe in original.characterfoe_set.all()),
            ):
                if file:
                    file.storage.delete(file.name)
            transaction.set_rollback(True)
        return facts
