"""WrapUp chapter about what the user created: homebrew, wiki pages, plots, forum posts, table objects."""

from dataclasses import dataclass
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.exceptions import FieldDoesNotExist
from django.db.models import Count, F, Q, Subquery
from django.db.models.functions import Coalesce
from django.utils.formats import number_format
from django.utils.translation import ngettext_lazy
from taflor_server import api

from apps.armory.models import Item, RiotGear, Weapon
from apps.body_modifications.models import BodyModification
from apps.forum.models import Post, Thread
from apps.magic.models import BaseSpell
from apps.pantheon.models import Entity
from apps.plots.models import STUB_PLOT_MARKER, Plot
from apps.potions.models import Recipe
from apps.rules.models import Foe, Lineage, Template
from apps.table_phasesix import bridge
from apps.worlds.models import WikiPage, WikiPageImage

#: Counted models by line key, in display order. Accepted homebrew (no longer
#: ``is_homebrew``) still counts: the user wrote it. Copies (``copied_from``:
#: plot lore a campaign adopted, campaign homebrew a master took over) don't.
CREATOR_MODELS = (
    ("homebrew_lineage", Lineage),
    ("homebrew_template", Template),
    ("homebrew_foe", Foe),
    ("homebrew_spell", BaseSpell),
    ("homebrew_item", Item),
    ("homebrew_weapon", Weapon),
    ("homebrew_riot_gear", RiotGear),
    ("homebrew_entity", Entity),
    ("homebrew_recipe", Recipe),
    ("homebrew_body_modification", BodyModification),
    ("wiki_page", WikiPage),
    ("wiki_image", WikiPageImage),
    ("plot", Plot),
    ("forum_thread", Thread),
    ("forum_post", Post),
)

#: Objects of a counted model the user did not write although ``created_by``
#: names them: a stub plot made for a campaign without one
#: (``Plot.objects.create_stub``), a campaign's copy of an adopted plot
#: (``cloned_from``) and the published master of a plot the user already has
#: (``Plot.make_master``: no campaign, no ``cloned_from``, ``homebrew_campaign``
#: names the source).
CREATOR_EXCLUDES = {
    "plot": Q(gm_description=STUB_PLOT_MARKER)
    | Q(cloned_from__isnull=False)
    | Q(campaign__isnull=True, homebrew_campaign__isnull=False),
}

#: Table objects created this soon after their table came with it: the default
#: layout (``PhaseSixHost.table_created``) or a copy of a plot's table
#: (``clone_table``), not placed by the user.
TABLE_SEED_WINDOW = timedelta(seconds=60)

#: Table object kinds worth a line, in display order (measurements are not creations).
TABLE_OBJECT_KINDS = (
    api.KIND_MAP,
    api.KIND_TOKEN,
    api.KIND_IMAGE,
    api.KIND_PROP,
    api.KIND_PATH,
    api.KIND_NOTE,
    api.KIND_AUDIO,
    api.KIND_VIDEO,
)

#: Keys whose count makes the user a Worldbuilder.
WORLDBUILDING_KEYS = frozenset(
    key for key, _model in CREATOR_MODELS if key.startswith("homebrew_")
) | {"wiki_page"}

