import json
import logging
from base64 import b64decode
from io import BytesIO
from mimetypes import guess_type
from pathlib import Path

import openai
from django.conf import settings
from django.core.files.base import ContentFile
from django.db import transaction
from django.utils.translation import gettext
from PIL import Image

from apps.armory.models import Item, RiotGear, Weapon
from apps.body_modifications.models import BodyModification
from apps.characters.energy import starts_switched_on
from apps.curators_desk.utils import get_homebrew_models
from apps.homebrew.models import homebrew_for_character
from apps.horror.models import Quirk
from apps.magic.models import BaseSpell
from apps.potions.models import Recipe
from apps.rules.models import Foe, Template, extension_q, without_hidden
from apps.worlds.models import Language, WorldLeadImage
from apps.worlds.shown import NO_VIEWER
from phasesix.ai import get_client, parse_json_object, response_text

logger = logging.getLogger(__name__)


class LeadImageError(Exception):
    """Why no start page image was made, as a message for the superuser."""


class CharacterLeadImageService:
    """Create a transparent start-page image from a character portrait.

    The model is ``OPENAI_LEAD_IMAGE_MODEL``: it must support transparent
    backgrounds (``gpt-image-2`` refuses them with a 400). An answer without
    transparent pixels is refused rather than saved as an opaque picture.
    """

    # A request waits in a web worker: at most 90 s, without retries (a real
    # cut-out took 18 s; the SDK default is 600 s with two retries).
    CLIENT_OPTIONS = {"timeout": 90, "max_retries": 0}
    # The input formats images.edit takes; others are sent as PNG.
    API_IMAGE_TYPES = {"image/png", "image/jpeg", "image/webp"}
    PROMPT = (
        "Remove the entire background from this character portrait. "
        "Keep the character unchanged and return only the character "
        "on a transparent background."
    )

    def __init__(self, character, world):
        self.character = character
        self.world = world
        # The start page shows the result to everyone, so a wiki page's picture
        # only counts if everyone may see it.
        self.pictured = character.shown_image_owner(NO_VIEWER)

    def create(self):
        if self.pictured is None:
            raise LeadImageError(gettext("This character does not have an image."))
        model = settings.OPENAI_LEAD_IMAGE_MODEL
        try:
            client = get_client(**self.CLIENT_OPTIONS)
        except ValueError as exc:
            raise LeadImageError(
                gettext("The OpenAI API key is not configured.")
            ) from exc
        try:
            response = client.images.edit(
                model=model,
                image=self._source_image(),
                prompt=self.PROMPT,
                background="transparent",
                output_format="png",
            )
        except openai.APIStatusError as exc:
            logger.exception(
                "OpenAI background removal refused for character=%s model=%s",
                self.character.pk,
                model,
            )
            raise LeadImageError(
                gettext("OpenAI refused the image (%(model)s): %(error)s")
                % {"model": model, "error": api_error_message(exc)}
            ) from exc
        except openai.OpenAIError as exc:
            logger.exception(
                "OpenAI background removal failed for character=%s model=%s",
                self.character.pk,
                model,
            )
            raise LeadImageError(
                gettext("OpenAI could not be reached. Please try again later.")
            ) from exc

        image_data = response.data[0].b64_json if response.data else None
        png = b64decode(image_data) if image_data else b""
        if not has_transparency(png):
            logger.error(
                "OpenAI background removal returned no transparent image "
                "for character=%s model=%s",
                self.character.pk,
                model,
            )
            raise LeadImageError(
                gettext(
                    "OpenAI returned no image with a transparent background "
                    "(%(model)s)."
                )
                % {"model": model}
            )

        filename = f"{Path(self.pictured.image.name).stem}-lead.png"
        lead_image = WorldLeadImage(world=self.world, character=self.character)
        lead_image.image.save(filename, ContentFile(png), save=False)
        try:
            lead_image.save()
        except Exception:
            lead_image.image.delete(save=False)
            raise
        return lead_image

    def _source_image(self):
        """The portrait as an upload tuple, converted to PNG if images.edit
        does not take its format."""
        name = Path(self.pictured.image.name).name
        try:
            with self.pictured.image.open("rb") as image_file:
                data = image_file.read()
            content_type = guess_type(name)[0]
            if content_type in self.API_IMAGE_TYPES:
                return name, data, content_type
            buffer = BytesIO()
            Image.open(BytesIO(data)).convert("RGBA").save(buffer, "PNG")
        except (OSError, ValueError) as exc:
            logger.exception(
                "Character image unreadable for character=%s", self.character.pk
            )
            raise LeadImageError(
                gettext("The character image could not be read.")
            ) from exc
        return f"{Path(name).stem}.png", buffer.getvalue(), "image/png"


