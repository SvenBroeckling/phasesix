import posixpath
import uuid

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import (
    FileExtensionValidator,
    MaxValueValidator,
    MinValueValidator,
    RegexValidator,
)
from django.db import models
from django.db.models import Q
from django.urls import reverse
from django.utils.translation import gettext_lazy as _
from transmeta import TransMeta

from apps.rules.models import Extension, ExtensionSelectQuerySet, extension_q
from apps.table.note_markup import note_html
from phasesix.models import PhaseSixModel


def table_cloth_upload_path(instance, filename):
    return posixpath.join("table", str(instance.pk), filename)


class TableQuerySet(models.QuerySet):
    def in_campaigns(self):
        """Tables of campaigns, without the tables of master plots."""
        return self.filter(campaign__isnull=False)

    def openable(self):
        """Tables of campaigns and of master plots: the ones a page or socket opens.

        Staff edit a master plot's table in the "master table" mode; see
        ``Table.role_for``.
        """
        return self.filter(
            Q(campaign__isnull=False)
            | Q(plot__campaign__isnull=True, plot__cloned_from__isnull=True)
        )

    def newest(self):
        """The most recently modified table, or None."""
        return self.order_by("-modified_at", "-pk").first()


class Table(PhaseSixModel):
    """A campaign's table, or the one that a master plot carries.

    Exactly one of ``campaign`` and ``plot`` is set. Campaign tables are
    listed and played on. A master plot's table is only prepared by staff
    (``is_master``: no players, no combat); adopting the plot clones it into
    the campaign (``apps.table.cloning``).
    """

    campaign = models.ForeignKey(
        "campaigns.Campaign",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        verbose_name=_("campaign"),
    )
    plot = models.ForeignKey(
        "plots.Plot",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="tables",
        verbose_name=_("plot"),
    )
    name = models.CharField(_("name"), max_length=80)
    background_color = models.CharField(
        _("background color"), max_length=32, default="#1b1d22"
    )
    cloth_image = models.FileField(
        _("table cloth image"),
        upload_to=table_cloth_upload_path,
        max_length=256,
        blank=True,
    )
    # ``grid_defaults`` for new battlemaps and the cloth's ``pattern``, see
    # ``table_settings``.
    settings = models.JSONField(_("settings"), default=dict, blank=True)
    # ``{x, y, scale}``: the world point in the middle of the screen and the zoom
    # a table opens with; null shows everything. See ``table_settings.start_view``.
    start_view = models.JSONField(_("start view"), null=True, blank=True)

    objects = TableQuerySet.as_manager()

    class Meta:
        ordering = ("name",)
        constraints = (
            models.CheckConstraint(
                condition=Q(campaign__isnull=False, plot__isnull=True)
                | Q(campaign__isnull=True, plot__isnull=False),
                name="table_table_campaign_xor_plot",
            ),
        )
        verbose_name = _("table")
        verbose_name_plural = _("tables")

    def __str__(self):
        return self.name

    def get_absolute_url(self):
        return reverse("table:detail", kwargs={"pk": self.pk})

    @property
    def is_master(self):
        """Whether this is the table of a master plot (a template, see ``PlotQuerySet``)."""
        return bool(
            self.plot_id
            and self.plot.campaign_id is None
            and self.plot.cloned_from_id is None
        )

    @property
    def scope(self):
        """The campaign, or the master plot, whose characters, foes, plot and
        world the table draws from."""
        return self.campaign if self.campaign_id else self.plot

    def is_gm(self, user):
        if not user or not user.is_authenticated:
            return False
        if self.campaign_id:
            return self.campaign.may_edit(user)
        return self.is_master and self.plot.may_edit(user)

    def gm_user_ids(self):
        """The users whose role here is GM (``is_gm``): a campaign's creator.
        A master plot's table names none (its GMs are the plot's staff)."""
        if self.campaign_id and self.campaign.created_by_id:
            return [self.campaign.created_by_id]
        return []

    ROLE_GM = "gm"
    ROLE_PLAYER = "player"
    ROLE_VIEWER = "viewer"
    ROLE_DENIED = "denied"

    def role_for(self, user):
        """``gm``, ``player``, ``viewer`` (sees what players see, changes
        nothing) or ``denied``.

        Viewers are anyone, anonymous visitors included, on a world viewable
        campaign's table. A master plot's table has neither players nor
        viewers: its GMs are the plot's staff, everyone else is denied here
        and looks at it in the preview (``may_preview``)."""
        if self.is_gm(user):
            return self.ROLE_GM
        if not self.campaign_id:
            return self.ROLE_DENIED
        if self.campaign.is_player(user):
            return self.ROLE_PLAYER
        if self.campaign.visibility == self.campaign.Visibility.PUBLIC:
            return self.ROLE_VIEWER
        return self.ROLE_DENIED

    def may_preview(self, user):
        """Whether ``user`` may look at this master plot's table in the
        read-only preview (``apps.table.preview``): whoever may read the
        plot's chronicle (``Plot.objects.available_to``, the rule of the
        library and chronicle pages), so everyone for a published plot of a
        world they may view, and staff and the owner for a draft. Campaign
        tables have no preview."""
        from django.contrib.auth.models import AnonymousUser

        from apps.plots.models import Plot

        if not self.is_master:
            return False
        return (
            Plot.objects.available_to(user or AnonymousUser())
            .filter(pk=self.plot_id)
            .exists()
        )

    def may_view_rolls(self, user):
        """Whether ``user`` reads the campaign's dice log at this table: whoever
        may open it, so the GM, players and viewers (spectators see every roll
        live anyway). A master plot's table has no campaign and no log."""
        return bool(self.campaign_id) and self.role_for(user) != self.ROLE_DENIED

    def may_view(self, user):
        """Whether ``user`` takes part: the GM or a player. Viewers do not."""
        return self.role_for(user) in (self.ROLE_GM, self.ROLE_PLAYER)

    @property
    def gm_group(self):
        return f"table-{self.pk}-gm"

    @property
    def players_group(self):
        return f"table-{self.pk}-players"

    def user_group(self, user_id):
        """The sockets of one user at this table (their tabs): their saved views."""
        return f"table-{self.pk}-user-{user_id}"

    def as_dict(self):
        from apps.table.permissions import player_permissions
        from apps.table.table_settings import (
            cursors_enabled,
            grid_defaults,
            pattern,
            start_view,
            table_effect,
        )

        return {
            "id": self.pk,
            "name": self.name,
            "background_color": self.background_color,
            "cloth_image_url": self.cloth_image.url if self.cloth_image else None,
            "pattern": pattern(self),
            "grid_defaults": grid_defaults(self),
            "start_view": start_view(self),
            "effect": table_effect(self),
            "player_permissions": player_permissions(self),
            "cursors": cursors_enabled(self),
            "master": self.is_master,
        }


