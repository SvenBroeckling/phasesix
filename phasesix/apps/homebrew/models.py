"""Homebrew: game content owned by a character, a campaign or a master plot.

A homebrew object (``is_homebrew=True``) has one owner:

- ``homebrew_character``: a character's own homebrew,
- ``homebrew_campaign``: a campaign's homebrew,
- ``homebrew_plot``: *plot lore*, the unique foes, items, ... of a master plot
  (``Plot.is_master``). Only masters own lore; campaign plots never do, their
  campaign owns their homebrew. Lore is foreign to every campaign and
  character; only its master (and the master's NPCs) may use it. Assign it
  with ``make_lore``, which enforces that.

Canon content (``is_homebrew=False``) may keep ``homebrew_campaign`` as a
record of the campaign it came from (see ``apps.homebrew.canon.promote``).
``copied_from`` records the original of a copy (``apps.plots.lore``);
``keep_as_homebrew`` means "reviewed, stays homebrew": out of the review
queue.

``visible_to_players`` is the game master's switch for a campaign's
homebrew: whether its players see it. Players may see more than the flag
says (``apps.homebrew.visibility`` has the whole rule). On plot lore (rows of
a master) the flag means nothing: a master has no players, its chronicle has
its own spoiler rule, and every campaign copy of it starts hidden
(``apps.plots.lore``) whatever the lore row says. ``Plot`` has no flag.
"""

from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q
from django.utils.translation import gettext_lazy as gt


class HomebrewQuerySet(models.QuerySet):
    def homebrew(self, character=None, campaign=None, plot=None, *, secrets=False):
        """The homebrew of ``campaign`` (else of ``character``), plus ``plot``'s lore.

        Nothing without any of them. A campaign's or character's homebrew
        never includes plot lore; pass ``plot`` (a master) to add its lore,
        e.g. for an NPC of the master.

        By default (``secrets=False``) it keeps only what the campaign's
        players may see (``shown_to_players``, never ``plot``'s lore), so it
        is safe for player-facing code. That needs a campaign and raises
        ``ValueError`` without one: a character's or master's homebrew alone
        has no players to hide it from, so such a caller has to say
        ``secrets=True``. ``secrets=True`` returns everything, hidden objects
        included: for the game master's code alone (``homebrew_with_secrets``,
        ``homebrew_seen_by``).
        """
        if not secrets and campaign is None:
            raise ValueError("secrets=False needs a campaign")
        if character is None and campaign is None and plot is None:
            return self.none()
        lore = has_lore(self.model)
        if campaign is not None:
            character = None
        queryset = self.filter(_own_q(character, campaign, plot, lore))
        if not secrets:
            queryset = queryset.shown_to_players(campaign)
        return queryset

    def homebrew_with_secrets(self, campaign):
        """All of ``campaign``'s homebrew, hidden objects included.

        For the game master's code only (``sees_campaign_secrets``); never
        for what players, visitors or the game master's player preview see.
        """
        return self.homebrew(campaign=campaign, secrets=True)

    def homebrew_seen_by(self, campaign, user=None, *, request=None, as_player=False):
        """``campaign``'s homebrew as the viewer may see it. Safe for any viewer.

        The game master gets everything, everyone else (players, visitors,
        the game master's player preview) what players see. The viewer is
        ``user`` or, in views, ``request.user`` with the preview flag of
        ``request``; passing both raises ``ValueError``
        (``apps.homebrew.visibility.sees_campaign_secrets``). ``campaign``
        must not be None.
        """
        from apps.homebrew.visibility import sees_campaign_secrets

        secrets = sees_campaign_secrets(
            campaign, user, request=request, as_player=as_player
        )
        return self.homebrew(campaign=campaign, secrets=secrets)

    def shown_to_players(self, campaign):
        """Only the objects ``campaign``'s players may see. Safe for any viewer.

        Canon content and the campaign's homebrew its players see by the rule
        of ``apps.homebrew.visibility.players_see_q``; other campaigns',
        characters' and plots' homebrew never. One query, no query per object.
        ``campaign=None`` raises ``ValueError``.
        """
        from apps.homebrew.visibility import shown_to_players

        return shown_to_players(self, campaign)

    def with_player_visibility(self, campaign):
        """Annotate whether and why ``campaign``'s players see each object.

        ``shown_to_players`` (bool), ``shown_because`` (a ``ShownBecause``
        value or None), ``revealed_in_scene`` and ``held_by_player_character``
        (bools), see ``apps.homebrew.visibility.with_player_visibility``. It
        filters nothing: for the game master's listing of everything.
        ``campaign=None`` raises ``ValueError``.
        """
        from apps.homebrew.visibility import with_player_visibility

        return with_player_visibility(self, campaign)

    def without_homebrew(self):
        return self.filter(is_homebrew=False)

    def lore(self, plot=None):
        """Plot lore: of ``plot``, or of any master without it."""
        if plot is None:
            return self.filter(is_homebrew=True, homebrew_plot__isnull=False)
        return self.filter(is_homebrew=True, homebrew_plot=plot)


