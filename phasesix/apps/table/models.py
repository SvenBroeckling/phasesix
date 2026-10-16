import posixpath
import uuid

from django.conf import settings
from django.db import models
from django.urls import reverse
from django.utils.translation import gettext_lazy as _

from phasesix.models import PhaseSixModel


def table_cloth_upload_path(instance, filename):
    return posixpath.join("table", str(instance.pk), filename)


class Table(PhaseSixModel):
    campaign = models.ForeignKey(
        "campaigns.Campaign", on_delete=models.CASCADE, verbose_name=_("campaign")
    )
    name = models.CharField(_("name"), max_length=80)
    background_color = models.CharField(
        _("background color"), max_length=32, default="#1b1d22"
    )
    CLOTH_COVER = "cover"
    CLOTH_TILE = "tile"
    CLOTH_MODE_CHOICES = ((CLOTH_COVER, _("cover")), (CLOTH_TILE, _("tile")))
    cloth_image = models.FileField(
        _("table cloth image"),
        upload_to=table_cloth_upload_path,
        max_length=256,
        blank=True,
    )
    cloth_mode = models.CharField(
        _("table cloth mode"),
        max_length=10,
        choices=CLOTH_MODE_CHOICES,
        default=CLOTH_COVER,
    )
    # ``grid_defaults`` for new battlemaps, see ``table_settings``.
    settings = models.JSONField(_("settings"), default=dict, blank=True)

    class Meta:
        ordering = ("name",)
        verbose_name = _("table")
        verbose_name_plural = _("tables")

    def __str__(self):
        return self.name

    def get_absolute_url(self):
        return reverse("table:detail", kwargs={"pk": self.pk})

    def is_gm(self, user):
        return bool(user and user.is_authenticated and self.campaign.may_edit(user))

    def may_view(self, user):
        return self.is_gm(user) or self.campaign.is_player(user)

    @property
    def gm_group(self):
        return f"table-{self.pk}-gm"

    @property
    def players_group(self):
        return f"table-{self.pk}-players"

    def as_dict(self):
        from apps.table.table_settings import grid_defaults

        return {
            "id": self.pk,
            "name": self.name,
            "background_color": self.background_color,
            "cloth_image_url": self.cloth_image.url if self.cloth_image else None,
            "cloth_mode": self.cloth_mode,
            "grid_defaults": grid_defaults(self),
        }


def table_object_upload_path(instance, filename):
    return posixpath.join("table", str(instance.table_id), filename)


