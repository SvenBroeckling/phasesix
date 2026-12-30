"""The content warnings of master plots and campaigns, and a campaign's own topics.

Content warnings are public wherever their plot or campaign is visible, so
nothing here deals with users. Permissions (the game master edits a
campaign's list, staff a master's) are the views' business.

An *entry* is a ``PlotContentWarning`` or a ``CampaignContentWarning``; its
``target`` is the ``ContentWarning`` or ``CampaignTopic`` it names, ``name``
the target's name. Functions that take a *target* take either kind; forms
carry it as an opaque value (``target_value``, ``target_from_value``).

A campaign's list is changed whole (``set_campaign_warnings``), one topic at
a time (``add_campaign_warning``, ``add_campaign_topic``,
``remove_campaign_warning``) or reordered (``move_campaign_warning``,
``order_campaign_warnings``). Own topics have a name check
(``normalize_topic_name``: trimmed, not digits only), a cap
(``OWN_TOPICS_LIMIT``) and the game master's ``rename_topic`` and
``remove_topic``.

Every function that writes takes a row lock on the campaign first
(``lock_campaign``), so two saves of the same campaign's lists, or a mark
and the pruning of its topic, run one after the other. Callers never need to
lock themselves.
"""

import uuid
from dataclasses import dataclass

from cachalot.api import invalidate
from django.apps import apps
from django.core.exceptions import ValidationError
from django.db import models, transaction
from django.utils.translation import gettext_lazy as _

from apps.content_warnings.models import (
    DIGITS_ONLY_MESSAGE,
    TOPIC_NAME_MAX_LENGTH,
    CampaignContentWarning,
    CampaignTopic,
    ContentWarning,
    Limit,
    PlotContentWarning,
    catalogue_name_q,
    is_digits,
)

ENTRIES = "content_warning_entries"
# Most own topics a campaign can have (``get_or_add_topic``): enough for any
# group, and a stop to a flood of topics.
OWN_TOPICS_LIMIT = 50


def lock_campaign(campaign_id):
    """Lock the campaign's row until the transaction ends (call it inside
    ``transaction.atomic``).

    What the callers read of the lists afterwards comes from the database: the
    cache (django-cachalot) may still hold the lists as they were before the
    change this waited for, as the other process clears it only after its
    COMMIT. Inside a transaction ``invalidate`` counts for this transaction
    at once and for the others on commit."""
    Campaign = apps.get_model("campaigns", "Campaign")
    list(
        Campaign.objects.select_for_update()
        .filter(pk=campaign_id)
        .values_list("pk", flat=True)
    )
    invalidate(CampaignTopic, CampaignContentWarning, Limit)


# Form values


def target_value(target):
    """The form value of a catalogue topic or own topic: ``"warning:<pk>"``
    or ``"topic:<uuid>"``. Own topics have random keys, so the value tells
    nothing about when the topic was added."""
    kind, pk = _key(target)
    return f"{kind}:{pk}"


def target_from_value(campaign, value):
    """The topic a form value (``target_value``) names, for ``campaign``.

    Raises ``ValueError`` for a malformed value, an unknown topic and an own
    topic of another campaign, so a view answers all three alike (400 or
    404) and never acts on another campaign's topic.
    """
    kind, _sep, key = str(value or "").partition(":")
    try:
        if kind == "warning":
            return ContentWarning.objects.get(pk=int(key))
        if kind == "topic":
            return CampaignTopic.objects.get(pk=uuid.UUID(key), campaign=campaign)
    except (ValueError, ContentWarning.DoesNotExist, CampaignTopic.DoesNotExist):
        pass
    raise ValueError(f"No topic of this campaign: {value!r}")


# Own topics


def normalize_topic_name(name):
    """``name`` trimmed, with single spaces inside.

    Raises ``ValidationError`` for an empty name, for one longer than
    ``TOPIC_NAME_MAX_LENGTH`` and for one of digits only: the MCP documents
    read digits as a catalogue id, so an own topic "12" would turn into
    catalogue topic 12 when a client writes back what it read.
    """
    name = " ".join(str(name or "").split())
    if not name:
        raise ValidationError(_("Enter a topic."), code="required")
    if is_digits(name):
        raise ValidationError(DIGITS_ONLY_MESSAGE, code="digits")
    if len(name) > TOPIC_NAME_MAX_LENGTH:
        raise ValidationError(
            _("Keep the topic to %(limit)d characters."),
            code="max_length",
            params={"limit": TOPIC_NAME_MAX_LENGTH},
        )
    return name


def _catalogue_named(name):
    """The catalogue topic called ``name`` in any language, ignoring case.

    Names are unique (``ContentWarning.clean`` and its constraints); should
    two topics share one anyway, the first in catalogue order wins.
    """
    return ContentWarning.objects.filter(catalogue_name_q([name])).first()


