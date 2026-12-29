"""The contract between the LLM access core and the kind modules.

Every object an LLM can reach is a Markdown document at a stable path, in the
style of the Open Knowledge Format (OKF): a *concept* (``/plots/12.md``) has
JSON-valued YAML frontmatter and a body, an *index* (``.../index.md``) is a
plain list of links without frontmatter. Only the root ``/index.md`` carries
``okf_version``.

A kind module (``kinds/<kind>.py``) exports ``patterns``, a list of
``path(route, DocClass, name=...)`` that ``paths.py`` collects into a urlconf
used only for ``resolve()`` and :func:`link`, and optionally ``PROMPT_NOTES``,
text ``prompts.py`` appends to the matching prompt (plots: ``plot``, world:
``world``, data, foes and items: ``data``, tables: ``table``). Kinds register search
with :func:`searcher`; a searcher filters by permission itself, the core does
not, and returns name matches first.

A ``Doc`` signals failure only with Django's ``Http404``, ``PermissionDenied``
or ``ValidationError``. The core turns these into MCP ``isError`` tool results
and into HTTP 404/403/400 on the Markdown mirror. ``write`` and ``delete`` run
inside a transaction and ``translation.override(ctx.lang)``.

Every concept's frontmatter has ``type, title, description, resource``
(absolute site URL), ``editable`` and ``fields`` (``{name: hint}`` of what
``write`` accepts), plus ``lang`` on translated kinds.

Concepts with artwork add ``image`` (:func:`image_url`; left out like every
``None`` value while there is no image) and, when the reader may upload,
``image_slots``: the slot names ``Doc.upload_image``
accepts, ``main`` (the ``image`` field) first, then ``backdrop``
(``backdrop_image``) or ``additional`` (one more image, such as a wiki
gallery image). Kinds store uploads with :func:`save_image`.

Shared route names and kwargs (``link(name, **kwargs)``)::

    root         /index.md                                        root
    plots        /plots/index.md                                  root
    content-warnings /content-warnings.md                         content_warnings
    worlds       /worlds/index.md                                 world
    world        /worlds/<slug:world>.md                          world
    world-index  /worlds/<slug:world>/index.md                    world
    wiki-index   /worlds/<slug:world>/wiki/index.md               world
    wiki         /worlds/<slug:world>/wiki/<slug:slug>.md         world
    world-persons /worlds/<slug:world>/persons/index.md           world
    world-foes   /worlds/<slug:world>/foes/index.md               world
    plot         /plots/<int:plot>.md                             plots
    plot-index   /plots/<int:plot>/index.md                       plots
    elements     /plots/<int:plot>/elements/index.md              plots
    element      /plots/<int:plot>/elements/<int:id>.md           plots
    handouts     /plots/<int:plot>/handouts/index.md              plots
    handout      /plots/<int:plot>/handouts/<int:id>.md           plots
    locations    /plots/<int:plot>/locations/index.md             plots
    location     /plots/<int:plot>/locations/<int:id>.md          plots
    npcs         /plots/<int:plot>/npcs/index.md                  plots
    pregens      /plots/<int:plot>/pregens/index.md               plots
    characters   /characters/index.md                             data
    character    /characters/<slug:slug>.md                       data
    notes        /characters/<slug:character>/notes/index.md      data
    note         /characters/<slug:character>/notes/<int:id>.md   data
    character-<relation>            .../<relation>/index.md       character_relations
    character-<relation>-row        .../<relation>/<int:id>.md    character_relations
    character-<relation>-available  .../<relation>/available.md   character_relations
    foe          /foes/<slug:slug>.md                             foes
    foe-actions  /foes/<slug:foe>/actions/index.md                foes
    foe-action   /foes/<slug:foe>/actions/<int:id>.md             foes
    foe-features /foes/<slug:foe>/features/index.md               foes
    foe-feature  /foes/<slug:foe>/features/<int:id>.md            foes
    foe-protections-available /foes/protections/available.md     foes
    extensions   /extensions/index.md                             extensions
    extension-foes /extensions/<str:identifier>/foes/index.md     extensions
    campaigns    /campaigns/index.md                              data
    campaign     /campaigns/<slug:slug>.md                        data
    campaign-foes /campaigns/<slug:campaign>/foes/index.md        foes
    plot-foes    /plots/<int:plot>/foes/index.md                  foes
    plot-items   /plots/<int:plot>/items/index.md                 rules_objects
    item         /items/<int:id>.md                               items
    weapon       /weapons/<int:id>.md                             armory_objects
    weapon-modification /weapon-modifications/<int:id>.md         weapon_modification_objects
    riot-gear    /riot-gear/<int:id>.md                           armory_objects
    spell        /spells/<int:id>.md                              spell_objects
    spell-template /spell-templates/<int:id>.md                   spell_template_objects
    template     /templates/<int:id>.md                           template_objects
    body-modification /body-modifications/<int:id>.md             body_modification_objects
    vehicle      /vehicles/<int:id>.md                            vehicle_objects
    vehicle-type /vehicle-types/<int:id>.md                       vehicle_objects
    vehicle-machinery /vehicle-machinery/<int:id>.md              vehicle_objects
    recipe       /recipes/<int:id>.md                             recipe_objects
    world-recipes /worlds/<slug:world>/recipes/index.md           recipe_objects
    entity       /entities/<int:id>.md                            entity_objects
    lineage      /lineages/<int:id>.md                            lineage_objects
    campaign-items /campaigns/<slug:campaign>/items/index.md      rules_objects
    character-homebrew-items
                 /characters/<slug:character>/homebrew-items/index.md  rules_objects
    campaign-tables /campaigns/<slug:campaign>/tables/index.md    tables
    plot-tables  /plots/<int:plot>/tables/index.md                tables
    table        /tables/<int:table>.md                           tables
    table-objects /tables/<int:table>/objects/index.md            tables
    table-object /tables/<int:table>/objects/<uuid:id>.md         tables
    table-sources /tables/<int:table>/sources.md                  table_sources

The ``character-<relation>`` routes live below
``/characters/<slug:character>/`` (``character`` kwarg; ``<relation>`` is
e.g. ``templates``), see ``kinds/character_relations.py``.
The ``table*`` documents are read by the table's game master only. Taflor
serves the table, its object list and its objects (``taflor_server.api.docs``);
PhaseSix adds ``sources.md``, the table lists and the creators in
``apps/table_phasesix/docs.py``.

The homebrew lists of the rules objects (``kinds/rules_objects.py``) are
registered per type in :data:`HOMEBREW_LISTS`, each with the routes
``campaign-<segment>`` (``/campaigns/<slug:campaign>/<segment>/index.md``),
``character-homebrew-<segment>``
(``/characters/<slug:character>/homebrew-<segment>/index.md``) and, with plot
lore, ``plot-<segment>`` (``/plots/<int:plot>/<segment>/index.md``); the
campaign, character and plot documents link them through
:func:`homebrew_list_links`.

Link to documents only through :func:`link`, and keep these routes as listed.
"""