class TableObject(PhaseSixModel):
    KIND_IMAGE = "image"
    KIND_MAP = "map"
    KIND_TOKEN = "token"
    KIND_AUDIO = "audio"
    KIND_VIDEO = "video"
    KIND_NOTE = "note"
    KIND_MEASURE = "measure"
    KIND_CHOICES = (
        (KIND_IMAGE, _("image")),
        (KIND_MAP, _("map")),
        (KIND_TOKEN, _("token")),
        (KIND_AUDIO, _("audio")),
        (KIND_VIDEO, _("video")),
        (KIND_NOTE, _("note")),
        (KIND_MEASURE, _("measure")),
    )

    LAYER_MAP = "map"
    LAYER_OBJECTS = "objects"
    LAYER_TOKENS = "tokens"
    LAYER_CHOICES = (
        (LAYER_MAP, _("map")),
        (LAYER_OBJECTS, _("objects")),
        (LAYER_TOKENS, _("tokens")),
    )

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    table = models.ForeignKey(Table, on_delete=models.CASCADE, verbose_name=_("table"))
    kind = models.CharField(_("kind"), max_length=10, choices=KIND_CHOICES)
    name = models.CharField(_("name"), max_length=120, blank=True)
    x = models.FloatField(_("x"), default=0)
    y = models.FloatField(_("y"), default=0)
    width = models.FloatField(_("width"), default=100)
    height = models.FloatField(_("height"), default=100)
    rotation = models.FloatField(_("rotation"), default=0)
    z = models.IntegerField(_("z"), default=0)
    layer = models.CharField(
        _("layer"), max_length=10, choices=LAYER_CHOICES, default=LAYER_OBJECTS
    )
    hidden = models.BooleanField(_("hidden"), default=False)
    locked = models.BooleanField(_("locked"), default=False)
    file = models.FileField(
        _("file"), upload_to=table_object_upload_path, max_length=256, blank=True
    )
    controlled_by = models.ManyToManyField(
        settings.AUTH_USER_MODEL,
        blank=True,
        related_name="controlled_table_objects",
        verbose_name=_("controlled by"),
    )
    character = models.ForeignKey(
        "characters.Character",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        verbose_name=_("character"),
    )
    campaign_foe = models.ForeignKey(
        "campaigns.CampaignFoe",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        verbose_name=_("campaign foe"),
    )
    # A pet of a player character; its player controls the token.
    character_foe = models.ForeignKey(
        "characters.CharacterFoe",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        verbose_name=_("pet"),
    )
    data = models.JSONField(_("data"), default=dict, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="created_table_objects",
        verbose_name=_("created by"),
    )

    class Meta:
        ordering = ("z", "created_at")
        verbose_name = _("table object")
        verbose_name_plural = _("table objects")

    def __str__(self):
        return self.name or f"{self.get_kind_display()} {self.pk}"

    def controller_ids(self):
        return sorted(user.pk for user in self.controlled_by.all())

    def is_controlled_by(self, user):
        if not user or not user.is_authenticated:
            return False
        if self.character_id and self.character.created_by_id == user.pk:
            return True
        if (
            self.character_foe_id
            and self.character_foe.character.created_by_id == user.pk
        ):
            return True
        return user.pk in self.controller_ids()

    def get_url(self):
        """The uploaded file, else the image of a token's character or foe."""
        if self.file:
            return self.file.url
        if self.kind != self.KIND_TOKEN:
            return None
        from apps.table.sources import pet_image_url, token_image_url

        if self.character_foe_id:
            return pet_image_url(self.character_foe)
        if self.campaign_foe_id:
            return token_image_url(self.campaign_foe.foe)
        if self.character_id:
            return token_image_url(self.character)
        return None

    def as_dict(self):
        """The only shape of a table object the client ever sees."""
        return {
            "id": str(self.pk),
            "kind": self.kind,
            "name": self.name,
            "x": self.x,
            "y": self.y,
            "width": self.width,
            "height": self.height,
            "rotation": self.rotation,
            "z": self.z,
            "layer": self.layer,
            "hidden": self.hidden,
            "locked": self.locked,
            "url": self.get_url(),
            "controlled_by": self.controller_ids(),
            "character_id": self.character_id,
            "campaign_foe_id": self.campaign_foe_id,
            "character_foe_id": self.character_foe_id,
            # The pet's owner, whose character panel the pet opens.
            "owner_character_id": (
                self.character_foe.character_id if self.character_foe_id else None
            ),
            "data": self.data,
        }


class DicePreferences(PhaseSixModel):
    """How a user's own rolls look on the table: dice skin and effects.

    ``effects`` maps a dice event to an effect name; ``apps.table.dice``
    holds the registries and fills in defaults for missing events.
    """

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="dice_preferences",
        verbose_name=_("user"),
    )
    skin = models.CharField(_("dice skin"), max_length=20, default="light")
    effects = models.JSONField(_("dice effects"), default=dict, blank=True)

    class Meta:
        verbose_name = _("dice preferences")
        verbose_name_plural = _("dice preferences")

    def __str__(self):
        return str(self.user)


class Combat(PhaseSixModel):
    """The running combat of a table: initiative order, round and active turn.

    ``started`` is false while initiative is still being collected; once the
    order is fixed the combatants are sorted (see ``apps.table.combat``).
    """

    table = models.OneToOneField(
        Table, on_delete=models.CASCADE, related_name="combat", verbose_name=_("table")
    )
    round = models.PositiveIntegerField(_("round"), default=1)
    started = models.BooleanField(_("started"), default=False)
    active = models.ForeignKey(
        "Combatant",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        verbose_name=_("active combatant"),
    )

    class Meta:
        verbose_name = _("combat")
        verbose_name_plural = _("combats")

    def __str__(self):
        return f"{self.table} ({self.round})"


class Combatant(PhaseSixModel):
    """A token taking part in a combat; two tokens of one foe are two combatants."""

    combat = models.ForeignKey(
        Combat,
        on_delete=models.CASCADE,
        related_name="combatants",
        verbose_name=_("combat"),
    )
    token = models.ForeignKey(
        TableObject,
        on_delete=models.CASCADE,
        related_name="combatants",
        verbose_name=_("token"),
    )
    # None until rolled or entered.
    initiative = models.IntegerField(_("initiative"), null=True, blank=True)
    # Breaks initiative ties: quickness or dexterity, then a random part.
    tiebreak = models.IntegerField(_("tiebreak"), default=0)
    joined_round = models.PositiveIntegerField(_("joined in round"), default=1)

    class Meta:
        ordering = ("pk",)
        constraints = (
            models.UniqueConstraint(
                fields=("combat", "token"), name="table_combatant_unique_token"
            ),
        )
        verbose_name = _("combatant")
        verbose_name_plural = _("combatants")

    def __str__(self):
        return str(self.token)