def own_homebrew_q(character=None, campaign=None, plot=None):
    """Match the homebrew of ``character``, ``campaign`` and the lore of ``plot``.

    Nothing without any of them. Other characters' and campaigns' homebrew,
    and every master's lore but ``plot``'s, is foreign to them: it must not
    be offered to them or accepted from them by id. For models that can be
    lore (``has_lore``); ``exclude_foreign_homebrew`` handles the others too.
    """
    return _own_q(character, campaign, plot, lore=True)


def _own_q(character, campaign, plot, lore):
    no_lore = {"homebrew_plot__isnull": True} if lore else {}
    q = Q(pk__in=[])
    if character is not None:
        q |= Q(is_homebrew=True, homebrew_character=character, **no_lore)
    if campaign is not None:
        q |= Q(is_homebrew=True, homebrew_campaign=campaign, **no_lore)
    if plot is not None and lore:
        q |= Q(is_homebrew=True, homebrew_plot=plot)
    return q


def exclude_homebrew(queryset):
    """Drop homebrew objects; querysets of models without homebrew pass through."""
    if issubclass(queryset.model, HomebrewModel):
        return queryset.filter(is_homebrew=False)
    return queryset


def exclude_foreign_homebrew(
    queryset, character=None, campaign=None, plot=None, *, secrets=False
):
    """Drop other characters' and campaigns' homebrew and other masters' lore.

    What stays: canon content, the homebrew of ``character`` and the lore of
    ``plot``, and of ``campaign``'s homebrew by default only what its players
    see (``apps.homebrew.visibility.players_see_q``); ``secrets=True`` keeps
    all of it, for the game master's code alone. Models without homebrew pass
    through.
    """
    from apps.homebrew.visibility import has_player_visibility, players_see_q

    model = queryset.model
    if not issubclass(model, HomebrewModel):
        return queryset
    lore = has_lore(model)
    q = Q(is_homebrew=False) | _own_q(character, None, plot, lore)
    if campaign is not None:
        if secrets or not has_player_visibility(model):
            q |= _own_q(None, campaign, None, lore)
        else:
            q |= players_see_q(model, campaign)
    return queryset.filter(q)


def homebrew_for_character(queryset, character, user):
    """``queryset`` without what ``user``, acting on ``character``'s sheet,
    may not give it: canon content, the character's own homebrew, the lore
    of the master it is an NPC of, and its campaign's homebrew as ``user``
    sees it (``sees_campaign_secrets``: everything for the game master, what
    players see for anyone else). For every place that offers or accepts
    objects for a character by id, so nobody adds an object they do not see
    (holding it would show it to the group).
    """
    from apps.homebrew.visibility import sees_campaign_secrets

    campaign = character.pc_or_npc_campaign
    secrets = campaign is not None and sees_campaign_secrets(campaign, user)
    return exclude_foreign_homebrew(
        queryset,
        character=character,
        campaign=campaign,
        plot=lore_plot_of(character),
        secrets=secrets,
    )


def has_lore(model):
    """Whether objects of ``model`` can be plot lore (``Plot`` itself cannot)."""
    return any(field.name == "homebrew_plot" for field in model._meta.concrete_fields)