def table_object_upload_path(instance, filename):
    return posixpath.join("table", str(instance.table_id), filename)


# What ``TableObject.plot_item_dict`` reads: the item, its plot and the
# plot's campaign (for the URL). Select it wherever the GM's shape is built.
PLOT_ITEM_RELATED = ("handout__plot__campaign", "location__plot__campaign")


def plot_item_shape(item):
    """``{"kind", "id", "name", "url"}`` of a handout or location, as the GM's
    ``TableObject.as_dict`` shows it (``plot_item_dict``)."""
    from apps.plots.models import Handout

    return {
        "kind": "handout" if isinstance(item, Handout) else "location",
        "id": item.pk,
        "name": item.name,
        "url": item.plot.get_editor_url(),
    }


class TableObjectQuerySet(models.QuerySet):
    def for_state(self, for_gm=False):
        """With what ``TableObject.as_dict`` reads, for a whole table's
        objects; ``for_gm`` also selects the plot items of
        ``as_dict(for_gm=True)``."""
        return self.select_related(
            "character",
            "foe",
            "character_foe__foe",
            "character_foe__character",
            "character_vehicle__vehicle",
            "character_vehicle__character",
            *(PLOT_ITEM_RELATED if for_gm else ()),
        ).prefetch_related("controlled_by")

    def visible_to_players(self):
        """What players may see: neither hidden by the GM nor in unexplored
        fog, and never GM info (whatever its ``hidden`` says)."""
        return self.filter(hidden=False, fogged=False).exclude(
            kind=TableObject.KIND_GMINFO
        )


