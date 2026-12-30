"""The search: indexing (``sync``, ``rebuild``) and querying (``search``).

Everything that searches (palette, results page, LLM endpoint, MCP) calls
``search``; it applies the providers' visibility, so callers pass the user and
never filter for permissions themselves.
"""

from collections import Counter, defaultdict
from dataclasses import dataclass, field
from itertools import islice

from django.conf import settings
from django.contrib.postgres.search import (
    SearchQuery,
    SearchRank,
    SearchVector,
    TrigramSimilarity,
    TrigramWordSimilarity,
)
from django.db import connection, transaction
from django.db.models import Case, F, FloatField, Q, Value, When
from django.utils import translation

from apps.search import registry
from apps.search.models import SEARCH_CONFIGS, SearchDocument
from apps.search.text import prefix_tsquery, query_terms, snippet, title_key

MAX_LIMIT = 100
MAX_QUERY_LENGTH = 200
MAX_TERMS = 10
# Score bonuses, see report-SR1.md §2.4.
TITLE_SIMILARITY_WEIGHT = 2.0
TITLE_PREFIX_BONUS = 1.0
BRAND_WORLD_BONUS = 0.6
SUGGESTION_SIMILARITY = 0.3
INDEX_CHUNK = 500


# Indexing


def _documents(provider, obj):
    for lang, data in provider.documents(obj):
        title = " ".join((data.get("title") or "").split())
        if not title or not data.get("url"):
            continue
        image = data.get("image") or ""
        yield SearchDocument(
            kind=provider.kind,
            object_id=obj.pk,
            lang=lang,
            title=title[:255],
            title_key=title_key(title)[:255],
            keywords=data.get("keywords") or "",
            lead=data.get("lead") or "",
            body=data.get("body") or "",
            context=(data.get("context") or "")[:255],
            anchor=(data.get("anchor") or "")[:255],
            url=data["url"],
            image=getattr(image, "name", image) or "",
            world_id=data.get("world"),
            twin_page_id=data.get("twin_page"),
        )


def _update_vectors(documents):
    for lang, config in SEARCH_CONFIGS.items():
        documents.filter(lang=lang).update(
            vector=SearchVector("title", "keywords", weight="A", config=config)
            + SearchVector("lead", weight="B", config=config)
            + SearchVector("body", weight="C", config=config)
        )


def _chunks(queryset):
    objects = queryset.iterator(chunk_size=INDEX_CHUNK)
    while chunk := list(islice(objects, INDEX_CHUNK)):
        yield chunk


def _lock(provider):
    """Let one transaction at a time write the documents of a kind: two that
    reindex the same object at once would collide, and the later data be lost."""
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT pg_advisory_xact_lock(hashtext(%s))", [f"search:{provider.kind}"]
        )


def sync(provider, ids):
    """Bring the documents of ``provider``'s objects ``ids`` up to date: those
    still in its ``index_queryset`` are (re)written, the others removed."""
    ids = list(ids)
    if not ids:
        return
    objects = provider.index_queryset().filter(pk__in=ids)
    with transaction.atomic():
        _lock(provider)
        SearchDocument.objects.filter(kind=provider.kind, object_id__in=ids).delete()
        for chunk in _chunks(objects):
            SearchDocument.objects.bulk_create(
                [doc for obj in chunk for doc in _documents(provider, obj)]
            )
        _update_vectors(
            SearchDocument.objects.filter(kind=provider.kind, object_id__in=ids)
        )


def _shown(provider, pk):
    """What other documents may show of an object: its titles, URLs and images."""
    return set(
        SearchDocument.objects.filter(kind=provider.kind, object_id=pk).values_list(
            "lang", "title", "url", "image"
        )
    )


def index_object(obj):
    """Reindex ``obj`` (or drop it from the index).

    Its dependents (pages naming it as parent or world, ...) are reindexed only
    when its title, URL or image changed, so a text edit stays cheap, and when it
    came into the index or isn't in it: then nothing says what has changed.
    """
    for provider in registry.for_model(type(obj)):
        before = _shown(provider, obj.pk)
        sync(provider, [obj.pk])
        after = _shown(provider, obj.pk)
        if after and after == before:
            continue
        for dependent, queryset in provider.dependents(obj):
            sync(dependent, queryset.values_list("pk", flat=True))


