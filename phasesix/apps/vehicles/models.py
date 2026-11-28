"""Vehicles and drones (extension ``vehicles``): the catalog.

The rules are the rulebook chapter "Fahrzeuge und Drohnen": a vehicle has a type (ground, air, water, space or
drone), handling (dice on Fahren, -3..+3), a tempo step (1..6) instead of a speed, a size (1..5, for ramming and
cover), structure (its health), a protection pool like armour (``VehicleProtection``), sensor and autopilot dice,
seats, cargo, a drive, mounts for machinery (``VehicleMount``), and big vehicles stations (``VehicleStation``) and
shields. What a character owns, and its damage, fuel and installed machinery, is the instance
(``characters.CharacterVehicle``).

Catalog rows are rules content: filtered by extensions (``ExtensionSelectQuerySet``), homebrew and plot lore like
weapons and armour. The sheet offers them only to characters with the extension ``vehicles``
(``apps.characters.character_objects.VehicleObject``).
"""

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.utils.translation import gettext_lazy as _
from django.utils.translation import pgettext_lazy
from sorl.thumbnail import get_thumbnail
from transmeta import TransMeta

from apps.armory.models import RARITY_CHOICES
from apps.homebrew.models import HomebrewModel, HomebrewQuerySet
from apps.rules.models import ExtensionSelectQuerySet
from phasesix.models import ModelWithImage, PhaseSixModel


def between(low, high):
    return [MinValueValidator(low), MaxValueValidator(high)]


class VehicleTypeQuerySet(ExtensionSelectQuerySet, HomebrewQuerySet):
    pass


class VehicleType(HomebrewModel, PhaseSixModel, metaclass=TransMeta):
    """A kind of vehicle (car, motorbike, sailing ship, combat drone): the catalog's categories."""

    KIND_GROUND = "ground"
    KIND_AIR = "air"
    KIND_WATER = "water"
    KIND_SPACE = "space"
    KIND_DRONE = "drone"
    KIND_CHOICES = (
        (KIND_GROUND, _("Ground")),
        (KIND_AIR, _("Air")),
        (KIND_WATER, _("Water")),
        (KIND_SPACE, _("Space")),
        (KIND_DRONE, _("Drone")),
    )

    objects = VehicleTypeQuerySet.as_manager()

    name = models.CharField(_("name"), max_length=100)
    description = models.TextField(_("description"), blank=True, null=True)
    kind = models.CharField(
        _("kind"), max_length=10, choices=KIND_CHOICES, default=KIND_GROUND
    )
    ordering = models.IntegerField(_("ordering"), default=10)
    extensions = models.ManyToManyField(
        "rules.Extension",
        blank=True,
        related_name="vehicle_types",
        verbose_name=_("extensions"),
    )

    class Meta:
        ordering = ("ordering", "id")
        translate = ("name", "description")
        verbose_name = _("vehicle type")
        verbose_name_plural = _("vehicle types")

    def __str__(self):
        return self.name

    def child_item_qs(self, extension_qs=None):
        """The type's vehicles (``CharacterObject`` picker categories)."""
        if extension_qs is not None:
            return self.vehicle_set.for_extensions(extension_qs).distinct()
        return self.vehicle_set.distinct()


class VehicleQuerySet(ExtensionSelectQuerySet, HomebrewQuerySet):
    pass