def get_or_add_topic(campaign, name):
    """The topic called ``name`` for ``campaign``, added as an own topic if
    it is new.

    The name is normalised (``normalize_topic_name``, which may raise
    ``ValidationError``). A catalogue topic of that name in any language
    wins, then an own topic of the campaign with that name, ignoring case;
    only otherwise a new ``CampaignTopic`` is created. So two people typing
    "Spiders" and "spiders" end up on the same topic, the catalogue's. A
    campaign has at most ``OWN_TOPICS_LIMIT`` own topics: a new one beyond
    that raises ``ValidationError``.
    """
    name = normalize_topic_name(name)
    warning = _catalogue_named(name)
    if warning is not None:
        return warning
    with transaction.atomic():
        lock_campaign(campaign.pk)
        topics = CampaignTopic.objects.filter(campaign=campaign)
        topic = topics.filter(name__iexact=name).first()
        if topic is None:
            if topics.count() >= OWN_TOPICS_LIMIT:
                raise ValidationError(
                    _(
                        "This campaign has %(limit)d own topics already, the "
                        "most it can have. Choose a topic from the list, or ask "
                        "the game master to remove one."
                    ),
                    code="limit",
                    params={"limit": OWN_TOPICS_LIMIT},
                )
            topic = CampaignTopic.objects.create(campaign=campaign, name=name)
        return topic


def campaign_topics(campaign):
    """The campaign's own topics by name, for the lines and veils choice."""
    return CampaignTopic.objects.filter(campaign=campaign)


def _check_topic(campaign, topic):
    if not isinstance(topic, CampaignTopic) or topic.campaign_id != campaign.pk:
        raise ValueError(f"Not an own topic of this campaign: {topic!r}")


def rename_topic(campaign, topic, name):
    """The game master renames an own topic of ``campaign``; its marks and its
    place among the campaign's content warnings stay.

    Raises ``ValidationError`` for an invalid name and for a name that
    another own topic of the campaign or a catalogue topic has already, and
    ``ValueError`` for a topic of another campaign.
    """
    _check_topic(campaign, topic)
    name = normalize_topic_name(name)
    with transaction.atomic():
        lock_campaign(campaign.pk)
        taken = (
            CampaignTopic.objects.filter(campaign=campaign, name__iexact=name)
            .exclude(pk=topic.pk)
            .exists()
        )
        if taken or _catalogue_named(name) is not None:
            raise ValidationError(_("This topic exists already."), code="unique")
        topic.name = name
        topic.save(update_fields=["name"])


def remove_topic(campaign, topic):
    """The game master removes an own topic of ``campaign``: everybody's marks
    on it and its place among the campaign's content warnings go with it.
    A topic of another campaign raises ``ValueError``."""
    _check_topic(campaign, topic)
    with transaction.atomic():
        lock_campaign(campaign.pk)
        topic.delete()


def prune_topics(campaign_id):
    """Remove the campaign's own topics nobody needs any more: those that are
    not among its content warnings and that nobody marked. Callers hold the
    campaign's lock (``lock_campaign``)."""
    CampaignTopic.objects.filter(campaign_id=campaign_id).exclude(
        models.Exists(
            CampaignContentWarning.objects.filter(topic=models.OuterRef("pk"))
        )
    ).exclude(models.Exists(Limit.objects.filter(topic=models.OuterRef("pk")))).delete()


# Reading the lists


def campaign_warnings_prefetch():
    """``prefetch_related`` argument for campaigns whose content warnings a
    page shows (``campaign_warnings``, ``summarize``)."""
    return models.Prefetch(
        ENTRIES,
        queryset=CampaignContentWarning.objects.select_related("warning", "topic"),
    )


def plot_warnings_prefetch():
    """``prefetch_related`` argument for plots whose content warnings a page
    shows (``plot_warnings``, ``summarize``), such as the plot library."""
    return models.Prefetch(
        ENTRIES, queryset=PlotContentWarning.objects.select_related("warning")
    )


def _entries(owner, queryset):
    cache = getattr(owner, "_prefetched_objects_cache", {})
    if ENTRIES in cache:
        return list(cache[ENTRIES])
    return list(queryset)


def campaign_warnings(campaign):
    """The campaign's content warnings in the game master's order, as
    entries (``CampaignContentWarning``). Uses the prefetched rows of
    ``campaign_warnings_prefetch`` when there are any."""
    return _entries(
        campaign,
        CampaignContentWarning.objects.filter(campaign=campaign).select_related(
            "warning", "topic"
        ),
    )