def dependents_of(obj):
    """``[(provider, ids), …]`` of the objects showing data of ``obj``. To be read
    before ``obj`` is deleted: that clears the links to it."""
    return [
        (dependent, list(queryset.values_list("pk", flat=True)))
        for provider in registry.for_model(type(obj))
        for dependent, queryset in provider.dependents(obj)
    ]


def remove_object(model, pk, dependents=()):
    """Drop a deleted object from the index and reindex its ``dependents``
    (``dependents_of``)."""
    kinds = [provider.kind for provider in registry.for_model(model)]
    SearchDocument.objects.filter(kind__in=kinds, object_id=pk).delete()
    for provider, ids in dependents:
        sync(provider, ids)


def rebuild(kinds=None):
    """Rewrite the documents of ``kinds`` (all by default); ``{kind: count}``."""
    counts = {}
    for provider in registry.providers():
        if kinds and provider.kind not in kinds:
            continue
        documents = SearchDocument.objects.filter(kind=provider.kind)
        with transaction.atomic():
            _lock(provider)
            documents.delete()
            for chunk in _chunks(provider.index_queryset()):
                SearchDocument.objects.bulk_create(
                    [doc for obj in chunk for doc in _documents(provider, obj)]
                )
            _update_vectors(documents)
        counts[provider.kind] = documents.count()
    return counts


# Searching


@dataclass
class Kind:
    key: str
    label: str
    label_plural: str
    icon: str


def kinds():
    """The searchable kinds, for facets, group headings and fallback icons."""
    return [Kind(p.kind, p.label, p.label_plural, p.icon) for p in registry.providers()]


@dataclass
class Twin:
    kind: str
    title: str
    url: str


@dataclass
class Hit:
    #: The document's id: unlike ``object_id`` unique among the hits.
    id: int
    kind: str
    object_id: int
    title: str
    url: str
    #: Image file name in the media storage ("" without), else show ``icon``.
    image: str
    icon: str
    #: Where the object belongs: "World › Parent page", a material's type.
    context: str
    lead: str
    #: Plain text around the first matching word of lead or body.
    snippet: str
    #: The world, only if the user may view it (else None).
    world_id: int | None
    score: float
    is_own: bool = False
    #: Foes and pantheon entities described by this (wiki) hit.
    also: list = field(default_factory=list)


@dataclass
class FacetWorld:
    id: int
    name: str
    count: int


@dataclass
class Results:
    query: str
    #: The folded words of the query, for ``apps.search.text.highlight``.
    terms: list
    hits: list
    total: int
    #: Facets, counted before the ``kinds`` and ``worlds`` filters: ``{kind:
    #: count}`` and ``FacetWorld``s, each the number of hits choosing it gives.
    #: Their sum can exceed ``total``, which shows a foe with its wiki page as
    #: one hit.
    kind_counts: dict
    worlds: list
    #: A close title when nothing was found ("Did you mean …").
    suggestion: str | None = None


def search_language(lang=None):
    lang = (lang or translation.get_language() or settings.LANGUAGE_CODE)[:2]
    return lang if lang in SEARCH_CONFIGS else settings.LANGUAGE_CODE[:2]


def visible_ids(user, world, ids_by_kind, kind_worlds=None):
    """``{kind: object ids}`` reduced to what ``user`` may see on ``world``'s brand.

    One query per kind, through the provider's live queryset. Kinds without a
    provider are dropped (default deny). ``kind_worlds`` as in ``search``.
    """
    visible = {}
    kind_worlds = kind_worlds or {}
    for kind, ids in ids_by_kind.items():
        try:
            provider = registry.get(kind)
        except KeyError:
            continue
        visible[kind] = set(
            provider.visible(user, kind_worlds.get(kind, world))
            .filter(pk__in=ids)
            .values_list("pk", flat=True)
        )
    return visible