class TableObject(PhaseSixModel):
    KIND_IMAGE = "image"
    KIND_MAP = "map"
    KIND_TOKEN = "token"
    KIND_AUDIO = "audio"
    KIND_VIDEO = "video"
    KIND_NOTE = "note"
    KIND_MEASURE = "measure"
    KIND_PROP = "prop"
    KIND_PATH = "path"
    KIND_MARKER = "marker"
    # Text for the game master alone, anchored at a point (see the README's
    # "GM info"); always hidden from players.
    KIND_GMINFO = "gminfo"
    # A placed die of 4 to 20 sides showing a value (see the README's "Dice
    # on the table").
    KIND_DIE = "die"
    KIND_CHOICES = (
        (KIND_IMAGE, _("image")),
        (KIND_MAP, _("map")),
        (KIND_TOKEN, _("token")),
        (KIND_AUDIO, _("audio")),
        (KIND_VIDEO, _("video")),
        (KIND_NOTE, _("note")),
        (KIND_MEASURE, _("measure")),
        (KIND_PROP, _("prop")),
        (KIND_PATH, _("path")),
        (KIND_MARKER, _("marker")),
        (KIND_GMINFO, _("GM info")),
        (KIND_DIE, _("die")),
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
    # A foe of the campaign plot; the token keeps its own health in data.
    foe = models.ForeignKey(
        "rules.Foe",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        verbose_name=_("foe"),
    )
    # A pet of a player character; its player controls the token.
    character_foe = models.ForeignKey(
        "characters.CharacterFoe",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        verbose_name=_("pet"),
    )
    # A vehicle of one of the table's characters; its character's player
    # controls the token (VT1a).
    character_vehicle = models.ForeignKey(
        "characters.CharacterVehicle",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        verbose_name=_("vehicle"),
    )
    # The handout or location of the table's plot made from this image
    # (``plot_items.create_plot_item``), at most one; written by the server
    # only. Either side is deleted and renamed on its own.
    handout = models.ForeignKey(
        "plots.Handout",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        editable=False,
        related_name="table_objects",
        verbose_name=_("handout"),
    )
    location = models.ForeignKey(
        "plots.Location",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        editable=False,
        related_name="table_objects",
        verbose_name=_("location"),
    )
    data = models.JSONField(_("data"), default=dict, blank=True)
    # A battlemap's explored fog of war, written by the server only (see
    # ``apps.table.fog``); empty while nothing is explored. Copies start
    # without it.
    fog_explored = models.BinaryField(
        _("explored fog of war"), default=b"", blank=True, editable=False
    )
    # Whether the object lies in a battlemap's unexplored fog of war, kept up
    # to date by the server (``apps.table.fog``); players don't get it then.
    fogged = models.BooleanField(_("in fog of war"), default=False, editable=False)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="created_table_objects",
        verbose_name=_("created by"),
    )

    objects = TableObjectQuerySet.as_manager()

    class Meta:
        ordering = ("z", "created_at")
        verbose_name = _("table object")
        verbose_name_plural = _("table objects")
        constraints = (
            models.CheckConstraint(
                condition=Q(handout__isnull=True) | Q(location__isnull=True),
                name="table_object_one_plot_item",
            ),
        )

    def __str__(self):
        return self.name or f"{self.get_kind_display()} {self.pk}"

    @property
    def hidden_from_players(self):
        """Hidden by the GM, in unexplored fog or GM info: players neither see
        nor change it."""
        return self.hidden or self.fogged or self.kind == self.KIND_GMINFO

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
        if (
            self.character_vehicle_id
            and self.character_vehicle.character.created_by_id == user.pk
        ):
            return True
        return user.pk in self.controller_ids()

    @property
    def owner_character_id(self):
        """The character a pet or vehicle token belongs to, else None."""
        if self.character_foe_id:
            return self.character_foe.character_id
        if self.character_vehicle_id:
            return self.character_vehicle.character_id
        return None

    def get_url(self):
        """The uploaded file, else the image of a token's character or foe."""
        if self.file:
            return self.file.url
        if self.kind != self.KIND_TOKEN:
            return None
        from apps.table.sources import pet_image_url, token_image_url

        if self.character_foe_id:
            return pet_image_url(self.character_foe)
        if self.character_vehicle_id:
            return token_image_url(self.character_vehicle.vehicle)
        if self.foe_id:
            return token_image_url(self.foe)
        if self.character_id:
            return token_image_url(self.character)
        return None

    @property
    def plot_item(self):
        """The handout or location made from this object, or None.

        A cached item that is missing or another one than the link names is
        loaded again (with its plot and campaign): a row re-read after
        waiting for a lock (``select_for_update`` with outer joins) has the
        new link but still none of the joined rows.
        """
        for name in ("handout", "location"):
            pk = getattr(self, f"{name}_id")
            if pk is None:
                continue
            field = self._meta.get_field(name)
            item = field.get_cached_value(self, default=None)
            if item is None or item.pk != pk:
                item = (
                    field.related_model._base_manager.select_related("plot__campaign")
                    .filter(pk=pk)
                    .first()
                )
                field.set_cached_value(self, item)
            return item
        return None

    def plot_item_dict(self):
        """``{"kind": "handout" | "location", "id", "name", "url"}`` of
        ``plot_item``, or None. ``url`` is the plot's page: the campaign page
        (its Dramaturgy tab with the register) or the master plot on the
        curators desk. Reads the item, its plot and campaign
        (``PLOT_ITEM_RELATED``)."""
        item = self.plot_item
        return None if item is None else plot_item_shape(item)

    #: Keys of a foe token's ``data`` players never get: how much of its
    #: protection the GM has spent. A pet's is its player's to see.
    GM_FOE_DATA_KEYS = ("protection_used",)
    #: What the GM's switches in ``data`` (``protocol.GM_DATA_KEYS``) keep
    #: from players: ``hide_status`` the status effect icons, ``hide_civic``
    #: the civic stars. The switches themselves are the GM's too.
    PLAYER_HIDDEN_BY = {"hide_status": "status_effects", "hide_civic": "civic"}

    def player_data(self):
        """``data`` as players get it: a foe token's without
        ``GM_FOE_DATA_KEYS``, any token's without what the GM hid from them
        (``PLAYER_HIDDEN_BY``) and without the switches."""
        data = self.data
        if not isinstance(data, dict):
            return data
        hidden = [key for key in self.PLAYER_HIDDEN_BY if key in data]
        hidden += [
            self.PLAYER_HIDDEN_BY[switch]
            for switch in self.PLAYER_HIDDEN_BY
            if data.get(switch) is True
        ]
        if self.foe_id:
            hidden += self.GM_FOE_DATA_KEYS
        hidden = [key for key in hidden if key in data]
        if hidden:
            return {key: value for key, value in data.items() if key not in hidden}
        return data

    def as_dict(self, for_gm=False):
        """The only shape of a table object the client ever sees.

        A note and GM info also carry ``html``, their text rendered by the
        server: it is outside ``data``, so no client can write it. A map-layer object (and
        any object with explored fog) carries ``fog``, its explored fog of war
        or None (``fog.wire``). ``for_gm`` adds ``plot_item`` to an image kept
        as a handout or location (``plot_item_dict``); without the key it is
        none. The plot's handouts are the game master's, so players never get
        it. It is outside ``data`` and in no patch field list, so no client
        sets it. A foe token's spent protection (``data.protection_used``) is
        the game master's too: players get the token's data without it
        (``player_data``).
        """
        shape = {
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
            "fogged": self.fogged,
            "locked": self.locked,
            "url": self.get_url(),
            "controlled_by": self.controller_ids(),
            "character_id": self.character_id,
            "foe_id": self.foe_id,
            "character_foe_id": self.character_foe_id,
            "character_vehicle_id": self.character_vehicle_id,
            # The character of a pet or vehicle: whose panel the pet opens,
            # whose player may open the vehicle's, whose frame both wear.
            "owner_character_id": self.owner_character_id,
            "data": self.data if for_gm else self.player_data(),
        }
        if for_gm and (self.handout_id or self.location_id):
            plot_item = self.plot_item_dict()
            if plot_item is not None:
                shape["plot_item"] = plot_item
        if self.kind in (self.KIND_NOTE, self.KIND_GMINFO):
            text = self.data.get("text") if isinstance(self.data, dict) else None
            shape["html"] = note_html(text)
        if self.kind == self.KIND_MARKER:
            shape["created_by_id"] = self.created_by_id
        if self.layer == self.LAYER_MAP or self.fog_explored:
            from apps.table.fog import wire

            shape["fog"] = wire(self.fog_explored)
        return shape


