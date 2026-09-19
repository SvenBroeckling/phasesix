"""Foes and familiars tracked on a character sheet."""

from django.db import models
from django.utils.translation import gettext_lazy as _
from sorl.thumbnail import get_thumbnail

from apps.characters.models.character import Character, HealthTrackMixin
from phasesix.models import ImageFocalPointMixin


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

    class Meta:
        ordering = ("name", "foe__name_de")
        verbose_name = _("character foe")
        verbose_name_plural = _("character foes")

    def __str__(self):
        return self.name or self.foe.name

    def may_edit(self, user):
        return self.character.may_edit(user)

    def get_image_url(self, geometry="180", crop="center"):
        # Prefer custom image if available; otherwise fall back to the base Foe image
        if self.image:
            return get_thumbnail(
                self.image, geometry, crop=self.get_image_crop(crop), quality=99
            ).url
        return self.foe.get_image_url(geometry, crop)

    @property
    def wounds_taken(self):
        return self.max_health - self.health