def owned_ids(user, ids_by_kind):
    """``{kind: object ids}`` reduced to ``user``'s own objects."""
    owned = {}
    if not user.is_authenticated:
        return owned
    for kind, ids in ids_by_kind.items():
        try:
            queryset = registry.get(kind).owned(user)
        except KeyError:
            continue
        if queryset is not None:
            owned[kind] = set(queryset.filter(pk__in=ids).values_list("pk", flat=True))
    return owned


def _by_kind(rows):
    ids = defaultdict(set)
    for row in rows:
        ids[row.kind].add(row.object_id)
    return ids


@dataclass
class _Candidate:
    id: int
    kind: str
    object_id: int
    world_id: int | None
    twin_page_id: int | None
    title: str
    anchor: str
    score: float
    is_own: bool = False


def _score(tsquery, key, world):
    """Rank (title A > lead B > body C) plus title similarity, title prefix,
    kind boost and the brand's world, see report-SR1.md §2.4."""
    bonuses = [
        When(kind=p.kind, then=Value(p.boost)) for p in registry.providers() if p.boost
    ]
    world_bonus = (
        Case(
            When(world=world, then=Value(BRAND_WORLD_BONUS)),
            default=Value(0.0),
            output_field=FloatField(),
        )
        if world is not None
        else Value(0.0)
    )
    return (
        SearchRank(F("vector"), tsquery, cover_density=True, normalization=Value(1))
        + TITLE_SIMILARITY_WEIGHT * TrigramWordSimilarity(key, "title_key")
        + Case(
            When(title_key__startswith=key, then=Value(TITLE_PREFIX_BONUS)),
            default=Value(0.0),
            output_field=FloatField(),
        )
        + Case(*bonuses, default=Value(0.0), output_field=FloatField())
        + world_bonus
    )


def search(
    query,
    *,
    user,
    world=None,
    kind_worlds=None,
    lang=None,
    kinds=None,
    worlds=None,
    mine=False,
    own_first=False,
    syntax="prefix",
    limit=20,
    offset=0,
    suggest=True,
):
    """Search what ``user`` may see.

    ``world`` is the brand's world (``request.world``, None on PhaseSix): its
    material scope applies and its documents rank first. ``kind_worlds``
    (``{kind: world}``) names another brand for single kinds. ``kinds`` (keys) and
    ``worlds`` (ids) narrow the hits but not the facets. ``mine`` keeps only
    the user's own objects, ``own_first`` ranks them first. ``syntax`` is
    "prefix" (every word as a word prefix, for as-you-type) or "websearch"
    (quotes, ``-word``, ``or``; whole words).

    The index finds the candidates; each kind's provider then keeps those the
    user may see, so nothing reaches the results without passing the same
    queryset as its detail page.
    """
    lang = search_language(lang)
    # Every word costs a tsquery term and a trigram comparison: long input
    # from a form or an LLM is cut, not refused.
    query = (query or "").strip()[:MAX_QUERY_LENGTH]
    terms = query_terms(query)[:MAX_TERMS]
    results = Results(query, terms, [], 0, {}, [])
    if not terms:
        return results

    config = SEARCH_CONFIGS[lang]
    if syntax == "websearch":
        tsquery = SearchQuery(query, search_type="websearch", config=config)
    else:
        tsquery = SearchQuery(prefix_tsquery(terms), search_type="raw", config=config)
    key = title_key(" ".join(terms))
    documents = SearchDocument.objects.filter(lang=lang)
    candidates = [
        _Candidate(*row)
        for row in documents.filter(
            Q(vector=tsquery) | Q(title_key__trigram_word_similar=key)
        )
        .annotate(score=_score(tsquery, key, world))
        .values_list(
            "id",
            "kind",
            "object_id",
            "world_id",
            "twin_page_id",
            "title",
            "anchor",
            "score",
        )
    ]

    ids = _by_kind(candidates)
    visible = visible_ids(user, world, ids, kind_worlds)
    rows = [c for c in candidates if c.object_id in visible.get(c.kind, ())]
    owned = owned_ids(user, _by_kind(rows))
    for row in rows:
        row.is_own = row.object_id in owned.get(row.kind, ())
    if mine:
        rows = [row for row in rows if row.is_own]
    rows.sort(key=lambda r: (-r.score, r.title, r.id))
    rows = _cap_per_object(rows)
    # Facet counts: what each facet shows when chosen (see _collapse_twins).
    results.kind_counts = dict(Counter(row.kind for row in rows))
    world_rows = defaultdict(list)
    for row in rows:
        if row.world_id:
            world_rows[row.world_id].append(row)
    # Only worlds the user may view: a public character may belong to a
    # private world, whose name must not show as a facet.
    with translation.override(lang):
        names = {
            w.pk: w.name
            for w in registry.get("world")
            .visible(user, world)
            .filter(pk__in=world_rows)
        }
    results.worlds = sorted(
        (
            FacetWorld(pk, names[pk], len(_collapse_twins(in_world)))
            for pk, in_world in world_rows.items()
            if pk in names
        ),
        key=lambda w: (-w.count, w.name),
    )

    if kinds:
        rows = [row for row in rows if row.kind in kinds]
    if worlds:
        # Only worlds the user may view: nobody learns which public objects
        # belong to a private world by filtering for its id.
        rows = [row for row in rows if row.world_id in worlds and row.world_id in names]
    rows = _collapse_twins(rows)
    rows.sort(key=lambda r: (-r.is_own if own_first else 0, -r.score, r.title, r.id))
    results.total = len(rows)
    limit = max(1, min(limit, MAX_LIMIT))
    page = rows[offset : offset + limit]
    docs = SearchDocument.objects.in_bulk([row.id for row in page])
    results.hits = [_hit(docs[row.id], row, terms) for row in page]
    for kind in {hit.kind for hit in results.hits}:
        registry.get(kind).complete(
            [(hit, docs[hit.id]) for hit in results.hits if hit.kind == kind]
        )
    for hit in results.hits:
        # A public character or campaign may belong to a private world.
        if hit.world_id not in names:
            hit.world_id = None
    _attach_twins(results.hits, documents, user, world)
    if not results.total and suggest:
        results.suggestion = _suggestion(documents, key, user, world, kind_worlds)
    return results


