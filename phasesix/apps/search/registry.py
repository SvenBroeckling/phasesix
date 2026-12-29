"""Search providers: one per kind of searchable object.

A provider says what of its model is indexed (``index_queryset``), what text
each object contributes per language (``document``) and, at search time,
which objects a user may see (``visible``). The search ORs the visibility of
the registered providers, so a kind without a provider finds nothing.
"""

from django.utils import translation

from apps.search.models import SEARCH_CONFIGS

_providers = {}

# One document per language with a text search configuration.
LANGUAGES = tuple(SEARCH_CONFIGS)


class Provider:
    #: Key of the kind, stored on its documents ("wiki", "item", ...).
    kind = ""
    model = None
    #: Translatable labels and the Game Icon class shown without an image.
    label = ""
    label_plural = ""
    icon = ""
    #: Added to the score of every hit of this kind.
    boost = 0.0
    #: At most this many hits per object, or per ``hit_group`` of it (rulebook
    #: sections of one chapter); None for no limit.
    max_hits_per_object = None
    #: ``{model: function(instance) -> ids of this provider's objects}``: saves
    #: and deletes of these models reindex those objects (a thread's posts).
    related = {}

    def index_queryset(self):
        """The objects to index. Never homebrew, plot lore or private text."""
        return self.model.objects.all()

    def document(self, obj):
        """The searchable data of ``obj`` in the active language, a dict with
        ``title`` and ``url`` and optionally ``keywords``, ``lead``, ``body``
        (plain text), ``context``, ``image`` (a file field or name), ``world``
        (an id), ``twin_page`` (an id) and ``anchor``. None leaves ``obj`` out."""
        raise NotImplementedError

    def documents(self, obj):
        """``document`` for each language, as ``(lang, data)`` pairs. Override
        it to give several documents per language; they differ by ``anchor``."""
        for lang in LANGUAGES:
            with translation.override(lang):
                data = self.document(obj)
            if data:
                yield lang, data

    def hit_group(self, anchor):
        """The part of an object ``max_hits_per_object`` counts for, from the
        ``anchor`` of a document. By default the whole object."""
        return ""

    def complete(self, hits):
        """Fill in what the shown ``hits`` need from the live tables, such as
        the address of a file whose name changes. ``hits`` are
        ``(Hit, SearchDocument)`` pairs."""

    def visible(self, user, world):
        """The objects ``user`` may see on the brand of ``world`` (None for
        PhaseSix): the same queryset the detail view uses."""
        raise NotImplementedError

    def owned(self, user):
        """The objects that are ``user``'s own ("Mine"), or None for a kind
        nobody owns."""
        return None

    def dependents(self, obj):
        """Indexed objects whose documents show data of ``obj`` (a parent's
        name, say), reindexed with it, as ``(provider, queryset)`` pairs."""
        return []


def register(provider_class):
    provider = provider_class()
    if provider.kind in _providers:
        raise ValueError(f"Search kind {provider.kind!r} is registered twice")
    _providers[provider.kind] = provider
    return provider_class


def providers():
    return list(_providers.values())


def get(kind):
    return _providers[kind]


def for_model(model):
    return [p for p in _providers.values() if p.model is model]
