"""Shared base class for views that change a character."""

from django.core.exceptions import PermissionDenied
from django.http import JsonResponse
from django.shortcuts import get_object_or_404
from django.views import View

from apps.characters.models import Character

OK = {"status": "ok"}

FORBIDDEN = {"status": "forbidden"}


class CharacterEditView(View):
    """Base for POST endpoints that change the character given by ``pk``.

    Subclasses implement ``edit()``. ``forbidden_response`` keeps each
    endpoint's JSON answer for users without edit rights; ``None`` raises
    PermissionDenied.
    """

    forbidden_response = None

    def post(self, request, *args, **kwargs):
        character = get_object_or_404(Character, id=kwargs["pk"])
        if not character.may_edit(request.user):
            if self.forbidden_response is None:
                raise PermissionDenied()
            return JsonResponse(self.forbidden_response)
        return self.edit(request, character, **kwargs)

    def edit(self, request, character, **kwargs):
        raise NotImplementedError
