import os
from collections import Counter

import reversion
from cachalot.api import cachalot_disabled
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.characters.original_values import read_values
from apps.characters.originals import (
    EXTRAS,
    KEEP_ENTITY,
    copied_files,
    copy_as_original,
    outside_extensions,
    readable_facts,
)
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
            metavar="ID",
            help="The entity the original follows instead of the character's own, or "
            "'none'.",
        )
        parser.add_argument(
            "--values",
            metavar="FILE",
            help="A JSON file with the approved values that differ from the "
            "character's (see apps.characters.original_values). If the finished "
            "original isn't exactly as the file expects, nothing is created. What "
            "differs from the character is marked with an asterisk.",
        )
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Change nothing, only list what everyone could read afterwards.",
        )

    # Everything read here gets saved, checked or published: never from the cache,
    # which can lag behind a commit (text_backup.lock).
    @cachalot_disabled()
    def handle(
        self, *args, character, page, file, extras, entity, values, dry_run, **options
    ):
        try:
            source = text_backup.find(f"character:{character}")
            page = text_backup.find(f"page:{page}")
            entity = KEEP_ENTITY if entity is None else self.find_entity(entity)
            if values is not None:
                values = read_values(values, page, source)
                if values.names_entity:
                    if entity is not KEEP_ENTITY:
                        raise ValueError(
                            "The file names the entity (deity), so leave out --entity."
                        )
                    entity = values.entity()
            if dry_run:
                facts, outside, unchecked = self.try_out(
                    source, page, extras, entity, values
                )
            else:
                if os.path.lexists(file):
                    raise ValueError(f"{file} exists already.")
                original = self.create(source, page, file, extras, entity, values)
                facts, outside, unchecked = self.describe(original, values)
        except ValidationError as error:
            raise CommandError("\n".join(error.messages)) from error
        except (OSError, ValueError) as error:
            raise CommandError(str(error)) from error

        if entity is None:
            self.stdout.write("The original follows no entity.")
        elif entity is not KEEP_ENTITY:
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
        known = {fact.key: fact.texts for fact in readable_facts(source)}
        for key, label, texts in facts:
            if values is not None:
                texts = self.mark_new(texts, known.get(key, ()))
            self.stdout.write(f"  {label}: {', '.join(texts)}")
        if values is not None:
            self.stdout.write("* differs from the copied character.")
        if outside:
            self.stdout.write(
                "From outside the original's extensions, but on the character "
                f"already: {', '.join(outside)}."
            )
        if unchecked:
            self.stdout.write(
                "The file says nothing about these, so nothing compared them: "
                f"{', '.join(unchecked)}."
            )
        if not dry_run:
            self.stdout.write(
                f"Created {original.get_absolute_url()} ({original.pk}). The page's "
                f"old state is in {file}."
            )

    def mark_new(self, texts, known):
        """Doesn't say what the character has instead: that may be secret."""
        known = Counter(known)
        marked = []
        for text in texts:
            marked.append(text if known[text] > 0 else f"*{text}")
            known[text] -= 1
        return marked

    def find_entity(self, pk):
        if pk == "none":
            return None
        if not pk.isdigit():
            raise ValueError(f"--entity {pk}: expected an id or 'none'.")
        entity = Entity.objects.filter(pk=pk).first()
        if entity is None:
            raise ValueError(f"There is no entity {pk}.")
        return entity

    def create(self, source, page, file, extras, entity, values):
        original = None
        try:
            with text_backup.saved(file, page), reversion.create_revision():
                original = copy_as_original(source, page, extras, entity, values)
                files = copied_files(original)
                reversion.set_comment(f"Original copied from {source}.")
        except Exception:
            # Without the original nothing refers to the copied files. An error after
            # the commit leaves it there.
            if (
                original is not None
                and not type(original).objects.filter(pk=original.pk).exists()
            ):
                for copied in files:
                    copied.storage.delete(copied.name)
            raise
        return original

    def describe(self, original, values):
        """What ``original`` shows, what of it is from outside its extensions, and
        what the file with ``values`` doesn't cover."""
        unchecked = [] if values is None else values.not_compared(original)
        return readable_facts(original), outside_extensions(original), unchecked

    def try_out(self, source, page, extras, entity, values):
        """Create the original, look at it and take everything back."""
        with transaction.atomic():
            original = copy_as_original(source, page, extras, entity, values)
            described = self.describe(original, values)
            # The database forgets the copied files, the disk doesn't.
            for file in copied_files(original):
                file.storage.delete(file.name)
            transaction.set_rollback(True)
        return described