class Vehicle(HomebrewModel, ModelWithImage, PhaseSixModel, metaclass=TransMeta):
    """A vehicle of the catalog, with the values of the rules' table "Werte eines Fahrzeugs"."""

    DRIVE_MUSCLE = "muscle"
    DRIVE_WIND = "wind"
    DRIVE_COMBUSTION = "combustion"
    DRIVE_ELECTRIC = "electric"
    DRIVE_HYDROGEN = "hydrogen"
    DRIVE_REACTOR = "reactor"
    DRIVE_CHOICES = (
        (DRIVE_MUSCLE, _("Muscle power and draught animals")),
        (DRIVE_WIND, _("Wind")),
        (DRIVE_COMBUSTION, _("Combustion engine")),
        (DRIVE_ELECTRIC, _("Electric")),
        (DRIVE_HYDROGEN, _("Hydrogen")),
        (DRIVE_REACTOR, _("Reactor")),
    )

    objects = VehicleQuerySet.as_manager()
    image_upload_to = "vehicle_images"

    name = models.CharField(_("name"), max_length=100)
    description = models.TextField(_("description"), blank=True, null=True)
    type = models.ForeignKey(
        VehicleType, on_delete=models.CASCADE, verbose_name=_("vehicle type")
    )
    handling = models.IntegerField(
        _("handling"),
        default=0,
        validators=between(-3, 3),
        help_text=_("-3 to +3: dice added to or taken from rolls on Driving."),
    )
    speed = models.PositiveSmallIntegerField(
        _("tempo"),
        default=3,
        validators=between(1, 6),
        help_text=_("1 to 6: a step, not a speed (bicycle 1, city car 3, jet 6)."),
    )
    size = models.PositiveSmallIntegerField(
        _("size"),
        default=2,
        validators=between(1, 5),
        help_text=_(
            "1 to 5 (motorbike 1, car 2, van 3, truck 4, tank or ship 5): ramming and cover."
        ),
    )
    structure = models.PositiveIntegerField(
        _("structure"), default=10, help_text=_("The vehicle's health.")
    )
    sensors = models.PositiveSmallIntegerField(
        _("sensors"), default=0, help_text=_("Dice for the vehicle's own perception.")
    )
    autopilot = models.PositiveSmallIntegerField(
        _("autopilot"),
        default=0,
        help_text=_("Dice it acts with without a driver; 0: it needs a driver."),
    )
    seats = models.PositiveSmallIntegerField(_("seats"), default=1)
    cargo = models.PositiveIntegerField(_("cargo"), default=0, help_text=_("In kg."))
    drive = models.CharField(
        _("drive"), max_length=12, choices=DRIVE_CHOICES, default=DRIVE_COMBUSTION
    )
    shields = models.PositiveSmallIntegerField(
        _("shields"),
        default=0,
        help_text=_(
            "A second protection pool before its protection, recovering 1 per round while the engine runs; 0: none."
        ),
    )
    concealment = models.IntegerField(_("concealment"), default=0)
    price = models.DecimalField(_("price"), decimal_places=2, max_digits=10, default=0)
    rarity = models.CharField(
        _("rarity"), max_length=1, default="c", choices=RARITY_CHOICES
    )
    extensions = models.ManyToManyField(
        "rules.Extension",
        blank=True,
        related_name="vehicles",
        verbose_name=_("extensions"),
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name=_("created by"),
        blank=True,
        null=True,
        on_delete=models.SET_NULL,
    )

    class Meta:
        translate = ("name", "description")
        verbose_name = _("vehicle")
        verbose_name_plural = _("vehicles")

    def __str__(self):
        return self.name

    def get_image_url(self, geometry="180", crop="center"):
        """The image's thumbnail, or ``None`` without one (callers show a sigil)."""
        if not self.image:
            return None
        return get_thumbnail(
            self.image, geometry, crop=self.get_image_crop(crop), quality=99
        ).url

    def get_protection(self):
        """The protection pool by protection type order (then id); sorts a prefetch too."""
        if "vehicleprotection_set" in getattr(self, "_prefetched_objects_cache", {}):
            return sorted(
                self.vehicleprotection_set.all(),
                key=lambda row: (row.protection_type.ordering, row.pk),
            )
        return self.vehicleprotection_set.select_related("protection_type").order_by(
            "protection_type__ordering", "pk"
        )

    @property
    def needs_driver(self):
        return self.autopilot == 0


