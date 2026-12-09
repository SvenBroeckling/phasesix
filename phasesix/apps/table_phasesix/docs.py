"""PhaseSix's part of Taflor's table documents (``api.docs``, Taflor DL §4.2).

Taflor serves ``/tables/<id>.md``, the object list and the object documents.
PhaseSix adds, at app ready (``install``):

- ``PhaseSixDocHost``: the table's campaign or plot, the world's image prompt,
  ``master`` (a master table has no ``player_permissions``), the owner line,
  the plot item an object is kept as, absolute URLs and the upload hint
  (the MCP tool ``table_upload_url``);
- ``/tables/<id>/sources.md`` (``SourcesDoc``): the token sources
  (``providers.tokens``), the entries of the adventure and world libraries
  (``providers.adventure``, ``providers.world``) and the props of the table,
  with the ids the creators take;
- the creators ``token`` (a source of the host's token providers, as
  ``"<kind> <id>"``), ``plot_item`` and ``wiki_item`` (an entry of the
  adventure and world libraries, by the entry ids those modules document),
  and the image and map creators with ``keep_as`` (Taflor api.md, "A host's
  own file creator").

``patterns`` holds the campaign's and the master plot's table lists, served
by ``apps.knowledge.paths`` next to ``api.docs.urlpatterns``. Uploads go
through ``check_upload`` and ``upload`` here (``apps.knowledge.mcp``).

Every name the documents here write (sources, libraries, tables, campaigns,
plots) goes on one line (``one_line``), as Taflor's documents write theirs:
players name what they control, and a name must not add a heading or an
entry to the game master's documents.
"""

import unicodedata

from django.core.exceptions import PermissionDenied, ValidationError
from django.core.files.base import ContentFile
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.urls import path, reverse
from taflor_server import api
from taflor_server.host import SourceRef, get_host

from apps.knowledge.docs import Doc, absolute_url, link
from apps.table_phasesix import bridge
from apps.table_phasesix.providers import adventure, world
from apps.table_phasesix.wiki_text import plain_wiki_text
from apps.worlds import resolve

docs = api.docs

#: The library providers (``LibraryProvider.id``) the item creators add from.
ADVENTURE = adventure.AdventureLibrary.id
WORLD = world.WorldLibrary.id

#: What an upload keeps a picture as (the adventure library's ``keep_kinds``),
#: and the choice that keeps nothing.
KEEP_KINDS = tuple(adventure.KEEP_MODELS)
KEEP_NOTHING = "none"

#: At most this many entries per token kind and per library in sources.md.
SOURCES_LIMIT = 200
#: How deep sources.md opens a library's folders.
LIBRARY_DEPTH = 4

#: A token's cell off the battlemaps, in px (the picker's).
TOKEN_SIZE = 100

#: The kinds ``api.create_object`` centres on ``x``/``y``.
CENTRED_KINDS = (api.KIND_TOKEN, api.KIND_PROP, api.KIND_GMINFO, api.KIND_DIE)


def one_line(text):
    """``text`` on one line: control characters and line breaks become spaces, runs
    of whitespace one space (Taflor's documents write names so, api.md "Texts for
    the host's documents")."""
    text = "".join(
        " " if unicodedata.category(char) in ("Cc", "Zl", "Zp") else char
        for char in str(text or "")
    )
    return " ".join(text.split())


# -- the host's frontmatter ---------------------------------------------------------


def plot_item(obj):
    """``{kind, id, name, path}`` of the handout or location ``obj`` is kept as
    (``bridge.plot_item_of``), else None."""
    item = bridge.plot_item_of(obj)
    if item is None:
        return None
    kind = adventure.plot_item_shape(item)["kind"]
    return {
        "kind": kind,
        "id": item.pk,
        "name": one_line(item.name),
        "path": link(kind, plot=item.plot_id, id=item.pk),
    }


