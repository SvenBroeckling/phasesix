import hashlib
import math
import os
import uuid
from decimal import Decimal

from django.apps import apps
from django.conf import settings
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.db import models, transaction
from django.urls import reverse
from django.utils.functional import cached_property
from django.utils.translation import gettext_lazy as _
from sorl.thumbnail import get_thumbnail

from apps.campaigns.ws_rooms import room_name
from apps.homebrew.models import own_homebrew_q
from apps.worlds.unique_slugify import unique_slugify
from phasesix.models import ModelWithImage, image_upload_path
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


def _convert_currency(character, common_unit):
    """Replace a character's money in other currency maps by the common unit."""
    foreign = character.charactercurrency_set.exclude(
        currency_map_unit__currency_map=common_unit.currency_map
    ).select_related("currency_map_unit")
    total = sum(
        (cc.quantity * cc.currency_map_unit.value for cc in foreign), Decimal(0)
    )
    foreign.delete()
    if total:
        own = character.charactercurrency_set.filter(
            currency_map_unit=common_unit
        ).last()
        if own is None:
            own = character.charactercurrency_set.model(
                character=character, currency_map_unit=common_unit
            )
        own.quantity += math.floor(total / common_unit.value)
        own.save()


class CampaignQuerySet(models.QuerySet):
    def for_world(self, world):
        if world is not None:
            return self.filter(world_extension=world.extension)
        return self.all()

    def set_in(self, world):
        """The campaigns set in ``world`` (``resolve.campaign_world``): those of
        its own and, for a world with rules of its own, those without an own
        world on its extension."""
        in_world = models.Q(world=world)
        if world.extension_id:
            in_world |= models.Q(world__isnull=True, world_extension=world.extension_id)
        return self.filter(in_world)

    def viewable_by(self, user):
        """World viewable campaigns and those ``user`` runs or plays in."""
        viewable = models.Q(visibility=Campaign.Visibility.PUBLIC)
        if user.is_authenticated:
            viewable |= models.Q(created_by=user) | models.Q(
                pk__in=self.model.objects.filter(character__created_by=user).values(
                    "pk"
                )
            )
        return self.filter(viewable)

    def archived_by(self, user):
        """The campaigns ``user`` archived for themselves (``CampaignArchive``)."""
        if not user.is_authenticated:
            return self.none()
        return self.filter(archives__user=user)

    def not_archived_by(self, user):
        """Every campaign but those ``user`` archived: what their menu and start
        page list. Other users' archives change nothing."""
        if not user.is_authenticated:
            return self.all()
        return self.exclude(
            models.Exists(
                CampaignArchive.objects.filter(
                    campaign=models.OuterRef("pk"), user=user
                )
            )
        )


