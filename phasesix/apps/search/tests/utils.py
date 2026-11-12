from apps.search.service import search


def found(query, user, **kwargs):
    """``{(kind, title)}`` of every hit of ``query`` for ``user``."""
    results = search(query, user=user, limit=100, **kwargs)
    return {(hit.kind, hit.title) for hit in results.hits}