def lore_plot_of(character):
    """The master whose lore ``character`` may use: the one it is an NPC of.

    ``None`` for a campaign's character and for NPCs of campaign plots.
    """
    if character is None or character.campaign_id or not character.plot_id:
        return None
    plot = character.plot
    return plot if plot.is_master else None


def validate_lore_owner(plot):
    """Raise ``ValidationError`` unless ``plot`` may own lore: only masters do."""
    if plot is not None and not plot.is_master:
        raise ValidationError(
            {"homebrew_plot": gt("Only master plots own plot lore.")},
            code="lore_owner",
        )


def make_lore(obj, master, save=True):
    """Make ``obj`` homebrew of ``master`` alone: plot lore.

    The one place that assigns lore. Raises ``ValidationError`` for a plot
    that is not a master. Clears any campaign or character owner.
    """
    if master is None:
        raise ValueError("Plot lore needs a master plot")
    validate_lore_owner(master)
    obj.is_homebrew = True
    obj.homebrew_plot = master
    obj.homebrew_campaign = None
    obj.homebrew_character = None
    if save:
        obj.save(
            update_fields=[
                "is_homebrew",
                "homebrew_plot",
                "homebrew_campaign",
                "homebrew_character",
            ]
        )
    return obj


class HomebrewModel(models.Model):
    is_homebrew = models.BooleanField(gt("is homebrew"), default=False)
    keep_as_homebrew = models.BooleanField(
        gt("reviewed, stays homebrew"),
        help_text=gt(
            "A curator reviewed it, or it is a copy of reviewed content: it stays "
            "homebrew of its owner and is not in the review queue."
        ),
        default=False,
    )
    homebrew_campaign = models.ForeignKey(
        "campaigns.Campaign",
        related_name="homebrew_%(app_label)s_%(class)s_set",
        blank=True,
        null=True,
        verbose_name=gt("homebrew campaign"),
        on_delete=models.SET_NULL,
    )
    homebrew_character = models.ForeignKey(
        "characters.Character",
        related_name="homebrew_%(app_label)s_%(class)s_set",
        blank=True,
        null=True,
        verbose_name=gt("homebrew character"),
        on_delete=models.SET_NULL,
    )
    homebrew_plot = models.ForeignKey(
        "plots.Plot",
        related_name="homebrew_%(app_label)s_%(class)s_set",
        blank=True,
        null=True,
        verbose_name=gt("homebrew plot"),
        help_text=gt("The master plot this is plot lore of."),
        on_delete=models.CASCADE,
    )
    copied_from = models.ForeignKey(
        "self",
        related_name="+",
        blank=True,
        null=True,
        verbose_name=gt("copied from"),
        help_text=gt(
            "The object this is a copy of: plot lore a campaign adopted, or "
            "campaign homebrew a master took over as its lore."
        ),
        on_delete=models.SET_NULL,
    )
    visible_to_players = models.BooleanField(
        gt("visible to players"),
        help_text=gt(
            "Whether the campaign's players see this homebrew. Players also see "
            "a hidden foe once a scene shows it, and whatever a player character "
            "holds."
        ),
        default=True,
        # Containers still running the code without the field insert rows
        # during a deploy; the database fills it in for them.
        db_default=True,
    )

    class Meta:
        abstract = True

    def clean(self):
        super().clean()
        if has_lore(type(self)) and self.homebrew_plot_id:
            validate_lore_owner(self.homebrew_plot)

    @property
    def is_lore(self):
        """Whether this is plot lore: homebrew of a master plot."""
        return self.is_homebrew and bool(getattr(self, "homebrew_plot_id", None))

    def shown_to_players_because(self, campaign):
        """Why ``campaign``'s players see this object (a ``ShownBecause``
        value), or None if they do not.

        No query on an object of a ``with_player_visibility`` queryset for
        the same campaign, nor when the object itself decides it (canon,
        another owner's, flagged visible and brewed for no character, or
        with its ``homebrew_character`` loaded); one query otherwise.
        ``campaign=None`` raises ``ValueError``.
        """
        from apps.homebrew.visibility import shown_to_players_because

        return shown_to_players_because(self, campaign)

    def is_shown_to_players(self, campaign):
        """Whether ``campaign``'s players see this object (``shown_to_players_because``)."""
        return self.shown_to_players_because(campaign) is not None