def table_world(scope):
    """The world a table of ``scope`` is set in, or None."""
    if scope.campaign is not None:
        return resolve.campaign_world(scope.campaign)
    if scope.plot is not None:
        return resolve.plot_world(scope.plot)
    return None


def plain_table_texts(doc, fields):
    """``fields`` of an MCP write to a table's object list or one of its objects, with
    wiki links in a text (``text`` of a new note or GM info, ``data.text`` of a change)
    as their link text: the table renders no wiki links (``wiki_text``). Other
    documents' fields come back as they are."""
    if not isinstance(doc, (docs.ObjectsIndex, docs.ObjectDoc)) or not isinstance(
        fields, dict
    ):
        return fields

    def doc_world():
        table = bridge.table_model().objects.filter(pk=doc.table).first()
        return None if table is None else table_world(bridge.scope_of(table))

    fields = dict(fields)
    if isinstance(fields.get("text"), str):
        fields["text"] = plain_wiki_text(fields["text"], doc_world)
    data = fields.get("data")
    if isinstance(data, dict) and isinstance(data.get("text"), str):
        fields["data"] = {**data, "text": plain_wiki_text(data["text"], doc_world)}
    return fields


class PhaseSixDocHost(docs.DefaultDocHost):
    def table_frontmatter(self, table, ctx):
        from apps.knowledge.kinds.world import readable_worlds

        scope = bridge.scope_of(table)
        values = {}
        if scope.campaign is not None:
            values["campaign"] = link("campaign", slug=scope.campaign.slug)
        elif scope.plot is not None:
            values["plot"] = link("plot", plot=scope.plot.pk)
        # Maps and images for the table follow its world's image prompt.
        world = table_world(scope)
        if (
            world is not None
            and world.slug
            and readable_worlds(ctx.user).filter(pk=world.pk).exists()
        ):
            values["image_prompt"] = link("world-image-prompt", world=world.slug)
        values["master"] = scope.is_master
        if scope.is_master:
            # A master table has no players.
            values["player_permissions"] = None
        return values

    def table_owner(self, table):
        scope = bridge.scope_of(table)
        if scope.campaign is not None:
            return f"campaign {one_line(scope.campaign.name)}"
        if scope.is_master:
            return f"master plot {one_line(scope.plot.name)}"
        if scope.plot is not None:
            return f"plot {one_line(scope.plot.name)}"
        return super().table_owner(table)

    def object_frontmatter(self, obj, ctx):
        return {"plot_item": plot_item(obj)}

    def absolute_url(self, url):
        return absolute_url(url)

    def upload_hint(self, kind):
        return (
            f"A {kind} is made from a file: call the table_upload_url tool with "
            "this list's path and these fields, then upload the file to the URL "
            "it returns."
        )


# -- the table lists of a campaign and a master plot ----------------------------------


def plot_tables_path(plot):
    """Where the tables of ``plot`` are listed: its own for a master plot, else its
    campaign's."""
    if plot.is_master:
        return link("plot-tables", plot=plot.pk)
    if plot.campaign_id:
        return link("campaign-tables", campaign=plot.campaign.slug)
    return None


class CampaignTables(Doc):
    """``/campaigns/<slug>/tables/index.md``: the campaign's tables, for its GM."""

    def get_campaign(self, refusal):
        from apps.campaigns.models import Campaign

        campaign = get_object_or_404(Campaign, slug=self.campaign)
        if not campaign.may_edit(self.user):
            raise PermissionDenied(refusal)
        return campaign

    def read(self):
        campaign = self.get_campaign("Only the game master may read the tables.")
        name = one_line(campaign.name)
        intro = (
            f"The virtual tables of the campaign "
            f"[{name}]({link('campaign', slug=campaign.slug)})."
            + docs.TABLE_LIST_INTRO
            + " It starts with the campaign's picture as its map and a token for "
            "every player character."
        )
        return docs.tables_index(f"Tables of {name}", bridge.tables_of(campaign), intro)

    def write(self, fields):
        campaign = self.get_campaign("Only the game master may create a table.")
        return docs.create_table(
            bridge.game_for(campaign), fields, self.user, campaign.name
        )