import json
from collections import namedtuple
from dataclasses import dataclass

from django.conf import settings
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import models
from django.db.models import Q
from django.urls import reverse
from django.utils import translation

PATHS_URLCONF = "apps.knowledge.paths"
LANGUAGES = ("de", "en")

Entry = namedtuple("Entry", "path title description")

SEARCHERS = []


@dataclass(frozen=True)
class HomebrewList:
    """The homebrew lists of one type of rules object (see the module docstring)."""

    model: type
    segment: str
    singular: str
    plural: str
    lore: bool

    @property
    def key(self):
        return self.segment.replace("-", "_")


#: The registered :class:`HomebrewList` of each type, items first.
HOMEBREW_LISTS = []

#: The path segments of the canon lists of the rules objects
#: (``/extensions/<identifier>/<segment>/index.md``, route
#: ``extension-<segment>``), for superusers; see ``kinds/rules_objects.py``.
CANON_LISTS = []


def homebrew_list_links(where, **kwargs):
    """Frontmatter links to the homebrew lists of every registered type.

    ``where`` is ``"campaign"`` (``<segment>``, with ``campaign=<slug>``),
    ``"character"`` (``homebrew_<segment>``, with ``character=<slug>``) or
    ``"plot"`` (``lore_<segment>``, with ``plot=<id>``, only types with plot
    lore); a ``-`` in the segment becomes ``_``.
    """
    if where == "campaign":
        return {
            entry.key: link(f"campaign-{entry.segment}", **kwargs)
            for entry in HOMEBREW_LISTS
        }
    if where == "character":
        return {
            f"homebrew_{entry.key}": link(
                f"character-homebrew-{entry.segment}", **kwargs
            )
            for entry in HOMEBREW_LISTS
        }
    return {
        f"lore_{entry.key}": link(f"plot-{entry.segment}", **kwargs)
        for entry in HOMEBREW_LISTS
        if entry.lore
    }


@dataclass
class Context:
    """Who reads or writes, and in which language ("de" or "en").

    ``access_token`` is the ``AccessToken`` the request authenticated with;
    upload URLs are signed with it. ``site_world`` is the world of the brand
    whose domain was called (``request.world``), None on PhaseSix.
    """

    user: object
    lang: str
    access_token: object = None
    site_world: object = None


