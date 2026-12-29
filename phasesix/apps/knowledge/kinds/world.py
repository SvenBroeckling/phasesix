"""Worlds, their wiki and their foes.

A world is readable when ``World.objects.visible_to`` lets the user see it
(active core worlds, the worlds of campaigns they may view, their own), a wiki
page of it when it is active or the user may edit it. Only wiki pages are
writable; every
write is recorded as a reversion revision of the user. Editors upload the
world's image, a page's image and additional page images.
"""

from functools import cached_property
from itertools import count

import reversion
from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Exists, OuterRef, Q
from django.http import Http404
from django.urls import path
from django.utils.text import Truncator, slugify
from django.utils.translation import get_language
from transmeta import fallback_language, get_real_fieldname_in_each_language

from apps.knowledge.docs import (
    Doc,
    Entry,
    assign,
    bullet,
    document,
    image_url,
    index,
    link,
    participated_campaigns,
    save_image,
    searcher,
)
from apps.plots.chronicle import world_chronicles
from apps.rules.models import Extension, Foe, without_hidden
from apps.worlds.models import WikiPage, WikiPageImage, World
from apps.worlds.shown import Reader
from apps.worlds.unique_slugify import unique_slugify
from phasesix.utils import WIKI_LINK_RE, strip_wiki_tags

PROMPT_NOTES = """\
The world: the authors of a user's world write its "name" and its description \
("description_1") to /worlds/<world>.md; core worlds are edited by staff only.

Images: before you generate any image for this world (a page image, the world's \
image), read /worlds/<world>/image-prompt.md and follow it. Its authors write \
the world's own prompt there ("image_prompt").

Wiki pages:
- Create a page with write("/worlds/<world>/wiki/", {"name": ..., "text": ...}); \
pass "parent" (the parent page's path) to nest it. The result is the new page's \
path; its last part is the slug.
- Link pages with [[slug|Label]] in the text, using the slug from the page path.
- A page created in English gets the English name as its German name too.
- Pages cannot be deleted. Every change is kept in the page history.
- Image slot "main" sets the image at the top of a page (or the world's \
image). Slot "backdrop" sets a page's wide header background (frontmatter \
"backdrop"); without one a page shows its parent page's backdrop, else the \
world's image. Slot "additional" adds an image that shows only where its tag is in \
the text: read the page again after the upload, "images" lists each image's \
url, caption and tag. Put a tag like {{harbour-at-dusk|image-end}} on a line \
of its own; image-end floats the image right, image-start left.
- Fields listed in "untranslated" have no text in the requested language and \
show the fallback language instead. Write a translation, never that text \
unchanged."""

WIKI_FIELDS = {
    "name": "The page title.",
    "short_name": "Optional short default link text.",
    "text": "Markdown. Keep [[slug|Label]] wiki links and {{tag|class}} image tags.",
    "parent": "Path of the parent page in this world, or null for a top-level page.",
}
TRANSLATED = ("name", "short_name", "text")
# A user's world (core worlds are edited in the admin).
WORLD_FIELDS = {
    "name": "The world's name, in both languages.",
    "description_1": "Markdown. The world's description at the top of its page.",
}
WORLD_SLOTS = ["main"]
IMAGE_PROMPT_FIELDS = {
    "image_prompt": (
        "Plain text, usually English: how images for this world should look "
        "(style, palette, mood, recurring motifs). Empty removes it."
    ),
}
WIKI_SLOTS = ["main", "backdrop", "additional"]
WORLD_TRANSLATED = ("name", "brand_claim", *(f"description_{n}" for n in (1, 2, 3)))
REVISION_COMMENT = "Edited via LLM access"
# The core shows at most 30 search results.
SEARCH_CHUNK = 30
IMAGE_COMMENT = "Image uploaded via LLM access"


def readable_worlds(user):
    return World.objects.visible_to(user)


def readable_extensions(user):
    """The extensions ``user`` may see: every active core, genre and epoch
    extension, a world's extension only if ``user`` may see a world of it,
    all of them for a superuser."""
    extensions = Extension.objects.all()
    if user.is_superuser:
        return extensions
    worlds = readable_worlds(user).filter(extension=OuterRef("pk"))
    return extensions.filter(is_active=True).filter(
        ~Q(type=Extension.TYPE_WORLD) | Q(Exists(worlds))
    )


def readable_pages(user):
    pages = WikiPage.objects.with_world().exclude(world__slug=None)
    if user.is_superuser:
        return pages
    return pages.filter(
        Q(is_active=True) | Q(created_by=user),
        world__in=readable_worlds(user),
    )


