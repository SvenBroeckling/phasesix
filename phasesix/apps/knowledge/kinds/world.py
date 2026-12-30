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
from django.db import transaction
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
- Mark a page about a person with "is_person": true, also without game values. \
/worlds/<world>/persons/index.md lists them and says how to create a person's \
original: the character with their game values, which belongs to the page (its \
"character") and is never played, only copied. "persons_page" in the world's \
document is the page that lists the persons for readers.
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
    "is_person": "Whether the page is about a person. It needs no character for that.",
}
CHARACTER_HINT = (
    "Path of the person's original, a character that already has this wiki page and "
    "no creator, campaign or plot. Create one in {persons}. An original that is set "
    "can only be replaced or removed on the site."
)
PERSONS_PAGE_FIELDS = {
    "persons_page": (
        "Path of the wiki page of this world that lists its persons, or null."
    ),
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
    """The pages ``user`` may view, an inactive one only for the world's editors."""
    return WikiPage.objects.visible_to(user).with_world().exclude(world__slug=None)


def shorten(text, length=120):
    return Truncator(" ".join(strip_wiki_tags(text or "").split())).chars(length)


def summary(page):
    return shorten(page.text)


def page_path(page):
    return link("wiki", world=page.world.slug, slug=page.slug)


#: What lists say about an inactive page; only who may edit it reads that.
INACTIVE_NOTE = "inactive, only its editors see it"


def page_entry(page):
    description = summary(page)
    if not page.is_active:
        description = f"{INACTIVE_NOTE}. {description}".strip()
    return Entry(page_path(page), page.name, description)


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


def original_path(page, user):
    """The path of the original of the person ``page`` is about, if ``user`` may
    see its sheet."""
    original = page.character
    if original is None or not original.may_view_sheet(user):
        return None
    return link("character", slug=original.slug)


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


def path_slug(value):
    """The slug in ``value``, a document path or the slug itself."""
    return str(value).rstrip("/").rsplit("/", 1)[-1].removesuffix(".md")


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

    def find_page(self, name, value):
        """The page of this world at path or slug ``value`` of the field ``name``."""
        page = self.pages().filter(slug=path_slug(value)).first()
        if page is None:
            raise ValidationError({name: f"No wiki page '{value}' in this world."})
        return page

    def resolve_parent(self, value, page=None):
        """The page at path or slug ``value`` in this world; never ``page`` or below."""
        if not value:
            return None
        parent = self.find_page("parent", value)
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
        if "character" in fields:
            page.character = self.resolve_original(fields.pop("character"), page)
        assign(page, fields, WIKI_FIELDS, TRANSLATED)
        if has_parent:
            page.parent = parent

    def resolve_original(self, value, page):
        """The original at path or slug ``value`` for ``page``. One that is set
        stays: replacing it decides over somebody's character."""
        # characters imports the worlds, so import it here.
        from apps.characters.models import Character

        current = page.character
        if not value and current is None:
            return None
        original = Character.objects.filter(
            slug=path_slug(value or ""), wiki_page__isnull=False, wiki_page=page.pk
        ).first()
        if current is not None and original != current:
            raise ValidationError(
                {
                    "character": "The page has an original already. It can only be "
                    "replaced or removed on the site."
                }
            )
        if original is None or not original.is_original:
            raise ValidationError(
                {
                    "character": f"'{value}' is no original of this page. Create "
                    f"one in {link('world-persons', world=self.world)}."
                }
            )
        return original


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
            Entry(link("world-persons", world=world.slug), "Persons", None),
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
        fields = self.writable_fields()
        persons_page = (
            world.persons_page_id
            and self.pages().filter(pk=world.persons_page_id).first()
        )
        return document(
            "world",
            world.name,
            body,
            description=world.brand_claim,
            resource=world.get_absolute_url(),
            editable=bool(fields),
            fields=fields,
            lang=get_language(),
            untranslated=untranslated(world, WORLD_TRANSLATED),
            slug=world.slug,
            image=image_url(world.image),
            image_slots=WORLD_SLOTS if world.may_edit(self.user) else None,
            persons_page=page_path(persons_page) if persons_page else None,
            links=linked_pages(self.pages(), *descriptions),
        )

    def writable_fields(self):
        """The persons page for who edits the world's wiki, the texts as in
        ``text_editable``."""
        world = self.world_object
        fields = {}
        if text_editable(world, self.user):
            fields |= WORLD_FIELDS
        if world.may_edit(self.user):
            fields |= PERSONS_PAGE_FIELDS
        return fields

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
        writable = self.writable_fields()
        # An unknown field is refused below, with the names of the writable ones.
        if not writable or set(fields) & set(WORLD_FIELDS) - set(writable):
            raise PermissionDenied("You may not edit this world.")
        fields = dict(fields)
        if "persons_page" in fields:
            value = fields.pop("persons_page")
            world.persons_page = (
                self.find_page("persons_page", value) if value else None
            )
        name = fields.pop("name", None)
        if name is not None:
            if not isinstance(name, str) or not name.strip():
                raise ValidationError({"name": "The name must be a non-empty string."})
            name = " ".join(name.split())[:80]
            for lang in ("de", "en"):
                setattr(world, f"name_{lang}", name)
                setattr(world, f"brand_name_{lang}", name)
        assign(world, fields, writable, ("description_1",))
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
            (
                Entry(
                    page_path(page),
                    page.name,
                    None if page.is_active else INACTIVE_NOTE,
                )
                for page in self.pages()
            ),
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
            fields=WIKI_FIELDS
            | {
                "character": CHARACTER_HINT.format(
                    persons=link("world-persons", world=page.world.slug)
                )
            }
            if editable
            else {},
            lang=get_language(),
            untranslated=untranslated(page, TRANSLATED),
            slug=page.slug,
            world=link("world", world=page.world.slug),
            parent=page_path(parent) if parent else None,
            is_active=None if page.is_active else False,
            is_person=page.is_person,
            character=original_path(page, self.user),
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


class WorldPersons(WorldDoc):
    """The wiki pages about persons, with the originals of those who have game
    values. Writing here creates the original of a page.

    The character helpers are imported where they are used: ``data`` imports
    this module.
    """

    fields = (
        "page",
        "name",
        "pronoun",
        "lineage",
        "variant",
        "epoch",
        "extensions",
        "size",
        "weight",
    )

    def read(self):
        world = self.world_object
        entries = []
        pages = self.pages().filter(Q(is_person=True) | Q(character__isnull=False))
        for page in pages.select_related("character__wiki_page__world"):
            original = original_path(page, self.user)
            entry = page_entry(page)
            if original:
                description = f"original: {original}. {entry.description}".strip()
                entry = entry._replace(description=description)
            entries.append(entry)
        entries.sort(key=lambda entry: entry.title.lower())
        intro = (
            "The wiki pages about persons. A person with game values has an "
            "original: a character that belongs to the page. Nobody plays it, game "
            "masters copy it into their plots."
        )
        if world.may_edit(self.user):
            intro += " " + self.field_intro()
        return index(f"{world.name}: persons", {"Persons": entries}, intro=intro)

    def field_intro(self):
        from apps.characters.originals import original_epochs
        from apps.knowledge.kinds.data import pronoun_choices

        epochs = names(original_epochs(self.world_object))
        return (
            "Write to this list to create the original of a page; fields: page (the "
            "path of its wiki page, required), pronoun (required, an id: "
            f"{pronoun_choices()}), lineage (required, an id from a document "
            "/lineages/<id>.md that fits the world; a wrong one is refused with the "
            "choices), variant (an id or name, required if the lineage has several), "
            f"epoch (an id: {epochs}; required if there are several), extensions (a "
            "list of ids of further extensions such as magic), name (default: the "
            "page's), size (height in cm, 1 to 1000), weight (in kg, 1 to 10000). "
            "Leave its description and image empty: then it shows those of the page. "
            "Set its templates, skills and gear in its own document."
        )

    def write(self, fields):
        from apps.characters.originals import (
            create_original,
            original_epochs,
            original_extensions,
            original_lineages,
        )
        from apps.knowledge.kinds.character_relations import catalog_object
        from apps.knowledge.kinds.data import BODY_FIELDS, body_value, choose_pronoun
        from apps.knowledge.kinds.plots import choose_variant, variant_names

        world = self.world_object
        if not world.may_edit(self.user):
            raise PermissionDenied("You may not add persons to this world.")
        unknown = sorted(set(fields) - set(self.fields))
        if unknown:
            raise ValidationError(
                f"unknown field '{unknown[0]}'; writable: {', '.join(self.fields)}"
            )
        for required in ("page", "pronoun", "lineage"):
            if not fields.get(required):
                raise ValidationError({required: "This field is required."})
        page = self.find_page("page", fields["page"])
        if page.character_id is not None:
            raise ValidationError(
                {
                    "page": f"It has an original already: {original_path(page, self.user)}"
                }
            )
        name = fields.get("name", "")
        if not isinstance(name, str) or len(name) > 80:
            raise ValidationError("name: expected a text of at most 80 characters")
        name = name.strip()
        if not name and len(page.name) > 80:
            raise ValidationError(
                "name: required, as the page's name is longer than the 80 characters "
                "a character's may have"
            )

        epochs = original_epochs(world)
        if "epoch" in fields:
            epoch = catalog_object(epochs, fields["epoch"], "epoch", names(epochs))
        elif len(epochs) == 1:
            epoch = epochs[0]
        else:
            raise ValidationError(f"epoch: required, one of: {names(epochs)}")
        selectable = Extension.objects.selectable(Extension.TYPE_EXTENSION)
        values = fields.get("extensions") or []
        if not isinstance(values, list):
            raise ValidationError("extensions: expected a list of extension ids")
        extensions = original_extensions(
            world,
            epoch,
            [
                catalog_object(selectable, value, "extensions", names(selectable))
                for value in values
            ],
        )
        lineages = original_lineages(extensions)
        lineage = catalog_object(
            lineages, fields["lineage"], "lineage", names(lineages)
        )
        variants = list(lineage.variants_on_offer(extensions, for_npc=True))
        if fields.get("variant") is not None:
            variant = choose_variant(variants, fields["variant"])
        elif len(variants) > 1:
            raise ValidationError(
                f"variant: required, as the lineage {lineage} has several; use an "
                f"id or name of: {variant_names(variants)}"
            )
        else:
            variant = variants[0] if variants else None
        details = {
            field: body_value(field, fields[field])
            for field in BODY_FIELDS
            if field in fields
        }
        with transaction.atomic(), reversion.create_revision():
            original = create_original(
                page,
                extensions,
                lineage,
                variant,
                choose_pronoun(fields["pronoun"]),
                name=name,
                **details,
            )
            reversion.set_user(self.user)
            reversion.set_comment(REVISION_COMMENT)
        return link("character", slug=original.slug)


def names(objects):
    """``objects`` as ``id (name)``, for hints and errors."""
    return ", ".join(f"{obj.pk} ({obj})" for obj in objects.order_by("pk"))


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
    path("worlds/<slug:world>/persons/index.md", WorldPersons, name="world-persons"),
    path("worlds/<slug:world>/foes/index.md", WorldFoes, name="world-foes"),
    path(
        "worlds/<slug:world>/image-prompt.md",
        WorldImagePrompt,
        name="world-image-prompt",
    ),
]
