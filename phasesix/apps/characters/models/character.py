"""The character itself, plus pronouns and contacts."""

import math
import os
import random
import re
import uuid
from collections import defaultdict
from contextlib import contextmanager
from decimal import ROUND_FLOOR, Decimal

from django.apps import apps
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models, transaction
from django.db.models import F, Max, Sum, Value
from django.db.models.functions import Coalesce, Greatest, Least
from django.urls import reverse
from django.utils import timezone
from django.utils.functional import cached_property
from django.utils.translation import gettext_lazy as _
from sorl.thumbnail import get_thumbnail
from transmeta import TransMeta

from apps.armory.models import (
    CurrencyMapUnit,
    Item,
    RiotGear,
    RiotGearProtection,
    Weapon,
)
from apps.campaigns.ws_rooms import room_name
from apps.characters.breakdown import CharacterBreakdownMixin
from apps.horror.models import Quirk
from apps.magic.models import SpellOrigin
from apps.pantheon.models import PriestAction
from apps.rules.models import Extension, Template
from apps.worlds.shown import NO_VIEWER, Reader, ShowsWikiPage
from apps.worlds.unique_slugify import unique_slugify
from phasesix.models import ModelWithImage, PhaseSixModel
from phasesix.utils import static_thumbnail

# The civic score (Sternlos, extension project2070): the range the sheet shows
# and the points per star (1-20 one star, ..., 81-100 five; 0 is unrated).
CIVIC_SCORE_MIN = 0
CIVIC_SCORE_MAX = 100
CIVIC_SCORE_PER_STAR = 20
CIVIC_STARS = CIVIC_SCORE_MAX // CIVIC_SCORE_PER_STAR


def civic_stars_for(score):
    """0 (unrated) to 5 stars for a civic score, one per started 20 points;
    for callers that hold the score already (``Character.civic_stars``
    computes it again)."""
    return math.ceil(score / CIVIC_SCORE_PER_STAR)


# The steps of the sheet's civic score buttons, by the name in their URL.
CIVIC_SCORE_STEPS = {"minus5": -5, "minus1": -1, "plus1": 1, "plus5": 5}


def _copy_field_file(field_file):
    """Return a saved copy of the given FieldFile (or None if empty)."""
    if not field_file:
        return None

    field_file.open("rb")
    try:
        file_data = field_file.read()
    finally:
        field_file.close()

    base_dir, filename = os.path.split(field_file.name)
    name, ext = os.path.splitext(filename)
    new_filename = f"{name}_{uuid.uuid4().hex}{ext}"
    new_path = os.path.join(base_dir, new_filename)

    return default_storage.save(new_path, ContentFile(file_data))


class Pronoun(models.Model, metaclass=TransMeta):
    nominative = models.CharField(_("nominative"), max_length=12)
    dative = models.CharField(_("dative"), max_length=12)
    possessive = models.CharField(_("possessive"), max_length=12)
    copula_verb = models.CharField(_("copula verb"), max_length=12)

    class Meta:
        translate = ("nominative", "dative", "possessive", "copula_verb")

    def __str__(self):
        return f"{self.nominative}/{self.dative}"


class Contact(models.Model):
    character = models.ForeignKey("characters.Character", on_delete=models.CASCADE)
    name = models.CharField(_("name"), max_length=80)
    occupation = models.ForeignKey(
        "rules.Template",
        limit_choices_to={"category__name_en": "Occupation"},
        on_delete=models.SET_NULL,
        blank=True,
        null=True,
    )
    description = models.TextField(_("description"), blank=True, null=True)

    class Meta:
        ordering = ("name",)
        verbose_name = _("Contact")
        verbose_name_plural = _("Contacts")


#: What makes a character the original of a person of the wiki
#: (``Character.is_original``), as a condition for queries.
IS_ORIGINAL = models.Q(
    wiki_page__isnull=False,
    created_by__isnull=True,
    campaign__isnull=True,
    plot__isnull=True,
)


class CharacterQuerySet(models.QuerySet):
    def for_world(self, world):
        if world is not None:
            return self.filter(extensions=world.extension)
        return self.all()

    def with_templates(self):
        return self.filter(charactertemplate__id__isnull=False).distinct()

    def for_list_widget(self, template_category=3):
        """What ``characters/_character_list_widget.html`` shows, loaded in bulk:
        the extensions (for ``get_epoch``) and the templates of one category,
        cheapest first, as ``templates_of_category_<id>`` (read by the
        ``template_category_string`` tag)."""
        from apps.characters.models import CharacterTemplate

        return self.select_related("campaign", "wiki_page__world").prefetch_related(
            "extensions",
            models.Prefetch(
                "charactertemplate_set",
                queryset=CharacterTemplate.objects.filter(
                    template__category_id=template_category
                )
                .select_related("template")
                .order_by("template__cost", "template_id"),
                to_attr=f"templates_of_category_{template_category}",
            ),
        )

    def with_wiki_page(self):
        """With the wiki page and its world, for lists that show each character's
        text or image: one without its own shows the page's."""
        return self.select_related("wiki_page__world")

    def viewable_campaign_ids(self, user):
        """Ids of the campaigns of these characters (PCs' and plot NPCs') that
        ``user`` may view (``CampaignQuerySet.viewable_by``), in one query.
        ``characters/_character_list_widget.html`` names a participants-only
        campaign only when it is in this set, passed as
        ``viewable_campaign_ids``."""
        from apps.campaigns.models import Campaign

        return set(
            Campaign.objects.viewable_by(user)
            .filter(
                models.Q(pk__in=self.values("campaign"))
                | models.Q(pk__in=self.values("plot__campaign"))
            )
            .values_list("pk", flat=True)
        )

    def npc(self):
        """NPCs of a campaign: characters of a campaign plot, not its PCs and
        not its predefined characters."""
        return self.filter(
            plot__campaign__isnull=False, campaign__isnull=True, is_pregen=False
        ).select_related("plot__campaign")

    def npcs_of(self, campaign):
        """The NPCs of this campaign: characters of its plot that are no PCs
        and no predefined characters."""
        return self.plot_characters_of(campaign).filter(is_pregen=False)

    def plot_characters_of(self, campaign):
        """Every character the campaign's plot owns: its NPCs and its unclaimed
        predefined characters (see ``Character.is_plot_character``)."""
        return self.filter(plot__campaign=campaign, campaign__isnull=True)

    def pregens(self):
        """Unclaimed predefined characters: they belong to a plot and wait for
        a player (see ``Character.is_pregen``)."""
        return self.filter(is_pregen=True, campaign__isnull=True, plot__isnull=False)

    def pc(self):
        """Player characters: no characters of a plot."""
        return self.filter(plot__isnull=True)

    def archived(self):
        """Characters their owner archived (``Character.archived_at``)."""
        return self.filter(archived_at__isnull=False)

    def not_archived(self):
        """Characters their owner did not archive: those the menu and the start
        page list."""
        return self.filter(archived_at__isnull=True)

    def without_plot_npcs(self):
        """Every character but those a plot owns: its NPCs and its unclaimed
        predefined characters (see ``Character.is_plot_character``)."""
        return self.exclude(campaign__isnull=True, plot__isnull=False)


class CounterMixin:
    """Counter changes that cannot overwrite each other.

    A counter click starts from an instance loaded at the start of a request,
    and other writes may have changed the row since: another tab, the table,
    an MCP write, a brew spending dice. ``change_counters`` therefore locks the
    row, reads it again, applies the change to that fresh copy and saves only
    the counter's own fields. Clamps (a maximum, 0..100) are checked against
    the current values, and ``post_save`` sees a correct before and after, so
    the table tokens follow (``table.signals.health_saved``)."""

    def change_counters(self, fields, change):
        """Lock this row, call ``change(current)`` with a fresh copy of it and
        save ``fields`` of the copy (and ``modified_at``). The saved values are
        copied to this instance; returns ``change``'s result."""
        fields = list(fields)
        with transaction.atomic():
            current = type(self).objects.select_for_update(of=("self",)).get(pk=self.pk)
            current.check_counters()
            result = change(current)
            update_fields = [*fields]
            if any(f.name == "modified_at" for f in self._meta.concrete_fields):
                update_fields.append("modified_at")
            current.save(update_fields=update_fields)
        for field in update_fields:
            setattr(self, field, getattr(current, field))
        return result

    def check_counters(self):
        """Raise ``PermissionDenied`` if nobody may change this row's counters."""