class VehicleProtection(models.Model):
    """One protection type of a vehicle's pool, like ``armory.RiotGearProtection``."""

    vehicle = models.ForeignKey(Vehicle, on_delete=models.CASCADE)
    protection_type = models.ForeignKey(
        "armory.ProtectionType", on_delete=models.CASCADE
    )
    value = models.PositiveSmallIntegerField(_("value"), default=1)

    class Meta:
        verbose_name = _("vehicle protection")
        verbose_name_plural = _("vehicle protections")
        constraints = [
            models.UniqueConstraint(
                fields=("vehicle", "protection_type"),
                name="vehicles_protection_once_per_type",
            )
        ]

    def __str__(self):
        return f"{self.protection_type.letter}{self.value}"


#: What a mount carries and what a machinery needs (``VehicleMount.kind``, ``VehicleMachinery.kind``).
MOUNT_KIND_CHOICES = (
    ("weapon", pgettext_lazy("vehicle mount", "Weapon")),
    ("equipment", pgettext_lazy("vehicle mount", "Equipment")),
    ("armor", pgettext_lazy("vehicle mount", "Armor")),
)
#: Mount and machinery sizes: a machinery fits a mount of its kind that is not smaller.
MOUNT_SIZE_CHOICES = (
    (1, _("Small")),
    (2, _("Medium")),
    (3, _("Large")),
)


class VehicleMount(models.Model, metaclass=TransMeta):
    """A point on a catalog vehicle where machinery can be installed (a roof turret, a cargo rack)."""

    vehicle = models.ForeignKey(Vehicle, on_delete=models.CASCADE)
    name = models.CharField(
        _("name"),
        max_length=100,
        blank=True,
        default="",
        help_text=_("Where it sits, e.g. roof or bow; optional."),
    )
    kind = models.CharField(
        _("kind"), max_length=10, choices=MOUNT_KIND_CHOICES, default="weapon"
    )
    size = models.PositiveSmallIntegerField(
        _("size"), choices=MOUNT_SIZE_CHOICES, default=2
    )
    ordering = models.IntegerField(_("ordering"), default=10)
    default_machinery = models.ForeignKey(
        "VehicleMachinery",
        on_delete=models.SET_NULL,
        blank=True,
        null=True,
        related_name="default_on_mounts",
        verbose_name=_("default machinery"),
        help_text=_(
            "Installed when a character gets the vehicle (the turret gun of an "
            "armoured carrier); it must fit the mount."
        ),
    )

    class Meta:
        ordering = ("ordering", "id")
        translate = ("name",)
        verbose_name = _("vehicle mount")
        verbose_name_plural = _("vehicle mounts")

    def __str__(self):
        label = f"{self.get_kind_display()}, {self.get_size_display()}"
        return f"{self.name} ({label})" if self.name else label

    def fits(self, machinery):
        """Whether ``machinery`` can be installed here: same kind, not larger."""
        return machinery.kind == self.kind and machinery.size <= self.size

    def clean(self):
        if self.default_machinery_id and not self.fits(self.default_machinery):
            raise ValidationError(
                {"default_machinery": _("This machinery does not fit this mount.")}
            )


class VehicleStation(models.Model):
    """A station of a big vehicle or ship, where a character acts for it (rules: "Große Fahrzeuge")."""

    KIND_CHOICES = (
        ("steering", _("Steering")),
        ("gunnery", _("Gunnery")),
        ("engineering", _("Engineering")),
        ("sensors", _("Sensors")),
    )

    vehicle = models.ForeignKey(Vehicle, on_delete=models.CASCADE)
    kind = models.CharField(_("kind"), max_length=12, choices=KIND_CHOICES)
    count = models.PositiveSmallIntegerField(_("count"), default=1)

    class Meta:
        verbose_name = _("vehicle station")
        verbose_name_plural = _("vehicle stations")
        constraints = [
            models.UniqueConstraint(
                fields=("vehicle", "kind"), name="vehicles_station_once_per_kind"
            )
        ]

    def __str__(self):
        return f"{self.get_kind_display()} ×{self.count}"


class VehicleMachineryQuerySet(ExtensionSelectQuerySet, HomebrewQuerySet):
    pass


