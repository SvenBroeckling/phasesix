"""WrapUp chapter about what the user created: homebrew, wiki pages, plots, forum posts, table objects."""

from dataclasses import dataclass

from django.contrib.auth import get_user_model
from django.db.models import Count, Subquery
from django.db.models.functions import Coalesce
from django.utils.translation import ngettext_lazy

from apps.armory.models import Item, RiotGear, Weapon
from apps.body_modifications.models import BodyModification
from apps.forum.models import Post, Thread
from apps.magic.models import BaseSpell
from apps.pantheon.models import Entity
from apps.plots.models import Plot
from apps.potions.models import Recipe
from apps.rules.models import Foe, Lineage, Template
from apps.table.models import TableObject
from apps.worlds.models import WikiPage, WikiPageImage

#: Counted models by line key, in display order. Accepted homebrew (no longer
#: ``is_homebrew``) still counts: the user wrote it.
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

#: Table object kinds worth a line, in display order (measurements are not creations).
TABLE_OBJECT_KINDS = (
    TableObject.KIND_MAP,
    TableObject.KIND_TOKEN,
    TableObject.KIND_IMAGE,
    TableObject.KIND_PROP,
    TableObject.KIND_PATH,
    TableObject.KIND_NOTE,
    TableObject.KIND_AUDIO,
    TableObject.KIND_VIDEO,
)

#: Keys whose count makes the user a Worldbuilder.
WORLDBUILDING_KEYS = frozenset(
    key for key, _model in CREATOR_MODELS if key.startswith("homebrew_")
) | {"wiki_page"}

CREATOR_TEXTS = {
    "homebrew_lineage": ngettext_lazy(
        "%(count)s homebrew lineage", "%(count)s homebrew lineages", "count"
    ),
    "homebrew_template": ngettext_lazy(
        "%(count)s homebrew template", "%(count)s homebrew templates", "count"
    ),
    "homebrew_foe": ngettext_lazy(
        "%(count)s homebrew foe", "%(count)s homebrew foes", "count"
    ),
    "homebrew_spell": ngettext_lazy(
        "%(count)s homebrew spell", "%(count)s homebrew spells", "count"
    ),
    "homebrew_item": ngettext_lazy(
        "%(count)s homebrew item", "%(count)s homebrew items", "count"
    ),
    "homebrew_weapon": ngettext_lazy(
        "%(count)s homebrew weapon", "%(count)s homebrew weapons", "count"
    ),
    "homebrew_riot_gear": ngettext_lazy(
        "%(count)s piece of homebrew riot gear",
        "%(count)s pieces of homebrew riot gear",
        "count",
    ),
    "homebrew_entity": ngettext_lazy(
        "%(count)s homebrew entity", "%(count)s homebrew entities", "count"
    ),
    "homebrew_recipe": ngettext_lazy(
        "%(count)s homebrew recipe", "%(count)s homebrew recipes", "count"
    ),
    "homebrew_body_modification": ngettext_lazy(
        "%(count)s homebrew body modification",
        "%(count)s homebrew body modifications",
        "count",
    ),
    "wiki_page": ngettext_lazy(
        "%(count)s wiki page written", "%(count)s wiki pages written", "count"
    ),
    "wiki_image": ngettext_lazy(
        "%(count)s wiki image uploaded", "%(count)s wiki images uploaded", "count"
    ),
    "plot": ngettext_lazy("%(count)s plot written", "%(count)s plots written", "count"),
    "forum_thread": ngettext_lazy(
        "%(count)s forum thread started", "%(count)s forum threads started", "count"
    ),
    "forum_post": ngettext_lazy(
        "%(count)s forum post", "%(count)s forum posts", "count"
    ),
    f"table_object:{TableObject.KIND_MAP}": ngettext_lazy(
        "%(count)s map laid out on the table",
        "%(count)s maps laid out on the table",
        "count",
    ),
    f"table_object:{TableObject.KIND_TOKEN}": ngettext_lazy(
        "%(count)s token placed on the table",
        "%(count)s tokens placed on the table",
        "count",
    ),
    f"table_object:{TableObject.KIND_IMAGE}": ngettext_lazy(
        "%(count)s image shown on the table",
        "%(count)s images shown on the table",
        "count",
    ),
    f"table_object:{TableObject.KIND_PROP}": ngettext_lazy(
        "%(count)s prop placed on the table",
        "%(count)s props placed on the table",
        "count",
    ),
    f"table_object:{TableObject.KIND_PATH}": ngettext_lazy(
        "%(count)s path drawn on the table",
        "%(count)s paths drawn on the table",
        "count",
    ),
    f"table_object:{TableObject.KIND_NOTE}": ngettext_lazy(
        "%(count)s note pinned to the table",
        "%(count)s notes pinned to the table",
        "count",
    ),
    f"table_object:{TableObject.KIND_AUDIO}": ngettext_lazy(
        "%(count)s sound played at the table",
        "%(count)s sounds played at the table",
        "count",
    ),
    f"table_object:{TableObject.KIND_VIDEO}": ngettext_lazy(
        "%(count)s video shown on the table",
        "%(count)s videos shown on the table",
        "count",
    ),
}


@dataclass
class CreatorLine:
    key: str
    count: int

    @property
    def text(self):
        return CREATOR_TEXTS[self.key] % {"count": self.count}


@dataclass
class Creator:
    lines: list[CreatorLine]

    def count(self, keys):
        """Sum of the counts of the lines with one of ``keys``."""
        return sum(line.count for line in self.lines if line.key in keys)


def _created_count(model, user, start, end):
    """Scalar subquery: objects of ``model`` the user created in ``[start, end)``."""
    return Coalesce(
        Subquery(
            model.objects.filter(
                created_by=user, created_at__gte=start, created_at__lt=end
            )
            .order_by()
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
                f"wrapup_{key}": _created_count(model, user, start, end)
                for key, model in CREATOR_MODELS
            }
        )
        .get()
    )
    by_kind = dict(
        TableObject.objects.filter(
            created_by=user,
            created_at__gte=start,
            created_at__lt=end,
            kind__in=TABLE_OBJECT_KINDS,
        )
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