def plot_warnings(plot):
    """The plot's content warnings in the author's order, as entries
    (``PlotContentWarning``). Uses the prefetched rows of
    ``plot_warnings_prefetch`` when there are any."""
    return _entries(
        plot, PlotContentWarning.objects.filter(plot=plot).select_related("warning")
    )


@dataclass(frozen=True)
class Summary:
    """The first entries of a list and how many more there are ("+n")."""

    shown: list
    more: int

    @property
    def total(self):
        return len(self.shown) + self.more


def summarize(owner, n=3):
    """The first ``n`` content warnings of a plot or campaign and the count of
    the rest, for list cards.

    Prefetch the entries (``plot_warnings_prefetch``,
    ``campaign_warnings_prefetch``) and a whole list costs one query,
    not one per card.
    """
    if owner._meta.label == "plots.Plot":
        entries = plot_warnings(owner)
    else:
        entries = campaign_warnings(owner)
    return Summary(shown=entries[:n], more=max(len(entries) - n, 0))


# Changing the lists


def _key(target):
    if isinstance(target, ContentWarning):
        return ("warning", target.pk)
    if isinstance(target, CampaignTopic):
        return ("topic", target.pk)
    raise TypeError(f"Not a content warning or own topic: {target!r}")


def _entry_key(entry):
    if entry.warning_id:
        return ("warning", entry.warning_id)
    return ("topic", entry.topic_id)


def _check_topics(campaign, targets):
    for target in targets:
        if isinstance(target, CampaignTopic) and target.campaign_id != campaign.pk:
            raise ValueError(f"Topic {target.pk} belongs to another campaign.")


def _unique(targets):
    seen, unique = set(), []
    for target in targets:
        key = _key(target)
        if key not in seen:
            seen.add(key)
            unique.append(target)
    return unique


def _target_fields(target):
    kind, pk = _key(target)
    return {f"{kind}_id": pk}


def _set_entries(model, existing, targets, make):
    """Make ``existing`` (entries of ``model``) hold ``targets`` in this
    order: drop the others, renumber, create the new ones with
    ``make(target, position)``. Returns the dropped entries."""
    by_key = {_entry_key(entry): entry for entry in existing}
    wanted = {_key(target) for target in targets}
    dropped = [entry for key, entry in by_key.items() if key not in wanted]
    if dropped:
        model.objects.filter(pk__in=[entry.pk for entry in dropped]).delete()
    changed, new = [], []
    for position, target in enumerate(targets):
        entry = by_key.get(_key(target))
        if entry is None:
            new.append(make(target, position))
        elif entry.position != position:
            entry.position = position
            changed.append(entry)
    if changed:
        model.objects.bulk_update(changed, ["position"])
    if new:
        model.objects.bulk_create(new)
    return dropped


def set_campaign_warnings(campaign, targets):
    """Make the campaign's content warnings exactly ``targets`` (catalogue
    and own topics of this campaign), in this order; duplicates count once.

    Own topics that drop out of the list and that nobody marked are removed
    (``prune_topics``). A topic of another campaign raises ``ValueError``.
    """
    targets = _unique(targets)
    _check_topics(campaign, targets)
    with transaction.atomic():
        lock_campaign(campaign.pk)
        existing = list(CampaignContentWarning.objects.filter(campaign=campaign))
        dropped = _set_entries(
            CampaignContentWarning,
            existing,
            targets,
            lambda target, position: CampaignContentWarning(
                campaign=campaign, position=position, **_target_fields(target)
            ),
        )
        if any(entry.topic_id for entry in dropped):
            prune_topics(campaign.pk)


def move_campaign_warning(campaign, target, direction):
    """Move ``target`` one place ``"up"`` or ``"down"`` among the campaign's
    content warnings, read and written under the campaign's lock.

    Returns ``(targets, index)``: the list after the move and the place of
    ``target`` in it. ``index`` is None when ``target`` is not among the
    warnings (nothing changes); at either end the list stays as it is. An
    unknown direction and a topic of another campaign raise ``ValueError``.
    """
    if direction not in ("up", "down"):
        raise ValueError(f"Unknown direction: {direction!r}")
    _check_topics(campaign, [target])
    key = _key(target)
    with transaction.atomic():
        lock_campaign(campaign.pk)
        current = [entry.target for entry in campaign_warnings(campaign)]
        keys = [_key(item) for item in current]
        if key not in keys:
            return current, None
        index = keys.index(key)
        other = index - 1 if direction == "up" else index + 1
        if 0 <= other < len(current):
            current[index], current[other] = current[other], current[index]
            set_campaign_warnings(campaign, current)
            index = other
    return current, index