class DicePreferences(PhaseSixModel):
    """How a user's own rolls look on the table: dice skin and effects.

    ``effects`` maps a dice event to an effect name; ``apps.table.dice``
    holds the registries and fills in defaults for missing events.
    ``effect_tint`` colours the effects by event or in the user's colour.
    """

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="dice_preferences",
        verbose_name=_("user"),
    )
    skin = models.CharField(_("dice skin"), max_length=20, default="light")
    effects = models.JSONField(_("dice effects"), default=dict, blank=True)
    # "event": every dice event in its own colour; "player": the user's colour.
    effect_tint = models.CharField(_("effect colour"), max_length=10, default="event")

    class Meta:
        verbose_name = _("dice preferences")
        verbose_name_plural = _("dice preferences")

    def __str__(self):
        return str(self.user)


class TablePreferences(PhaseSixModel):
    """How a user's own things look on the table, for everyone: the frame of
    the tokens they play (the GM's: of the tokens the GM controls), their
    ping style, their colour, their cursor style and the trail behind the
    tokens they move. ``apps.table.preferences`` holds the registries and
    defaults.
    """

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="table_preferences",
        verbose_name=_("user"),
    )
    token_frame = models.CharField(_("token frame"), max_length=20, default="classic")
    ping_style = models.CharField(_("ping style"), max_length=20, default="ripple")
    # Blank: the automatic colour, derived from the user id on the client.
    color = models.CharField(_("colour"), max_length=7, blank=True, default="")
    cursor_style = models.CharField(_("cursor style"), max_length=20, default="arrow")
    trail_style = models.CharField(_("trail style"), max_length=20, default="steps")

    class Meta:
        verbose_name = _("table preferences")
        verbose_name_plural = _("table preferences")

    def __str__(self):
        return str(self.user)