class HealthTrackMixin(CounterMixin):
    """Health and boost clicks shared by characters and their foes."""

    def modify_health(self, mode):
        self.change_counters(["health", "boost"], lambda c: c._modify_health(mode))

    def _modify_health(self, mode):
        if mode == "heal":
            if self.health < self.max_health:
                self.health += 1
        elif mode == "wound":
            if self.boost > 0:
                self.boost -= 1
            elif self.health > 0:
                self.health -= 1
        elif mode == "boost":
            self.boost += 1


class Character(
    ShowsWikiPage,
    CharacterBreakdownMixin,
    HealthTrackMixin,
    ModelWithImage,
    PhaseSixModel,
):
    objects = CharacterQuerySet.as_manager()
    image_upload_to = "character_images"
    shown_text_is_markdown = True

    def wiki_audience(self):
        """The sheet of a plot's character is for its campaign, every other one is
        public, also that of a predefined character once a player has it."""
        campaign = self.plot.campaign if self.is_plot_character else None
        return Reader(NO_VIEWER, campaign=campaign)

    slug = models.SlugField(_("slug"), max_length=220)
    name = models.CharField(_("name"), max_length=80)
    description = models.TextField(_("description"), blank=True, null=True)

    may_appear_on_start_page = models.BooleanField(
        _("may appear on start page"),
        help_text=_(
            "This character may appear on the anonymous start page (i.E. if it has only free images"
        ),
        default=False,
    )

    size = models.IntegerField(_("size"), blank=True, null=True)
    weight = models.IntegerField(_("weight"), blank=True, null=True)
    date_of_birth = models.CharField(
        _("date of birth"), max_length=40, blank=True, null=True
    )
    entity = models.ForeignKey(
        "pantheon.Entity",
        verbose_name=_("entity"),
        blank=True,
        null=True,
        on_delete=models.SET_NULL,
    )
    # 0 (evil) to 100 (good), RB5.
    attitude = models.IntegerField(
        _("attitude"),
        default=50,
        validators=[MinValueValidator(0), MaxValueValidator(100)],
    )
    grace = models.IntegerField(_("grace"), default=0)

    backdrop_image = models.ImageField(
        _("backdrop image"),
        upload_to="character_backdrop_images",
        max_length=256,
        blank=True,
        null=True,
    )
    backdrop_copyright = models.CharField(
        _("image copyright"), max_length=40, blank=True, null=True
    )
    backdrop_copyright_url = models.CharField(
        _("image copyright url"), max_length=150, blank=True, null=True
    )
    backdrop_image_focal_x = models.PositiveSmallIntegerField(default=50)
    backdrop_image_focal_y = models.PositiveSmallIntegerField(default=50)

    pronoun = models.ForeignKey(
        Pronoun,
        verbose_name=_("pronoun"),
        on_delete=models.CASCADE,
    )

    created_by = models.ForeignKey(
        "auth.User",
        verbose_name=_("created by"),
        on_delete=models.CASCADE,
        blank=True,
        null=True,
        help_text=_("Characters without user will be cleaned daily."),
    )
    is_favorite = models.BooleanField(
        _("is favorite"),
        default=False,
    )
    # The owner archived it: it leaves their menu and start page and shows
    # under "Archived" on their profile, and works as before.
    archived_at = models.DateTimeField(_("archived at"), blank=True, null=True)

    cloned_from = models.ForeignKey(
        "self",
        verbose_name=_("cloned from"),
        on_delete=models.SET_NULL,
        blank=True,
        null=True,
        related_name="clones",
    )
    # The person of the wiki this character is: set on the original
    # (``is_original``) and kept by its copies.
    wiki_page = models.ForeignKey(
        "worlds.WikiPage",
        verbose_name=_("wiki page"),
        help_text=_("The wiki page of the person this character is."),
        on_delete=models.SET_NULL,
        blank=True,
        null=True,
        related_name="linked_characters",
    )

    extensions = models.ManyToManyField(
        "rules.Extension", limit_choices_to={"is_mandatory": False}
    )

    lineage = models.ForeignKey(
        "rules.Lineage", verbose_name=_("lineage"), on_delete=models.CASCADE
    )

    currency_map = models.ForeignKey(
        "armory.CurrencyMap", verbose_name=_("currency map"), on_delete=models.CASCADE
    )

    campaign = models.ForeignKey(
        "campaigns.Campaign",
        verbose_name=_("Campaign"),
        blank=True,
        null=True,
        on_delete=models.SET_NULL,
    )
    plot = models.ForeignKey(
        "plots.Plot",
        verbose_name=_("Plot"),
        related_name="plot_npc_set",
        blank=True,
        null=True,
        on_delete=models.SET_NULL,
    )

    # A predefined character ("pregen"): without a campaign it belongs to its
    # plot and waits for a player (``CharacterQuerySet.pregens``); once a player
    # took it, it is their PC and the flag lets the GM put it back.
    is_pregen = models.BooleanField(_("predefined character"), default=False)

    # Set by the creation form, cleared when the template step is finished:
    # only until then may its editor change the variant of its lineage there.
    in_creation = models.BooleanField(
        _("in creation"),
        default=False,
        db_default=False,
        help_text=_("The character has not finished character creation yet."),
    )

    reputation = models.IntegerField(_("reputation"), default=0)

    health = models.IntegerField(_("health"), default=6)
    boost = models.IntegerField(_("boost"), default=0)
    # The arcana left; ``current_arcana`` is what counts (never above the max).
    arcana = models.IntegerField(_("arcana"), default=0)
    base_stress = models.IntegerField(_("base stress"), default=0)
    stress = models.IntegerField(_("stress"), default=0)
    # Sternlos: the civic score changed in play, on top of the templates'
    # base_civic_score modifiers (``civic_score`` clamps the sum to 0..100).
    civic_score_gained = models.IntegerField(
        _("civic score changed in play"), default=0, db_default=0
    )

    bonus_dice_used = models.IntegerField(_("Bonus dice used"), default=0)
    destiny_dice_used = models.IntegerField(_("Destiny dice used"), default=0)
    rerolls_used = models.IntegerField(_("Rerolls used"), default=0)

    latest_initiative = models.IntegerField(_("latest initiative"), default=0)

    # Horror
    quirks_gained = models.IntegerField(
        _("quirks gained"),
        default=0,
        help_text=_("The amount of quirks gained by excess stress"),
    )
    quirks_healed = models.IntegerField(
        _("quirks healed"),
        default=0,
        help_text=_("The amount of quirks healed by treatment."),
    )

    def __str__(self):
        return self.name

    class Meta:
        ordering = (
            "-is_favorite",
            "-created_at",
        )
        constraints = [
            # In play is a copy, and a copy has a creator.
            models.CheckConstraint(
                condition=models.Q(wiki_page__isnull=True)
                | models.Q(created_by__isnull=False)
                | models.Q(campaign__isnull=True, plot__isnull=True),
                name="characters_original_not_in_play",
            ),
        ]

    #: The fields that make a character an original.
    ORIGINAL_FIELDS = frozenset({"wiki_page", "created_by", "campaign", "plot"})

    def save(self, **kwargs):
        if not self.slug:
            unique_slugify(self, str(self.name))
        update_fields = kwargs.get("update_fields")
        if update_fields is None or self.ORIGINAL_FIELDS.intersection(update_fields):
            self.check_original()
        super().save(**kwargs)

    def clean(self):
        super().clean()
        self.check_original()

    @property
    def is_original(self):
        """The original of a person of the wiki: it has a wiki page, but no
        creator, campaign or plot. It belongs to the page: who may edit the page
        edits it, who may view the page's world sees it, and it is never played
        (``clone`` makes the copy that is)."""
        return (
            self.wiki_page_id is not None
            and self.created_by_id is None
            and self.campaign_id is None
            and self.plot_id is None
        )

    def check_original(self):
        """Raise ``ValidationError`` if this would bring an original into play,
        or make the original of a wiki page a character of its own."""
        if (
            self.wiki_page_id is not None
            and self.created_by_id is None
            and not self.is_original
        ):
            raise ValidationError(
                _("The original of a wiki page can't be played. Use a copy of it.")
            )
        if self.pk is None:
            return
        if (
            self.wiki_page_id is None
            and self.stored_wiki_page_id is not None
            and self.created_by_id is None
        ):
            # Only originals have a page and no creator. Without the page anyone
            # could edit it, and the daily cleanup would delete it.
            raise ValidationError(
                _("Without its wiki page an original needs a creator.")
            )
        pages = apps.get_model("worlds", "WikiPage").objects.filter(character=self.pk)
        if self.is_original:
            pages = pages.exclude(pk=self.wiki_page_id)
        if pages.exists():
            raise ValidationError(
                _(
                    "This character is the original of a wiki page. Choose another "
                    "original on that page first."
                )
            )

    def check_counters(self):
        if self.is_original:
            raise PermissionDenied(
                _("The original of a wiki page can't be played. Use a copy of it.")
            )

    def may_edit(self, user):
        if self.is_original:
            return self.wiki_page.may_edit(user)
        if self.created_by == user:
            return True
        if self.pc_or_npc_campaign and self.pc_or_npc_campaign.may_edit(user):
            return True
        # An NPC of a master plot belongs to whoever may edit the master (staff).
        if self.campaign_id is None and self.plot_id and self.plot.is_master:
            if self.plot.may_edit(user):
                return True
        if not self.created_by and not self.is_plot_character:
            return True
        return False

    def may_archive(self, user):
        """Only the owner archives a character, and only a player character:
        a plot's characters are listed by their campaign (see
        ``CampaignQuerySet.archived_by``)."""
        return (
            user.is_authenticated
            and self.created_by_id == user.pk
            and not self.is_plot_character
        )

    def set_archived(self, archived):
        self.archived_at = timezone.now() if archived else None
        self.save(update_fields=["archived_at"])

    @property
    def is_plot_character(self):
        """The plot owns it: it has a plot but no campaign of its own. That is
        a plot NPC or an unclaimed predefined character."""
        return self.campaign_id is None and self.plot_id is not None

    @property
    def is_plot_npc(self):
        """An NPC of a plot: a plot character that is no predefined character."""
        return self.is_plot_character and not self.is_pregen

    @property
    def is_unclaimed_pregen(self):
        """A predefined character no player has taken yet."""
        return self.is_plot_character and self.is_pregen

    def may_view_sheet(self, user, request=None):
        """Everyone may open a PC's sheet. A plot NPC's sheet is only for its
        creator, the GM of the plot's campaign and the plot's editors. The
        original of a wiki page is for everyone who may view the page's world.

        An unclaimed predefined character's sheet is also for whoever may pick
        it (``may_pick``), read only.
        """
        if self.is_original:
            return self.wiki_page.world.may_view(user)
        if not self.is_plot_character:
            return True
        if self.may_edit(user) or self.plot.may_edit(user):
            return True
        return self.is_pregen and self.may_pick(user, request)

    def may_pick(self, user, request=None):
        """Whether ``user`` may look at this unclaimed predefined character to
        choose it: a master's, whoever may see the master
        (``PlotQuerySet.available_to``); a campaign plot's, the campaign's
        participants and visitors whose session holds its valid invite
        (``request``, see ``apps.campaigns.access``)."""
        from apps.campaigns.access import has_remembered_invite
        from apps.plots.models import Plot

        if not self.is_unclaimed_pregen:
            return False
        plot = self.plot
        if plot.campaign_id:
            campaign = plot.campaign
            return campaign.is_participant(user) or has_remembered_invite(
                request, campaign
            )
        if plot.is_master:
            return Plot.objects.available_to(user).filter(pk=plot.pk).exists()
        return False

    def may_view_card(self, user):
        """Whether ``user`` may see the character's card in a campaign sidebar
        (picture, name, description; ``campaigns:xhr_character_sidebar``).

        A character of a campaign is judged there: a PC's card is as public as
        its sheet, a plot NPC is shown as far as the campaign's plot reveals it.
        A character without a campaign follows its sheet (``may_view_sheet``):
        a PC's is public, a plot NPC's (a master plot's, say) only for its
        editors, as on the character page.
        """
        return self.pc_or_npc_campaign is not None or self.may_view_sheet(user)

    def get_absolute_url(self):
        return reverse("characters:detail", kwargs={"slug": self.slug})

    def get_image_url(self, geometry="180", crop="center", viewer=NO_VIEWER):
        """The character's image, else its wiki page's as far as ``viewer`` may
        see it (``shown_image_owner``), else a silhouette."""
        owner = self.shown_image_owner(viewer)
        if owner is not None:
            return get_thumbnail(
                owner.image, geometry, crop=owner.get_image_crop(crop), quality=99
            ).url

        return static_thumbnail(
            "img/silhouette.png",
            geometry_string=geometry,
            crop=crop,
        )

    def get_backdrop_image_source(self):
        """The (object, image field) the backdrop shows: the character's own
        backdrop, else its epoch's image; None without either."""
        if self.backdrop_image:
            return self, "backdrop_image"
        epoch = self.get_epoch()
        if epoch.image:
            return epoch, "image"
        return None

    def get_backdrop_image_url(self, geometry="1800x500", crop="center"):
        source = self.get_backdrop_image_source()
        if source is None:
            return None
        obj, field_name = source
        return get_thumbnail(
            getattr(obj, field_name),
            geometry,
            crop=obj.get_image_crop(crop, field_name),
            quality=99,
        ).url

    def clone(self, new_campaign=None, plot=None, created_by=None, is_pregen=None):
        """Copy the character; ``is_pregen`` defaults to this one's flag.

        The copy belongs to ``created_by``, else to this one's creator, else to
        the creator of ``plot`` or ``new_campaign``. A copy with a wiki page
        needs one, because without it the copy would be an original itself;
        only a visitor's own character stays without."""
        created_by = (
            created_by
            or self.created_by
            or getattr(plot or new_campaign, "created_by", None)
        )
        if created_by is None and self.wiki_page_id is not None:
            raise ValueError("The copy of a wiki page's character needs a creator.")
        with transaction.atomic():
            clone = Character(
                name=self.name,
                description=self.description,
                may_appear_on_start_page=self.may_appear_on_start_page,
                size=self.size,
                weight=self.weight,
                date_of_birth=self.date_of_birth,
                entity=self.entity,
                attitude=self.attitude,
                grace=self.grace,
                image=_copy_field_file(self.image),
                image_copyright=self.image_copyright,
                image_copyright_url=self.image_copyright_url,
                image_focal_x=self.image_focal_x,
                image_focal_y=self.image_focal_y,
                backdrop_image=_copy_field_file(self.backdrop_image),
                backdrop_copyright=self.backdrop_copyright,
                backdrop_copyright_url=self.backdrop_copyright_url,
                backdrop_image_focal_x=self.backdrop_image_focal_x,
                backdrop_image_focal_y=self.backdrop_image_focal_y,
                pronoun=self.pronoun,
                created_by=created_by,
                is_favorite=self.is_favorite,
                lineage=self.lineage,
                currency_map=self.currency_map,
                campaign=new_campaign,
                plot=plot,
                is_pregen=self.is_pregen if is_pregen is None else is_pregen,
                reputation=self.reputation,
                health=self.health,
                boost=self.boost,
                arcana=self.arcana,
                base_stress=self.base_stress,
                stress=self.stress,
                civic_score_gained=self.civic_score_gained,
                bonus_dice_used=self.bonus_dice_used,
                destiny_dice_used=self.destiny_dice_used,
                rerolls_used=self.rerolls_used,
                latest_initiative=self.latest_initiative,
                quirks_gained=self.quirks_gained,
                quirks_healed=self.quirks_healed,
                cloned_from=self,
                wiki_page=self.wiki_page,
            )

            # Ensure a fresh slug is generated
            clone.pk = None
            clone.slug = None
            clone.save()

            clone.extensions.set(self.extensions.all())

            for attr in self.characterattribute_set.all():
                clone.characterattribute_set.create(
                    attribute=attr.attribute,
                    modifier=attr.modifier,
                )

            for skill in self.characterskill_set.all():
                clone.characterskill_set.create(skill=skill.skill)

            for status_effect in self.characterstatuseffect_set.all():
                clone.characterstatuseffect_set.create(
                    status_effect=status_effect.status_effect,
                    base_value=status_effect.base_value,
                )

            for template in self.charactertemplate_set.all():
                clone.charactertemplate_set.create(template=template.template)

            for bm in self.characterbodymodification_set.all():
                clone.characterbodymodification_set.create(
                    body_modification=bm.body_modification,
                    socket_location=bm.socket_location,
                    is_active=bm.is_active,
                    socket_amount=bm.socket_amount,
                    charges_used=bm.charges_used,
                    power_priority=bm.power_priority,
                )

            for rg in self.characterriotgear_set.all():
                new_rg = clone.characterriotgear_set.create(
                    riot_gear=rg.riot_gear,
                    condition=rg.condition,
                    is_equipped=rg.is_equipped,
                )
                for used in rg.characterriotgearprotectionused_set.all():
                    new_rg.characterriotgearprotectionused_set.create(
                        protection_type=used.protection_type,
                        value=used.value,
                    )

            for vehicle in self.charactervehicle_set.all():
                new_vehicle = clone.charactervehicle_set.create(
                    vehicle=vehicle.vehicle,
                    name=vehicle.name,
                    structure_damage=vehicle.structure_damage,
                    shields_used=vehicle.shields_used,
                    fuel=vehicle.fuel,
                    current_speed=vehicle.current_speed,
                    engine_hits=vehicle.engine_hits,
                    steering_hits=vehicle.steering_hits,
                    is_burning=vehicle.is_burning,
                )
                for installed in vehicle.charactervehiclemachinery_set.all():
                    new_vehicle.charactervehiclemachinery_set.create(
                        mount=installed.mount,
                        machinery=installed.machinery,
                        is_operational=installed.is_operational,
                    )
                for used in vehicle.charactervehicleprotectionused_set.all():
                    new_vehicle.charactervehicleprotectionused_set.create(
                        protection_type=used.protection_type, value=used.value
                    )

            for weapon in self.characterweapon_set.all():
                new_weapon = clone.characterweapon_set.create(
                    weapon=weapon.weapon,
                    condition=weapon.condition,
                    capacity_used=weapon.capacity_used,
                )
                new_weapon.modifications.set(weapon.modifications.all())

            item_map = {}
            for item in self.characteritem_set.all():
                new_item = clone.characteritem_set.create(
                    quantity=item.quantity,
                    charges_used=item.charges_used,
                    item=item.item,
                    ordering=item.ordering,
                )
                item_map[item.id] = new_item

            for item in self.characteritem_set.exclude(in_container__isnull=True):
                new_item = item_map.get(item.id)
                container = item_map.get(item.in_container_id)
                if new_item and container:
                    new_item.in_container = container
                    new_item.save(update_fields=["in_container"])

            for spell in self.characterspell_set.all():
                new_spell = clone.characterspell_set.create(
                    spell=spell.spell,
                    custom_name=spell.custom_name,
                )
                for template in spell.characterspelltemplate_set.all():
                    new_spell.characterspelltemplate_set.create(
                        spell_template=template.spell_template,
                    )

            for currency in self.charactercurrency_set.all():
                clone.charactercurrency_set.create(
                    currency_map_unit=currency.currency_map_unit,
                    quantity=currency.quantity,
                )

            notes = self.characternote_set.all()
            if self.is_original:
                # Its private notes are for the page's editors.
                notes = notes.filter(is_private=False)
            for note in notes:
                clone.characternote_set.create(
                    is_private=note.is_private,
                    subject=note.subject,
                    text=note.text,
                    ordering=note.ordering,
                )

            for foe in self.characterfoe_set.all():
                clone.characterfoe_set.create(
                    foe=foe.foe,
                    health=foe.health,
                    max_health=foe.max_health,
                    boost=foe.boost,
                    name=foe.name,
                    is_familiar=foe.is_familiar,
                    protection_used=foe.protection_used,
                    image=_copy_field_file(foe.image),
                    image_focal_x=foe.image_focal_x,
                    image_focal_y=foe.image_focal_y,
                )

            for recipe in self.characterrecipe_set.all():
                clone.characterrecipe_set.create(recipe=recipe.recipe)

            for quirk in self.characterquirk_set.all():
                clone.characterquirk_set.create(quirk=quirk.quirk)

            for lang in self.characterlanguage_set.all():
                clone.characterlanguage_set.create(
                    language=lang.language,
                    modifier=lang.modifier,
                )

            for contact in self.contact_set.all():
                clone.contact_set.create(
                    name=contact.name,
                    occupation=contact.occupation,
                    description=contact.description,
                )

            return clone

    def warnings(self, world):
        """Returns game logic warnings for this character"""
        warnings = []
        if self.is_magical and not self.unlocked_spell_origins.exists():
            warnings.append(
                _(
                    "Your character has arcana or spell points, but you don't have any spell origins unlocked. "
                    "You will not be able to add spells. Choose an occupation with a magic origin."
                )
            )
        return warnings

    def get_aspect_modifier(self, aspect_name):
        """The summed modifiers of an aspect (see ``modifier_ledger``)."""
        return self.modifier_ledger().aspect_total(aspect_name)

    def get_attribute_value(self, attribute_identifier):
        return self.attribute_row(attribute_identifier).value

    def attributes(self) -> dict:
        return {
            identifier: row.value for identifier, row in self.attribute_rows().items()
        }

    def knowledge_dict(self):
        """``{Knowledge: modifier}`` of every knowledge a template, equipped riot
        gear, quirk or active body modification gives; sources of the same
        knowledge add up."""
        return self.modifier_ledger().knowledge_totals()

    @property
    def npc_campaign(self):
        """The campaign whose plot this NPC belongs to; None for PCs."""
        if self.campaign_id is None and self.plot_id is not None:
            return self.plot.campaign
        return None

    @property
    def npc_campaign_id(self):
        if self.campaign_id is None and self.plot_id is not None:
            return self.plot.campaign_id
        return None

    def _leave_plot(self):
        """Drop the plot and every element of it that lists this character."""
        if self.plot_id is not None:
            self.plotelement_set.through.objects.filter(
                character=self, plotelement__plot_id=self.plot_id
            ).delete()
        self.plot = None

    def switch_pc_npc_campaign(self):
        """Turn a PC into an NPC of its campaign's plot, or an NPC into a PC.

        A new NPC waits on the plot, in no scene yet (unassigned); a
        predefined character the PC came from becomes an NPC like any other.
        """
        with transaction.atomic():
            if self.campaign is not None:
                plot = self.campaign.get_or_create_plot()
                self.campaign = None
                self.plot = plot
                self.is_pregen = False
                self.save()
            else:
                campaign = self.npc_campaign
                self._leave_plot()
                self.campaign = campaign
                self.save()

    def set_pregen(self, is_pregen):
        """Make a plot NPC a predefined character of its plot (``True``), or an
        unclaimed predefined character an NPC again (``False``).

        Only the plot's own characters switch: PCs and predefined characters a
        player took raise ``ValueError``. A predefined character is in no part
        of the plot, so the plot's elements stop linking it; an NPC made from
        one waits under "Not in any scene" in the register.
        """
        if not self.is_plot_character:
            raise ValueError("Only a plot's own characters switch.")
        if self.is_pregen == is_pregen:
            return
        with transaction.atomic():
            if is_pregen:
                self.plotelement_set.through.objects.filter(
                    character=self, plotelement__plot_id=self.plot_id
                ).delete()
            self.is_pregen = is_pregen
            self.save(update_fields=["is_pregen"])

    def claim(self, user):
        """``user`` takes this unclaimed predefined character of a campaign
        plot: it becomes their PC in that campaign. The caller locks the row
        (``select_for_update``) so two players cannot take the same one."""
        if not self.is_unclaimed_pregen or not self.plot.campaign_id:
            raise ValueError("Only a campaign plot's free predefined characters.")
        self.change_player(user)

    def change_player(self, user):
        """Hand a PC, or an unclaimed predefined character of a campaign plot,
        to ``user`` as their PC in that campaign.

        ``None`` puts a predefined character back among the plot's free ones,
        owned by the game master; other characters raise ``ValueError``.
        The table tokens of the character and its pets change hands with it
        (``_hand_tokens_over``).
        """
        campaign = self.pc_or_npc_campaign
        if campaign is None or not (self.campaign_id or self.is_unclaimed_pregen):
            raise ValueError("Only PCs and free predefined characters change player.")
        if user is None and not self.is_pregen:
            raise ValueError("Only predefined characters go back to the plot.")
        previous_owner_id = self.created_by_id
        with transaction.atomic():
            # The previous owner's archive is not the new one's.
            self.archived_at = None
            # Nor does a predefined character stay in creation.
            if self.is_pregen:
                self.in_creation = False
            if user is None:
                plot = campaign.get_or_create_plot()
                # A free predefined character is in no part of the plot.
                self.plotelement_set.through.objects.filter(
                    character=self, plotelement__plot=plot
                ).delete()
                self.campaign = None
                self.plot = plot
                self.created_by = campaign.created_by
            else:
                self._leave_plot()
                self.campaign = campaign
                self.created_by = user
            self.save()
            # After the save: the new player is a member of the tables only now.
            self._hand_tokens_over(previous_owner_id, user)

    def _hand_tokens_over(self, previous_owner_id, user):
        """The table tokens of this character and of its pets: the previous
        owner no longer controls them, ``user`` (a new player; None when the
        character goes back to the plot) does. Controllers the game master
        added by hand stay. Call it after the save that changes the owner."""
        from apps.table_phasesix.providers.tokens import hand_tokens_over

        hand_tokens_over(
            [self, *self.characterfoe_set.all()],
            previous_owner_id,
            user.pk if user is not None else None,
        )

    def remove_from_campaign(self):
        """A PC leaves its campaign; an NPC leaves the campaign plot.

        The tokens of a PC and of its pets stay on the tables, but its player
        no longer controls them (``_hand_tokens_over``, as when it changes
        player); controllers the game master added by hand stay.
        """
        with transaction.atomic():
            if self.campaign is not None:
                self.campaign = None
                self.save()
                self._hand_tokens_over(self.created_by_id, None)
            else:
                self._leave_plot()
                self.save()

    @property
    def pc_or_npc_campaign(self):
        return self.campaign or self.npc_campaign

    def viewable_campaign(self, user):
        """``pc_or_npc_campaign`` if ``user`` may view it (``Campaign.may_view``),
        else None: a participants-only campaign is named only to its participants."""
        campaign = self.pc_or_npc_campaign
        if campaign is not None and campaign.may_view(user):
            return campaign
        return None

    @property
    def ws_room_name(self) -> str:
        """Websocket room name"""
        if self.pc_or_npc_campaign is not None:
            return self.pc_or_npc_campaign.ws_room_name
        return room_name("character", self.id)

    @property
    def priest_actions(self):
        """Canon priest actions and the homebrew the character may use: its
        own, its master's lore, and its campaign's as players see it."""
        from apps.homebrew.models import exclude_foreign_homebrew, lore_plot_of

        return exclude_foreign_homebrew(
            PriestAction.objects.all(),
            character=self,
            campaign=self.pc_or_npc_campaign,
            plot=lore_plot_of(self),
        )

    @property
    def is_priest(self):
        """Whether a counted modifier allows priest actions (``modifier_ledger``)."""
        return self.modifier_ledger().allows_priest_actions

    @property
    def is_magical(self):
        return self.max_arcana > 0 or self.spell_points > 0

    @property
    def skills(self):
        return self.characterskill_set.for_extensions(self.extensions)

    def currency_quantities(self):
        """``[(unit, quantity)]`` for every unit of the character's currency
        map, as ``currency_quantity`` counts them (the latest row of a unit),
        in two queries for all units."""
        latest = {}
        for row in self.charactercurrency_set.order_by("id"):
            latest[row.currency_map_unit_id] = row.quantity
        return [
            (unit, latest.get(unit.pk, 0))
            for unit in self.currency_map.currencymapunit_set.all()
        ]

    def currency_quantity(self, currency_map_unit):
        qs = self.charactercurrency_set.filter(currency_map_unit=currency_map_unit)
        return qs.latest("id").quantity if qs.exists() else 0

    @property
    def common_currency_unit(self):
        """The common unit of the character's currency map; looked up once per
        instance and currency map (an object picker asks for it on every card)."""
        cached = self.__dict__.get("_common_currency_unit")
        if cached is not None and cached[0] == self.currency_map_id:
            return cached[1]
        unit = CurrencyMapUnit.objects.filter(
            currency_map__character__id=self.id, is_common=True
        ).latest("id")
        self._common_currency_unit = (self.currency_map_id, unit)
        return unit

    def subtract_currency(self, amount):
        """
        Subtract a given amount (in common currency units) from the character's currencies.
        - If the common unit is insufficient, break larger units into the common unit
          according to CurrencyMapUnit.value until enough common currency is available,
          or no more higher units remain.
        - Returns True if the subtraction succeeded, False otherwise. Persists changes.
        """

        amount = Decimal(str(amount)).quantize(Decimal("0.01"))
        if amount <= 0:
            return True

        units = list(
            CurrencyMapUnit.objects.filter(currency_map=self.currency_map).order_by(
                "-value"
            )
        )
        if not units:
            return False

        qty_by_unit = {}
        for u in units:
            cc = (
                self.charactercurrency_set.filter(currency_map_unit=u).latest("id")
                if self.charactercurrency_set.filter(currency_map_unit=u).exists()
                else None
            )
            qty_by_unit[u.id] = cc.quantity if cc else 0

        common_unit = next((u for u in units if u.is_common), None)
        if common_unit is None:
            return False

        # Only the common unit is spendable; other units are broken below.
        common_available = Decimal(qty_by_unit[common_unit.id]) * Decimal(
            common_unit.value
        )
        if common_available < amount:
            for u in units:
                if u.id == common_unit.id:
                    continue
                while qty_by_unit.get(u.id, 0) > 0 and common_available < amount:
                    qty_by_unit[u.id] -= 1
                    common_available += Decimal(u.value)

        if common_available < amount:
            return False

        for u in units:
            if u.id == common_unit.id:
                continue
            new_q = qty_by_unit.get(u.id, 0)
            qs = self.charactercurrency_set.filter(currency_map_unit=u)
            if qs.exists():
                obj = qs.latest("id")
                if obj.quantity != new_q:
                    obj.quantity = new_q
                    obj.save()
            else:
                if new_q > 0:
                    self.charactercurrency_set.create(
                        currency_map_unit=u, quantity=new_q
                    )

        common_unit_value = Decimal(common_unit.value)
        desired_common_units_total = (common_available / common_unit_value).quantize(
            Decimal("1"), rounding=ROUND_FLOOR
        )
        units_to_subtract = (amount / common_unit_value).quantize(
            Decimal("1"), rounding=ROUND_FLOOR
        )

        if (amount % common_unit_value) != 0:
            units_to_subtract += 1
        if units_to_subtract > desired_common_units_total:
            return False
        remaining_common_units = int(desired_common_units_total - units_to_subtract)

        qs_common = self.charactercurrency_set.filter(currency_map_unit=common_unit)
        if qs_common.exists():
            obj = qs_common.latest("id")
            obj.quantity = remaining_common_units
            obj.save()
        else:
            self.charactercurrency_set.create(
                currency_map_unit=common_unit, quantity=remaining_common_units
            )
        return True

    @property
    def templates_with_rules(self):
        return self.charactertemplate_set.exclude(
            template__rules_de__isnull=True
        ).exclude(template__rules_de="")

    @property
    def templates_with_combat_rules(self):
        return self.charactertemplate_set.filter(template__show_rules_in_combat=True)

    @property
    def variant(self):
        """The variant of its lineage the character has (a ``Template`` whose
        ``variant_of`` is the lineage), or None. No query when the modifier
        ledger or the templates (prefetched) are loaded already."""
        ledger = self.__dict__.get("_modifier_ledger")
        if ledger is not None:
            rows = ledger.templates.values()
        elif "charactertemplate_set" in getattr(self, "_prefetched_objects_cache", {}):
            rows = self.charactertemplate_set.all()
        else:
            rows = self.charactertemplate_set.select_related("template").filter(
                template__variant_of=self.lineage_id
            )
        rows = [row for row in rows if row.template.variant_of_id == self.lineage_id]
        return min(rows, key=lambda row: row.pk).template if rows else None

    @property
    def lineage_and_variant(self):
        """The lineage with the variant, for the sheet: "Android, House spirit".
        A variant whose name has the lineage's as a whole word or words stands
        alone: "Mensch (Ursprünge)". An apostrophe is part of a word."""
        lineage, variant = str(self.lineage), self.variant
        if variant is None:
            return lineage
        word = rf"(?<![\w'’]){re.escape(lineage)}(?![\w'’])"
        if re.search(word, variant.name, re.IGNORECASE):
            return variant.name
        return f"{lineage}, {variant.name}"

    def variants_on_offer(self, user):
        """The variants of its lineage ``user`` may give the character
        (``Lineage.variants_on_offer`` in the character's own scope)."""
        from apps.homebrew.models import lore_plot_of
        from apps.homebrew.visibility import sees_campaign_secrets

        campaign = self.pc_or_npc_campaign
        return self.lineage.variants_on_offer(
            self.extensions.all(),
            for_npc=self.is_plot_npc,
            character=self,
            campaign=campaign,
            plot=lore_plot_of(self),
            secrets=campaign is not None and sees_campaign_secrets(campaign, user),
        )

    @property
    def may_choose_variant(self):
        """Whether whoever edits the character may still choose its variant: only
        while it has none. The one place for that rule; creation, where the
        choice is open until the end, does not ask."""
        return self.variant is None

    @transaction.atomic
    def set_variant(self, template):
        """Give the character ``template``, a variant of its lineage, in place
        of the one it has; health and arcana follow their max. The caller
        checks that it is on offer (``Lineage.variants_on_offer``)."""
        if template.variant_of_id != self.lineage_id:
            raise ValueError(f"{template} is no variant of {self.lineage}")
        with self.counters_following_max():
            self.charactertemplate_set.filter(
                template__variant_of=self.lineage_id
            ).exclude(template=template).delete()
            self.charactertemplate_set.get_or_create(template=template)

    @contextmanager
    def counters_following_max(self):
        """Change the character's templates (or whatever else moves its max
        health and max arcana) inside this block, and its health and arcana
        follow their maxima (TW1, RB3).

        When a max rises, the counter rises by the same amount, so a new
        template's bonus arrives full while what was spent stays spent (6/11
        health with +2 is 8/13). When it falls, the counter is clamped to the
        new max. It never goes below 0. The aspect modifier cache is cleared
        before and after, so both maxima are read fresh.
        """
        self.clear_aspect_modifiers_cache()
        before = {"health": self.max_health, "arcana": self.max_arcana}
        yield
        self.clear_aspect_modifiers_cache()
        after = {"health": self.max_health, "arcana": self.max_arcana}
        changed = {
            name: Greatest(
                Least(
                    F(name) + (after[name] - before[name])
                    if after[name] > before[name]
                    else F(name),
                    Value(after[name]),
                ),
                Value(0),
            )
            for name in after
            if after[name] != before[name]
        }
        if not changed:
            return
        type(self).objects.filter(pk=self.pk).update(**changed)
        self.refresh_from_db(fields=list(changed))

    def add_template(self, template):
        """Give the character ``template`` once; health and arcana follow their max."""
        if not self.charactertemplate_set.filter(template=template).exists():
            with self.counters_following_max():
                self.charactertemplate_set.create(template=template)

    def check_template_removable(self, template):
        """Refuse to take the character's variant, for everyone and for every
        copy: it is what the character is. Only the character admin, which
        does not ask here, and ``set_variant`` replace it."""
        if template.variant_of_id == self.lineage_id:
            raise PermissionDenied(
                _("%(template)s is the character's variant and stays with it.")
                % {"template": template}
            )

    def remove_template(self, template):
        """Take every copy of ``template``; health and arcana are clamped to
        their max. Not the variant (``check_template_removable``)."""
        self.check_template_removable(template)
        with self.counters_following_max():
            self.charactertemplate_set.filter(template=template).delete()

    def remove_template_row(self, row_pk):
        """Take one ``CharacterTemplate`` row (the sheet's remove). Not the
        variant (``check_template_removable``)."""
        row = (
            self.charactertemplate_set.select_related("template")
            .filter(pk=row_pk)
            .first()
        )
        if row is None:
            return
        self.check_template_removable(row.template)
        with self.counters_following_max():
            self.charactertemplate_set.filter(pk=row_pk).delete()

    def refresh_from_db(self, using=None, fields=None, from_queryset=None):
        """A full reload also forgets the rows loaded once per object
        (``clear_aspect_modifiers_cache``); loading some fields (a deferred
        one, say) keeps them."""
        super().refresh_from_db(using=using, fields=fields, from_queryset=from_queryset)
        if fields is None:
            self.clear_aspect_modifiers_cache()

    def clear_aspect_modifiers_cache(self):
        """Forget the rows loaded once per character object (``modifier_ledger``
        with the templates and equipped riot gear, ``attribute_rows``, the
        protection of the equipped riot gear, the body modification rows, the
        reputation spent) to read them again."""
        for name in (
            "_modifier_ledger",
            "_attribute_rows",
            "_protection_rows_cache",
            "_body_modification_rows_cache",
            "_reputation_spent",
            "_spell_casting_skill_row",
            "_bio_strain_breakdown",
        ):
            self.__dict__.pop(name, None)

    @property
    def perception_value(self):
        """The Perception skill's value (it caps aiming and precise attacks),
        or None without the skill."""
        row = (
            self.characterskill_set.with_skill()
            .filter(skill__name_en="Perception")
            .first()
        )
        return row.value if row is not None else None

    def spell_casting_skill_row(self):
        """The character's Spell Casting row (with its skill), or None; loaded
        once per character object, as every spell's dice need it (reset by
        ``clear_aspect_modifiers_cache``)."""
        if "_spell_casting_skill_row" not in self.__dict__:
            self._spell_casting_skill_row = (
                self.characterskill_set.with_skill()
                .filter(skill__name_en="Spell Casting")
                .first()
            )
        return self._spell_casting_skill_row

    # Character sheet counters. Each method applies one click to the locked,
    # freshly read row and saves only its own fields (``change_counters``).

    def modify_arcana(self, mode):
        def change(character):
            arcana = character.current_arcana
            if mode == "restore":
                character.arcana = min(arcana + 1, character.max_arcana)
            elif mode == "use":
                character.arcana = max(arcana - 1, 0)

        self.change_counters(["arcana"], change)

    def spend_arcana(self, cost):
        """Spend ``cost`` arcana if the character has that much; returns whether
        it did (the arcana it has is read under the lock)."""

        def change(character):
            arcana = character.current_arcana
            if cost > arcana:
                return False
            character.arcana = arcana - cost
            return True

        return self.change_counters(["arcana"], change)

    def modify_grace(self, mode):
        step = {"restore": 1, "use": -1}.get(mode, 0)

        def change(character):
            character.grace += step

        self.change_counters(["grace"], change)

    def modify_attitude(self, mode):
        """Raise or lower the attitude by 5, within 0 to 100."""

        def change(character):
            if mode == "restore":
                character.attitude = min(character.attitude + 5, 100)
            elif mode == "use":
                character.attitude = max(character.attitude - 5, 0)

        self.change_counters(["attitude"], change)

    def modify_dice(self, mode):
        """Handle ``add_<kind>``/``remove_<kind>`` for bonus, destiny and reroll."""
        action, _sep, kind = mode.partition("_")
        field = {
            "bonus": "bonus_dice_used",
            "destiny": "destiny_dice_used",
            "reroll": "rerolls_used",
        }.get(kind)
        step = {"add": -1, "remove": 1}.get(action)
        if not (field and step):
            return

        def change(character):
            setattr(character, field, getattr(character, field) + step)

        self.change_counters([field], change)

    #: The horror tracks ``modify_stress`` changes (a handler may change two).
    STRESS_FIELDS = ("stress", "base_stress", "quirks_gained", "quirks_healed")

    def modify_stress(self, kind, mode):
        """Change one of the horror tracks; unknown kinds are ignored."""
        if kind not in self.STRESS_FIELDS:
            return
        self.change_counters(
            self.STRESS_FIELDS,
            lambda character: getattr(character, f"_modify_{kind}")(mode),
        )

    def _modify_stress(self, mode):
        if mode == "gain":
            # Stored stress may lie below the base stress (lineage, gained in
            # play, modifiers); a gain starts from what the sheet shows.
            if self.stress < self.max_stress:
                self.stress = min(
                    self.max_stress, max(self.stress, self.calculated_base_stress) + 1
                )
        elif mode == "remove":
            # Stress never drops below the base stress (lineage, gained in
            # play and modifiers).
            if self.stress > self.calculated_base_stress:
                self.stress -= 1

    def _modify_base_stress(self, mode):
        """Change the base stress gained in play (``base_stress``); the whole
        base stress stays at most the maximum."""
        if mode == "gain":
            if self.calculated_base_stress < self.max_stress:
                self.base_stress += 1
                self.stress = max(self.stress, self.calculated_base_stress)
        elif mode == "remove":
            if self.base_stress > 0:
                self.base_stress -= 1

    def _modify_quirks_gained(self, mode):
        # Healed quirks can never exceed gained quirks.
        if mode == "gain":
            self.quirks_gained += 1
        elif mode == "remove" and self.quirks_gained > 0:
            self.quirks_gained -= 1
            if self.quirks_gained < self.quirks_healed:
                self.quirks_healed = self.quirks_gained

    def _modify_quirks_healed(self, mode):
        if mode == "gain":
            if self.quirks_healed < self.quirks_gained:
                self.quirks_healed += 1
        elif mode == "remove" and self.quirks_healed > 0:
            self.quirks_healed -= 1

    def _first_extension(self, extension_type) -> Extension:
        """The earliest non-mandatory extension of a type; reads prefetched
        ``extensions`` instead of querying when they are loaded."""
        prefetched = getattr(self, "_prefetched_objects_cache", {}).get("extensions")
        if prefetched is None:
            return self.extensions.filter(
                is_mandatory=False, type=extension_type
            ).earliest("id")
        matching = [
            e for e in prefetched if not e.is_mandatory and e.type == extension_type
        ]
        if not matching:
            raise Extension.DoesNotExist("Extension matching query does not exist.")
        return min(matching, key=lambda e: e.id)

    def get_epoch(self) -> Extension:
        return self._first_extension("e")

    @property
    def world(self):
        try:
            return self._first_extension("w")
        except Extension.DoesNotExist:
            return None

    @cached_property
    def image_world_id(self):
        """The id of its world extension, whose template images it shows
        (``Template.image_for``), cached for the instance; 0 without a world,
        which stands for the templates' own images."""
        world = self.world
        return world.pk if world else 0

    @cached_property
    def extension_enabled(self):
        """Identifiers of the character's extensions, cached for the instance."""
        return {e.identifier: True for e in self.extensions.all()}

    # Reputation

    @property
    def reputation_spent(self):
        """The cost of the character's templates: from the ledger's rows when
        it is loaded, else one query, kept per character object."""
        ledger = self.__dict__.get("_modifier_ledger")
        if ledger is not None:
            return sum(row.template.cost for row in ledger.templates.values())
        spent = self.__dict__.get("_reputation_spent")
        if spent is None:
            spent = self._reputation_spent = (
                self.charactertemplate_set.aggregate(Sum("template__cost"))[
                    "template__cost__sum"
                ]
                or 0
            )
        return spent

    @property
    def reputation_available(self):
        return self.reputation - self.reputation_spent

    @property
    def reputation_gained(self):
        campaign_points = (
            self.pc_or_npc_campaign.starting_template_points
            if self.pc_or_npc_campaign
            else 0
        )
        return self.reputation - self.lineage.template_points - campaign_points

    def award_reputation(self, amount, reason="", awarded_by=None):
        """Add (or, with a negative amount, correct) reputation and log the award."""

        def change(character):
            character.reputation += amount

        with transaction.atomic():
            self.change_counters(["reputation"], change)
            return self.reputation_awards.create(
                amount=amount, reason=reason, awarded_by=awarded_by
            )

    def set_initial_reputation(self, initial_reputation=None):
        self.reputation = (
            self.reputation_spent if initial_reputation is None else initial_reputation
        )
        self.save()

    @property
    def remaining_template_points(self):
        spent_points = self.reputation_spent
        campaign_points = (
            self.pc_or_npc_campaign.starting_template_points
            if self.pc_or_npc_campaign
            else 0
        )
        return self.lineage.template_points + campaign_points - spent_points

    # Languages and Contacts
    @property
    def max_languages(self):
        return self.languages_breakdown().total

    @property
    def max_contacts(self):
        return self.contacts_breakdown().total

    @property
    def has_contact_limit(self):
        """Whether ``max_contacts`` limits the contacts. It does for player
        characters (and predefined ones a player may take), not for plot NPCs:
        an NPC may have any number of contacts."""
        return not self.is_plot_npc

    # Civic score (Sternlos)
    @property
    def civic_score(self):
        """The civic score the sheet shows: templates and the change in play,
        clamped to ``CIVIC_SCORE_MIN``..``CIVIC_SCORE_MAX``."""
        return min(
            CIVIC_SCORE_MAX,
            max(CIVIC_SCORE_MIN, self.civic_score_breakdown().total),
        )

    @property
    def civic_stars(self):
        """0 (unrated) to 5 stars, one per started 20 points."""
        return civic_stars_for(self.civic_score)

    def set_civic_score(self, value):
        """Set ``civic_score_gained`` so that ``civic_score`` is ``value``
        (clamped to the range); does not save."""
        value = min(CIVIC_SCORE_MAX, max(CIVIC_SCORE_MIN, value))
        from_modifiers = self.civic_score_breakdown().total - self.civic_score_gained
        self.civic_score_gained = value - from_modifiers

    def modify_civic_score(self, step):
        """Change the shown civic score by ``step`` and save; the result stays
        in the range, a step past its end stops there."""
        self.change_counters(
            ["civic_score_gained"],
            lambda character: character.set_civic_score(character.civic_score + step),
        )

    def save_civic_score(self, value):
        """``set_civic_score`` on the current row, saved."""
        self.change_counters(
            ["civic_score_gained"],
            lambda character: character.set_civic_score(value),
        )

    # Horror
    @property
    def calculated_base_stress(self):
        """
        This is worded differently from other base_ aspects.
        The reason is, that the aspect itself is named base,
        and it can be modified by the player *and* by templates etc.
        """
        return self.base_stress_breakdown().total

    @property
    def available_stress(self):
        return self.max_stress - max(self.stress, self.calculated_base_stress)

    @property
    def max_stress(self):
        return self.max_stress_breakdown().total

    @property
    def quirks(self):
        return Quirk.objects.filter(characterquirk__character=self)

    def add_quirk(self, quirk):
        self.characterquirk_set.get_or_create(quirk=quirk)
        self.clear_aspect_modifiers_cache()

    def remove_quirk(self, quirk):
        self.characterquirk_set.filter(quirk=quirk).delete()
        self.clear_aspect_modifiers_cache()

    @property
    def quirks_active(self):
        return self.quirks_gained - self.quirks_healed

    @property
    def quirks_need_to_be_chosen(self):
        qa = self.quirks_active - self.quirks.count()
        return qa if qa >= 0 else 0

    @property
    def is_consumed_by_dread(self):
        return self.stress >= self.max_stress

    # Magic
    @property
    def spell_points(self):
        return self.spell_points_breakdown().total

    @property
    def spell_points_spent(self):
        base_cost = self.characterspell_set.aggregate(
            total=Coalesce(Sum("spell__spell_point_cost"), Value(0))
        )
        template_cost = self.characterspell_set.annotate(
            template_sum=Coalesce(
                Sum("characterspelltemplate__spell_template__spell_point_cost"),
                Value(0),
            )
        ).aggregate(total=Coalesce(Sum("template_sum"), Value(0)))
        return base_cost["total"] + template_cost["total"]

    @property
    def spell_points_available(self):
        return self.spell_points - self.spell_points_spent

    @property
    def unlocked_spell_origins(self):
        """The spell origins counted modifiers unlock (``modifier_ledger``)."""
        return SpellOrigin.objects.filter(
            id__in=self.modifier_ledger().spell_origin_ids
        )

    @property
    def max_arcana(self):
        return self.max_arcana_breakdown().total

    @property
    def current_arcana(self):
        """The stored arcana, never above the max: a source that gave max arcana
        (equipped riot gear, a powered body modification, a quirk) may be gone
        since they were restored. Templates move the stored arcana with the max
        (``counters_following_max``)."""
        return max(min(self.arcana, self.max_arcana), 0)

    @property
    def arcana_used(self):
        return self.max_arcana - self.current_arcana

    # Body Modifications

    @property
    def bio_strain(self):
        return self.bio_strain_breakdown().total

    @property
    def energy_produced(self):
        return self.energy_produced_breakdown().total

    @property
    def energy_consumed(self):
        return self.energy_consumed_breakdown().total

    def sockets(self, location_identifier):
        return self.sockets_breakdown(location_identifier).total

    @property
    def sockets_head(self):
        return self.sockets("head")

    @property
    def sockets_torso(self):
        return self.sockets("torso")

    @property
    def sockets_left_arm(self):
        return self.sockets("left_arm")

    @property
    def sockets_right_arm(self):
        return self.sockets("right_arm")

    @property
    def sockets_left_leg(self):
        return self.sockets("left_leg")

    @property
    def sockets_right_leg(self):
        return self.sockets("right_leg")

    # Dice and Rolls

    @property
    def minimum_roll(self):
        return self.minimum_roll_breakdown().total

    @property
    def bonus_dice(self):
        return self.bonus_dice_breakdown().total

    @property
    def destiny_dice(self):
        return self.destiny_dice_breakdown().total

    @property
    def rest_minimum_roll(self):
        return self.rest_minimum_roll_breakdown().total

    @property
    def spell_minimum_roll(self):
        return self.spell_minimum_roll_breakdown().total

    @property
    def rerolls(self):
        return self.rerolls_breakdown().total

    @property
    def bonus_dice_free(self):
        return self.bonus_dice - self.bonus_dice_used

    @property
    def destiny_dice_free(self):
        return self.destiny_dice - self.destiny_dice_used

    @property
    def rerolls_free(self):
        return self.rerolls - self.rerolls_used

    @property
    def stress_test_dice(self):
        return self.get_attribute_value("willpower") + self.get_attribute_value("logic")

    # Combat

    @property
    def actions(self):
        return self.actions_breakdown().total

    @property
    def combat_walking_range(self):
        return self.get_attribute_value("quickness") + 1

    @property
    def combat_running_range(self):
        return self.get_attribute_value("quickness") + 5

    @property
    def combat_crawling_range(self):
        return int(math.ceil(self.get_attribute_value("quickness") / 2)) + 1

    @property
    def base_protection(self):
        return self.base_protection_breakdown().total

    def _protection_rows(self):
        """``(riot gear protection, the equipped row it counts for, used)`` for
        each protection of each equipped riot gear row that is not broken (a
        broken one gives no protection, ``CharacterRiotGear.is_broken``). Loaded
        once per character object, two queries at most (reset by
        ``clear_aspect_modifiers_cache``)."""
        cached = self.__dict__.get("_protection_rows_cache")
        if cached is not None:
            return cached
        equipped = [row for row in self._equipped_riot_gear() if not row.is_broken]
        rows = []
        if equipped:
            # Used protection counts on the first equipped row of a riot gear.
            first = {}
            for row in sorted(equipped, key=lambda row: row.pk):
                first.setdefault(row.riot_gear_id, row)
            protections = defaultdict(list)
            for protection in RiotGearProtection.objects.filter(
                riot_gear_id__in=first
            ).select_related("protection_type"):
                protections[protection.riot_gear_id].append(protection)
            used = defaultdict(int)
            if protections:
                from apps.characters.models.gear import (
                    CharacterRiotGearProtectionUsed,
                )

                for spent in CharacterRiotGearProtectionUsed.objects.filter(
                    character_riot_gear__in=list(first.values())
                ):
                    used[(spent.character_riot_gear_id, spent.protection_type_id)] += (
                        spent.value
                    )
            for row in equipped:
                for protection in protections[row.riot_gear_id]:
                    protection.riot_gear = row.riot_gear
                    owner = first[row.riot_gear_id]
                    rows.append(
                        (protection, used[(owner.pk, protection.protection_type_id)])
                    )
            rows.sort(key=lambda item: (item[0].protection_type.ordering, item[0].pk))
        self._protection_rows_cache = rows
        return rows

    @property
    def total_protection_available(self):
        """
        Returns the following structure:
        [{
          "riot_gear_protection": riot_gear_protection_object,
          "available_protection": available_protection,
          "used_protection": used_protection,
        },]
        Only considers equipped riot gear.
        """
        res = []
        for protection, used_protection in self._protection_rows():
            available_protection = protection.value - used_protection
            if available_protection or used_protection:
                res.append(
                    {
                        "riot_gear_protection": protection,
                        "available_protection": available_protection,
                        "used_protection": used_protection,
                    }
                )
        return res

    @property
    def total_encumbrance(self):
        return -sum(entry.amount for entry in self.encumbrance_entries())

    @property
    def evasion(self):
        return self.evasion_breakdown().total

    # The biostrain reaches the wound roll through Endurance only (``bio_strain_tier``).

    @property
    def rest_wound_dice(self):
        return max(
            self.get_attribute_value("resistance")
            + self.get_attribute_value("endurance")
            + self.get_attribute_value("willpower"),
            0,
        )

    @property
    def rest_arcana_dice(self):
        return (
            self.get_attribute_value("charm")
            + self.get_attribute_value("conscientiousness")
            + self.get_attribute_value("willpower")
        )

    @property
    def rest_stress_dice(self):
        return self.get_attribute_value("willpower") + self.get_attribute_value("logic")

    @property
    def weaponless_attack_dice(self):
        bonus = 1 if self.get_attribute_value("quickness") > 2 else 0
        return self.characterskill_set.hand_to_hand_combat_skill().value + bonus

    @property
    def weaponless_piercing(self):
        return 1 if self.get_attribute_value("strength") > 2 else 0

    @property
    def max_health(self):
        return self.max_health_breakdown().total

    @property
    def wounds_taken(self):
        return self.max_health - self.health

    @property
    def max_concealment(self):
        ic = (
            self.characteritem_set.aggregate(Max("item__concealment"))[
                "item__concealment__max"
            ]
            or 0
        )
        rc = (
            self.characterriotgear_set.aggregate(Max("riot_gear__concealment"))[
                "riot_gear__concealment__max"
            ]
            or 0
        )
        wc = 0
        for w in self.characterweapon_set.all():
            if "concealment" in w.modified_keywords:
                wc = max(wc, w.modified_keywords["concealment"]["value"])
        return max(ic, rc, wc)

    def randomize(self, reputation):
        with self.counters_following_max():
            while reputation > 0:
                template = (
                    Template.objects.choosable_for(self)
                    .for_extensions(self.extensions)
                    .order_by("?")
                    .first()
                )
                self.charactertemplate_set.create(template=template)
                reputation -= template.cost
        for _n in range(2):
            self.characterriotgear_set.create(
                riot_gear=RiotGear.objects.for_extensions(self.extensions)
                .order_by("?")
                .first()
            )
        for _n in range(3):
            self.characterweapon_set.create(
                weapon=Weapon.objects.for_extensions(self.extensions)
                .order_by("?")
                .first()
            )
        for _n in range(12):
            self.characteritem_set.create(
                item=Item.objects.for_extensions(self.extensions).order_by("?").first(),
                quantity=random.randint(1, 3),
            )
        self.clear_aspect_modifiers_cache()
