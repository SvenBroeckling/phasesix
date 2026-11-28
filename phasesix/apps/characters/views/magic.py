"""Arcana, spells and recipes."""

from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.http import Http404, HttpResponseRedirect, JsonResponse
from django.shortcuts import get_object_or_404
from django.views import View
from django.views.generic import TemplateView

from apps.campaigns.consumers import roll_and_send
from apps.characters.models import CharacterRecipe, CharacterSpell
from apps.characters.spell_modifications import spell_modification_menu
from apps.characters.views.base import OK, CharacterEditView
from apps.magic.models import SpellTemplate
from apps.potions.models import RecipeIngredient


class CharacterModifyArcanaView(CharacterEditView):
    forbidden_response = OK

    def edit(self, request, character, **kwargs):
        character.modify_arcana(kwargs["mode"])
        return JsonResponse(OK)


class CharacterCastSpellView(View):
    def post(self, request, *args, **kwargs):
        character_spell = CharacterSpell.objects.get(id=kwargs["pk"])
        character = character_spell.character
        if not character.may_edit(request.user):
            raise PermissionDenied()
        if character_spell.arcana_cost <= character.arcana:
            character.arcana -= character_spell.arcana_cost
            roll_and_send(
                character.id,
                f"{character_spell.dice_value}d6",
                header=character_spell.spell.name,
                description=f"{character_spell.spell.rules}",
                minimum_roll=character.minimum_roll,
                user=request.user,
            )
            character.save()
        return HttpResponseRedirect(character.get_absolute_url())


class XhrAddSpellTemplateView(CharacterEditView, TemplateView):
    """The spell sidebar's "Add Modification" modal (GET, ``pk`` is the spell row)
    and adding one (POST, ``pk`` is the character)."""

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
        context["menu"] = spell_modification_menu(character_spell, templates)
        return context

    def edit(self, request, character, **kwargs):
        try:
            pk = int(request.POST.get("spell_template_pk", ""))
        except ValueError:
            raise Http404("No such spell template.") from None
        spell_template = get_object_or_404(
            SpellTemplate.objects.offered_to(character), pk=pk
        )
        character_spell = get_object_or_404(
            character.characterspell_set, id=request.POST["character_spell_pk"]
        )
        character_spell.characterspelltemplate_set.create(spell_template=spell_template)
        return HttpResponseRedirect(character.get_absolute_url())


class CharacterRecipeActionView(View):
    def post(self, request, *args, **kwargs):
        character_recipe = get_object_or_404(CharacterRecipe, id=kwargs["pk"])
        if not character_recipe.may_edit(request.user):
            raise PermissionDenied()

        mode = kwargs["mode"]
        if mode == "brew":
            with transaction.atomic():
                character_recipe = CharacterRecipe.objects.select_for_update().get(
                    id=character_recipe.id
                )
                if not character_recipe.brew():
                    return JsonResponse({"status": "not_possible"}, status=400)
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