class SavedView(PhaseSixModel):
    """A named view a user saved on a table, only for themselves: the world
    point in the middle of the screen and the zoom, like ``Table.start_view``.
    ``key`` is the client's id of the view; see ``apps.table.saved_views``.
    """

    table = models.ForeignKey(
        Table,
        on_delete=models.CASCADE,
        related_name="saved_views",
        verbose_name=_("table"),
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="saved_table_views",
        verbose_name=_("user"),
    )
    key = models.CharField(_("key"), max_length=32)
    name = models.CharField(_("name"), max_length=60)
    x = models.FloatField("x")
    y = models.FloatField("y")
    scale = models.FloatField(_("scale"))
    position = models.PositiveSmallIntegerField(_("position"), default=0)

    class Meta:
        ordering = ("position", "pk")
        verbose_name = _("saved view")
        verbose_name_plural = _("saved views")
        constraints = (
            models.UniqueConstraint(
                fields=("table", "user", "key"), name="table_savedview_unique_key"
            ),
        )

    def __str__(self):
        return self.name

    def as_dict(self):
        return {
            "id": self.key,
            "name": self.name,
            "x": self.x,
            "y": self.y,
            "scale": self.scale,
        }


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


class TablePropQuerySet(ExtensionSelectQuerySet):
    def active(self):
        return self.filter(is_active=True)

    def for_campaign(self, campaign):
        """The active props of the campaign's world, epoch, extensions and the core.

        A master plot has the same fields and may stand in for the campaign."""
        ids = [campaign.world_extension_id, campaign.epoch_extension_id]
        ids += campaign.extensions.values_list("pk", flat=True)
        extensions = Extension.objects.filter(pk__in=ids)
        return self.active().filter(extension_q(extensions)).distinct()