def shorten(text, length=120):
    return Truncator(" ".join(strip_wiki_tags(text or "").split())).chars(length)


def summary(page):
    return shorten(page.text)


def page_path(page):
    return link("wiki", world=page.world.slug, slug=page.slug)


def page_entry(page):
    return Entry(page_path(page), page.name, summary(page))


def linked_pages(pages, *texts):
    """Paths of the ``pages`` that ``[[slug|Label]]`` links in ``texts`` name."""
    slugs = list(
        dict.fromkeys(
            match.group(1)
            for text in texts
            for match in WIKI_LINK_RE.finditer(text or "")
        )
    )
    linked = {page.slug: page for page in pages.filter(slug__in=slugs)}
    return [page_path(linked[slug]) for slug in slugs if slug in linked]


def untranslated(obj, fields):
    """The ``fields`` of ``obj`` that show the fallback language's text."""
    lang, fallback = get_language(), fallback_language()
    if lang == fallback:
        return None
    missing = [
        field
        for field in fields
        if not getattr(obj, f"{field}_{lang}") and getattr(obj, f"{field}_{fallback}")
    ]
    return missing or None


def image_prompt_path(world_path):
    """The image prompt of the world at ``world_path`` (``/worlds/<slug>.md``),
    for the documents set in it; None without a readable world."""
    if not world_path or not world_path.startswith("/worlds/"):
        return None
    return world_path.removesuffix(".md") + "/image-prompt.md"


def text_editable(world, user):
    """Who writes a world's texts here: the authors of a user's world (core
    worlds are edited by staff in the admin)."""
    return not world.is_core and world.may_edit(user)


def save_revision(obj, user):
    with reversion.create_revision():
        obj.save()
        reversion.set_user(user)
        reversion.set_comment(REVISION_COMMENT)


def check_slot(slot, slots):
    if slot not in slots:
        raise ValidationError(
            f"Unknown image slot '{slot}'; image_slots: {', '.join(slots)}."
        )


def add_page_image(page, image, user, caption, copyright, copyright_url):
    """A new ``WikiPageImage`` of ``page``; an empty caption becomes the page name."""
    caption = " ".join(caption.split()) or page.name
    obj = WikiPageImage(
        wiki_page=page,
        created_by=user,
        caption=caption,
        image_copyright=copyright,
        image_copyright_url=copyright_url,
    )
    checked = ("caption", "image_copyright", "image_copyright_url")
    obj.clean_fields(
        exclude=[f.name for f in obj._meta.concrete_fields if f.name not in checked]
    )
    if not slugify(caption):
        unique_slugify(obj, page.slug)
    obj.image.save(image.name, image, save=False)
    obj.save()
    return obj


class WorldDoc(Doc):
    """A document inside ``/worlds/<world>``; ``self.world`` is the slug."""

    @cached_property
    def world_object(self):
        try:
            return readable_worlds(self.user).get(slug=self.world)
        except World.DoesNotExist:
            raise Http404(f"No world '{self.world}'.") from None

    def pages(self):
        return readable_pages(self.user).filter(world=self.world_object)

    def resolve_parent(self, value, page=None):
        """The page at path or slug ``value`` in this world; never ``page`` or below."""
        if not value:
            return None
        slug = str(value).rstrip("/").rsplit("/", 1)[-1].removesuffix(".md")
        parent = self.pages().filter(slug=slug).first()
        if parent is None:
            raise ValidationError({"parent": f"No wiki page '{value}' in this world."})
        ancestor = parent
        while page is not None and ancestor is not None:
            if ancestor.pk == page.pk:
                raise ValidationError({"parent": "A page cannot be its own parent."})
            ancestor = ancestor.parent
        return parent

    def assign_fields(self, page, fields):
        fields = dict(fields)
        has_parent = "parent" in fields
        parent = self.resolve_parent(fields.pop("parent", None), page)
        assign(page, fields, WIKI_FIELDS, TRANSLATED)
        if has_parent:
            page.parent = parent


class WorldsIndex(Doc):
    """The core worlds, and the worlds of the user's campaigns and their own."""

    def read(self):
        worlds = readable_worlds(self.user).exclude(slug=None)
        own = worlds.filter(is_core=False).filter(
            Q(pk__in=World.objects.of_user(self.user).values("pk"))
            | Q(campaigns__in=participated_campaigns(self.user))
        )

        def entries(worlds):
            return [
                Entry(link("world", world=world.slug), world.name, world.brand_claim)
                for world in worlds.distinct()
            ]

        return index(
            "Worlds",
            {
                "Worlds": entries(worlds.filter(is_core=True)),
                "Your worlds and the worlds of your campaigns": entries(own),
            },
        )


