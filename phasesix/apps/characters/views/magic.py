"""Arcana, spells and recipes."""

from django.core.exceptions import PermissionDenied
from django.http import Http404, HttpResponseRedirect, JsonResponse
from django.shortcuts import get_object_or_404, render
from django.template.response import TemplateResponse
from django.urls import reverse
from django.utils.translation import gettext as _
from django.views import View
from django.views.generic import TemplateView

from apps.campaigns.consumers import roll_and_send
from apps.characters.models import Character, CharacterRecipe, CharacterSpell
from apps.characters.models.recipes import BrewNeedsDice
from apps.characters.spell_modifications import spell_modification_menu
from apps.characters.views.base import OK, CharacterEditView
from apps.magic.models import SpellTemplate
from apps.potions.models import RecipeIngredient
from phasesix.transactions import atomic_without_cache


class CharacterModifyArcanaView(CharacterEditView):
    forbidden_response = OK

    def edit(self, request, character, **kwargs):
        character.modify_arcana(kwargs["mode"])
        return JsonResponse(OK)


class CharacterCastSpellView(View):
    """The spell sidebar's Cast: spends the spell's arcana and rolls it. Without
    enough arcana it says so (``{"error": ...}``, shown by the sidebar) instead of
    doing nothing."""

    def post(self, request, *args, **kwargs):
        character_spell = get_object_or_404(
            CharacterSpell.objects.select_related("character", "spell"),
            id=kwargs["pk"],
        )
        character = character_spell.character
        if not character.may_edit(request.user):
            raise PermissionDenied()
        cost = character_spell.arcana_cost
        # Spent under the row's lock, from the arcana the character has now.
        if not character.spend_arcana(cost):
            arcana = character.current_arcana
            return JsonResponse(
                {
                    "error": _(
                        "Not enough arcana: %(spell)s costs %(cost)s, "
                        "%(character)s has %(arcana)s."
                    )
                    % {
                        "spell": character_spell.name,
                        "cost": cost,
                        "character": character.name,
                        "arcana": arcana,
                    }
                },
                status=409,
            )
        roll_and_send(
            character.id,
            f"{character_spell.dice_value}d6",
            header=character_spell.spell.name,
            description=f"{character_spell.spell.rules}",
            minimum_roll=character.spell_minimum_roll,
            user=request.user,
        )
        return HttpResponseRedirect(character.get_absolute_url())


class XhrAddSpellTemplateView(CharacterEditView, TemplateView):
    """The spell sidebar's "Add Modification" modal (GET, ``pk`` is the spell row)
    and adding one (POST, ``pk`` is the character), which leads back to the modal."""

    template_name = "characters/modals/add_spell_template.html"

    def get_context_data(self, **kwargs):
        character_spell = get_object_or_404(
            CharacterSpell.objects.select_related(
                "character", "spell__type", "spell__variant", "spell__shape"
            ),
            id=kwargs["pk"],
        )
        character = character_spell.character
        # As the POST (CharacterEditView): only who may edit the character.
        if not character.may_edit(self.request.user):
            raise PermissionDenied()
        templates = (
            SpellTemplate.objects.offered_to(character)
            .select_related("category")
            .prefetch_related(
                "spelltemplatemodifier_set__variant_change",
                "spelltemplatemodifier_set__type_change",
                "spelltemplatemodifier_set__shape_change",
            )
            .order_by("pk")
        )

        context = super().get_context_data(**kwargs)
        context["character"] = character
        context["character_spell"] = character_spell
        # Per category (only those with templates the character may add): what each
        # template changes on this spell and costs, and what the spell has already.
        # After adding (the POST's redirect, ``?added=<template id>``): that template's
        # tile says so, its category is the open tab and its button takes the focus.
        try:
            added_pk = int(self.request.GET.get("added", ""))
        except ValueError:
            added_pk = None
        context["menu"] = spell_modification_menu(character_spell, templates, added_pk)
        return context

    def post(self, request, *args, **kwargs):
        # The modal renders what a failed POST answers: a short message, not an error page.
        try:
            return super().post(request, *args, **kwargs)
        except (Http404, PermissionDenied) as error:
            forbidden = isinstance(error, PermissionDenied)
            return TemplateResponse(
                request,
                "characters/modals/_spell_template_error.html",
                {"forbidden": forbidden},
                status=403 if forbidden else 404,
            )

    def edit(self, request, character, **kwargs):
        try:
            pk = int(request.POST.get("spell_template_pk", ""))
            spell_pk = int(request.POST.get("character_spell_pk", ""))
        except ValueError:
            raise Http404("No such spell or spell template.") from None
        spell_template = get_object_or_404(
            SpellTemplate.objects.offered_to(character), pk=pk
        )
        character_spell = get_object_or_404(character.characterspell_set, id=spell_pk)
        # A new affinity, school or shape replaces the spell's old one (in one transaction).
        character_spell.add_template(spell_template)
        # The modal follows this redirect (data-fetch-form-follow-redirect) and shows the
        # spell's new values in place, with the added template marked.
        url = reverse(
            "characters:xhr_add_spell_template", kwargs={"pk": character_spell.pk}
        )
        return HttpResponseRedirect(f"{url}?added={spell_template.pk}")


