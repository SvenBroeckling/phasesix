"""Reputation awarded to a character, kept as a log next to the reputation total."""

from django.db import models
from django.utils.translation import gettext_lazy as _

from apps.characters.models.character import Character


class CharacterReputationAward(models.Model):
    character = models.ForeignKey(
        Character, on_delete=models.CASCADE, related_name="reputation_awards"
    )
    amount = models.IntegerField(_("amount"))
    reason = models.CharField(_("reason"), max_length=200, blank=True)
    awarded_by = models.ForeignKey(
        "auth.User",
        verbose_name=_("awarded by"),
        on_delete=models.SET_NULL,
        blank=True,
        null=True,
    )
    created_at = models.DateTimeField(_("created at"), auto_now_add=True)

    class Meta:
        ordering = ("-created_at", "-id")
        verbose_name = _("Reputation award")
        verbose_name_plural = _("Reputation awards")

    def __str__(self):
        return f"{self.character}: {self.amount:+d}"
