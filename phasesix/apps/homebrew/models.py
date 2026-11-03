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
"""

from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q
from django.utils.translation import gettext_lazy as gt


class HomebrewQuerySet(models.QuerySet):
    def homebrew(self, character=None, campaign=None, plot=None):
        """The homebrew of ``campaign`` (else of ``character``), plus ``plot``'s lore.

        Nothing without any of them. A campaign's or character's homebrew
        never includes plot lore; pass ``plot`` (a master) to add its lore,
        e.g. for an NPC of the master.
        """
        if character is None and campaign is None and plot is None:
            return self.none()
        lore = has_lore(self.model)
        if campaign is not None:
            character = None
        return self.filter(_own_q(character, campaign, plot, lore))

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


def exclude_foreign_homebrew(queryset, character=None, campaign=None, plot=None):
    """Drop other characters' and campaigns' homebrew and other masters' lore.

    Models without homebrew pass through.
    """
    if issubclass(queryset.model, HomebrewModel):
        return queryset.filter(
            Q(is_homebrew=False)
            | _own_q(character, campaign, plot, lore=has_lore(queryset.model))
        )
    return queryset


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