def order_campaign_warnings(campaign, targets):
    """Put ``targets`` first among the campaign's content warnings, in their
    order, and the others after them as they were; for a drag and drop list.

    Adds and removes nothing: targets that are no content warning of the
    campaign are left out, duplicates count once. A topic of another
    campaign raises ``ValueError``. Returns the new list of targets.
    """
    _check_topics(campaign, targets)
    with transaction.atomic():
        lock_campaign(campaign.pk)
        current = [entry.target for entry in campaign_warnings(campaign)]
        listed = {_key(item) for item in current}
        first = [target for target in _unique(targets) if _key(target) in listed]
        chosen = {_key(target) for target in first}
        ordered = first + [item for item in current if _key(item) not in chosen]
        set_campaign_warnings(campaign, ordered)
    return ordered


def set_plot_warnings(plot, warnings):
    """Make the master plot's content warnings exactly ``warnings`` (catalogue
    topics), in this order; duplicates count once.

    A campaign plot raises ``ValueError``: the campaign holds its content
    warnings itself.
    """
    if plot.campaign_id:
        raise ValueError("A campaign plot keeps no content warnings.")
    warnings = _unique(warnings)
    for warning in warnings:
        if not isinstance(warning, ContentWarning):
            raise TypeError(f"Master plots use catalogue topics only: {warning!r}")
    with transaction.atomic():
        _set_entries(
            PlotContentWarning,
            list(PlotContentWarning.objects.filter(plot=plot)),
            warnings,
            lambda warning, position: PlotContentWarning(
                plot=plot, warning=warning, position=position
            ),
        )


def _next_position(campaign):
    last = (
        CampaignContentWarning.objects.filter(campaign=campaign)
        .aggregate(last=models.Max("position"))
        .get("last")
    )
    return 0 if last is None else last + 1


def add_campaign_warning(campaign, target):
    """Append ``target`` to the campaign's content warnings, unless it is
    there already. Returns its entry."""
    _check_topics(campaign, [target])
    with transaction.atomic():
        lock_campaign(campaign.pk)
        entry, _created = CampaignContentWarning.objects.get_or_create(
            campaign=campaign,
            **_target_fields(target),
            defaults={"position": _next_position(campaign)},
        )
    return entry


def add_campaign_topic(campaign, name):
    """The game master adds a content warning by name: the catalogue topic or
    own topic of that name (``get_or_add_topic``, which may raise
    ``ValidationError``), appended to the list. Returns its entry."""
    with transaction.atomic():
        lock_campaign(campaign.pk)
        return add_campaign_warning(campaign, get_or_add_topic(campaign, name))


def remove_campaign_warning(campaign, target):
    """Take ``target`` off the campaign's content warnings. An own topic
    nobody marked goes with it (``prune_topics``); marks stay."""
    with transaction.atomic():
        lock_campaign(campaign.pk)
        CampaignContentWarning.objects.filter(
            campaign=campaign, **_target_fields(target)
        ).delete()
        if isinstance(target, CampaignTopic):
            prune_topics(campaign.pk)


# Copying


def merge_campaign_warnings(campaign, warnings):
    """Adoption of a master plot: the master's ``warnings`` join the
    campaign's content warnings. Existing entries keep their order; new ones
    are appended in the given order."""
    with transaction.atomic():
        lock_campaign(campaign.pk)
        present = set(
            CampaignContentWarning.objects.filter(
                campaign=campaign, warning__isnull=False
            ).values_list("warning_id", flat=True)
        )
        position = _next_position(campaign)
        new = []
        for warning in _unique(warnings):
            if warning.pk in present:
                continue
            new.append(
                CampaignContentWarning(
                    campaign=campaign, warning=warning, position=position
                )
            )
            position += 1
        CampaignContentWarning.objects.bulk_create(new)


def catalogue_warnings(campaign):
    """The campaign's catalogue topics in its order, without own topics: what
    a master made from the campaign takes over."""
    return [
        entry.warning
        for entry in CampaignContentWarning.objects.filter(
            campaign=campaign, warning__isnull=False
        ).select_related("warning")
    ]


def copy_campaign_warnings(source, target):
    """``Campaign.clone``: give ``target`` the content warnings of ``source``
    in the same order, own topics included (as new topics of ``target``).

    Nobody's lines and veils are copied, and neither are the own topics that
    exist only because someone marked them.
    """
    with transaction.atomic():
        entries = list(
            CampaignContentWarning.objects.filter(campaign=source).select_related(
                "topic"
            )
        )
        topics = {
            entry.topic_id: CampaignTopic.objects.create(
                campaign=target, name=entry.topic.name
            )
            for entry in entries
            if entry.topic_id
        }
        CampaignContentWarning.objects.bulk_create(
            CampaignContentWarning(
                campaign=target,
                warning_id=entry.warning_id,
                topic=topics.get(entry.topic_id),
                position=entry.position,
            )
            for entry in entries
        )