class VehicleMachinery(
    HomebrewModel, ModelWithImage, PhaseSixModel, metaclass=TransMeta
):
    """Machinery (Aufbau) for a vehicle's mounts: a mounted weapon, equipment or armour, or a jump drive."""

    objects = VehicleMachineryQuerySet.as_manager()
    image_upload_to = "vehicle_machinery_images"

    name = models.CharField(_("name"), max_length=100)
    description = models.TextField(_("description"), blank=True, null=True)
    kind = models.CharField(
        _("kind"), max_length=10, choices=MOUNT_KIND_CHOICES, default="weapon"
    )
    size = models.PositiveSmallIntegerField(
        _("size"), choices=MOUNT_SIZE_CHOICES, default=2
    )
    weapon = models.ForeignKey(
        "armory.Weapon",
        on_delete=models.SET_NULL,
        blank=True,
        null=True,
        verbose_name=_("weapon"),
        related_name="vehicle_machinery",
        help_text=_("The weapon it fires, for a weapon mount."),
    )
    item = models.ForeignKey(
        "armory.Item",
        on_delete=models.SET_NULL,
        blank=True,
        null=True,
        verbose_name=_("item"),
        related_name="vehicle_machinery",
        help_text=_("The item it is, for equipment."),
    )
    price = models.DecimalField(_("price"), decimal_places=2, max_digits=10, default=0)
    rarity = models.CharField(
        _("rarity"), max_length=1, default="c", choices=RARITY_CHOICES
    )
    # What it changes on the vehicle while installed and operational
    # (``apps.vehicles.values.vehicle_values``); protection in
    # ``VehicleMachineryProtection``.
    handling_modifier = models.SmallIntegerField(
        _("handling modifier"), default=0, db_default=0, validators=between(-6, 6)
    )
    speed_modifier = models.SmallIntegerField(
        _("tempo modifier"), default=0, db_default=0, validators=between(-5, 5)
    )
    size_modifier = models.SmallIntegerField(
        _("size modifier"),
        default=0,
        db_default=0,
        validators=between(-4, 4),
        help_text=_("For ramming and cover, e.g. a ram guard."),
    )
    structure_modifier = models.SmallIntegerField(
        _("structure modifier"),
        default=0,
        db_default=0,
        validators=between(-1000, 1000),
    )
    sensors_modifier = models.SmallIntegerField(
        _("sensors modifier"), default=0, db_default=0, validators=between(-20, 20)
    )
    shields_modifier = models.SmallIntegerField(
        _("shields modifier"), default=0, db_default=0, validators=between(-100, 100)
    )
    extensions = models.ManyToManyField(
        "rules.Extension",
        blank=True,
        related_name="vehicle_machinery",
        verbose_name=_("extensions"),
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name=_("created by"),
        blank=True,
        null=True,
        on_delete=models.SET_NULL,
    )

    class Meta:
        translate = ("name", "description")
        verbose_name = _("vehicle machinery")
        verbose_name_plural = _("vehicle machinery")

    def __str__(self):
        return self.name

    def get_image_url(self, geometry="180", crop="center"):
        if not self.image:
            return None
        return get_thumbnail(
            self.image, geometry, crop=self.get_image_crop(crop), quality=99
        ).url


class VehicleMachineryProtection(models.Model):
    """Protection of one type that a machinery adds to (or, negative, takes
    from) the vehicle's pool while installed and operational (armour plating
    N2 K1)."""

    machinery = models.ForeignKey(VehicleMachinery, on_delete=models.CASCADE)
    protection_type = models.ForeignKey(
        "armory.ProtectionType", on_delete=models.CASCADE
    )
    value = models.SmallIntegerField(
        _("value"), default=1, validators=between(-100, 100)
    )

    class Meta:
        verbose_name = _("machinery protection")
        verbose_name_plural = _("machinery protections")
        constraints = [
            models.UniqueConstraint(
                fields=("machinery", "protection_type"),
                name="vehicles_machinery_protection_once_per_type",
            )
        ]

    def __str__(self):
        return f"{self.protection_type.letter}{self.value:+d}"
