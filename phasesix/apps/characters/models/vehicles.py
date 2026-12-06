"""Vehicles a character owns (extension ``vehicles``): the instance of a catalog vehicle (``vehicles.Vehicle``) with
its state in play: structure damage, spent protection and shields, the fuel gauge, the results of the damage table
and the machinery installed on its mounts.

The rules (rulebook "Fahrzeuge und Drohnen"): hits go against the shields, then the protection pool, then the
structure; protection and shields are full again after the fight, the structure is not. At half structure or below
the game master rolls on the damage table once (engine: Tempo -1, steering: Handling -1, a mount fails, fire);
targeted hits on tyres, rotors or a mount work like a result of that table, so results can add up. At structure 0
the vehicle is a wreck. The fuel gauge has four steps: full, half, reserve, empty.
"""

from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import F, Value
from django.db.models.functions import Greatest, Least
from django.utils.translation import gettext_lazy as _

from apps.characters.models.character import Character


class CharacterVehicleQuerySet(models.QuerySet):
    def with_vehicle(self):
        """The catalog vehicle, its type and its creator with the row."""
        return self.select_related("vehicle__type", "vehicle__created_by__profile")


class CharacterVehicle(models.Model):
    FUEL_EMPTY = 0
    FUEL_RESERVE = 1
    FUEL_HALF = 2
    FUEL_FULL = 3
    FUEL_CHOICES = (
        (FUEL_FULL, _("Full")),
        (FUEL_HALF, _("Half")),
        (FUEL_RESERVE, _("Reserve")),
        (FUEL_EMPTY, _("Empty")),
    )

    objects = CharacterVehicleQuerySet.as_manager()

    character = models.ForeignKey(Character, on_delete=models.CASCADE)
    vehicle = models.ForeignKey(
        "vehicles.Vehicle", on_delete=models.CASCADE, verbose_name=_("vehicle")
    )
    name = models.CharField(
        _("name"),
        max_length=100,
        blank=True,
        default="",
        help_text=_("The character's own name for it; empty: the vehicle's name."),
    )
    structure_damage = models.PositiveIntegerField(_("structure damage"), default=0)
    shields_used = models.PositiveSmallIntegerField(_("shields used"), default=0)
    fuel = models.PositiveSmallIntegerField(
        _("fuel"), choices=FUEL_CHOICES, default=FUEL_FULL
    )
    engine_hits = models.PositiveSmallIntegerField(
        _("engine hits"),
        default=0,
        help_text=_("Damage results on the engine: top speed -1 each."),
    )
    steering_hits = models.PositiveSmallIntegerField(
        _("steering hits"),
        default=0,
        help_text=_("Damage results on the steering: Handling -1 each."),
    )
    current_speed = models.PositiveSmallIntegerField(
        _("current speed"),
        default=0,
        # Containers still running the code without the field insert rows
        # during a deploy; the database fills it in for them.
        db_default=0,
        help_text=_(
            "How fast it goes now, from 0 (standing still) up to the top speed. "
            "Shooting from it counts the current speed."
        ),
    )
    is_burning = models.BooleanField(
        _("is burning"),
        default=False,
        help_text=_("Loses 1 structure each round until someone puts the fire out."),
    )
    jacked_in = models.BooleanField(
        _("jacked in"),
        default=False,
        help_text=_(
            "Its character steers it as a wire pilot, jacked in through a working "
            "data jack. Only counts while the jack works."
        ),
    )

    class Meta:
        ordering = ("id",)
        verbose_name = _("character vehicle")
        verbose_name_plural = _("character vehicles")
        constraints = [
            models.CheckConstraint(
                condition=models.Q(fuel__lte=3), name="characters_vehicle_fuel_gauge"
            )
        ]

    def __str__(self):
        return self.display_name

    def may_edit(self, user):
        return self.character.may_edit(user)

    @property
    def display_name(self):
        return self.name or self.vehicle.name

    def values(self):
        """The effective values (``apps.vehicles.values.vehicle_values``): the
        vehicle's, changed by its operational machinery and its damage. The
        machinery and the protection pool are read once per object (again after
        ``refresh_from_db`` or an install); the damage fields count as they are."""
        from apps.vehicles.values import installed_machinery, vehicle_values

        if "_value_inputs" not in self.__dict__:
            self._value_inputs = (
                installed_machinery(self),
                list(self.vehicle.get_protection()),
            )
        installed, protection = self._value_inputs
        return vehicle_values(self, installed, protection)

    def forget_values(self):
        self.__dict__.pop("_value_inputs", None)

    def refresh_from_db(self, *args, **kwargs):
        super().refresh_from_db(*args, **kwargs)
        self.forget_values()

    @property
    def structure(self):
        """The structure left."""
        return self.values().structure

    @property
    def is_wreck(self):
        return self.structure == 0

    @property
    def is_badly_damaged(self):
        """At half structure or below: the game master rolls on the damage table."""
        return self.structure * 2 <= self.values().structure_max

    @property
    def speed(self):
        """The tempo after machinery and engine hits."""
        return self.values().speed

    @property
    def current_tempo(self):
        """How fast it goes now: the tracked tempo, at most the top speed
        (``speed``), which engine hits may have lowered below it."""
        return self.values().current_speed

    def change_tempo(self, step):
        """Speed up (``step`` 1) or slow down (-1) by one tempo step, from 0 up
        to the top speed, in one UPDATE: two clicks at once both count, and
        nothing else on the row is written. Refreshes ``current_speed``."""
        top = self.values().speed
        current = Least(F("current_speed"), Value(top))
        if step > 0:
            changed = Least(current + 1, Value(top))
        else:
            changed = Greatest(current - 1, Value(0))
        type(self).objects.filter(pk=self.pk).update(current_speed=changed)
        self.current_speed = (
            type(self).objects.values_list("current_speed", flat=True).get(pk=self.pk)
        )

    @property
    def handling(self):
        """The handling after machinery and steering hits."""
        return self.values().handling

    @property
    def shields(self):
        """The shields left."""
        return self.values().shields

    def clean(self):
        if not self.vehicle_id:
            return
        values = self.values()
        if self.structure_damage > values.structure_max:
            raise ValidationError(
                {"structure_damage": _("More than the vehicle's structure.")}
            )
        if self.shields_used > values.shields_max:
            raise ValidationError(
                {"shields_used": _("More than the vehicle's shields.")}
            )

    def install_default_machinery(self):
        """Install each mount's default machinery (``VehicleMount.default_machinery``)
        that fits, on a newly added vehicle; mounts that already carry machinery
        keep it."""
        taken = set(
            self.charactervehiclemachinery_set.values_list("mount_id", flat=True)
        )
        rows = [
            self.charactervehiclemachinery_set.model(
                character_vehicle=self, mount=mount, machinery=mount.default_machinery
            )
            for mount in self.vehicle.vehiclemount_set.select_related(
                "default_machinery"
            )
            if mount.default_machinery_id
            and mount.pk not in taken
            and mount.fits(mount.default_machinery)
        ]
        self.charactervehiclemachinery_set.model.objects.bulk_create(rows)
        self.forget_values()
        return rows

    def recover_after_fight(self):
        """Protection and shields are full again after the fight; the structure is not."""
        self.charactervehicleprotectionused_set.all().delete()
        if self.shields_used:
            self.shields_used = 0
            self.save(update_fields=["shields_used"])

    def install(self, mount, machinery):
        """Install ``machinery`` on ``mount`` (one of this vehicle's), replacing what was there."""
        if mount.vehicle_id != self.vehicle_id:
            raise ValueError(_("This mount is not on this vehicle."))
        if not mount.fits(machinery):
            raise ValueError(_("This machinery does not fit this mount."))
        installed, _created = self.charactervehiclemachinery_set.update_or_create(
            mount=mount, defaults={"machinery": machinery, "is_operational": True}
        )
        self.forget_values()
        return installed