CREATOR_TEXTS = {
    "homebrew_lineage": ngettext_lazy(
        "%(count)s homebrew lineage", "%(count)s homebrew lineages", "number"
    ),
    "homebrew_template": ngettext_lazy(
        "%(count)s homebrew template", "%(count)s homebrew templates", "number"
    ),
    "homebrew_foe": ngettext_lazy(
        "%(count)s homebrew foe", "%(count)s homebrew foes", "number"
    ),
    "homebrew_spell": ngettext_lazy(
        "%(count)s homebrew spell", "%(count)s homebrew spells", "number"
    ),
    "homebrew_item": ngettext_lazy(
        "%(count)s homebrew item", "%(count)s homebrew items", "number"
    ),
    "homebrew_weapon": ngettext_lazy(
        "%(count)s homebrew weapon", "%(count)s homebrew weapons", "number"
    ),
    "homebrew_riot_gear": ngettext_lazy(
        "%(count)s piece of homebrew riot gear",
        "%(count)s pieces of homebrew riot gear",
        "number",
    ),
    "homebrew_entity": ngettext_lazy(
        "%(count)s homebrew entity", "%(count)s homebrew entities", "number"
    ),
    "homebrew_recipe": ngettext_lazy(
        "%(count)s homebrew recipe", "%(count)s homebrew recipes", "number"
    ),
    "homebrew_body_modification": ngettext_lazy(
        "%(count)s homebrew body modification",
        "%(count)s homebrew body modifications",
        "number",
    ),
    "wiki_page": ngettext_lazy(
        "%(count)s wiki page written", "%(count)s wiki pages written", "number"
    ),
    "wiki_image": ngettext_lazy(
        "%(count)s wiki image uploaded", "%(count)s wiki images uploaded", "number"
    ),
    "plot": ngettext_lazy(
        "%(count)s plot written", "%(count)s plots written", "number"
    ),
    "forum_thread": ngettext_lazy(
        "%(count)s forum thread started", "%(count)s forum threads started", "number"
    ),
    "forum_post": ngettext_lazy(
        "%(count)s forum post", "%(count)s forum posts", "number"
    ),
    f"table_object:{api.KIND_MAP}": ngettext_lazy(
        "%(count)s map laid out on the table",
        "%(count)s maps laid out on the table",
        "number",
    ),
    f"table_object:{api.KIND_TOKEN}": ngettext_lazy(
        "%(count)s token placed on the table",
        "%(count)s tokens placed on the table",
        "number",
    ),
    f"table_object:{api.KIND_IMAGE}": ngettext_lazy(
        "%(count)s image shown on the table",
        "%(count)s images shown on the table",
        "number",
    ),
    f"table_object:{api.KIND_PROP}": ngettext_lazy(
        "%(count)s prop placed on the table",
        "%(count)s props placed on the table",
        "number",
    ),
    f"table_object:{api.KIND_PATH}": ngettext_lazy(
        "%(count)s path drawn on the table",
        "%(count)s paths drawn on the table",
        "number",
    ),
    f"table_object:{api.KIND_NOTE}": ngettext_lazy(
        "%(count)s note pinned to the table",
        "%(count)s notes pinned to the table",
        "number",
    ),
    f"table_object:{api.KIND_AUDIO}": ngettext_lazy(
        "%(count)s sound played at the table",
        "%(count)s sounds played at the table",
        "number",
    ),
    f"table_object:{api.KIND_VIDEO}": ngettext_lazy(
        "%(count)s video shown on the table",
        "%(count)s videos shown on the table",
        "number",
    ),
}


@dataclass
class CreatorLine:
    key: str
    count: int

    @property
    def text(self):
        # "number" picks the plural form, "count" is the grouped figure shown.
        return CREATOR_TEXTS[self.key] % {
            "number": self.count,
            "count": number_format(self.count, force_grouping=True),
        }


@dataclass
class Creator:
    lines: list[CreatorLine]

    def count(self, keys):
        """Sum of the counts of the lines with one of ``keys``."""
        return sum(line.count for line in self.lines if line.key in keys)


def _is_copyable(model):
    """Whether ``model`` records copies in ``copied_from`` (``HomebrewModel``)."""
    try:
        return model._meta.get_field("copied_from").is_relation
    except FieldDoesNotExist:
        return False


def _created_count(key, model, user, start, end):
    """Scalar subquery: objects of ``model`` the user created in ``[start, end)``."""
    objects = model.objects.filter(
        created_by=user, created_at__gte=start, created_at__lt=end
    )
    if key in CREATOR_EXCLUDES:
        objects = objects.exclude(CREATOR_EXCLUDES[key])
    if _is_copyable(model):
        objects = objects.filter(copied_from__isnull=True)
    return Coalesce(
        Subquery(
            objects.order_by()
            .values("created_by")
            .annotate(count=Count("pk"))
            .values("count")
        ),
        0,
    )


def creator(user, start, end):
    """What the user created in ``[start, end)``; None when nothing.

    Two queries: one with a count subquery per model (aliases are prefixed so
    they don't clash with reverse relations of ``User``), one for table objects
    by kind.
    """
    counts = (
        get_user_model()
        .objects.filter(pk=user.pk)
        .values(
            **{
                f"wrapup_{key}": _created_count(key, model, user, start, end)
                for key, model in CREATOR_MODELS
            }
        )
        .get()
    )
    # TODO(SW-host): ``TableObject.created_by``/``created_at`` and ``Table.created_at`` are
    # no stable read fields (api.md); ask Taflor.
    by_kind = dict(
        bridge.object_model()
        .objects.filter(
            created_by=user,
            created_at__gte=start,
            created_at__lt=end,
            kind__in=TABLE_OBJECT_KINDS,
        )
        .filter(created_at__gte=F("table__created_at") + TABLE_SEED_WINDOW)
        .order_by()
        .values("kind")
        .annotate(count=Count("pk"))
        .values_list("kind", "count")
    )
    lines = [
        CreatorLine(key, counts[f"wrapup_{key}"]) for key, _model in CREATOR_MODELS
    ]
    lines += [
        CreatorLine(f"table_object:{kind}", by_kind.get(kind, 0))
        for kind in TABLE_OBJECT_KINDS
    ]
    lines = [line for line in lines if line.count]
    return Creator(lines=lines) if lines else None
