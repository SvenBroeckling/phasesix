"""Content warnings and lines and veils.

A *content warning* says what a master plot or a campaign may contain. It is a
topic of the translated catalogue (``ContentWarning``) or, for a campaign, one
of the campaign's own free-text topics (``CampaignTopic``). Master plots list
theirs in ``PlotContentWarning``, campaigns in ``CampaignContentWarning``; the
author orders both.

*Lines and veils* (``Limit``) are what a participant of a campaign does not
want: a line never appears in the game, a veil happens off-screen only. They
are stored per user so that each user sees and changes their own marks, and
are read by everybody else only as the combined list of
``apps.content_warnings.limits``. Use those functions, never ``Limit.objects``
directly, in views, the MCP and templates.

The functions working on these models live in ``apps.content_warnings.lists``
(content warnings, own topics, their order, form values, copying) and
``apps.content_warnings.limits`` (lines and veils, read and set through a
``limits.Viewer`` per request). ``views`` and ``widget`` build the campaign
widget on them, ``apps.knowledge.kinds.content_warnings`` the MCP documents.

A name of digits only is never a topic name, in the catalogue or among a
campaign's own topics (``is_digits``): in the MCP documents, digits are a
catalogue topic's id.
"""

import re
import uuid

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models.functions import Lower
from django.utils.translation import gettext_lazy as _
from transmeta import TransMeta

# Longest name of a campaign's own topic.
TOPIC_NAME_MAX_LENGTH = 80
DIGITS_ONLY_MESSAGE = _("Write the topic in words, not only in digits.")


def is_digits(name):
    """Whether ``name`` is only digits (spaces around them aside), which the
    MCP documents read as a catalogue id."""
    return bool(re.fullmatch(r"\s*[0-9]+\s*", str(name or "")))


class ContentWarningCategory(models.Model, metaclass=TransMeta):
    """A group of catalogue topics, such as "Violence and gore"."""

    identifier = models.CharField(_("identifier"), max_length=40, unique=True)
    name = models.CharField(_("name"), max_length=100)
    ordering = models.IntegerField(_("ordering"), default=10)

    class Meta:
        translate = ("name",)
        ordering = ("ordering", "pk")
        verbose_name = _("content warning category")
        verbose_name_plural = _("content warning categories")

    def __str__(self):
        return self.name


class ContentWarningQuerySet(models.QuerySet):
    def common(self):
        """The topics most adventures and groups need, offered first."""
        return self.filter(is_common=True)


def catalogue_name_q(names):
    """Catalogue topics called one of ``names`` in any language, ignoring case."""
    named = models.Q()
    for name in names:
        for language, _name in settings.LANGUAGES:
            named |= models.Q(**{f"name_{language}__iexact": name})
    return named


class ContentWarning(models.Model, metaclass=TransMeta):
    """A topic of the catalogue, such as "Spiders". Staff extend it in the admin.

    A name belongs to one topic only, in all languages and ignoring case
    (``clean``, and a database constraint per language), so looking a topic up
    by name (``lists.get_or_add_topic``) finds at most one. Empty names (a
    language not translated yet, stored as "" or NULL) count as no name.
    Digits alone are no name (``is_digits``).
    """

    objects = ContentWarningQuerySet.as_manager()

    identifier = models.CharField(_("identifier"), max_length=40, unique=True)
    category = models.ForeignKey(
        ContentWarningCategory,
        verbose_name=_("category"),
        on_delete=models.PROTECT,
        related_name="warnings",
    )
    name = models.CharField(_("name"), max_length=100)
    description = models.TextField(
        _("description"),
        blank=True,
        default="",
        help_text=_("A short note on what the topic covers."),
    )
    is_common = models.BooleanField(
        _("is common"),
        default=False,
        help_text=_("Common topics are offered first."),
    )
    ordering = models.IntegerField(
        _("ordering"), default=10, help_text=_("The order within the category.")
    )

    class Meta:
        translate = ("name", "description")
        # The catalogue order: by category, then within it.
        ordering = ("category__ordering", "category_id", "ordering", "pk")
        constraints = [
            models.UniqueConstraint(
                Lower(f"name_{language}"),
                condition=~models.Q(**{f"name_{language}": ""}),
                name=f"content_warnings_unique_name_{language}",
            )
            for language, _name in settings.LANGUAGES
        ]
        verbose_name = _("content warning")
        verbose_name_plural = _("content warnings")

    def __str__(self):
        return self.name

    def clean(self):
        names = [
            name
            for language, _name in settings.LANGUAGES
            if (name := getattr(self, f"name_{language}", None))
        ]
        if any(is_digits(name) for name in names):
            raise ValidationError(DIGITS_ONLY_MESSAGE)
        if (
            names
            and ContentWarning.objects.filter(catalogue_name_q(names))
            .exclude(pk=self.pk)
            .exists()
        ):
            raise ValidationError(
                _("Another topic of the catalogue has this name already.")
            )


