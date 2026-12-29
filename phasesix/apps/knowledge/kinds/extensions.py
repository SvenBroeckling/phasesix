"""Extensions: the core, the genre extensions, the epochs and the worlds,
each with its canon foes.

``/extensions/index.md`` lists the extensions a reader may see
(``world.readable_extensions``): every active core, genre and epoch
extension, a world's extension only if the reader may see a world of it,
inactive ones only for superusers.
``/extensions/<identifier>/foes/index.md`` lists the canon foes in exactly
that extension (not the core it comes with); a superuser creates one there
(:func:`apps.knowledge.kinds.foes.create_canon_foe`), which is how canon foes
reach the core, a genre extension or an epoch.
"""

from django.db.models import Count, Q
from django.http import Http404
from django.urls import path

from apps.knowledge.docs import CANON_LISTS, Doc, Entry, index, link
from apps.knowledge.kinds.foes import canon_foes_intro, create_canon_foe
from apps.knowledge.kinds.plots import foe_tags, joined
from apps.knowledge.kinds.world import readable_extensions, readable_worlds, shorten
from apps.rules.models import Extension, Foe
from apps.worlds.models import World
from apps.worlds.shown import Reader

TYPE_LABELS = {
    Extension.TYPE_EXTENSION: "genre extension",
    Extension.TYPE_EPOCH: "epoch",
    Extension.TYPE_WORLD: "world",
}
SECTIONS = (
    ("Core", lambda extension: extension.is_mandatory),
    (
        "Genre extensions",
        lambda e: not e.is_mandatory and e.type == Extension.TYPE_EXTENSION,
    ),
    ("Epochs", lambda e: not e.is_mandatory and e.type == Extension.TYPE_EPOCH),
    ("Worlds", lambda e: not e.is_mandatory and e.type == Extension.TYPE_WORLD),
)


def readable_extension(user, identifier):
    extension = readable_extensions(user).filter(identifier=identifier).first()
    if extension is None:
        raise Http404("No such extension.")
    return extension


def canon_foes(extension):
    """The canon foes in exactly ``extension``."""
    return Foe.objects.filter(extensions=extension, is_homebrew=False)


def extension_foes_path(extension):
    return link("extension-foes", identifier=extension.identifier)


class ExtensionsIndex(Doc):
    """``/extensions/index.md``: the extensions with their canon foe count."""

    def read(self):
        extensions = readable_extensions(self.user).annotate(
            canon_foes=Count("foe", filter=Q(foe__is_homebrew=False))
        )
        extensions = list(extensions.order_by("ordering", "pk"))
        sections = {}
        for title, belongs in SECTIONS:
            sections[title] = [
                Entry(
                    extension_foes_path(extension),
                    extension.name,
                    joined(
                        f"`{extension.identifier}`",
                        "core"
                        if extension.is_mandatory
                        else TYPE_LABELS[extension.type],
                        extension.year_range,
                        f"canon foes: {extension.canon_foes}",
                        "inactive" if not extension.is_active else "",
                        sep=", ",
                    ),
                )
                for extension in extensions
                if belongs(extension)
            ]
        intro = (
            "The core, the genre extensions, the epochs and the worlds: the "
            "units of PhaseSix rules content. A world brings its own extension, "
            "its epoch, its fixed extensions and the core. Each link is the "
            "list of the canon foes in exactly that extension. Foes of an "
            "epoch reach every world set in that epoch, and a plot may visit "
            "further epochs."
        )
        if self.user.is_superuser:
            intro += (
                " As superuser, create a canon foe of an extension by writing "
                "to its list."
            )
            if CANON_LISTS:
                intro += (
                    " Canon rules objects of an extension (the core's for core "
                    "content) have lists of their own, for superusers only: "
                    + ", ".join(
                        f"/extensions/<identifier>/{segment}/index.md"
                        for segment in CANON_LISTS
                    )
                    + "."
                )
        return index("Extensions", sections, intro=intro)


class ExtensionFoes(Doc):
    """``/extensions/<identifier>/foes/index.md``: the canon foes of one
    extension; a superuser creates one by writing here."""

    def read(self):
        extension = readable_extension(self.user, self.identifier)
        reader = Reader(self.user)
        entries = sorted(
            (
                Entry(
                    link("foe", slug=foe.slug),
                    foe.name,
                    joined(foe_tags(foe), shorten(foe.shown_text(reader).plain)),
                )
                for foe in canon_foes(extension).select_related("wiki_page__world")
            ),
            key=lambda e: e.title.lower(),
        )
        kind = "the core" if extension.is_mandatory else TYPE_LABELS[extension.type]
        others = (
            "other extensions"
            if extension.is_mandatory
            else "the core and other extensions"
        )
        intro = (
            f"Canon foes in {extension.name} (`{extension.identifier}`, "
            f"{kind}) alone, without {others}; each row "
            "gives the foe's role and tier where set. All extensions: "
            f"{link('extensions')}."
        )
        world = World.objects.filter(extension=extension).exclude(slug=None)
        world = readable_worlds(self.user).filter(pk__in=world.values("pk")).first()
        if world is not None:
            intro += (
                " The world's foes with its epoch, extensions and the core: "
                f"{link('world-foes', world=world.slug)}."
            )
        if self.user.is_superuser:
            intro += " " + canon_foes_intro(f"the extension {extension.identifier}")
        return index(f"{extension.name}: foes", {"Foes": entries}, intro=intro)

    def write(self, fields):
        extension = readable_extension(self.user, self.identifier)
        return create_canon_foe(extension, self.user, fields)


patterns = [
    path("extensions/index.md", ExtensionsIndex, name="extensions"),
    path(
        "extensions/<str:identifier>/foes/index.md",
        ExtensionFoes,
        name="extension-foes",
    ),
]