class WorldConcept(WorldDoc):
    def read(self):
        world = self.world_object
        descriptions = (world.description_1, world.description_2, world.description_3)
        contents = [
            Entry(link("world-index", world=world.slug), "Wiki", "Top-level pages."),
            Entry(link("wiki-index", world=world.slug), "All wiki pages", None),
            Entry(link("world-foes", world=world.slug), "Foes", None),
            Entry(
                link("world-recipes", world=world.slug),
                "Recipes",
                "Which canon potion recipes the world can brew.",
            ),
            Entry(
                link("world-image-prompt", world=world.slug),
                "Image prompt",
                "Read it before you generate any image for this world.",
            ),
        ]
        body = "\n\n".join(text.strip() for text in descriptions if text)
        body += "\n\n## Contents\n\n" + "\n".join(map(bullet, contents))
        if self.user.is_staff:
            body += self.master_plots(world)
        editable = text_editable(world, self.user)
        return document(
            "world",
            world.name,
            body,
            description=world.brand_claim,
            resource=world.get_absolute_url(),
            editable=editable,
            fields=WORLD_FIELDS if editable else {},
            lang=get_language(),
            untranslated=untranslated(world, WORLD_TRANSLATED),
            slug=world.slug,
            image=image_url(world.image),
            image_slots=WORLD_SLOTS if world.may_edit(self.user) else None,
            links=linked_pages(self.pages(), *descriptions),
        )

    def master_plots(self, world):
        """For staff, who read and order the master plots: the world's masters
        in their suggested play order (``world_chronicles``), with the place
        each has (its ``play_order``, set in /plots/<id>.md). Once the world
        has an order, the masters without a place are optional, in free order,
        as its pages mark them."""
        plots = list(world_chronicles(world, self.user))
        if not plots:
            return ""
        ordered = any(plot.play_order is not None for plot in plots)
        entries = [
            Entry(
                link("plot", plot=plot.pk),
                plot.name,
                f"place {plot.play_order} in the play order"
                if plot.play_order is not None
                else "free order (optional)"
                if ordered
                else "no place in the play order",
            )
            for plot in plots
        ]
        intro = (
            "In their suggested play order, which the world page shows game "
            "masters as a hint; the ones in free order are optional and fit in "
            "anywhere, outside the order."
            if ordered
            else "None of them has a place in a play order yet."
        )
        return (
            f"\n\n## Master plots\n\n{intro} Set a plot's place with play_order "
            "in its document (null: optional, in free order).\n\n"
            + "\n".join(map(bullet, entries))
        )

    def write(self, fields):
        world = self.world_object
        if not text_editable(world, self.user):
            raise PermissionDenied("You may not edit this world.")
        fields = dict(fields)
        name = fields.pop("name", None)
        if name is not None:
            if not isinstance(name, str) or not name.strip():
                raise ValidationError({"name": "The name must be a non-empty string."})
            name = " ".join(name.split())[:80]
            for lang in ("de", "en"):
                setattr(world, f"name_{lang}", name)
                setattr(world, f"brand_name_{lang}", name)
        assign(world, fields, WORLD_FIELDS, ("description_1",))
        save_revision(world, self.user)
        return link("world", world=world.slug)

    def upload_image(
        self, image, *, slot="main", caption="", copyright="", copyright_url=""
    ):
        world = self.world_object
        if not world.may_edit(self.user):
            raise PermissionDenied("You may not edit this world.")
        check_slot(slot, WORLD_SLOTS)
        save_image(world, image, copyright=copyright, copyright_url=copyright_url)
        return image_url(world.image)


class WorldImagePrompt(WorldDoc):
    """How images for the world should look, for the LLM that generates them.

    Everyone who reads the world reads it; its authors write it, like the
    world's texts. Without a prompt it says that there is none.
    """

    def read(self):
        world = self.world_object
        editable = text_editable(world, self.user)
        prompt = world.image_prompt.strip()
        if prompt:
            source, body, description = "world", prompt, None
        else:
            source, body = None, ""
            description = "The world has no image prompt yet. Match the style of its existing images."
        return document(
            "world-image-prompt",
            f"{world.name}: image prompt",
            body,
            description=description,
            editable=editable,
            fields=IMAGE_PROMPT_FIELDS if editable else {},
            world=link("world", world=world.slug),
            source=source,
        )

    def write(self, fields):
        world = self.world_object
        if not text_editable(world, self.user):
            raise PermissionDenied("You may not edit this world.")
        fields = dict(fields)
        if isinstance(fields.get("image_prompt"), str):
            fields["image_prompt"] = fields["image_prompt"].strip()
        assign(world, fields, IMAGE_PROMPT_FIELDS)
        save_revision(world, self.user)
        return link("world-image-prompt", world=world.slug)


