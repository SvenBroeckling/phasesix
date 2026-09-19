"""Notes a character keeps."""

from django.db import models
from django.utils.translation import gettext_lazy as _

from apps.characters.models.character import Character
from apps.characters.models.gear import CharacterItemQuerySet


class CharacterNote(models.Model):
    objects = CharacterItemQuerySet.as_manager()

    character = models.ForeignKey(Character, on_delete=models.CASCADE)
    created_at = models.DateTimeField(_("created at"), auto_now_add=True)
    is_private = models.BooleanField(_("is private"), default=False)
    subject = models.CharField(_("subject"), max_length=80, null=True, blank=True)
    text = models.TextField(_("text"))
    ordering = models.IntegerField(_("ordering"), default=1)

    class Meta:
        ordering = "ordering", "created_at"

    def may_edit(self, user):
        return self.character.may_edit(user)
