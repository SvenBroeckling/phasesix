"""Lines and veils: what the participants of a campaign do not want in the game.

Each participant (the game master and every user owning a character in the
campaign, ``Campaign.is_participant``) marks topics as a line or a veil. What
one user gets back is either their own marks (``own_limits``) or the combined
list of everybody's (``combined_limits``), which holds topics and levels only:
no users, no counts, no order of arrival. These functions are the only way
views, the MCP and templates touch ``Limit`` rows.

A ``Viewer`` is one user in one campaign for one request: it checks
participation once (``may_mark``) and then reads (``own``, ``combined``) and
writes (``set_limit``, ``add_topic_limit``) without asking again. The module
functions of the same names build a ``Viewer`` each, so they are safe to call
alone; a request that does several things uses one ``Viewer``.

Marks count only while their user takes part: the combined list leaves out
everybody else's, and a user's marks are deleted once they leave the campaign
(``forget_former_participant``, run by the signals of
``apps.content_warnings.signals``).
"""

from dataclasses import dataclass

from django.apps import apps
from django.core.exceptions import PermissionDenied
from django.db import models

from apps.content_warnings.lists import get_or_add_topic, lock_campaign, prune_topics
from apps.content_warnings.models import CampaignTopic, ContentWarning, Limit
from phasesix.transactions import atomic_without_cache

LINE = Limit.Level.LINE
VEIL = Limit.Level.VEIL


@dataclass(frozen=True)
class CombinedLimit:
    """One topic of the combined list and its level: a line if anybody drew
    one, else a veil."""

    level: str
    warning: ContentWarning | None = None
    topic: CampaignTopic | None = None

    @property
    def target(self):
        return self.warning or self.topic

    @property
    def name(self):
        return self.target.name

    @property
    def is_line(self):
        return self.level == LINE

    def get_level_display(self):
        return Limit.Level(self.level).label


@dataclass(frozen=True)
class OwnLimits:
    """One user's marks in one campaign: ``{pk: level}`` per kind of topic."""

    warnings: dict
    topics: dict

    def level_of(self, target):
        """``"line"``, ``"veil"`` or None for a ``ContentWarning`` or ``CampaignTopic``."""
        if isinstance(target, ContentWarning):
            return self.warnings.get(target.pk)
        return self.topics.get(target.pk)

    def __bool__(self):
        return bool(self.warnings or self.topics)


def may_mark(campaign, user):
    """Whether ``user`` may set lines and veils in ``campaign``: its game
    master and its players do."""
    return campaign.is_participant(user)


def _participant_q(campaign):
    """``Limit`` rows of the campaign's current participants."""
    Character = apps.get_model("characters", "Character")
    plays = models.Exists(
        Character.objects.filter(
            campaign_id=campaign.pk, created_by_id=models.OuterRef("user_id")
        )
    )
    return models.Q(user_id=campaign.created_by_id) | models.Q(plays)


class Viewer:
    """One user's view of a campaign's lines and veils, with the permission
    (``may_mark``) checked once: a page that shows both the user's own marks
    and the combined list, or a mark and the parts it changes, asks the
    database once, not per step. Make one per request: the check is not
    repeated, so a ``Viewer`` kept longer would miss a user leaving."""

    def __init__(self, campaign, user):
        self.campaign = campaign
        self.user = user
        self.may_mark = may_mark(campaign, user)

    def own(self):
        """``own_limits`` for this user."""
        if not self.may_mark:
            return OwnLimits(warnings={}, topics={})
        return _own_limits(self.campaign, self.user)

    def combined(self):
        """``combined_limits`` for this user."""
        if not self.may_mark:
            return []
        return _combined_limits(self.campaign)

    def set_limit(self, target, level):
        """``set_limit`` for this user."""
        if not self.may_mark:
            raise PermissionDenied
        _set_limit(self.campaign, self.user, target, level)

    def add_topic_limit(self, name, level):
        """``add_topic_limit`` for this user."""
        if not self.may_mark:
            raise PermissionDenied
        if level not in Limit.Level.values:
            raise ValueError(f"Unknown level: {level!r}")
        with atomic_without_cache():
            lock_campaign(self.campaign.pk)
            target = get_or_add_topic(self.campaign, name)
            _set_limit(self.campaign, self.user, target, level)
        return target


def combined_limits(campaign, user):
    """The lines and veils of everybody taking part in ``campaign`` now, as
    ``user`` may see them: only participants do (``may_mark``), everybody
    else (visitors of a public campaign, invite holders, staff, the MCP
    acting for an outsider) gets an empty list rather than an error, so a
    page can always call it.

    Each topic appears once, as a line when any participant drew a line on
    it, else as a veil. Catalogue topics come in catalogue order, then the
    campaign's own topics by name (not in the order they were added, which
    could tell who added them). The result is a list of ``CombinedLimit``:
    topics and levels, nothing about users, not even how many marked a topic.
    Marks of users who no longer take part never show.
    """
    return Viewer(campaign, user).combined()