def _cap_per_object(rows):
    """``rows`` (best first) with at most ``max_hits_per_object`` per object
    or per ``hit_group`` of it."""
    seen = Counter()
    kept = []
    for row in rows:
        provider = registry.get(row.kind)
        cap = provider.max_hits_per_object
        key = row.kind, row.object_id, provider.hit_group(row.anchor)
        seen[key] += 1
        if cap is None or seen[key] <= cap:
            kept.append(row)
    return kept


def _collapse_twins(rows):
    """``rows`` without the foes and entities whose wiki page is among them:
    they show as that page (``Hit.also``)."""
    pages = {row.object_id for row in rows if row.kind == "wiki"}
    return [row for row in rows if row.kind == "wiki" or row.twin_page_id not in pages]


def _hit(doc, row, terms):
    provider = registry.get(doc.kind)
    return Hit(
        id=doc.pk,
        kind=doc.kind,
        object_id=doc.object_id,
        title=doc.title,
        url=doc.url,
        image=doc.image,
        icon=provider.icon,
        context=doc.context,
        lead=doc.lead,
        snippet=snippet(doc.body or doc.lead, terms),
        world_id=doc.world_id,
        score=round(row.score, 3),
        is_own=row.is_own,
    )


def _attach_twins(hits, documents, user, world):
    pages = {hit.object_id: hit for hit in hits if hit.kind == "wiki"}
    if not pages:
        return
    twins = list(documents.filter(twin_page__in=pages).order_by("kind", "title"))
    visible = visible_ids(user, world, _by_kind(twins))
    for twin in twins:
        if twin.object_id in visible.get(twin.kind, ()):
            pages[twin.twin_page_id].also.append(Twin(twin.kind, twin.title, twin.url))


def _suggestion(documents, key, user, world, kind_worlds, candidates=10):
    """The visible title most similar to ``key``, if similar enough."""
    close = list(
        documents.annotate(similarity=TrigramSimilarity("title_key", key))
        .filter(similarity__gt=SUGGESTION_SIMILARITY)
        .order_by("-similarity", "title")[:candidates]
    )
    visible = visible_ids(user, world, _by_kind(close), kind_worlds)
    return next(
        (doc.title for doc in close if doc.object_id in visible.get(doc.kind, ())),
        None,
    )