class Doc:
    """A document at a path; ``kwargs`` are the route's path converters.

    They are available as ``self.kwargs`` and as attributes, and the core
    sets ``self.path`` to the normalised path before calling a method.
    """

    path = None

    def __init__(self, ctx, **kwargs):
        self.ctx = ctx
        self.kwargs = kwargs
        for name, value in kwargs.items():
            setattr(self, name, value)

    @property
    def user(self):
        return self.ctx.user

    def read(self):
        """The concept or index Markdown."""
        raise NotImplementedError

    def write(self, fields):
        """Change the document (create inside it, for an index); returns the path."""
        raise PermissionDenied("This document is read-only.")

    def delete(self):
        raise PermissionDenied("This document cannot be deleted.")

    def upload_image(
        self, image, *, slot="main", caption="", copyright="", copyright_url=""
    ):
        """Store ``image`` (from ``images.load_image``) in ``slot``; returns its URL.

        A document with images lists its slots in the frontmatter
        ``image_slots`` and raises a ``ValidationError`` naming them for any
        other slot. Runs inside a transaction like ``write``.
        """
        raise PermissionDenied("This document has no image to upload.")


def frontmatter(**values):
    """``key: <json>`` lines between ``---`` fences; ``None`` values are left out.

    Values JSON cannot encode (lazy strings, dates, decimals) are written as ``str``.
    """
    lines = [
        f"{key}: {json.dumps(value, ensure_ascii=False, default=str)}"
        for key, value in values.items()
        if value is not None
    ]
    return "---\n" + "".join(f"{line}\n" for line in lines) + "---\n"


def read_frontmatter(text):
    """The values :func:`frontmatter` wrote at the start of ``text``; ``{}`` without."""
    if not text.startswith("---\n"):
        return {}
    head, fence, _rest = text[4:].partition("---\n")
    if not fence:
        return {}
    values = {}
    for line in head.splitlines():
        key, _sep, value = line.partition(": ")
        values[key] = json.loads(value)
    return values


def absolute_url(url):
    """``url`` on the site; relative URLs get ``BASE_URL`` in front."""
    if url and url.startswith("/"):
        return settings.BASE_URL.rstrip("/") + url
    return url


def document(type, title, body="", *, description=None, resource=None, **extra):
    """A concept: frontmatter, a ``# title`` heading and the body."""
    head = frontmatter(
        type=type,
        title=title,
        description=description,
        resource=absolute_url(resource),
        **extra,
    )
    body = body.strip()
    return f"{head}\n# {title}\n" + (f"\n{body}\n" if body else "")


def lineage_rules(lineage):
    """The rules of ``lineage`` under a heading that names it, None without any."""
    if lineage is None or not lineage.rules:
        return None
    return f"## Rules of the lineage {lineage.name}\n\n{lineage.rules}"


def image_url(file):
    """The absolute URL of an image field's file, ``None`` without one."""
    return absolute_url(file.url) if file else None


def save_image(obj, image, *, field="image", copyright="", copyright_url=""):
    """Store ``image`` in ``obj.<field>`` and save only what changed.

    Resets the field's focal point to the centre and sets the matching
    copyright fields (``image_copyright`` for ``image``, ``backdrop_copyright``
    for ``backdrop_image``) where the model has them; elsewhere the copyright
    is ignored. The replaced file is left to ``clear_unused_images``.
    """
    names = {f.name for f in obj._meta.concrete_fields}
    prefix = field.removesuffix("_image")
    values = {f"{field}_focal_x": 50, f"{field}_focal_y": 50}
    values[f"{prefix}_copyright"] = copyright
    values[f"{prefix}_copyright_url"] = copyright_url
    values = {name: value for name, value in values.items() if name in names}
    for name, value in values.items():
        setattr(obj, name, value)
    checked = [name for name in values if "copyright" in name]
    obj.clean_fields(exclude=[name for name in names if name not in checked])
    getattr(obj, field).save(image.name, image, save=False)
    timestamps = [
        f.name for f in obj._meta.concrete_fields if getattr(f, "auto_now", False)
    ]
    obj.save(update_fields=[field, *values, *timestamps])


def _label(text):
    return str(text).replace("[", "\\[").replace("]", "\\]")


def bullet(entry):
    """``* [title](/path) - description``; just the title without a path."""
    line = (
        f"* [{_label(entry.title)}]({entry.path})" if entry.path else f"* {entry.title}"
    )
    if entry.description:
        line += f" - {' '.join(str(entry.description).split())}"
    return line


