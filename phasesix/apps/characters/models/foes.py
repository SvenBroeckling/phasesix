"""Foes and familiars tracked on a character sheet."""

from django.db import models
from django.utils.translation import gettext_lazy as _
from sorl.thumbnail import get_thumbnail

from apps.characters.models.character import Character, HealthTrackMixin
from apps.rules import protection
from apps.table_phasesix.dice import DEFAULT_MINIMUM
from phasesix.models import ImageFocalPointMixin
from phasesix.utils import translated_value


class CharacterFoe(HealthTrackMixin, ImageFocalPointMixin):
    character = models.ForeignKey(Character, on_delete=models.CASCADE)
    foe = models.ForeignKey("rules.Foe", on_delete=models.CASCADE)
    health = models.IntegerField(_("health"), default=0)
    max_health = models.IntegerField(_("max health"), default=0)
    boost = models.IntegerField(_("boost"), default=0)
    name = models.CharField(_("name"), max_length=30, null=True, blank=True)
    is_familiar = models.BooleanField(_("is familiar"), default=False)
    image = models.ImageField(
        _("image"),
        upload_to="character_foe_images",
        max_length=256,
        blank=True,
        null=True,
    )
    # The foe's protection this companion has spent, ``{"<protection type
    # id>": points}`` (``apps.rules.protection``, as a table token keeps it).
    protection_used = models.JSONField(
        _("protection used"),
        default=dict,
        blank=True,
        # Containers still running the code without the field insert rows
        # during a deploy; the database fills it in for them.
        db_default=models.Value({}, output_field=models.JSONField()),
    )

    class Meta:
        ordering = ("name", "foe__name_de")
        verbose_name = _("character foe")
        verbose_name_plural = _("character foes")

    def __str__(self):
        return self.name or translated_value(self.foe, "name")

    def may_edit(self, user):
        return self.character.may_edit(user)

    def shown_image_owner(self, viewer):
        """The pet itself if it has an image, else its foe or the foe's wiki
        page (``apps.worlds.shown``), else None."""
        return self if self.image else self.foe.shown_image_owner(viewer)

    def get_image_url(self, geometry="180", crop="center"):
        # Prefer custom image if available; otherwise fall back to the base Foe image
        if self.image:
            return get_thumbnail(
                self.image, geometry, crop=self.get_image_crop(crop), quality=99
            ).url
        return self.foe.get_image_url(geometry, crop)

    @property
    def minimum_roll(self):
        """The minimum of the pet's own rolls, wherever they are made (its sheet
        sidebar, its table panel, the table's tray). A pet has no minimum of its
        own yet, so it rolls with the default 5+, never with its owner's. A pet's
        minimum value would take its place here."""
        return DEFAULT_MINIMUM

    @property
    def wounds_taken(self):
        return self.max_health - self.health

    def _foe_protections(self):
        return self.foe.foeprotection_set.select_related("protection_type")

    def protection_rows(self):
        """A ``ProtectionState`` (value, used, available) per kind of the
        foe's protection, in the foe's order; spent points clamped to 0..value."""
        return protection.states(self._foe_protections(), self.protection_used)

    def _save_protection(self, used):
        self.protection_used = used
        self.save(update_fields=["protection_used"])
        return self.protection_rows()

    def spend_protection(self, protection_type, amount=1):
        """Spend ``amount`` points of ``protection_type`` (a ``ProtectionType``,
        ``FoeProtection`` or id), at most what is left; returns the new
        ``protection_rows``. ``ValueError`` if the foe has no such protection.

        Call it on a row locked with ``select_for_update`` and freshly loaded:
        it writes the whole mapping, from what this instance holds. (Other
        writes of the row save only their own fields, ``modify_health`` too.)
        """
        return self._save_protection(
            protection.spend(
                self._foe_protections(), self.protection_used, protection_type, amount
            )
        )

    def restore_protection(self, protection_type, amount=1):
        """Restore ``amount`` spent points of ``protection_type``, at most what
        was spent; returns the new ``protection_rows``. Lock the row as for
        ``spend_protection``."""
        return self._save_protection(
            protection.restore(
                self._foe_protections(), self.protection_used, protection_type, amount
            )
        )

    def restore_all_protection(self):
        """Restore every spent point; returns the new ``protection_rows``. Lock
        the row as for ``spend_protection``."""
        return self._save_protection(protection.restore_all())
