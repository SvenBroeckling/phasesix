from django.contrib.postgres.indexes import GinIndex
from django.contrib.postgres.search import SearchVectorField
from django.db import models

# Text search configurations of the 0001 migration: the language's stemmer
# behind unaccent, so "Dämon" and "damon" match.
SEARCH_CONFIGS = {"de": "search_german", "en": "search_english"}


class SearchDocument(models.Model):
    """One searchable object in one language, kept by ``apps.search.service``.

    Holds text and display data only. Who may see a document is decided when
    searching, by the kind's provider against the live tables, so a change of
    visibility needs no reindex.
    """

    kind = models.CharField(max_length=32)
    object_id = models.PositiveBigIntegerField()
    lang = models.CharField(max_length=2)
    title = models.CharField(max_length=255)
    # The title folded (lower case, no accents) without a leading article,
    # for typo-tolerant trigram matching.
    title_key = models.CharField(max_length=255)
    keywords = models.TextField(blank=True)
    lead = models.TextField(blank=True)
    body = models.TextField(blank=True)
    context = models.CharField(max_length=255, blank=True)
    # Several documents of one object differ by anchor (a rulebook's sections).
    anchor = models.CharField(max_length=255, blank=True, default="")
    url = models.CharField(max_length=500)
    image = models.CharField(max_length=255, blank=True)
    # SET_NULL, not CASCADE: deleting a world or page must never remove the
    # documents of another object (a foe whose page goes stays findable). The
    # documents of deleted objects go through their own post_delete.
    world = models.ForeignKey(
        "worlds.World", null=True, on_delete=models.SET_NULL, related_name="+"
    )
    # The wiki page that describes the same thing (a foe's or a pantheon
    # entity's page): shown as one hit with it.
    twin_page = models.ForeignKey(
        "worlds.WikiPage", null=True, on_delete=models.SET_NULL, related_name="+"
    )
    vector = SearchVectorField(null=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["kind", "object_id", "lang", "anchor"],
                name="search_document_unique",
            )
        ]
        indexes = [
            GinIndex(fields=["vector"], name="search_document_vector"),
            GinIndex(
                fields=["title_key"],
                opclasses=["gin_trgm_ops"],
                name="search_document_title_trgm",
            ),
            models.Index(fields=["lang", "kind"], name="search_document_lang_kind"),
        ]

    def __str__(self):
        return f"{self.kind} {self.object_id} ({self.lang}): {self.title}"
