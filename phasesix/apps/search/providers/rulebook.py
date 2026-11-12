"""Rulebook chapters, one document per section, linked to the section's anchor."""

from django.utils import translation
from django.utils.translation import gettext_lazy as _

from apps.rulebook.models import Chapter
from apps.search.registry import LANGUAGES, Provider, register
from phasesix.utils import plain_text


@register
class RulebookProvider(Provider):
    kind = "rulebook"
    model = Chapter
    label = _("Rulebook")
    label_plural = _("Rulebook")
    icon = "gi-delapouite-book-cover"
    # The sections of one chapter would crowd out everything else.
    max_hits_per_object = 2

    def index_queryset(self):
        # Never homebrew or plot lore chapters.
        return Chapter.objects.filter(is_homebrew=False)

    def documents(self, chapter):
        # A chapter upload saves the chapter, so the signal reindexes it.
        for lang in LANGUAGES:
            with translation.override(lang):
                url = chapter.get_absolute_url()
                for anchor, title, body in chapter.sections():
                    text = plain_text(body)
                    if not text:
                        continue
                    yield (
                        lang,
                        {
                            "title": f"{chapter.name} › {title}"
                            if title
                            else chapter.name,
                            "body": text,
                            "context": str(chapter.book),
                            "url": f"{url}#{anchor}" if anchor else url,
                            "anchor": anchor,
                        },
                    )

    def visible(self, user, world):
        chapters = Chapter.objects.filter(is_homebrew=False)
        if world is not None:
            # The brand's rulebook leaves out the chapters it disables.
            # (Through Chapter: the M2M values of a book without disabled
            # chapters are NULL, and NOT IN (NULL) would hide every chapter.)
            disabled = Chapter.objects.filter(worldbook__world=world)
            chapters = chapters.exclude(pk__in=disabled.values("pk"))
        return chapters