class PlotTables(Doc):
    """``/plots/<id>/tables/index.md``: a master plot's tables, for its editors."""

    def get_plot(self, refusal):
        from apps.plots.models import Plot

        plot = get_object_or_404(Plot.objects.select_related("campaign"), pk=self.plot)
        if not plot.is_master:
            raise Http404(
                "Only master plots have tables of their own; a campaign's tables "
                "are linked from its campaign document."
            )
        if not plot.may_edit(self.user):
            raise PermissionDenied(refusal)
        return plot

    def read(self):
        plot = self.get_plot("Only staff may read the tables of a master plot.")
        name = one_line(plot.name)
        intro = (
            f"The virtual tables prepared for the master plot "
            f"[{name}]({link('plot', plot=plot.pk)}); a campaign adopting "
            "the plot gets a copy of them." + docs.TABLE_LIST_INTRO
        )
        return docs.tables_index(f"Tables of {name}", bridge.tables_of(plot), intro)

    def write(self, fields):
        plot = self.get_plot("Only staff may create the tables of a master plot.")
        return docs.create_table(bridge.game_for(plot), fields, self.user, plot.name)


patterns = [
    path(
        "campaigns/<slug:campaign>/tables/index.md",
        CampaignTables,
        name="campaign-tables",
    ),
    path("plots/<int:plot>/tables/index.md", PlotTables, name="plot-tables"),
]


# -- sources.md ------------------------------------------------------------------------


def source_line(entry):
    """One token source of sources.md: its reference, name and what the picker shows."""
    details = [
        one_line(text)
        for text in (
            entry.type,
            *(badge.label for badge in entry.badges),
            f"health {entry.health[0]}/{entry.health[1]}" if entry.health else "",
            entry.detail,
        )
        if text
    ]
    line = f"* `{entry.ref.kind} {entry.ref.id}`: {one_line(entry.name)}"
    return line + (f" ({', '.join(details)})" if details else "")


def limited(lines, limit=SOURCES_LIMIT):
    if len(lines) > limit:
        return [*lines[:limit], f"* … {len(lines) - limit} more"]
    return lines


def token_sections(table, user):
    sections = []
    for provider in get_host().token_providers(table):
        for kind in provider.kinds(table):
            entries = provider.list(table, user, "", kind.id, {})
            lines = limited([source_line(entry) for entry in entries])
            sections.append(
                f"### {one_line(kind.label)}\n\n" + ("\n".join(lines) or "None.")
            )
    return sections


def library_lines(provider, table, user, path=None, trail=(), depth=0):
    """The entries of ``provider`` below ``path``, folders opened ``LIBRARY_DEPTH`` deep."""
    lines = []
    for entry in provider.browse(table, user, "", path):
        name = one_line(entry.get("name", ""))
        if entry.get("kind") == "folder":
            if depth < LIBRARY_DEPTH:
                lines += library_lines(
                    provider,
                    table,
                    user,
                    entry.get("path"),
                    (*trail, name),
                    depth + 1,
                )
            continue
        where = f", in {' / '.join(trail)}" if trail else ""
        lines.append(f"* `{entry.get('id')}`: {name} ({entry.get('kind')}{where})")
    return lines


def library_sections(table, user):
    sections = []
    creators = {ADVENTURE: "plot_item", WORLD: "wiki_item"}
    for provider in get_host().library_providers(table):
        kind = creators.get(provider.id)
        if kind is None:
            continue
        lines = limited(library_lines(provider, table, user))
        sections.append(
            f"### {one_line(provider.label)}\n\n"
            f'Add one with "kind": "{kind}" and its id.\n\n'
            + ("\n".join(lines) or "None.")
        )
    return sections