class TableProp(PhaseSixModel, metaclass=TransMeta):
    """A 3D object of the table's library ("props"): editorial content, not the GM's.

    It is either a ``.glb`` model or one of the client's procedural meshes, and
    belongs to worlds through its extensions like other rules content. A prop
    may give light (``light_color``); sizes are in metres.
    """

    SOURCE_OWN = "own"
    SOURCE_POLY_PIZZA = "polypizza"
    SOURCE_POLY_HAVEN = "polyhaven"
    SOURCE_SKETCHFAB = "sketchfab"
    SOURCE_DIRECT = "direct"
    SOURCE_CHOICES = (
        (SOURCE_OWN, _("own work")),
        (SOURCE_POLY_PIZZA, "Poly Pizza"),
        (SOURCE_POLY_HAVEN, "Poly Haven"),
        (SOURCE_SKETCHFAB, "Sketchfab"),
        (SOURCE_DIRECT, _("direct link")),
    )
    LICENSE_OWN = "own"
    LICENSE_CC0 = "cc0"
    LICENSE_CC_BY_3 = "cc-by-3.0"
    LICENSE_CC_BY_4 = "cc-by-4.0"
    LICENSE_CC_BY_SA_4 = "cc-by-sa-4.0"
    LICENSE_CHOICES = (
        (LICENSE_OWN, _("own work")),
        (LICENSE_CC0, "CC0"),
        (LICENSE_CC_BY_3, "CC-BY 3.0"),
        (LICENSE_CC_BY_4, "CC-BY 4.0"),
        (LICENSE_CC_BY_SA_4, "CC-BY-SA 4.0"),
    )
    LICENSE_URLS = {
        LICENSE_CC0: "https://creativecommons.org/publicdomain/zero/1.0/",
        LICENSE_CC_BY_3: "https://creativecommons.org/licenses/by/3.0/",
        LICENSE_CC_BY_4: "https://creativecommons.org/licenses/by/4.0/",
        LICENSE_CC_BY_SA_4: "https://creativecommons.org/licenses/by-sa/4.0/",
    }

    PROCEDURAL_CANDLE = "candle"
    PROCEDURAL_LAMP = "lamp"
    PROCEDURAL_CHOICES = (
        (PROCEDURAL_CANDLE, _("candle")),
        (PROCEDURAL_LAMP, _("electric lamp")),
    )

    objects = TablePropQuerySet.as_manager()

    name = models.CharField(_("name"), max_length=80)
    identifier = models.SlugField(_("identifier"), max_length=60, unique=True)
    extensions = models.ManyToManyField(
        "rules.Extension", blank=True, verbose_name=_("extensions")
    )
    model_file = models.FileField(
        _("3D model (.glb)"),
        upload_to="table_props",
        max_length=256,
        blank=True,
        validators=[FileExtensionValidator(["glb"])],
    )
    procedural = models.CharField(
        _("procedural mesh"), max_length=20, choices=PROCEDURAL_CHOICES, blank=True
    )
    preview = models.ImageField(
        _("preview image"), upload_to="table_props/previews", max_length=256, blank=True
    )
    size = models.FloatField(
        _("size in metres"),
        default=0.3,
        help_text=_("The longest horizontal extent."),
        validators=[MinValueValidator(0.01), MaxValueValidator(100)],
    )
    light_color = models.CharField(
        _("light colour"),
        max_length=7,
        blank=True,
        help_text=_("Like #ffb35c; empty for a prop that gives no light."),
        validators=[RegexValidator(r"^#[0-9a-fA-F]{6}$")],
    )
    light_radius = models.FloatField(
        _("light radius in metres"),
        default=3.0,
        validators=[MinValueValidator(0.1), MaxValueValidator(100)],
    )
    light_intensity = models.FloatField(
        _("light intensity"),
        default=1.0,
        validators=[MinValueValidator(0), MaxValueValidator(10)],
    )
    light_flicker = models.BooleanField(_("light flickers"), default=False)
    ordering = models.IntegerField(_("ordering"), default=0)
    is_active = models.BooleanField(_("is active"), default=True)
    # Credits, shown to everyone at the table ("3D props" in README.md).
    source = models.CharField(
        _("source"), max_length=20, choices=SOURCE_CHOICES, default=SOURCE_OWN
    )
    source_url = models.URLField(
        _("source link"),
        max_length=500,
        blank=True,
        db_index=True,
        help_text=_("The model's page; importing it again updates this prop."),
    )
    author = models.CharField(_("author"), max_length=120, blank=True)
    author_url = models.URLField(_("author link"), max_length=500, blank=True)
    license = models.CharField(
        _("license"), max_length=20, choices=LICENSE_CHOICES, default=LICENSE_OWN
    )

    class Meta:
        translate = ("name",)
        ordering = ("ordering", "identifier")
        verbose_name = _("table prop")
        verbose_name_plural = _("table props")
        constraints = [
            models.CheckConstraint(
                condition=(Q(model_file="") & ~Q(procedural=""))
                | (~Q(model_file="") & Q(procedural="")),
                name="table_prop_model_file_xor_procedural",
                violation_error_message=_(
                    "Give either a 3D model or a procedural mesh, not both."
                ),
            )
        ]

    def __str__(self):
        return self.name

    def clean(self):
        super().clean()
        if bool(self.model_file) == bool(self.procedural):
            raise ValidationError(
                _("Give either a 3D model or a procedural mesh, not both.")
            )

    def as_dict(self):
        """The prop definition the table client renders ("3D props" in README.md)."""
        light = None
        if self.light_color:
            light = {
                "color": self.light_color,
                "radius": self.light_radius,
                "intensity": self.light_intensity,
                "flicker": self.light_flicker,
            }
        return {
            "identifier": self.identifier,
            "name": self.name,
            "model_url": None if self.procedural else self.model_file.url,
            "procedural": self.procedural or None,
            "preview_url": self.preview.url if self.preview else None,
            "size": self.size,
            "light": light,
            "credit": self.credit(),
        }

    @property
    def license_url(self):
        return self.LICENSE_URLS.get(self.license, "")

    def credit(self):
        """Who made the model and under which license; None for our own props."""
        if self.source == self.SOURCE_OWN and not self.author:
            return None
        return {
            "author": self.author,
            "author_url": self.author_url,
            "source": ""
            if self.source == self.SOURCE_OWN
            else self.get_source_display(),
            "source_url": self.source_url,
            "license": str(self.get_license_display()),
            "license_url": self.license_url,
        }
