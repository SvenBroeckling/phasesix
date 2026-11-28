"""The brand look of the table pages: the request's world (its domain) picks the brand layer
``theme/table_<brand>.scss``, like ``base.html`` picks the site theme."""

#: The table's brand per world theme (``World.scss_file``).
TABLE_BRANDS = {
    "theme/phasesix.scss": "phasesix",
    "theme/nexus.scss": "nexus",
    "theme/tirakan.scss": "tirakan",
    "theme/sternlos.scss": "sternlos",
}


def table_brand(request):
    """``phasesix``, ``nexus``, ``tirakan`` or ``sternlos`` for the request's world; PhaseSix without one."""
    world = getattr(request, "world", None)
    return TABLE_BRANDS.get(world.scss_file, "phasesix") if world else "phasesix"