def _dice_count(value):
    """A non-negative count from a form field; anything else is 0."""
    try:
        return max(int(value or 0), 0)
    except (TypeError, ValueError):
        return 0


class CharacterRecipeActionView(View):
    """The recipe actions. ``brew`` comes from the recipe card's quick button
    (JSON) or the recipe sidebar's brew form (``brew_form``, BR2: the knowledge
    to roll and the bonus and destiny dice to spend); the form gets a redirect
    on success and itself again with the reason when it can't brew."""

    def post(self, request, *args, **kwargs):
        character_recipe = get_object_or_404(CharacterRecipe, id=kwargs["pk"])
        if not character_recipe.may_edit(request.user):
            raise PermissionDenied()

        mode = kwargs["mode"]
        if mode in ("brew", "use"):
            character_recipe.character.check_counters()
        if mode == "brew":
            return self.brew(request, character_recipe)
        elif mode == "use":
            if not character_recipe.use_prepared():
                return JsonResponse({"status": "not_possible"}, status=400)
        else:
            ingredient = get_object_or_404(
                RecipeIngredient,
                id=kwargs["ingredient_pk"],
                recipe=character_recipe.recipe,
            )
            if mode == "add_ingredient":
                character_recipe.add_ingredient(ingredient)
            elif mode == "remove_ingredient":
                character_recipe.remove_ingredient(ingredient)
            elif mode == "fill_ingredient":
                character_recipe.fill_ingredient(ingredient)
            elif mode == "empty_ingredient":
                character_recipe.empty_ingredient(ingredient)
            else:
                raise Http404("Invalid recipe action")

        return JsonResponse({"status": "ok"})

    def brew(self, request, character_recipe):
        form = "brew_form" in request.POST
        knowledge = None
        if request.POST.get("knowledge"):
            options = {str(k.pk): k for k, _pool in character_recipe.brewing_options}
            knowledge = options.get(request.POST["knowledge"])
            if knowledge is None:
                raise Http404("No such knowledge for this brew.")

        def refuse(message, status):
            if not form:
                return JsonResponse(
                    {"status": status, "message": str(message)}, status=400
                )
            return render(
                request,
                "characters/sidebar/_brew_form.html",
                {"object": character_recipe, "may_edit": True, "error": message},
                status=400,
            )

        # The ingredients are read after the lock, so not from the cache.
        with atomic_without_cache():
            locked = CharacterRecipe.objects.select_for_update().get(
                id=character_recipe.id
            )
            # The character's row too: what is left of the bonus and destiny
            # dice is read and spent under the lock (two brews, the sheet's
            # dice counter).
            locked.character = Character.objects.select_for_update().get(
                pk=locked.character_id
            )
            try:
                result = locked.brew(
                    user=request.user,
                    knowledge=knowledge,
                    bonus_dice=_dice_count(request.POST.get("bonus_dice")),
                    destiny_dice=_dice_count(request.POST.get("destiny_dice")),
                )
            except BrewNeedsDice:
                return refuse(
                    _(
                        "No dice to roll: the pool is 0 or less. Spend bonus or "
                        "destiny dice to brew; only those are rolled."
                    ),
                    "needs_dice",
                )
        if result is None:
            return refuse(_("Ingredients are missing."), "not_possible")
        if form:
            return HttpResponseRedirect(character_recipe.character.get_absolute_url())
        return JsonResponse(
            {
                "status": "ok",
                "brewed": result.brewed,
                "successes": result.successes,
                "successes_needed": result.needed,
            }
        )