def _combined_limits(campaign):
    rows = (
        Limit.objects.filter(campaign=campaign)
        .filter(_participant_q(campaign))
        .values("warning_id", "topic_id")
        .annotate(
            has_line=models.Max(
                models.Case(
                    models.When(level=LINE, then=models.Value(1)),
                    default=models.Value(0),
                )
            )
        )
    )
    levels = {
        (row["warning_id"], row["topic_id"]): LINE if row["has_line"] else VEIL
        for row in rows
    }
    warning_ids = [warning for warning, topic in levels if warning]
    topic_ids = [topic for warning, topic in levels if topic]
    combined = [
        CombinedLimit(level=levels[(warning.pk, None)], warning=warning)
        for warning in ContentWarning.objects.filter(pk__in=warning_ids)
    ]
    combined += [
        CombinedLimit(level=levels[(None, topic.pk)], topic=topic)
        for topic in CampaignTopic.objects.filter(pk__in=topic_ids, campaign=campaign)
    ]
    return combined


def own_limits(campaign, user):
    """``user``'s own lines and veils in ``campaign`` (``OwnLimits``), empty
    for anybody who does not take part. Never anybody else's."""
    return Viewer(campaign, user).own()


def _own_limits(campaign, user):
    warnings, topics = {}, {}
    for warning_id, topic_id, level in Limit.objects.filter(
        campaign=campaign, user=user
    ).values_list("warning_id", "topic_id", "level"):
        if warning_id:
            warnings[warning_id] = level
        else:
            topics[topic_id] = level
    return OwnLimits(warnings=warnings, topics=topics)


def _target_fields(campaign, target):
    if isinstance(target, ContentWarning):
        return {"warning": target}
    if isinstance(target, CampaignTopic):
        if target.campaign_id != campaign.pk:
            raise ValueError(f"Topic {target.pk} belongs to another campaign.")
        return {"topic": target}
    raise TypeError(f"Not a content warning or own topic: {target!r}")


def set_limit(campaign, user, target, level):
    """``user`` marks ``target`` (a catalogue topic or an own topic of
    ``campaign``) as ``"line"`` or ``"veil"``, or clears the mark with None.

    Only participants may (``may_mark``), others raise ``PermissionDenied``;
    an unknown level raises ``ValueError``. Clearing the last mark on an own
    topic that is no content warning of the campaign removes the topic.
    Returns nothing, so callers cannot pass a row around. A request that
    already has a ``Viewer`` calls ``Viewer.set_limit``, which skips the
    second participation check.
    """
    Viewer(campaign, user).set_limit(target, level)


def _set_limit(campaign, user, target, level):
    if level is not None and level not in Limit.Level.values:
        raise ValueError(f"Unknown level: {level!r}")
    fields = _target_fields(campaign, target)
    with atomic_without_cache():
        lock_campaign(campaign.pk)
        if level is None:
            Limit.objects.filter(campaign=campaign, user=user, **fields).delete()
            if "topic" in fields:
                prune_topics(campaign.pk)
            return
        Limit.objects.update_or_create(
            campaign=campaign, user=user, **fields, defaults={"level": level}
        )


def add_topic_limit(campaign, user, name, level):
    """``user`` marks a topic by name: the catalogue topic or own topic of
    that name, added as an own topic of ``campaign`` if it is new
    (``get_or_add_topic``, which may raise ``ValidationError``).

    Only participants may (``PermissionDenied``). Returns the topic, a
    ``ContentWarning`` or ``CampaignTopic``. With a ``Viewer`` at hand, call
    ``Viewer.add_topic_limit``.
    """
    return Viewer(campaign, user).add_topic_limit(name, level)


def forget_former_participant(campaign_id, user_id):
    """Delete the user's lines and veils in the campaign unless the user still
    takes part (is its game master or owns a character in it). Own topics
    nobody needs any more go with them (``prune_topics``).

    Runs whenever a character leaves a campaign or changes hands
    (``apps.content_warnings.signals``).
    """
    if campaign_id is None or user_id is None:
        return
    # Most characters change seats without their owner having marked
    # anything there: then there is nothing to forget and no lock to take.
    if not Limit.objects.filter(campaign_id=campaign_id, user_id=user_id).exists():
        return
    Campaign = apps.get_model("campaigns", "Campaign")
    takes_part = (
        Campaign.objects.filter(pk=campaign_id)
        .filter(
            models.Q(created_by_id=user_id) | models.Q(character__created_by_id=user_id)
        )
        .exists()
    )
    if takes_part:
        return
    with atomic_without_cache():
        lock_campaign(campaign_id)
        _count, deleted = Limit.objects.filter(
            campaign_id=campaign_id, user_id=user_id
        ).delete()
        if deleted:
            prune_topics(campaign_id)