class SourcesDoc(docs.Doc):
    """``/tables/<id>/sources.md``: what the GM can add to the table from PhaseSix."""

    def read(self):
        table = docs.gm_table(self.user, self.table)
        tokens = token_sections(table, self.user)
        items = library_sections(table, self.user)
        # After gm_table: table_props checks no role.
        props = limited(
            [
                f"* `{prop['identifier']}`: {one_line(prop['name'])}"
                for prop in docs.table_props(table)
            ]
        )
        body = [
            "## Tokens\n\n"
            'Add a token with "kind": "token" and "source": the reference '
            "before its name.\n\n"
            + ("\n\n".join(tokens) or "This table has no token sources yet."),
            "## Plot and wiki items\n\n"
            + ("\n\n".join(items) or "This table has no libraries yet."),
            "## Props\n\n"
            'Add a prop with "kind": "prop" and "prop": its identifier.\n\n'
            + ("\n".join(props) or "This table offers no props."),
        ]
        return docs.document(
            "table sources",
            f"What to add to {one_line(table.name)}",
            "\n\n".join(body),
            description="Token sources, library entries and props, with ids.",
            resource=reverse("table:detail", kwargs={"pk": table.pk}),
            editable=False,
            fields={},
            table=docs.table_path(table),
            objects=docs.objects_path(table),
        )


# -- creators ---------------------------------------------------------------------------


def token_record(table, value):
    """``(provider, record)`` of a ``"<kind> <id>"`` token source as sources.md lists it."""
    kind, _space, pk = (value if isinstance(value, str) else "").strip().partition(" ")
    pk = pk.strip()
    if not kind or not pk:
        raise ValidationError(
            'source: expected a token source from sources.md, such as "character 12"'
        )
    for provider in get_host().token_providers(table):
        try:
            return provider, provider.resolve(table, SourceRef(provider.id, kind, pk))
        except LookupError:
            continue
    raise ValidationError(f"source: no {kind} {pk} for this table; see sources.md")


class TokenCreator(docs.Creator):
    kind = api.KIND_TOKEN
    layer = "tokens"
    description = (
        "A token of a player character, NPC, pet, vehicle or foe with the "
        "defaults of the table's token picker: its picture, name and footprint; "
        "a PC's player controls it. Its footprint counts cells of the "
        "battlemap it lands on, else cells of 100 px. "
        '"auto" and "near" never put it on a map, as they take a spot that '
        'covers nothing, maps included: use {"on": ...} for that.'
    )
    fields = {
        "source": "The token source as sources.md lists it: its kind and id, "
        'such as "character 12".',
    }
    required = ("source",)

    def size(self, table, fields, position):
        _provider, record = token_record(table, fields.get("source"))
        side = docs.grid_under(table, position) or TOKEN_SIZE
        across, down = record.footprint
        return side * across, side * down

    def create(self, table, user, fields, values):
        _provider, record = token_record(table, fields["source"])
        patch = {**docs.centred(values), "source": record.ref.as_dict()}
        if not patch["name"]:
            # The source's name.
            del patch["name"]
        return api.create_object(table, user, api.KIND_TOKEN, patch)


def library(table, provider_id):
    for provider in get_host().library_providers(table):
        if provider.id == provider_id:
            return provider
    return None


