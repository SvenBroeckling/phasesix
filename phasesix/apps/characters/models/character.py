"""The character itself, plus pronouns and contacts."""

import itertools
import math
import os
import random
import uuid
from decimal import ROUND_FLOOR, Decimal

from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.db import models, transaction
from django.db.models import Max, Sum, Value
from django.db.models.functions import Coalesce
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
    RiotGearModifier,
    RiotGearProtection,
    Weapon,
)
from apps.body_modifications.models import BodyModificationModifier
from apps.campaigns.ws_rooms import room_name
from apps.horror.models import Quirk, QuirkModifier
from apps.magic.models import SpellOrigin
from apps.pantheon.models import PriestAction
from apps.rules.models import Extension, Template, TemplateModifier
from apps.worlds.unique_slugify import unique_slugify
from phasesix.models import ModelWithImage, PhaseSixModel
from phasesix.utils import static_thumbnail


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

        return self.select_related("campaign").prefetch_related(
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


class HealthTrackMixin:
    """Health and boost clicks shared by characters and their foes."""

    def modify_health(self, mode):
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
        self.save()


class Character(HealthTrackMixin, ModelWithImage, PhaseSixModel):
    objects = CharacterQuerySet.as_manager()
    image_upload_to = "character_images"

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
    attitude = models.IntegerField(_("attitude"), default=50)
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

    reputation = models.IntegerField(_("reputation"), default=0)

    health = models.IntegerField(_("health"), default=6)
    boost = models.IntegerField(_("boost"), default=0)
    arcana = models.IntegerField(_("arcana"), default=3)
    base_stress = models.IntegerField(_("base stress"), default=0)
    stress = models.IntegerField(_("stress"), default=0)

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

    def save(self, **kwargs):
        if not self.slug:
            unique_slugify(self, str(self.name))
        super().save(**kwargs)

    def may_edit(self, user):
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
        creator, the GM of the plot's campaign and the plot's editors.

        An unclaimed predefined character's sheet is also for whoever may pick
        it (``may_pick``), read only.
        """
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

    def get_image_url(self, geometry="180", crop="center"):
        if self.image:
            return get_thumbnail(
                self.image, geometry, crop=self.get_image_crop(crop), quality=99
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
        """Copy the character; ``is_pregen`` defaults to this one's flag."""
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
                created_by=created_by or self.created_by,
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
                bonus_dice_used=self.bonus_dice_used,
                destiny_dice_used=self.destiny_dice_used,
                rerolls_used=self.rerolls_used,
                latest_initiative=self.latest_initiative,
                quirks_gained=self.quirks_gained,
                quirks_healed=self.quirks_healed,
                cloned_from=self,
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

            for note in self.characternote_set.all():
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

    def _load_all_aspect_modifiers(self):
        """Load all aspect modifiers at once to prevent N+1 queries"""
        if not hasattr(self, "_aspect_modifiers_cache"):
            template_modifiers = (
                TemplateModifier.objects.for_character(self)
                .values("aspect")
                .annotate(total=Sum("aspect_modifier"))
            )
            riotgear_modifiers = (
                RiotGearModifier.objects.for_character(self)
                .values("aspect")
                .annotate(total=Sum("aspect_modifier"))
            )
            quirk_modifiers = (
                QuirkModifier.objects.for_character(self)
                .values("aspect")
                .annotate(total=Sum("aspect_modifier"))
            )
            body_modifiers = (
                BodyModificationModifier.objects.for_character(self)
                .values("aspect")
                .annotate(total=Sum("aspect_modifier"))
            )

            self._aspect_modifiers_cache = {}

            for modifier_list in [
                template_modifiers,
                riotgear_modifiers,
                quirk_modifiers,
                body_modifiers,
            ]:
                for item in modifier_list:
                    aspect = item["aspect"]
                    value = item["total"] or 0
                    if aspect not in self._aspect_modifiers_cache:
                        self._aspect_modifiers_cache[aspect] = 0
                    self._aspect_modifiers_cache[aspect] += value

        return self._aspect_modifiers_cache

    def get_aspect_modifier(self, aspect_name):
        """Get the combined aspect modifier value with caching to reduce queries"""
        modifiers = self._load_all_aspect_modifiers()
        return modifiers.get(aspect_name, 0)

    def get_attribute_value(self, attribute_identifier):
        return self.characterattribute_set.get(
            attribute__identifier=attribute_identifier
        ).value

    def attributes(self) -> dict:
        return {
            a.attribute.identifier: a.value
            for a in self.characterattribute_set.prefetch_related("attribute")
        }

    def _load_knowledge_dict(self):
        kd = {}
        knowledge_modifiers = TemplateModifier.objects.filter(
            template__charactertemplate__character=self, knowledge__isnull=False
        ).annotate(total=Sum("knowledge_modifier"))

        for km in knowledge_modifiers:
            kd[km.knowledge] = km.total or 0

        return kd

    def knowledge_dict(self):
        """Return a dict of knowledge modifiers"""
        if not hasattr(self, "_knowledge_dict"):
            self._knowledge_dict_cache = self._load_knowledge_dict()
        return self._knowledge_dict_cache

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
            self._hand_tokens_over(previous_owner_id, user)
            # The previous owner's archive is not the new one's.
            self.archived_at = None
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

    def _hand_tokens_over(self, previous_owner_id, user):
        """The table tokens of this character and of its pets: the previous
        owner no longer controls them, ``user`` (a new player; None when the
        character goes back to the plot) does. Controllers the game master
        added by hand stay."""
        from apps.table.models import TableObject

        tokens = TableObject.objects.filter(
            models.Q(character=self) | models.Q(character_foe__character=self)
        ).values_list("pk", flat=True)
        controllers = TableObject.controlled_by.through.objects
        if previous_owner_id is not None:
            controllers.filter(
                tableobject_id__in=tokens, user_id=previous_owner_id
            ).delete()
        if user is not None:
            controllers.bulk_create(
                (
                    TableObject.controlled_by.through(
                        tableobject_id=token, user_id=user.pk
                    )
                    for token in tokens
                ),
                ignore_conflicts=True,
            )

    def remove_from_campaign(self):
        """A PC leaves its campaign; an NPC leaves the campaign plot.

        The tokens of a PC and of its pets stay on the tables, but its player
        no longer controls them (``_hand_tokens_over``, as when it changes
        player); controllers the game master added by hand stay.
        """
        with transaction.atomic():
            if self.campaign is not None:
                self._hand_tokens_over(self.created_by_id, None)
                self.campaign = None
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
        return any(
            [
                TemplateModifier.objects.for_character(self).allows_priest_actions(),
                RiotGearModifier.objects.for_character(self).allows_priest_actions(),
                QuirkModifier.objects.for_character(self).allows_priest_actions(),
                BodyModificationModifier.objects.for_character(
                    self
                ).allows_priest_actions(),
            ]
        )

    @property
    def is_magical(self):
        return self.max_arcana > 0 or self.spell_points > 0

    @property
    def skills(self):
        return self.characterskill_set.for_extensions(self.extensions)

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

    def add_template(self, template):
        if not self.charactertemplate_set.filter(template=template).exists():
            self.charactertemplate_set.create(template=template)
            self.clear_aspect_modifiers_cache()

    def remove_template(self, template):
        self.charactertemplate_set.filter(template=template).delete()
        self.clear_aspect_modifiers_cache()

    def clear_aspect_modifiers_cache(self):
        """Clear the aspect modifiers cache to force recalculation"""
        if hasattr(self, "_aspect_modifiers_cache"):
            del self._aspect_modifiers_cache
        if hasattr(self, "_attribute_modifiers_cache"):
            del self._attribute_modifiers_cache

    # Character sheet counters. Each method applies one click and saves.

    def modify_arcana(self, mode):
        if mode == "restore":
            if self.arcana < self.max_arcana:
                self.arcana += 1
        elif mode == "use":
            if self.arcana > 0:
                self.arcana -= 1
        self.save()

    def modify_grace(self, mode):
        if mode == "restore":
            self.grace += 1
        elif mode == "use":
            self.grace -= 1
        self.save()

    def modify_attitude(self, mode):
        if mode == "restore":
            self.attitude += 5
        elif mode == "use":
            self.attitude -= 5
        self.save()

    def modify_dice(self, mode):
        """Handle ``add_<kind>``/``remove_<kind>`` for bonus, destiny and reroll."""
        action, _sep, kind = mode.partition("_")
        field = {
            "bonus": "bonus_dice_used",
            "destiny": "destiny_dice_used",
            "reroll": "rerolls_used",
        }.get(kind)
        step = {"add": -1, "remove": 1}.get(action)
        if field and step:
            setattr(self, field, getattr(self, field) + step)
        self.save()

    def modify_stress(self, kind, mode):
        """Change one of the horror tracks; unknown kinds are ignored."""
        handler = {
            "stress": self._modify_stress,
            "base_stress": self._modify_base_stress,
            "quirks_gained": self._modify_quirks_gained,
            "quirks_healed": self._modify_quirks_healed,
        }.get(kind)
        if handler is not None:
            handler(mode)
            self.save()

    def _modify_stress(self, mode):
        if mode == "gain":
            if self.stress < self.max_stress:
                self.stress += 1
        elif mode == "remove":
            if self.stress > self.base_stress:
                self.stress -= 1

    def _modify_base_stress(self, mode):
        if mode == "gain":
            if self.base_stress < self.max_stress:
                self.base_stress += 1
                if self.stress < self.base_stress:
                    self.stress = self.base_stress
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
    def extension_enabled(self):
        """Identifiers of the character's extensions, cached for the instance."""
        return {e.identifier: True for e in self.extensions.all()}

    # Reputation

    @property
    def reputation_spent(self):
        ts = self.charactertemplate_set.aggregate(Sum("template__cost"))
        tc = ts["template__cost__sum"] if ts is not None else 0
        return tc or 0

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
        self.reputation += amount
        self.save(update_fields=["reputation"])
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
        spent_points = (
            self.charactertemplate_set.aggregate(Sum("template__cost"))[
                "template__cost__sum"
            ]
            or 0
        )
        campaign_points = (
            self.pc_or_npc_campaign.starting_template_points
            if self.pc_or_npc_campaign
            else 0
        )
        return self.lineage.template_points + campaign_points - spent_points

    # Languages and Contacts
    @property
    def max_languages(self):
        base = self.lineage.base_languages + self.get_aspect_modifier("base_languages")
        return (
            base
            + self.get_attribute_value("education")
            + self.get_attribute_value("logic")
        )

    @property
    def max_contacts(self):
        base = self.lineage.base_contacts + self.get_aspect_modifier("base_contacts")
        return (
            base
            + self.get_attribute_value("charm")
            + self.get_attribute_value("attractiveness")
        )

    # Horror
    @property
    def calculated_base_stress(self):
        """
        This is worded differently from other base_ aspects.
        The reason is, that the aspect itself is named base,
        and it can be modified by the player *and* by templates etc.
        """
        return self.base_stress + self.get_aspect_modifier("base_base_stress")

    @property
    def available_stress(self):
        return self.max_stress - max(self.stress, self.calculated_base_stress)

    @property
    def max_stress(self):
        return self.lineage.base_max_stress + self.get_aspect_modifier(
            "base_max_stress"
        )

    @property
    def quirks(self):
        return Quirk.objects.filter(characterquirk__character=self)

    def add_quirk(self, quirk):
        self.characterquirk_set.get_or_create(quirk=quirk)

    def remove_quirk(self, quirk):
        self.characterquirk_set.filter(quirk=quirk).delete()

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
        return self.lineage.base_spell_points + self.get_aspect_modifier(
            "base_spell_points"
        )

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
        t = TemplateModifier.objects.for_character(self).unlocked_spell_origins()
        r = RiotGearModifier.objects.for_character(self).unlocked_spell_origins()
        q = QuirkModifier.objects.for_character(self).unlocked_spell_origins()
        b = BodyModificationModifier.objects.for_character(
            self
        ).unlocked_spell_origins()
        return SpellOrigin.objects.filter(id__in=itertools.chain(t, r, q, b))

    @property
    def max_arcana(self):
        return self.lineage.base_max_arcana + self.get_aspect_modifier(
            "base_max_arcana"
        )

    @property
    def arcana_used(self):
        return self.max_arcana - self.arcana

    # Body Modifications

    @property
    def bio_strain(self):
        bm_sum = (
            self.characterbodymodification_set.filter(
                body_modification__bio_strain__isnull=False
            ).aggregate(Sum("body_modification__bio_strain"))[
                "body_modification__bio_strain__sum"
            ]
            or 0
        )
        return (
            self.lineage.base_bio_strain
            + self.get_aspect_modifier("base_bio_strain")
            + bm_sum
        )

    @property
    def energy_produced(self):
        bm_sum = (
            self.characterbodymodification_set.filter(
                is_active=True,
                body_modification__energy_consumption_ma__isnull=False,
                body_modification__energy_consumption_ma__lt=0,
            ).aggregate(Sum("body_modification__energy_consumption_ma"))[
                "body_modification__energy_consumption_ma__sum"
            ]
            or 0
        )
        return (
            self.lineage.base_energy
            + self.get_aspect_modifier("base_energy")
            + abs(bm_sum)
        )

    @property
    def energy_consumed(self):
        bm_sum = (
            self.characterbodymodification_set.filter(
                is_active=True,
                body_modification__energy_consumption_ma__isnull=False,
                body_modification__energy_consumption_ma__gt=0,
            ).aggregate(Sum("body_modification__energy_consumption_ma"))[
                "body_modification__energy_consumption_ma__sum"
            ]
            or 0
        )
        return abs(bm_sum)

    def sockets(self, location_identifier):
        bm_sum = (
            self.characterbodymodification_set.filter(
                socket_location__identifier=location_identifier
            ).aggregate(Sum("socket_amount"))["socket_amount__sum"]
            or 0
        )
        return (
            getattr(self.lineage, f"base_sockets_{location_identifier}")
            + self.get_aspect_modifier(f"base_sockets_{location_identifier}")
            - bm_sum
        )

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
        return self.lineage.base_minimum_roll + self.get_aspect_modifier(
            "base_minimum_roll"
        )

    @property
    def bonus_dice(self):
        return self.lineage.base_bonus_dice + self.get_aspect_modifier(
            "base_bonus_dice"
        )

    @property
    def destiny_dice(self):
        return self.lineage.base_destiny_dice + self.get_aspect_modifier(
            "base_destiny_dice"
        )

    @property
    def rerolls(self):
        return self.lineage.base_rerolls + self.get_aspect_modifier("base_rerolls")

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
        return self.lineage.base_actions + self.get_aspect_modifier("base_actions")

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
        return self.lineage.base_protection + self.get_aspect_modifier(
            "base_protection"
        )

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
        rgp = RiotGearProtection.objects.filter(
            riot_gear__characterriotgear__character=self,
            riot_gear__characterriotgear__is_equipped=True,
        ).order_by("protection_type__ordering")
        res = []
        for r in rgp:
            character_riot_gear = self.characterriotgear_set.filter(
                riot_gear=r.riot_gear, is_equipped=True
            ).first()

            used_protection = (
                character_riot_gear.characterriotgearprotectionused_set.filter(
                    protection_type=r.protection_type
                ).aggregate(Sum("value", default=0))["value__sum"]
                if character_riot_gear is not None
                else 0
            )

            available_protection = r.value - used_protection

            if available_protection or used_protection:
                res.append(
                    {
                        "riot_gear_protection": r,
                        "available_protection": available_protection,
                        "used_protection": used_protection,
                    }
                )
        return res

    @property
    def total_encumbrance(self):
        return (
            self.characterriotgear_set.filter(is_equipped=True).aggregate(
                Sum("riot_gear__encumbrance")
            )["riot_gear__encumbrance__sum"]
            or 0
        )

    @property
    def evasion(self):
        character_evasion = int(
            math.ceil(
                (
                    self.get_attribute_value("deftness")
                    + self.get_attribute_value("quickness")
                )
                / 2
            )
        )
        mods = self.get_aspect_modifier("base_evasion")
        return (
            character_evasion
            + self.lineage.base_evasion
            + mods
            - self.total_encumbrance
        )

    @property
    def rest_wound_dice(self):
        return (
            self.get_attribute_value("resistance")
            + self.get_attribute_value("endurance")
            + self.get_attribute_value("willpower")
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
        return self.lineage.base_max_health + self.get_aspect_modifier(
            "base_max_health"
        )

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
