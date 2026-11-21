"""What the campaign page shows of content warnings and lines and veils, per viewer.

``campaign_widget_context`` builds the context of
``content_warnings/campaign/_widget.html`` for one user, from the functions
of ``lists`` and ``limits`` only:

- everyone who may see the campaign: its content warnings (``warnings``);
- its game master, outside the player preview: the editor
  (``add_groups``, ``own_topics``);
- every participant, the game master too: their own lines and veils
  (``mark_groups``) and the combined list of the group (``lines``, ``veils``).

The viewer's own marks appear only in the response to that viewer, and the
combined list holds no names and no counts. Visitors of a public campaign,
invite holders and staff who take no part get the content warnings only.
"""

from dataclasses import dataclass, field

from django.utils.translation import gettext_lazy as _

from apps.content_warnings import limits, lists
from apps.content_warnings.models import CampaignTopic, ContentWarning


@dataclass
class Topic:
    """A catalogue topic or own topic as the widget offers it: its form
    ``value`` (``lists.target_value``) and, in the lines and veils choice,
    the viewer's own ``level``."""

    target: object
    level: str | None = None
    # A rejected rename: the message and the name as typed.
    error: str = ""
    typed: str = ""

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


@dataclass
class Group:
    """A titled group of topics; ``key`` is a stable hook for templates."""

    key: str
    title: str
    topics: list = field(default_factory=list)

    # Unfolded: the viewer marked a topic of it or just changed one.
    is_open: bool = False


def _key(target):
    return lists.target_value(target)


def catalogue_groups(catalogue, exclude=(), level_of=None):
    """The catalogue as groups: the common topics first, then the others by
    category, each topic once; topics whose value is in ``exclude`` are left
    out and empty groups dropped. ``catalogue`` is the list of all
    ``ContentWarning`` with their categories, in catalogue order."""
    exclude = set(exclude)
    level_of = level_of or (lambda target: None)
    common = Group("common", _("Common topics"))
    by_category = {}
    for warning in catalogue:
        if _key(warning) in exclude:
            continue
        topic = Topic(warning, level=level_of(warning))
        if warning.is_common:
            common.topics.append(topic)
            continue
        group = by_category.get(warning.category_id)
        if group is None:
            group = by_category[warning.category_id] = Group(
                f"category-{warning.category.identifier}", warning.category.name
            )
        group.topics.append(topic)
    return [group for group in (common, *by_category.values()) if group.topics]


def campaign_widget_context(
    campaign, user, *, as_player=False, errors=None, opened=None, acted=None
):
    """The context of the campaign widget for ``user``.

    ``as_player`` is the game master's player preview: it hides the editor
    and shows what a player sees, with the game master's own marks as their
    own. ``errors`` holds the rejected input of the last request:
    ``{"warning_topic" | "limit_topic": (message, typed)}`` or
    ``{"rename": (value, message, typed)}``. After a change, ``opened``
    (``"editor"`` or ``"choice"``) and ``acted`` (the form value of the topic
    changed) keep the part and the group the user worked in unfolded.
    """
    errors = errors or {}
    entries = lists.campaign_warnings(campaign)
    may_edit = campaign.may_edit(user) and not as_player
    may_mark = limits.may_mark(campaign, user)
    context = {
        "campaign": campaign,
        "warnings": [Topic(entry.target) for entry in entries],
        "may_edit": may_edit,
        "may_mark": may_mark,
        "as_player": as_player,
        "opened": opened,
        "preview_query": "?as_player=1" if as_player else "",
        "warning_topic_error": errors.get("warning_topic"),
        "limit_topic_error": errors.get("limit_topic"),
    }
    if not (may_edit or may_mark):
        return context

    catalogue = list(ContentWarning.objects.select_related("category"))
    topics = list(lists.campaign_topics(campaign))
    listed = [entry.target for entry in entries]
    listed_keys = {_key(target) for target in listed}

    if may_edit:
        context["add_groups"] = catalogue_groups(catalogue, exclude=listed_keys)
        rename = errors.get("rename")
        own_topics = [Topic(topic) for topic in topics]
        for topic in own_topics:
            if rename and rename[0] == topic.value:
                topic.error, topic.typed = rename[1], rename[2]
        context["own_topics"] = own_topics

    if may_mark:
        own = limits.own_limits(campaign, user)
        first = [
            Group(
                "campaign",
                _("Content warnings of this campaign"),
                [Topic(target, level=own.level_of(target)) for target in listed],
            ),
            Group(
                "own",
                _("Topics added in this campaign"),
                [
                    Topic(topic, level=own.level_of(topic))
                    for topic in topics
                    if _key(topic) not in listed_keys
                ],
            ),
        ]
        groups = [group for group in first if group.topics] + (
            catalogue_groups(catalogue, exclude=listed_keys, level_of=own.level_of)
        )
        for group in groups:
            group.is_open = any(
                topic.level or topic.value == acted for topic in group.topics
            )
        context["mark_groups"] = groups
        combined = limits.combined_limits(campaign, user)
        context["lines"] = [entry for entry in combined if entry.is_line]
        context["veils"] = [entry for entry in combined if not entry.is_line]
    return context