class WorldIndex(WorldDoc):
    """The top-level wiki pages."""

    def read(self):
        world = self.world_object
        pages = [page_entry(page) for page in self.pages().get_top_level()]
        intro = (
            f"The wiki of {world.name}. All pages: "
            f"{link('wiki-index', world=world.slug)}, foes: "
            f"{link('world-foes', world=world.slug)}, recipes: "
            f"{link('world-recipes', world=world.slug)}."
        )
        return index(world.name, {"Wiki": pages}, intro=intro)


class WikiIndex(WorldDoc):
    """Every wiki page of the world, titles only; writing here creates a page."""

    def read(self):
        world = self.world_object
        pages = sorted(
            (Entry(page_path(page), page.name, None) for page in self.pages()),
            key=lambda e: e.title.lower(),
        )
        return index(f"{world.name}: wiki pages", {"Pages": pages})

    def write(self, fields):
        world = self.world_object
        if not world.may_edit(self.user):
            raise PermissionDenied("You may not add pages to this world.")
        page = WikiPage(world=world, created_by=self.user)
        self.assign_fields(page, fields)
        if not page.name_de:
            page.name_de = getattr(page, f"name_{get_language()}")
        if not page.name_de:
            raise ValidationError({"name": "A new page needs a name."})
        save_revision(page, self.user)
        return page_path(page)


class WikiConcept(WorldDoc):
    @cached_property
    def page(self):
        try:
            return self.pages().get(slug=self.slug)
        except WikiPage.DoesNotExist:
            raise Http404(f"No wiki page '{self.slug}'.") from None

    def read(self):
        page = self.page
        editable = page.may_edit(self.user)
        parent = page.parent and self.pages().filter(pk=page.parent_id).first()
        children = [page_entry(child) for child in self.pages().filter(parent=page)]
        return document(
            "wiki-page",
            page.name,
            page.text or "",
            description=summary(page) or None,
            resource=page.get_absolute_url(),
            editable=editable,
            fields=WIKI_FIELDS if editable else {},
            lang=get_language(),
            untranslated=untranslated(page, TRANSLATED),
            slug=page.slug,
            world=link("world", world=page.world.slug),
            parent=page_path(parent) if parent else None,
            # Titles in the frontmatter, so the body stays exactly the text.
            children=[
                {"path": child.path, "title": child.title}
                | ({"description": child.description} if child.description else {})
                for child in children
            ],
            image=image_url(page.image),
            backdrop=image_url(page.backdrop_image),
            image_slots=WIKI_SLOTS if editable else None,
            images=[
                {
                    "url": image_url(i.image),
                    "caption": i.caption,
                    "tag": i.get_wiki_tag(),
                }
                for i in page.wikipageimage_set.order_by("pk")
            ],
            links=linked_pages(self.pages(), page.text),
        )

    def write(self, fields):
        page = self.page
        if not page.may_edit(self.user):
            raise PermissionDenied("You may not edit this wiki page.")
        self.assign_fields(page, fields)
        save_revision(page, self.user)
        return page_path(page)

    def upload_image(
        self, image, *, slot="main", caption="", copyright="", copyright_url=""
    ):
        page = self.page
        if not page.may_edit(self.user):
            raise PermissionDenied("You may not edit this wiki page.")
        check_slot(slot, WIKI_SLOTS)
        with reversion.create_revision():
            if slot == "main":
                save_image(
                    page, image, copyright=copyright, copyright_url=copyright_url
                )
                file = page.image
            elif slot == "backdrop":
                save_image(
                    page,
                    image,
                    field="backdrop_image",
                    copyright=copyright,
                    copyright_url=copyright_url,
                )
                file = page.backdrop_image
            else:
                file = add_page_image(
                    page, image, self.user, caption, copyright, copyright_url
                ).image
                # The new image is recorded anyway; the page too, so the
                # upload shows in the page history.
                reversion.add_to_revision(page)
            reversion.set_user(self.user)
            reversion.set_comment(IMAGE_COMMENT)
        return image_url(file)


# What a world's foe list covers (``world_foes``).
FOES_OF_WORLD = "world"
FOES_OF_CAMPAIGNS = "campaigns"
FOES_OF_ALL = "all"