class CharacterVehicleProtectionUsed(models.Model):
    """Spent protection of one type, as ``CharacterRiotGearProtectionUsed``."""

    character_vehicle = models.ForeignKey(CharacterVehicle, on_delete=models.CASCADE)
    protection_type = models.ForeignKey(
        "armory.ProtectionType", on_delete=models.CASCADE
    )
    value = models.PositiveSmallIntegerField(_("value"), default=0)

    class Meta:
        ordering = ("character_vehicle__id",)
        constraints = [
            models.UniqueConstraint(
                fields=("character_vehicle", "protection_type"),
                name="characters_vehicle_protection_used_once",
            )
        ]


class CharacterVehicleMachinery(models.Model):
    """Machinery installed on one mount of a character's vehicle; ``is_operational`` False after the damage
    table's "a mount fails" or a targeted hit."""

    character_vehicle = models.ForeignKey(CharacterVehicle, on_delete=models.CASCADE)
    mount = models.ForeignKey(
        "vehicles.VehicleMount", on_delete=models.CASCADE, verbose_name=_("mount")
    )
    machinery = models.ForeignKey(
        "vehicles.VehicleMachinery",
        on_delete=models.CASCADE,
        verbose_name=_("machinery"),
    )
    is_operational = models.BooleanField(_("is operational"), default=True)

    class Meta:
        ordering = ("mount__ordering", "mount__id")
        verbose_name = _("installed machinery")
        verbose_name_plural = _("installed machinery")
        constraints = [
            models.UniqueConstraint(
                fields=("character_vehicle", "mount"),
                name="characters_vehicle_one_machinery_per_mount",
            )
        ]

    def __str__(self):
        return f"{self.machinery} ({self.mount})"

    def clean(self):
        if self.mount_id and self.character_vehicle_id:
            if self.mount.vehicle_id != self.character_vehicle.vehicle_id:
                raise ValidationError(
                    {"mount": _("This mount is not on this vehicle.")}
                )
            if self.machinery_id and not self.mount.fits(self.machinery):
                raise ValidationError(
                    {"machinery": _("This machinery does not fit this mount.")}
                )
