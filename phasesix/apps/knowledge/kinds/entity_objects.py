"""Gods and other entities of the pantheon as documents (``/entities/<id>.md``)
with their canon lists per extension, on the shared ``rules_objects`` spec:
their category, alignment (good, neutral or evil; good and evil are opposed)
and description. Characters choose one as their deity (``Character.entity``);
there are no homebrew lists, a homebrew entity is read through its document.
"""

from apps.knowledge.kinds.rules_objects import (
    ObjectDoc,
    ObjectSpec,
    canon_list_patterns,
    everything,
    object_patterns,
    object_searcher,
)
from apps.pantheon.models import ALIGNMENT_CHOICES, Entity, EntityCategory

ENTITY = ObjectSpec(
    key="entity",
    segment="entities",
    model=Entity,
    singular="entity",
    plural="entities",
    fields={
        "name": "The entity's name.",
        "short_name": "An optional short name for selections.",
        "description": "Who or what it is, as Markdown. While it is empty, the entity "
        "shows the opening of its wiki page (frontmatter inherited).",
        "category": "The entity category, by name or id.",
        "alignment": (
            "good, neutral or evil, by code or name; good and evil are opposed."
        ),
        "ordering": "Its place in lists, -10000 to 10000.",
    },
    translated=("name", "short_name", "description"),
    choices={"category": everything(EntityCategory)},
    codes={"alignment": ALIGNMENT_CHOICES},
    ranges={"ordering": (-10000, 10000)},
    required=("name", "category"),
    category="category",
    category_key="entity_category",
    values=lambda entity: {
        "alignment": f"{entity.get_alignment_display()} ({entity.alignment})",
        "short name": entity.short_name or None,
    },
    related=("category",),
)


class EntityDoc(ObjectDoc):
    spec = ENTITY


search_entities = object_searcher(ENTITY)

patterns = [
    *object_patterns(ENTITY, EntityDoc),
    *canon_list_patterns(ENTITY),
]
