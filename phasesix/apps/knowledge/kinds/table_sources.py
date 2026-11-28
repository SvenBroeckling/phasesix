"""``/tables/<id>/sources.md``: what the game master can add to a table, with ids.

The same choices as the table's pickers, drawn from the table's scope (its
campaign, or its master plot): the token sources (``sources``), the prop
library (``props``), the plot's elements, locations and handouts ("From
adventure", ``plot_items``) and the world's wiki pages ("From world",
``world_items``). Unlike the world pickers, the world foes and wiki pages are
listed completely, as an LLM cannot search them there. Game master only,
like every table document (``tables.gm_table``).
"""

from django.urls import path
from transmeta import get_real_fieldname

from apps.knowledge.docs import Doc, document, link
from apps.knowledge.kinds.plots import foe_tags, joined
from apps.knowledge.kinds.tables import gm_table, px
from apps.table import plot_items, props, sources
from apps.table.world_items import campaign_world
from apps.worlds.models import WikiPage

TOKEN_SECTIONS = (
    (sources.KIND_CHARACTER, "Player characters (on a master plot: its pregens)"),
    (sources.KIND_PET, "Pets"),
    (sources.KIND_VEHICLE, "Vehicles"),
    (sources.KIND_NPC, "NPCs"),
    (sources.KIND_PLOT_FOE, "Plot foes"),
)


def _health(health):
    return f", health {health['value']}/{health['max']}" if health else ""


def _list(lines, empty="None."):
    return "\n".join(lines) or empty


def token_sections(scope):
    tokens = sources.token_sources(scope)
    parts = []
    for kind, title in TOKEN_SECTIONS:
        lines = [
            f"* {source['name']} - {kind} {source['id']}{_health(source['health'])}"
            for source in tokens
            if source["kind"] == kind
        ]
        parts.append(f"### {title} (`{kind}`)\n\n" + _list(lines))
    foes = (
        sources.world_foes(scope)
        .select_related("type")
        .order_by(get_real_fieldname("name"), "pk")
    )
    lines = [
        f"* {foe.name} - {sources.KIND_WORLD_FOE} {foe.pk}, "
        + joined(foe.type.name, foe_tags(foe), sep=", ")
        + _health(sources.foe_health(foe))
        for foe in foes
    ]
    parts.append(
        f"### World foes (`{sources.KIND_WORLD_FOE}`)\n\n"
        "Other foes of the world, its epoch, its extensions and the core, "
        "with their type, role and tier.\n\n" + _list(lines)
    )
    return "## Tokens\n\n" + "\n\n".join(parts)


def prop_section(scope):
    lines = []
    for prop in props.library(scope):
        light = ", gives light" if prop["light"] else ""
        lines.append(
            f"* {prop['name']} - prop `{prop['identifier']}`, "
            f"{px(prop['size'])} m{light}"
        )
    return "## Props\n\n3D objects of the prop library.\n\n" + _list(lines)


def _plot_item(kind, item):
    offers = [
        "image" if item["image_url"] else None,
        "text" if item["has_text"] else None,
    ]
    return f"{kind} {item['id']} {item['name']}: {', '.join(o for o in offers if o)}"


def plot_section(scope):
    listing = plot_items.plot_listing(scope)
    if listing is None:
        return "## Plot items\n\nThe campaign has no plot."
    lines = []
    for element in listing["elements"]:
        offers = [
            what
            for what, has in (
                ("gm_notes", element["has_gm_notes"]),
                ("player_summary", element["has_player_summary"]),
            )
            if has
        ]
        indent = "  " * element["depth"]
        text = f": {', '.join(offers)}" if offers else ""
        lines.append(f"{indent}* element {element['id']} {element['name']}{text}")
        for kind in ("location", "handout"):
            for item in element[f"{kind}s"]:
                lines.append(f"{indent}  * {_plot_item(kind, item)}")
    intro = (
        f"From the plot {listing['name']}: an element's GM notes as GM info "
        "(only the game master sees it) or its player summary as a note, a "
        "location's or handout's image as an image or its text as a note."
    )
    return "## Plot items\n\n" + intro + "\n\n" + _list(lines, "No elements yet.")


def wiki_section(scope):
    world = campaign_world(scope)
    if world is None:
        return "## Wiki items\n\nThe table's world has no wiki."
    pages = WikiPage.objects.filter(world=world, is_active=True).order_by(
        get_real_fieldname("name"), "pk"
    )
    lines = []
    for page in pages:
        offers = [
            "image" if page.image else None,
            "text" if page.text and page.text.strip() else None,
        ]
        offers = [o for o in offers if o]
        if not offers:
            continue
        name = page.name
        if world.slug and page.slug:
            name = f"[{name}]({link('wiki', world=world.slug, slug=page.slug)})"
        lines.append(f"* {name} - wiki {page.pk}: {', '.join(offers)}")
    intro = (
        f"Pages of the world {world.name}: a page's image as an image or its "
        "text as a note."
    )
    return "## Wiki items\n\n" + intro + "\n\n" + _list(lines)


class SourcesDoc(Doc):
    """``/tables/<id>/sources.md``."""

    def read(self):
        table = gm_table(self.user, self.table)
        scope = table.scope
        body = [
            "Everything below is named by its kind and id.",
            token_sections(scope),
            prop_section(scope),
            plot_section(scope),
            wiki_section(scope),
        ]
        return document(
            "table sources",
            f"What to add to {table.name}",
            "\n\n".join(body),
            description="Token sources, props, plot items and wiki items, with ids.",
            resource=table.get_absolute_url(),
            editable=False,
            fields={},
            table=link("table", table=table.pk),
            objects=link("table-objects", table=table.pk),
        )


patterns = [
    path("tables/<int:table>/sources.md", SourcesDoc, name="table-sources"),
]