class Campaign(ModelWithImage):
    class Visibility(models.TextChoices):
        PUBLIC = "public", _("World viewable")
        PARTICIPANTS = "participants", _("Only participants")

    objects = CampaignQuerySet.as_manager()
    image_upload_to = "campaign_images"
    image = models.ImageField(
        _("image"),
        upload_to=image_upload_path,
        max_length=256,
        blank=True,
        null=True,
    )

    slug = models.SlugField(_("slug"), max_length=220)
    name = models.CharField(_("name"), max_length=80)
    ingame_act_date = models.CharField(
        _("in game act date"), max_length=40, blank=True, null=True
    )

    may_appear_on_start_page = models.BooleanField(
        _("may appear on start page"),
        help_text=_(
            "This campaign may appear on the anonymous start page (i.E. if it has only free images"
        ),
        default=False,
    )

    backdrop_image = models.ImageField(
        _("backdrop image"),
        upload_to="campaign_backdrop_images",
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
    abstract = models.TextField(_("abstract"), blank=True, null=True)

    created_by = models.ForeignKey(
        "auth.User", verbose_name=_("created by"), on_delete=models.CASCADE
    )
    created_at = models.DateTimeField(_("created at"), auto_now_add=True)
    is_favorite = models.BooleanField(_("is favorite"), default=False)

    cloned_from = models.ForeignKey(
        "self",
        verbose_name=_("cloned from"),
        on_delete=models.SET_NULL,
        blank=True,
        null=True,
    )

    epoch_extension = models.ForeignKey(
        "rules.Extension",
        limit_choices_to={"type": "e", "is_mandatory": False},
        on_delete=models.CASCADE,
        related_name="campaign_epoch_set",
        verbose_name=_("Epoch"),
    )
    world_extension = models.ForeignKey(
        "rules.Extension",
        limit_choices_to={"type": "w", "is_mandatory": False},
        on_delete=models.CASCADE,
        related_name="campaign_world_set",
        verbose_name=_("World"),
    )
    world = models.ForeignKey(
        "worlds.World",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="campaigns",
        verbose_name=_("own world"),
        help_text=_(
            "The game master's own world the campaign is set in; empty for a core "
            "world, which comes from the world extension."
        ),
    )
    extensions = models.ManyToManyField(
        "rules.Extension",
        limit_choices_to={"is_mandatory": False, "type": "x"},
        blank=True,
    )
    forbidden_templates = models.ManyToManyField("rules.Template", blank=True)
    starting_template_points = models.IntegerField(
        _("additional starting career points"), default=0
    )

    # Integrations
    roll_on_site = models.BooleanField(
        _("roll on site"),
        help_text=_("Shows dice results on this platform."),
        default=True,
    )
    discord_integration = models.BooleanField(
        _("discord integration"),
        help_text=_("Enables the integration with discord. Requires a webhook url."),
        default=False,
    )
    tale_spire_integration = models.BooleanField(
        _("tale spire integration"),
        help_text=_(
            "Enables TaleSpire integration. All roll links are generated so that the TaleSpire game is accessed."
        ),
        default=False,
    )
    discord_webhook_url = models.URLField(
        _("discord webhook url"),
        max_length=256,
        help_text=_(
            "Create a discord webhook and paste it's url here to display dice results."
        ),
        blank=True,
        null=True,
    )

    currency_map = models.ForeignKey("armory.CurrencyMap", on_delete=models.CASCADE)
    seed_money = models.IntegerField(_("seed money"), default=2000)

    visibility = models.CharField(
        _("visibility"),
        max_length=20,
        choices=Visibility.choices,
        default=Visibility.PUBLIC,
        help_text=_(
            "World viewable: anyone with the link sees the campaign page and can watch "
            "its tables without changing anything. Only participants: only the game "
            "master and the players; the invite link still works."
        ),
    )
    # Copied from the plot on adoption; only asked while there are pregens.
    custom_characters_allowed = models.BooleanField(
        _("Players may also create their own characters"),
        default=True,
        help_text=_(
            "Players who join pick one of the predefined characters. With this "
            "option they may also create a character of their own instead."
        ),
    )
    # The game master closed the getting-started checklist on the plot page.
    getting_started_hidden = models.BooleanField(
        _("getting started checklist hidden"), default=False
    )
    # Keys of the session zero points the game master ticked
    # (``apps.campaigns.session_zero``).
    session_zero_done = models.JSONField(
        _("session zero points done"), default=list, blank=True
    )

    class Meta:
        verbose_name = _("Campaign")
        verbose_name_plural = _("Campaigns")
        ordering = (
            "-is_favorite",
            "-created_at",
        )

    def save(self, **kwargs):
        if not self.slug:
            unique_slugify(self, str(self.name))
        super().save(**kwargs)

    def __str__(self):
        return self.name

    def get_absolute_url(self):
        return reverse("campaigns:detail", kwargs={"slug": self.slug})

    def may_edit(self, user):
        if self.created_by == user:
            return True
        return False

    def characters(self):
        """Player characters and NPCs that belong to this campaign."""
        return self.character_set.model.objects.filter(
            models.Q(campaign=self)
            | models.Q(plot__campaign=self, campaign__isnull=True)
        )

    @cached_property
    def has_pregens(self):
        """Whether the campaign has predefined characters: free ones in its
        plot, or ones players have taken."""
        return self.character_set.model.objects.filter(
            models.Q(campaign=self)
            | models.Q(plot__campaign=self, campaign__isnull=True),
            is_pregen=True,
        ).exists()

    def free_pregens(self):
        """The predefined characters of the campaign plot no player took yet."""
        return self.character_set.model.objects.pregens().filter(plot__campaign=self)

    @property
    def allows_custom_characters(self):
        """Whether joining players may create a character of their own. The
        setting only counts while the campaign has predefined characters: it
        is not even asked otherwise."""
        return self.custom_characters_allowed or not self.has_pregens

    def players(self):
        """The users who own a PC in this campaign."""
        return (
            apps.get_model("auth", "User")
            .objects.filter(character__campaign=self)
            .distinct()
            .order_by("username")
        )

    def is_player(self, user):
        if not user or not user.is_authenticated:
            return False
        return self.character_set.filter(created_by=user).exists()

    def player_characters(self):
        """The player characters of this campaign, without NPCs."""
        return self.character_set.filter(plot__isnull=True)

    def characters_played_by(self, user):
        """The player characters ``user`` plays in this campaign, by name.
        Archived ones (a dead or retired character) don't count, so their
        player may join again with a predefined character."""
        if not user or not user.is_authenticated:
            return self.character_set.none()
        return (
            self.player_characters()
            .not_archived()
            .filter(created_by=user)
            .order_by("name")
        )

    def rule_extensions(self):
        """World, epoch and extensions: what a character of this campaign uses."""
        Extension = apps.get_model("rules", "Extension")
        return Extension.objects.filter(
            models.Q(pk__in=[self.world_extension_id, self.epoch_extension_id])
            | models.Q(pk__in=self.extensions.all())
        )

    def foe_extensions(self):
        """The extensions whose canon foes the campaign offers
        (``Foe.objects.for_campaign``): ``rule_extensions`` and the further
        epochs of its plot (``Plot.epoch_extensions``, epochs only). The
        characters never get those epochs. Lazy: it filters as a subquery."""
        Extension = apps.get_model("rules", "Extension")
        return self.rule_extensions() | Extension.objects.filter(
            pk__in=Extension.objects.filter(
                type=Extension.TYPE_EPOCH, plot_epoch_extension_set__campaign=self
            )
        )

    def plot_scope(self, plot):
        """The epoch and extensions the campaign takes over when it adopts ``plot``.

        A world with a fixed epoch or fixed extensions keeps them, as in the
        creation wizard and ``CampaignSettingsGameForm``.
        """
        world = self.world_extension
        epoch = world.fixed_epoch if world.fixed_epoch_id else plot.epoch_extension
        if world.fixed_extensions.exists():
            extensions = world.fixed_extensions.all()
        else:
            extensions = plot.extensions.filter(is_mandatory=False)
        return epoch, extensions

    def plot_scope_change(self, plot):
        """What adopting ``plot`` changes in the campaign's rules, or None.

        Mandatory core extensions do not count. The player characters follow
        the campaign (``adopt_plot_scope``), so their number is part of it.
        """
        epoch, extensions = self.plot_scope(plot)
        current = set(self.extensions.filter(is_mandatory=False))
        new = set(extensions)
        if epoch.pk == self.epoch_extension_id and current == new:
            return None
        return {
            "old_epoch": self.epoch_extension,
            "new_epoch": epoch,
            "epoch_changes": epoch.pk != self.epoch_extension_id,
            "added": sorted(new - current, key=str),
            "removed": sorted(current - new, key=str),
            "character_count": self.player_characters().count(),
        }

    def adopt_plot_scope(self, plot):
        """Take over the epoch and extensions of ``plot``, with every player character."""
        epoch, extensions = self.plot_scope(plot)
        with transaction.atomic():
            self.epoch_extension = epoch
            self.save(update_fields=["epoch_extension"])
            self.extensions.set(list(extensions))
            self.apply_settings_to_characters(rules=True, currency=False)

    def sync_plot_scope(self):
        """Move the campaign plot to the campaign's epoch and extensions; its
        further epochs stay, without the new epoch."""
        Plot = apps.get_model("plots", "Plot")
        plot = Plot.objects.filter(campaign=self).first()
        if plot is None:
            return
        plot.epoch_extension = self.epoch_extension
        plot.world_extension = self.world_extension
        plot.save(update_fields=["epoch_extension", "world_extension"])
        plot.extensions.set(self.extensions.all())
        # The plot's own epoch is no further one (``Plot.epoch_extensions``).
        plot.epoch_extensions.remove(self.epoch_extension_id)

    def out_of_scope_content(self):
        """Plot foes and forbidden templates outside the campaign's extensions.

        The campaign's own homebrew foes stay in scope, whatever extensions
        they carry, and so do foes of the plot's further epochs
        (``foe_extensions``); templates only count the ``rule_extensions``.
        """
        from apps.rules.models import extension_q

        Foe = apps.get_model("rules", "Foe")
        Template = apps.get_model("rules", "Template")
        plot_foes = Foe.objects.filter(plots__campaign=self).distinct()
        templates = self.forbidden_templates.all()
        return {
            "foes": plot_foes.exclude(
                # Not ``for_extensions``: a foe hidden in the world still matches.
                pk__in=Foe.objects.filter(extension_q(self.foe_extensions()))
            ).exclude(own_homebrew_q(campaign=self)),
            "templates": templates.exclude(
                pk__in=Template.objects.for_extensions(self.rule_extensions())
            ),
        }

    def apply_settings_to_characters(self, rules=True, currency=True):
        """Give every player character the campaign's rules and currency map.

        ``rules`` sets the characters' extensions (world, epoch and extensions),
        ``currency`` their currency map; money in another currency map is
        converted at its value into the common unit of the campaign's map. NPCs
        keep their settings. Returns the number of characters changed.
        """
        CurrencyMapUnit = apps.get_model("armory", "CurrencyMapUnit")
        common_unit = CurrencyMapUnit.objects.filter(
            currency_map=self.currency_map, is_common=True
        ).first()
        extensions = list(self.rule_extensions())
        characters = list(self.player_characters())
        with transaction.atomic():
            for character in characters:
                if rules:
                    character.extensions.set(extensions)
                if not currency or character.currency_map_id == self.currency_map_id:
                    continue
                character.currency_map = self.currency_map
                character.save(update_fields=["currency_map"])
                if common_unit is not None:
                    _convert_currency(character, common_unit)
        return len(characters)

    def is_participant(self, user):
        """The game master or a player."""
        return bool(user and user.is_authenticated) and (
            self.may_edit(user) or self.is_player(user)
        )

    def may_archive(self, user):
        """Each participant, game master or player, archives a campaign for
        themselves only."""
        return self.is_participant(user)

    def is_archived_by(self, user):
        return user.is_authenticated and self.archives.filter(user=user).exists()

    def set_archived_by(self, user, archived):
        if archived:
            CampaignArchive.objects.get_or_create(campaign=self, user=user)
        else:
            self.archives.filter(user=user).delete()

    def session_zero_checklist(self):
        """The session zero points as ``[(SessionZeroPoint, done)]``, in order."""
        from apps.campaigns.session_zero import POINTS

        done = set(self.session_zero_done or ())
        return [(point, point.key in done) for point in POINTS]

    def set_session_zero_point(self, key, done):
        """Tick a session zero point (``done=True``), untick it (``False``)
        or flip it (``None``); returns whether it is ticked now.

        An unknown key raises ``ValueError``. The stored list keeps the
        checklist's order and only known keys. Only the game master ticks;
        the views check that.
        """
        from apps.campaigns.session_zero import KEYS

        if key not in KEYS:
            raise ValueError(f"Unknown session zero point: {key!r}")
        with transaction.atomic():
            stored = (
                Campaign.objects.select_for_update()
                .values_list("session_zero_done", flat=True)
                .get(pk=self.pk)
            )
            ticked = set(stored or ())
            if done is None:
                done = key not in ticked
            ticked.discard(key)
            if done:
                ticked.add(key)
            self.session_zero_done = [k for k in KEYS if k in ticked]
            self.save(update_fields=["session_zero_done"])
        return done

    def toggle_session_zero_point(self, key):
        """Flip a session zero point; returns whether it is ticked now."""
        return self.set_session_zero_point(key, None)

    def may_view(self, user):
        """Anyone may view a world viewable campaign, only participants the others."""
        return self.visibility == self.Visibility.PUBLIC or self.is_participant(user)

    def may_view_settings(self, user):
        """Only the game master and the players see the campaign's settings."""
        return self.may_edit(user) or self.is_player(user)

    def may_view_rolls(self, user):
        """Game master and players see the dice log; anyone does for a public campaign.

        A campaign is public when it may appear on the anonymous start page.
        """
        return (
            self.may_appear_on_start_page or self.may_edit(user) or self.is_player(user)
        )

    @property
    def extension_string(self):
        return ", ".join([e.name for e in self.extensions.all()])

    @property
    def campaign_hash(self):
        return hashlib.sha256(
            f"{self.id}{self.created_at}{self.name}{self.created_by.id}".encode()
        ).hexdigest()

    @property
    def invite_link(self):
        return settings.BASE_URL + reverse(
            "campaigns:detail", kwargs={"slug": self.slug, "hash": self.campaign_hash}
        )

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
        """The (object, image field) the backdrop shows: the campaign's own
        backdrop, else its world's image, else its epoch's. None when none of
        them has a picture."""
        if self.backdrop_image:
            return self, "backdrop_image"
        if self.world_extension.image:
            return self.world_extension, "image"
        if self.epoch_extension.image:
            return self.epoch_extension, "image"
        return None

    def get_backdrop_image_url(self, geometry="600x160", crop="center"):
        """The backdrop's thumbnail URL, None without any picture."""
        source = self.get_backdrop_image_source()
        if source is None:
            return None
        source, field_name = source
        if crop == "center" and hasattr(source, "get_image_crop"):
            crop = source.get_image_crop(crop, field_name)
        return get_thumbnail(
            getattr(source, field_name), geometry, crop=crop, quality=99
        ).url

    def copy_name(self):
        """The name of a clone, so it differs from this campaign at a glance."""
        max_length = self._meta.get_field("name").max_length
        suffix = " " + str(_("(copy)"))
        return self.name[: max_length - len(suffix)] + suffix

    def clone(self):
        with transaction.atomic():
            clone = Campaign(
                name=self.copy_name(),
                ingame_act_date=self.ingame_act_date,
                image=_copy_field_file(self.image),
                image_copyright=self.image_copyright,
                image_copyright_url=self.image_copyright_url,
                image_focal_x=self.image_focal_x,
                image_focal_y=self.image_focal_y,
                may_appear_on_start_page=self.may_appear_on_start_page,
                backdrop_image=_copy_field_file(self.backdrop_image),
                backdrop_copyright=self.backdrop_copyright,
                backdrop_copyright_url=self.backdrop_copyright_url,
                backdrop_image_focal_x=self.backdrop_image_focal_x,
                backdrop_image_focal_y=self.backdrop_image_focal_y,
                abstract=self.abstract,
                created_by=self.created_by,
                is_favorite=self.is_favorite,
                epoch_extension=self.epoch_extension,
                world_extension=self.world_extension,
                # The clone is the same game master's, so it shares their world.
                world=self.world,
                starting_template_points=self.starting_template_points,
                roll_on_site=self.roll_on_site,
                discord_integration=self.discord_integration,
                tale_spire_integration=self.tale_spire_integration,
                discord_webhook_url=self.discord_webhook_url,
                currency_map=self.currency_map,
                seed_money=self.seed_money,
                custom_characters_allowed=self.custom_characters_allowed,
                cloned_from=self,
            )
            clone.slug = None
            clone.save()

            clone.extensions.set(self.extensions.all())
            clone.forbidden_templates.set(self.forbidden_templates.all())

            for cr in self.campaignrecipe_set.all():
                CampaignRecipe.objects.create(campaign=clone, recipe=cr.recipe)

            # Content warnings and own topics come along, nobody's lines and
            # veils, and the session zero starts afresh.
            from apps.content_warnings.lists import copy_campaign_warnings

            copy_campaign_warnings(self, clone)

            # The plot clones the NPCs of its elements; the plot's NPCs that
            # are in no element follow.
            Plot = apps.get_model("plots", "Plot")
            plot = Plot.objects.filter(campaign=self).first()
            if plot:
                npc_map = {}
                new_plot = plot.clone(campaign=clone, npc_map=npc_map)
                Character = apps.get_model("characters", "Character")
                for npc in Character.objects.npcs_of(self).exclude(
                    id__in=list(npc_map)
                ):
                    npc.clone(plot=new_plot)

            return clone

    def get_or_create_plot(self):
        """The campaign plot; a stub plot owned by the game master if it has none."""
        Plot = apps.get_model("plots", "Plot")
        plot = Plot.objects.filter(campaign=self).first()
        if plot is None:
            plot = Plot.objects.create_stub(self)
        return plot

    @property
    def ws_room_name(self) -> str:
        """Websocket room name"""
        return room_name("campaign", self.id)


class CampaignArchive(models.Model):
    """A user archived a campaign for themselves: it leaves their menu and
    start page and shows under "Archived" on their profile. The campaign
    works as before, for them and for everyone else."""

    campaign = models.ForeignKey(
        Campaign, on_delete=models.CASCADE, related_name="archives"
    )
    user = models.ForeignKey(
        "auth.User", on_delete=models.CASCADE, related_name="campaign_archives"
    )
    archived_at = models.DateTimeField(_("archived at"), auto_now_add=True)

    class Meta:
        verbose_name = _("Archived campaign")
        verbose_name_plural = _("Archived campaigns")
        constraints = [
            models.UniqueConstraint(
                fields=["campaign", "user"], name="unique_campaign_archive"
            )
        ]

    def __str__(self):
        return f"{self.campaign} ({self.user})"


class CampaignRecipe(models.Model):
    campaign = models.ForeignKey(Campaign, on_delete=models.CASCADE)
    recipe = models.ForeignKey("potions.Recipe", on_delete=models.CASCADE)

    def may_edit(self, user):
        return self.campaign.may_edit(user)


class Roll(models.Model):
    campaign = models.ForeignKey(
        Campaign, blank=True, null=True, on_delete=models.CASCADE
    )
    character = models.ForeignKey(
        "characters.Character", blank=True, null=True, on_delete=models.CASCADE
    )
    # The pet a roll of its owner's ``character`` is for, if any.
    character_foe = models.ForeignKey(
        "characters.CharacterFoe",
        blank=True,
        null=True,
        on_delete=models.SET_NULL,
        verbose_name=_("pet"),
    )
    created_at = models.DateTimeField(_("created at"), auto_now_add=True)
    header = models.CharField(_("header"), max_length=120, blank=True, null=True)
    description = models.TextField(_("description"), blank=True, null=True)
    roll_string = models.CharField(
        _("roll string"), max_length=20, blank=True, null=True
    )
    # One number per die: up to 100 dice of a table roll
    # (``table_phasesix.dice.MAX_DICE``).
    results_csv = models.CharField(_("results_csv"), max_length=600)

    modifier = models.IntegerField(_("modifier"), default=0)
    minimum_roll = models.IntegerField(_("minimum roll"), default=5)
    # False for an attack in a mode that cannot crit (burst fire): its 11+ dice
    # are plain successes, in the statistics and wherever the roll is shown.
    can_crit = models.BooleanField(_("can crit"), default=True, db_default=True)
    # The roll as the table's dice log keeps it (Taflor's log entry, SPEC
    # §8.5), stored unchanged. Rolls from before the table switch have None,
    # and the roll log maps them to the entry shape.
    entry = models.JSONField(_("log entry"), blank=True, null=True)

    # statistics
    crit_count = models.IntegerField(_("crit count"), default=0)
    crit_sum = models.IntegerField(_("crit sum"), default=0)
    exploded_dice_count = models.IntegerField(_("exploded dice count"), default=0)
    exploded_dice_sum = models.IntegerField(_("exploded dice sum"), default=0)
    highest_single_roll = models.IntegerField(_("highest single roll"), default=0)
    successes_count = models.IntegerField(_("successes count"), default=0)
    successes_sum = models.IntegerField(_("successes sum"), default=0)
    fails_count = models.IntegerField(_("fails count"), default=0)
    fails_sum = models.IntegerField(_("fails sum"), default=0)
    total_sum = models.IntegerField(_("total sum"), default=0)

    class Meta:
        ordering = ("-created_at",)
        indexes = [models.Index(fields=["created_at"])]

    def save(self, *args, **kwargs):
        dice_list = [int(v) for v in self.results_csv.strip().split(",") if v]
        successes = [v for v in dice_list if v >= self.minimum_roll]
        fails = [v for v in dice_list if v < self.minimum_roll]
        # Only a W6 explodes, and a crit is an exploded W6 (11+); a d12's 11
        # is neither.
        d6 = self.die_sides in (6, None)
        exploded = [v for v in dice_list if v >= 6] if d6 else []
        crits = [v for v in dice_list if v >= 11] if self.shows_crits else []

        self.crit_count = len(crits)
        self.crit_sum = sum(crits)
        self.exploded_dice_count = len(exploded)
        self.exploded_dice_sum = sum(exploded)
        self.highest_single_roll = max(dice_list, default=0)
        self.successes_count = len(successes)
        self.successes_sum = sum(successes)
        self.fails_count = len(fails)
        self.fails_sum = sum(fails)
        self.total_sum = sum(dice_list) + self.modifier
        super().save(*args, **kwargs)

    def __str__(self):
        return self.header

    def get_sum(self):
        return sum(self.get_dice_list()) + self.modifier

    @property
    def shows_crits(self):
        """Whether a die of 11+ is a crit: a W6 roll in a mode that can crit.
        Other dice never explode, so their 11 is a plain success."""
        return self.can_crit and self.die_sides in (6, None)

    @property
    def die_sides(self):
        """The sides of the rolled dice from ``roll_string`` ("3d6+1": 6), None
        without one (then it was a W6 roll)."""
        try:
            kind = (self.roll_string or "").split("d", 1)[1]
            return int(kind.replace("-", "+").split("+", 1)[0])
        except (IndexError, ValueError):
            return None

    def get_dice_list(self):
        return [int(v) for v in self.results_csv.strip().split(",") if v]
