"""The table's look by the site it is opened on: the request's world (its domain,
``WorldFromDomainNameMiddleware``) picks the brand, as ``base.html`` picks the site theme, and
the brand names its skin of the host plugin ``skin-phasesix`` (``plugins/skin-phasesix``,
``host.theme.skin`` of the page config). The retired ``apps/table/brand.py`` did the same with
its brand layer ``theme/table_<brand>.scss``."""

#: The host plugin with the brand skins; a skin's id is ``<plugin>:<brand>`` (Taflor N1).
SKIN_PLUGIN = "skin-phasesix"

#: The table's brand per world theme (``World.scss_file``).
TABLE_BRANDS = {
    "theme/phasesix.scss": "phasesix",
    "theme/nexus.scss": "nexus",
    "theme/tirakan.scss": "tirakan",
    "theme/sternlos.scss": "sternlos",
}

#: The brand of a request without a world (phasesix.org) or with a theme the table lacks.
DEFAULT_BRAND = "phasesix"


def table_brand(request):
    """``phasesix``, ``nexus``, ``tirakan`` or ``sternlos`` for the request's world."""
    world = getattr(request, "world", None)
    if world is None:
        return DEFAULT_BRAND
    return TABLE_BRANDS.get(world.scss_file, DEFAULT_BRAND)


def table_skin(request):
    """The skin of the request's brand, ``skin-phasesix:<brand>``."""
    return f"{SKIN_PLUGIN}:{table_brand(request)}"