class CampaignTopic(models.Model):
    """A topic of one campaign that the catalogue lacks, in the words of
    whoever added it.

    It stores no author and no timestamps: a player's own topic must not
    give the player away. Participants add one by name
    (``lists.get_or_add_topic``, through ``Viewer.add_topic_limit`` or the
    game master's ``lists.add_campaign_topic``); a name is trimmed, at most
    ``TOPIC_NAME_MAX_LENGTH`` long, not digits only, and reused when the
    catalogue or the campaign has it already. A campaign has at most
    ``lists.OWN_TOPICS_LIMIT`` own topics. The game master may rename or
    remove one (``lists.rename_topic``, ``lists.remove_topic``). A topic lives
    while it is among the campaign's content warnings or someone marked it;
    otherwise it is removed (``lists.prune_topics``).

    The key is a random UUID, not a sequence: forms carry it, and a sequence
    would tell participants in which order the topics were added.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    campaign = models.ForeignKey(
        "campaigns.Campaign",
        on_delete=models.CASCADE,
        related_name="content_warning_topics",
    )
    name = models.CharField(_("name"), max_length=TOPIC_NAME_MAX_LENGTH)

    class Meta:
        ordering = (Lower("name"), "pk")
        constraints = [
            models.UniqueConstraint(
                "campaign",
                Lower("name"),
                name="content_warnings_topic_unique_name",
            ),
        ]
        verbose_name = _("own topic")
        verbose_name_plural = _("own topics")

    def __str__(self):
        return self.name


class ContentWarningEntry(models.Model):
    """A content warning in the ordered list of a plot or campaign."""

    position = models.PositiveIntegerField(_("position"), default=0)

    class Meta:
        abstract = True
        ordering = ("position", "pk")

    @property
    def target(self):
        """The ``ContentWarning`` or the ``CampaignTopic`` of this entry."""
        return self.warning if self.warning_id else self.topic

    @property
    def name(self):
        return self.target.name

    @property
    def description(self):
        return self.warning.description if self.warning_id else ""

    def __str__(self):
        return str(self.name)


class PlotContentWarning(ContentWarningEntry):
    """A content warning of a master plot, from the catalogue only.

    Campaign plots have none: a campaign keeps its content warnings itself
    (``CampaignContentWarning``), also while it has no plot.
    """

    plot = models.ForeignKey(
        "plots.Plot", on_delete=models.CASCADE, related_name="content_warning_entries"
    )
    warning = models.ForeignKey(
        ContentWarning,
        verbose_name=_("content warning"),
        on_delete=models.PROTECT,
        related_name="+",
    )

    class Meta(ContentWarningEntry.Meta):
        constraints = [
            models.UniqueConstraint(
                fields=["plot", "warning"], name="content_warnings_plot_unique"
            ),
        ]
        verbose_name = _("plot content warning")
        verbose_name_plural = _("plot content warnings")


def _one_target():
    """Exactly one of ``warning`` and ``topic`` is set."""
    return models.Q(warning__isnull=False, topic__isnull=True) | models.Q(
        warning__isnull=True, topic__isnull=False
    )


class CampaignContentWarning(ContentWarningEntry):
    """A content warning of a campaign: a catalogue topic or one of the
    campaign's own topics, in the game master's order."""

    campaign = models.ForeignKey(
        "campaigns.Campaign",
        on_delete=models.CASCADE,
        related_name="content_warning_entries",
    )
    warning = models.ForeignKey(
        ContentWarning,
        verbose_name=_("content warning"),
        on_delete=models.PROTECT,
        blank=True,
        null=True,
        related_name="+",
    )
    topic = models.ForeignKey(
        CampaignTopic,
        verbose_name=_("own topic"),
        on_delete=models.CASCADE,
        blank=True,
        null=True,
        related_name="+",
    )

    class Meta(ContentWarningEntry.Meta):
        constraints = [
            models.CheckConstraint(
                condition=_one_target(), name="content_warnings_campaign_one_target"
            ),
            models.UniqueConstraint(
                fields=["campaign", "warning"],
                name="content_warnings_campaign_unique_warning",
            ),
            # A topic belongs to one campaign, so once is once per campaign.
            models.UniqueConstraint(
                fields=["topic"], name="content_warnings_campaign_unique_topic"
            ),
        ]
        verbose_name = _("campaign content warning")
        verbose_name_plural = _("campaign content warnings")


class Limit(models.Model):
    """One user's line or veil on one topic in one campaign.

    Only ``apps.content_warnings.limits`` reads and writes these rows,
    through a ``limits.Viewer`` (one user in one campaign, participation
    checked once): a user gets and sets their own marks
    (``Viewer.own``, ``Viewer.set_limit``, ``Viewer.add_topic_limit``),
    participants the combined list (``Viewer.combined``), which holds no user
    data; others get nothing. Lists prune own topics (``lists.prune_topics``)
    by looking for rows here, and ``signals`` deletes rows; nothing else
    touches them. On purpose there are no timestamps (when a mark appeared would
    tell who set it), no reverse accessors (``related_name="+"``, so no
    ``campaign.limit_set`` or ``user.limit_set`` hands out other users'
    marks) and no admin.

    The admin's delete confirmation must not list these rows either: under a
    user it would show what that user marked, under a topic how many did. So
    the campaign, user and topic keys are ``DO_NOTHING`` for Django's
    collector (``DB_CASCADE`` would not do, the admin collects those rows
    anyway), and ``apps.content_warnings.signals`` deletes a campaign's,
    user's or topic's marks in ``pre_delete`` instead. A catalogue topic in use
    is protected (``PROTECT``): staff rename it rather than delete it.

    Historical models in migrations send no signals: a data migration that
    deletes users, campaigns or own topics must delete their ``Limit`` rows
    first, or the deferred foreign keys fail at commit.
    """

    class Level(models.TextChoices):
        LINE = "line", _("Line")
        VEIL = "veil", _("Veil")

    campaign = models.ForeignKey(
        "campaigns.Campaign", on_delete=models.DO_NOTHING, related_name="+"
    )
    user = models.ForeignKey("auth.User", on_delete=models.DO_NOTHING, related_name="+")
    warning = models.ForeignKey(
        ContentWarning,
        on_delete=models.PROTECT,
        blank=True,
        null=True,
        related_name="+",
    )
    topic = models.ForeignKey(
        CampaignTopic,
        on_delete=models.DO_NOTHING,
        blank=True,
        null=True,
        related_name="+",
    )
    level = models.CharField(_("level"), max_length=4, choices=Level.choices)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=_one_target(), name="content_warnings_limit_one_target"
            ),
            models.CheckConstraint(
                condition=models.Q(level__in=["line", "veil"]),
                name="content_warnings_limit_level",
            ),
            models.UniqueConstraint(
                fields=["campaign", "user", "warning"],
                name="content_warnings_limit_unique_warning",
            ),
            models.UniqueConstraint(
                fields=["user", "topic"], name="content_warnings_limit_unique_topic"
            ),
        ]
        verbose_name = _("line or veil")
        verbose_name_plural = _("lines and veils")

    def __str__(self):
        # Neither level nor topic: where the admin lists a protected row
        # (deleting a catalogue topic in use), it shows only that one exists.
        return str(_("line or veil"))