def index(title, sections, intro=""):
    """An index: a heading, an optional intro and one bullet list per section."""
    parts = [f"# {title}"]
    if intro:
        parts.append(intro.strip())
    for heading, entries in sections.items():
        lines = [bullet(entry) for entry in entries] or ["Nothing here yet."]
        parts.append(f"## {heading}\n\n" + "\n".join(lines))
    return "\n\n".join(parts) + "\n"


def assign(obj, fields, allowed, translated=()):
    """Set the whitelisted ``fields`` on ``obj`` and validate just those.

    ``allowed`` names the writable fields; a field in ``translated`` is written
    to ``<field>_<lang>`` in the active language. Unknown fields raise a
    ``ValidationError`` that lists the writable ones, values of the wrong JSON
    type one that names the expected type. The caller saves.
    """
    unknown = sorted(set(fields) - set(allowed))
    if unknown:
        raise ValidationError(
            f"unknown field '{unknown[0]}'; writable: {', '.join(allowed)}"
        )
    lang = translation.get_language()
    assigned = []
    for name, value in fields.items():
        attname = f"{name}_{lang}" if name in translated else name
        field = obj._meta.get_field(attname)
        check_type(name, field, value)
        check_choice(name, field, value)
        setattr(obj, attname, value)
        assigned.append(attname)
    others = [f.name for f in obj._meta.fields if f.name not in assigned]
    obj.clean_fields(exclude=others)


def check_range(name, value, minimum, maximum):
    """``value`` if it is an integer from ``minimum`` to ``maximum``.

    Anything else raises a ``ValidationError`` naming the range; integer
    fields need a maximum, as the database refuses large values with an error
    the LLM cannot read.
    """
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValidationError(f"{name}: expected an integer")
    if not minimum <= value <= maximum:
        raise ValidationError(f"{name}: must be from {minimum} to {maximum}")
    return value


def check_ranges(obj, fields, ranges):
    """``check_range`` for each ``{name: (minimum, maximum)}`` that ``fields`` set on ``obj``.

    ``None``, which clears a nullable field, passes.
    """
    for name, (minimum, maximum) in ranges.items():
        if name in fields and getattr(obj, name) is not None:
            check_range(name, getattr(obj, name), minimum, maximum)


# Django's clean_fields() would store ["a"] in a CharField as "['a']".
EXPECTED_TYPES = (
    (models.BooleanField, (bool,), "true or false"),
    (models.IntegerField, (int,), "an integer"),
    (models.CharField, (str,), "a string"),
    (models.TextField, (str,), "a string"),
)


def check_type(name, field, value):
    """Raise a ``ValidationError`` unless ``value`` has the JSON type ``field`` takes."""
    for field_class, types, expected in EXPECTED_TYPES:
        if not isinstance(field, field_class):
            continue
        if value is None and field.null:
            return
        if isinstance(value, bool) and bool not in types:
            raise ValidationError(f"{name}: expected {expected}")
        if not isinstance(value, types):
            raise ValidationError(f"{name}: expected {expected}")
        return


def check_choice(name, field, value):
    """Raise a ``ValidationError`` in English, naming the valid values,
    unless ``value`` is one of ``field``'s choices. What clears the field is
    offered too: "" for a text field that may be blank, null for another
    field that may be null (None passes on to Django's null check). Django's
    own message would be in the site's language."""
    if not field.choices or value is None:
        return
    text = isinstance(field, (models.CharField, models.TextField))
    valid = [key for key, _label in field.flatchoices if key != ""]
    if value in valid or (text and field.blank and value == ""):
        return
    options = [str(key) for key in valid]
    if text and field.blank:
        options.append('""')
    elif not text and field.null:
        options.append("null")
    listed = (
        f"{', '.join(options[:-1])}, or {options[-1]}"
        if len(options) > 1
        else options[0]
    )
    raise ValidationError(f"{name}: must be one of {listed}")


def link(name, **kwargs):
    """The bundle path of route ``name``."""
    return reverse(name, kwargs=kwargs, urlconf=PATHS_URLCONF)


def searcher(fn):
    """Register ``fn(ctx, query) -> Iterable[Entry]`` for the ``search`` tool.

    A searcher yields its results in relevance order, name or title matches
    before text matches. The core takes the searchers in turn, one result
    each, keeps those inside the requested path and stops at 30, so no kind
    crowds out the others. It does not check permissions: a searcher may only
    return documents ``ctx.user`` may read.
    """
    SEARCHERS.append(fn)
    return fn


def participated_campaigns(user):
    """Campaigns ``user`` runs or plays a character in."""
    from apps.campaigns.models import Campaign

    return Campaign.objects.filter(
        Q(created_by=user) | Q(character__created_by=user)
    ).distinct()