class LibraryItemCreator(docs.Creator):
    """An entry of one of the host's libraries, as its ``add`` makes it."""

    provider_id = None
    field = None

    def specs(self, table, user, fields, at):
        provider = library(table, self.provider_id)
        if provider is None:
            raise ValidationError(
                f"{self.field}: this table has no library for a {self.kind}"
            )
        entry_id = fields.get(self.field)
        if not isinstance(entry_id, str) or not entry_id.strip():
            raise ValidationError(f"{self.field}: expected an id from sources.md")
        try:
            specs = provider.add(table, user, entry_id.strip(), at)
        except LookupError:
            raise ValidationError(
                f"{self.field}: no {entry_id!r} in this table's library; see sources.md"
            ) from None
        if not specs:
            raise ValidationError(f"{self.field}: {entry_id!r} adds nothing")
        return specs

    def size(self, table, fields, position):
        # The size of the first object the entry adds. The Creator API gives ``size``
        # no user, and the adventure and world libraries' ``add`` needs none.
        spec = self.specs(table, None, fields, {"x": 0, "y": 0})[0]
        if "file" in spec:
            file = spec["file"]
            if isinstance(file, bytes):
                file = ContentFile(file)
            _content, _type, width, height = docs.ImageCreator().prepare(file)
            return width, height
        return spec.get("width", 240), spec.get("height", 180)

    def create(self, table, user, fields, values):
        box = docs.centred(values)
        at = {"x": box["x"], "y": box["y"]}
        objects = [
            self.create_spec(table, user, spec, values, index == 0)
            for index, spec in enumerate(self.specs(table, user, fields, at))
        ]
        return objects[0]

    def create_spec(self, table, user, spec, values, first):
        """The object of ``spec``: the first one fills the placed box, the others
        lie on its centre at their own size."""
        box = docs.centred(values)
        name = (values["name"] if first else "") or spec.get("name", "")
        hidden = values["hidden"] or bool(spec.get("hidden"))
        size = (
            {"width": values["width"], "height": values["height"]}
            if first
            else {k: spec[k] for k in ("width", "height") if k in spec}
        )
        if "file" in spec:
            return api.create_file_object(
                table,
                user,
                spec["file"],
                spec.get("content_type", ""),
                box["x"],
                box["y"],
                name=name,
                kind=spec.get("kind") if spec.get("kind") == api.KIND_MAP else None,
                hidden=hidden,
                fields={
                    **size,
                    "layer": values["layer"],
                    "locked": values["locked"],
                },
            )
        kind = spec.get("kind")
        place = box if kind in CENTRED_KINDS else values
        patch = {
            "x": place["x"],
            "y": place["y"],
            **size,
            "hidden": hidden,
            "locked": values["locked"],
            **{k: spec[k] for k in ("data", "source") if k in spec},
        }
        if kind != api.KIND_GMINFO:
            patch["layer"] = values["layer"]
        if name:
            patch["name"] = name
        return api.create_object(table, user, kind, patch)


class PlotItemCreator(LibraryItemCreator):
    kind = "plot_item"
    provider_id = ADVENTURE
    field = "item"
    description = (
        "An image or a note from the table's plot, like the table's adventure "
        "library: a location's or handout's image or text, a plot element's "
        "GM notes as GM info (only the game master sees it) or its player "
        "summary as a note."
    )
    fields = {"item": "The entry's id as sources.md lists it."}
    required = ("item",)


class WikiItemCreator(LibraryItemCreator):
    kind = "wiki_item"
    provider_id = WORLD
    field = "page"
    description = (
        "An image or a note from a page of the table's world wiki, like the "
        "table's world library."
    )
    fields = {"page": "The entry's id as sources.md lists it."}
    required = ("page",)


class KeepMixin:
    """An image creator whose upload also keeps the picture in the table's plot."""

    keep_as = "handout"

    @property
    def fields(self):
        return {
            **super().fields,
            "keep_as": "Also keep the picture in the table's plot, not in any "
            f"scene and hidden from the players: {', '.join(KEEP_KINDS)} or "
            f"{KEEP_NOTHING} (default: handout for an image, location for a "
            "map). The item gets the object's name (give a name when you set "
            "this; without the name field or a file name nothing is kept); the "
            "upload's answer (kept_as) and the object document say what it was "
            "kept as.",
        }

    def clean(self, own):
        own = super().clean(own)
        choices = (*KEEP_KINDS, KEEP_NOTHING)
        if "keep_as" in own and own["keep_as"] not in choices:
            raise ValidationError(f"keep_as: one of {', '.join(choices)}")
        return own

    def keep(self, own):
        """The kind to keep the picture as, or None."""
        keep_as = own.get("keep_as", self.keep_as)
        return None if keep_as == KEEP_NOTHING else keep_as


