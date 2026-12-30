import reversion
from cachalot.api import cachalot_disabled
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import translation
from transmeta import get_real_fieldname

from apps.worlds import text_backup
from apps.worlds.shown import NO_VIEWER, as_markdown, replace_opening


class Command(BaseCommand):
    help = (
        "Make the text of a foe the first paragraph of its wiki page, in each "
        "language it has one, and empty it at the foe. The foe then shows the page's "
        "first paragraph, which has to be the same text as before; otherwise nothing "
        "changes. Its image stays. 'saved_texts restore' takes it back."
    )

    def add_arguments(self, parser):
        parser.add_argument("foe", help="The slug of the foe.")
        parser.add_argument("file", help="The new file for the old texts.")
        parser.add_argument(
            "--dry-run", action="store_true", help="Only show the old and new texts."
        )

    # Everything read here gets saved, checked or published: never from the cache,
    # which can lag behind a commit (text_backup.lock).
    @cachalot_disabled()
    def handle(self, *args, foe, file, dry_run, **options):
        try:
            foe = text_backup.find(f"foe:{foe}")
        except ValueError as error:
            raise CommandError(str(error)) from error
        page = foe.wiki_page
        if page is None:
            raise CommandError("The foe has no wiki page.")
        self.stdout.write(
            f"The text of the foe {foe} ({foe.pk}) for the page {page} ({page.pk}) in "
            f"{page.world}:\n"
        )
        try:
            if dry_run:
                with transaction.atomic():
                    text_backup.lock(foe, page)
                    self.move(foe, page)
                    transaction.set_rollback(True)
            else:
                with text_backup.saved(file, foe, page), reversion.create_revision():
                    self.move(foe, page)
                    reversion.set_comment(f"First paragraph from the foe {foe}.")
        except (OSError, ValueError) as error:
            raise CommandError(str(error)) from error
        self.stdout.write(
            "Nothing changed." if dry_run else f"Done. The old texts are in {file}."
        )

    def move(self, foe, page):
        """Both are locked."""
        if foe.wiki_page_id != page.pk:
            raise ValueError("Somebody has just given the foe another wiki page.")
        shown = self.shown(foe)
        fields = {foe: [], page: []}
        for language, _name in settings.LANGUAGES:
            field = get_real_fieldname(foe.shown_text_field, language)
            text = (getattr(foe, field) or "").strip()
            if not text:
                continue
            page_field = get_real_fieldname("text", language)
            old = getattr(page, page_field)
            new = replace_opening(old, as_markdown(text))
            self.stdout.write(f"--- {page_field}, old\n{(old or '').strip()}\n")
            self.stdout.write(f"--- {page_field}, new\n{new.strip()}\n")
            setattr(page, page_field, new)
            setattr(foe, field, "")
            fields[page].append(page_field)
            fields[foe].append(field)
        if not fields[foe]:
            raise ValueError("The foe has no text of its own.")
        for obj, names in fields.items():
            obj.save(update_fields=[*names, "modified_at"])
        foe.refresh_from_db()
        for language, text in self.shown(foe).items():
            if text != shown[language]:
                raise ValueError(
                    f"The foe would show another text ({language}): {text!r} instead "
                    f"of {shown[language]!r}. Nothing changed."
                )

    def shown(self, foe):
        """What everybody sees at the foe, per language."""
        texts = {}
        for language, _name in settings.LANGUAGES:
            with translation.override(language):
                texts[language] = " ".join(foe.shown_text(NO_VIEWER).linked.split())
        return texts
