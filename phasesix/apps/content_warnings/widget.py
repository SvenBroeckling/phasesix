"""What the campaign page shows of content warnings and lines and veils, per viewer.

``CampaignWidget`` holds what one user sees of one campaign, from the
functions of ``lists`` and ``limits`` only:

- everyone who may see the campaign: its content warnings (``warnings``);
- its game master, outside the player preview: the editor (``own_topics``,
  and on demand the catalogue to add from, ``add_groups``);
- every participant, the game master too: their own marks (``own_marks``),
  the combined list of the group (``lines``, ``veils``) and, on demand, one
  group of topics to mark at a time (``group_topics``).

The page first gets only what shows at once; the topic groups and the GM's
catalogue load when they are opened, and a change answers with the parts it
changed (``content_warnings.views``). The viewer's own marks appear only in
responses to that viewer, and the combined list holds no names and no
counts. Visitors of a public campaign, invite holders and staff who take no
part get the content warnings only.
"""

from dataclasses import dataclass, field
from functools import cached_property

from django.db.models import Count, Q
from django.utils.translation import gettext
from django.utils.translation import gettext_lazy as _

from apps.content_warnings import limits, lists
from apps.content_warnings.models import (
    CampaignTopic,
    ContentWarning,
    ContentWarningCategory,
)

CAMPAIGN = "campaign"
OWN = "own"
COMMON = "common"
CATEGORY = "category-"


@dataclass
class Topic:
    """A catalogue topic or own topic as the widget offers it: its form
    ``value`` (``lists.target_value``), the ``group`` it is shown in and, in
    the lines and veils choice, the viewer's own ``level``."""

    target: object
    level: str | None = None
    group: str = ""
    # A rejected rename: the message and the name as typed.
    error: str = ""
    typed: str = ""
    # The control of this topic that gets the focus after a change ("up",
    # "down", "remove", "delete", "none", "line", "veil"), or "".
    focus: str = ""

    @property
    def value(self):
        return lists.target_value(self.target)

    @property
    def dom_key(self):
        """``value`` usable in an element id."""
        return self.value.replace(":", "-")

    @property
    def name(self):
        return self.target.name

    @property
    def description(self):
        return self.target.description if self.is_catalogue else ""

    @property
    def is_catalogue(self):
        return isinstance(self.target, ContentWarning)

    @property
    def is_own(self):
        return isinstance(self.target, CampaignTopic)

    @property
    def delete_confirmation(self):
        """The question before deleting an own topic, as plain text: the
        template escapes it whole, so quotes in a translation or in the name
        cannot break the attribute it goes into."""
        return gettext(
            "Delete the topic %(name)s with everyone's lines and veils on it?"
        ) % {"name": self.name}


@dataclass
class Group:
    """A titled group of topics; ``key`` is a stable hook for templates and
    the lazy loading URL."""

    key: str
    title: str
    topics: list = field(default_factory=list)


def _key(target):
    return lists.target_value(target)


def catalogue_groups(catalogue, exclude=()):
    """The catalogue as groups: the common topics first, then the others by
    category, each topic once; topics whose value is in ``exclude`` are left
    out and empty groups dropped. ``catalogue`` is the list of all
    ``ContentWarning`` with their categories, in catalogue order."""
    exclude = set(exclude)
    common = Group(COMMON, _("Common topics"))
    by_category = {}
    for warning in catalogue:
        if _key(warning) in exclude:
            continue
        topic = Topic(warning)
        if warning.is_common:
            common.topics.append(topic)
            continue
        group = by_category.get(warning.category_id)
        if group is None:
            group = by_category[warning.category_id] = Group(
                f"{CATEGORY}{warning.category.identifier}", warning.category.name
            )
        group.topics.append(topic)
    return [group for group in (common, *by_category.values()) if group.topics]


class UnknownGroup(KeyError):
    """No group of the lines and veils choice has this key."""