class ImageCreator(KeepMixin, docs.ImageCreator):
    pass


class MapCreator(KeepMixin, docs.MapCreator):
    keep_as = "location"


CREATORS = (TokenCreator, PlotItemCreator, WikiItemCreator)


# -- uploads (the MCP tool table_upload_url) ---------------------------------------------


def upload_table(doc):
    """The table of the object list ``doc``, if its reader is the game master."""
    if not isinstance(doc, docs.ObjectsIndex):
        raise ValidationError(
            "path: the object list of a table, /tables/<id>/objects/index.md"
        )
    return docs.gm_table(doc.user, doc.table)


def check_upload(doc, fields):
    """Check an upload of ``fields`` to the object list ``doc`` before it is
    signed; the table."""
    table = upload_table(doc)
    docs.check_upload(table, fields)
    return table


def upload(doc, fields, file, filename=""):
    """Create the object of the signed ``fields`` from ``file``; ``(object, answer)``.

    Runs inside the caller's transaction and ``remove_files_on_error``. An
    image or map is kept in the table's plot as ``keep_as`` says, through the
    adventure library's ``keep_as`` (``api.keep_from_table``); if it refuses,
    the object isn't made either. ``answer`` says what was kept.
    """
    table = upload_table(doc)
    obj = docs.upload(table, doc.user, fields, file, filename)
    found = docs.creator(fields.get("kind"))
    if not isinstance(found, KeepMixin):
        return obj, {}
    keep_as = found.keep({k: v for k, v in fields.items() if k == "keep_as"})
    if keep_as is None:
        return obj, {"kept_as": None, "not_kept": f'keep_as is "{KEEP_NOTHING}"'}
    if not obj.name.strip():
        why = "no name: give the name field (or upload the file with its name)"
        return obj, {"kept_as": None, "not_kept": why}
    provider = library(table, ADVENTURE)
    if provider is None:
        return obj, {"kept_as": None, "not_kept": "this table keeps nothing yet"}
    try:
        with docs.operation_errors():
            kept = api.keep_from_table(
                table, doc.user, provider, obj, keep_as, obj.name
            )
    except ValidationError as error:
        raise ValidationError(f"keep_as: {' '.join(error.messages)}") from None
    kept_as = {"kind": keep_as, **(kept or {})}
    # The kept handout's or location's document, as the object document names it.
    item = plot_item(obj)
    if item is not None:
        kept_as["path"] = item["path"]
    return obj, {"kept_as": kept_as}


# -- the prompt's notes on building a table ------------------------------------------

PROMPT_NOTES = (
    docs.PROMPT_NOTES
    + """
- Research first: read the plot (/plots/<id>.md, /plots/<id>/index.md) and \
search the world's wiki for the places of the scenes you lay out.
- /tables/<id>/sources.md lists what you can add from PhaseSix, with ids: \
token sources ("kind": "token", "source") and the entries of the plot and the \
world wiki ("kind": "plot_item" or "wiki_item").
- Upload a battlemap with table_upload_url(path, fields) ("kind": "map", with \
"columns" or "grid") and curl the file to the URL, or add a location's, \
handout's or wiki page's image ("kind": "plot_item" or "wiki_item") with \
"layer": "map". An uploaded picture is kept in the plot, an image as a \
handout and a map as a location, unless its keep_as is "none".
- A plot element's gm_notes added as a plot_item become GM info too."""
)


def install():
    """Plug PhaseSix's part into ``api.docs``; called once, at app ready."""
    docs.set_host(PhaseSixDocHost())
    if not any(entry.name == "table-sources" for entry in docs.urlpatterns):
        docs.register_document(
            "tables/<int:table>/sources.md", SourcesDoc, "table-sources"
        )
    for creator in CREATORS:
        if docs.creator(creator.kind) is None:
            docs.register_creator(creator)
    docs.register_creator(ImageCreator, replace=True)
    docs.register_creator(MapCreator, replace=True)