def world_foes(world):
    """``(scope, canon foes)`` of ``world``'s foe list.

    A world with an extension (``FOES_OF_WORLD``): the extension, its fixed
    epoch and fixed extensions and the core (``Foe.objects.for_world``). A
    community world has none of its own; its campaigns (``Campaign.world``)
    are set in a world extension and an epoch, so it shows theirs
    (``FOES_OF_CAMPAIGNS``, ``Campaign.foe_extensions``: world, epoch,
    extensions and the plot's further epochs) and the core. Without a campaign
    (``FOES_OF_ALL``) every active extension's, as the generic brand does.
    Foes hidden in the one world these extensions hold are left out
    (``without_hidden``).
    """
    from apps.campaigns.models import Campaign

    if world.extension:
        return FOES_OF_WORLD, Foe.objects.for_world(world).without_homebrew()
    ids = set()
    for campaign in Campaign.objects.filter(world=world):
        ids.update(campaign.foe_extensions().values_list("pk", flat=True))
    if ids:
        scope = FOES_OF_CAMPAIGNS
        extensions = Extension.objects.filter(Q(is_mandatory=True) | Q(pk__in=ids))
    else:
        scope, extensions = FOES_OF_ALL, Extension.objects.active()
    foes = Foe.objects.filter(extensions__in=extensions).without_homebrew()
    return scope, without_hidden(foes, extensions)


class WorldFoes(WorldDoc):
    """The world's canon foes; a superuser creates one by writing here."""

    def read(self):
        # plots and foes import this module, so import them here.
        from apps.knowledge.kinds.foes import world_foes_intro
        from apps.knowledge.kinds.plots import foe_tags, joined

        world = self.world_object
        scope, foes = world_foes(world)
        foes = foes.select_related("wiki_page__world").distinct()
        reader = Reader(self.user)
        entries = sorted(
            (
                Entry(
                    link("foe", slug=foe.slug),
                    foe.name,
                    joined(foe_tags(foe), shorten(foe.shown_text(reader).plain)),
                )
                for foe in foes
            ),
            key=lambda e: e.title.lower(),
        )
        if scope == FOES_OF_WORLD:
            scope = "Canon foes of the world, its epoch, its extensions and the core"
        elif scope == FOES_OF_CAMPAIGNS:
            scope = (
                "Canon foes of the rules the world's campaigns are set in (their "
                "world, epochs and extensions) and the core; the world has no "
                "extension of its own"
            )
        else:
            scope = (
                "The world has no extension of its own and no campaign yet, so "
                "these are the canon foes of every extension"
            )
        intro = (
            f"{scope}; each row gives the foe's role and tier where set. The foes "
            f"of one extension alone are in {link('extensions')}."
        )
        if self.user.is_superuser and world.extension:
            intro += " " + world_foes_intro()
        return index(f"{world.name}: foes", {"Foes": entries}, intro=intro)

    def write(self, fields):
        # foes imports this module, so import it here.
        from apps.knowledge.kinds.foes import create_world_foe

        return create_world_foe(self.world_object, self.user, fields)


def matching(field, query):
    """``field`` contains ``query`` in any language, so fallback text is found too."""
    q = Q()
    for name in get_real_fieldname_in_each_language(field):
        q |= Q(**{f"{name}__icontains": query})
    return q


@searcher
def search_wiki(ctx, query):
    """Readable pages whose name matches, then those whose text matches.

    Not cut off: the core keeps only the pages below the requested world,
    so a cap here would let other worlds crowd them out.
    """
    pages = readable_pages(ctx.user)
    by_name = matching("name", query)
    yield from map(page_entry, in_chunks(pages.filter(by_name)))
    text = pages.filter(matching("text", query)).exclude(by_name)
    yield from map(page_entry, in_chunks(text))


def in_chunks(pages):
    """``pages`` fetched ``SEARCH_CHUNK`` at a time.

    A search that stops early then loads only the pages it shows, not every
    matching page with its text.
    """
    pages = pages.order_by("ordering", "pk")
    for start in count(0, SEARCH_CHUNK):
        chunk = list(pages[start : start + SEARCH_CHUNK])
        yield from chunk
        if len(chunk) < SEARCH_CHUNK:
            return


patterns = [
    path("worlds/index.md", WorldsIndex, name="worlds"),
    path("worlds/<slug:world>.md", WorldConcept, name="world"),
    path("worlds/<slug:world>/index.md", WorldIndex, name="world-index"),
    path("worlds/<slug:world>/wiki/index.md", WikiIndex, name="wiki-index"),
    path("worlds/<slug:world>/wiki/<slug:slug>.md", WikiConcept, name="wiki"),
    path("worlds/<slug:world>/foes/index.md", WorldFoes, name="world-foes"),
    path(
        "worlds/<slug:world>/image-prompt.md",
        WorldImagePrompt,
        name="world-image-prompt",
    ),
]