class CampaignWidget:
    """What ``user`` sees of the campaign's content warnings and lines and
    veils; every part is computed when a template first asks for it.

    ``as_player`` is the game master's player preview: no editor, and the
    game master's own marks shown as their own. ``loaded`` are the keys of
    the parts the page has loaded on demand (the topic groups,
    ``"add-list"``), so a change updates them and nothing else. A change
    sets ``focus`` (``(value, control)`` of the topic control that gets the
    focus, see ``Topic.focus``), ``focus_id`` (another control by its role:
    ``"add-topic"``, ``"add-limit"``) and ``errors``:
    ``{"warning_topic" | "limit_topic": (message, typed)}`` or
    ``{"rename": (value, message, typed)}``.
    """

    def __init__(self, campaign, user, *, as_player=False, loaded=()):
        self.campaign = campaign
        self.user = user
        self.as_player = as_player
        self.may_edit = campaign.may_edit(user) and not as_player
        self.viewer = limits.Viewer(campaign, user)
        self.may_mark = self.viewer.may_mark
        self.loaded = set(loaded)
        self.focus = None
        self.focus_id = ""
        self.errors = {}

    def forget(self):
        """Drop what was read so far, after a change."""
        for name in [
            n for n, v in vars(type(self)).items() if isinstance(v, cached_property)
        ]:
            self.__dict__.pop(name, None)

    @property
    def preview_query(self):
        return "?as_player=1" if self.as_player else ""

    # Content warnings

    @cached_property
    def entries(self):
        return lists.campaign_warnings(self.campaign)

    @cached_property
    def listed(self):
        """The campaign's content warnings (targets) in order."""
        return [entry.target for entry in self.entries]

    @cached_property
    def listed_keys(self):
        return {_key(target) for target in self.listed}

    def _focused(self, topics):
        if self.focus:
            for topic in topics:
                if topic.value == self.focus[0]:
                    topic.focus = self.focus[1]
        return topics

    @cached_property
    def warnings(self):
        return self._focused([Topic(target) for target in self.listed])

    # The game master's editor

    @cached_property
    def topics(self):
        """The campaign's own topics, by name."""
        return list(lists.campaign_topics(self.campaign))

    @cached_property
    def own_topics(self):
        rename = self.errors.get("rename")
        own_topics = [Topic(topic) for topic in self.topics]
        for topic in own_topics:
            if rename and rename[0] == topic.value:
                topic.error, topic.typed = rename[1], rename[2]
        return self._focused(own_topics)

    @cached_property
    def add_groups(self):
        """The catalogue to add from, without the campaign's warnings."""
        return catalogue_groups(
            ContentWarning.objects.select_related("category"),
            exclude=self.listed_keys,
        )

    # Lines and veils

    @cached_property
    def own(self):
        return self.viewer.own()

    @cached_property
    def combined(self):
        return self.viewer.combined()

    @property
    def lines(self):
        return [entry for entry in self.combined if entry.is_line]

    @property
    def veils(self):
        return [entry for entry in self.combined if not entry.is_line]

    @cached_property
    def own_marks(self):
        """The viewer's own marks as topics: catalogue order, then own
        topics by name."""
        warnings = ContentWarning.objects.filter(pk__in=self.own.warnings)
        topics = CampaignTopic.objects.filter(
            pk__in=self.own.topics, campaign=self.campaign
        )
        return [self.topic(target) for target in [*warnings, *topics]]

    def topic(self, target, group=""):
        return Topic(target, level=self.own.level_of(target), group=group)

    @cached_property
    def mark_groups(self):
        """The groups of the lines and veils choice, without their topics:
        the campaign's content warnings, its own topics, the common topics,
        then the other topics by category."""
        groups = [
            Group(CAMPAIGN, _("Content warnings of this campaign")),
            Group(OWN, _("Topics added in this campaign")),
        ]
        if ContentWarning.objects.common().exists():
            groups.append(Group(COMMON, _("Common topics")))
        # Meta.ordering does not apply to a grouped query: order explicitly.
        categories = (
            ContentWarningCategory.objects.annotate(
                rest=Count("warnings", filter=Q(warnings__is_common=False))
            )
            .filter(rest__gt=0)
            .order_by("ordering", "pk")
        )
        groups += [
            Group(f"{CATEGORY}{category.identifier}", category.name)
            for category in categories
        ]
        return groups

    def group(self, key):
        """The group ``key`` with its topics; ``UnknownGroup`` if there is none.

        A catalogue topic shows in the common topics or in its category,
        and also among the campaign's content warnings if it is one. An own
        topic shows among the content warnings if it is one, else among the
        campaign's own topics.
        """
        if key == CAMPAIGN:
            targets = self.listed
            title = _("Content warnings of this campaign")
        elif key == OWN:
            targets = [t for t in self.topics if _key(t) not in self.listed_keys]
            title = _("Topics added in this campaign")
        elif key == COMMON:
            targets = list(ContentWarning.objects.common())
            title = _("Common topics")
        elif key.startswith(CATEGORY):
            category = ContentWarningCategory.objects.filter(
                identifier=key.removeprefix(CATEGORY)
            ).first()
            if category is None:
                raise UnknownGroup(key)
            targets = list(category.warnings.filter(is_common=False))
            title = category.name
        else:
            raise UnknownGroup(key)
        topics = [self.topic(target, key) for target in targets]
        return Group(key, title, self._focused(topics))

    def groups_of(self, target):
        """The keys of the groups ``target`` shows in."""
        keys = []
        if _key(target) in self.listed_keys:
            keys.append(CAMPAIGN)
        if isinstance(target, ContentWarning):
            if target.is_common:
                keys.append(COMMON)
            else:
                keys.append(f"{CATEGORY}{target.category.identifier}")
        elif CAMPAIGN not in keys:
            keys.append(OWN)
        return keys

    def context(self, **extra):
        """The template context; templates read the parts from ``widget``."""
        return {
            "widget": self,
            "campaign": self.campaign,
            "may_edit": self.may_edit,
            "may_mark": self.may_mark,
            "as_player": self.as_player,
            "preview_query": self.preview_query,
            "focus_id": self.focus_id,
            "warning_topic_error": self.errors.get("warning_topic"),
            "limit_topic_error": self.errors.get("limit_topic"),
            **extra,
        }