def api_error_message(exc):
    """The message of an OpenAI error answer, without the status code prefix."""
    body = exc.body
    if isinstance(body, dict):
        message = body.get("message") or (body.get("error") or {}).get("message")
        if message:
            return message
    return exc.message


def has_transparency(data):
    """Whether ``data`` is an image with at least one transparent pixel."""
    try:
        image = Image.open(BytesIO(data))
        image.load()
    except Exception:
        return False
    if image.mode not in ("RGBA", "LA", "PA") and "transparency" not in image.info:
        return False
    return image.convert("RGBA").getchannel("A").getextrema()[0] < 255


class CharacterRandomFillService:
    def __init__(self, character, user):
        self.character = character
        # Who asked for the fill: the game master is offered the campaign's
        # hidden homebrew, anyone else only what players see.
        self.user = user

    def _qs_for_extensions(self, model):
        """The objects of ``model`` the character may get: those of its
        extensions, without other characters' and campaigns' homebrew and
        without the campaign's homebrew the user may not see
        (``homebrew_for_character``). An NPC may get the homebrew of the
        campaign whose plot it belongs to, and the NPC-only lineages and
        templates. The options and the objects applied both come from here."""
        qs = homebrew_for_character(
            self._qs_in_extensions(model), self.character, self.user
        )
        if hasattr(qs, "choosable_for"):
            qs = qs.choosable_for(self.character)
        return qs

    def _qs_in_extensions(self, model):
        if hasattr(model.objects, "for_extensions"):
            try:
                return model.objects.for_extensions(self.character.extensions)
            except Exception:
                return model.objects.all()
        try:
            extensions = self.character.extensions
            in_scope = model.objects.filter(extension_q(extensions)).distinct()
            return without_hidden(in_scope, extensions)
        except Exception:
            return model.objects.all()

    def _has_extension(self, identifier):
        if self.character.extension_enabled.get(identifier):
            return True
        world = self.character.world
        if world and world.identifier == identifier:
            return True
        if world and world.fixed_extensions.filter(identifier=identifier).exists():
            return True
        return False

    def _openai_random_fill_options(self):
        options = {}
        for model in get_homebrew_models():
            qs = self._qs_for_extensions(model)

            if model is BaseSpell:
                if not self._has_extension("magic"):
                    qs = qs.none()
                else:
                    origins = self.character.unlocked_spell_origins
                    if origins.exists():
                        qs = qs.filter(origin__in=origins)
                    else:
                        qs = qs.none()

            if model is Quirk and not self._has_extension("horror"):
                qs = qs.none()

            options[model.__name__] = [
                {"pk": obj.pk, "name": getattr(obj, "name", str(obj))}
                for obj in qs.order_by("id")
            ]
        return options

    def _openai_random_fill_prompt(self):
        templates = [
            {
                "pk": ct.template.pk,
                "name": ct.template.name,
                "cost": ct.template.cost,
            }
            for ct in self.character.charactertemplate_set.select_related("template")
        ]
        extensions = [
            {"pk": ext.pk, "name": ext.name} for ext in self.character.extensions.all()
        ]
        world = self.character.world
        character_payload = {
            "name": self.character.name,
            "description": self.character.shown_text(self.user).plain,
            "world": {"pk": world.pk, "name": world.name} if world else None,
            "extensions": extensions,
            "current_templates": templates,
            "template_points_available": self.character.reputation_available,
            "spell_points_available": self.character.spell_points_available,
        }
        options = self._openai_random_fill_options()

        return (
            "You are selecting equipment, templates, and abilities for a tabletop RPG character. "
            "Return ONLY a JSON object. Use ONLY the provided pk values from the options list. "
            "Pick a reasonable amount that fits the character description, world, and templates.\n\n"
            "Constraints:\n"
            f"- template_points_available: {self.character.reputation_available}\n"
            f"- spell_points_available: {self.character.spell_points_available}\n"
            "- Use at most 3 templates, 3 weapons, 2 riot_gear, 10 items, 4 spells, 3 body_modifications.\n"
            "- Prefer variety and avoid duplicates unless it makes sense.\n\n"
            "Return JSON with these keys (empty arrays if none):\n"
            "{\n"
            '  "templates": [{"pk": 1}],\n'
            '  "weapons": [{"pk": 2}],\n'
            '  "riot_gear": [{"pk": 3}],\n'
            '  "items": [{"pk": 4, "quantity": 2}],\n'
            '  "spells": [{"pk": 5}],\n'
            '  "body_modifications": [{"pk": 6}],\n'
            '  "quirks": [{"pk": 7}],\n'
            '  "languages": [{"pk": 8}],\n'
            '  "foes": [{"pk": 9}],\n'
            '  "recipes": [{"pk": 10}]\n'
            "}\n\n"
            "Character:\n"
            f"{json.dumps(character_payload, ensure_ascii=False)}\n\n"
            "Options by model (pk + name only):\n"
            f"{json.dumps(options, ensure_ascii=False)}"
        )

    def _apply_openai_random_fill(self, data):
        def normalize_pk_list(value):
            pks = []
            if not isinstance(value, list):
                return pks
            for entry in value:
                if isinstance(entry, dict):
                    pk = entry.get("pk") or entry.get("id")
                else:
                    pk = entry
                try:
                    pk = int(pk)
                except (TypeError, ValueError):
                    continue
                if pk > 0:
                    pks.append(pk)
            return pks

        def normalize_item_list(value):
            items = []
            if not isinstance(value, list):
                return items
            for entry in value:
                if isinstance(entry, dict):
                    pk = entry.get("pk") or entry.get("id")
                    quantity = entry.get("quantity", 1)
                else:
                    pk = entry
                    quantity = 1
                try:
                    pk = int(pk)
                    quantity = int(quantity)
                except (TypeError, ValueError):
                    continue
                if pk > 0:
                    items.append((pk, max(1, quantity)))
            return items

        added = {
            "templates": 0,
            "weapons": 0,
            "riot_gear": 0,
            "items": 0,
            "spells": 0,
            "body_modifications": 0,
            "quirks": 0,
            "languages": 0,
            "foes": 0,
            "recipes": 0,
        }

        with transaction.atomic():
            template_points_left = self.character.reputation_available
            template_pks = normalize_pk_list(data.get("templates", []))
            if template_pks:
                for template in self._qs_for_extensions(Template).filter(
                    pk__in=template_pks
                ):
                    if (
                        template.cost <= template_points_left
                        and not self.character.charactertemplate_set.filter(
                            template=template
                        ).exists()
                    ):
                        self.character.add_template(template)
                        template_points_left -= template.cost
                        added["templates"] += 1

            spell_points_left = self.character.spell_points_available
            spell_pks = normalize_pk_list(
                data.get("spells", []) or data.get("base_spells", [])
            )
            if spell_pks and self._has_extension("magic"):
                allowed_origins = list(self.character.unlocked_spell_origins)
                for spell in self._qs_for_extensions(BaseSpell).filter(
                    pk__in=spell_pks
                ):
                    if spell.origin and spell.origin not in allowed_origins:
                        continue
                    if (
                        spell.spell_point_cost <= spell_points_left
                        and not self.character.characterspell_set.filter(
                            spell=spell
                        ).exists()
                    ):
                        self.character.characterspell_set.create(spell=spell)
                        spell_points_left -= spell.spell_point_cost
                        added["spells"] += 1

            weapon_pks = normalize_pk_list(data.get("weapons", []))
            if weapon_pks:
                for weapon in self._qs_for_extensions(Weapon).filter(pk__in=weapon_pks):
                    if not self.character.characterweapon_set.filter(
                        weapon=weapon
                    ).exists():
                        self.character.characterweapon_set.create(weapon=weapon)
                        added["weapons"] += 1

            riot_gear_pks = normalize_pk_list(data.get("riot_gear", []))
            if riot_gear_pks:
                for gear in self._qs_for_extensions(RiotGear).filter(
                    pk__in=riot_gear_pks
                ):
                    if not self.character.characterriotgear_set.filter(
                        riot_gear=gear
                    ).exists():
                        self.character.characterriotgear_set.create(riot_gear=gear)
                        self.character.clear_aspect_modifiers_cache()
                        added["riot_gear"] += 1

            item_entries = normalize_item_list(data.get("items", []))
            if item_entries:
                items_qs = self._qs_for_extensions(Item).filter(
                    pk__in=[pk for pk, _ in item_entries]
                )
                item_map = {item.pk: item for item in items_qs}
                for pk, quantity in item_entries:
                    item = item_map.get(pk)
                    if not item:
                        continue
                    if (
                        self.character.characteritem_set.filter(item=item).exists()
                        and not item.is_container
                    ):
                        ci = self.character.characteritem_set.filter(item=item).latest(
                            "id"
                        )
                        ci.quantity += quantity
                        ci.save(update_fields=["quantity"])
                    else:
                        self.character.characteritem_set.create(
                            item=item, quantity=quantity
                        )
                    added["items"] += quantity

            body_modification_pks = normalize_pk_list(
                data.get("body_modifications", [])
            )
            if body_modification_pks and self._has_extension("bodymod"):
                for modification in self._qs_for_extensions(BodyModification).filter(
                    pk__in=body_modification_pks
                ):
                    if self.character.characterbodymodification_set.filter(
                        body_modification=modification
                    ).exists():
                        continue
                    socket_location = (
                        modification.bodymodificationsocketlocation_set.select_related(
                            "socket_location"
                        )
                        .order_by("id")
                        .first()
                    )
                    if not socket_location:
                        continue
                    self.character.characterbodymodification_set.create(
                        body_modification=modification,
                        socket_location=socket_location.socket_location,
                        socket_amount=socket_location.socket_amount,
                        is_active=starts_switched_on(modification),
                    )
                    self.character.clear_aspect_modifiers_cache()
                    added["body_modifications"] += 1

            quirk_pks = normalize_pk_list(data.get("quirks", []))
            if quirk_pks and self._has_extension("horror"):
                for quirk in self._qs_for_extensions(Quirk).filter(pk__in=quirk_pks):
                    if not self.character.characterquirk_set.filter(
                        quirk=quirk
                    ).exists():
                        self.character.add_quirk(quirk)
                        added["quirks"] += 1

            language_pks = normalize_pk_list(data.get("languages", []))
            if language_pks:
                for language in self._qs_for_extensions(Language).filter(
                    pk__in=language_pks
                ):
                    if not self.character.characterlanguage_set.filter(
                        language=language
                    ).exists():
                        self.character.characterlanguage_set.create(language=language)
                        added["languages"] += 1

            foe_pks = normalize_pk_list(data.get("foes", []))
            if foe_pks:
                for foe in self._qs_for_extensions(Foe).filter(pk__in=foe_pks):
                    if not self.character.characterfoe_set.filter(foe=foe).exists():
                        self.character.characterfoe_set.create(
                            foe=foe, health=foe.health, max_health=foe.health
                        )
                        added["foes"] += 1

            recipe_pks = normalize_pk_list(data.get("recipes", []))
            if recipe_pks:
                for recipe in self._qs_for_extensions(Recipe).filter(pk__in=recipe_pks):
                    if not self.character.characterrecipe_set.filter(
                        recipe=recipe
                    ).exists():
                        self.character.characterrecipe_set.create(recipe=recipe)
                        added["recipes"] += 1

        return added

    def fill_randomly_from_openai(self):
        client = get_client()
        prompt = self._openai_random_fill_prompt()
        try:
            response = client.responses.create(
                model=settings.OPENAI_TRANSLATION_MODEL,
                input=prompt,
            )
            output_text = response_text(response)
            if not output_text:
                raise ValueError("OpenAI did not return any content.")
        except Exception:
            logger.exception(
                "OpenAI random fill request failed for character=%s",
                self.character.pk,
            )
            raise

        data = parse_json_object(output_text)
        return self._apply_openai_random_fill(data)
