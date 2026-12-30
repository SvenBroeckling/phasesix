import ast
import inspect
import json
import os
import re
import shutil
import subprocess
import textwrap
from base64 import b64encode
from decimal import Decimal
from io import BytesIO, StringIO
from pathlib import Path
from types import SimpleNamespace
from unittest import skipUnless
from unittest.mock import Mock, PropertyMock, call, patch
from urllib.parse import urlencode
from uuid import uuid4

import httpx2
import openai
from django.contrib.auth.models import AnonymousUser, User
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.files.base import ContentFile
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError, connection, transaction
from django.db.models import ProtectedError
from django.template import Context
from django.test import RequestFactory, SimpleTestCase, TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import translation
from django.utils.text import slugify
from PIL import Image
from pypdf import PdfReader, PdfWriter
from pypdf.generic import (
    ArrayObject,
    DictionaryObject,
    FloatObject,
    NameObject,
    TextStringObject,
)

from apps.armory.models import (
    AttackMode,
    CurrencyMap,
    CurrencyMapUnit,
    Item,
    ItemType,
    Keyword,
    RiotGear,
    RiotGearType,
    Weapon,
    WeaponType,
)
from apps.armory.tests import force_keyword
from apps.characters.forms import AddCharacterToStartPageForm
from apps.characters.models import (
    CIVIC_SCORE_STEPS,
    Character,
    CharacterCurrency,
    CharacterItem,
    CharacterRecipe,
    CharacterRiotGear,
    Pronoun,
)
from apps.characters.openai import CharacterLeadImageService
from apps.characters.sheet_pdf import fill_character_sheet
from apps.characters.views import CreateCharacterInfoView
from apps.portal.templatetags.portal_extras import create_character_url
from apps.potions.models import (
    Recipe,
    RecipeCategory,
    RecipeDifficulty,
    RecipeIngredient,
    RecipeIngredientUnit,
)
from apps.rulebook.models import Book, WorldBook
from apps.rules.models import Attribute, Extension, Lineage, Template, TemplateCategory
from apps.table_phasesix.tests.utils import make_table, make_token
from apps.worlds.models import World, WorldLeadImage


class CharacterCreationRoutingTests(SimpleTestCase):
    def setUp(self):
        self.factory = RequestFactory()

    @staticmethod
    def world(identifier="tirakan", fixed_epoch=True, has_fixed_extensions=True):
        epoch = SimpleNamespace(id=20) if fixed_epoch else None
        fixed_extensions = Mock()
        fixed_extensions.exists.return_value = has_fixed_extensions
        extension = SimpleNamespace(
            id=10,
            identifier=identifier,
            fixed_epoch=epoch,
            fixed_extensions=fixed_extensions,
        )
        return SimpleNamespace(
            extension=extension,
            brand_name_de="Tirakan",
            dns_domain_name="tr.localhost",
            description_1="",
            brand_logo=SimpleNamespace(url="/static/logo.png"),
            scss_file_static="/static/theme/tirakan.scss",
        )

    def test_shared_creation_link_uses_world_defaults(self):
        for world, route, kwargs in (
            (None, "characters:create_character", {}),
            (
                self.world(),
                "characters:create_character_data",
                {"world_pk": 10, "epoch_pk": 20},
            ),
            (
                self.world(fixed_epoch=False),
                "characters:create_character_epoch",
                {"world_pk": 10},
            ),
            (
                self.world(has_fixed_extensions=False),
                "characters:create_character_extensions",
                {"world_pk": 10, "epoch_pk": 20},
            ),
        ):
            with self.subTest(route=route):
                request = self.factory.get("/", {"ruleset": "tirakan_essential"})
                request.world = world
                self.assertEqual(
                    create_character_url(Context({"request": request})),
                    reverse(route, kwargs=kwargs),
                )


class CharacterCreationInfoTests(SimpleTestCase):
    def test_pronoun_help_is_available_for_the_pronoun_field(self):
        context = CreateCharacterInfoView().pronoun_info("")

        self.assertTrue(context["title"])
        self.assertTrue(context["description"])

    def test_entity_help_explains_empty_selection(self):
        context = CreateCharacterInfoView().entity_info("")

        self.assertTrue(context["title"])
        self.assertTrue(context["description"])


class CharacterRecipeMechanicTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="recipe-user")
        self.currency_map = CurrencyMap.objects.create(name="Coins")
        self.pronoun = Pronoun.objects.create(
            nominative_de="they",
            dative_de="them",
            possessive_de="their",
            copula_verb_de="are",
        )
        self.extension = Extension.objects.create(
            name_de="Potions",
            identifier="potions",
        )
        self.lineage = Lineage.objects.create(name_de="Human")
        self.lineage.extensions.add(self.extension)
        self.character = Character.objects.create(
            name="Alchemist",
            pronoun=self.pronoun,
            lineage=self.lineage,
            currency_map=self.currency_map,
            created_by=self.user,
        )
        self.character.extensions.add(self.extension)

        item_type = ItemType.objects.create(name_de="Herbs")
        self.herb = Item.objects.create(
            name_de="Moon Herb",
            type=item_type,
            weight=0,
            price=0,
        )
        self.herb.extensions.add(self.extension)
        self.difficulty = RecipeDifficulty.objects.create(name_de="Simple")
        self.category = RecipeCategory.objects.create(name_de="Potions")
        self.recipe = Recipe.objects.create(
            category=self.category,
            difficulty=self.difficulty,
            name_de="Healing Draught",
            expected_amount=2,
        )
        self.recipe.extensions.add(self.extension)
        self.unit = RecipeIngredientUnit.objects.create(name_de="bundle")
        self.ingredient = RecipeIngredient.objects.create(
            recipe=self.recipe,
            ingredient=self.herb,
            quantity=3,
            unit=self.unit,
        )
        self.character_recipe = CharacterRecipe.objects.create(
            character=self.character,
            recipe=self.recipe,
        )
        self.client.force_login(self.user)

    @patch(
        "apps.characters.models.recipes.CharacterRecipe.brewing_pool",
        return_value=3,
    )
    @patch("apps.campaigns.consumers.roll_and_send")
    def test_brew_rolls_and_uses_up_the_ingredients_either_way(
        self, roll_and_send, _pool
    ):
        """RB5: the brewing roll needs the difficulty's successes against the
        minimum roll plus its modifier (an 11 counts twice); a failure uses up
        the ingredients and brews nothing; real dice count as brewed."""
        self.difficulty.minimum_roll_modifier = 1
        self.difficulty.successes_needed = 2
        self.difficulty.save()
        minimum = self.lineage.base_minimum_roll + 1
        herbs = CharacterItem.objects.create(
            character=self.character, item=self.herb, quantity=9
        )
        url = reverse(
            "characters:recipe_action",
            kwargs={"pk": self.character_recipe.id, "mode": "brew"},
        )
        for dice, brewed, prepared, left in (
            ([11, 3], True, 2, 6),
            ([6, 5, 1], False, 2, 3),
            (None, True, 4, 0),
        ):
            with self.subTest(dice=dice):
                roll_and_send.return_value = dice
                response = self.client.post(url)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json()["brewed"], brewed)
                self.assertEqual(
                    roll_and_send.call_args.kwargs["minimum_roll"], minimum
                )
                self.character_recipe.refresh_from_db()
                self.assertEqual(self.character_recipe.prepared_amount, prepared)
                self.assertEqual(
                    CharacterItem.objects.filter(pk=herbs.pk)
                    .values_list("quantity", flat=True)
                    .first()
                    or 0,
                    left,
                )

    def brew(self, **data):
        return self.client.post(
            reverse(
                "characters:recipe_action",
                kwargs={"pk": self.character_recipe.id, "mode": "brew"},
            ),
            data,
        )

    @patch("apps.campaigns.consumers.roll_and_send")
    def test_a_pool_of_zero_or_less_rolls_only_bonus_and_destiny_dice(
        self, roll_and_send
    ):
        """BR2: without dice the brew is refused (nothing used up, for the form
        with its reason); spent bonus dice roll alone against the minimum roll,
        destiny dice on their own from 4; both are spent."""
        from apps.rules.models import TemplateModifier

        herbs = CharacterItem.objects.create(
            character=self.character, item=self.herb, quantity=3
        )
        self.assertEqual(self.character_recipe.brewing_pool(), 0)

        response = self.brew()
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["status"], "needs_dice")
        response = self.brew(brew_form="1")
        self.assertEqual(response.status_code, 400)
        self.assertIn("error", response.context)
        roll_and_send.assert_not_called()
        herbs.refresh_from_db()
        self.assertEqual(herbs.quantity, 3)

        lucky = Template.objects.create(
            name_de="Glück",
            category=TemplateCategory.objects.create(name_de="Talente"),
        )
        for aspect in ("base_bonus_dice", "base_destiny_dice"):
            TemplateModifier.objects.create(
                template=lucky, aspect=aspect, aspect_modifier=3
            )
        self.character.add_template(lucky)
        roll_and_send.side_effect = [[6, 2], [4]]
        response = self.brew(brew_form="1", bonus_dice="2", destiny_dice="1")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            [
                (call.args[1], call.kwargs["minimum_roll"])
                for call in roll_and_send.call_args_list
            ],
            [("2d6", self.lineage.base_minimum_roll), ("1d6", 4)],
        )
        self.character.refresh_from_db()
        self.assertEqual(
            (self.character.bonus_dice_used, self.character.destiny_dice_used), (2, 1)
        )
        # 6 and the destiny 4 succeed: 2 successes, 1 needed.
        self.character_recipe.refresh_from_db()
        self.assertEqual(self.character_recipe.prepared_amount, 2)

    @patch("apps.campaigns.consumers.roll_and_send", return_value=[5])
    def test_the_brewer_picks_the_knowledge_to_roll(self, roll_and_send):
        """BR2: the recipe's knowledge first, then the character's others; the
        chosen one sets the pool; an unknown one is refused."""
        from apps.rules.models import Knowledge, TemplateModifier

        alchemy = Knowledge.objects.create(name_de="Alchemie", name_en="Alchemy")
        herbs_lore = Knowledge.objects.create(name_de="Kräuterkunde")
        trained = Template.objects.create(
            name_de="Kräuterweib",
            category=TemplateCategory.objects.create(name_de="Berufe"),
        )
        TemplateModifier.objects.create(
            template=trained, knowledge=herbs_lore, knowledge_modifier=2
        )
        self.character.add_template(trained)
        CharacterItem.objects.create(
            character=self.character, item=self.herb, quantity=3
        )

        row = CharacterRecipe.objects.get(pk=self.character_recipe.pk)
        self.assertEqual(row.brewing_options, [(alchemy, 0), (herbs_lore, 2)])

        self.assertEqual(self.brew(brew_form="1", knowledge="999999").status_code, 404)
        response = self.brew(brew_form="1", knowledge=str(herbs_lore.pk))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(roll_and_send.call_args.args[1], "2d6")

    def test_the_brewing_knowledge_defaults_to_alchemy_then_chemistry(self):
        from apps.rules.models import Knowledge

        self.assertIsNone(self.recipe.brewing_knowledge)
        chemistry = Knowledge.objects.create(name_de="Chemie", name_en="Chemistry")
        self.assertEqual(self.recipe.brewing_knowledge, chemistry)
        alchemy = Knowledge.objects.create(name_de="Alchemie", name_en="Alchemy")
        self.assertEqual(self.recipe.brewing_knowledge, alchemy)
        herbalism = Knowledge.objects.create(name_de="Kräuter", name_en="Herbalism")
        self.recipe.knowledge = herbalism
        self.assertEqual(self.recipe.brewing_knowledge, herbalism)

    def test_brew_fails_when_ingredients_are_missing(self):
        CharacterItem.objects.create(
            character=self.character,
            item=self.herb,
            quantity=2,
        )

        response = self.client.post(
            reverse(
                "characters:recipe_action",
                kwargs={"pk": self.character_recipe.id, "mode": "brew"},
            )
        )

        self.assertEqual(response.status_code, 400)
        self.character_recipe.refresh_from_db()
        self.assertEqual(self.character_recipe.prepared_amount, 0)
        self.assertEqual(
            self.character.characteritem_set.get(item=self.herb).quantity,
            2,
        )

    def test_recipe_ingredient_actions_track_character_resources(self):
        add_url = reverse(
            "characters:recipe_ingredient_action",
            kwargs={
                "pk": self.character_recipe.id,
                "mode": "add_ingredient",
                "ingredient_pk": self.ingredient.id,
            },
        )
        remove_url = reverse(
            "characters:recipe_ingredient_action",
            kwargs={
                "pk": self.character_recipe.id,
                "mode": "remove_ingredient",
                "ingredient_pk": self.ingredient.id,
            },
        )

        self.client.post(add_url)
        self.client.post(add_url)
        self.client.post(remove_url)

        self.assertEqual(
            self.character.characteritem_set.get(item=self.herb).quantity,
            1,
        )

    def test_recipe_ingredient_bulk_actions_fill_and_empty_requirement(self):
        CharacterItem.objects.create(
            character=self.character,
            item=self.herb,
            quantity=1,
        )
        fill_url = reverse(
            "characters:recipe_ingredient_action",
            kwargs={
                "pk": self.character_recipe.id,
                "mode": "fill_ingredient",
                "ingredient_pk": self.ingredient.id,
            },
        )
        empty_url = reverse(
            "characters:recipe_ingredient_action",
            kwargs={
                "pk": self.character_recipe.id,
                "mode": "empty_ingredient",
                "ingredient_pk": self.ingredient.id,
            },
        )

        self.client.post(fill_url)

        self.assertEqual(
            self.character.characteritem_set.get(item=self.herb).quantity,
            3,
        )

        self.client.post(fill_url)
        self.client.post(empty_url)

        self.assertFalse(
            self.character.characteritem_set.filter(item=self.herb).exists()
        )

    def test_character_recipe_related_manager_exposes_summary_methods(self):
        self.character_recipe.prepared_amount = 2
        self.character_recipe.save()
        CharacterItem.objects.create(
            character=self.character,
            item=self.herb,
            quantity=3,
        )

        self.assertEqual(
            self.character.characterrecipe_set.with_recipe_details().count(), 1
        )
        self.assertEqual(self.character.characterrecipe_set.prepared_recipe_amount(), 2)
        self.assertEqual(self.character.characterrecipe_set.brewable_recipe_count(), 1)

    def test_use_prepared_recipe_spends_one_prepared_amount(self):
        self.character_recipe.prepared_amount = 2
        self.character_recipe.save()

        response = self.client.post(
            reverse(
                "characters:recipe_action",
                kwargs={"pk": self.character_recipe.id, "mode": "use"},
            )
        )

        self.assertEqual(response.status_code, 200)
        self.character_recipe.refresh_from_db()
        self.assertEqual(self.character_recipe.prepared_amount, 1)


class StartPageTestCase(TestCase):
    def setUp(self):
        self.admin = User.objects.create_superuser("admin", "admin@example.com", "test")
        self.user = User.objects.create_user("user")
        self.currency_map = CurrencyMap.objects.create(name="Coins")
        self.pronoun = Pronoun.objects.create(
            nominative_de="they",
            dative_de="them",
            possessive_de="their",
            copula_verb_de="are",
        )
        self.lineage = Lineage.objects.create(name_de="Human")
        self.character = Character.objects.create(
            name="Jasmin Keller",
            slug="jasmin-keller",
            pronoun=self.pronoun,
            lineage=self.lineage,
            currency_map=self.currency_map,
            created_by=self.admin,
            image=SimpleUploadedFile(
                "jasmin.gif",
                b"GIF89a\x01\x00\x01\x00\x80\x00\x00\x00\x00\x00\xff\xff\xff!"
                b"\xf9\x04\x01\x00\x00\x00\x00,\x00\x00\x00\x00\x01\x00\x01\x00"
                b"\x00\x02\x02D\x01\x00;",
                content_type="image/gif",
            ),
        )
        self.character.extensions.add(
            Extension.objects.create(
                name_de="Epoch", identifier="start-page-epoch", type="e"
            )
        )
        self.world = World.objects.create(
            is_core=True, name_de="Tirakan", brand_name_de="Tirakan"
        )
        self.url = reverse(
            "characters:add_to_start_page", kwargs={"slug": self.character.slug}
        )
        self.remove_url = reverse(
            "characters:remove_from_start_page", kwargs={"slug": self.character.slug}
        )

    def create_lead_image(self):
        return WorldLeadImage.objects.create(
            world=self.world,
            character=self.character,
            image=SimpleUploadedFile("lead.gif", b"GIF89a", content_type="image/gif"),
        )


class CharacterStartPageImageTests(StartPageTestCase):
    def test_only_superusers_can_open_start_page_action(self):
        self.client.force_login(self.user)

        for url in (self.url, self.remove_url):
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 403)

    def test_action_creates_a_lead_image_for_the_selected_world(self):
        self.client.force_login(self.admin)

        with patch("apps.characters.views.sheet.CharacterLeadImageService") as service:
            response = self.client.post(self.url, {"world": self.world.pk})

        self.assertRedirects(
            response,
            self.character.get_absolute_url(),
            fetch_redirect_response=False,
        )
        service.assert_called_once_with(character=self.character, world=self.world)
        service.return_value.create.assert_called_once_with()

    def test_detail_page_offers_adding_while_the_character_is_not_on_a_start_page(self):
        self.client.force_login(self.admin)

        response = self.client.get(self.character.get_absolute_url())

        self.assertContains(response, self.url)
        self.assertNotContains(response, self.remove_url)

    def test_detail_page_offers_removal_while_the_character_is_on_a_start_page(self):
        self.create_lead_image()
        self.client.force_login(self.admin)

        response = self.client.get(self.character.get_absolute_url())

        self.assertContains(response, self.remove_url)
        self.assertNotContains(response, self.url)

    def test_removal_confirmation_lists_the_affected_worlds(self):
        self.create_lead_image()
        self.client.force_login(self.admin)

        response = self.client.get(self.remove_url)

        self.assertContains(response, str(self.world))

    def test_removal_deletes_the_lead_images_of_the_character(self):
        self.create_lead_image()
        other_lead_image = WorldLeadImage.objects.create(
            world=self.world,
            image=SimpleUploadedFile("other.gif", b"GIF89a", content_type="image/gif"),
        )
        self.client.force_login(self.admin)

        response = self.client.post(self.remove_url)

        self.assertRedirects(
            response,
            self.character.get_absolute_url(),
            fetch_redirect_response=False,
        )
        self.assertFalse(
            WorldLeadImage.objects.filter(character=self.character).exists()
        )
        self.assertTrue(WorldLeadImage.objects.filter(pk=other_lead_image.pk).exists())

    def test_inactive_default_world_is_available_for_the_start_page(self):
        default_world = World.objects.create(
            name_de="PhaseSix",
            brand_name_de="PhaseSix",
            is_active=False,
            is_default=True,
        )

        form = AddCharacterToStartPageForm()

        self.assertIn(default_world, form.fields["world"].queryset)

    def test_every_active_world_is_offered_core_ones_first(self):
        community_world = World.objects.create(
            name_de="Sternlos", brand_name_de="Sternlos"
        )
        inactive_world = World.objects.create(
            name_de="Retired", brand_name_de="Retired", is_active=False
        )

        worlds = list(AddCharacterToStartPageForm().fields["world"].queryset)

        self.assertEqual(worlds[0], self.world)
        self.assertIn(community_world, worlds)
        self.assertNotIn(inactive_world, worlds)

    def test_the_world_of_the_character_is_preselected_else_the_brand(self):
        world_extension = Extension.objects.create(
            name_de="Sternlos", identifier="start-page-sternlos", type="w"
        )
        sternlos = World.objects.create(
            name_de="Sternlos", brand_name_de="Sternlos", extension=world_extension
        )

        form = AddCharacterToStartPageForm(
            character=self.character, brand_world=self.world
        )
        self.assertEqual(form.fields["world"].initial, self.world)

        self.character.extensions.add(world_extension)
        self.character = Character.objects.get(pk=self.character.pk)
        form = AddCharacterToStartPageForm(
            character=self.character, brand_world=self.world
        )
        self.assertEqual(form.fields["world"].initial, sternlos)

    def test_only_superusers_can_add_a_character(self):
        self.client.force_login(self.user)

        with patch("apps.characters.views.sheet.CharacterLeadImageService") as service:
            response = self.client.post(self.url, {"world": self.world.pk})

        self.assertEqual(response.status_code, 403)
        service.assert_not_called()


def transparent_png():
    buffer = BytesIO()
    image = Image.new("RGBA", (4, 4), (0, 0, 0, 0))
    image.putpixel((1, 1), (200, 30, 30, 255))
    image.save(buffer, "PNG")
    return buffer.getvalue()


def opaque_png():
    buffer = BytesIO()
    Image.new("RGB", (4, 4), (40, 90, 160)).save(buffer, "PNG")
    return buffer.getvalue()


def images_response(png):
    return SimpleNamespace(data=[SimpleNamespace(b64_json=b64encode(png).decode())])


def openai_status_error(message, status=400):
    request = httpx2.Request("POST", "https://api.openai.com/v1/images/edits")
    return openai.BadRequestError(
        f"Error code: {status} - {message}",
        response=httpx2.Response(status, request=request),
        body={"message": message, "type": "invalid_request_error"},
    )


@override_settings(
    OPENAI_API_KEY="test-key", OPENAI_LEAD_IMAGE_MODEL="gpt-image-2.5-flare"
)
class CharacterLeadImageServiceTests(StartPageTestCase):
    """The add action with OpenAI mocked at its client: what is sent, what
    is saved and what the modal says when OpenAI fails."""

    def setUp(self):
        super().setUp()
        self.client.force_login(self.admin)
        self.sternlos = World.objects.create(
            name_de="Sternlos", brand_name_de="Sternlos"
        )
        patcher = patch("phasesix.ai.OpenAI")
        self.openai = patcher.start()
        self.addCleanup(patcher.stop)
        self.edit = self.openai.return_value.images.edit

    def post(self, character=None, world=None):
        url = reverse(
            "characters:add_to_start_page",
            kwargs={"slug": (character or self.character).slug},
        )
        return self.client.post(
            url,
            {"world": (world or self.sternlos).pk},
            headers={"accept-language": "en"},
        )

    def assert_error_in_modal(self, response, text):
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "characters/modals/add_to_start_page.html")
        self.assertIn(text, " ".join(response.context["form"].non_field_errors()))
        self.assertContains(response, "data-fetch-form")
        self.assertFalse(WorldLeadImage.objects.exists())

    def test_saves_the_transparent_image_for_the_chosen_world(self):
        png = transparent_png()
        self.edit.return_value = images_response(png)

        response = self.post()

        self.assertRedirects(
            response, self.character.get_absolute_url(), fetch_redirect_response=False
        )
        lead_image = WorldLeadImage.objects.get()
        self.assertEqual(lead_image.world, self.sternlos)
        self.assertEqual(lead_image.character, self.character)
        self.assertEqual(lead_image.image.read(), png)
        kwargs = self.edit.call_args.kwargs
        self.assertEqual(kwargs["model"], "gpt-image-2.5-flare")
        self.assertEqual(kwargs["background"], "transparent")
        self.assertEqual(kwargs["output_format"], "png")
        self.assertEqual(
            self.openai.call_args.kwargs,
            {"api_key": "test-key", "timeout": 90, "max_retries": 0},
        )

    def test_a_portrait_in_a_format_openai_does_not_take_is_sent_as_png(self):
        self.edit.return_value = images_response(transparent_png())

        CharacterLeadImageService(self.character, self.world).create()

        name, data, content_type = self.edit.call_args.kwargs["image"]
        stem = os.path.splitext(os.path.basename(self.character.image.name))[0]
        self.assertEqual((name, content_type), (f"{stem}.png", "image/png"))
        self.assertEqual(Image.open(BytesIO(data)).format, "PNG")

    def test_a_png_portrait_is_sent_as_it_is(self):
        self.character.image = ContentFile(opaque_png(), "portrait.png")
        self.character.save()
        self.edit.return_value = images_response(transparent_png())

        CharacterLeadImageService(self.character, self.world).create()

        name, data, content_type = self.edit.call_args.kwargs["image"]
        self.assertEqual(content_type, "image/png")
        self.assertEqual(name, os.path.basename(self.character.image.name))
        with self.character.image.open("rb") as image:
            self.assertEqual(data, image.read())

    def test_a_plot_npc_can_be_added(self):
        from apps.plots.models import Plot

        world_extension = Extension.objects.create(
            name_de="Sternlos", identifier="lead-sternlos", type="w"
        )
        plot = Plot.objects.create(
            name="Sternlos plot",
            player_abstract="",
            gm_description="",
            world_extension=world_extension,
            epoch_extension=self.character.extensions.get(),
            created_by=self.user,
        )
        npc = make_character(
            None,
            name="Screech",
            plot=plot,
            image=ContentFile(opaque_png(), "screech.png"),
        )
        self.edit.return_value = images_response(transparent_png())

        response = self.post(character=npc)

        self.assertEqual(response.status_code, 302)
        self.assertTrue(
            WorldLeadImage.objects.filter(character=npc, world=self.sternlos).exists()
        )

    def test_a_character_without_image_gets_a_form_error(self):
        self.character.image = None
        self.character.save()

        response = self.post()

        self.assert_error_in_modal(response, "This character does not have an image.")
        self.edit.assert_not_called()

    def test_an_unreadable_portrait_gets_a_form_error(self):
        self.character.image.storage.delete(self.character.image.name)

        with self.assertLogs("apps.characters.openai", "ERROR"):
            response = self.post()

        self.assert_error_in_modal(response, "The character image could not be read.")
        self.edit.assert_not_called()

    def test_an_openai_refusal_is_shown_in_the_modal_and_logged(self):
        self.edit.side_effect = openai_status_error(
            "Transparent background is not supported for this model."
        )

        with self.assertLogs("apps.characters.openai", "ERROR") as logs:
            response = self.post()

        self.assert_error_in_modal(
            response, "Transparent background is not supported for this model."
        )
        self.assertIn("gpt-image-2.5-flare", logs.output[0])

    def test_an_unreachable_openai_is_shown_in_the_modal(self):
        request = httpx2.Request("POST", "https://api.openai.com/v1/images/edits")
        self.edit.side_effect = openai.APIConnectionError(request=request)

        with self.assertLogs("apps.characters.openai", "ERROR"):
            response = self.post()

        self.assert_error_in_modal(response, "OpenAI could not be reached.")

    def test_an_opaque_answer_is_refused_not_saved(self):
        self.edit.return_value = images_response(opaque_png())

        with self.assertLogs("apps.characters.openai", "ERROR"):
            response = self.post()

        self.assert_error_in_modal(response, "no image with a transparent background")

    @override_settings(OPENAI_API_KEY="")
    def test_a_missing_api_key_is_shown_in_the_modal(self):
        response = self.post()

        self.assert_error_in_modal(response, "The OpenAI API key is not configured.")


def make_character(user, name="Test Character", **kwargs):
    pronoun = Pronoun.objects.create(
        nominative_de="they",
        dative_de="them",
        possessive_de="their",
        copula_verb_de="are",
    )
    lineage = Lineage.objects.create(
        name_de="Human", base_max_health=6, base_max_arcana=4, base_max_stress=10
    )
    currency_map = CurrencyMap.objects.create(name="Coins")
    return Character.objects.create(
        name=name,
        slug=slugify(f"{name}-{uuid4().hex[:8]}"),
        pronoun=pronoun,
        lineage=lineage,
        currency_map=currency_map,
        created_by=user,
        **kwargs,
    )


def add_weapon(character):
    """A weapon of the character, as its sheet's row."""
    weapon = Weapon.objects.create(
        name_de="Messer",
        type=WeaponType.objects.create(name_de="Klingen"),
        weight=1,
        price=1,
    )
    return character.characterweapon_set.create(weapon=weapon)


def edit_endpoint_responses(client, user, character, weapon):
    """``(name, response)`` of the requests for a character's editors that
    answer with something about it: two modals and the image form. ``user`` is
    None for an anonymous visitor."""
    client.logout()
    if user is not None:
        client.force_login(user)

    def url(name):
        return reverse(f"characters:{name}", kwargs={"pk": character.pk})

    return [
        ("rest", client.get(url("xhr_rest"))),
        (
            "weapon modification",
            client.get(
                url("xhr_add_weapon_modification"), {"character_weapon_id": weapon.pk}
            ),
        ),
        ("image", client.post(url("change_image"))),
    ]


def make_modified_character(user):
    """A character whose values come from every kind of source.

    Its lineage has a lineage template and a base stress; two more templates,
    an equipped and an unequipped riot gear, a quirk, an active body
    modification with two rows and an inactive one all carry aspect,
    attribute, skill and knowledge modifiers. Returns a namespace with the
    character and the objects it was built from.
    """
    from apps.armory.models import RiotGearModifier
    from apps.body_modifications.models import (
        BodyModification,
        BodyModificationModifier,
        BodyModificationType,
        SocketLocation,
    )
    from apps.horror.models import Quirk, QuirkCategory, QuirkModifier
    from apps.rules.models import (
        CHARACTER_ASPECT_CHOICES,
        Knowledge,
        Skill,
        TemplateModifier,
    )

    attributes = {
        identifier: Attribute.objects.create(
            name_de=identifier.title(),
            name_en=identifier.title(),
            identifier=identifier,
            kind="phy",
        )
        for identifier in (
            "deftness",
            "quickness",
            "strength",
            "education",
            "logic",
            "charm",
            "attractiveness",
        )
    }
    skill = Skill.objects.create(
        name_de="Klettern",
        name_en="Climbing",
        kind="p",
        reference_attribute_1=attributes["strength"],
    )
    knowledge = Knowledge.objects.create(
        name_de="Seilkunde", name_en="Ropes", skill=skill
    )
    category = TemplateCategory.objects.create(name_de="Kategorie", sort_order=1)
    lineage_template = Template.objects.create(
        name_de="Zwergenblut", name_en="Dwarven blood", category=category
    )
    character = make_character(user, health=6)
    lineage = character.lineage
    lineage.name_en = "Human"
    lineage_template.variant_of = lineage
    lineage_template.save()
    lineage.base_evasion = 1
    lineage.base_protection = 2
    lineage.base_actions = 2
    lineage.base_languages = 1
    lineage.base_contacts = 1
    lineage.base_bio_strain = 1
    lineage.base_energy = 3
    lineage.base_sockets_torso = 4
    lineage.base_base_stress = 3
    lineage.save()
    character.base_stress = 2
    character.save()
    for attribute in attributes.values():
        character.characterattribute_set.create(
            attribute=attribute,
            modifier=1 if attribute.identifier == "strength" else 0,
        )
    character_skill = character.characterskill_set.create(skill=skill)

    def give(model, owner_field, owner, step):
        """Every aspect, three attributes, the skill and the knowledge."""
        for number, (aspect, _label) in enumerate(CHARACTER_ASPECT_CHOICES):
            model.objects.create(
                **{owner_field: owner},
                aspect=aspect,
                aspect_modifier=step + number % 3,
            )
        for identifier in ("deftness", "strength", "education"):
            model.objects.create(
                **{owner_field: owner},
                attribute=attributes[identifier],
                attribute_modifier=step,
            )
        model.objects.create(**{owner_field: owner}, skill=skill, skill_modifier=step)
        model.objects.create(
            **{owner_field: owner}, knowledge=knowledge, knowledge_modifier=step
        )

    templates = [lineage_template]
    for name in ("Bergsteiger", "Seemann"):
        templates.append(Template.objects.create(name_de=name, category=category))
    for template, step in zip(templates, (1, 2, -1), strict=True):
        give(TemplateModifier, "template", template, step)
        character.charactertemplate_set.create(template=template)

    armor_type = RiotGearType.objects.create(name_de="Rüstung")
    riot_gear = {}
    for name, step, equipped in (("Helm", 1, True), ("Mantel", 2, False)):
        gear = RiotGear.objects.create(
            name_de=name, type=armor_type, weight=1, price=1, encumbrance=step
        )
        give(RiotGearModifier, "riot_gear", gear, step)
        riot_gear[name] = character.characterriotgear_set.create(
            riot_gear=gear, is_equipped=equipped
        )

    quirk = Quirk.objects.create(
        name_de="Höhenangst", category=QuirkCategory.objects.create(name_de="Geist")
    )
    give(QuirkModifier, "quirk", quirk, -1)
    character.characterquirk_set.create(quirk=quirk)

    torso = SocketLocation.objects.create(name_de="Torso", identifier="torso")
    implant_type = BodyModificationType.objects.create(name_de="Implantat")
    body_modifications = {}
    for name, step, active, energy in (
        ("Herzpumpe", 1, True, -4),
        ("Lichtauge", 3, False, 2),
        ("Muskelfaser", 0, True, 2),
    ):
        body_modification = BodyModification.objects.create(
            name_de=name,
            type=implant_type,
            price=1,
            bio_strain=step + 1,
            energy_consumption_ma=energy,
            # A passive modification is always on; the eye is switched off.
            activation="p" if active else "a",
        )
        if step:
            give(BodyModificationModifier, "body_modification", body_modification, step)
        body_modifications[name] = character.characterbodymodification_set.create(
            body_modification=body_modification,
            socket_location=torso,
            is_active=active,
        )
    # A second active row of the pump counts its modifiers a second time.
    pump = body_modifications["Herzpumpe"]
    body_modifications["Herzpumpe 2"] = character.characterbodymodification_set.create(
        body_modification=pump.body_modification, socket_location=torso
    )

    return SimpleNamespace(
        character=character,
        attributes=attributes,
        skill=skill,
        character_skill=character_skill,
        knowledge=knowledge,
        templates=templates,
        riot_gear=riot_gear,
        quirk=quirk,
        body_modifications=body_modifications,
    )


class CharacterSheetEndpointTests(TestCase):
    """Characterize the character sheet endpoints before refactoring them.

    These tests pin down the current responses (including the silent
    {"status": "ok"} for users without edit rights) and database effects.
    """

    def setUp(self):
        self.owner = User.objects.create_user("owner")
        self.stranger = User.objects.create_user("stranger")
        self.character = make_character(
            self.owner, health=3, boost=0, arcana=2, stress=0, base_stress=0
        )

    def post(self, name, user=None, **kwargs):
        if user is not None:
            self.client.force_login(user)
        return self.client.post(reverse(f"characters:{name}", kwargs=kwargs))

    def assertCharacter(self, **expected):
        self.character.refresh_from_db()
        for field, value in expected.items():
            self.assertEqual(getattr(self.character, field), value, field)

    def test_health_heal_wound_and_boost_for_owner(self):
        pk = self.character.pk
        # Without edit rights the answer is the same, without changes.
        for user in (None, self.stranger):
            with self.subTest(user=user):
                response = self.post("modify_health", user, pk=pk, mode="heal")
                self.assertJSONEqual(response.content, {"status": "ok"})
                self.assertCharacter(health=3)

        response = self.post("modify_health", self.owner, pk=pk, mode="heal")
        self.assertJSONEqual(response.content, {"status": "ok"})
        self.assertCharacter(health=4)

        self.post("modify_health", pk=pk, mode="boost")
        self.assertCharacter(health=4, boost=1)

        self.post("modify_health", pk=pk, mode="wound")
        self.assertCharacter(health=4, boost=0)

        self.post("modify_health", pk=pk, mode="wound")
        self.assertCharacter(health=3, boost=0)

        # Healing stops at the maximum health, wounds at zero.
        Character.objects.filter(pk=pk).update(health=6)
        self.post("modify_health", pk=pk, mode="heal")
        self.assertCharacter(health=6)
        Character.objects.filter(pk=pk).update(health=0)
        self.post("modify_health", pk=pk, mode="wound")
        self.assertCharacter(health=0)

    def test_arcana_use_and_restore(self):
        pk = self.character.pk
        self.post("modify_arcana", self.owner, pk=pk, mode="use")
        self.assertCharacter(arcana=1)

        for _ in range(5):
            self.post("modify_arcana", pk=pk, mode="restore")
        self.assertCharacter(arcana=4)

        self.post("modify_arcana", self.stranger, pk=pk, mode="use")
        self.assertCharacter(arcana=4)

    def test_dice_modes_adjust_used_counters(self):
        pk = self.character.pk
        response = self.post("modify_dice", self.stranger, pk=pk, mode="remove_bonus")
        self.assertJSONEqual(response.content, {"status": "ok"})
        self.assertCharacter(bonus_dice_used=0)

        for mode in ("remove_bonus", "remove_destiny", "remove_reroll"):
            self.post("modify_dice", self.owner, pk=pk, mode=mode)
        self.assertCharacter(bonus_dice_used=1, destiny_dice_used=1, rerolls_used=1)

        for mode in ("add_bonus", "add_destiny", "add_reroll"):
            self.post("modify_dice", pk=pk, mode=mode)
        self.assertCharacter(bonus_dice_used=0, destiny_dice_used=0, rerolls_used=0)

        # An unknown mode changes nothing.
        self.post("modify_dice", pk=pk, mode="add_nothing")
        self.assertCharacter(bonus_dice_used=0, destiny_dice_used=0, rerolls_used=0)

    def test_stress_and_base_stress(self):
        pk = self.character.pk
        self.post("modify_stress", self.owner, pk=pk, kind="stress", mode="gain")
        self.assertCharacter(stress=1)

        self.post("modify_stress", pk=pk, kind="base_stress", mode="gain")
        self.post("modify_stress", pk=pk, kind="base_stress", mode="gain")
        self.assertCharacter(base_stress=2, stress=2)

        self.post("modify_stress", pk=pk, kind="stress", mode="remove")
        self.assertCharacter(stress=2)

        # An unknown kind is ignored.
        response = self.post("modify_stress", pk=pk, kind="nope", mode="gain")
        self.assertJSONEqual(response.content, {"status": "ok"})
        self.assertCharacter(base_stress=2, stress=2)

    def test_grace_and_attitude(self):
        pk = self.character.pk
        self.post("modify_grace", self.owner, pk=pk, mode="restore")
        self.post("modify_attitude", pk=pk, mode="use")
        self.assertCharacter(grace=1, attitude=45)
        # 0 to 100 (RB5).
        for start, mode, expected in ((2, "use", 0), (98, "restore", 100)):
            Character.objects.filter(pk=pk).update(attitude=start)
            self.post("modify_attitude", pk=pk, mode=mode)
            self.assertCharacter(attitude=expected)

        self.post("modify_grace", self.stranger, pk=pk, mode="restore")
        self.assertCharacter(grace=1)

    def test_foe_health_uses_boost_first(self):
        from apps.rules.models import Foe, FoeType

        foe = Foe.objects.create(
            name_de="Wolf", slug="wolf", type=FoeType.objects.create(name_de="Beast")
        )
        character_foe = self.character.characterfoe_set.create(
            foe=foe, health=2, max_health=3, boost=1
        )
        url_name = "foe_modify_health"
        self.post(url_name, self.owner, pk=character_foe.pk, mode="wound")
        self.post(url_name, pk=character_foe.pk, mode="heal")
        self.post(url_name, self.stranger, pk=character_foe.pk, mode="wound")

        character_foe.refresh_from_db()
        self.assertEqual((character_foe.health, character_foe.boost), (3, 0))

    def test_a_companion_spends_and_restores_its_protection(self):
        from apps.armory.models import ProtectionType
        from apps.rules.models import Foe, FoeType

        foe = Foe.objects.create(
            name_de="Drache",
            slug="drache",
            type=FoeType.objects.create(name_de="Echse"),
        )
        normal = ProtectionType.objects.create(name_de="Normal")
        fire = ProtectionType.objects.create(name_de="Feuer")
        none = ProtectionType.objects.create(name_de="Gift")
        foe.foeprotection_set.create(protection_type=normal, value=2)
        foe.foeprotection_set.create(protection_type=fire, value=1)
        companion = self.character.characterfoe_set.create(
            foe=foe, health=5, max_health=5
        )

        def post(name, user=None, **kwargs):
            if user is not None:
                self.client.force_login(user)
            return self.client.post(
                reverse(f"characters:{name}", kwargs={"pk": companion.pk, **kwargs})
            )

        def spent():
            companion.refresh_from_db()
            return companion.protection_used

        # Spending stops at the foe's value, restoring at nothing spent.
        for _click in range(3):
            response = post(
                "foe_spend_protection", self.owner, protection_type_pk=normal.pk
            )
        self.assertEqual(
            response.json()["protection"],
            [
                {"protection_type": normal.pk, "value": 2, "used": 2, "available": 0},
                {"protection_type": fire.pk, "value": 1, "used": 0, "available": 1},
            ],
        )
        post("foe_spend_protection", protection_type_pk=fire.pk)
        post("foe_restore_protection", protection_type_pk=normal.pk)
        self.assertEqual(spent(), {str(normal.pk): 1, str(fire.pk): 1})
        post("foe_restore_protection", protection_type_pk=fire.pk)
        post("foe_restore_protection", protection_type_pk=fire.pk)
        self.assertEqual(spent(), {str(normal.pk): 1})

        # A kind the foe lacks is refused, and so is anyone else.
        response = post("foe_spend_protection", protection_type_pk=none.pk)
        self.assertEqual(response.status_code, 400)
        self.assertIn("error", response.json())
        response = post(
            "foe_spend_protection", self.stranger, protection_type_pk=normal.pk
        )
        self.assertEqual(response.status_code, 403)
        self.assertEqual(post("foe_restore_all_protection").status_code, 403)
        self.assertEqual(spent(), {str(normal.pk): 1})

        # A health click on a row loaded before a spend keeps the spend; the
        # spend locks the row.
        stale = type(companion).objects.get(pk=companion.pk)
        with CaptureQueriesContext(connection) as queries:
            post("foe_spend_protection", self.owner, protection_type_pk=fire.pk)
        self.assertTrue(
            any(
                "FOR UPDATE" in query["sql"]
                and "characters_characterfoe" in query["sql"]
                for query in queries
            )
        )
        stale.modify_health("wound")
        self.assertEqual(spent(), {str(normal.pk): 1, str(fire.pk): 1})
        self.assertEqual(companion.health, 4)

        # So does the edit form of a row loaded before a spend.
        from apps.characters.forms import CharacterFoeForm

        stale = type(companion).objects.get(pk=companion.pk)
        post("foe_restore_protection", protection_type_pk=fire.pk)
        form = CharacterFoeForm(
            {"name": "Glut", "max_health": 6, "is_familiar": "on"}, instance=stale
        )
        self.assertTrue(form.is_valid(), form.errors)
        form.save()
        self.assertEqual(spent(), {str(normal.pk): 1})
        self.assertEqual(
            (companion.name, companion.max_health, companion.is_familiar),
            ("Glut", 6, True),
        )

        response = post("foe_restore_all_protection")
        self.assertEqual([row["used"] for row in response.json()["protection"]], [0, 0])
        self.assertEqual(spent(), {})

    def test_quirks_healed_never_exceed_quirks_gained(self):
        pk = self.character.pk
        self.post("modify_stress", self.owner, pk=pk, kind="quirks_healed", mode="gain")
        self.assertCharacter(quirks_healed=0)

        self.post("modify_stress", pk=pk, kind="quirks_gained", mode="gain")
        self.post("modify_stress", pk=pk, kind="quirks_healed", mode="gain")
        self.assertCharacter(quirks_gained=1, quirks_healed=1)

        self.post("modify_stress", pk=pk, kind="quirks_gained", mode="remove")
        self.assertCharacter(quirks_gained=0, quirks_healed=0)

    def test_unknown_character_object_type_is_not_found(self):
        self.client.force_login(self.owner)

        response = self.client.get(
            reverse(
                "characters:xhr_character_objects",
                kwargs={"pk": self.character.pk, "object_type": "nonsense"},
            )
        )

        self.assertEqual(response.status_code, 404)

    @patch.object(
        Character, "rest_wound_dice", new_callable=PropertyMock, return_value=0
    )
    @patch("apps.characters.views.counters.roll_and_send", return_value=[])
    def test_rest_with_horror_resets_used_dice(self, roll_and_send, rest_wound_dice):
        horror = Extension.objects.create(name_de="Horror", identifier="horror")
        self.character.extensions.add(horror)
        self.character.bonus_dice_used = 2
        self.character.boost = 1
        self.character.save()

        response = self.post("xhr_rest", self.stranger, pk=self.character.pk)
        self.assertEqual(response.status_code, 403)
        roll_and_send.assert_not_called()

        response = self.post("xhr_rest", self.owner, pk=self.character.pk)

        self.assertRedirects(
            response, self.character.get_absolute_url(), fetch_redirect_response=False
        )
        self.assertCharacter(bonus_dice_used=0, boost=0)


class CharacterItemEndpointTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user("owner")
        self.stranger = User.objects.create_user("stranger")
        self.character = make_character(self.owner)
        item_type = ItemType.objects.create(name_de="Gear")
        self.item = Item.objects.create(
            name_de="Rope", type=item_type, weight=1, price=1
        )
        self.character_item = CharacterItem.objects.create(
            character=self.character, item=self.item, quantity=2
        )
        riot_gear_type = RiotGearType.objects.create(name_de="Vest")
        riot_gear = RiotGear.objects.create(
            name_de="Kevlar", type=riot_gear_type, weight=1, price=1
        )
        self.riot_gear = CharacterRiotGear.objects.create(
            character=self.character, riot_gear=riot_gear
        )

    def modify_item(self, mode, character=None, item=None):
        return self.client.post(
            reverse(
                "characters:xhr_modify_item",
                kwargs={
                    "pk": (character or self.character).pk,
                    "item_pk": (item or self.character_item).pk,
                    "mode": mode,
                },
            )
        )

    def test_item_quantity_increase_and_decrease(self):
        self.client.force_login(self.owner)

        response = self.modify_item("increase_quantity")
        self.assertRedirects(
            response, self.character.get_absolute_url(), fetch_redirect_response=False
        )
        self.character_item.refresh_from_db()
        self.assertEqual(self.character_item.quantity, 3)

        self.modify_item("decrease_quantity")
        self.character_item.refresh_from_db()
        self.assertEqual(self.character_item.quantity, 2)

    def test_item_charges(self):
        self.client.force_login(self.owner)

        self.modify_item("remove_charge")
        self.modify_item("remove_charge")
        self.modify_item("add_charge")

        self.character_item.refresh_from_db()
        self.assertEqual(self.character_item.charges_used, 1)

    def test_item_is_deleted_when_quantity_reaches_zero(self):
        self.client.force_login(self.owner)
        self.character_item.quantity = 1
        self.character_item.save()

        self.modify_item("decrease_quantity")

        self.assertFalse(
            CharacterItem.objects.filter(pk=self.character_item.pk).exists()
        )

    def test_item_remove_deletes_it(self):
        self.client.force_login(self.owner)

        self.modify_item("remove")

        self.assertFalse(
            CharacterItem.objects.filter(pk=self.character_item.pk).exists()
        )

    def test_item_modification_by_stranger_is_forbidden(self):
        self.client.force_login(self.stranger)

        response = self.modify_item("remove")

        self.assertEqual(response.status_code, 403)
        # Through their own character, the item of another one is not found.
        stranger_character = make_character(self.stranger, name="Other")
        response = self.modify_item("remove", character=stranger_character)
        self.assertEqual(response.status_code, 404)
        self.assertTrue(
            CharacterItem.objects.filter(pk=self.character_item.pk).exists()
        )

    def test_riot_gear_condition_and_equipped_toggle(self):
        url_kwargs = {"pk": self.character.pk, "riot_gear_pk": self.riot_gear.pk}
        condition_url = reverse(
            "characters:xhr_riot_gear_condition",
            kwargs={**url_kwargs, "mode": "damage"},
        )
        self.client.force_login(self.stranger)
        response = self.client.post(condition_url)
        self.assertJSONEqual(response.content, {"status": "forbidden"})
        self.client.force_login(self.owner)

        self.client.post(condition_url)
        was_equipped = self.riot_gear.is_equipped
        self.client.post(
            reverse("characters:xhr_toggle_riot_gear_equipped", kwargs=url_kwargs)
        )

        self.riot_gear.refresh_from_db()
        self.assertEqual(self.riot_gear.condition, 90)
        self.assertEqual(self.riot_gear.is_equipped, not was_equipped)


class GearConditionEndpointTests(TestCase):
    """The sheet's Damage and Repair buttons of weapons and armor (CQ2)."""

    def setUp(self):
        self.owner = User.objects.create_user("owner")
        self.character = make_character(self.owner)
        weapon = Weapon.objects.create(
            name_de="Messer",
            type=WeaponType.objects.create(name_de="Klingen"),
            weight=1,
            price=1,
        )
        self.weapon = self.character.characterweapon_set.create(weapon=weapon)
        riot_gear = RiotGear.objects.create(
            name_de="Weste",
            type=RiotGearType.objects.create(name_de="Westen"),
            weight=1,
            price=1,
        )
        self.armor = self.character.characterriotgear_set.create(riot_gear=riot_gear)
        self.client.force_login(self.owner)

    def change(self, row, mode):
        if isinstance(row, CharacterRiotGear):
            name, kwargs = "xhr_riot_gear_condition", {"riot_gear_pk": row.pk}
        else:
            name, kwargs = "xhr_weapon_condition", {"weapon_pk": row.pk}
        return self.client.post(
            reverse(
                f"characters:{name}",
                kwargs={"pk": self.character.pk, "mode": mode, **kwargs},
            )
        )

    def test_damage_and_repair_step_by_10_within_0_and_100(self):
        for row in (self.weapon, self.armor):
            with self.subTest(row=type(row).__name__):
                for mode, start, expected in (
                    ("damage", 100, 90),
                    ("repair", 90, 100),
                    ("repair", 100, 100),
                    ("repair", 95, 100),
                    ("damage", 0, 0),
                    ("damage", 5, 0),
                    # A value from before the limit comes back into range.
                    ("repair", -20, 0),
                ):
                    type(row).objects.filter(pk=row.pk).update(condition=start)
                    response = self.change(row, mode)
                    self.assertJSONEqual(response.content, {"status": "ok"})
                    row.refresh_from_db()
                    self.assertEqual(row.condition, expected, (mode, start))

    @patch(
        "apps.characters.models.CharacterWeapon.value_for_attack_mode",
        return_value=3,
    )
    def test_a_broken_piece_loses_its_rule_values_until_repaired(self, _value):
        """At 0 % (rulebook, "Zustand von Waffen und Rüstung") a weapon offers no
        attack, armour gives no protection but still encumbers, a shield gives no
        cover; the sheet marks them and its PDF notes them. 10 % changes nothing,
        and a repair from 0 brings it all back."""
        from apps.armory.models import ProtectionType, RiotGearProtection
        from apps.characters.sheet_pdf import _gear_values, broken_note

        RiotGear.objects.filter(pk=self.armor.riot_gear_id).update(encumbrance=2)
        RiotGearProtection.objects.create(
            riot_gear=self.armor.riot_gear,
            protection_type=ProtectionType.objects.create(
                name_de="Ballistik", letter_de="b"
            ),
            value=3,
        )
        mode = AttackMode.objects.create(name_de="Stich")
        self.weapon.weapon.attack_modes.add(mode)
        shield = self.character.characterriotgear_set.create(
            riot_gear=RiotGear.objects.create(
                name_de="Schild",
                type=RiotGearType.objects.create(name_de="Schilde", is_shield=True),
                weight=1,
                price=1,
                encumbrance=1,
                shield_cover=5,
            )
        )
        rows = (self.weapon, self.armor, shield)
        attack_url = reverse(
            "characters:attack",
            kwargs={"characterweapon_pk": self.weapon.pk, "attack_mode_pk": mode.pk},
        )
        sidebar_url = reverse(
            "characters:xhr_sidebar",
            kwargs={"pk": self.weapon.pk, "sidebar_template": "weapon"},
        )
        combat_url = reverse(
            "characters:xhr_detail_fragment",
            kwargs={"pk": self.character.pk, "fragment_template": "combat"},
        )

        def state():
            character = Character.objects.get(pk=self.character.pk)
            values = _gear_values(character)
            combat = self.client.get(combat_url)
            return {
                "protection": [
                    row["available_protection"]
                    for row in character.total_protection_available
                ],
                "encumbrance": character.total_encumbrance,
                "cover": character.characterriotgear_set.get(pk=shield.pk).shield_cover,
                "pdf armour": (values["riot-gear-1-2"], values["riot-gear-1-4"]),
                "pdf weapon": (bool(values["weapons-1-2"]), values["weapons-1-6"]),
                "attack offered": attack_url
                in self.client.get(sidebar_url).content.decode(),
                "marked": "characters/_broken_label.html"
                in {template.name for template in combat.templates},
            }

        whole = {
            "protection": [3],
            "encumbrance": 3,
            "cover": 5,
            "pdf armour": ("b3", ""),
            "pdf weapon": (True, ""),
            "attack offered": True,
            "marked": False,
        }
        for condition in (100, 10):
            with self.subTest(condition=condition):
                for row in rows:
                    type(row).objects.filter(pk=row.pk).update(condition=condition)
                self.assertEqual(state(), whole)
        for row in rows:
            type(row).objects.filter(pk=row.pk).update(condition=0)
        self.assertEqual(
            state(),
            {
                "protection": [],
                "encumbrance": 3,
                "cover": None,
                "pdf armour": ("", broken_note()),
                "pdf weapon": (False, broken_note()),
                "attack offered": False,
                "marked": True,
            },
        )
        for row in rows:
            self.change(row, "repair")
        self.assertEqual(state(), whole)

    def test_an_unknown_mode_is_refused(self):
        for row in (self.weapon, self.armor):
            with self.subTest(row=type(row).__name__):
                type(row).objects.filter(pk=row.pk).update(condition=50)
                self.assertEqual(self.change(row, "fix").status_code, 404)
                row.refresh_from_db()
                self.assertEqual(row.condition, 50)


class CharacterEditPermissionTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user("owner")
        self.stranger = User.objects.create_user("stranger")
        self.character = make_character(self.owner, description="original")

    def test_stranger_cannot_edit_character_description(self):
        self.client.force_login(self.stranger)

        response = self.client.post(
            reverse(
                "characters:xhr_edit_description", kwargs={"pk": self.character.pk}
            ),
            {"description": "changed"},
        )

        self.assertEqual(response.status_code, 403)
        self.character.refresh_from_db()
        self.assertEqual(self.character.description, "original")

    def test_owner_can_edit_character_description(self):
        self.client.force_login(self.owner)

        self.client.post(
            reverse(
                "characters:xhr_edit_description", kwargs={"pk": self.character.pk}
            ),
            {
                "description": "changed",
                "size": 180,
                "weight": 75,
                "date_of_birth": "Spring",
            },
        )

        self.character.refresh_from_db()
        self.assertEqual(self.character.description, "changed")
        self.assertEqual(
            (self.character.size, self.character.weight, self.character.date_of_birth),
            (180, 75, "Spring"),
        )

    def test_invalid_contact_is_not_saved(self):
        self.client.force_login(self.owner)

        self.client.post(
            reverse("characters:xhr_contact", kwargs={"pk": self.character.pk}),
            {"name": ""},
        )

        self.assertFalse(self.character.contact_set.exists())

    def test_contact_of_another_character_cannot_be_deleted(self):
        other = make_character(self.stranger, name="Other")
        contact = other.contact_set.create(name="Informant")
        own_character = make_character(self.owner, name="Own")
        self.client.force_login(self.owner)

        url = reverse("characters:xhr_contact", kwargs={"pk": own_character.pk})
        response = self.client.delete(f"{url}?contact_id={contact.pk}")

        self.assertEqual(response.status_code, 404)
        self.assertTrue(other.contact_set.filter(pk=contact.pk).exists())


class CharacterArchiveTests(TestCase):
    """The owner archives their player character: it leaves their lists and
    keeps working; nobody else may archive it."""

    @classmethod
    def setUpTestData(cls):
        from apps.knowledge.tests.utils import create_campaign, create_plot

        cls.owner = User.objects.create_user("archive-owner")
        cls.game_master = User.objects.create_user("archive-gm")
        cls.campaign = create_campaign(
            "Archive saga", gm=cls.game_master, players=[cls.owner]
        )
        cls.character = cls.campaign.character_set.get()
        cls.npc = make_character(
            cls.game_master,
            name="Archive NPC",
            plot=create_plot("Archive plot", cls.game_master, campaign=cls.campaign),
        )

    def archive(self, character, archive, user, **kwargs):
        self.client.force_login(user)
        return self.client.post(
            reverse("characters:xhr_archive", kwargs={"pk": character.pk}),
            {"archive": archive, "view": "sheet"},
            **kwargs,
        )

    def test_the_owner_archives_and_unarchives_their_character(self):
        character = make_character(self.owner, name="Loner")
        # The sheet shows the epoch.
        character.extensions.add(self.campaign.epoch_extension)
        response = self.archive(character, "1", self.owner, HTTP_HX_REQUEST="true")
        # The sheet's action flips in place, and a toast tells.
        self.assertTemplateUsed(response, "characters/_archive_action.html")
        self.assertIsNotNone(response.context["character"].archived_at)
        self.assertEqual(
            json.loads(response.headers["HX-Trigger"])["archive-done"]["title"],
            "Loner",
        )
        character.refresh_from_db()
        self.assertIsNotNone(character.archived_at)
        owned = Character.objects.filter(created_by=self.owner)
        self.assertEqual(list(owned.archived()), [character])
        self.assertEqual(list(owned.not_archived()), [self.character])

        # The sheet keeps working and offers to unarchive it.
        response = self.client.get(character.get_absolute_url())
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["may_archive"])

        response = self.archive(character, "0", self.owner)
        self.assertRedirects(
            response, character.get_absolute_url(), fetch_redirect_response=False
        )
        character.refresh_from_db()
        self.assertIsNone(character.archived_at)

    def test_only_the_owner_archives_and_only_player_characters(self):
        # The game master may edit the PC, but it is not theirs to archive;
        # a plot NPC is archived with its campaign, not on its own.
        for character, user in (
            (self.character, self.game_master),
            (self.npc, self.game_master),
        ):
            with self.subTest(character=character.name):
                self.assertTrue(character.may_edit(user))
                self.assertEqual(self.archive(character, "1", user).status_code, 403)
                character.refresh_from_db()
                self.assertIsNone(character.archived_at)
        self.client.logout()
        url = reverse("characters:xhr_archive", kwargs={"pk": self.character.pk})
        self.assertEqual(self.client.post(url, {"archive": "1"}).status_code, 403)
        self.client.force_login(self.owner)
        self.assertEqual(self.client.get(url).status_code, 405)

    def test_a_new_player_does_not_take_over_the_archive(self):
        self.character.set_archived(True)
        new_player = User.objects.create_user("archive-new-player")
        self.character.change_player(new_player)
        self.character.refresh_from_db()
        self.assertIsNone(self.character.archived_at)


class DeleteAnonymousCharactersTests(TestCase):
    """The daily cleanup deletes only old characters of visitors without an account."""

    def test_only_old_anonymous_characters_nothing_holds_on_to_go(self):
        from datetime import timedelta
        from io import StringIO

        from django.core.management import call_command
        from django.utils import timezone

        from apps.campaigns.models import Campaign
        from apps.plots.models import Plot
        from apps.worlds.models import WikiPage, WikiPageEmbedding

        owner = User.objects.create_user("cleanup-owner")
        world = Extension.objects.create(
            name_de="World", identifier="cleanup-world", type="w"
        )
        epoch = Extension.objects.create(
            name_de="Epoch", identifier="cleanup-epoch", type="e"
        )
        campaign = Campaign.objects.create(
            name="Cleanup campaign",
            created_by=owner,
            world_extension=world,
            epoch_extension=epoch,
            currency_map=CurrencyMap.objects.create(name="Cleanup coins"),
        )
        plot = Plot.objects.create(
            name="Cleanup plot",
            player_abstract="",
            gm_description="",
            world_extension=world,
            epoch_extension=epoch,
            created_by=owner,
            campaign=campaign,
        )
        old_visitor = make_character(None, name="Old visitor")
        fresh_visitor = make_character(None, name="Fresh visitor")
        kept = {
            "owned": make_character(owner, name="Owned"),
            "plot npc": make_character(None, name="NPC", plot=plot),
            "in a campaign": make_character(None, name="Player", campaign=campaign),
            "start page": make_character(
                None, name="Showcase", may_appear_on_start_page=True
            ),
            "wiki embedding": make_character(None, name="Embedded"),
            "table token": make_character(None, name="Token"),
        }
        page = WikiPage.objects.create(
            name_de="Person",
            slug="cleanup-person",
            world=World.objects.create(name_de="P", slug="cleanup-p"),
        )
        kept["original of a wiki page"] = make_character(
            None, name="Original", wiki_page=page
        )
        make_token(
            make_table(campaign, "Cleanup table"),
            "Token",
            character=kept["table token"],
        )
        WikiPageEmbedding.objects.create(
            wiki_page=WikiPage.objects.create(
                name_de="Page",
                slug="cleanup-page",
                world=World.objects.create(name_de="W", slug="cleanup-w"),
            ),
            character=kept["wiki embedding"],
        )
        day_ago = timezone.now() - timedelta(hours=25)
        Character.objects.exclude(pk=fresh_visitor.pk).update(created_at=day_ago)

        out = StringIO()
        call_command("delete_anonymous_characters", "--dry-run", stdout=out)
        self.assertIn("Would delete 1", out.getvalue())
        self.assertTrue(Character.objects.filter(pk=old_visitor.pk).exists())

        call_command("delete_anonymous_characters", stdout=StringIO())

        self.assertFalse(Character.objects.filter(pk=old_visitor.pk).exists())
        self.assertTrue(Character.objects.filter(pk=fresh_visitor.pk).exists())
        for reason, character in kept.items():
            with self.subTest(kept=reason):
                self.assertTrue(Character.objects.filter(pk=character.pk).exists())
        # The fresh one goes once it is old enough for a shorter limit.
        Character.objects.filter(pk=fresh_visitor.pk).update(
            created_at=timezone.now() - timedelta(hours=2)
        )
        call_command(
            "delete_anonymous_characters", "--older-than", "1", stdout=StringIO()
        )
        self.assertFalse(Character.objects.filter(pk=fresh_visitor.pk).exists())

    def test_the_token_lookup_goes_in_chunks(self):
        from datetime import timedelta

        from django.core.management import call_command
        from django.utils import timezone

        from apps.characters.management.commands import delete_anonymous_characters
        from apps.table_phasesix import bridge
        from apps.table_phasesix.tests.utils import create_table_world, make_token

        create_table_world(self)
        visitors = [make_character(None, name=f"Visitor {i}") for i in range(5)]
        make_token(self.table, "Visitor", character=visitors[-1])
        Character.objects.update(created_at=timezone.now() - timedelta(hours=25))

        with (
            patch.object(delete_anonymous_characters, "CHUNK_SIZE", 2),
            patch.object(
                bridge, "sourced_pks", wraps=bridge.sourced_pks
            ) as sourced_pks,
        ):
            call_command("delete_anonymous_characters", stdout=StringIO())

        self.assertEqual(
            [len(c.kwargs["ids"]) for c in sourced_pks.call_args_list], [2, 2, 1]
        )
        self.assertEqual(
            list(Character.objects.filter(pk__in=[v.pk for v in visitors])),
            [visitors[-1]],
        )


class ScheduledTasksTests(SimpleTestCase):
    """The beat schedule's tasks run their commands, eagerly and without a broker."""

    def test_the_beat_schedule_runs_its_tasks_commands(self):
        from django.conf import settings

        from apps.characters.tasks import delete_anonymous_characters
        from apps.portal.tasks import clear_unused_images
        from apps.search.tasks import rebuild_search_index
        from apps.table_phasesix.tasks import prune_table_audit

        schedule = {
            entry["task"]: entry["schedule"]
            for entry in settings.CELERY_BEAT_SCHEDULE.values()
        }
        for task, commands in (
            (delete_anonymous_characters, [call("delete_anonymous_characters")]),
            (rebuild_search_index, [call("rebuild_search_index")]),
            (
                clear_unused_images,
                [call("clear_unused_images", "--delete"), call("thumbnail", "cleanup")],
            ),
            (prune_table_audit, [call("taflor_audit_prune")]),
        ):
            with self.subTest(task=task.name):
                self.assertIn(task.name, schedule)
                with patch(f"{task.__module__}.call_command") as call_command:
                    task.delay()
                self.assertEqual(call_command.call_args_list, commands)


class AdminFeedTests(TestCase):
    def test_the_admin_feeds_are_for_staff_only(self):
        staff = User.objects.create_user("feed-staff", is_staff=True)
        stranger = User.objects.create_user("feed-stranger")
        for path in ("/feeds/new_admin/", "/feeds/modified_admin/"):
            for user, status in ((None, 404), (stranger, 404), (staff, 200)):
                with self.subTest(path=path, user=user):
                    self.client.logout()
                    if user is not None:
                        self.client.force_login(user)
                    self.assertEqual(self.client.get(path).status_code, status)


class CharacterCurrencyTests(TestCase):
    def setUp(self):
        self.character = make_character(User.objects.create_user("owner"))
        currency_map = self.character.currency_map
        self.copper = CurrencyMapUnit.objects.create(
            currency_map=currency_map, name_de="Copper", value=1, is_common=True
        )
        self.gold = CurrencyMapUnit.objects.create(
            currency_map=currency_map, name_de="Gold", value=10
        )

    def set_purse(self, copper=0, gold=0):
        for unit, quantity in ((self.copper, copper), (self.gold, gold)):
            CharacterCurrency.objects.create(
                character=self.character, currency_map_unit=unit, quantity=quantity
            )

    def purse(self):
        return {
            cc.currency_map_unit.name_de: cc.quantity
            for cc in self.character.charactercurrency_set.all()
        }

    def purse_value(self):
        return sum(
            cc.quantity * cc.currency_map_unit.value
            for cc in self.character.charactercurrency_set.all()
        )

    def test_zero_amount_always_succeeds(self):
        self.assertTrue(self.character.subtract_currency(0))

    def test_without_units_fails(self):
        self.gold.delete()
        self.copper.delete()

        self.assertFalse(self.character.subtract_currency(1))

    def test_without_common_unit_fails(self):
        self.copper.delete()
        CharacterCurrency.objects.create(
            character=self.character, currency_map_unit=self.gold, quantity=5
        )

        self.assertFalse(self.character.subtract_currency(1))

    def test_breaks_only_as_many_larger_units_as_needed(self):
        self.set_purse(copper=1, gold=3)

        self.assertTrue(self.character.subtract_currency(15))

        self.assertEqual(self.purse(), {"Copper": 6, "Gold": 1})
        self.assertEqual(self.purse_value(), 16)
        # Insufficient funds fail without changes.
        self.assertFalse(self.character.subtract_currency(17))
        self.assertEqual(self.purse(), {"Copper": 6, "Gold": 1})

    def post_purse(self, data, user=None):
        self.client.force_login(user or self.character.created_by)
        return self.client.post(
            reverse("characters:xhr_modify_currency", kwargs={"pk": self.character.pk}),
            data,
        )

    def test_saving_sets_the_own_units_and_ignores_every_other_field(self):
        self.set_purse(copper=1, gold=2)
        silver = CurrencyMapUnit.objects.create(
            currency_map=self.character.currency_map, name_de="Silver", value=5
        )
        foreign = CurrencyMapUnit.objects.create(
            currency_map=CurrencyMap.objects.create(name="Shells"),
            name_de="Shell",
            value=1,
        )

        response = self.post_purse(
            {
                "csrfmiddlewaretoken": "token",
                f"currency-unit-{self.copper.pk}": "5",
                # An empty field leaves the unit as it is.
                f"currency-unit-{self.gold.pk}": "",
                f"currency-unit-{silver.pk}": "4",
                f"currency-unit-{foreign.pk}": "9",
                "currency-unit-999999": "3",
                "note": "abc",
            }
        )

        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.purse(), {"Copper": 5, "Gold": 2, "Silver": 4})

    def test_an_invalid_quantity_changes_nothing(self):
        self.set_purse(copper=1, gold=2)
        for value in ("abc", "-1", "1.5", "99999999999"):
            with self.subTest(value=value):
                response = self.post_purse(
                    {
                        f"currency-unit-{self.copper.pk}": "7",
                        f"currency-unit-{self.gold.pk}": value,
                    }
                )

                self.assertEqual(response.status_code, 400)
                self.assertTemplateUsed(response, "characters/sidebar/currency.html")
                self.assertIn("Gold", response.context["error_message"])
                self.assertEqual(self.purse(), {"Copper": 1, "Gold": 2})
                # The form shows what was typed, not the stored quantities.
                self.assertEqual(
                    response.context["typed_quantities"],
                    {self.copper.pk: "7", self.gold.pk: value},
                )
                self.assertContains(response, 'value="7"', status_code=400)
                self.assertContains(response, f'value="{value}"', status_code=400)

    def test_only_editors_set_the_purse(self):
        self.set_purse(copper=1)
        stranger = User.objects.create_user("purse-stranger")

        response = self.post_purse({f"currency-unit-{self.copper.pk}": "9"}, stranger)

        self.assertEqual(response.status_code, 403)
        self.assertEqual(self.purse(), {"Copper": 1, "Gold": 0})


class CharacterCloneCoverageTests(SimpleTestCase):
    """Fail when a new Character field is neither cloned nor explicitly skipped."""

    NOT_CLONED = {
        "id",
        "created_at",
        "modified_at",
        "slug",
        "extensions",
        # A copy starts out unarchived.
        "archived_at",
        # Nor is it in the middle of character creation.
        "in_creation",
        # A copy has not rolled yet.
        "latest_initiative",
    }

    def cloned_fields(self):
        tree = ast.parse(textwrap.dedent(inspect.getsource(Character.clone)))
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id == "Character"
            ):
                return {keyword.arg for keyword in node.keywords}
        self.fail("Character(...) call not found in Character.clone")

    def test_every_field_is_cloned_or_explicitly_skipped(self):
        fields = {
            field.name
            for field in Character._meta.get_fields()
            if field.concrete and not field.auto_created
        } | {"id"}

        missing = fields - self.cloned_fields() - self.NOT_CLONED

        self.assertEqual(missing, set())


class CharacterCreationDataTests(TestCase):
    def setUp(self):
        from apps.rules.models import Attribute, Skill, Template, TemplateCategory

        self.user = User.objects.create_user("creator")
        self.core = Extension.objects.create(
            name_de="Core", identifier="core-test", is_mandatory=True
        )
        self.epoch = Extension.objects.create(
            name_de="Epoch", identifier="epoch-test", type=Extension.TYPE_EPOCH
        )
        self.world = Extension.objects.create(
            name_de="World", identifier="world-test", type=Extension.TYPE_WORLD
        )
        # Belongs to several selected extensions and must be offered once.
        self.lineage = Lineage.objects.create(name_de="Everywhere")
        self.lineage.extensions.set([self.core, self.epoch, self.world])
        self.currency_map = CurrencyMap.objects.create(name="Coins")
        CurrencyMapUnit.objects.create(
            currency_map=self.currency_map, name_de="Copper", is_common=True
        )
        category = TemplateCategory.objects.create(name_de="Lineage")
        # Two variants fit the world, so creation asks for one of them.
        self.elsewhere, self.variant, self.second = (
            Template.objects.create(
                name_de=name, category=category, variant_of=self.lineage
            )
            for name in ("Elsewhere", "Here", "Here too")
        )
        self.elsewhere.extensions.add(
            Extension.objects.create(
                name_de="Other", identifier="other-test", type=Extension.TYPE_WORLD
            )
        )
        for template in (self.variant, self.second):
            template.extensions.add(self.world)
        self.pronoun = Pronoun.objects.create(nominative_de="they", dative_de="them")
        self.skill_count = Skill.objects.count()
        self.attribute_count = Attribute.objects.count()
        self.url = reverse(
            "characters:create_character_data",
            kwargs={"world_pk": self.world.pk, "epoch_pk": self.epoch.pk},
        )

    def test_data_page_uses_floating_fields_and_sums_up_the_choices(self):
        response = self.client.get(self.url)

        # All but the hidden entity and attitude.
        self.assertContains(response, 'form-floating"', count=8)
        summary = response.context["creation_summary"]
        self.assertEqual((summary["world"], summary["epoch"]), (self.world, self.epoch))
        self.assertContains(response, "creation-form-summary")
        # A lineage of several selected extensions is offered once.
        lineages = list(response.context["form"].fields["lineage"].queryset)
        self.assertEqual(lineages.count(self.lineage), 1)

    def test_campaign_invite_form_submits_its_rendered_hidden_fields(self):
        from apps.campaigns.models import Campaign

        campaign = Campaign.objects.create(
            name="Invite campaign",
            created_by=self.user,
            world_extension=self.world,
            epoch_extension=self.epoch,
            currency_map=self.currency_map,
            seed_money=300,
        )
        url = reverse(
            "characters:create_character_data",
            kwargs={
                "epoch_pk": self.epoch.pk,
                "world_pk": self.world.pk,
                "campaign_pk": campaign.pk,
                "hash": campaign.campaign_hash,
                "type": "pc",
            },
        )
        self.client.force_login(self.user)

        html = self.client.get(url).content.decode()
        # Post exactly what the page renders as hidden inputs, as a browser would.
        data = dict(
            re.findall(r'<input type="hidden" name="(\w+)" value="([^"]*)"', html)
        )
        data |= {
            "name": "Invited hero",
            "pronoun": self.pronoun.pk,
            "lineage": self.lineage.pk,
        }
        response = self.client.post(url, data)

        character = Character.objects.get(name="Invited hero")
        self.assertRedirects(
            response, self.step("variant", character), fetch_redirect_response=False
        )
        self.assertIsNone(character.variant)
        # The campaign's own variant is offered as well, a hidden one is not.
        own, hidden = (
            Template.objects.create(
                name_de=name,
                category=self.variant.category,
                variant_of=self.lineage,
                is_homebrew=True,
                homebrew_campaign=campaign,
                visible_to_players=visible,
            )
            for name, visible in (("Own", True), ("Hidden", False))
        )
        for template in (own, hidden):
            template.extensions.add(self.world)
        character.created_by = User.objects.create_user("invited")
        character.save()
        self.client.force_login(character.created_by)
        response = self.client.get(self.step("variant", character))
        self.assertEqual(
            list(response.context["variants"]), [self.variant, self.second, own]
        )
        response = self.client.post(
            self.step("variant", character), {"variant": hidden.pk}
        )
        self.assertEqual(response.status_code, 404)
        character.created_by = self.user
        character.save()
        self.client.force_login(self.user)
        self.client.post(self.step("variant", character), {"variant": self.variant.pk})
        self.assertEqual(character.campaign, campaign)
        self.assertEqual(character.created_by, self.user)
        self.assertEqual(
            [row.template for row in character.charactertemplate_set.all()],
            [self.variant],
        )
        self.assertEqual(set(character.extensions.all()), {self.epoch, self.world})
        self.assertEqual(character.characterskill_set.count(), self.skill_count)
        self.assertEqual(character.characterattribute_set.count(), self.attribute_count)
        self.assertEqual(character.charactercurrency_set.get().quantity, 300)

        # A campaign whose players pick a predefined character refuses new
        # ones once it says so.
        character.is_pregen = True
        character.campaign, character.plot = None, campaign.get_or_create_plot()
        character.save()
        Campaign.objects.filter(pk=campaign.pk).update(custom_characters_allowed=False)
        self.assertEqual(self.client.get(url).status_code, 403)
        self.assertEqual(self.client.post(url, data).status_code, 403)

    def step(self, name, character):
        return reverse(f"characters:create_character_{name}", args=[character.pk])

    def create(self, **values):
        """Post the creation form as an anonymous visitor."""
        data = {
            "name": "Hero",
            "pronoun": self.pronoun.pk,
            "lineage": self.lineage.pk,
            "currency_map": self.currency_map.pk,
            "seed_money": 0,
            "epoch": self.epoch.pk,
            "world": self.world.pk,
            "attitude": 50,
        }
        response = self.client.post(self.url, data | values)
        return Character.objects.latest("pk"), response

    def test_nothing_goes_on_before_the_variant_is_chosen(self):
        character, response = self.create()
        variant_url = self.step("variant", character)
        constructed_url = self.step("constructed", character)
        occupation = Template.objects.create(
            name_de="Smith", category=self.variant.category, cost=15
        )
        occupation.extensions.add(self.world)

        def xhr(action, template):
            return self.client.post(
                reverse(
                    f"characters:xhr_constructed_{action}_template",
                    args=[character.pk],
                ),
                {"template_id": template.pk},
            )

        for answer in (
            response,
            self.client.get(constructed_url),
            self.client.post(constructed_url),
        ):
            self.assertRedirects(answer, variant_url, fetch_redirect_response=False)
        self.assertEqual(xhr("add", occupation).json(), {"status": "noop"})
        character = Character.objects.get(pk=character.pk)
        # Its sheet leads back to the step, for those who may edit it.
        sheet = character.get_absolute_url()
        self.assertTrue(self.client.get(sheet).context["variant_missing"])
        Character.objects.filter(pk=character.pk).update(
            created_by=User.objects.create_user("variant-owner")
        )
        self.assertFalse(self.client.get(sheet).context["variant_missing"])
        Character.objects.filter(pk=character.pk).update(created_by=None)
        self.assertTrue(character.in_creation)
        self.assertFalse(character.charactertemplate_set.exists())

        # The rules of the lineage stand there once, not with each variant.
        self.assertNotContains(self.client.get(variant_url), "lineage-rules")
        self.lineage.rules_de = "Atmet nicht."
        self.lineage.save()
        self.assertContains(self.client.get(variant_url), "Atmet nicht.", count=1)

        # Neither a variant of another world nor no choice is accepted.
        for value in (self.elsewhere.pk, occupation.pk, ""):
            with self.subTest(value=value):
                response = self.client.post(variant_url, {"variant": value})
                self.assertEqual(response.status_code, 404)

        # Another choice replaces the first one, health follows.
        self.second.templatemodifier_set.create(
            aspect="base_max_health", aspect_modifier=3
        )
        for variant in (self.second, self.variant, self.second):
            self.assertRedirects(
                self.client.post(variant_url, {"variant": variant.pk}),
                constructed_url,
            )
            character = Character.objects.get(pk=character.pk)
            rows = character.charactertemplate_set.all()
            self.assertEqual([row.template for row in rows], [variant])
            self.assertEqual(character.health, character.max_health)

        # The template step cannot take it away.
        self.assertEqual(xhr("remove", self.second).status_code, 403)
        # Nor may a dearer one cost more than the points left.
        self.assertEqual(xhr("add", occupation).json()["status"], "ok")
        Template.objects.filter(pk=self.variant.pk).update(cost=6)
        response = self.client.post(variant_url, {"variant": self.variant.pk})
        self.assertEqual(response.status_code, 400)
        character = Character.objects.get(pk=character.pk)
        self.assertEqual(character.variant, self.second)

        # Finished: the variant stays.
        self.assertRedirects(
            self.client.post(constructed_url), sheet, fetch_redirect_response=False
        )
        self.assertRedirects(
            self.client.get(variant_url), sheet, fetch_redirect_response=False
        )
        response = self.client.post(variant_url, {"variant": self.variant.pk})
        self.assertEqual(response.status_code, 403)
        character = Character.objects.get(pk=character.pk)
        self.assertFalse(character.in_creation)
        self.assertEqual(character.variant, self.second)
        # A character from before the step is not held up without a variant.
        character.charactertemplate_set.all().delete()
        self.assertEqual(self.client.get(constructed_url).status_code, 200)
        self.assertFalse(self.client.get(sheet).context["variant_missing"])

    def test_the_only_variant_left_needs_no_choice(self):
        for name, request in (
            ("variant", self.client.get),
            ("variant", self.client.post),
            ("constructed", self.client.post),
        ):
            with self.subTest(name=name, request=request.__name__):
                Template.objects.filter(pk=self.second.pk).update(npc_only=False)
                character, _response = self.create()
                self.assertIsNone(character.variant)
                Template.objects.filter(pk=self.second.pk).update(npc_only=True)
                self.assertEqual(request(self.step(name, character)).status_code, 302)
                character = Character.objects.get(pk=character.pk)
                self.assertEqual(character.variant, self.variant)
                self.assertEqual(character.in_creation, name == "variant")

    def test_without_a_choice_creation_goes_straight_to_the_templates(self):
        Template.objects.filter(pk=self.second.pk).update(npc_only=True)
        lone = Lineage.objects.create(name_de="Lone")
        lone.extensions.add(self.world)
        for lineage, variant in ((self.lineage, self.variant), (lone, None)):
            with self.subTest(lineage=lineage):
                character, response = self.create(lineage=lineage.pk)
                constructed_url = self.step("constructed", character)
                self.assertRedirects(response, constructed_url)
                self.assertEqual(character.variant, variant)
                self.assertRedirects(
                    self.client.get(self.step("variant", character)), constructed_url
                )

    def test_the_lineage_info_offers_the_variants_of_the_chosen_extensions(self):
        extra = Extension.objects.create(name_de="Extra", identifier="extra-test")
        self.second.extensions.set([extra])
        rules = "Atmet nicht."
        self.lineage.rules_de = rules
        self.lineage.save()
        url = reverse(
            "characters:create_character_info",
            kwargs={"world_pk": self.world.pk, "epoch_pk": self.epoch.pk},
        )
        for query, variants in (
            ("", [self.variant]),
            (f"?extensions={extra.pk}", [self.variant, self.second]),
        ):
            with self.subTest(query=query):
                page = self.client.get(self.url + query)
                response = self.client.get(
                    f"{url}?{page.context['info_query']}"
                    f"&field=lineage&value={self.lineage.pk}"
                )
                self.assertEqual(list(response.context["variants"]), variants)
                self.assertFalse(response.context["variant_images"])
                self.assertContains(response, rules, count=1)

        Template.objects.filter(pk=self.second.pk).update(
            image="template_images/second.png"
        )
        response = self.client.get(
            f"{url}?{page.context['info_query']}&field=lineage&value={self.lineage.pk}"
        )
        self.assertTrue(response.context["variant_images"])

    def test_creation_shows_the_image_of_the_characters_world(self):
        """In both steps, not that of the site's world or of a third one."""
        self.second.extensions.add(self.world)
        other = Extension.objects.create(name_de="Else", identifier="else", type="w")
        for number, (template, world) in enumerate(
            ((self.variant, self.world), (self.variant, other), (self.second, other))
        ):
            buffer = BytesIO()
            Image.new("RGBA", (4, 6), (number, 0, 0, 0)).save(buffer, "PNG")
            template.world_images.create(
                world=world, image=ContentFile(buffer.getvalue(), f"{number}.png")
            )
        shown = self.variant.world_images.get(world=self.world)
        hidden = [
            *self.variant.world_images.filter(world=other),
            *self.second.world_images.all(),
        ]
        info_url = reverse(
            "characters:create_character_info",
            kwargs={"world_pk": self.world.pk, "epoch_pk": self.epoch.pk},
        )
        info = self.client.get(f"{info_url}?field=lineage&value={self.lineage.pk}")
        self.assertTrue(info.context["variant_images"])
        character, _response = self.create()
        step = self.client.get(self.step("variant", character))
        for response, geometry in ((info, "160x240"), (step, "480x720")):
            with self.subTest(geometry=geometry):
                self.assertContains(response, shown.get_image_url(geometry))
                for row in hidden:
                    self.assertNotContains(response, row.get_image_url(geometry))

    def figure(self):
        buffer = BytesIO()
        Image.new("RGBA", (4, 6)).save(buffer, "PNG")
        return ContentFile(buffer.getvalue(), "figure.png")

    @override_settings(ALLOWED_HOSTS=["*"])
    def test_a_characters_pages_show_the_images_of_its_world(self):
        """The template step and the sheet on the generic site: the image of the
        character's world, not the site's, else the template's own."""
        generic = Extension.objects.create(name_de="Six", identifier="six", type="w")
        World.objects.create(
            name_de="Six",
            brand_name_de="Six",
            slug="six",
            extension=generic,
            dns_domain_name="six.test",
            brand_logo="brand_logos/six.png",
        )
        category = TemplateCategory.objects.create(name_de="Occupation")

        templates = []
        for name, worlds in (("Both", (self.world, generic)), ("Main", (generic,))):
            template = Template.objects.create(
                name_de=name, category=category, cost=0, image=self.figure()
            )
            template.extensions.add(self.world)
            for world in worlds:
                template.world_images.create(world=world, image=self.figure())
            templates.append(template)
        both, main = templates
        own = both.world_images.get(world=self.world)
        site = [t.world_images.get(world=generic) for t in templates]
        character, _response = self.create()
        character.set_variant(self.variant)
        for template in templates:
            character.charactertemplate_set.create(template=template)
        pages = {
            "step": (self.step("constructed", character), {"pane": category.pk}),
            "sheet": (
                reverse(
                    "characters:xhr_detail_fragment",
                    kwargs={"pk": character.pk, "fragment_template": "advancement"},
                ),
                {},
            ),
        }

        def check(shown, hidden):
            for page, (url, params) in pages.items():
                response = self.client.get(url, params, headers={"host": "six.test"})
                for holder in shown:
                    with self.subTest(page=page, shown=str(holder)):
                        self.assertContains(response, holder.get_image_url("480x720"))
                for holder in hidden:
                    with self.subTest(page=page, hidden=str(holder)):
                        self.assertNotContains(
                            response, holder.get_image_url("480x720")
                        )

        check([own, main], [both, *site])
        # Without a world the templates' own images, not the site's.
        character.extensions.remove(self.world)
        for template in templates:
            template.extensions.add(self.epoch)
        check([both, main], [own, *site])

    def test_the_sheets_templates_cost_no_query_each(self):
        character, _response = self.create()
        character.set_variant(self.variant)
        url = reverse(
            "characters:xhr_detail_fragment",
            kwargs={"pk": character.pk, "fragment_template": "advancement"},
        )

        def add(number):
            template = Template.objects.create(
                name_de=f"Job {number}",
                category=self.variant.category,
                created_by=self.user,
            )
            template.extensions.add(self.world)
            template.templatemodifier_set.create(
                aspect="base_max_health", aspect_modifier=1
            )
            template.world_images.create(world=self.world, image=self.figure())
            character.charactertemplate_set.create(template=template)

        def queries():
            with CaptureQueriesContext(connection) as context:
                response = self.client.get(url)
            self.assertContains(response, "Job 0")
            # sorl keeps its thumbnails in the database.
            return [q["sql"] for q in context if "thumbnail" not in q["sql"]]

        add(0)
        queries()
        one = queries()
        for number in range(1, 5):
            add(number)
        several = queries()
        self.assertEqual(len(several), len(one), "\n".join(several))

    def campaign_plot_element(self, game_master):
        from apps.campaigns.models import Campaign
        from apps.plots.models import Plot, PlotElement

        campaign = Campaign.objects.create(
            name="Plot campaign",
            created_by=game_master,
            world_extension=self.world,
            epoch_extension=self.epoch,
            currency_map=self.currency_map,
        )
        plot = Plot.objects.create(
            name="Plot",
            player_abstract="",
            gm_description="",
            epoch_extension=self.epoch,
            world_extension=self.world,
            created_by=game_master,
            campaign=campaign,
        )
        return PlotElement.objects.create(plot=plot, name="Scene")

    def post_plot_npc(self, element, lineage=None):
        return self.client.post(
            f"{self.url}?plot_element_pk={element.pk}",
            {
                "name": "Plot npc",
                "pronoun": self.pronoun.pk,
                "lineage": (lineage or self.lineage).pk,
                "currency_map": self.currency_map.pk,
                "seed_money": 0,
                "epoch": self.epoch.pk,
                "world": self.world.pk,
                "attitude": 50,
            },
        )

    def test_npc_created_for_a_campaign_plot_belongs_to_the_campaign(self):
        lizard = Lineage.objects.create(name_de="Echsen", npc_only=True)
        lizard.extensions.add(self.world)
        element = self.campaign_plot_element(self.user)
        self.client.force_login(self.user)
        # Players cannot choose an NPC-only lineage, an NPC of a plot element may.
        response = self.client.get(self.url)
        self.assertNotIn(lizard, response.context["form"].fields["lineage"].queryset)

        self.post_plot_npc(element, lineage=lizard)

        npc = Character.objects.get(name="Plot npc")
        self.assertEqual(npc.lineage, lizard)
        self.assertEqual(npc.plot, element.plot)
        self.assertEqual(npc.npc_campaign, element.plot.campaign)
        self.assertIn(npc, element.npc.all())

        # NPCs choose among the NPC-only variants as well.
        Template.objects.filter(pk=self.second.pk).update(npc_only=True)
        response = self.post_plot_npc(element)
        npc = Character.objects.latest("pk")
        url = self.step("variant", npc)
        self.assertRedirects(response, url)
        self.client.post(url, {"variant": self.second.pk})
        self.assertEqual(Character.objects.get(pk=npc.pk).variant, self.second)

    def test_npc_for_a_foreign_campaign_plot_is_not_created(self):
        element = self.campaign_plot_element(User.objects.create_user("other-gm"))
        self.client.force_login(self.user)

        response = self.post_plot_npc(element)

        self.assertEqual(response.status_code, 403)
        self.assertFalse(Character.objects.filter(name="Plot npc").exists())


class CharacterObjectsTests(TestCase):
    def setUp(self):
        from apps.characters.character_objects import ItemObject

        self.owner = User.objects.create_user("shopper")
        self.character = make_character(self.owner)
        core = Extension.objects.create(
            name_de="Core", identifier="core-items", is_mandatory=True
        )
        owned = Extension.objects.create(name_de="Owned", identifier="owned")
        foreign = Extension.objects.create(name_de="Foreign", identifier="foreign")
        self.character.extensions.add(owned)

        def item(type_name, extension, price=5):
            item_type, _ = ItemType.objects.get_or_create(name_de=type_name)
            obj = Item.objects.create(
                name_de=f"{type_name} item", type=item_type, weight=1, price=price
            )
            obj.extensions.add(extension)
            return obj

        self.basic = item("Basics", core)
        self.tool = item("Tools", owned)
        item("Alien", foreign)
        self.item_object = ItemObject
        CurrencyMapUnit.objects.create(
            currency_map=self.character.currency_map,
            name_de="Copper",
            is_common=True,
        )

    def test_categories_only_list_types_with_items_in_character_extensions(self):
        request = RequestFactory().get("/")
        request.world = None

        categories = self.item_object(request, self.character).get_category_qs()

        self.assertEqual(sorted(c.name_de for c in categories), ["Basics", "Tools"])

    def buy(self, item):
        self.client.force_login(self.owner)
        return self.client.post(
            reverse(
                "characters:xhr_character_objects",
                kwargs={"pk": self.character.pk, "object_type": "item"},
            ),
            {"action": "buy", "object_id": item.pk},
        )

    def test_buying_subtracts_the_price(self):
        self.character.charactercurrency_set.create(
            currency_map_unit=CurrencyMapUnit.objects.get(name_de="Copper"),
            quantity=7,
        )

        self.buy(self.tool)

        self.assertTrue(
            self.character.characteritem_set.filter(item=self.tool).exists()
        )
        self.assertEqual(self.character.charactercurrency_set.get().quantity, 2)

    def test_buying_without_money_adds_nothing(self):
        response = self.buy(self.tool)

        self.assertEqual(response.status_code, 400)
        self.assertFalse(self.character.characteritem_set.exists())

    def test_currency_cost_is_charged_in_whole_common_units(self):
        request = RequestFactory().get("/")
        item_object = self.item_object(request, self.character)

        self.assertEqual(item_object.get_cost(Mock(price=Decimal("2.5"))), 3)
        self.assertEqual(item_object.get_cost(Mock(price=0)), 0)
        # The campaign's modal has no budget.
        self.assertIsNone(self.item_object(request, None).budget)

    def test_items_can_be_added_more_than_once(self):
        self.client.force_login(self.owner)
        url = reverse(
            "characters:xhr_character_objects",
            kwargs={"pk": self.character.pk, "object_type": "item"},
        )

        self.client.post(url, {"action": "add", "object_id": self.tool.pk})
        response = self.client.post(url, {"action": "add", "object_id": self.tool.pk})

        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.character.characteritem_set.get().quantity, 2)
        self.assertNotContains(self.client.get(url), "data-unique-objects")

    def test_owned_languages_are_marked_and_cannot_be_added_again(self):
        from apps.worlds.models import Language, LanguageGroup

        language = Language.objects.create(
            name_de="Elvish",
            country_name_de="Elves",
            amount_of_people_speaking=10,
            group=LanguageGroup.objects.create(name_de="Old tongues"),
        )
        language.extensions.add(*self.tool.extensions.all())
        self.character.characterlanguage_set.create(language=language)
        self.client.force_login(self.owner)
        url = reverse(
            "characters:xhr_character_objects",
            kwargs={"pk": self.character.pk, "object_type": "language"},
        )

        page = self.client.get(url)
        response = self.client.post(url, {"object_id": language.pk})

        self.assertContains(page, "data-unique-objects")
        self.assertContains(page, "searchable-object-card is-owned", count=1)
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.character.characterlanguage_set.count(), 1)

    def test_owned_templates_and_quirks_are_reported(self):
        from apps.characters.character_objects import QuirkObject, TemplateObject

        request = RequestFactory().get("/")

        self.assertEqual(TemplateObject(request, self.character).owned_ids, set())
        self.assertEqual(QuirkObject(request, self.character).owned_ids, set())
        self.assertFalse(TemplateObject(request, self.character).is_owned("nonsense"))
        # Templates are budgeted with the available reputation.
        with patch.object(
            Character, "reputation_available", new_callable=PropertyMock, return_value=4
        ):
            template_object = TemplateObject(request, self.character)
            budget = template_object.budget
        self.assertEqual((budget.available, budget.spend_action), (4, "add"))
        self.assertTrue(budget.blocks_card)
        self.assertEqual(template_object.get_cost(Mock(cost=6)), 6)


class NpcOnlyTemplateTests(TestCase):
    """NPC-only templates are offered to plot NPCs, not to player characters."""

    @classmethod
    def setUpTestData(cls):
        from apps.plots.models import Plot
        from apps.rules.models import Template, TemplateCategory

        cls.owner = User.objects.create_user("npc-only-owner")
        cls.world = Extension.objects.create(
            name_de="World", identifier="npc-only-world", type="w"
        )
        epoch = Extension.objects.create(
            name_de="Epoch", identifier="npc-only-epoch", type="e"
        )
        category = TemplateCategory.objects.create(name_de="Talent", name_en="Talent")
        cls.playable = Template.objects.create(
            name_de="Brawler", name_en="Brawler", category=category, cost=0
        )
        cls.npc_only = Template.objects.create(
            name_de="Scales", name_en="Scales", category=category, cost=0, npc_only=True
        )
        for template in (cls.playable, cls.npc_only):
            template.extensions.add(cls.world)
        cls.pc = make_character(cls.owner, name="Player")
        plot = Plot.objects.create(
            name="Plot",
            player_abstract="",
            gm_description="",
            epoch_extension=epoch,
            world_extension=cls.world,
            created_by=cls.owner,
        )
        cls.npc = make_character(cls.owner, name="Lizard", plot=plot)
        for character in (cls.pc, cls.npc):
            character.extensions.add(cls.world, epoch)

    def setUp(self):
        self.client.force_login(self.owner)

    def objects_url(self, character):
        return reverse(
            "characters:xhr_character_objects",
            kwargs={"pk": character.pk, "object_type": "template"},
        )

    def test_npc_only_templates_are_for_plot_npcs_only(self):
        from apps.characters.openai import CharacterRandomFillService

        def offered(character):
            options = CharacterRandomFillService(
                character, self.owner
            )._openai_random_fill_options()
            return {option["pk"] for option in options["Template"]}

        # The sheet adds them to plot NPCs only; a player character's catalog
        # does not have them at all (see ``choosable``).
        response = self.client.post(
            self.objects_url(self.pc), {"action": "add", "object_id": self.npc_only.pk}
        )
        self.assertEqual(response.status_code, 404)
        self.client.post(
            self.objects_url(self.npc), {"action": "add", "object_id": self.npc_only.pk}
        )
        self.assertTrue(
            self.npc.charactertemplate_set.filter(template=self.npc_only).exists()
        )
        # So does the AI random fill.
        self.assertEqual(offered(self.pc), {self.playable.pk})
        self.assertEqual(offered(self.npc), {self.playable.pk, self.npc_only.pk})

        response = self.client.get(
            reverse(
                "characters:create_character_constructed", kwargs={"pk": self.pc.pk}
            )
        )
        self.assertContains(response, "Brawler")
        self.assertNotContains(response, "Scales")

        response = self.client.post(
            reverse(
                "characters:xhr_constructed_add_template", kwargs={"pk": self.pc.pk}
            ),
            {"template_id": self.npc_only.pk},
        )
        self.assertEqual(response.status_code, 404)
        self.assertFalse(self.pc.charactertemplate_set.exists())

    def test_a_variant_is_in_no_catalog_and_no_add_path(self):
        """A template of a category that is allowed everywhere, not even the
        character's own homebrew or an NPC of the lineage gets it."""
        from apps.characters.character_objects import (
            CreationTemplateObject,
            TemplateObject,
        )
        from apps.characters.openai import CharacterRandomFillService
        from apps.rules.models import Template

        own = Template.objects.create(
            name_de="Own",
            category=self.playable.category,
            cost=0,
            is_homebrew=True,
            homebrew_character=self.pc,
        )
        request = RequestFactory().get("/")
        request.world = None
        request.user = self.owner

        def offered(character):
            sheet = TemplateObject(request, character)
            creation = CreationTemplateObject(request, character)
            fill = CharacterRandomFillService(character, self.owner)
            options = fill._openai_random_fill_options()["Template"]
            public = TemplateObject(request, None)
            return {
                "sheet": set(sheet.catalog().values_list("pk", flat=True)),
                "homebrew": set(sheet.get_homebrew_qs().values_list("pk", flat=True)),
                "creation": set(
                    creation.canon_scope([self.playable.category]).values_list(
                        "pk", flat=True
                    )
                ),
                "random fill": {option["pk"] for option in options},
                "public list": set(
                    public.canon_scope([self.playable.category]).values_list(
                        "pk", flat=True
                    )
                ),
            }

        before = offered(self.pc)
        self.assertIn(own.pk, before["homebrew"])
        for name in ("sheet", "creation", "random fill"):
            self.assertIn(self.playable.pk, before[name], name)

        for character in (self.pc, self.npc):
            variants = {self.playable.pk, own.pk}
            Template.objects.filter(pk__in=variants).update(
                variant_of=character.lineage
            )
            for name, pks in offered(character).items():
                with self.subTest(character=character.name, name=name):
                    self.assertFalse(pks & variants)
            for template in variants:
                self.client.post(
                    self.objects_url(character),
                    {"action": "add", "object_id": template},
                )
                self.client.post(
                    reverse(
                        "characters:xhr_constructed_add_template",
                        kwargs={"pk": character.pk},
                    ),
                    {"template_id": template},
                )
            self.assertFalse(character.charactertemplate_set.exists())

    def test_the_variant_is_the_template_of_the_characters_lineage(self):
        from apps.rules.models import Template, TemplateModifier

        TemplateModifier.objects.create(
            template=self.playable, aspect="base_max_health", aspect_modifier=2
        )
        self.pc.charactertemplate_set.create(template=self.npc_only)
        self.pc.charactertemplate_set.create(template=self.playable)
        Template.objects.filter(pk=self.npc_only.pk).update(variant_of=self.npc.lineage)

        def fresh():
            return Character.objects.select_related("lineage").get(pk=self.pc.pk)

        self.assertIsNone(fresh().variant)
        Template.objects.filter(pk=self.playable.pk).update(variant_of=self.pc.lineage)
        character = fresh()
        with self.assertNumQueries(1):
            self.assertEqual(character.variant, self.playable)
        entries = character.max_health_breakdown().entries
        self.assertEqual(
            [(entry.kind, entry.amount) for entry in entries],
            [("lineage", 6), ("lineage_template", 2)],
        )
        prefetched = Character.objects.prefetch_related(
            "charactertemplate_set__template"
        ).get(pk=self.pc.pk)
        with self.assertNumQueries(0):
            self.assertEqual(character.variant, self.playable)
            self.assertEqual(prefetched.variant, self.playable)

    def test_a_character_changes_its_variant(self):
        from apps.rules.models import Template, TemplateModifier

        other = Template.objects.create(
            name_de="Guard", category=self.playable.category, variant_of=self.pc.lineage
        )
        Template.objects.filter(pk=self.playable.pk).update(variant_of=self.pc.lineage)
        TemplateModifier.objects.create(
            template=other, aspect="base_max_health", aspect_modifier=3
        )
        self.pc.charactertemplate_set.create(template=self.npc_only)
        self.assertTrue(self.pc.may_choose_variant)
        Character.objects.filter(pk=self.pc.pk).update(health=5)
        # The maximum is 6, with the other variant 9.
        for name, health in (("Guard", 8), ("Guard", 8), ("Brawler", 6)):
            with self.subTest(name=name):
                character = Character.objects.get(pk=self.pc.pk)
                character.set_variant(Template.objects.get(name_de=name))
                self.assertEqual(character.variant.name_de, name)
                self.assertEqual(character.health, health)
                self.assertFalse(character.may_choose_variant)
                self.assertCountEqual(
                    character.charactertemplate_set.values_list(
                        "template__name_de", flat=True
                    ),
                    ["Scales", name],
                )
        with self.assertRaises(ValueError):
            character.set_variant(self.npc_only)

        # The sheet names the lineage and the variant, a repeated name once.
        for lineage, name, label in (
            ("Mensch", "Wache", "Mensch, Wache"),
            ("Mensch", "mensch", "mensch"),
            ("Mensch", "Mensch (Ursprünge)", "Mensch (Ursprünge)"),
            ("Ork", "Workhorse", "Ork, Workhorse"),
            ("Ork", "Orkling", "Ork, Orkling"),
            ("Gas'Danir", "Gas'Danir", "Gas'Danir"),
            ("Gas'Danir", "Wilder Gas'Danir", "Wilder Gas'Danir"),
            ("Gas", "Gas'Danir", "Gas, Gas'Danir"),
            ("Danir", "Gas’Danir", "Danir, Gas’Danir"),
        ):
            with self.subTest(lineage=lineage, name=name):
                Lineage.objects.filter(pk=self.pc.lineage_id).update(name_de=lineage)
                Template.objects.filter(pk=other.pk).update(name_de=name)
                character = Character.objects.get(pk=self.pc.pk)
                character.set_variant(Template.objects.get(pk=other.pk))
                with translation.override("de"):
                    self.assertEqual(character.lineage_and_variant, label)


class TemplateHealthTests(TestCase):
    """A template's health bonus arrives healed, the damage taken stays taken,
    and a lower max clamps the health (TW1)."""

    @classmethod
    def setUpTestData(cls):
        from apps.rules.models import TemplateModifier

        cls.owner = User.objects.create_user("template-health-owner")
        world = Extension.objects.create(
            name_de="World", identifier="tw1-world", type="w"
        )
        category = TemplateCategory.objects.create(
            name_de="Talent", allow_at_character_creation=True
        )

        def template(name, max_health):
            obj = Template.objects.create(name_de=name, category=category, cost=1)
            obj.extensions.add(world)
            TemplateModifier.objects.create(
                template=obj, aspect="base_max_health", aspect_modifier=max_health
            )
            return obj

        cls.tough = template("Zäh", 2)
        cls.frail = template("Gebrechlich", -3)
        # The lineage's base is 6.
        cls.character = make_character(cls.owner, reputation=10, health=3)
        cls.character.extensions.add(world)

    def setUp(self):
        self.client.force_login(self.owner)

    def health(self):
        character = Character.objects.get(pk=self.character.pk)
        return character.health, character.max_health

    def test_the_model_heals_the_rise_and_clamps_the_fall(self):
        character = self.character
        character.add_template(self.tough)
        self.assertEqual((character.health, character.max_health), (5, 8))
        self.assertEqual(self.health(), (5, 8))
        # Adding it again changes nothing.
        character.add_template(self.tough)
        self.assertEqual(self.health(), (5, 8))
        # A lower max clamps the health, removing that template heals the rise.
        character.add_template(self.frail)
        self.assertEqual(self.health(), (5, 5))
        character.remove_template(self.frail)
        self.assertEqual(self.health(), (8, 8))
        # Removing a bonus never leaves the health above the max.
        character.remove_template(self.tough)
        self.assertEqual(self.health(), (6, 6))
        # An object that read its health before another one changed it keeps
        # the change: the update runs on the database's value.
        Character.objects.filter(pk=character.pk).update(health=2)
        character.add_template(self.tough)
        self.assertEqual(self.health(), (4, 8))

    def test_arcana_follow_their_max_and_never_count_above_it(self):
        """Arcana follow the max like health (RB3); a max that falls without a
        template (riot gear, a body modification) still caps what counts."""
        from apps.rules.models import TemplateModifier

        magic = Template.objects.create(
            name_de="Magisch", category=self.tough.category, cost=1
        )
        TemplateModifier.objects.create(
            template=magic, aspect="base_max_arcana", aspect_modifier=2
        )

        def arcana():
            character = Character.objects.get(pk=self.character.pk)
            return character.current_arcana, character.max_arcana

        # A new character holds none; the lineage's base is 4.
        self.assertEqual(make_character(self.owner, name="Neu").arcana, 0)
        character = self.character
        Character.objects.filter(pk=character.pk).update(arcana=1)
        character.add_template(magic)
        self.assertEqual(arcana(), (3, 6))
        Character.objects.filter(pk=character.pk).update(arcana=6)
        character.remove_template(magic)
        self.assertEqual(arcana(), (4, 4))

        # Stored above the max (a source gone since): only the max counts,
        # and spending starts from there.
        Character.objects.filter(pk=character.pk).update(arcana=9)
        character = Character.objects.get(pk=character.pk)
        self.assertEqual((character.current_arcana, character.arcana_used), (4, 0))
        character.modify_arcana("use")
        self.assertEqual(arcana(), (3, 4))

    def test_the_sheet_and_the_creation_step_heal_the_rise(self):
        url = reverse(
            "characters:xhr_character_objects",
            kwargs={"pk": self.character.pk, "object_type": "template"},
        )
        self.client.post(url, {"action": "add", "object_id": self.tough.pk})
        self.assertEqual(self.health(), (5, 8))
        row = self.character.charactertemplate_set.get()
        self.client.delete(f"{url}?object_id={row.pk}")
        self.assertEqual(self.health(), (5, 6))

        pk = {"pk": self.character.pk}
        self.client.post(
            reverse("characters:xhr_constructed_add_template", kwargs=pk),
            {"template_id": self.tough.pk},
        )
        self.assertEqual(self.health(), (7, 8))
        self.client.post(
            reverse("characters:xhr_constructed_remove_template", kwargs=pk),
            {"template_id": self.tough.pk},
        )
        self.assertEqual(self.health(), (6, 6))

    def test_the_admin_inline_heals_the_rise(self):
        from phasesix.test_utils import admin_change_form_data

        self.client.force_login(User.objects.create_superuser("tw1-admin"))
        url = reverse("admin:characters_character_change", args=[self.character.pk])
        data = admin_change_form_data(self.client.get(url))
        data.update(
            {
                "charactertemplate_set-TOTAL_FORMS": "1",
                "charactertemplate_set-0-template": str(self.tough.pk),
            }
        )
        response = self.client.post(url, data)
        self.assertEqual(response.status_code, 302, response.content[:2000])
        self.assertEqual(self.health(), (5, 8))

    def test_the_command_lists_and_fills_the_characters_below_their_max(self):
        from django.core.management import call_command

        full = make_character(self.owner, name="Full")
        out = StringIO()
        call_command("fill_template_wounds", "--dry-run", stdout=out)
        self.assertIn(f"{self.character.slug}\t", out.getvalue())
        self.assertIn("health 3/6", out.getvalue())
        self.assertNotIn(full.slug, out.getvalue())
        self.assertIn("1 characters below their max health.", out.getvalue())
        self.assertEqual(self.health(), (3, 6))

        # Only plot characters: this one is a PC.
        out = StringIO()
        call_command("fill_template_wounds", "--npcs", stdout=out)
        self.assertIn("0 characters set to full health.", out.getvalue())

        out = StringIO()
        call_command(
            "fill_template_wounds", "--character", self.character.slug, stdout=out
        )
        self.assertIn("1 characters set to full health.", out.getvalue())
        self.assertEqual(self.health(), (6, 6))


class CharacterTemplateStepTests(TestCase):
    """The template step of a new character as a lazy, server-searched card
    list (CG1): the first tab's first cards come with the page, the others,
    "Show more" and the search from the server, with what the step offered
    before (creation categories, extensions, own homebrew in its category)."""

    @classmethod
    def setUpTestData(cls):
        from apps.rules.models import Attribute, Skill, TemplateModifier

        cls.owner = User.objects.create_user("step-owner")
        cls.world = Extension.objects.create(
            name_de="Welt", identifier="cg1-w", type="w"
        )
        elsewhere = Extension.objects.create(
            name_de="Fern", identifier="cg1-x", type="x"
        )
        cls.character = make_character(cls.owner, name="Neu")
        epoch = Extension.objects.create(name_de="Epoche", identifier="cg1-e", type="e")
        cls.character.extensions.add(cls.world, epoch)
        first = TemplateCategory.objects.create(name_de="A Herkunft", sort_order=1)
        cls.second = TemplateCategory.objects.create(name_de="B Talent", sort_order=2)
        later = TemplateCategory.objects.create(
            name_de="C Später", sort_order=3, allow_at_character_creation=False
        )

        def template(name, category, *extensions, **fields):
            obj = Template.objects.create(
                name_de=name, category=category, cost=1, **fields
            )
            obj.extensions.add(*(extensions or (cls.world,)))
            return obj

        cls.origins = [template(f"Herkunft {n:02}", first) for n in range(35)]
        cls.sneak = template("Schatten", cls.second)
        attribute = Attribute.objects.create(name_de="Geschick", identifier="cg1-dex")
        skill = Skill.objects.create(
            name_de="Schleichen",
            reference_attribute_1=attribute,
        )
        TemplateModifier.objects.create(
            template=cls.sneak, skill=skill, skill_modifier=1
        )
        template("Fremd", cls.second, elsewhere)
        template("Später", later)
        cls.own = template(
            "Eigenes", cls.second, is_homebrew=True, homebrew_character=cls.character
        )
        other = make_character(User.objects.create_user("step-other"), name="Andere")
        template(
            "Fremdes Eigenes", cls.second, is_homebrew=True, homebrew_character=other
        )
        cls.character.charactertemplate_set.create(template=cls.origins[0])
        cls.url = reverse(
            "characters:create_character_constructed", kwargs={"pk": cls.character.pk}
        )

    def setUp(self):
        self.client.force_login(self.owner)

    def names(self, html):
        return set(re.findall(r'data-template-id="(\d+)"', html))

    def test_the_page_brings_the_first_tabs_first_cards_only(self):
        response = self.client.get(self.url)
        html = response.content.decode()
        panes = [pane.label for pane, _page in response.context["panes"]]
        self.assertEqual(panes, ["A Herkunft", "B Talent"])
        cards = self.names(html)
        self.assertEqual(len(cards), 30)
        self.assertIn('data-pane-more data-offset="30"', html)
        self.assertNotIn(str(self.sneak.pk), cards)
        # The character's template is marked, the second tab waits.
        self.assertRegex(
            html,
            rf'class="constructed-template selected"\s+data-object-id="{self.origins[0].pk}"',
        )
        self.assertIn(f'data-pane="{self.second.pk}"', html)

    def test_tabs_show_more_and_the_search_come_from_the_server(self):
        tab = self.client.get(self.url, {"pane": str(self.second.pk)}).content.decode()
        # Its own homebrew in its category; neither another extension's nor
        # another character's.
        self.assertEqual(self.names(tab), {str(self.sneak.pk), str(self.own.pk)})
        more = self.client.get(
            self.url, {"pane": self.origins[0].category_id, "offset": 30}
        ).content.decode()
        self.assertEqual(len(self.names(more)), 5)
        # A modifier's name finds its template (L5).
        answer = self.client.get(self.url, {"search": "1", "q": "schleich"}).json()
        self.assertEqual(
            answer["counts"],
            {str(self.origins[0].category_id): 0, str(self.second.pk): 1},
        )
        self.assertEqual(answer["open"], str(self.second.pk))
        self.assertEqual(self.names(answer["html"]), {str(self.sneak.pk)})

    def test_the_page_costs_the_same_queries_with_more_templates(self):
        def queries():
            with CaptureQueriesContext(connection) as context:
                self.client.get(self.url)
            return len(context.captured_queries)

        before = queries()
        for n in range(20):
            Template.objects.create(
                name_de=f"Noch {n}", category=self.second, cost=1
            ).extensions.add(self.world)
        self.assertEqual(queries(), before)

    def test_others_may_not_open_the_step(self):
        self.client.force_login(User.objects.create_user("step-stranger"))
        self.assertEqual(self.client.get(self.url).status_code, 403)
        self.assertEqual(
            self.client.get(self.url, {"search": "1", "q": "a"}).status_code, 403
        )


class MalformedIdTests(TestCase):
    """Ids from query and form parameters that are not numbers, or no longer
    exist, answer 404 instead of raising."""

    @classmethod
    def setUpTestData(cls):
        cls.owner = User.objects.create_user("malformed-id-owner")
        cls.character = make_character(cls.owner, name="Malformed")

    def setUp(self):
        self.client.force_login(self.owner)

    def test_non_numeric_and_stale_ids_answer_404(self):
        pk = {"pk": self.character.pk}
        weapon_mod_url = reverse("characters:xhr_add_weapon_modification", kwargs=pk)
        add_url = reverse("characters:xhr_constructed_add_template", kwargs=pk)
        remove_url = reverse("characters:xhr_constructed_remove_template", kwargs=pk)
        objects_url = reverse(
            "characters:xhr_character_objects", kwargs={"object_type": "item"}
        )
        requests = [
            ("get", weapon_mod_url, {"character_weapon_id": "abc"}),
            ("post", weapon_mod_url, {"weapon_modification_pk": "abc"}),
            ("get", objects_url, {"campaign_pk": "abc"}),
            ("post", add_url, {"template_id": "abc"}),
            ("post", remove_url, {"template_id": "abc"}),
            # A template that is gone (deleted since the page loaded).
            ("post", remove_url, {"template_id": "999999999"}),
        ]
        for method, url, params in requests:
            with self.subTest(url=url, params=params):
                response = getattr(self.client, method)(url, params)
                self.assertEqual(response.status_code, 404)


class CharacterCloneTests(TestCase):
    def test_clone_copies_related_rows(self):
        from apps.armory.models import ProtectionType
        from apps.characters.models import CharacterRiotGearProtectionUsed
        from apps.rules.models import Foe, FoeType

        character = make_character(User.objects.create_user("cloner"))
        item_type = ItemType.objects.create(name_de="Gear")
        bag = character.characteritem_set.create(
            item=Item.objects.create(
                name_de="Bag", type=item_type, weight=1, price=1, is_container=True
            )
        )
        character.characteritem_set.create(
            item=Item.objects.create(name_de="Rope", type=item_type, weight=1, price=1),
            quantity=2,
            in_container=bag,
        )
        vest = character.characterriotgear_set.create(
            riot_gear=RiotGear.objects.create(
                name_de="Vest",
                type=RiotGearType.objects.create(name_de="Armor"),
                weight=1,
                price=1,
            ),
            is_equipped=True,
        )
        vest.characterriotgearprotectionused_set.create(
            protection_type=ProtectionType.objects.create(name_de="Normal"), value=2
        )
        character.charactercurrency_set.create(
            currency_map_unit=CurrencyMapUnit.objects.create(
                currency_map=character.currency_map, name_de="Coin", is_common=True
            ),
            quantity=9,
        )
        character.characternote_set.create(subject="Diary", text="Day one")
        character.contact_set.create(name="Informant")
        character.characterfoe_set.create(
            foe=Foe.objects.create(
                name_de="Wolf",
                slug="clone-wolf",
                type=FoeType.objects.create(name_de="Beast"),
            ),
            health=3,
        )

        clone = character.clone()

        self.assertNotEqual(clone.pk, character.pk)
        rope = clone.characteritem_set.get(item__name_de="Rope")
        self.assertEqual(rope.quantity, 2)
        self.assertEqual(rope.in_container.character, clone)
        self.assertEqual(
            CharacterRiotGearProtectionUsed.objects.get(
                character_riot_gear__character=clone
            ).value,
            2,
        )
        self.assertEqual(clone.charactercurrency_set.get().quantity, 9)
        self.assertEqual(clone.characternote_set.get().text, "Day one")
        self.assertEqual(clone.contact_set.get().name, "Informant")
        self.assertEqual(clone.characterfoe_set.get().health, 3)


class CharacterSheetQueryTests(TestCase):
    """The sheet must not issue extra queries per carried object."""

    def setUp(self):
        self.owner = User.objects.create_user("query-owner")
        self.character = make_character(self.owner)
        self.character.extensions.add(
            Extension.objects.create(name_de="Epoch", identifier="q-epoch", type="e")
        )
        self.item_type = ItemType.objects.create(name_de="Gear")
        self.riot_gear_type = RiotGearType.objects.create(name_de="Armor")
        self.client.force_login(self.owner)

    def add_gear(self, count):
        for i in range(count):
            self.character.characteritem_set.create(
                item=Item.objects.create(
                    name_de=f"Item {i}", type=self.item_type, weight=1, price=1
                )
            )
            self.character.characterriotgear_set.create(
                riot_gear=RiotGear.objects.create(
                    name_de=f"Armor {i}", type=self.riot_gear_type, weight=1, price=1
                )
            )

    def gear_queries(self):
        url = reverse(
            "characters:xhr_detail_fragment",
            kwargs={"pk": self.character.pk, "fragment_template": "gear"},
        )
        with CaptureQueriesContext(connection) as queries:
            self.assertEqual(self.client.get(url).status_code, 200)
        return len(queries)

    def test_gear_fragment_queries_do_not_grow_with_items(self):
        self.add_gear(1)
        baseline = self.gear_queries()
        self.add_gear(4)

        # Riot gear still loads its modifiers and protections per piece.
        self.assertLessEqual(self.gear_queries(), baseline + 2 * 4)

        # The extension identifiers are loaded once.
        character = Character.objects.get(pk=self.character.pk)
        with self.assertNumQueries(1):
            first = character.extension_enabled
            second = character.extension_enabled
        self.assertIs(first, second)


class CharacterValueBreakdownTests(TestCase):
    """Every modified value lists its sources, and they add up to the number
    the sheet shows."""

    # (breakdown name, the sheet's property): the aspect-derived values.
    CHARACTER_VALUES = (
        ("max_health", "max_health"),
        ("base_protection", "base_protection"),
        ("evasion", "evasion"),
        ("actions", "actions"),
        ("minimum_roll", "minimum_roll"),
        ("rest_minimum_roll", "rest_minimum_roll"),
        ("spell_minimum_roll", "spell_minimum_roll"),
        ("bonus_dice", "bonus_dice"),
        ("destiny_dice", "destiny_dice"),
        ("rerolls", "rerolls"),
        ("base_stress", "calculated_base_stress"),
        ("max_stress", "max_stress"),
        ("max_arcana", "max_arcana"),
        ("spell_points", "spell_points"),
        ("languages", "max_languages"),
        ("contacts", "max_contacts"),
        ("bio_strain", "bio_strain"),
        ("energy_produced", "energy_produced"),
        ("energy_consumed", "energy_consumed"),
        ("civic_score", "civic_score"),
    )
    # The sheet's numbers for make_modified_character. Each aspect gets
    # step + (its index % 3) from every counted source: the lineage template
    # (step 1), Bergsteiger (2), Seemann (-1), the equipped helmet (1), the
    # quirk (-1) and both rows of the pump (1); the unequipped coat (2) and
    # the inactive eye (3) count nothing.
    SHEET_VALUES = {
        "max_health": 24,
        "base_protection": 20,
        "evasion": 7,
        "actions": 20,
        "minimum_roll": 9,
        # Both add half the biostrain of 10 (RB3).
        "rest_minimum_roll": 20 + 5,
        "spell_minimum_roll": 9 + 5,
        "bonus_dice": 11,
        "destiny_dice": 18,
        "rerolls": 4,
        "base_stress": 3 + 2 + 11,
        "max_stress": 28,
        "max_arcana": 8,
        "spell_points": 11,
        "languages": 11,
        "contacts": 14,
        "bio_strain": 10,
        "energy_produced": 11,
        "energy_consumed": 2,
        # No lineage field: the seven counted sources' steps, 1 + 2 - 1 + ...
        "civic_score": 4,
        "sockets_torso": 0,
        "deftness": 5,
        "strength": 6,
        "skill": 10,
        # Every counted source gives the knowledge: 1 + 2 - 1 + 1 - 1 + 1 + 1.
        "knowledge": 4 + 10,
    }

    @classmethod
    def setUpTestData(cls):
        cls.owner = User.objects.create_user("breakdown-owner")
        cls.data = make_modified_character(cls.owner)
        # Sternlos, so the civic score's sidebar opens.
        cls.data.character.extensions.add(
            Extension.objects.create(
                name_de="Sternlos", identifier="project2070", type="w"
            )
        )

    def fresh(self):
        return Character.objects.get(pk=self.data.character.pk)

    def covered_values(self, character):
        """``(name, breakdown, the value the sheet shows)`` per covered value."""
        from apps.characters.templatetags.characters_extras import (
            character_knowledge_value,
        )

        for name, prop in self.CHARACTER_VALUES:
            breakdown = getattr(character, f"{name}_breakdown")()
            yield name, breakdown, getattr(character, prop)
        yield (
            "sockets_torso",
            character.sockets_breakdown("torso"),
            character.sockets_torso,
        )
        for row in character.characterattribute_set.select_related("attribute"):
            yield row.attribute.identifier, row.breakdown(), row.value
        skill = character.characterskill_set.get()
        yield "skill", skill.breakdown(), skill.value
        knowledge = self.data.knowledge
        yield (
            "knowledge",
            character.knowledge_breakdown(knowledge),
            character_knowledge_value(character, knowledge),
        )
        # The sheet tab's knowledge row shows the same dice.
        from apps.characters.sheet_tab import sheet_knowledge

        (row,) = [r for r in sheet_knowledge(character) if r.knowledge == knowledge]
        yield "knowledge", character.knowledge_breakdown(knowledge), row.total

    def test_every_value_adds_up_to_the_number_on_the_sheet(self):
        for name, breakdown, shown in self.covered_values(self.fresh()):
            with self.subTest(name):
                self.assertEqual(
                    sum(entry.amount for entry in breakdown.entries), breakdown.total
                )
                self.assertEqual(breakdown.total, shown)
                if name in self.SHEET_VALUES:
                    self.assertEqual(shown, self.SHEET_VALUES[name])

    def test_modifiers_count_what_for_character_counts(self):
        from apps.armory.models import RiotGearModifier
        from apps.body_modifications.models import BodyModificationModifier
        from apps.horror.models import QuirkModifier
        from apps.rules.models import CHARACTER_ASPECT_CHOICES, TemplateModifier

        models = (
            TemplateModifier,
            RiotGearModifier,
            QuirkModifier,
            BodyModificationModifier,
        )
        character = self.fresh()
        for aspect, _label in CHARACTER_ASPECT_CHOICES:
            with self.subTest(aspect):
                self.assertEqual(
                    character.get_aspect_modifier(aspect),
                    sum(
                        m.objects.for_character(character).aspect_modifier_sum(aspect)
                        for m in models
                    ),
                )
        for row in character.characterattribute_set.select_related("attribute"):
            identifier = row.attribute.identifier
            with self.subTest(identifier):
                self.assertEqual(
                    row.base_value,
                    1
                    + sum(
                        m.objects.for_character(character).attribute_modifier_sum(
                            identifier
                        )
                        for m in models
                    ),
                )
        self.assertEqual(
            character.characterskill_set.get().base_value,
            sum(
                m.objects.for_character(character).skill_modifier_sum(self.data.skill)
                for m in models
            ),
        )

    def test_only_equipped_riot_gear_counts(self):
        from apps.armory.models import RiotGearModifier
        from apps.magic.models import SpellOrigin

        coat = self.data.riot_gear["Mantel"]
        origin = SpellOrigin.objects.create(name_de="Mantelzauber")
        RiotGearModifier.objects.create(
            riot_gear=coat.riot_gear,
            allows_priest_actions=True,
            unlocks_spell_origin=origin,
        )
        character = self.fresh()
        self.assertEqual(character.max_health, 24)
        self.assertNotIn(
            coat, [entry.source for entry in character.max_health_breakdown().entries]
        )
        self.assertFalse(character.is_priest)
        self.assertFalse(character.unlocked_spell_origins.exists())

        self.client.force_login(self.owner)
        self.client.post(
            reverse(
                "characters:xhr_toggle_riot_gear_equipped",
                kwargs={"pk": character.pk, "riot_gear_pk": coat.pk},
            )
        )

        character = self.fresh()
        # The coat brings 2 + 2 max health.
        self.assertEqual(character.max_health, 24 + 4)
        self.assertTrue(character.is_priest)
        self.assertEqual(list(character.unlocked_spell_origins), [origin])

    def test_two_active_rows_of_a_body_modification_count_twice(self):
        character = self.fresh()
        pumps = [
            entry.source
            for entry in character.max_health_breakdown().entries
            if entry.kind == "body_modification"
        ]
        self.assertEqual(
            pumps,
            [
                self.data.body_modifications["Herzpumpe"],
                self.data.body_modifications["Herzpumpe 2"],
            ],
        )

    def test_the_lineage_base_stress_counts(self):
        character = self.fresh()
        breakdown = character.base_stress_breakdown()
        self.assertEqual(
            [(entry.kind, entry.amount) for entry in breakdown.entries[:1]],
            [("lineage", 3)],
        )
        self.assertEqual(character.calculated_base_stress, 3 + 2 + 11)
        # Stress never drops below the whole base stress.
        character.stress = character.calculated_base_stress
        character.save(update_fields=["stress"])
        character.modify_stress("stress", "remove")
        self.assertEqual(character.stress, 3 + 2 + 11)

    def test_stress_counts_from_the_base_stress_and_stops_at_the_maximum(self):
        character = self.fresh()
        lineage = character.lineage
        # A lineage that has a base stress now: the stored stress lies below it.
        character.stress = 0
        character.save()
        base = character.calculated_base_stress
        self.assertEqual(base, 3 + 2 + 11)

        character.modify_stress("stress", "gain")
        self.assertEqual(character.stress, base + 1)

        # Gaining base stress stops at the maximum (28).
        for _click in range(30):
            character.modify_stress("base_stress", "gain")
        self.assertEqual(character.calculated_base_stress, character.max_stress)
        self.assertEqual(character.base_stress, 2 + 28 - base)
        self.assertEqual(lineage.base_base_stress, 3)

    def test_entries_name_their_sources(self):
        character = self.fresh()
        data = self.data
        lineage_template, climber, sailor = character.charactertemplate_set.order_by(
            "id"
        )
        helmet = data.riot_gear["Helm"]
        pump, second_pump = (
            data.body_modifications["Herzpumpe"],
            data.body_modifications["Herzpumpe 2"],
        )

        def rows(breakdown):
            return [
                (entry.kind, str(entry.label), entry.amount, str(entry.note))
                for entry in breakdown.entries
            ]

        max_health = character.max_health_breakdown()
        self.assertEqual(
            rows(max_health),
            [
                ("lineage", "Human", 6, ""),
                ("lineage_template", "Zwergenblut", 3, ""),
                ("template", "Bergsteiger", 4, ""),
                ("template", "Seemann", 1, ""),
                ("riot_gear", "Helm", 3, ""),
                ("quirk", "Höhenangst", 1, ""),
                ("body_modification", "Herzpumpe", 3, ""),
                ("body_modification", "Herzpumpe", 3, ""),
            ],
        )
        self.assertEqual(
            [entry.source for entry in max_health.entries],
            [
                None,
                lineage_template,
                climber,
                sailor,
                helmet,
                character.characterquirk_set.get(),
                pump,
                second_pump,
            ],
        )

        strength = character.characterattribute_set.get(
            attribute__identifier="strength"
        ).breakdown()
        self.assertEqual(strength.entries[0].kind, "base")
        self.assertEqual(strength.entries[-1].kind, "manual")
        self.assertEqual(strength.entries[-1].amount, 1)

        evasion = character.evasion_breakdown()
        self.assertEqual(evasion.entries[-1].source, helmet)
        self.assertEqual(rows(evasion)[-1], ("encumbrance", "Helm", -1, ""))
        half = [entry for entry in evasion.entries if entry.kind == "attribute"]
        self.assertEqual([entry.amount for entry in half], [3])  # (5 + 1) / 2

        skill = character.characterskill_set.get().breakdown()
        self.assertEqual(
            skill.entries[-1].source,
            character.characterattribute_set.get(attribute__identifier="strength"),
        )

        # Every counted source gives knowledge.
        self.assertEqual(
            rows(character.knowledge_breakdown(data.knowledge)),
            [
                ("lineage_template", "Zwergenblut", 1, ""),
                ("template", "Bergsteiger", 2, ""),
                ("template", "Seemann", -1, ""),
                ("riot_gear", "Helm", 1, ""),
                ("quirk", "Höhenangst", -1, ""),
                ("body_modification", "Herzpumpe", 1, ""),
                ("body_modification", "Herzpumpe", 1, ""),
                ("skill", "Klettern", 10, ""),
            ],
        )

        # A value made of nothing but a base shows that one line.
        plain = make_character(self.owner, name="Plain")
        self.assertEqual(
            rows(plain.max_health_breakdown()), [("lineage", "Human", 6, "")]
        )
        base_stress = plain.base_stress_breakdown()
        self.assertEqual((base_stress.total, len(base_stress.entries)), (0, 1))
        self.assertEqual(plain.energy_consumed_breakdown().entries, ())

    def test_adding_or_removing_a_quirk_reads_the_modifiers_again(self):
        character = self.fresh()
        self.assertEqual(character.max_health, 24)

        character.remove_quirk(self.data.quirk)
        self.assertEqual(character.max_health, 24 - 1)
        character.add_quirk(self.data.quirk)
        self.assertEqual(character.max_health, 24)

    def test_knowledge_of_every_source_adds_up_and_is_loaded_once(self):
        from apps.horror.models import QuirkModifier
        from apps.rules.models import Knowledge

        # A knowledge only the quirk gives is on the sheet, too.
        haunting = Knowledge.objects.create(name_de="Spuk")
        QuirkModifier.objects.create(
            quirk=self.data.quirk, knowledge=haunting, knowledge_modifier=2
        )
        character = self.fresh()

        self.assertEqual(
            character.knowledge_dict(),
            {self.data.knowledge: 1 + 2 - 1 + 1 - 1 + 1 + 1, haunting: 2},
        )
        with self.assertNumQueries(0):
            knowledge = next(iter(character.knowledge_dict()))
            self.assertEqual(knowledge.skill, self.data.skill)

    def sidebar(self, pk, sidebar, **kwargs):
        if kwargs:
            url = reverse(
                "characters:xhr_sidebar_knowledge",
                kwargs={"pk": pk, "sidebar_template": sidebar, **kwargs},
            )
        else:
            url = reverse(
                "characters:xhr_sidebar", kwargs={"pk": pk, "sidebar_template": sidebar}
            )
        return self.client.get(url)

    def test_value_sidebars_list_the_real_sources(self):
        from apps.characters.views.sheet import SIDEBAR_BREAKDOWNS

        character = self.fresh()
        data = self.data
        strength = character.characterattribute_set.get(
            attribute__identifier="strength"
        )
        lineage_template = character.charactertemplate_set.get(
            template=data.templates[0]
        )

        def url(pk, sidebar):
            return reverse(
                "characters:xhr_sidebar", kwargs={"pk": pk, "sidebar_template": sidebar}
            )

        # The sidebars render in the site's default language, German.
        with translation.override("de"):
            total_label = translation.gettext("Total")
            manual_label = translation.gettext("Manual adjustment")
        template_labels = [
            "Zwergenblut",
            "Bergsteiger",
            url(lineage_template.pk, "template"),
        ]
        labels = {
            "wounds": [*template_labels, "Helm", "Höhenangst"],
            "combat": [*template_labels, url(data.riot_gear["Helm"].pk, "riot_gear")],
            "biostrain": [
                "Herzpumpe",
                "Lichtauge",
                "Muskelfaser",
                url(data.body_modifications["Herzpumpe"].pk, "body_modification"),
                total_label,
            ],
        }
        sidebars = [
            (
                character.pk,
                sidebar,
                {},
                [(name, self.SHEET_VALUES[name]) for name in names],
                labels.get(sidebar, template_labels),
            )
            for sidebar, names in SIDEBAR_BREAKDOWNS.items()
        ]
        sidebars += [
            (
                strength.pk,
                "attribute",
                {},
                [("attribute", 6)],
                [*template_labels, manual_label],
            ),
            (
                data.character_skill.pk,
                "skill",
                {},
                [("skill", 10)],
                ["Strength", url(strength.pk, "attribute")],
            ),
            (
                character.pk,
                "knowledge",
                {"knowledge_pk": data.knowledge.pk},
                [("knowledge", 14)],
                ["Klettern", url(data.character_skill.pk, "skill")],
            ),
        ]
        viewer = User.objects.create_user("breakdown-viewer")
        for user in (self.owner, viewer):
            self.client.force_login(user)
            for pk, sidebar, kwargs, totals, texts in sidebars:
                with self.subTest(sidebar, user=user.username):
                    response = self.sidebar(pk, sidebar, **kwargs)
                    self.assertEqual(response.status_code, 200)
                    for name, value in totals:
                        self.assertEqual(
                            response.context[f"{name}_breakdown"].total, value, name
                        )
                    for text in texts:
                        self.assertContains(response, text)

    def test_sidebars_of_a_plain_character_show_one_line_or_none(self):
        plain = make_character(self.owner, name="Plain")
        self.client.force_login(self.owner)

        wounds = self.sidebar(plain.pk, "wounds")
        self.assertContains(wounds, "sidebar-breakdown-single", count=1)
        self.assertNotContains(wounds, "sidebar-breakdown-list")
        # Base stress and maximum: one lineage line each in the shared card.
        horror = self.sidebar(plain.pk, "horror")
        blocks = self.breakdown_blocks(horror)
        for name, amount in (("base_stress", 0), ("max_stress", 10)):
            with self.subTest(name):
                self.assertEqual(
                    [
                        (entry.kind, entry.amount)
                        for entry in horror.context[f"{name}_breakdown"].entries
                    ],
                    [("lineage", amount)],
                )
                self.assertIn("Human", blocks[name])
                self.assertEqual(blocks[name].split()[-1], str(amount))
        biostrain = self.sidebar(plain.pk, "biostrain")
        self.assertEqual(biostrain.context["energy_consumed_breakdown"].entries, ())
        with translation.override("de"):
            nothing = translation.gettext("Nothing changes this value.")
        self.assertContains(biostrain, nothing, count=1)
        self.assertNotContains(biostrain, "sidebar-breakdown-total")
        # Without attributes evasion has no breakdown, and the sidebar still opens.
        combat = self.sidebar(plain.pk, "combat")
        self.assertEqual(combat.status_code, 200)
        self.assertIsNone(combat.context["evasion_breakdown"])

    @staticmethod
    def breakdown_blocks(response):
        """The text of each element with ``data-breakdown``: a value's section
        or its line in the shared card, by breakdown name."""
        from html.parser import HTMLParser

        class Blocks(HTMLParser):
            def __init__(self):
                super().__init__()
                self.stack = []
                self.blocks = {}

            def handle_starttag(self, tag, attrs):
                name = dict(attrs).get("data-breakdown")
                self.stack.append((tag, name))
                if name:
                    self.blocks[name] = []

            def handle_endtag(self, tag):
                while self.stack and self.stack.pop()[0] != tag:
                    pass

            def handle_data(self, data):
                for _tag, name in self.stack:
                    if name:
                        self.blocks[name].append(data)

        parser = Blocks()
        parser.feed(response.content.decode())
        return {
            name: " ".join("".join(texts).split())
            for name, texts in parser.blocks.items()
        }

    def test_each_section_shows_its_own_breakdown(self):
        """A value's section or line names the value and ends with its total,
        so a section that included another value's breakdown would fail."""
        from apps.characters.templatetags.characters_extras import signed_amount
        from apps.characters.views.sheet import BREAKDOWN_TITLES, SIDEBAR_BREAKDOWNS

        self.client.force_login(self.owner)
        for sidebar in ("combat", "dice", "horror", "magic", "biostrain"):
            response = self.sidebar(self.data.character.pk, sidebar)
            blocks = self.breakdown_blocks(response)
            for name in SIDEBAR_BREAKDOWNS[sidebar]:
                with self.subTest(sidebar, value=name):
                    text = blocks[name]
                    label, title = BREAKDOWN_TITLES[name]
                    self.assertTrue(str(label) in text or str(title) in text, text)
                    self.assertEqual(
                        text.split()[-1],
                        signed_amount(self.SHEET_VALUES[name], True),
                        text,
                    )

    @staticmethod
    def breakdown_folds(response):
        """The folds (``details[data-breakdown-fold]``) of a sidebar as dicts
        (name, open, group, summary text), and the ledger lists and total lines
        outside a fold."""
        from html.parser import HTMLParser

        class Folds(HTMLParser):
            def __init__(self):
                super().__init__()
                self.stack = []
                self.folds = []
                self.unfolded = []
                self.summary = None

            def handle_starttag(self, tag, attrs):
                attrs = dict(attrs)
                classes = (attrs.get("class") or "").split()
                fold = tag == "details" and "data-breakdown-fold" in attrs
                # A ledger's list of sources (combat's "At a glance" is a <ul>
                # of facts) or its total.
                ledger = (
                    tag == "ol" and "sidebar-breakdown-list" in classes
                ) or "sidebar-breakdown-total" in classes
                self.stack.append((tag, fold))
                if fold:
                    self.folds.append(
                        {
                            "name": attrs.get("data-breakdown"),
                            "key": attrs.get("data-breakdown-fold"),
                            "open": "open" in attrs,
                            "group": False,
                            "summary": [],
                        }
                    )
                elif tag == "summary" and self.folds and self.stack[-2][1]:
                    self.summary = self.folds[-1]
                    self.summary["group"] = "is-group" in classes
                elif ledger and not any(is_fold for _tag, is_fold in self.stack):
                    self.unfolded.append(tag)

            def handle_endtag(self, tag):
                if tag == "summary":
                    self.summary = None
                while self.stack and self.stack.pop()[0] != tag:
                    pass

            def handle_data(self, data):
                if self.summary is not None:
                    self.summary["summary"].append(data)

        parser = Folds()
        parser.feed(response.content.decode())
        for fold in parser.folds:
            fold["summary"] = " ".join("".join(fold["summary"]).split())
        return parser.folds, parser.unfolded

    def test_every_ledger_is_folded_and_its_summary_shows_the_total(self):
        """Each sidebar's ledgers sit in closed folds, each with the name it is
        remembered by, and a value's fold names it and ends with its total;
        a value with one line or none needs no fold."""
        from apps.characters.templatetags.characters_extras import signed_amount
        from apps.characters.views.sheet import SIDEBAR_BREAKDOWNS

        character = self.fresh()
        strength = character.characterattribute_set.get(
            attribute__identifier="strength"
        )
        sidebars = [
            (character.pk, sidebar, {}, names)
            for sidebar, names in SIDEBAR_BREAKDOWNS.items()
        ] + [
            (strength.pk, "attribute", {}, ("attribute",)),
            (self.data.character_skill.pk, "skill", {}, ("skill",)),
            (
                character.pk,
                "knowledge",
                {"knowledge_pk": self.data.knowledge.pk},
                ("knowledge",),
            ),
        ]
        self.client.force_login(self.owner)
        for pk, sidebar, kwargs, names in sidebars:
            with self.subTest(sidebar):
                response = self.sidebar(pk, sidebar, **kwargs)
                folds, unfolded = self.breakdown_folds(response)
                self.assertTrue(folds)
                self.assertEqual(unfolded, [])
                self.assertFalse([fold for fold in folds if fold["open"]])
                self.assertTrue(all(fold["key"] for fold in folds), folds)
                # A sidebar with several values names each fold by its value.
                items = {
                    item.name: item
                    for key in ("breakdown_items", "socket_items")
                    for item in response.context.get(key, ())
                }
                for fold in folds:
                    if fold["group"]:
                        continue
                    if fold["name"]:
                        item = items[fold["name"]]
                        total, title = item.breakdown.total, item.title
                    else:
                        total = response.context[f"{names[0]}_breakdown"].total
                        title = None
                    self.assertEqual(
                        fold["summary"].split()[-1], signed_amount(total, True)
                    )
                    if title:
                        self.assertIn(str(title), fold["summary"])

    def test_biostrain_sidebar_lists_the_free_sockets(self):
        viewer = User.objects.create_user("sockets-viewer")
        for user in (self.owner, viewer):
            self.client.force_login(user)
            with self.subTest(user=user.username):
                response = self.sidebar(self.data.character.pk, "biostrain")
                items = {item.name: item for item in response.context["socket_items"]}
                torso = items["sockets_torso"]
                self.assertEqual(
                    torso.breakdown.total, self.SHEET_VALUES["sockets_torso"]
                )
                self.assertEqual(torso.breakdown.total, self.fresh().sockets_torso)
                text = self.breakdown_blocks(response)["sockets_torso"]
                self.assertIn(str(torso.label), text)
                self.assertEqual(text.split()[-1], str(torso.breakdown.total))

    def test_knowledge_sidebar_of_an_unknown_knowledge_is_not_found(self):
        self.client.force_login(self.owner)
        response = self.sidebar(
            self.data.character.pk, "knowledge", knowledge_pk=999999
        )
        self.assertEqual(response.status_code, 404)

    def test_status_bar_combat_box_shows_evasion_and_opens_the_combat_sidebar(self):
        self.client.force_login(self.owner)
        response = self.client.get(
            reverse(
                "characters:xhr_detail_fragment",
                kwargs={"pk": self.data.character.pk, "fragment_template": "status"},
            )
        )
        combat = re.search(
            r"<button[^>]*character-vital-combat.*?</button>",
            response.content.decode(),
            re.DOTALL,
        ).group(0)
        self.assertIn(
            reverse(
                "characters:xhr_sidebar",
                kwargs={"pk": self.data.character.pk, "sidebar_template": "combat"},
            ),
            combat,
        )
        numbers = re.findall(
            r'character-vital-number"><span class="color-[a-z0-9]+">(-?\d+)', combat
        )
        self.assertEqual(
            numbers[:3],
            [
                str(self.SHEET_VALUES[name])
                for name in ("evasion", "actions", "minimum_roll")
            ],
        )

    def test_dice_sidebar_offers_a_custom_roll_to_its_editors(self):
        viewer = User.objects.create_user("custom-roll-viewer")
        for user, expected in ((self.owner, True), (viewer, False)):
            self.client.force_login(user)
            with self.subTest(user=user.username):
                html = self.sidebar(self.data.character.pk, "dice").content.decode()
                button = re.search(r"<button[^>]*data-custom-roll-button[^>]*>", html)
                self.assertEqual(button is not None, expected)
                if expected:
                    tag = button.group(0)
                    self.assertIn("dice-roll", tag)
                    self.assertIn('data-dice-roll="5d6"', tag)
                    self.assertIn('data-dice-header="5d6"', tag)
                    self.assertIn(
                        f'data-dice-character="{self.data.character.pk}"', tag
                    )
                    self.assertIn('data-custom-roll-pick="12"', html)

    def test_stress_sidebar_hero_shows_the_calculated_base_stress(self):
        character = self.fresh()
        self.assertNotEqual(character.base_stress, character.calculated_base_stress)
        self.client.force_login(self.owner)
        html = self.sidebar(character.pk, "horror").content.decode()
        hero = re.search(
            r'<div class="sidebar-hero">.*?</div>\s*</div>\s*</div>', html, re.DOTALL
        ).group(0)
        figures = re.findall(r'sidebar-figure-value">(\d+)', hero)
        self.assertEqual(figures[-1], str(character.calculated_base_stress))
        # The stepper still changes the part gained in play and shows it.
        self.assertIn(
            f'<span class="sidebar-stepper-value">{character.base_stress}</span>', html
        )

    def test_biostrain_sidebar_skips_a_socket_location_without_a_lineage_field(self):
        from apps.body_modifications.models import SocketLocation

        SocketLocation.objects.create(name_de="Schwanz", identifier="tail")
        self.client.force_login(self.owner)
        response = self.sidebar(self.data.character.pk, "biostrain")
        self.assertEqual(response.status_code, 200)
        names = [item.name for item in response.context["socket_items"]]
        self.assertIn("sockets_torso", names)
        self.assertNotIn("sockets_tail", names)

    def test_knowledge_sidebar_without_the_skill(self):
        from apps.rules.models import Knowledge, Skill, TemplateModifier

        lore = Knowledge.objects.create(name_de="Sagen")
        rare_skill = Skill.objects.create(
            name_de="Schmieden",
            kind="p",
            reference_attribute_1=self.data.attributes["strength"],
        )
        smithing = Knowledge.objects.create(name_de="Runen", skill=rare_skill)
        for knowledge in (lore, smithing):
            TemplateModifier.objects.create(
                template=self.data.templates[1],
                knowledge=knowledge,
                knowledge_modifier=2,
            )
        viewer = User.objects.create_user("knowledge-viewer")
        for user in (self.owner, viewer):
            self.client.force_login(user)
            for knowledge in (lore, smithing):
                with self.subTest(knowledge.name_de, user=user.username):
                    response = self.sidebar(
                        self.data.character.pk, "knowledge", knowledge_pk=knowledge.pk
                    )
                    self.assertEqual(response.status_code, 200)
                    self.assertEqual(response.context["knowledge_breakdown"].total, 2)
                    if user == self.owner:
                        self.assertContains(response, 'data-dice-roll="2d6"')


@skipUnless(shutil.which("node"), "node is not installed")
class CharacterScriptTests(SimpleTestCase):
    def test_every_script_test_passes(self):
        """The node tests of this app's scripts (js_tests/test_*.mjs), such as
        static/js/breakdown_fold.js; a new file is picked up by its name."""
        scripts = sorted((Path(__file__).parent / "js_tests").glob("test_*.mjs"))
        self.assertTrue(scripts, "no js_tests/test_*.mjs found")
        for script in scripts:
            with self.subTest(script=script.name):
                result = subprocess.run(
                    [shutil.which("node"), "--test", str(script)],
                    capture_output=True,
                    text=True,
                    timeout=60,
                )
                self.assertEqual(result.returncode, 0, result.stderr or result.stdout)


class CharacterValueQueryTests(TestCase):
    """The status bar and the combat sidebar read each row once per request,
    and what they cache is fresh after the writes that change it."""

    # Queries of one request for make_modified_character with a protecting
    # helmet, as a logged-in owner (session and user included). With modifiers
    # of body modifications, the ledger reads every body modification row once
    # for their power (BM2).
    # One of them reads the extensions (the civic score tile for Sternlos).
    STATUS_FRAGMENT_QUERIES = 16
    COMBAT_SIDEBAR_QUERIES = 14

    @classmethod
    def setUpTestData(cls):
        from apps.armory.models import ProtectionType, RiotGearProtection

        cls.owner = User.objects.create_user("value-query-owner")
        cls.data = make_modified_character(cls.owner)
        cls.data.character.extensions.add(
            Extension.objects.create(name_de="Epoch", identifier="vq-epoch", type="e")
        )
        cls.types = [
            ProtectionType.objects.create(name_de=f"Schutz {n}", ordering=n)
            for n in range(4)
        ]
        cls.helmet = cls.data.riot_gear["Helm"]
        RiotGearProtection.objects.create(
            riot_gear=cls.helmet.riot_gear, protection_type=cls.types[0], value=2
        )

    def setUp(self):
        self.client.force_login(self.owner)

    def fresh(self):
        return Character.objects.get(pk=self.data.character.pk)

    def count(self, url):
        with CaptureQueriesContext(connection) as queries:
            self.assertEqual(self.client.get(url).status_code, 200)
        return len(queries)

    def test_status_fragment_and_combat_sidebar_queries_stay_pinned(self):
        from apps.armory.models import RiotGearProtection

        pk = self.data.character.pk
        status = reverse(
            "characters:xhr_detail_fragment",
            kwargs={"pk": pk, "fragment_template": "status"},
        )
        combat = reverse(
            "characters:xhr_sidebar", kwargs={"pk": pk, "sidebar_template": "combat"}
        )
        self.assertEqual(self.count(status), self.STATUS_FRAGMENT_QUERIES)
        self.assertEqual(self.count(combat), self.COMBAT_SIDEBAR_QUERIES)

        # More protections of the equipped riot gear cost nothing more.
        for protection_type in self.types[1:]:
            RiotGearProtection.objects.create(
                riot_gear=self.helmet.riot_gear, protection_type=protection_type
            )
        self.assertEqual(self.count(status), self.STATUS_FRAGMENT_QUERIES)
        self.assertEqual(self.count(combat), self.COMBAT_SIDEBAR_QUERIES)

    def test_many_protection_tokens_are_counted_per_kind(self):
        from django.template import Context

        from apps.armory.models import RiotGearProtection
        from apps.characters.templatetags.characters_extras import protection_display
        from apps.characters.views.counters import CharacterSpendProtectionView

        coat = self.data.riot_gear["Mantel"]
        coat.is_equipped = True
        coat.save()
        for protection_type, value in ((self.types[1], 4), (self.types[0], 3)):
            RiotGearProtection.objects.create(
                riot_gear=coat.riot_gear, protection_type=protection_type, value=value
            )
        request = RequestFactory().post("/")
        request.user = self.owner
        CharacterSpendProtectionView().edit(
            request,
            self.fresh(),
            protection_type_pk=self.types[0].pk,
            riot_gear_pk=self.helmet.riot_gear_id,
        )
        character = self.fresh()
        base = character.base_protection
        self.assertGreater(base, 0)
        tokens = base + 2 + 3 + 4

        def counts(count_beyond):
            context = protection_display(Context(), character, count_beyond)
            return context["protection_counts"]

        # The helmet's and the coat's kind 0 are one kind, in the kinds' order.
        self.assertEqual(
            counts(tokens - 1),
            {
                "base": base,
                "kinds": [
                    {"type": self.types[0], "available": 4, "used": 1},
                    {"type": self.types[1], "available": 4, "used": 0},
                ],
            },
        )
        # Up to the limit, and without one (the PDF card), every token shows.
        self.assertIsNone(counts(tokens))
        self.assertIsNone(counts(None))

    def test_cached_values_are_fresh_after_the_writes_of_a_request(self):
        from apps.characters.views.counters import (
            CharacterRestoreAllProtectionView,
            CharacterSpendProtectionView,
        )
        from apps.characters.views.gear import XhrToggleRiotGearEquippedView

        request = RequestFactory().post("/")
        request.user = self.owner
        character = self.fresh()

        def shields():
            return [
                (total["available_protection"], total["used_protection"])
                for total in character.total_protection_available
            ]

        self.assertEqual(shields(), [(2, 0)])
        # Read twice, from the rows loaded once.
        with self.assertNumQueries(0):
            self.assertEqual(shields(), [(2, 0)])
        CharacterSpendProtectionView().edit(
            request,
            character,
            protection_type_pk=self.types[0].pk,
            riot_gear_pk=self.helmet.riot_gear_id,
        )
        self.assertEqual(shields(), [(1, 1)])
        CharacterRestoreAllProtectionView().edit(request, character)
        self.assertEqual(shields(), [(2, 0)])

        # Equipping the coat brings its modifiers and encumbrance.
        self.assertEqual((character.max_health, character.total_encumbrance), (24, 1))
        XhrToggleRiotGearEquippedView().edit(
            request, character, riot_gear_pk=self.data.riot_gear["Mantel"].pk
        )
        self.assertEqual(
            (character.max_health, character.total_encumbrance), (24 + 4, 1 + 2)
        )

        # A write through another object: a full reload reads it, loading
        # single fields keeps the rows.
        Character.objects.get(pk=character.pk).remove_quirk(self.data.quirk)
        self.assertEqual(character.max_health, 24 + 4)
        character.refresh_from_db(fields=["health"])
        with self.assertNumQueries(0):
            self.assertEqual(character.max_health, 24 + 4)
        character.refresh_from_db()
        self.assertEqual(character.max_health, 24 + 4 - 1)

        # Damage and healing change the wounds against the cached maximum.
        character.health = character.max_health
        character.save(update_fields=["health"])
        character.modify_health("wound")
        self.assertEqual(character.wounds_taken, 1)
        character.modify_health("heal")
        self.assertEqual(character.wounds_taken, 0)


class CharacterStoryFragmentTests(TestCase):
    """The background tab invites owners to fill in an empty character."""

    def setUp(self):
        self.owner = User.objects.create_user("story-owner")
        self.stranger = User.objects.create_user("story-stranger")
        self.character = make_character(self.owner)

    def get_description(self, user):
        self.client.force_login(user)
        return self.client.get(
            reverse(
                "characters:xhr_detail_fragment",
                kwargs={"pk": self.character.pk, "fragment_template": "description"},
            )
        )

    def test_viewer_sees_no_story_hooks(self):
        response = self.get_description(self.stranger)

        self.assertNotContains(response, 'class="story-hooks"')
        self.assertContains(response, "story-empty")

    def test_description_replaces_story_hooks(self):
        self.character.description = "Born under a red moon."
        self.character.save()

        response = self.get_description(self.owner)

        self.assertNotContains(response, 'class="story-hooks"')
        self.assertContains(response, "Born under a red moon.")

    def test_open_contact_slots_fill_up_to_the_maximum(self):
        self.character.contact_set.create(name="Informant")

        with patch.object(
            Character, "max_contacts", new_callable=PropertyMock, return_value=3
        ):
            response = self.get_description(self.owner)

        add_contact_url = reverse(
            "characters:xhr_contact", kwargs={"pk": self.character.pk}
        )
        self.assertContains(response, f'data-modal-url="{add_contact_url}"', count=2)

    def test_an_npc_has_no_contact_limit_but_a_player_character_has(self):
        from apps.knowledge.tests.utils import create_campaign, create_plot

        campaign = create_campaign("Contact saga", gm=self.owner)
        plot = create_plot("Contact plot", self.owner, campaign=campaign)
        npc = make_character(self.owner, name="Contact NPC", plot=plot)
        pregen = make_character(
            self.owner, name="Contact pregen", plot=plot, is_pregen=True
        )
        self.assertEqual(
            [c.has_contact_limit for c in (self.character, npc, pregen)],
            [True, False, True],
        )
        self.client.force_login(self.owner)
        for character, limited in ((self.character, True), (npc, False)):
            character.contact_set.create(name="Informant")
            with self.subTest(limited=limited):
                with patch.object(
                    Character, "max_contacts", new_callable=PropertyMock, return_value=1
                ):
                    response = self.client.get(
                        reverse(
                            "characters:xhr_detail_fragment",
                            kwargs={
                                "pk": character.pk,
                                "fragment_template": "description",
                            },
                        )
                    )
                add_contact_url = reverse(
                    "characters:xhr_contact", kwargs={"pk": character.pk}
                )
                # Full at 1 of 1: a PC has no open slot left, an NPC always one.
                self.assertContains(
                    response,
                    f'data-modal-url="{add_contact_url}"',
                    count=0 if limited else 1,
                )
                self.assertEqual(b">1/1</button>" in response.content, limited)
                self.assertEqual(
                    b'<span class="story-slot-count">1</span>' in response.content,
                    not limited,
                )


class CharacterReputationTests(TestCase):
    """Reputation is awarded from the sidebar and logged as a chronicle."""

    def setUp(self):
        self.owner = User.objects.create_user("reputation-owner")
        self.stranger = User.objects.create_user("reputation-stranger")
        self.character = make_character(self.owner, reputation=10)
        self.url = reverse(
            "characters:xhr_modify_reputation", kwargs={"pk": self.character.pk}
        )

    def test_awards_add_or_correct_reputation_and_log_the_reason(self):
        self.client.force_login(self.owner)

        response = self.client.post(
            self.url, {"amount": "3", "reason": "Saved the mill"}
        )

        self.assertEqual(response.status_code, 302)
        self.character.refresh_from_db()
        self.assertEqual(self.character.reputation, 13)
        award = self.character.reputation_awards.get()
        self.assertEqual(
            (award.amount, award.reason, award.awarded_by),
            (3, "Saved the mill", self.owner),
        )

        self.client.post(self.url, {"amount": "-2"})

        self.character.refresh_from_db()
        self.assertEqual(self.character.reputation, 11)
        self.assertEqual(
            self.character.reputation_awards.order_by("pk").last().amount, -2
        )

    def test_invalid_or_zero_amount_changes_nothing(self):
        self.client.force_login(self.stranger)
        self.assertEqual(self.client.post(self.url, {"amount": "5"}).status_code, 403)
        self.client.force_login(self.owner)

        self.client.post(self.url, {"amount": "lots"})
        self.client.post(self.url, {"amount": "0"})

        self.character.refresh_from_db()
        self.assertEqual(self.character.reputation, 10)
        self.assertFalse(self.character.reputation_awards.exists())

    def test_sidebar_lists_the_chronicle(self):
        self.character.award_reputation(2, "Found the lost relic", self.owner)
        self.client.force_login(self.owner)

        response = self.client.get(
            reverse(
                "characters:xhr_sidebar",
                kwargs={"pk": self.character.pk, "sidebar_template": "reputation"},
            )
        )

        self.assertContains(response, "Found the lost relic")
        self.assertContains(response, 'name="amount"')

    def test_status_band_highlights_unspent_reputation_for_the_owner(self):
        self.client.force_login(self.owner)
        url = reverse(
            "characters:xhr_detail_fragment",
            kwargs={"pk": self.character.pk, "fragment_template": "status"},
        )

        with patch.object(
            Character, "reputation_available", new_callable=PropertyMock, return_value=4
        ):
            owner_response = self.client.get(url)
            self.client.force_login(self.stranger)
            stranger_response = self.client.get(url)

        self.assertContains(owner_response, "has-unspent")
        self.assertNotContains(stranger_response, "has-unspent")
        self.assertContains(stranger_response, "character-vital-reputation")


class TemplateRemovalTests(TestCase):
    """The sheet removes a template only after a modal says what goes with it."""

    @classmethod
    def setUpTestData(cls):
        from apps.magic.models import BaseSpell, SpellOrigin, SpellType, SpellVariant
        from apps.rules.models import TemplateModifier

        cls.owner = User.objects.create_user("removal-owner")
        cls.viewer = User.objects.create_user("removal-viewer")
        cls.character = make_character(cls.owner, reputation=10)
        world = Extension.objects.create(
            name_de="World", identifier="removal-world", type="w"
        )
        cls.character.extensions.add(world)
        calling = TemplateCategory.objects.create(name_de="Berufung")
        lineage_category = TemplateCategory.objects.create(
            name_de="Abstammung", allow_for_reputation=False
        )

        def template(name, cost, category=calling):
            obj = Template.objects.create(name_de=name, category=category, cost=cost)
            obj.extensions.add(world)
            return obj

        cls.initiation = template("Arkane Initiation", 4)
        cls.origin = SpellOrigin.objects.create(name_de="Arkan")
        for fields in (
            {"allows_priest_actions": True},
            {"unlocks_spell_origin": cls.origin},
            {"aspect": "base_spell_points", "aspect_modifier": 3},
        ):
            TemplateModifier.objects.create(template=cls.initiation, **fields)
        sailor = template("Seemann", 1)
        cls.lineage_template = template("Zwergenblut", 0, lineage_category)
        # In a category that is otherwise offered.
        variant = template("Tiefzwerg", 0)
        for obj in (cls.lineage_template, variant):
            obj.variant_of = cls.character.lineage
            obj.save()
        # A variant of another lineage is a template like any other.
        foreign = template("Elfenblut", 0, lineage_category)
        foreign.variant_of = Lineage.objects.create(name_de="Elf")
        foreign.save()
        curse = template("Fluch", -2)
        master = template("Meister der Runen", 1)
        cls.rows = {
            name: cls.character.charactertemplate_set.create(template=obj)
            for name, obj in (
                ("initiation", cls.initiation),
                ("sailor", sailor),
                ("sailor again", sailor),
                ("lineage", cls.lineage_template),
                ("lineage again", cls.lineage_template),
                ("variant", variant),
                ("foreign variant", foreign),
                ("curse", curse),
                ("master", master),
            )
        }
        spell_type = SpellType.objects.create(
            name_de="Hexerei",
            reference_attribute=Attribute.objects.create(
                name_de="Geist", identifier="removal-mind", kind="per"
            ),
        )
        spell = BaseSpell.objects.create(
            name_de="Feuerball",
            type=spell_type,
            variant=SpellVariant.objects.create(name_de="Angriff"),
            origin=cls.origin,
            spell_point_cost=2,
        )
        cls.character.characterspell_set.create(spell=spell)
        cls.other_row = make_character(cls.owner).charactertemplate_set.create(
            template=sailor
        )

    def modal_url(self, row, character=None):
        return reverse(
            "characters:xhr_remove_template",
            kwargs={
                "pk": (character or self.character).pk,
                "character_template_pk": row.pk,
            },
        )

    def delete_url(self, row):
        url = reverse(
            "characters:xhr_character_objects",
            kwargs={"pk": self.character.pk, "object_type": "template"},
        )
        return f"{url}?object_id={row.pk}"

    def test_the_removal_names_what_goes_with_the_template(self):
        from apps.characters.template_removal import TemplateRemoval

        request = RequestFactory().get("/")
        request.world = None
        request.user = self.owner
        # 4 + 1 + 1 + 0 - 2 + 1 of the 10 are spent.
        expected = {
            "initiation": {
                "reputation_after": 9,
                "stops_being_priest": True,
                "spell_points_short": True,
                "lost": [(self.origin, ["Feuerball"])],
            },
            "sailor": {"reputation_after": 6, "copies": 2},
            "foreign variant": {"can_add_again": False},
            "curse": {"reputation_after": 3},
        }
        defaults = {
            "reputation_before": 5,
            "reputation_after": 5,
            "can_add_again": True,
            "copies": 1,
            "stops_being_priest": False,
            "spell_points_short": False,
            "lost": [],
        }
        for name, values in expected.items():
            with self.subTest(name):
                character = Character.objects.get(pk=self.character.pk)
                row = character.charactertemplate_set.get(pk=self.rows[name].pk)
                removal = TemplateRemoval.of(request, row)
                self.assertEqual(
                    {
                        "reputation_before": removal.reputation_before,
                        "reputation_after": removal.reputation_after,
                        "can_add_again": removal.can_add_again,
                        "copies": removal.copies,
                        "stops_being_priest": removal.stops_being_priest,
                        "spell_points_short": removal.spell_points_short,
                        "lost": [
                            (lost.origin, lost.spell_names)
                            for lost in removal.lost_spell_origins
                        ],
                    },
                    defaults | values,
                )
                self.assertEqual(removal.has_warnings, name != "curse")

    def test_warnings_need_a_change_the_removal_makes(self):
        from apps.characters.template_removal import TemplateRemoval
        from apps.rules.models import TemplateModifier

        request = RequestFactory().get("/")
        request.world = None
        request.user = self.owner

        def removal(name):
            character = Character.objects.get(pk=self.character.pk)
            row = character.charactertemplate_set.get(pk=self.rows[name].pk)
            return TemplateRemoval.of(request, row)

        # The templates cost 5. Each case: the reputation, the row removed, and
        # whether the available reputation crosses zero or sinks further below it.
        for reputation, name, expected in (
            (-5, "sailor", (False, False)),  # -10 to -9
            (6, "curse", (True, False)),  # 1 to -1
            (4, "curse", (False, True)),  # -1 to -3
        ):
            with self.subTest(reputation=reputation, name=name):
                Character.objects.filter(pk=self.character.pk).update(
                    reputation=reputation
                )
                result = removal(name)
                self.assertEqual(
                    (result.reputation_crosses_zero, result.reputation_sinks_further),
                    expected,
                )

        # With a second template that allows priest actions and unlocks the
        # origin, removing the first one takes neither.
        second = self.rows["master"].template
        TemplateModifier.objects.create(template=second, allows_priest_actions=True)
        TemplateModifier.objects.create(
            template=second, unlocks_spell_origin=self.origin
        )
        with self.subTest("second source"):
            result = removal("initiation")
            self.assertEqual(
                (result.stops_being_priest, result.lost_spell_origins), (False, [])
            )

    def test_nobody_removes_the_variant(self):

        remove_url = reverse(
            "characters:xhr_constructed_remove_template",
            kwargs={"pk": self.character.pk},
        )
        sidebar = reverse(
            "characters:xhr_sidebar",
            kwargs={"pk": self.rows["variant"].pk, "sidebar_template": "template"},
        )
        rows = self.character.charactertemplate_set
        count = rows.count()
        self.client.force_login(self.owner)
        for superuser in (False, True):
            User.objects.filter(pk=self.owner.pk).update(is_superuser=superuser)
            self.assertNotContains(self.client.get(sidebar), "data-modal-url")
            for name in ("lineage", "lineage again", "variant"):
                row = self.rows[name]
                with self.subTest(superuser=superuser, name=name):
                    for response in (
                        self.client.get(self.modal_url(row)),
                        self.client.delete(self.delete_url(row)),
                        self.client.post(remove_url, {"template_id": row.template_id}),
                    ):
                        self.assertEqual(response.status_code, 403)
        self.assertEqual(rows.count(), count)

        # Also as the only one, which every older character has.
        only = make_character(self.owner)
        only.lineage = self.character.lineage
        only.save()
        only.charactertemplate_set.create(template=self.lineage_template)
        with self.assertRaises(PermissionDenied):
            only.remove_template(self.lineage_template)
        self.assertEqual(only.variant, self.lineage_template)

        # The one of another lineage goes.
        row = self.rows["foreign variant"]
        self.assertEqual(self.client.delete(self.delete_url(row)).status_code, 200)
        self.assertFalse(rows.filter(pk=row.pk).exists())

    def test_modal_is_for_editors_of_the_character_only(self):
        row = self.rows["initiation"]
        self.client.force_login(self.viewer)
        self.assertEqual(self.client.get(self.modal_url(row)).status_code, 403)

        self.client.force_login(self.owner)
        # A row of another character is not found through this one.
        response = self.client.get(self.modal_url(self.other_row))
        self.assertEqual(response.status_code, 404)

        response = self.client.get(self.modal_url(row))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["removal"].character_template, row)
        with translation.override("de"):
            statement = translation.gettext(
                "Characters keep their templates as they develop. Removing one is "
                "an exception, for example to correct a mistake or because the "
                "group agreed on it at the table."
            )
        self.assertContains(response, "Arkane Initiation")
        self.assertContains(response, statement)
        self.assertContains(response, 'class="modifier-list"')
        self.assertContains(
            response, f'data-action-trigger-url="{self.delete_url(row)}"'
        )
        self.assertContains(response, 'data-action-trigger-method="DELETE"')
        # Its modifiers reach every value: all fragments refresh, status bar too.
        self.assertContains(
            response,
            'data-action-trigger-event-after="refresh-fragments,sidebar-right-hide,'
            'modal-hide"',
        )

    def test_sidebar_asks_first_and_the_endpoint_removes_one_row(self):
        row = self.rows["sailor"]
        self.client.force_login(self.owner)

        sidebar = self.client.get(
            reverse(
                "characters:xhr_sidebar",
                kwargs={"pk": row.pk, "sidebar_template": "template"},
            )
        )

        self.assertContains(sidebar, f'data-modal-url="{self.modal_url(row)}"')
        self.assertNotContains(sidebar, "data-action-trigger-method")

        self.client.force_login(self.viewer)
        self.assertEqual(self.client.delete(self.delete_url(row)).status_code, 403)
        self.client.force_login(self.owner)
        response = self.client.delete(self.delete_url(row))

        self.assertJSONEqual(response.content, {"status": "ok"})
        templates = self.character.charactertemplate_set
        self.assertFalse(templates.filter(pk=row.pk).exists())
        self.assertTrue(templates.filter(pk=self.rows["sailor again"].pk).exists())
        self.assertEqual(
            Character.objects.get(pk=self.character.pk).reputation_available, 6
        )


class CharacterDetailTabsTests(TestCase):
    """The detail page groups module fragments into tabs shown only when enabled."""

    def setUp(self):
        self.owner = User.objects.create_user("tabs-owner")
        self.character = make_character(self.owner)
        self.character.extensions.add(
            Extension.objects.create(name_de="Epoch", identifier="tabs-epoch", type="e")
        )
        self.url = reverse("characters:detail", kwargs={"slug": self.character.slug})
        self.client.force_login(self.owner)

    def fragment_url(self, name):
        return reverse(
            "characters:xhr_detail_fragment",
            kwargs={"pk": self.character.pk, "fragment_template": name},
        )

    def enable(self, *identifiers):
        for identifier in identifiers:
            self.character.extensions.add(
                Extension.objects.create(name_de=identifier, identifier=identifier)
            )

    def test_horror_alone_fills_the_body_and_mind_tab(self):
        self.enable("horror")

        response = self.client.get(self.url)

        self.assertContains(response, 'id="v-body-mind"')
        self.assertContains(response, self.fragment_url("horror"))
        self.assertNotContains(response, self.fragment_url("body_modifications"))

    def test_body_modifications_and_horror_share_one_tab(self):
        self.enable("bodymod", "horror")

        response = self.client.get(self.url)

        self.assertContains(response, 'id="tab-body-mind"', count=1)
        self.assertContains(response, self.fragment_url("body_modifications"))
        self.assertContains(response, self.fragment_url("horror"))

    def test_body_modifications_need_bodymod_to_be_added(self):
        from apps.body_modifications.models import (
            BodyModification,
            BodyModificationSocketLocation,
            BodyModificationType,
            SocketLocation,
        )

        torso = SocketLocation.objects.create(name_de="Torso", identifier="torso")
        eye = BodyModification.objects.create(
            name_de="Kunstauge",
            type=BodyModificationType.objects.create(name_de="Implantat"),
            price=0,
        )
        eye.extensions.add(*self.character.extensions.all())
        BodyModificationSocketLocation.objects.create(
            body_modification=eye, socket_location=torso, socket_amount=1
        )
        picker = reverse(
            "characters:xhr_character_objects",
            kwargs={"pk": self.character.pk, "object_type": "body_modification"},
        )
        fragment = self.fragment_url("body_modifications")
        add = {"object_id": eye.pk, "socket_location_pk": torso.pk}

        # Without bodymod: no tab, no picker, no add.
        self.assertNotContains(self.client.get(self.url), fragment)
        self.assertEqual(self.client.get(picker).status_code, 404)
        self.assertEqual(self.client.post(picker, add).status_code, 404)
        self.assertFalse(self.character.characterbodymodification_set.exists())

        # One held anyway (from before the gate): shown, read-only.
        self.character.characterbodymodification_set.create(
            body_modification=eye, socket_location=torso
        )
        self.assertContains(self.client.get(self.url), fragment)
        response = self.client.get(fragment)
        self.assertContains(response, "Kunstauge")
        self.assertNotContains(response, picker)

        # With bodymod the sheet offers them again: each socket adds with the
        # list opened for it (only what fits there, one click to install there).
        self.enable("bodymod")
        self.assertContains(self.client.get(fragment), f"{picker}?socket=torso")
        head = SocketLocation.objects.create(name_de="Kopf", identifier="head")
        visor = BodyModification.objects.create(name_de="Visor", type=eye.type, price=0)
        visor.extensions.add(*self.character.extensions.all())
        BodyModificationSocketLocation.objects.create(
            body_modification=visor, socket_location=head
        )
        for socket, shown, hidden in (("torso", eye, visor), ("head", visor, eye)):
            with self.subTest(socket=socket):
                response = self.client.get(picker, {"socket": socket})
                self.assertEqual(response.status_code, 200)
                self.assertContains(response, f'name="object_id" value="{shown.pk}"')
                self.assertNotContains(
                    response, f'name="object_id" value="{hidden.pk}"'
                )
                self.assertContains(response, "data-preset-search")
        # A search in the URL narrows the same way, and the search box shows it.
        response = self.client.get(picker, {"q": "Visor"})
        self.assertContains(response, f'name="object_id" value="{visor.pk}"')
        self.assertNotContains(response, f'name="object_id" value="{eye.pk}"')
        self.assertContains(response, "data-preset-search")
        self.assertContains(response, 'autocomplete="off" value="Visor"')
        self.assertContains(
            self.client.get(picker), f'name="object_id" value="{visor.pk}"'
        )
        self.assertNotContains(self.client.get(picker), "data-preset-search")
        self.client.post(picker, add)
        self.assertEqual(self.character.characterbodymodification_set.count(), 2)

    def test_pantheon_opens_the_magic_tab_without_magic(self):
        self.enable("pantheon")

        response = self.client.get(self.url)

        self.assertContains(response, 'id="v-magic"')
        self.assertContains(response, self.fragment_url("pantheon"))
        self.assertNotContains(response, self.fragment_url("magic"))


def make_form_pdf(fields):
    """Build a one-page PDF with AcroForm widgets: ``[(name, "/Tx" | "/Btn", width)]``."""
    writer = PdfWriter()
    page = writer.add_blank_page(595, 842)
    widgets = ArrayObject()
    for y, (name, field_type, width) in enumerate(fields):
        widget = DictionaryObject(
            {
                NameObject("/Type"): NameObject("/Annot"),
                NameObject("/Subtype"): NameObject("/Widget"),
                NameObject("/FT"): NameObject(field_type),
                NameObject("/T"): TextStringObject(name),
                NameObject("/Rect"): ArrayObject(
                    [
                        FloatObject(10),
                        FloatObject(800 - 20 * y),
                        FloatObject(10 + width),
                        FloatObject(815 - 20 * y),
                    ]
                ),
                NameObject("/DA"): TextStringObject("/Helv 9 Tf 0 g"),
            }
        )
        widgets.append(writer._add_object(widget))
    page[NameObject("/Annots")] = widgets
    helvetica = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        }
    )
    writer._root_object[NameObject("/AcroForm")] = DictionaryObject(
        {
            NameObject("/Fields"): ArrayObject(widgets),
            NameObject("/DR"): DictionaryObject(
                {
                    NameObject("/Font"): DictionaryObject(
                        {NameObject("/Helv"): writer._add_object(helvetica)}
                    )
                }
            ),
            NameObject("/DA"): TextStringObject("/Helv 9 Tf 0 g"),
        }
    )
    output = BytesIO()
    writer.write(output)
    output.seek(0)
    return output


class FillCharacterSheetTests(SimpleTestCase):
    def fill(self, values):
        sheet = make_form_pdf(
            [
                ("name", "/Tx", 200),
                ("skill-acrobatics", "/Tx", 20),
                ("description-1", "/Tx", 100),
                ("description-2", "/Tx", 100),
                ("condition-dying", "/Btn", 10),
                ("condition-burning", "/Btn", 10),
            ]
        )
        return PdfReader(BytesIO(fill_character_sheet(sheet, values))).get_fields()

    def test_fills_text_fields_and_ignores_unknown_ones(self):
        fields = self.fill({"name": "Grimm", "skill-acrobatics": 3, "unknown": "x"})

        self.assertEqual(fields["name"]["/V"], "Grimm")
        self.assertEqual(fields["skill-acrobatics"]["/V"], "3")
        self.assertNotIn("unknown", fields)

    def test_spreads_the_description_over_its_lines(self):
        fields = self.fill(
            {"description": "word " * 30, "name": "A very long name " * 10}
        )

        # Text that overflows its field is cut.
        self.assertTrue(fields["name"]["/V"].endswith("..."))
        self.assertLess(len(fields["name"]["/V"]), 50)
        self.assertTrue(fields["description-1"]["/V"].startswith("word"))
        self.assertTrue(fields["description-2"]["/V"].endswith("..."))

    def test_checks_checkboxes_for_true_values(self):
        fields = self.fill({"condition-dying": True, "condition-burning": False})

        self.assertEqual(fields["condition-dying"]["/V"], "/Yes")
        self.assertNotEqual(fields["condition-burning"].get("/V"), "/Yes")


class CharacterPDFViewTests(TestCase):
    def setUp(self):
        self.character = make_character(User.objects.create_user("pdf-owner"))
        self.url = reverse("characters:pdf", kwargs={"slug": self.character.slug})

    def test_returns_the_filled_sheet_of_the_phasesix_world_book(self):
        # Without an uploaded sheet there is nothing to fill.
        self.assertEqual(self.client.get(self.url).status_code, 404)
        extension = Extension.objects.create(
            name_en="PhaseSix", identifier="phasesix", type="w"
        )
        world = World.objects.create(name_en="PhaseSix", slug="ps", extension=extension)
        world_book = WorldBook.objects.create(
            world=world,
            book=Book.objects.create(name_en="Rules"),
            book_title_en="PhaseSix",
            book_claim_en="Claim",
        )
        sheet = make_form_pdf([("name", "/Tx", 200)])
        world_book.character_sheet_pdf_en.save(
            "sheet_en.pdf", ContentFile(sheet.read())
        )

        with patch(
            "apps.characters.sheet_pdf.character_sheet_values",
            return_value={"name": "Grimm"},
        ) as values:
            response = self.client.get(self.url, headers={"accept-language": "en"})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "application/pdf")
        values.assert_called_once_with(self.character, "en", response.wsgi_request.user)
        fields = PdfReader(BytesIO(response.content)).get_fields()
        self.assertEqual(fields["name"]["/V"], "Grimm")


class PlotNpcSheetAccessTests(TestCase):
    """A plot NPC's sheet is only for its creator, the GM and the plot's editors."""

    @classmethod
    def setUpTestData(cls):
        from apps.campaigns.models import Campaign
        from apps.plots.models import Plot, PlotElement

        cls.game_master = User.objects.create_user("npc-sheet-gm")
        cls.creator = User.objects.create_user("npc-sheet-creator")
        cls.player = User.objects.create_user("npc-sheet-player")
        cls.stranger = User.objects.create_user("npc-sheet-stranger")
        cls.staff = User.objects.create_user("npc-sheet-staff", is_staff=True)
        epoch = Extension.objects.create(
            name_de="Epoch", identifier="npc-sheet-epoch", type="e"
        )
        world = Extension.objects.create(
            name_de="World", identifier="npc-sheet-world", type="w"
        )
        cls.campaign = Campaign.objects.create(
            name="NPC sheet campaign",
            created_by=cls.game_master,
            world_extension=world,
            epoch_extension=epoch,
            currency_map=CurrencyMap.objects.create(name="Coins"),
        )
        plot_fields = {
            "player_abstract": "",
            "gm_description": "",
            "epoch_extension": epoch,
            "world_extension": world,
        }
        cls.plot = Plot.objects.create(
            name="NPC sheet plot",
            created_by=cls.game_master,
            campaign=cls.campaign,
            **plot_fields,
        )
        cls.master = Plot.objects.create(
            name="NPC sheet master", created_by=cls.staff, **plot_fields
        )
        cls.pc = make_character(cls.player, name="Hero", campaign=cls.campaign)
        cls.npc = make_character(cls.creator, name="Guide", plot=cls.plot)
        cls.master_npc = make_character(cls.creator, name="Sage", plot=cls.master)
        for character in (cls.pc, cls.npc, cls.master_npc):
            character.extensions.add(epoch)
        # Published to the players, so they see the NPC's campaign sidebar.
        element = PlotElement.objects.create(
            plot=cls.plot, name="Act one", is_visible=True
        )
        element.npc.add(cls.npc, through_defaults={"is_visible": True})
        cls.note = cls.npc.characternote_set.create(subject="Secret", text="Plan")

    def sheet_urls(self, character):
        return {
            "detail": reverse("characters:detail", kwargs={"slug": character.slug}),
            "fragment": reverse(
                "characters:xhr_detail_fragment",
                kwargs={"pk": character.pk, "fragment_template": "status"},
            ),
            "sidebar": reverse(
                "characters:xhr_sidebar",
                kwargs={"pk": character.pk, "sidebar_template": "character"},
            ),
            "dice_log": reverse("characters:xhr_dice_log", kwargs={"pk": character.pk}),
            "pdf": reverse("characters:pdf", kwargs={"slug": character.slug}),
        }

    def get_as(self, user, url):
        self.client.logout()
        if user is not None:
            self.client.force_login(user)
        return self.client.get(url)

    def test_the_modals_and_the_image_form_name_no_npc_to_others(self):
        weapon = add_weapon(self.npc)
        for user, status in (
            (self.player, 403),
            (self.stranger, 403),
            (self.staff, 403),
            (None, 403),
            (self.game_master, 200),
        ):
            for name, response in edit_endpoint_responses(
                self.client, user, self.npc, weapon
            ):
                # Who may edit is led back to the sheet after a new image.
                expected = 302 if (name, status) == ("image", 200) else status
                with self.subTest(user=user, view=name):
                    self.assertEqual(response.status_code, expected)

    def test_players_strangers_and_anonymous_users_are_refused(self):
        urls = self.sheet_urls(self.npc)
        urls["note_sidebar"] = reverse(
            "characters:xhr_sidebar",
            kwargs={"pk": self.note.pk, "sidebar_template": "note"},
        )
        urls["table_panel"] = self.panel_url(self.npc)
        for user in (self.player, self.stranger, self.staff, None):
            for name, url in urls.items():
                with self.subTest(user=user, view=name):
                    self.assertEqual(self.get_as(user, url).status_code, 403)

    def test_the_page_names_a_participants_only_campaign_only_to_participants(self):
        from django.contrib.auth.models import AnonymousUser

        from apps.campaigns.models import Campaign
        from apps.characters.sheet_pdf import character_sheet_values
        from apps.characters.templatetags.characters_extras import viewable_campaign

        Campaign.objects.filter(pk=self.campaign.pk).update(
            visibility=Campaign.Visibility.PARTICIPANTS
        )
        pc = Character.objects.get(pk=self.pc.pk)
        for user, expected in (
            (self.player, self.campaign),
            (self.game_master, self.campaign),
            (self.stranger, None),
            (AnonymousUser(), None),
        ):
            with self.subTest(user=user, path="page"):
                self.assertEqual(viewable_campaign(pc, user), expected)
            # The test character has no attributes: only the campaign matters here.
            with (
                self.subTest(user=user, path="pdf"),
                patch.object(Character, "get_attribute_value", return_value=0),
            ):
                values = character_sheet_values(pc, "en", user)
                self.assertEqual(values["campaign"], expected or "")
                self.assertEqual(values["lineage"], pc.lineage_and_variant)
        Campaign.objects.filter(pk=self.campaign.pk).update(
            visibility=Campaign.Visibility.PUBLIC
        )
        pc = Character.objects.get(pk=self.pc.pk)
        self.assertEqual(viewable_campaign(pc, AnonymousUser()), self.campaign)

    def test_game_master_and_creator_may_open_the_sheet(self):
        for user in (self.game_master, self.creator):
            for name, url in self.sheet_urls(self.npc).items():
                with self.subTest(user=user, view=name):
                    response = self.get_as(user, url)
                    # Without an uploaded sheet PDF the PDF view answers 404.
                    expected = 404 if name == "pdf" else 200
                    self.assertEqual(response.status_code, expected)
        # A master plot's NPC is for staff and its creator, its campaign
        # sidebar card as well as its page.
        for url in (
            reverse("characters:detail", kwargs={"slug": self.master_npc.slug}),
            self.campaign_sidebar_url(self.master_npc),
        ):
            for user, status in (
                (self.staff, 200),
                (self.creator, 200),
                (self.game_master, 403),
                (self.stranger, 403),
                (None, 403),
            ):
                with self.subTest(user=user, npc="master", url=url):
                    self.assertEqual(self.get_as(user, url).status_code, status)

    def test_free_pregens_are_open_to_who_may_pick_them(self):
        from apps.campaigns.access import INVITES_SESSION_KEY
        from apps.plots.models import Plot

        Character.objects.filter(pk__in=[self.npc.pk, self.master_npc.pk]).update(
            is_pregen=True
        )
        pregen = Character.objects.get(pk=self.npc.pk)
        url = reverse("characters:detail", kwargs={"slug": pregen.slug})
        # A campaign plot's: for the campaign's participants, read only.
        for user, status in (
            (self.player, 200),
            (self.stranger, 403),
            (self.staff, 403),
            (None, 403),
        ):
            with self.subTest(user=user, pregen="campaign"):
                response = self.get_as(user, url)
                self.assertEqual(response.status_code, status)
                if status == 200:
                    self.assertFalse(response.context["may_edit"])
        # And for visitors whose session holds the current invite.
        for invite, status in (("outdated", 403), (self.campaign.campaign_hash, 200)):
            session = self.client.session
            session[INVITES_SESSION_KEY] = {str(self.campaign.pk): invite}
            session.save()
            with self.subTest(invite=invite):
                self.assertEqual(self.client.get(url).status_code, status)
        # A master's: for whoever may see the master, while it is published.
        url = reverse("characters:detail", kwargs={"slug": self.master_npc.slug})
        for is_homebrew, status in ((False, 200), (True, 403)):
            Plot.objects.filter(pk=self.master.pk).update(is_homebrew=is_homebrew)
            for user in (self.stranger, None):
                with self.subTest(user=user, private=is_homebrew):
                    self.assertEqual(self.get_as(user, url).status_code, status)
        # A taken one is a PC like any other.
        pregen.claim(self.stranger)
        self.assertEqual(
            (pregen.campaign, pregen.plot, pregen.created_by),
            (self.campaign, None, self.stranger),
        )
        self.assertFalse(pregen.plotelement_set.exists())
        self.assertTrue(pregen.may_view_sheet(None))

    def test_the_sidebar_card_follows_the_page_without_a_campaign(self):
        from django.contrib.auth.models import AnonymousUser

        loner = make_character(self.creator, name="Loner")
        for character, user, may_view in (
            # Without a campaign: the character page's rule.
            (self.master_npc, self.stranger, False),
            (self.master_npc, AnonymousUser(), False),
            (self.master_npc, self.staff, True),
            (loner, AnonymousUser(), True),
            # A character of a campaign is judged by the campaign's view.
            (self.npc, self.stranger, True),
            (self.pc, AnonymousUser(), True),
        ):
            with self.subTest(character=character.name, user=str(user)):
                self.assertEqual(character.may_view_card(user), may_view)

        # Only the character templates of campaigns/sidebar/ render a character.
        url = reverse(
            "campaigns:xhr_character_sidebar",
            kwargs={"pk": self.pc.pk, "sidebar_template": "npc"},
        )
        self.assertEqual(self.get_as(self.game_master, url).status_code, 404)
        self.assertEqual(
            self.get_as(None, self.campaign_sidebar_url(loner)).status_code, 200
        )

    def test_npc_without_creator_is_not_open_to_everyone(self):
        self.npc.created_by = None
        self.npc.save()

        self.assertFalse(self.npc.may_edit(self.stranger))
        url = reverse("characters:detail", kwargs={"slug": self.npc.slug})
        self.assertEqual(self.get_as(self.stranger, url).status_code, 403)
        self.assertEqual(self.get_as(self.game_master, url).status_code, 200)

    def test_player_character_sheets_stay_open(self):
        for user in (self.stranger, None):
            for name, url in self.sheet_urls(self.pc).items():
                with self.subTest(user=user, view=name):
                    self.assertNotEqual(self.get_as(user, url).status_code, 403)

    PANEL_FRAGMENTS = ("status", "character", "combat", "gear", "notes")

    def fragment_url(self, character, fragment):
        return reverse(
            "characters:xhr_detail_fragment",
            kwargs={"pk": character.pk, "fragment_template": fragment},
        )

    def campaign_sidebar_url(self, character):
        return reverse(
            "campaigns:xhr_character_sidebar",
            kwargs={"pk": character.pk, "sidebar_template": "character"},
        )

    def panel_url(self, character):
        return reverse("table:character_panel", kwargs={"pk": character.pk})

    def test_campaign_sidebar_shows_the_table_panel_inline_for_the_game_master(self):
        response = self.get_as(self.game_master, self.campaign_sidebar_url(self.npc))

        self.assertTrue(response.context["show_game_values"])
        self.assertTrue(response.context["may_open_sheet"])
        # The panel's sections are in the sidebar itself, no iframe: the campaign
        # page's sidebar stack opens their sidebars on top of it.
        self.assertNotContains(response, "<iframe")
        self.assertNotContains(response, "{#")
        self.assertTrue(response.context["panel_may_edit"])
        # The head opens the sheet in a new tab (SB1), as the table's panel does.
        new_tab = f'href="{self.npc.get_absolute_url()}" target="_blank" rel="noopener"'
        self.assertContains(response, new_tab, count=1)
        for fragment in self.PANEL_FRAGMENTS:
            with self.subTest(fragment=fragment):
                url = self.fragment_url(self.npc, fragment)
                self.assertContains(response, f'hx-get="{url}"')
                self.assertEqual(self.get_as(self.game_master, url).status_code, 200)

    def test_the_table_embeds_the_panel_page(self):
        new_tab = f'href="{self.npc.get_absolute_url()}" target="_blank" rel="noopener"'
        panel = self.get_as(self.game_master, self.panel_url(self.npc))
        self.assertEqual(panel.status_code, 200)
        self.assertContains(panel, 'data-embedded="table"')
        self.assertContains(panel, new_tab, count=1)
        for fragment in self.PANEL_FRAGMENTS:
            with self.subTest(fragment=fragment):
                url = self.fragment_url(self.npc, fragment)
                self.assertContains(panel, f'hx-get="{url}"')
        # The panel opens on combat at the table.
        active = 'class="nav-link active"\n                id="panel-tab-{}-{}"'
        self.assertContains(panel, active.format(self.npc.pk, "combat"))

    def test_the_panel_opens_on_combat_at_the_table_and_on_the_sheet_elsewhere(self):
        from apps.characters.templatetags.characters_extras import panel_tabs

        def tabs(default, **flags):
            return [
                (tab["key"], tab["active"])
                for tab in panel_tabs(Context(flags), default)
            ]

        # The extensions' tabs only where enabled, in one order; an unknown
        # default falls back to the first tab.
        self.assertEqual(
            tabs("sheet", show_magic=True),
            [
                ("combat", False),
                ("sheet", True),
                ("gear", False),
                ("magic", False),
                ("notes", False),
            ],
        )
        self.assertEqual(tabs("magic")[0], ("combat", True))

        active = 'class="nav-link active"\n                id="panel-tab-{}-{}"'
        # At the table it opens on combat (test_the_table_embeds_the_panel_page).
        sidebar = self.get_as(self.game_master, self.campaign_sidebar_url(self.npc))
        self.assertContains(sidebar, active.format(self.npc.pk, "sheet"))
        # Only the open tab loads with the panel; the others wait for their tab.
        self.assertContains(sidebar, 'hx-trigger="load, panel-shown once', count=1)

    def test_campaign_sidebar_shows_players_no_game_values(self):
        # Every character's fragments: ".../xhr_detail_fragment/<pk>/<fragment>".
        fragment_prefix = self.fragment_url(self.npc, "status").rsplit("/", 2)[0]
        panel_prefix = self.panel_url(self.npc).rsplit("/", 2)[0]
        # Only player character sheets stay linked for them.
        for name, user, character, query, may_open_sheet in (
            ("player", self.player, self.npc, "", False),
            ("preview", self.game_master, self.npc, "?as_player=1", False),
            ("player character", self.stranger, self.pc, "", True),
        ):
            with self.subTest(viewer=name):
                response = self.get_as(
                    user, self.campaign_sidebar_url(character) + query
                )
                self.assertEqual(response.status_code, 200)
                self.assertFalse(response.context["show_game_values"])
                self.assertEqual(response.context["may_open_sheet"], may_open_sheet)
                self.assertNotContains(response, "<iframe")
                self.assertNotContains(response, panel_prefix)
                self.assertNotContains(response, fragment_prefix)
                self.assertNotContains(response, "fa-heart")
                self.assertContains(response, character.name)

    def test_creation_steps_and_contacts_of_an_npc_are_refused(self):
        urls = {
            "constructed": reverse(
                "characters:create_character_constructed", kwargs={"pk": self.npc.pk}
            ),
            "preview": reverse(
                "characters:xhr_create_character_preview", kwargs={"pk": self.npc.pk}
            ),
            "contacts": reverse("characters:xhr_contact", kwargs={"pk": self.npc.pk}),
        }
        for user in (self.player, self.stranger, None):
            for name, url in urls.items():
                with self.subTest(user=user, view=name):
                    self.assertEqual(self.get_as(user, url).status_code, 403)
        self.assertEqual(self.get_as(self.creator, urls["contacts"]).status_code, 200)

    def test_only_editors_may_finish_the_creation_of_a_character(self):
        self.pc.reputation, self.pc.health = 7, 1
        self.pc.save()
        url = reverse(
            "characters:create_character_constructed", kwargs={"pk": self.pc.pk}
        )

        for user in (self.stranger, None):
            with self.subTest(user=user):
                self.client.logout()
                if user is not None:
                    self.client.force_login(user)
                self.assertEqual(self.client.post(url).status_code, 403)
                self.pc.refresh_from_db()
                self.assertEqual((self.pc.reputation, self.pc.health), (7, 1))

        self.client.force_login(self.player)
        self.assertRedirects(
            self.client.post(url),
            self.pc.get_absolute_url(),
            fetch_redirect_response=False,
        )
        self.pc.refresh_from_db()
        self.assertEqual(self.pc.health, self.pc.max_health)


class CharacterRandomFillHomebrewTests(TestCase):
    """The AI random fill offers and adds canon content and the homebrew of the
    character and its campaign, never other characters' or campaigns' homebrew,
    and the campaign's hidden homebrew only when its game master asks."""

    @classmethod
    def setUpTestData(cls):
        from apps.campaigns.models import Campaign
        from apps.plots.models import Plot
        from apps.rules.models import Foe, FoeType

        player = User.objects.create_user("fill-player")
        cls.game_master = player
        cls.member = User.objects.create_user("fill-member")
        world = Extension.objects.create(
            name_de="World", identifier="fill-world", type="w"
        )
        epoch = Extension.objects.create(
            name_de="Epoch", identifier="fill-epoch", type="e"
        )

        def campaign(name):
            return Campaign.objects.create(
                name=name,
                created_by=player,
                world_extension=world,
                epoch_extension=epoch,
                currency_map=CurrencyMap.objects.create(name="Coins"),
            )

        cls.campaign = campaign("Moor")
        other_campaign = campaign("Fen")
        cls.character = make_character(player, name="Hero", campaign=cls.campaign)
        cls.npc = make_character(
            player,
            name="Guide",
            plot=Plot.objects.create(
                name="Moor plot",
                player_abstract="",
                gm_description="",
                epoch_extension=epoch,
                world_extension=world,
                created_by=player,
                campaign=cls.campaign,
            ),
        )
        stranger = make_character(player, name="Stranger", campaign=other_campaign)
        for character in (cls.character, cls.npc):
            character.extensions.set([world, epoch])

        item_type = ItemType.objects.create(name_de="Gear")
        foe_type = FoeType.objects.create(name_de="Beasts")

        def content(name, **fields):
            item = Item.objects.create(
                name_de=name, type=item_type, weight=1, price=1, **fields
            )
            foe = Foe.objects.create(name_de=name, type=foe_type, **fields)
            item.extensions.set([world])
            foe.extensions.set([world])
            return item, foe

        cls.canon = content("Canon")
        cls.own = content("Own", is_homebrew=True, homebrew_character=cls.character)
        cls.campaign_homebrew = content(
            "Campaign", is_homebrew=True, homebrew_campaign=cls.campaign
        )
        cls.hidden = content(
            "Hidden",
            is_homebrew=True,
            homebrew_campaign=cls.campaign,
            visible_to_players=False,
        )
        cls.foreign = [
            content(
                "Other campaign", is_homebrew=True, homebrew_campaign=other_campaign
            ),
            content("Other character", is_homebrew=True, homebrew_character=stranger),
            content("Orphaned", is_homebrew=True),
        ]

    def options(self, character, user=None):
        from apps.characters.openai import CharacterRandomFillService

        options = CharacterRandomFillService(
            character, user or self.game_master
        )._openai_random_fill_options()
        return {
            model: {option["name"] for option in options[model]}
            for model in ("Item", "Foe")
        }

    def test_options_leave_out_foreign_homebrew(self):
        # The game master is offered the campaign's hidden homebrew too.
        self.assertEqual(
            self.options(self.character),
            {
                "Item": {"Canon", "Own", "Campaign", "Hidden"},
                "Foe": {"Canon", "Own", "Campaign", "Hidden"},
            },
        )
        # Anyone else only what the campaign's players see.
        self.assertEqual(
            self.options(self.character, self.member),
            {
                "Item": {"Canon", "Own", "Campaign"},
                "Foe": {"Canon", "Own", "Campaign"},
            },
        )
        # An NPC is offered the homebrew of its plot's campaign.
        self.assertEqual(
            self.options(self.npc),
            {
                "Item": {"Canon", "Campaign", "Hidden"},
                "Foe": {"Canon", "Campaign", "Hidden"},
            },
        )
        # A canon foe hidden in the character's world is no option.
        self.canon[1].hidden_in_worlds.add(
            Extension.objects.get(identifier="fill-world")
        )
        self.assertEqual(
            self.options(self.character, self.member)["Foe"], {"Own", "Campaign"}
        )

    def test_foreign_homebrew_is_not_added_by_id(self):
        from apps.characters.openai import CharacterRandomFillService

        allowed = [self.canon, self.own, self.campaign_homebrew]
        # A player cannot add hidden homebrew either: holding it would show it.
        everything = allowed + self.foreign + [self.hidden]

        added = CharacterRandomFillService(
            self.character, self.member
        )._apply_openai_random_fill(
            {
                "items": [{"pk": item.pk} for item, _foe in everything],
                "foes": [{"pk": foe.pk} for _item, foe in everything],
            }
        )

        self.assertEqual((added["items"], added["foes"]), (3, 3))
        self.assertEqual(
            set(self.character.characteritem_set.values_list("item", flat=True)),
            {item.pk for item, _foe in allowed},
        )
        self.assertEqual(
            set(self.character.characterfoe_set.values_list("foe", flat=True)),
            {foe.pk for _item, foe in allowed},
        )


class CharacterNoteWikiLinkTests(TestCase):
    """Notes link ``[[slug|Label]]`` to the wiki of the character's world."""

    @classmethod
    def setUpTestData(cls):
        from apps.worlds.models import WikiPage

        cls.owner = User.objects.create_user("note-owner")
        cls.viewer = User.objects.create_user("note-viewer")
        extension = Extension.objects.create(
            name_de="Moor", identifier="moor-world", type="w"
        )
        world = World.objects.create(
            name_de="Moorwelt",
            brand_name_de="Moor",
            slug="moorwelt",
            extension=extension,
            is_core=True,
        )
        cls.page = WikiPage.objects.create(
            name_de="Asgoran", slug="asgoran", world=world
        )
        elsewhere = World.objects.create(
            name_de="Anderswo",
            brand_name_de="Anderswo",
            slug="anderswo",
            extension=Extension.objects.create(
                name_de="Anders", identifier="anders-world", type="w"
            ),
        )
        WikiPage.objects.create(name_de="Fremd", slug="fremd", world=elsewhere)
        cls.character = make_character(cls.owner)
        cls.character.extensions.add(extension)
        cls.note = cls.character.characternote_set.create(
            subject="Travel", text="Ride to [[asgoran|the city]], not [[fremd|abroad]]."
        )
        cls.link = f'<a href="{cls.page.get_absolute_url()}">the city</a>'
        cls.suggestions_url = reverse(
            "world:xhr_wiki_link_suggestions", kwargs={"world_slug": "moorwelt"}
        )

    def get(self, user, name, **kwargs):
        self.client.force_login(user)
        response = self.client.get(reverse(f"characters:{name}", kwargs=kwargs))
        self.assertEqual(response.status_code, 200)
        return response

    def notes(self, user, character=None):
        pk = (character or self.character).pk
        return self.get(user, "xhr_detail_fragment", pk=pk, fragment_template="notes")

    def sidebar(self, user, template, pk):
        return self.get(user, "xhr_sidebar", pk=pk, sidebar_template=template)

    def test_the_note_editor_keeps_the_raw_text_and_offers_wiki_links(self):
        response = self.sidebar(self.owner, "note", self.note.pk)

        self.assertContains(response, "Ride to [[asgoran|the city]]")
        self.assertNotContains(response, self.link)
        self.assertContains(response, f'data-wiki-links-url="{self.suggestions_url}"')
        self.assertContains(response, "data-wiki-link-insert")

    def test_viewers_read_the_linked_note(self):
        response = self.sidebar(self.viewer, "note", self.note.pk)

        self.assertContains(response, self.link)
        self.assertNotContains(response, "data-wiki-links-url")

    def test_a_private_note_opens_only_for_its_editors(self):
        secret = self.character.characternote_set.create(
            subject="Secret", text="Plan", is_private=True
        )
        url = reverse(
            "characters:xhr_sidebar",
            kwargs={"pk": secret.pk, "sidebar_template": "note"},
        )
        for user in (self.viewer, None):
            with self.subTest(user=user):
                self.client.logout()
                if user is not None:
                    self.client.force_login(user)
                self.assertEqual(self.client.get(url).status_code, 404)
        response = self.sidebar(self.owner, "note", secret.pk)
        self.assertEqual(response.context["object"], secret)

    def test_without_a_world_links_show_their_label_and_no_suggestions(self):
        loner = make_character(self.owner, name="Loner")
        loner.characternote_set.create(text="Ride to [[asgoran|the city]].")

        self.assertContains(self.notes(self.owner, loner), "Ride to the city.")
        response = self.sidebar(self.owner, "create_note", loner.pk)
        self.assertNotContains(response, "data-wiki-links-url")
        self.assertNotContains(response, "data-wiki-link-insert")


class CharacterStoryWikiLinkTests(TestCase):
    """The backstory and the contacts link ``[[slug|Label]]`` to the wiki of
    the character's world, like its notes; where no link fits (the short
    contact text, the meta description, the PDF) they show the label."""

    @classmethod
    def setUpTestData(cls):
        from apps.worlds.models import WikiPage

        cls.owner = User.objects.create_user("story-owner")
        extension = Extension.objects.create(
            name_de="Moor", identifier="moor-world", type="w"
        )
        world = World.objects.create(
            name_de="Moorwelt",
            brand_name_de="Moor",
            slug="moorwelt",
            extension=extension,
            is_core=True,
        )
        cls.page = WikiPage.objects.create(
            name_de="Asgoran", slug="asgoran", world=world
        )
        cls.character = make_character(
            cls.owner,
            name="Henny",
            description="Grew up in [[asgoran|the city]], left for [[fremd|abroad]].",
        )
        # The full page needs an epoch (its backdrop image).
        epoch = Extension.objects.create(
            name_de="Heute", identifier="story-epoch", type="e"
        )
        cls.character.extensions.add(extension, epoch)
        cls.link = f'<a href="{cls.page.get_absolute_url()}">the city</a>'
        filler = " ".join(["word"] * 40)
        cls.short = cls.character.contact_set.create(
            name="Short",
            description="Met in **[[asgoran|the city]]**, owes [[fremd|abroad]].",
        )
        cls.long = cls.character.contact_set.create(
            name="Long", description=f"Lives in **[[asgoran|the city]]**. {filler}"
        )

    def description(self):
        self.client.force_login(self.owner)
        response = self.client.get(
            reverse(
                "characters:xhr_detail_fragment",
                kwargs={"pk": self.character.pk, "fragment_template": "description"},
            )
        )
        self.assertEqual(response.status_code, 200)
        return response.content.decode()

    def test_the_backstory_and_contacts_link_the_wiki_page(self):
        html = self.description()

        self.assertNotIn("[[", html)
        self.assertIn(f"Grew up in {self.link}, left for abroad.", html)
        self.assertIn(f"Met in <strong>{self.link}</strong>, owes abroad.", html)
        self.assertIn(f"Lives in <strong>{self.link}</strong>.", html)

    def test_the_short_contact_text_shows_the_label_without_markdown(self):
        html = self.description()
        short = html.split(f'id="contact-{self.long.pk}-short">', 1)[1].split(
            "</div>", 1
        )[0]

        self.assertEqual(
            " ".join(short.split()),
            "Lives in the city. " + " ".join(["word"] * 36) + " …",
        )

    def test_the_meta_description_shows_the_label(self):
        self.client.force_login(self.owner)
        response = self.client.get(
            reverse("characters:detail", kwargs={"slug": self.character.slug})
        )

        self.assertContains(
            response, 'content="Grew up in the city, left for abroad."', count=2
        )
        self.assertNotContains(response, "[[asgoran")

    def test_the_pdf_shows_the_label(self):
        from apps.characters.sheet_pdf import character_sheet_values

        character = Character.objects.get(pk=self.character.pk)
        with patch.object(Character, "get_attribute_value", return_value=0):
            values = character_sheet_values(character, "en", self.owner)

        self.assertEqual(values["description"], "Grew up in the city, left for abroad.")


class CharacterPrivateWorldWikiLinkTests(TestCase):
    """A public sheet links a private world's pages only for viewers who may
    see the world (``World.objects.visible_to``): anyone else reads the
    labels, without the world's or the page's slug."""

    @classmethod
    def setUpTestData(cls):
        from apps.campaigns.models import Campaign
        from apps.worlds.models import WikiPage

        cls.owner = User.objects.create_user("secret-world-owner")
        cls.member = User.objects.create_user("secret-world-member")
        cls.player = User.objects.create_user("secret-world-player")
        cls.outsider = User.objects.create_user("secret-world-outsider")
        world = World.objects.create(
            name_de="Geheimwelt",
            brand_name_de="Geheim",
            slug="geheimwelt",
            created_by=cls.owner,
        )
        world.members.add(cls.member)
        page = WikiPage.objects.create(
            name_de="Verrat", slug="the-butler-did-it", world=world
        )
        epoch = Extension.objects.create(
            name_de="Heute", identifier="secret-epoch", type="e"
        )
        campaign = Campaign.objects.create(
            name="Secret campaign",
            created_by=cls.owner,
            world=world,
            world_extension=Extension.objects.create(
                name_de="Geheim", identifier="secret-world", type="w"
            ),
            epoch_extension=epoch,
            currency_map=CurrencyMap.objects.create(name="Coins"),
            visibility=Campaign.Visibility.PARTICIPANTS,
        )
        cls.character = make_character(
            cls.player,
            name="Witness",
            campaign=campaign,
            description="Ask [[the-butler-did-it|the butler]].",
        )
        cls.character.extensions.add(epoch)
        cls.character.characternote_set.create(
            text="Watch [[the-butler-did-it|the butler]]."
        )
        cls.href = f'href="{page.get_absolute_url()}"'

    def fragment(self, user, name):
        self.client.logout()
        if user is not None:
            self.client.force_login(user)
        response = self.client.get(
            reverse(
                "characters:xhr_detail_fragment",
                kwargs={"pk": self.character.pk, "fragment_template": name},
            )
        )
        self.assertEqual(response.status_code, 200)
        return response.content.decode()

    def test_only_viewers_of_the_world_get_the_links(self):
        for user, linked in (
            (None, False),
            (self.outsider, False),
            (self.member, True),
            (self.owner, True),
            (self.player, True),
        ):
            for name, text in (
                ("description", "Ask {}."),
                ("notes", "Watch {}."),
            ):
                with self.subTest(user=user, fragment=name):
                    html = self.fragment(user, name)
                    self.assertNotIn("[[", html)
                    if linked:
                        self.assertIn(self.href, html)
                    else:
                        self.assertNotIn("the-butler-did-it", html)
                        self.assertNotIn("geheimwelt", html)
                        self.assertIn(text.format("the butler"), html)


class CharacterObjectCatalogTests(TestCase):
    """The sheet's add accepts only objects of the character's own catalog:
    canon in its extensions and its own homebrew, never other campaigns' or
    characters' homebrew or another master's plot lore."""

    TYPES = (
        "item",
        "weapon",
        "riot_gear",
        "foe",
        "template",
        "quirk",
        "language",
        "recipe",
    )

    @classmethod
    def setUpTestData(cls):
        from apps.armory.models import Weapon, WeaponType
        from apps.campaigns.models import Campaign
        from apps.homebrew.models import make_lore
        from apps.horror.models import Quirk, QuirkCategory
        from apps.plots.models import Plot
        from apps.rules.models import Foe, FoeType, Template, TemplateCategory
        from apps.worlds.models import Language, LanguageGroup

        cls.owner = User.objects.create_user("catalog-owner", is_staff=True)
        world = Extension.objects.create(
            name_de="World", identifier="catalog-world", type="w"
        )
        epoch = Extension.objects.create(
            name_de="Epoch", identifier="catalog-epoch", type="e"
        )

        def campaign(name):
            return Campaign.objects.create(
                name=name,
                created_by=cls.owner,
                world_extension=world,
                epoch_extension=epoch,
                currency_map=CurrencyMap.objects.create(name="Coins"),
            )

        def master(name):
            return Plot.objects.create(
                name=name,
                player_abstract="",
                gm_description="",
                epoch_extension=epoch,
                world_extension=world,
                created_by=cls.owner,
            )

        cls.campaign = campaign("Moor")
        cls.other_campaign = campaign("Fen")
        cls.master = master("Master")
        other_master = master("Other master")
        cls.hero = make_character(cls.owner, name="Hero", campaign=cls.campaign)
        cls.npc = make_character(cls.owner, name="Warden", plot=cls.master)
        cls.stranger = stranger = make_character(cls.owner, name="Stranger")
        for character in (cls.hero, cls.npc, stranger):
            character.extensions.set([world, epoch])

        difficulty = RecipeDifficulty.objects.create(name_de="Easy")
        factories = {
            "item": (ItemType, lambda c, **f: Item(type=c, weight=1, price=0, **f)),
            "weapon": (
                WeaponType,
                lambda c, **f: Weapon(type=c, weight=1, price=0, **f),
            ),
            "riot_gear": (
                RiotGearType,
                lambda c, **f: RiotGear(type=c, weight=1, price=0, **f),
            ),
            "foe": (FoeType, lambda c, **f: Foe(type=c, **f)),
            "template": (
                TemplateCategory,
                lambda c, **f: Template(category=c, cost=0, **f),
            ),
            "quirk": (QuirkCategory, lambda c, **f: Quirk(category=c, **f)),
            "language": (
                LanguageGroup,
                lambda c, **f: Language(
                    group=c, country_name_de="Land", amount_of_people_speaking=1, **f
                ),
            ),
            "recipe": (
                RecipeCategory,
                lambda c, **f: Recipe(category=c, difficulty=difficulty, **f),
            ),
        }
        owners = {
            "canon": {},
            # As the sheet's homebrew form makes it: the character's and its
            # campaign's.
            "own": {
                "is_homebrew": True,
                "homebrew_character": cls.hero,
                "homebrew_campaign": cls.campaign,
            },
            "campaign": {"is_homebrew": True, "homebrew_campaign": cls.campaign},
            "other campaign": {
                "is_homebrew": True,
                "homebrew_campaign": cls.other_campaign,
            },
            "other character": {"is_homebrew": True, "homebrew_character": stranger},
            "orphan": {"is_homebrew": True},
            "lore": {},
            "other lore": {},
        }
        cls.objects = {}
        for object_type, (category_model, build) in factories.items():
            category = category_model.objects.create(name_de=f"{object_type} kind")
            for owner, fields in owners.items():
                obj = build(category, name_de=f"{object_type} {owner}", **fields)
                obj.save()
                if hasattr(obj, "extensions"):
                    obj.extensions.add(world)
                if owner == "lore":
                    make_lore(obj, cls.master)
                elif owner == "other lore":
                    make_lore(obj, other_master)
                cls.objects[object_type, owner] = obj

    def setUp(self):
        self.client.force_login(self.owner)

    def add(self, character, object_type, owner, **query):
        url = reverse(
            "characters:xhr_character_objects",
            kwargs={"pk": character.pk, "object_type": object_type},
        )
        if query:
            url += "?" + urlencode(query)
        return self.client.post(
            url,
            {"action": "add", "object_id": self.objects[object_type, owner].pk},
        )

    def owned(self, character, object_type):
        """Names of the objects of ``object_type`` the character has."""
        relation, field = {
            "item": ("characteritem_set", "item"),
            "weapon": ("characterweapon_set", "weapon"),
            "riot_gear": ("characterriotgear_set", "riot_gear"),
            "foe": ("characterfoe_set", "foe"),
            "template": ("charactertemplate_set", "template"),
            "quirk": ("characterquirk_set", "quirk"),
            "language": ("characterlanguage_set", "language"),
            "recipe": ("characterrecipe_set", "recipe"),
        }[object_type]
        return set(
            getattr(character, relation).values_list(f"{field}__name_de", flat=True)
        )

    def assert_catalog(self, character, accepted, rejected):
        for object_type in self.TYPES:
            for owner in rejected:
                with self.subTest(object_type=object_type, owner=owner):
                    response = self.add(character, object_type, owner)
                    self.assertEqual(response.status_code, 404)
            for owner in accepted:
                with self.subTest(object_type=object_type, owner=owner):
                    response = self.add(character, object_type, owner)
                    self.assertEqual(response.status_code, 302)
            with self.subTest(object_type=object_type):
                self.assertEqual(
                    self.owned(character, object_type),
                    {f"{object_type} {owner}" for owner in accepted},
                )

    def test_each_character_adds_canon_and_its_own_homebrew_only(self):
        for character, accepted, rejected in (
            (
                self.hero,
                ("canon", "own", "campaign"),
                ("other campaign", "other character", "orphan", "lore", "other lore"),
            ),
            # A master's NPC: its master's plot lore.
            (
                self.npc,
                ("canon", "lore"),
                ("own", "campaign", "other campaign", "orphan", "other lore"),
            ),
            # Without a campaign: its own homebrew only.
            (
                self.stranger,
                ("canon", "other character"),
                ("own", "campaign", "other campaign", "orphan", "lore"),
            ),
        ):
            with self.subTest(character=character.name):
                self.assert_catalog(character, accepted=accepted, rejected=rejected)

    def test_unknown_and_malformed_ids_add_nothing(self):
        url = reverse(
            "characters:xhr_character_objects",
            kwargs={"pk": self.hero.pk, "object_type": "item"},
        )
        for object_id in ("0", "nonsense", ""):
            with self.subTest(object_id=object_id):
                response = self.client.post(
                    url, {"action": "buy", "object_id": object_id}
                )
                self.assertEqual(response.status_code, 404)
        self.assertFalse(self.hero.characteritem_set.exists())

    def test_another_campaign_pk_does_not_change_a_characters_campaign(self):
        other = {"campaign_pk": self.other_campaign.pk}
        self.assertEqual(
            self.add(self.hero, "item", "other campaign", **other).status_code, 404
        )
        self.assertEqual(self.owned(self.hero, "item"), set())

        url = reverse(
            "characters:xhr_character_objects",
            kwargs={"pk": self.hero.pk, "object_type": "item"},
        )
        page = self.client.get(url, other)
        self.assertContains(page, "item campaign")
        self.assertNotContains(page, "item other campaign")
        self.assertNotContains(page, f"campaign_pk={self.other_campaign.pk}")

        self.client.post(
            f"{url}?{urlencode(other)}",
            {
                "action": "create_homebrew",
                "name_de": "Smuggled",
                "rarity": Item._meta.get_field("rarity").default,
                "type": self.objects["item", "canon"].type_id,
                "weight": 1,
                "price": 0,
                "concealment": 0,
            },
        )
        smuggled = Item.objects.get(name_de="Smuggled")
        self.assertEqual(
            (smuggled.homebrew_character, smuggled.homebrew_campaign),
            (self.hero, self.campaign),
        )

    def test_every_sheet_object_type_adds_only_through_its_catalog(self):
        from apps.characters.character_objects import CharacterObject

        for cls in CharacterObject.__subclasses__():
            if not cls.on_sheet:  # Material pages only: nothing to add.
                continue
            with self.subTest(object_type=cls.object_type):
                source = inspect.getsource(cls.add)
                self.assertIn("self.get_object(pk)", source)
                self.assertNotIn(".objects.get(", source)


class SpellExtensionTests(TestCase):
    """Spells and spell templates are offered within the character's extensions;
    the rules page lists the spell origins with spells in its brand."""

    @classmethod
    def setUpTestData(cls):
        from apps.magic.models import (
            BaseSpell,
            SpellOrigin,
            SpellShape,
            SpellTemplate,
            SpellTemplateCategory,
            SpellType,
            SpellVariant,
        )
        from apps.rules.models import TemplateModifier
        from apps.worlds.models import World

        cls.owner = User.objects.create_user("spell-owner")
        cls.world = Extension.objects.create(
            name_de="Welt", identifier="spell-world", type="w"
        )
        elsewhere = Extension.objects.create(
            name_de="Anderswo", identifier="spell-elsewhere", type="w"
        )
        cls.brand = World.objects.create(
            name_de="Welt", slug="spell-world", extension=cls.world
        )
        cls.character = make_character(cls.owner)
        cls.character.extensions.add(cls.world)
        cls.arcane = SpellOrigin.objects.create(name_de="Arkan")
        # Unlocked, but its only spell is another world's.
        cls.ice = SpellOrigin.objects.create(name_de="Eis")
        mage = Template.objects.create(
            name_de="Magier", category=TemplateCategory.objects.create(name_de="M")
        )
        for fields in (
            {"unlocks_spell_origin": cls.arcane},
            {"unlocks_spell_origin": cls.ice},
            {"aspect": "base_spell_points", "aspect_modifier": 5},
        ):
            TemplateModifier.objects.create(template=mage, **fields)
        cls.character.charactertemplate_set.create(template=mage)
        spell_fields = {
            "type": SpellType.objects.create(
                name_de="Hexerei",
                reference_attribute=Attribute.objects.create(
                    name_de="Geist", identifier="spell-mind", kind="per"
                ),
            ),
            "variant": SpellVariant.objects.create(name_de="Angriff"),
            "spell_point_cost": 1,
        }
        cls.spells = {}
        for name, origin, extension in (
            ("Feuerball", cls.arcane, cls.world),
            ("Fremdfeuer", cls.arcane, elsewhere),
            ("Eislanze", cls.ice, elsewhere),
        ):
            spell = BaseSpell.objects.create(
                name_de=name, origin=origin, **spell_fields
            )
            spell.extensions.add(extension)
            cls.spells[name] = spell
        cls.row = cls.character.characterspell_set.create(
            spell=cls.spells["Fremdfeuer"]
        )
        category = SpellTemplateCategory.objects.create(name_de="Form")
        other_category = SpellTemplateCategory.objects.create(name_de="Fremd")
        cls.templates = {}
        for name, template_category, extension in (
            ("Kegel", category, cls.world),
            ("Fremdkegel", category, elsewhere),
            ("Fremdwand", other_category, elsewhere),
        ):
            template = SpellTemplate.objects.create(
                name_de=name, category=template_category
            )
            template.extensions.add(extension)
            cls.templates[name] = template
        cls.templates["Kegel"].spelltemplatemodifier_set.create(
            shape_change=SpellShape.objects.create(name_de="Kegel")
        )
        cls.templates["Kegel"].spelltemplatemodifier_set.create(
            attribute="range", attribute_modifier=5
        )

    def setUp(self):
        self.client.force_login(self.owner)

    def spell_object(self, character, world):
        from django.contrib.auth.models import AnonymousUser

        from apps.characters.character_objects import SpellObject

        request = RequestFactory().get("/")
        request.world, request.user = world, AnonymousUser()
        return SpellObject(request, character)

    def test_spells_are_offered_within_the_extensions(self):
        url = reverse(
            "characters:xhr_character_objects",
            kwargs={"pk": self.character.pk, "object_type": "spell"},
        )
        for name, status in (
            ("Fremdfeuer", 404),
            ("Eislanze", 404),
            ("Feuerball", 302),
        ):
            with self.subTest(spell=name):
                response = self.client.post(
                    url, {"action": "add", "object_id": self.spells[name].pk}
                )
                self.assertEqual(response.status_code, status)
        # A spell held from before stays on the sheet.
        self.assertCountEqual(
            self.character.characterspell_set.values_list("spell__name_de", flat=True),
            ["Fremdfeuer", "Feuerball"],
        )

    def test_the_rules_page_lists_the_origins_with_spells_in_its_brand(self):
        for character, world, origins in (
            # A character sees its unlocked origins, empty ones too.
            (self.character, self.brand, [("Arkan", 1), ("Eis", 0)]),
            # The world brand's rules page: only origins with its spells.
            (None, self.brand, [("Arkan", 1)]),
            # The generic brand shows every active extension's spells.
            (None, None, [("Arkan", 2), ("Eis", 1)]),
        ):
            with self.subTest(character=character, world=world):
                panes = self.spell_object(character, world).category_panes
                self.assertEqual([(pane.label, pane.total) for pane in panes], origins)

    def spell_template(self, name, *modifiers, category=None):
        from apps.magic.models import SpellTemplate, SpellTemplateCategory

        template = SpellTemplate.objects.create(
            name_de=name,
            category=category
            or SpellTemplateCategory.objects.create(name_de=f"Kategorie {name}"),
            spell_point_cost=1,
        )
        template.extensions.add(self.world)
        for fields in modifiers:
            template.spelltemplatemodifier_set.create(**fields)
        return template

    def test_a_new_affinity_school_or_shape_replaces_the_old_one(self):
        from apps.magic.models import SpellShape

        cone = self.templates["Kegel"]
        cloud = self.spell_template(
            "Wolke",
            {"shape_change": SpellShape.objects.create(name_de="Wolke")},
            {"attribute": "arcana_cost", "attribute_modifier": 1},
        )
        quick = self.spell_template(
            "Schnell", {"attribute": "actions", "attribute_modifier": -1}
        )
        # A template added twice before the rule (or by the sheet copy), then rows in
        # the order they were added: the latest shape counts.
        for template in (cone, cone, cloud):
            self.row.characterspelltemplate_set.create(spell_template=template)
        self.assertEqual(str(self.row.shape), "Wolke")
        self.assertEqual(self.row.arcana_cost, 2)

        menu = self.client.get(
            reverse("characters:xhr_add_spell_template", kwargs={"pk": self.row.pk})
        ).context["menu"]
        offers = {
            str(offer.template): offer
            for group in menu.groups
            for offer in group.offers
        }
        self.assertEqual(offers["Kegel"].replaces, ["Wolke"])
        self.assertEqual(offers["Schnell"].replaces, [])
        # Kegel back: the shape changes, and Wolke's arcana goes with it.
        effects = {str(e.label): (e.before, e.after) for e in offers["Kegel"].effects}
        self.assertEqual(effects["Form"][1].name, "Kegel")
        self.assertEqual(effects["Arkana"], (2, 1))

        url = reverse(
            "characters:xhr_add_spell_template", kwargs={"pk": self.character.pk}
        )
        for template in (cone, quick, quick):
            self.client.post(
                url,
                {"spell_template_pk": template.pk, "character_spell_pk": self.row.pk},
            )
        # Kegel replaced both shape rows (Kegel twice, Wolke); Schnell stacks.
        self.assertEqual(
            sorted(
                self.row.characterspelltemplate_set.values_list(
                    "spell_template__name_de", flat=True
                )
            ),
            ["Kegel", "Schnell", "Schnell"],
        )
        self.assertEqual((str(self.row.shape), self.row.arcana_cost), ("Kegel", 1))

    def test_cast_spends_arcana_and_says_so_when_there_is_too_little(self):
        sidebar = reverse(
            "characters:xhr_sidebar",
            kwargs={"pk": self.row.pk, "sidebar_template": "spell"},
        )
        cast = reverse("characters:cast_spell", kwargs={"pk": self.row.pk})
        cost = self.row.arcana_cost
        for arcana, can_cast in ((0, False), (cost, True)):
            with self.subTest(arcana=arcana):
                type(self.character).objects.filter(pk=self.character.pk).update(
                    arcana=arcana
                )
                response = self.client.get(sidebar)
                self.assertEqual(response.context["can_cast"], can_cast)
                # The Cast button posts to the cast view (action_trigger.js).
                self.assertContains(response, f'data-action-trigger-url="{cast}"')
                with patch("apps.characters.views.magic.roll_and_send") as roll:
                    response = self.client.post(cast)
                self.character.refresh_from_db()
                if can_cast:
                    self.assertEqual(response.status_code, 302)
                    self.assertEqual(self.character.arcana, 0)
                    roll.assert_called_once()
                else:
                    # Refused with a message the sidebar shows, nothing spent.
                    self.assertEqual(response.status_code, 409)
                    self.assertIn("Arkana", response.json()["error"])
                    self.assertEqual(self.character.arcana, 0)
                    roll.assert_not_called()

    def test_actions_and_arcana_cost_stay_at_one(self):
        quick = self.spell_template(
            "Schnell", {"attribute": "actions", "attribute_modifier": -1}
        )
        easy = self.spell_template(
            "Einfach", {"attribute": "arcana_cost", "attribute_modifier": -3}
        )
        for template in (quick, quick, easy):
            self.row.characterspelltemplate_set.create(spell_template=template)
        self.assertEqual((self.row.actions, self.row.arcana_cost), (1, 1))
        # The modal reads the same rule: one more "Schnell" leaves the actions at 1.
        menu = self.client.get(
            reverse("characters:xhr_add_spell_template", kwargs={"pk": self.row.pk})
        ).context["menu"]
        (effect,) = next(
            offer.effects
            for group in menu.groups
            for offer in group.offers
            if str(offer.template) == "Schnell"
        )
        self.assertEqual((effect.before, effect.after, effect.amount), (1, 1, -1))

    def test_spell_templates_are_offered_within_the_extensions(self):
        modal = reverse("characters:xhr_add_spell_template", kwargs={"pk": self.row.pk})
        # Only who may edit the character opens the modal, as only they add.
        self.client.force_login(User.objects.create_user("spell-stranger"))
        self.assertEqual(self.client.get(modal).status_code, 403)
        self.client.force_login(self.owner)
        response = self.client.get(modal)
        self.assertEqual(
            [
                (str(group.category), [str(offer.template) for offer in group.offers])
                for group in response.context["menu"].groups
            ],
            [("Form", ["Kegel"])],
        )
        url = reverse(
            "characters:xhr_add_spell_template", kwargs={"pk": self.character.pk}
        )
        for name, status in (("Fremdkegel", 404), ("x", 404), ("Kegel", 302)):
            with self.subTest(template=name):
                pk = self.templates[name].pk if name in self.templates else name
                response = self.client.post(
                    url, {"spell_template_pk": pk, "character_spell_pk": self.row.pk}
                )
                self.assertEqual(response.status_code, status)
                if status == 404:
                    # The modal shows a short message, not the site's error page.
                    self.assertTemplateUsed(
                        response, "characters/modals/_spell_template_error.html"
                    )
        # Adding leads back to the modal (it stays open), the added template marked.
        self.assertEqual(response.url, f"{modal}?added={self.templates['Kegel'].pk}")
        menu = self.client.get(response.url).context["menu"]
        self.assertEqual(
            [(o.added, g.open) for g in menu.groups for o in g.offers], [(True, True)]
        )
        self.client.force_login(User.objects.create_user("spell-intruder"))
        response = self.client.post(
            url,
            {
                "spell_template_pk": self.templates["Kegel"].pk,
                "character_spell_pk": self.row.pk,
            },
        )
        self.assertEqual(response.status_code, 403)
        self.assertTrue(response.context["forbidden"])
        self.client.force_login(self.owner)
        self.assertEqual(
            list(
                self.row.characterspelltemplate_set.values_list(
                    "spell_template__name_de", flat=True
                )
            ),
            ["Kegel"],
        )
        # The modal then shows it as applied and its shape as the spell's own; adding it
        # again would replace it, so the range stays.
        menu = self.client.get(modal).context["menu"]
        (offer,) = menu.groups[0].offers
        effects = {str(effect.label): effect for effect in offer.effects}
        self.assertEqual(offer.applied, 1)
        self.assertTrue(effects["Form"].active)
        reach = self.row.range
        self.assertEqual(
            (effects["Reichweite"].before, effects["Reichweite"].after),
            (reach, reach),
        )
        self.assertEqual(menu.applied, [("Kegel", 1)])
        row = type(self.row).objects.get(pk=self.row.pk)
        self.assertEqual(
            [value for _label, value in menu.stats],
            [
                row.power,
                row.range,
                row.actions,
                row.arcana_cost,
                row.variant,
                row.spell_type,
                row.shape,
            ],
        )


class CharacterObjectQueryTests(TestCase):
    """Adding or buying resolves the object with one catalog query, however
    many categories the character has."""

    @classmethod
    def setUpTestData(cls):
        cls.owner = User.objects.create_user("query-owner")
        cls.character = make_character(cls.owner)
        cls.extension = Extension.objects.create(
            name_de="Query world", identifier="query-world", type="w"
        )
        cls.character.extensions.add(cls.extension)
        cls.unit = CurrencyMapUnit.objects.create(
            currency_map=cls.character.currency_map, name_de="Copper", is_common=True
        )
        cls.character.charactercurrency_set.create(
            currency_map_unit=cls.unit, quantity=100
        )

    def setUp(self):
        self.client.force_login(self.owner)

    def item(self, category_name, price=1):
        item_type, _ = ItemType.objects.get_or_create(name_de=category_name)
        item = Item.objects.create(
            name_de=f"{category_name} item", type=item_type, weight=1, price=price
        )
        item.extensions.add(self.extension)
        return item

    def queries(self, action, item):
        url = reverse(
            "characters:xhr_character_objects",
            kwargs={"pk": self.character.pk, "object_type": "item"},
        )
        with CaptureQueriesContext(connection) as context:
            response = self.client.post(url, {"action": action, "object_id": item.pk})
        self.assertEqual(response.status_code, 302)
        return len(context)

    def test_adding_and_buying_cost_the_same_queries_for_any_number_of_categories(self):
        from apps.characters.character_objects import CharacterObject

        for action in ("add", "buy"):
            with self.subTest(action=action):
                few = self.queries(action, self.item(f"{action} first"))
                for number in range(5):
                    self.item(f"{action} more {number}")
                many = self.queries(action, self.item(f"{action} last"))
                self.assertEqual(few, many)

        # Buying resolves the object once.
        money = self.character.charactercurrency_set.get().quantity
        item = self.item("Tools", price=3)
        with patch.object(
            CharacterObject,
            "catalog",
            autospec=True,
            side_effect=CharacterObject.catalog,
        ) as catalog:
            self.queries("buy", item)

        self.assertEqual(catalog.call_count, 1)
        self.assertTrue(self.character.characteritem_set.filter(item=item).exists())
        self.assertEqual(self.character.charactercurrency_set.get().quantity, money - 3)


class CharacterObjectPickerQueryTests(TestCase):
    """The add picker's queries grow with its categories, not with its cards."""

    @classmethod
    def setUpTestData(cls):
        cls.owner = User.objects.create_user("picker-owner")
        cls.character = make_character(cls.owner)
        cls.extension = Extension.objects.create(
            name_de="Picker world", identifier="picker-world", type="w"
        )
        cls.character.extensions.add(cls.extension)
        CurrencyMapUnit.objects.create(
            currency_map=cls.character.currency_map, name_de="Copper", is_common=True
        )
        cls.keyword = Keyword.objects.create(
            identifier="picker-sharp", name_de="Scharf"
        )
        cls.attack_mode = AttackMode.objects.create(name_de="Hieb")
        cls.attribute = Attribute.objects.create(
            name_de="Picker strength", identifier="picker-strength", kind="phy"
        )

    def setUp(self):
        self.client.force_login(self.owner)

    def add_item(self, category):
        item_type, _ = ItemType.objects.get_or_create(name_de=category)
        item = Item.objects.create(
            name_de=f"{category} item",
            type=item_type,
            weight=1,
            price=1,
            created_by=self.owner,
        )
        item.extensions.add(self.extension)

    def add_weapon(self, category):
        weapon_type, _ = WeaponType.objects.get_or_create(name_de=category)
        weapon = Weapon.objects.create(
            name_de=f"{category} weapon",
            type=weapon_type,
            weight=1,
            price=1,
            created_by=self.owner,
        )
        weapon.extensions.add(self.extension)
        weapon.weaponkeyword_set.create(keyword=self.keyword, value=1)
        weapon.attack_modes.add(self.attack_mode)

    def add_template(self, category):
        template_category, _ = TemplateCategory.objects.get_or_create(name_de=category)
        template = Template.objects.create(
            name_de=f"{category} template",
            category=template_category,
            cost=1,
            created_by=self.owner,
        )
        template.extensions.add(self.extension)
        template.templatemodifier_set.create(
            attribute=self.attribute, attribute_modifier=1, allows_priest_actions=True
        )

    def add_foe(self, category, **fields):
        from apps.armory.models import ProtectionType
        from apps.rules.models import Foe, FoeResistanceOrWeakness, FoeType

        foe_type, _ = FoeType.objects.get_or_create(name_de=category)
        foe = Foe.objects.create(
            name_de=f"{category} foe", type=foe_type, created_by=self.owner, **fields
        )
        foe.extensions.add(self.extension)
        foe.foeaction_set.create(name_de="Biss", effect_de="Schaden")
        foe.foefeature_set.create(name_de="Rudel", description_de="Zu viert.")
        foe.foeprotection_set.create(
            protection_type=ProtectionType.objects.get_or_create(name_de="Normal")[0]
        )
        resistance, _ = FoeResistanceOrWeakness.objects.get_or_create(name_de="Feuer")
        foe.resistances.add(resistance)
        return foe

    def picker(self, object_type, **params):
        """The modal of ``object_type``, or with ``params`` one of its own
        requests (``?pane=…``, ``?search=1``), and its number of queries."""
        url = reverse(
            "characters:xhr_character_objects",
            kwargs={"pk": self.character.pk, "object_type": object_type},
        )
        with CaptureQueriesContext(connection) as context:
            response = self.client.get(url, params)
        self.assertEqual(response.status_code, 200)
        return response, len(context)

    def test_picker_queries_grow_neither_with_cards_nor_with_categories(self):
        ItemType.objects.create(name_de="Empty")
        for object_type, add in (
            ("item", self.add_item),
            ("weapon", self.add_weapon),
            ("template", self.add_template),
            ("foe", self.add_foe),
        ):
            with self.subTest(object_type=object_type):
                for category in ("Tools", "Rope"):
                    add(category)

                def requests(object_type=object_type):
                    """The modal and the tab "Tools" loading as it opens."""
                    modal, modal_queries = self.picker(object_type)
                    tools = next(
                        pane
                        for pane in modal.context["character_object"].panes
                        if pane.label == "Tools"
                    )
                    tab, tab_queries = self.picker(object_type, pane=tools.key)
                    return modal, tab, (modal_queries, tab_queries)

                _modal, _tab, few = requests()
                for _number in range(4):
                    for category in ("Tools", "Rope", "Chain"):
                        add(category)
                modal, tab, many = requests()
                self.assertEqual(few, many)
                # Each category with cards is a tab once, empty ones not at all;
                # only the open tab comes with its cards, the others load as they
                # open. Cards of the same name come in the order of their ids.
                self.assertEqual(
                    sorted(
                        (pane.label, pane.total)
                        for pane in modal.context["character_object"].panes
                    ),
                    [("Chain", 4), ("Rope", 5), ("Tools", 5)],
                )
                inline = [pane.key for pane, page in modal.context["panes"] if page]
                self.assertEqual(inline, [modal.context["initial_pane"]])
                ids = [card.pk for card in tab.context["page"].objects]
                self.assertEqual(len(ids), 5)
                self.assertEqual(ids, sorted(ids))
                self.assertContains(tab, f"Tools {object_type}", count=5)

    def test_someone_elses_character_gets_neither_tabs_nor_searches(self):
        self.add_item("Tools")
        url = reverse(
            "characters:xhr_character_objects",
            kwargs={"pk": self.character.pk, "object_type": "item"},
        )
        key = str(ItemType.objects.get(name_de="Tools").pk)
        self.client.force_login(User.objects.create_user("picker-stranger"))
        for params in ({}, {"pane": key}, {"search": "1", "q": "tools"}):
            with self.subTest(params=params):
                response = self.client.get(url, params)
                self.assertEqual(response.status_code, 403)
                self.assertNotContains(response, "Tools item", status_code=403)

    def test_the_list_carries_its_load_error_in_the_readers_language(self):
        self.add_item("Tools")
        self.client.cookies["django_language"] = "de"
        modal, _queries = self.picker("item")
        self.assertContains(
            modal, 'data-load-error-label="Die Karten ließen sich nicht laden."'
        )
        self.assertContains(modal, 'data-retry-label="Erneut versuchen"')

    def test_the_list_answers_its_tabs_and_searches(self):
        from apps.characters.character_objects import PAGE_SIZE

        for _number in range(PAGE_SIZE + 1):
            self.add_item("Tools")
        self.add_item("Rope")
        modal, _queries = self.picker("item")
        keys = {
            pane.label: pane.key for pane in modal.context["character_object"].panes
        }

        # A tab's cards come a page at a time; "Show more" asks from its offset.
        first, _queries = self.picker("item", pane=keys["Tools"])
        page = first.context["page"]
        self.assertEqual((len(page.objects), page.has_more), (PAGE_SIZE, True))
        self.assertContains(first, f'data-offset="{PAGE_SIZE}"')
        rest, _queries = self.picker("item", pane=keys["Tools"], offset=PAGE_SIZE)
        self.assertEqual(len(rest.context["page"].objects), 1)
        self.assertFalse(rest.context["page"].has_more)
        # An offset past any list or not a number gives a page, not an error.
        for offset, shown in (("99999999999999999999", 0), ("nonsense", PAGE_SIZE)):
            with self.subTest(offset=offset):
                response, _queries = self.picker(
                    "item", pane=keys["Tools"], offset=offset
                )
                self.assertEqual(len(response.context["page"].objects), shown)
        url = reverse(
            "characters:xhr_character_objects",
            kwargs={"pk": self.character.pk, "object_type": "item"},
        )
        self.assertEqual(self.client.get(url, {"pane": "nope"}).status_code, 404)

        # A search answers with the matches per tab and the tab to show with its
        # first cards: the open one while it has a match, else the first that has.
        answer, _queries = self.picker("item", search=1, q=" rope ", open=keys["Tools"])
        data = answer.json()
        self.assertEqual(
            data,
            {
                "counts": {keys["Tools"]: 0, keys["Rope"]: 1},
                "open": keys["Rope"],
                "narrowed": True,
                "query": "q=rope",
                "html": data["html"],
            },
        )
        self.assertIn("Rope item", data["html"])

    def test_a_players_foe_picker_queries_do_not_grow_with_homebrew_foes(self):
        # A player in a campaign whose game master brewed foes the players
        # see, with motives: whether a card shows them costs no query.
        from apps.campaigns.models import Campaign
        from apps.rules.models import Foe

        game_master = User.objects.create_user("picker-gm")
        campaign = Campaign.objects.create(
            name="Picker campaign",
            created_by=game_master,
            world_extension=self.extension,
            epoch_extension=Extension.objects.create(
                name_de="Picker epoch", identifier="picker-epoch", type="e"
            ),
            currency_map=self.character.currency_map,
        )
        self.character.campaign = campaign
        self.character.save(update_fields=["campaign"])

        def brew(number):
            for index in range(number):
                self.add_foe(
                    "Brewed",
                    is_homebrew=True,
                    homebrew_campaign=campaign,
                    visible_to_players=True,
                    motives_and_tactics_de=f"Lauert {index}.",
                )
            Foe.objects.filter(homebrew_campaign=campaign).update(
                created_by=game_master
            )

        def pickers():
            player = self.picker("foe")
            self.client.force_login(game_master)
            gm = self.picker("foe")
            self.client.force_login(self.owner)
            return player, gm

        brew(2)
        (_response, few), (_gm_response, gm_few) = pickers()
        brew(4)
        (response, many), (gm_response, gm_many) = pickers()
        self.assertEqual((few, gm_few), (many, gm_many))
        self.assertContains(response, "Brewed foe", count=6)
        # The game master reads the motives, the player does not.
        self.assertNotContains(response, "Lauert")
        self.assertContains(gm_response, "Lauert", count=6)

    def test_foe_filters_offer_what_the_foes_have_and_narrow_on_the_server(self):
        bear = self.add_foe("Beasts", role="bruiser", tier=2)
        self.add_foe("Undead", role="minion", tier=1)
        self.add_foe("Spirits")

        response, queries = self.picker("foe")

        character_object = response.context["character_object"]
        # The list offers the filters with one query of their own over the
        # list's scope, however many foes it lists ...
        from apps.characters.character_objects import FoeObject

        with patch.object(FoeObject, "card_filters", new=property(lambda self: [])):
            _response, without_filters = self.picker("foe")
        self.assertEqual(queries, without_filters + 1)
        self.assertEqual(
            [
                (f.param, [value for value, _label in f.choices])
                for f in response.context["card_filters"]
            ],
            # In the order of the roles and tiers, only what the foes have.
            [("role", ["minion", "bruiser"]), ("tier", ["1", "2"])],
        )
        # ... and the server narrows the tabs by them.
        answer, _queries = self.picker("foe", search=1, role="bruiser", tier="2")
        beasts = str(bear.type_id)
        self.assertEqual(
            {key: count for key, count in answer.json()["counts"].items() if count},
            {beasts: 1},
        )
        tab, _queries = self.picker("foe", pane=beasts, role="minion")
        self.assertEqual(tab.context["page"].objects, [])
        self.assertEqual(character_object.pane(beasts).total, 1)


class CharacterObjectModifierSearchTests(TestCase):
    """A search of the card lists also finds what an object's modifier list
    names (``character_objects.modifier_q``): templates, quirks, riot gear and
    body modifications."""

    @classmethod
    def setUpTestData(cls):
        from apps.armory.models import RiotGear, RiotGearType
        from apps.body_modifications.models import (
            BodyModification,
            BodyModificationType,
        )
        from apps.horror.models import Quirk, QuirkCategory
        from apps.magic.models import SpellOrigin
        from apps.rules.models import Knowledge, Skill

        owner = User.objects.create_user("modifier-search")
        cls.character = make_character(owner)
        cls.extension = Extension.objects.create(
            name_de="Modifier world", identifier="modifier-world", type="w"
        )
        cls.character.extensions.add(cls.extension)
        cls.quickness = Attribute.objects.create(
            name_de="Schnelligkeit",
            name_en="Quickness",
            identifier="modifier-quickness",
            kind="phy",
        )
        # No English name: an English reader sees, and finds, the German one.
        cls.toughness = Attribute.objects.create(
            name_de="Zähigkeit", identifier="modifier-toughness", kind="phy"
        )
        cls.quick_draw = Skill.objects.create(
            name_de="Schnellziehen",
            name_en="Quick draw",
            kind="p",
            reference_attribute_1=cls.quickness,
        )
        cls.herbs = Knowledge.objects.create(
            name_de="Kräuterkunde", name_en="Herbalism", skill=cls.quick_draw
        )
        cls.druids = SpellOrigin.objects.create(name_de="Druidisch", name_en="Druidic")
        category = TemplateCategory.objects.create(name_de="Vorteile", sort_order=1)

        def template(name, *modifiers):
            template = Template.objects.create(name_de=name, category=category)
            template.extensions.add(cls.extension)
            for modifier in modifiers:
                template.templatemodifier_set.create(**modifier)
            return template

        # Two rows that both match "schnell": the template is still listed once.
        cls.sprinter = template(
            "Sprinter",
            {"attribute": cls.quickness, "attribute_modifier": 1},
            {"skill": cls.quick_draw, "skill_modifier": 2},
        )
        cls.tough = template(
            "Zäh", {"attribute": cls.toughness, "attribute_modifier": 1}
        )
        cls.herbalist = template(
            "Kräuterweib", {"knowledge": cls.herbs, "knowledge_modifier": 1}
        )
        cls.druid = template("Druide", {"unlocks_spell_origin": cls.druids})
        cls.healthy = template(
            "Gesund", {"aspect": "base_max_health", "aspect_modifier": 2}
        )
        # Rows the card does not list (no amount, or 0) find nothing.
        cls.unlisted = template(
            "Unscheinbar",
            {"attribute": cls.quickness, "attribute_modifier": 0},
            {"skill": cls.quick_draw},
            {"aspect": "base_max_health"},
        )

        cls.quirk = Quirk.objects.create(
            name_de="Hektisch", category=QuirkCategory.objects.create(name_de="Geist")
        )
        cls.quirk.quirkmodifier_set.create(
            attribute=cls.quickness, attribute_modifier=1
        )
        cls.riot_gear = RiotGear.objects.create(
            name_de="Laufschuhe",
            type=RiotGearType.objects.create(name_de="Schuhe"),
            weight=1,
            price=1,
        )
        cls.riot_gear.extensions.add(cls.extension)
        cls.riot_gear.riotgearmodifier_set.create(
            attribute=cls.quickness, attribute_modifier=1
        )
        cls.body_modification = BodyModification.objects.create(
            name_de="Reflexbooster",
            type=BodyModificationType.objects.create(name_de="Nerven"),
            price=1,
        )
        cls.body_modification.extensions.add(cls.extension)
        cls.body_modification.bodymodificationmodifier_set.create(
            attribute=cls.quickness, attribute_modifier=1
        )

    def listing(self, object_type="template"):
        from apps.characters.character_objects import get_character_object_class

        request = RequestFactory().get("/")
        request.world = None
        request.user = self.character.created_by
        return get_character_object_class(object_type)(request, self.character)

    def found(self, q, object_type="template"):
        listing = self.listing(object_type)
        objects = listing.narrow(listing.child_model.objects.all(), q)
        return sorted(str(obj.name) for obj in objects)

    def test_templates_are_found_by_the_names_their_modifiers_list(self):
        from django.utils import translation

        expected = {
            "de": {
                "schnelligkeit": ["Sprinter"],
                # The attribute and the skill of one template: listed once.
                "schnell": ["Sprinter"],
                "kräuter": ["Kräuterweib"],
                "druid": ["Druide"],
                "lebenspunkte": ["Gesund"],
                "zähigkeit": ["Zäh"],
            },
            "en": {
                "quickness": ["Sprinter"],
                "quick": ["Sprinter"],
                "herbal": ["Kräuterweib"],
                "druidic": ["Druide"],
                "max health": ["Gesund"],
                # The German name where the English one is missing.
                "zähigkeit": ["Zäh"],
            },
        }
        for language, searches in expected.items():
            for q, names in searches.items():
                with self.subTest(language=language, q=q):
                    with translation.override(language):
                        self.assertEqual(self.found(q), names)

    def test_a_template_with_two_matching_modifiers_counts_once(self):
        listing = self.listing()
        category = str(self.sprinter.category_id)
        self.assertEqual(listing.counts("schnell")[category], 1)
        self.assertEqual(
            [
                template.name
                for template in listing.pane_page(category, "schnell").objects
            ],
            ["Sprinter"],
        )

    def test_the_modifier_names_cost_the_search_no_query(self):
        from apps.characters.character_objects import CharacterObject

        def queries(listing):
            listing.panes  # noqa: B018 (the tabs, built before the counted part)
            category = str(self.sprinter.category_id)
            with CaptureQueriesContext(connection) as context:
                counts = listing.counts("sprinter")
                page = listing.pane_page(category, "sprinter")
            # Both find the template by its name.
            self.assertEqual(counts[category], 1)
            self.assertEqual(len(page.objects), 1)
            return len(context)

        plain = self.listing()
        plain.modifier_model = CharacterObject.modifier_model
        self.assertEqual(queries(self.listing()), queries(plain))

    def test_quirks_riot_gear_and_body_modifications_are_found_by_them_too(self):
        for object_type, name in (
            ("quirk", "Hektisch"),
            ("riot_gear", "Laufschuhe"),
            ("body_modification", "Reflexbooster"),
        ):
            with self.subTest(object_type=object_type):
                self.assertEqual(self.found("schnelligkeit", object_type), [name])


class CharacterObjectSearchTests(TestCase):
    """The lazy card list's panes, search, filters and pages
    (``CharacterObject.panes``, ``counts``, ``pane_page``, ``read_search``)."""

    @classmethod
    def setUpTestData(cls):
        from apps.campaigns.models import Campaign
        from apps.rules.models import Foe, FoeType

        cls.owner = User.objects.create_user("search-player")
        cls.game_master = User.objects.create_user("search-gm")
        cls.extension = Extension.objects.create(
            name_de="Suchwelt", identifier="search-world", type="w"
        )
        cls.campaign = Campaign.objects.create(
            name="Search campaign",
            created_by=cls.game_master,
            world_extension=cls.extension,
            epoch_extension=Extension.objects.create(
                name_de="Suchepoche", identifier="search-epoch", type="e"
            ),
            currency_map=CurrencyMap.objects.create(name="Search coins"),
        )
        cls.character = make_character(cls.owner, campaign=cls.campaign)
        cls.character.extensions.add(cls.extension)
        cls.beasts = FoeType.objects.create(name_de="Tiere", name_en="Beasts")
        cls.people = FoeType.objects.create(name_de="Leute", name_en="People")

        def foe(name_de, foe_type, name_en="", **fields):
            foe = Foe.objects.create(
                name_de=name_de, name_en=name_en, type=foe_type, **fields
            )
            foe.extensions.add(cls.extension)
            return foe

        cls.foe = foe
        cls.wolf = foe("Grauer Wolf", cls.beasts, "Grey wolf", role="bruiser", tier=2)
        cls.wolf.foeaction_set.create(name_de="Biss")
        cls.wolf.foeaction_set.create(name_de="Bisswunde")
        cls.raven = foe("Rabe", cls.beasts, "Raven", role="skulk", tier=1)
        # No English name: an English reader sees the German one.
        cls.crow = foe("Krähe", cls.beasts)
        cls.hunter = foe(
            "Jägerin", cls.people, motives_and_tactics_de="Jagt den Wolf heimlich."
        )
        cls.brewed = foe(
            "Gebrauter Wolf",
            cls.people,
            is_homebrew=True,
            homebrew_campaign=cls.campaign,
            visible_to_players=True,
        )
        cls.hidden = foe(
            "Versteckter Wolf",
            cls.people,
            is_homebrew=True,
            homebrew_campaign=cls.campaign,
            visible_to_players=False,
        )

    def foes(self, user=None):
        from apps.characters.character_objects import FoeObject

        request = RequestFactory().get("/")
        request.world = None
        request.user = user or self.owner
        return FoeObject(request, self.character, campaign=self.campaign)

    def test_search_is_a_case_insensitive_substring_of_the_search_fields(self):
        foes = self.foes()
        beasts, people = str(self.beasts.pk), str(self.people.pk)

        # By name; the hunter's motives ("Wolf") are not searchable.
        self.assertEqual(foes.counts("WOLF"), {"homebrew": 1, beasts: 1, people: 0})
        # An action matches, twice, and lists the wolf once.
        self.assertEqual(foes.counts("biss")[beasts], 1)
        page = foes.pane_page(beasts, "biss")
        self.assertEqual(page.objects, [self.wolf])
        # The category's name, and nothing for a miss.
        self.assertEqual(foes.counts("tiere")[beasts], 3)
        self.assertEqual(foes.counts("nirgends"), {"homebrew": 0, beasts: 0, people: 0})

    def test_a_foe_hidden_in_the_characters_world_is_not_offered(self):
        epoch = self.campaign.epoch_extension
        neighbour = Extension.objects.create(
            name_de="Nachbarwelt", identifier="search-neighbour", type="w"
        )
        ghost = self.foe("Geist", self.beasts)
        ghost.extensions.set([epoch])
        ghost.hidden_in_worlds.add(self.extension)
        beasts = str(self.beasts.pk)

        for world, offered in ((self.extension, False), (neighbour, True)):
            with self.subTest(world=world):
                self.character.extensions.set([world, epoch])
                foes = self.foes()
                self.assertEqual(foes.counts("geist").get(beasts, 0), int(offered))
                self.assertEqual(
                    ghost in foes.objects_of_categories([self.beasts]), offered
                )
                self.assertEqual(ghost in foes.catalog(), offered)

    def test_translated_fields_match_as_the_reader_sees_them(self):
        foes = self.foes()
        beasts = str(self.beasts.pk)

        def names(q):
            return {foe.name_de for foe in foes.pane_queryset(beasts, q)}

        with translation.override("en"):
            self.assertEqual(names("raven"), {"Rabe"})
            self.assertEqual(names("rabe"), set())
            self.assertEqual(names("krähe"), {"Krähe"})
            self.assertEqual(foes.counts("beasts")[beasts], 3)
        with translation.override("de"):
            self.assertEqual(names("rabe"), {"Rabe"})
            self.assertEqual(names("raven"), set())

    def test_the_homebrew_pane_shows_what_the_viewer_may_see(self):
        player, game_master = self.foes(), self.foes(self.game_master)

        self.assertEqual(player.pane("homebrew").total, 1)
        self.assertEqual(game_master.pane("homebrew").total, 2)
        self.assertEqual(player.counts("versteckt")["homebrew"], 0)
        self.assertEqual(game_master.counts("versteckt")["homebrew"], 1)
        self.assertEqual(list(player.pane_queryset("homebrew", "wolf")), [self.brewed])
        # Anonymous viewers get no homebrew pane, unknown keys a 404.
        from django.contrib.auth.models import AnonymousUser
        from django.http import Http404

        self.assertNotIn("homebrew", self.foes(AnonymousUser()).counts())
        with self.assertRaises(Http404):
            player.pane("12345")

    def test_filters_narrow_by_their_offered_choices_only(self):
        foes = self.foes()
        beasts = str(self.beasts.pk)

        q, chosen = foes.read_search(
            {"q": "  a" * 60, "role": "bruiser", "tier": "9", "world": "x"}
        )
        self.assertEqual(len(q), 100)
        self.assertEqual(chosen, {"role": "bruiser"})
        self.assertEqual(foes.query_string("", chosen), "role=bruiser")
        self.assertEqual(foes.read_search({"role": "", "tier": "zwei"}), ("", {}))

        self.assertEqual(foes.counts("", {"role": "bruiser"})[beasts], 1)
        self.assertEqual(foes.counts("", {"tier": "1"})[beasts], 1)
        self.assertEqual(
            [
                (f.param, [value for value, _label in f.choices])
                for f in foes.card_filters
            ],
            [("role", ["bruiser", "skulk"]), ("tier", ["1", "2"])],
        )

    def test_panes_come_in_pages_in_list_order(self):
        from apps.characters.character_objects import PAGE_SIZE

        for number in range(PAGE_SIZE + 3):
            self.foe(f"Spatz {number}", self.beasts)
        foes = self.foes()
        beasts = str(self.beasts.pk)

        first = foes.pane_page(beasts)
        second = foes.pane_page(beasts, offset=first.next_offset)

        self.assertEqual((len(first.objects), first.has_more), (PAGE_SIZE, True))
        self.assertEqual((len(second.objects), second.has_more), (6, False))
        # By name: "Spatz 10" before "Spatz 2".
        self.assertEqual(
            [foe.name for foe in first.objects + second.objects],
            ["Grauer Wolf", "Krähe", "Rabe"] + sorted(f"Spatz {n}" for n in range(33)),
        )
        self.assertEqual(
            [foe.name for foe in foes.pane_page(beasts, "spatz", offset=30).objects],
            ["Spatz 7", "Spatz 8", "Spatz 9"],
        )

    def test_pages_of_cards_with_the_same_name_neither_repeat_nor_skip_one(self):
        from apps.characters.character_objects import PAGE_SIZE

        same = [self.foe("Spatz", self.beasts).pk for _number in range(PAGE_SIZE + 3)]
        foes = self.foes()
        beasts = str(self.beasts.pk)

        first = foes.pane_page(beasts, "spatz")
        second = foes.pane_page(beasts, "spatz", offset=first.next_offset)

        self.assertEqual([foe.pk for foe in first.objects + second.objects], same)

    def test_tabs_and_cards_come_in_the_readers_alphabetical_order(self):
        from django.utils import translation

        # Upper and lower case and umlauts do not matter: the database's own
        # C collation would put "Äffchen" and "ape" last.
        self.foe("Äffchen", self.beasts, "ape")
        self.foe("Zecke", self.beasts, "Tick")
        expected = {
            "de": (
                ["Leute", "Tiere"],
                ["Äffchen", "Grauer Wolf", "Krähe", "Rabe", "Zecke"],
            ),
            # Without an English name the German one counts, as shown.
            "en": (
                ["Beasts", "People"],
                ["ape", "Grey wolf", "Krähe", "Raven", "Tick"],
            ),
        }
        for language, (tabs, cards) in expected.items():
            with self.subTest(language=language), translation.override(language):
                foes = self.foes()
                self.assertEqual([pane.label for pane in foes.category_panes], tabs)
                page = foes.pane_page(str(self.beasts.pk))
                self.assertEqual([foe.name for foe in page.objects], cards)
                # The first tab in that order opens, by itself and after a search.
                first = foes.category_panes[0].key
                self.assertEqual(foes.initial_pane, first)
                self.assertEqual(foes.search_response("", {})["open"], first)

    def test_every_object_types_tabs_and_cards_are_in_name_order(self):
        from django.db.models.functions import Collate

        from apps.characters import character_objects

        for object_class in character_objects.CharacterObject.__subclasses__():
            if not object_class.on_sheet:  # its tabs are the mount kinds
                continue
            with self.subTest(object_type=object_class.object_type):
                listing = object_class(RequestFactory().get("/"), self.character)
                for qs in (
                    listing.order_categories(object_class.model.objects.all()),
                    listing.in_list_order(object_class.child_model.objects.all()),
                ):
                    by_name, by_id = qs.query.order_by
                    self.assertIsInstance(by_name.expression, Collate)
                    self.assertEqual(by_id, "pk")
                    self.assertIn("name_de", str(qs.query))

    def test_the_open_pane_follows_the_tabs_rule(self):
        from apps.characters.character_objects import choose_open_pane

        counts = {"homebrew": 2, "7": 0, "12": 3, "15": 1}
        self.assertEqual(choose_open_pane(counts, "15"), "15")
        self.assertEqual(choose_open_pane(counts, "homebrew"), "homebrew")
        self.assertEqual(choose_open_pane(counts, "7"), "12")
        self.assertEqual(choose_open_pane(counts, None), "12")
        self.assertEqual(choose_open_pane(counts, "create"), "create")
        # Homebrew alone is never chosen by itself.
        self.assertIsNone(choose_open_pane({"homebrew": 2, "7": 0}, "7"))

        foes = self.foes()
        response = foes.search_response("rabe", {}, str(self.people.pk))
        self.assertEqual(
            response,
            {
                "counts": {
                    "homebrew": 0,
                    str(self.beasts.pk): 1,
                    str(self.people.pk): 0,
                },
                "open": str(self.beasts.pk),
                "narrowed": True,
                "query": "q=rabe",
            },
        )
        # At first the first category is open, without categories the form.
        self.assertEqual(foes.initial_pane, foes.panes[1].key)
        foes.omit_category_qs = True
        del foes.categories, foes.category_panes
        self.assertEqual(foes.initial_pane, "create")

    def test_queries_grow_neither_with_cards_nor_with_categories(self):
        from apps.rules.models import FoeType

        def queries():
            foes = self.foes()
            with CaptureQueriesContext(connection) as context:
                self.assertTrue(foes.panes)
                self.assertTrue(foes.card_filters)
                foes.counts("a", {"role": "bruiser"})
                foes.pane_page(foes.panes[-1].key, "a")
            return len(context)

        few = queries()
        spirits = FoeType.objects.create(name_de="Geister")
        for number in range(5):
            for foe_type in (self.beasts, self.people, spirits):
                foe = self.foe(f"Spuk {number}", foe_type)
                foe.foeaction_set.create(name_de="Heulen")
        self.assertEqual(queries(), few)


class CharacterCombatKeywordTests(TestCase):
    """The combat tab names Force like piercing, with its rule on hover."""

    def setUp(self):
        self.owner = User.objects.create_user("combat-owner")
        self.character = make_character(self.owner)
        self.client.force_login(self.owner)

    def combat(self):
        return self.client.get(
            reverse(
                "characters:xhr_detail_fragment",
                kwargs={"pk": self.character.pk, "fragment_template": "combat"},
            )
        )

    def test_force_shows_in_the_weapon_summary_with_its_rule(self):
        weapon = Weapon.objects.create(
            name_de="Streitkolben",
            type=WeaponType.objects.create(name_de="Hiebwaffen"),
            weight=2,
            price=10,
        )
        weapon.weaponkeyword_set.create(keyword=force_keyword(), value=2)
        self.character.characterweapon_set.create(weapon=weapon)

        response = self.combat()

        self.assertContains(response, "Wucht")
        self.assertContains(
            response, "verringert sich sein Schutzpool um 2, und er wird 2 m"
        )

    def test_the_sheet_fragments_query_the_same_for_more_rows(self):
        """The fragments the sheet and the table's panel load cost no query per
        weapon (keywords, modifications), item, spell (its modifications) or
        skill: more rows, the same queries."""
        from apps.armory.models import (
            Item,
            ItemType,
            WeaponModification,
            WeaponModificationType,
        )
        from apps.magic.models import (
            BaseSpell,
            SpellTemplate,
            SpellTemplateCategory,
            SpellType,
            SpellVariant,
        )
        from apps.rules.models import Skill

        keyword = force_keyword()
        core = Extension.objects.create(
            name_de="Kern", identifier="fragment-core", is_mandatory=True
        )
        weapon_type = WeaponType.objects.create(name_de="Hiebwaffen")
        item_type = ItemType.objects.create(name_de="Kram")
        mind = Attribute.objects.create(
            name_de="Geist", identifier="fragment-mind", kind="per"
        )
        spell_type = SpellType.objects.create(
            name_de="Hexerei", reference_attribute=mind
        )
        variant = SpellVariant.objects.create(name_de="Angriff")
        spell_modification = SpellTemplate.objects.create(
            name_de="Kegel",
            category=SpellTemplateCategory.objects.create(name_de="Form"),
        )
        modification_type = WeaponModificationType.objects.create(name_de="Aufsatz")

        def add(n):
            for i in range(n):
                name = f"{n}-{i}"
                weapon = Weapon.objects.create(
                    name_de=f"Keule {name}", type=weapon_type, weight=1, price=1
                )
                weapon.weaponkeyword_set.create(keyword=keyword, value=1)
                row = self.character.characterweapon_set.create(weapon=weapon)
                weapon_modification = WeaponModification.objects.create(
                    name_de=f"Dorn {name}", type=modification_type, price=1
                )
                weapon_modification.weaponmodificationkeyword_set.create(
                    keyword=keyword, value=1
                )
                row.modifications.add(weapon_modification)
                item = Item.objects.create(
                    name_de=f"Seil {name}",
                    type=item_type,
                    weight=1,
                    price=1,
                    usable_in_combat=True,
                )
                self.character.characteritem_set.create(item=item)
                spell = BaseSpell.objects.create(
                    name_de=f"Funke {name}",
                    rules_de=".",
                    type=spell_type,
                    variant=variant,
                    spell_point_cost=1,
                )
                character_spell = self.character.characterspell_set.create(spell=spell)
                character_spell.characterspelltemplate_set.create(
                    spell_template=spell_modification
                )
                skill = Skill.objects.create(
                    name_de=f"Kunde {name}",
                    kind="m",
                    reference_attribute_1=mind,
                )
                skill.extensions.add(core)
                self.character.characterskill_set.create(skill=skill)

        def queries():
            counts = {}
            for fragment in ("character", "combat", "gear", "magic"):
                url = reverse(
                    "characters:xhr_detail_fragment",
                    kwargs={"pk": self.character.pk, "fragment_template": fragment},
                )
                with CaptureQueriesContext(connection) as captured:
                    self.assertEqual(self.client.get(url).status_code, 200)
                counts[fragment] = len(captured)
            return counts

        add(1)
        one = queries()
        add(3)
        self.assertEqual(queries(), one)

    def test_weaponless_piercing_shows_when_the_character_has_some(self):
        with patch.object(
            Character, "weaponless_piercing", new_callable=PropertyMock, return_value=1
        ):
            self.assertContains(self.combat(), "Durchschlag")
        with patch.object(
            Character, "weaponless_piercing", new_callable=PropertyMock, return_value=0
        ):
            self.assertNotContains(self.combat(), "Durchschlag")

    def test_initiative_rolls_in_its_sidebar_not_on_the_tile(self):
        # Nothing in the combat tab rolls on a single click (players rolled by accident).
        self.assertNotContains(self.combat(), "data-dice-roll")

        for identifier, value in (("quickness", 4), ("deftness", 3)):
            self.character.characterattribute_set.create(
                attribute=Attribute.objects.create(
                    name_de=identifier.title(), identifier=identifier, kind="phy"
                ),
                modifier=value - 1,
            )
        url = reverse(
            "characters:xhr_sidebar",
            kwargs={"pk": self.character.pk, "sidebar_template": "initiative"},
        )
        response = self.client.get(url)
        quickness = self.character.attributes()["quickness"]
        self.assertEqual((quickness, response.context["quickness"].value), (4, 4))
        self.assertEqual(response.context["deftness"].attribute.identifier, "deftness")
        self.assertContains(response, f'data-dice-roll="{quickness}d6"')
        self.assertContains(response, 'data-dice-save-to="initiative"')

        self.client.force_login(User.objects.create_user("combat-viewer"))
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "data-dice-roll")

    def test_combat_shadows_are_the_templates_whose_rules_show_in_combat(self):
        from apps.characters.sheet_tab import combat_shadows

        category = TemplateCategory.objects.create(name_de="Talent")
        rules = "Einmal pro Kampf darf der Charakter als Reaktion parieren."
        for name, in_combat in (("Parade", True), ("Bergsteiger", False)):
            self.character.add_template(
                Template.objects.create(
                    name_de=name,
                    category=category,
                    rules_de=rules,
                    show_rules_in_combat=in_combat,
                )
            )

        (shadow,) = combat_shadows(self.character)

        self.assertEqual(
            (shadow.name, shadow.active, shadow.usage, shadow.reaction),
            ("Parade", True, "1× pro Kampf", True),
        )
        self.assertEqual(shadow.sidebar_template, "template_shadow")

    def test_the_rules_of_the_lineage_stand_before_its_variants(self):
        from apps.characters.sheet_pdf import character_sheet_values
        from apps.characters.sheet_tab import combat_shadows, sheet_shadows

        category = TemplateCategory.objects.create(name_de="Abstammung")
        lineage = self.character.lineage
        talent, variant = (
            Template.objects.create(
                name_de=name, category=category, rules_de=".", variant_of=variant_of
            )
            for name, variant_of in (("Talent", None), ("Hausgeist", lineage))
        )
        self.character.add_template(talent)

        def names(shadows):
            character = Character.objects.get(pk=self.character.pk)
            return [shadow.name for shadow in shadows(character)]

        self.assertEqual(names(sheet_shadows), ["Talent"])
        lineage.rules_de = "Atmet nicht."
        lineage.save()
        # Without a variant too.
        self.assertEqual(names(sheet_shadows), [lineage.name, "Talent"])
        self.character.set_variant(variant)
        self.assertEqual(names(sheet_shadows), ["Talent", lineage.name, "Hausgeist"])
        self.assertEqual(names(combat_shadows), [])
        for identifier in ("deftness", "quickness"):
            self.character.characterattribute_set.create(
                attribute=Attribute.objects.create(
                    name_de=identifier, identifier=identifier, kind="phy"
                )
            )
        values = character_sheet_values(
            Character.objects.get(pk=self.character.pk), "de", self.owner
        )
        self.assertEqual(values["shadows-2"], lineage.name)

        row = self.character.charactertemplate_set.get(template=variant)
        other = self.character.charactertemplate_set.get(template=talent)
        for kwargs, count in (
            ({"pk": self.character.pk, "sidebar_template": "lineage_rules"}, 1),
            ({"pk": row.pk, "sidebar_template": "template"}, 1),
            ({"pk": other.pk, "sidebar_template": "template"}, 0),
        ):
            with self.subTest(kwargs=kwargs):
                response = self.client.get(
                    reverse("characters:xhr_sidebar", kwargs=kwargs)
                )
                self.assertContains(response, "Atmet nicht.", count=count)
        advancement = self.client.get(
            reverse(
                "characters:xhr_detail_fragment",
                kwargs={
                    "pk": self.character.pk,
                    "fragment_template": "advancement",
                },
            )
        )
        self.assertContains(advancement, "Atmet nicht.", count=1)

        # It shows in combat where the variant's rules do.
        Template.objects.filter(pk=variant.pk).update(show_rules_in_combat=True)
        self.assertEqual(names(combat_shadows), [lineage.name, "Hausgeist"])
        self.assertEqual(names(sheet_shadows), [lineage.name, "Hausgeist", "Talent"])


class CompanionSidebarTests(TestCase):
    """The companion sidebar's attribute tiles roll as the character for its
    editors and are plain figures for everyone else."""

    @classmethod
    def setUpTestData(cls):
        from apps.characters.models import CharacterFoe
        from apps.rules.models import Foe, FoeType

        cls.owner = User.objects.create_user("companion-owner")
        cls.viewer = User.objects.create_user("companion-viewer")
        cls.character = make_character(cls.owner)
        foe = Foe.objects.create(
            name_de="Wolf",
            type=FoeType.objects.create(name_de="Tier"),
            strength=4,
            dexterity=3,
            mind=2,
        )
        cls.pet = CharacterFoe.objects.create(
            character=cls.character, foe=foe, name="Stormhowl", health=5, max_health=5
        )

    def sidebar(self, user):
        from apps.table_phasesix.tests.foe_blocks import DiceRolls

        self.client.force_login(user)
        response = self.client.get(
            reverse(
                "characters:xhr_sidebar",
                kwargs={"pk": self.pet.pk, "sidebar_template": "foe"},
            )
        )
        self.assertEqual(response.status_code, 200)
        return response, DiceRolls(response.content.decode()).rolls

    def test_editors_roll_the_attributes_as_the_character(self):
        response, rolls = self.sidebar(self.owner)
        attributes = [roll for roll in rolls if "foe-attribute-tile" in roll["class"]]
        self.assertEqual(
            [roll["data-dice-roll"] for roll in attributes], ["4d6", "3d6", "2d6"]
        )
        for roll in attributes:
            with self.subTest(roll=roll["data-dice-roll"]):
                self.assertTrue(roll["data-dice-header"].startswith("Stormhowl: "))
                self.assertEqual(roll["data-dice-character"], str(self.character.pk))
                self.assertNotIn("data-dice-campaign", roll)
        # Every roll of the sidebar is the pet's (its own minimum, SW35): its
        # initiative and attributes here, its actions below.
        self.assertGreater(len(rolls), len(attributes))
        self.assertEqual(
            {roll.get("data-dice-pet") for roll in rolls}, {str(self.pet.pk)}
        )

        response, rolls = self.sidebar(self.viewer)
        self.assertContains(
            response, 'class="foe-attribute-tile foe-attribute-', count=3
        )
        self.assertEqual(rolls, [])

    def test_sidebar_shows_the_companions_own_protection_and_the_foes_features(self):
        from apps.table_phasesix.tests.foe_blocks import FoeBlocks, equip_foe

        response, _ = self.sidebar(self.owner)
        plain = FoeBlocks(response.content.decode())
        self.assertEqual((plain.badges, plain.features, plain.protection), ([], [], {}))

        normal, fire = equip_foe(self.pet.foe)
        self.pet.spend_protection(fire)
        for user in (self.owner, self.viewer):
            with self.subTest(user=user.username):
                response, rolls = self.sidebar(user)
                blocks = FoeBlocks(response.content.decode())
                self.assertEqual(len(blocks.badges), 2)
                self.assertEqual(blocks.motives, 1)
                self.assertEqual(blocks.features, ["passive", "action", "reaction"])
                self.assertEqual(blocks.rolls_in_features, 0)
                self.assertEqual(
                    blocks.protection, {str(normal.pk): [2, 0], str(fire.pk): [0, 1]}
                )
                # Its editors spend and restore it (F2's endpoints), as on the
                # character's protection sidebar; anyone else only reads it.
                spend = reverse(
                    "characters:foe_spend_protection",
                    kwargs={"pk": self.pet.pk, "protection_type_pk": normal.pk},
                )
                restore = reverse(
                    "characters:foe_restore_protection",
                    kwargs={"pk": self.pet.pk, "protection_type_pk": fire.pk},
                )
                restore_all = reverse(
                    "characters:foe_restore_all_protection", kwargs={"pk": self.pet.pk}
                )
                expected = [
                    ("sidebar-token", spend),
                    ("sidebar-token", spend),
                    ("sidebar-token is-used", restore),
                    (
                        "btn btn-outline-primary btn-sm foe-protection-restore",
                        restore_all,
                    ),
                ]
                self.assertEqual(
                    [(classes, url) for classes, url, _id in blocks.controls],
                    expected if user == self.owner else [],
                )
        # The pet's actions are the plot-foe sidebar's section, rolled by the
        # character under the pet's name; skill 0 rolls nothing.
        from apps.rules.models import FoeAction

        FoeAction.objects.create(
            foe=self.pet.foe, name_de="Bite", skill=4, effect_de="Ow"
        )
        FoeAction.objects.create(
            foe=self.pet.foe, name_de="Watch", skill=0, effect_de="-"
        )
        _response, rolls = self.sidebar(self.owner)
        bite = [roll for roll in rolls if roll["data-dice-header"] == "Stormhowl: Bite"]
        self.assertEqual(len(bite), 1)
        self.assertEqual(bite[0]["data-dice-character"], str(self.character.pk))
        self.assertEqual(bite[0]["data-dice-pet"], str(self.pet.pk))
        self.assertFalse(any("Watch" in roll["data-dice-header"] for roll in rolls))
        self.assertEqual(self.sidebar(self.viewer)[1], [])


class ProtectionSymbolTests(SimpleTestCase):
    def test_a_kinds_name_and_letter_are_escaped_in_both_displays(self):
        from django.template import Context, Template

        from apps.armory.models import ProtectionType

        kind = ProtectionType(
            name_de='<b>"Feuer"</b>',
            name_en='<b>"Fire"</b>',
            letter_de="<",
            letter_en="<",
            color_class="text-danger",
            icon_class="gi gi-fire",
        )
        template = Template(
            "{% load characters_extras %}{% protection_type_symbol kind %}"
        )
        for icons, request in ((False, None), (True, object())):
            with (
                self.subTest(icons=icons),
                patch(
                    "apps.characters.templatetags.characters_extras._use_protection_icons",
                    return_value=icons,
                ),
            ):
                html = template.render(Context({"kind": kind, "request": request}))
                self.assertNotIn("<b>", html)
                self.assertIn("&lt;b&gt;&quot;", html)
                if not icons:
                    self.assertIn(">&lt;</span>", html)


class ShadowUsageLimitTests(SimpleTestCase):
    def test_the_limit_is_read_from_the_rules_text(self):
        from apps.characters.sheet_tab import is_reaction, usage_limit

        for text, limit in (
            (
                "Der Charakter kann zweimal pro Sitzung bis zu 3 Würfel neu werfen.",
                "2× pro Sitzung",
            ),
            ("Einmal pro Kampf kann auf Resistenz geworfen werden.", "1× pro Kampf"),
            ("kann einmal pro Kampfrunde als Reaktion angreifen", "1× pro Kampfrunde"),
            ("Once per session the character may reroll.", "1× per session"),
            ("You may use it 3 times per day.", "3× per day"),
            # "Arkane Erholung" in German and English.
            ("Einmal am Tag kannst du außerhalb einer Rast d", "1× am Tag"),
            ("Once a day, outside of a rest, you can renew", "1× a day"),
            ("may reroll up to 3 dice twice a session", "2× a session"),
            ("Der Mindestwurf ist um 1 verringert.", None),
            # Counts and units that are no limit, as in the rules texts of the site.
            ("Charakter erhält +1 Aktion in jeder Runde des nächsten Kampfes", None),
            ("Der Charakter darf in jeder Kampfrunde eine Aktion abgeben.", None),
            ("Er hat einmal versucht, Gold zu stehlen.", None),
            ("Once the character's turn begins in the first round", None),
            ("Einmal am Rastplatz angekommen, ruht er.", None),
            ("", None),
        ):
            with self.subTest(text):
                self.assertEqual(usage_limit(text), limit)
        for text, reaction in (
            ("Als eine Reaktion im Kampf kannst du würfeln.", True),
            ("kann der Schildblock auch als Reaktion ausgeführt werden", True),
            ("The shield block can also be performed as a reaction.", True),
            # "Taschenspieler Trick" had the article wrong in English.
            ("As an reaction while in combat, you can roll", True),
            ("Als eine Aktion im Kampf kannst du würfeln.", False),
            ("As an action while in combat, you can roll", False),
            ("", False),
        ):
            with self.subTest(text):
                self.assertIs(is_reaction(text), reaction)


class RollButtonLabelTests(SimpleTestCase):
    def test_a_whole_roll_string_is_labelled_in_the_pages_language(self):
        from django.template.loader import render_to_string

        for language, label in (("en", "2d6+1"), ("de", "2W6+1")):
            with self.subTest(language=language), translation.override(language):
                html = render_to_string(
                    "characters/sidebar/_roll_button.html",
                    {"dice_roll": "2d6+1", "header": "Heilung", "character": 7},
                )
                # The roll sent to the server keeps its notation.
                self.assertIn('data-dice-roll="2d6+1"', html)
                self.assertIn(f'<span class="sidebar-roll-dice">{label}</span>', html)


class BodyModificationPowerTests(TestCase):
    """An energy deficit takes consuming body modifications offline (BM2,
    ``apps.characters.energy``): in keep order, the newest first, producers
    never; offline ones draw nothing and their modifiers don't count."""

    @classmethod
    def setUpTestData(cls):
        from apps.body_modifications.models import (
            BodyModification,
            BodyModificationModifier,
            BodyModificationSocketLocation,
            BodyModificationType,
            SocketLocation,
        )

        cls.owner = User.objects.create_user("power-owner")
        cls.bodymod = Extension.objects.create(
            name_de="Körpermodifikationen", identifier="bodymod", type="x"
        )
        cls.character = make_character(cls.owner)
        cls.character.extensions.add(cls.bodymod)
        cls.torso = SocketLocation.objects.create(name_de="Torso", identifier="torso")
        implant = BodyModificationType.objects.create(name_de="Implantat")

        def modification(name, energy, activation="p", **modifier):
            mod = BodyModification.objects.create(
                name_de=name,
                type=implant,
                price=1,
                bio_strain=1,
                energy_consumption_ma=energy,
                activation=activation,
            )
            mod.extensions.add(cls.bodymod)
            BodyModificationSocketLocation.objects.create(
                body_modification=mod, socket_location=cls.torso
            )
            if modifier:
                BodyModificationModifier.objects.create(
                    body_modification=mod, **modifier
                )
            return mod

        cls.generator = modification("Generator", -3)
        cls.arm = modification(
            "Cyberarm", 2, aspect="base_max_health", aspect_modifier=2
        )
        cls.eye = modification(
            "Nachtsicht", 2, aspect="base_protection", aspect_modifier=1
        )
        cls.booster = modification("Reflexbooster", 1, activation="a")

    def install(self, *mods, **fields):
        return [
            self.character.characterbodymodification_set.create(
                body_modification=mod, socket_location=self.torso, **fields
            )
            for mod in mods
        ]

    def power(self):
        self.character.clear_aspect_modifiers_cache()
        return self.character.body_modification_power()

    def test_the_rule_keeps_the_oldest_and_the_preferred_powered(self):
        from apps.characters.energy import OFF, OFFLINE, ON, body_modification_power

        def row(pk, energy, activation="p", is_active=True, priority=0):
            return SimpleNamespace(
                pk=pk,
                created_at=pk,
                is_active=is_active,
                power_priority=priority,
                body_modification=SimpleNamespace(
                    activation=activation, energy_consumption_ma=energy
                ),
            )

        generator, arm, eye, tiny = row(1, -3), row(2, 2), row(3, 2), row(4, 1)
        booster_off = row(5, 5, activation="a", is_active=False)
        power = body_modification_power([generator, arm, eye, tiny, booster_off])
        # 3 mA: the arm (oldest) fits, the eye doesn't, the smaller newest does.
        self.assertEqual(
            [power.state(r) for r in (generator, arm, eye, tiny, booster_off)],
            [ON, ON, OFFLINE, ON, OFF],
        )
        self.assertEqual(
            (power.supply, power.demand, power.wanted, power.shortfall),
            (3, 3, 5, 2),
        )
        self.assertEqual(power.offline, (eye,))

        # Kept powered first, the eye takes the arm's place.
        eye.power_priority = 1
        power = body_modification_power([generator, arm, eye, tiny])
        self.assertEqual(power.offline, (arm,))
        # The lineage's energy and the modifiers count as supply.
        self.assertEqual(body_modification_power([arm, eye], base_supply=4).offline, ())
        # A producer never goes offline, even without any supply.
        self.assertEqual(body_modification_power([generator], -10).offline, ())

    def test_an_offline_modification_gives_nothing_but_its_bio_strain(self):
        _generator, arm, eye = self.install(self.generator, self.arm, self.eye)
        base_health = self.character.lineage.base_max_health
        power = self.power()
        # 3 mA for 4 wanted: the newer eye goes offline.
        self.assertEqual(power.offline, (eye,))
        self.assertEqual(arm.power_state, "on")
        self.assertEqual(eye.power_state, "offline")
        self.assertEqual(self.character.max_health, base_health + 2)
        self.assertNotIn(
            "Nachtsicht",
            [e.label for e in self.character.base_protection_breakdown().entries],
        )
        self.assertEqual(self.character.energy_produced, 3)
        self.assertEqual(self.character.energy_consumed, 2)
        self.assertEqual(self.character.bio_strain, 3)

        eye.power_priority = 1
        eye.save()
        power = self.power()
        self.assertEqual(power.offline, (arm,))
        self.assertEqual(self.character.max_health, base_health)
        self.assertIn(
            "Nachtsicht",
            [e.label for e in self.character.base_protection_breakdown().entries],
        )

    def test_the_tab_reads_the_energy_and_the_biostrain(self):
        from apps.characters.body_mod_sheet import Strain, body_panel

        self.install(self.generator, self.arm, self.eye)
        self.character.clear_aspect_modifiers_cache()
        panel = body_panel(self.character)
        torso = next(s for s in panel.sockets if s.location == self.torso)
        self.assertEqual(
            (torso.place, [m.modification.name for m in torso.rows], torso.used),
            ("torso", ["Generator", "Cyberarm", "Nachtsicht"], 3),
        )
        self.assertEqual([m.state for m in torso.rows], ["on", "on", "offline"])
        self.assertEqual(
            (panel.energy.supply, panel.energy.demand, panel.energy.shortfall),
            (3, 2, 1),
        )
        # The rulebook's tiers: above 5, 10 and 15; half of it (rounded up)
        # on the minimum roll of healing.
        for value, tier, minimum in (
            (0, 0, 0),
            (5, 0, 3),
            (6, 1, 3),
            (11, 2, 6),
            (16, 3, 8),
        ):
            with self.subTest(biostrain=value):
                strain = Strain(value, magic=False)
                self.assertEqual((strain.tier, strain.minimum_roll), (tier, minimum))
                self.assertEqual(len(strain.effects), bool(minimum) + bool(tier))

    def test_biostrain_overload_tiers_and_minimum_rolls(self):
        """RB3: a socket location with more sockets taken than it has counts
        its biostrain double; above 5 Endurance loses a die (and with it the wound roll);
        half the biostrain raises the minimum roll of rest rolls and spells.
        Biostrain counts once, through Endurance: no rest roll loses dice
        beyond that (decision 5 as changed on 2026-11-29)."""
        from apps.characters.models import CharacterAttribute

        for identifier in (
            "resistance",
            "endurance",
            "willpower",
            "charm",
            "conscientiousness",
            "logic",
        ):
            attribute, _created = Attribute.objects.get_or_create(
                identifier=identifier, defaults={"name_de": identifier, "kind": "phy"}
            )
            CharacterAttribute.objects.create(
                character=self.character, attribute=attribute, modifier=2
            )
        lineage = self.character.lineage
        base_roll = lineage.base_minimum_roll
        # Three modifications of 1 biostrain each on the torso.
        self.install(self.generator, self.arm, self.eye)

        for sockets, strain, overloaded, tier, half in (
            (4, 3, 0, 0, 2),
            (2, 6, 3, 1, 3),
        ):
            with self.subTest(sockets=sockets):
                lineage.base_sockets_torso = sockets
                lineage.save()
                character = Character.objects.get(pk=self.character.pk)
                breakdown = character.bio_strain_breakdown()
                self.assertEqual(breakdown.total, strain)
                self.assertEqual(
                    len([e for e in breakdown.entries if e.note]), overloaded
                )
                self.assertEqual(character.bio_strain_tier, tier)
                endurance = character.characterattribute_set.get(
                    attribute__identifier="endurance"
                )
                self.assertEqual(endurance.value, 3 - tier)
                self.assertEqual(endurance.breakdown().total, 3 - tier)
                self.assertEqual(
                    (
                        character.rest_wound_dice,
                        character.rest_arcana_dice,
                        character.rest_stress_dice,
                    ),
                    (9 - tier, 9, 6),
                )
                self.assertEqual(
                    (character.rest_minimum_roll, character.spell_minimum_roll),
                    (base_roll + half, base_roll + half),
                )

    def test_an_energy_surplus_raises_the_discharge_roll(self):
        from apps.characters.body_mod_sheet import Energy
        from apps.characters.body_rules import discharge_minimum_roll_bonus
        from apps.characters.energy import Power

        # RB3: from 10 mA on, +1 per mA above 9.
        for surplus, bonus in ((9, 0), (10, 1), (12, 3)):
            with self.subTest(surplus=surplus):
                self.assertEqual(discharge_minimum_roll_bonus(surplus), bonus)
                energy = Energy(Power(supply=surplus), minimum_roll=5)
                self.assertEqual(energy.surplus_risk, bool(bonus))
                self.assertEqual(energy.discharge_minimum_roll, 5 + bonus)

    def test_the_sheet_and_the_sidebars_say_what_is_offline(self):
        _generator, arm, eye = self.install(self.generator, self.arm, self.eye)
        self.client.force_login(self.owner)
        with translation.override("de"):
            fragment = self.client.get(
                reverse(
                    "characters:xhr_detail_fragment",
                    kwargs={
                        "pk": self.character.pk,
                        "fragment_template": "body_modifications",
                    },
                )
            ).content.decode()
            self.assertIn("Wegen Energiemangel offline (es fehlen 1 mA):", fragment)
            self.assertIn("offline, zu wenig Energie", fragment)
            self.assertNotIn("exclamation", fragment)

            def sidebar(pk, template):
                return self.client.get(
                    reverse(
                        "characters:xhr_sidebar",
                        kwargs={"pk": pk, "sidebar_template": template},
                    )
                ).content.decode()

            text = sidebar(self.character.pk, "biostrain")
            self.assertIn("brauchen 1 mA mehr, als sie bekommen", text)
            self.assertIn("Nachtsicht", text)
            text = sidebar(eye.pk, "body_modification")
            self.assertIn("Offline: Die Körpermodifikationen brauchen 1 mA mehr", text)
            # Passive: no switch; a consumer: the priority buttons.
            self.assertNotIn("switch_active", text)
            self.assertIn("priority_high", text)
            self.assertIn('aria-pressed="true"', text)
            self.assertNotIn("Offline:", sidebar(arm.pk, "body_modification"))

    def test_the_switch_is_for_activatable_modifications_only(self):
        arm, booster = self.install(self.arm, self.booster)
        self.client.force_login(self.owner)

        def modify(row, mode):
            return self.client.post(
                reverse(
                    "characters:xhr_modify_body_modification",
                    kwargs={
                        "pk": self.character.pk,
                        "body_modification_pk": row.pk,
                        "mode": mode,
                    },
                )
            )

        response = modify(arm, "switch_active")
        self.assertEqual(response.status_code, 409)
        arm.refresh_from_db()
        self.assertTrue(arm.is_active)
        self.assertEqual(modify(booster, "switch_active").status_code, 200)
        booster.refresh_from_db()
        self.assertFalse(booster.is_active)
        self.assertEqual(booster.power_state, "off")
        with translation.override("de"):
            text = self.client.get(
                reverse(
                    "characters:xhr_sidebar",
                    kwargs={"pk": booster.pk, "sidebar_template": "body_modification"},
                )
            ).content.decode()
        self.assertIn("switch_active", text)
        self.assertIn("Ausgeschaltet: Sie verbraucht keine Energie", text)

        for mode, value in (("priority_low", -1), ("priority_high", 1)):
            modify(arm, mode)
            arm.refresh_from_db()
            self.assertEqual(arm.power_priority, value)

    def test_an_activatable_modification_comes_switched_off(self):
        self.client.force_login(self.owner)
        url = reverse(
            "characters:xhr_character_objects",
            kwargs={"pk": self.character.pk, "object_type": "body_modification"},
        )
        for mod, on in ((self.booster, False), (self.arm, True)):
            self.client.post(
                url,
                {
                    "action": "add",
                    "object_id": mod.pk,
                    "socket_location_pk": self.torso.pk,
                },
            )
            row = self.character.characterbodymodification_set.get(
                body_modification=mod
            )
            self.assertEqual(row.is_active, on)

    def test_the_pdf_marks_offline_modifications(self):
        from apps.characters.sheet_pdf import _body_modification_line

        _generator, arm, eye = self.install(self.generator, self.arm, self.eye)
        power = self.power()
        with translation.override("en"):
            self.assertEqual(_body_modification_line(arm, power), "Cyberarm")
            self.assertEqual(
                _body_modification_line(eye, power), "Nachtsicht (offline)"
            )

    def test_a_copy_keeps_the_switch_and_the_priority(self):
        arm, booster = self.install(self.arm, self.booster)
        arm.power_priority = 1
        arm.save()
        booster.is_active = False
        booster.save()
        copy = self.character.clone()
        self.assertEqual(
            sorted(
                copy.characterbodymodification_set.values_list(
                    "body_modification__name_de", "is_active", "power_priority"
                )
            ),
            [("Cyberarm", True, 1), ("Reflexbooster", False, 0)],
        )


class WorldFixedExtensionTests(TestCase):
    """A world's fixed extensions count for its characters, campaigns and
    plots (BM3, ``apps.characters.world_extensions``); its fixed epoch doesn't."""

    @classmethod
    def setUpTestData(cls):
        from apps.armory.models import CurrencyMap

        cls.owner = User.objects.create_user("world-owner")
        cls.bodymod = Extension.objects.create(
            name_de="Körpermodifikationen", identifier="bm3-bodymod", type="x"
        )
        cls.vehicles = Extension.objects.create(
            name_de="Fahrzeuge", identifier="bm3-vehicles", type="x"
        )
        cls.magic = Extension.objects.create(
            name_de="Magie", identifier="bm3-magic", type="x"
        )
        cls.modern = Extension.objects.create(
            name_de="Moderne", identifier="bm3-modern", type="e"
        )
        cls.scifi = Extension.objects.create(
            name_de="Scifi", identifier="bm3-scifi", type="e"
        )
        cls.nexus = Extension.objects.create(
            name_de="Nexus", identifier="bm3-nexus", type="w", fixed_epoch=cls.modern
        )
        cls.nexus.fixed_extensions.add(cls.bodymod, cls.vehicles)
        cls.plain = Extension.objects.create(
            name_de="Ohne", identifier="bm3-plain", type="w"
        )
        cls.currency = CurrencyMap.objects.create(name="BM3 coins")

    def extension_ids(self, owner):
        return set(
            type(owner).objects.get(pk=owner.pk).extensions.values_list("pk", flat=True)
        )

    def character(self, *extensions):
        character = make_character(self.owner)
        character.extensions.add(*extensions)
        return character

    def campaign(self, world):
        from apps.campaigns.models import Campaign

        return Campaign.objects.create(
            name="BM3",
            created_by=self.owner,
            world_extension=world,
            epoch_extension=self.scifi,
            currency_map=self.currency,
        )

    def test_a_character_of_the_world_gets_its_fixed_extensions_not_its_epoch(self):
        character = self.character(self.nexus, self.scifi)
        self.assertEqual(
            self.extension_ids(character),
            {self.nexus.pk, self.scifi.pk, self.bodymod.pk, self.vehicles.pk},
        )
        self.assertTrue(character.extension_enabled.get("bm3-bodymod"))
        # Taking one away or setting the extensions anew gives it back.
        character.extensions.remove(self.bodymod)
        character.extensions.set([self.nexus, self.modern])
        self.assertEqual(
            self.extension_ids(character),
            {self.nexus.pk, self.modern.pk, self.bodymod.pk, self.vehicles.pk},
        )
        # From the extension's side too.
        other = make_character(self.owner)
        self.nexus.character_set.add(other)
        self.assertIn(self.bodymod.pk, self.extension_ids(other))
        # A world without fixed extensions adds nothing.
        self.assertEqual(
            self.extension_ids(self.character(self.plain, self.scifi)),
            {self.plain.pk, self.scifi.pk},
        )

    def test_a_world_change_brings_the_new_worlds_extensions(self):
        character = self.character(self.plain, self.magic)
        character.extensions.remove(self.plain)
        character.extensions.add(self.nexus)
        self.assertEqual(
            self.extension_ids(character),
            {self.nexus.pk, self.magic.pk, self.bodymod.pk, self.vehicles.pk},
        )

    def test_a_new_fixed_extension_reaches_everything_in_the_world(self):
        character = self.character(self.nexus)
        campaign = self.campaign(self.nexus)
        self.nexus.fixed_extensions.add(self.magic)
        for owner in (character, campaign):
            with self.subTest(owner=type(owner).__name__):
                self.assertIn(self.magic.pk, self.extension_ids(owner))
        # Taken off the world, it stays where it is.
        self.nexus.fixed_extensions.remove(self.magic)
        self.assertIn(self.magic.pk, self.extension_ids(character))
        self.assertNotIn(self.magic.pk, self.extension_ids(self.character(self.plain)))

    def test_campaigns_plots_and_their_characters_keep_the_world_extensions(self):
        from apps.plots.models import Plot
        from apps.plots.npcs import create_quick_npc

        campaign = self.campaign(self.nexus)
        self.assertEqual(
            self.extension_ids(campaign), {self.bodymod.pk, self.vehicles.pk}
        )
        campaign.extensions.set([self.magic])
        self.assertEqual(
            self.extension_ids(campaign),
            {self.magic.pk, self.bodymod.pk, self.vehicles.pk},
        )
        plot = Plot.objects.create(
            name="BM3 plot",
            player_abstract="",
            gm_description="",
            world_extension=self.plain,
            epoch_extension=self.scifi,
            created_by=self.owner,
        )
        self.assertEqual(self.extension_ids(plot), set())
        plot.world_extension = self.nexus
        plot.save()
        self.assertEqual(self.extension_ids(plot), {self.bodymod.pk, self.vehicles.pk})

        # The campaign's rules for its characters, a plot NPC and a copy.
        player = make_character(self.owner, campaign=campaign)
        player.extensions.add(self.nexus)
        campaign.apply_settings_to_characters(rules=True, currency=False)
        npc = create_quick_npc(plot, self.owner, "Argen")
        copy = npc.clone()
        for character in (player, npc, copy):
            with self.subTest(character=character.name):
                self.assertLessEqual(
                    {self.bodymod.pk, self.vehicles.pk}, self.extension_ids(character)
                )
                self.assertNotIn(self.modern.pk, self.extension_ids(character))

    def test_the_migration_fills_in_old_rows(self):
        import importlib

        from django.apps import apps as django_apps

        from apps.characters.models import Character
        from apps.characters.world_extensions import missing_world_extensions

        character = self.character(self.nexus)
        campaign = self.campaign(self.nexus)
        # Rows from before BM3, written past the receivers.
        Character.extensions.through.objects.filter(
            character=character, extension__in=[self.bodymod, self.vehicles]
        ).delete()
        type(campaign).extensions.through.objects.filter(campaign=campaign).delete()
        self.assertEqual(
            missing_world_extensions(Character, [character.pk]),
            {character.pk: {self.bodymod.pk, self.vehicles.pk}},
        )
        migration = importlib.import_module(
            "apps.characters.migrations.0046_complete_world_extensions"
        )
        migration.complete(django_apps, None)
        self.assertEqual(
            self.extension_ids(character),
            {self.nexus.pk, self.bodymod.pk, self.vehicles.pk},
        )
        self.assertEqual(
            self.extension_ids(campaign), {self.bodymod.pk, self.vehicles.pk}
        )


class VehicleTabTests(TestCase):
    """The sheet's vehicle tab (extension vehicles): the gate, the state in play
    (characters:xhr_character_vehicle) and the rolls."""

    def setUp(self):
        from apps.armory.models import (
            AttackMode,
            Keyword,
            ProtectionType,
            Weapon,
            WeaponType,
        )
        from apps.vehicles.models import (
            Vehicle,
            VehicleMachinery,
            VehicleMount,
            VehicleType,
        )

        self.owner = User.objects.create_user("vehicle-owner")
        self.viewer = User.objects.create_user("vehicle-viewer")
        self.character = make_character(self.owner)
        self.epoch = Extension.objects.create(
            name_de="Moderne", identifier="vehicle-tab-modern", type="e"
        )
        self.vehicles = Extension.objects.create(
            name_de="Fahrzeuge", identifier="vehicles", type="x"
        )
        self.character.extensions.add(self.epoch)
        heli = VehicleType.objects.create(name_de="Hubschrauber", kind="air")
        heli.extensions.add(self.epoch)
        self.vehicle = Vehicle.objects.create(
            name_de="Libelle",
            type=heli,
            handling=2,
            speed=4,
            structure=10,
            sensors=2,
            autopilot=0,
            shields=2,
            price=100,
        )
        self.vehicle.extensions.add(self.epoch)
        self.normal = ProtectionType.objects.create(name_de="Normal", letter_de="N")
        self.vehicle.vehicleprotection_set.create(protection_type=self.normal, value=2)
        self.mount = VehicleMount.objects.create(
            vehicle=self.vehicle, kind="weapon", size=2
        )
        self.weapon = Weapon.objects.create(
            name_de="MG",
            type=WeaponType.objects.create(name_de="Gewehre"),
            weight=1,
            price=1,
        )
        self.weapon.attack_modes.add(
            AttackMode.objects.create(name_de="Salve", dice_bonus=2)
        )
        self.weapon.weaponkeyword_set.create(
            keyword=Keyword.objects.create(
                name_de="Schadenspotential", identifier="damage_potential"
            ),
            value=3,
        )
        self.gun = VehicleMachinery.objects.create(
            name_de="Lafette", kind="weapon", size=2, weapon=self.weapon
        )
        self.url = reverse("characters:detail", kwargs={"slug": self.character.slug})
        self.fragment = reverse(
            "characters:xhr_detail_fragment",
            kwargs={"pk": self.character.pk, "fragment_template": "vehicles"},
        )
        self.client.force_login(self.owner)

    def own(self):
        return self.character.charactervehicle_set.create(vehicle=self.vehicle)

    def test_only_a_vehicle_with_an_engine_keeps_a_fuel_gauge(self):
        from apps.characters.sheet_pdf import _vehicle_values
        from apps.knowledge.kinds.character_gear import VehiclesRelation
        from apps.vehicles.models import Vehicle

        heli = self.own()
        coach = self.character.charactervehicle_set.create(
            vehicle=Vehicle.objects.create(
                name_de="Kutsche",
                type=self.vehicle.type,
                drive=Vehicle.DRIVE_MUSCLE,
                structure=8,
            )
        )
        self.character.extensions.add(self.vehicles)

        def fuel_url(row):
            return reverse(
                "characters:xhr_character_vehicle",
                kwargs={"pk": self.character.pk, "vehicle_pk": row.pk, "mode": "fuel"},
            )

        with translation.override("de"):
            html = self.client.get(self.fragment).content.decode()
        self.assertIn(fuel_url(heli), html)
        self.assertNotIn(fuel_url(coach), html)
        # The damage table's first result is the drive's, for every vehicle.
        self.assertIn("Antrieb", html)
        self.assertNotIn(">Motor<", html)
        # The actions come first, up with the controls; the damage roll is the editors'.
        self.assertLess(
            html.index('class="vehicle-actions"'), html.index("vehicle-structure")
        )
        self.assertIn('data-dice-roll="1d6"', html)
        self.client.force_login(self.viewer)
        self.assertNotIn(
            'data-dice-roll="1d6"', self.client.get(self.fragment).content.decode()
        )
        self.client.force_login(self.owner)
        self.assertEqual(
            self.client.post(fuel_url(coach) + "?value=1").status_code, 404
        )
        # The MCP row and the PDF follow the same rule.
        rows = VehiclesRelation().for_user(self.owner)
        self.assertEqual(rows.row_values(coach)["fuel_gauge"], None)
        self.assertNotIn("fuel", rows.field_hints(coach))
        self.assertIn("fuel", rows.field_hints(heli))
        values = _vehicle_values(self.character)
        number = next(n for n in (1, 2) if values[f"vehicle-{n}-name"] == "Kutsche")
        gauge = ("full", "half", "reserve", "empty")
        self.assertFalse(any(values[f"vehicle-{number}-fuel-{name}"] for name in gauge))
        self.assertTrue(
            any(values[f"vehicle-{3 - number}-fuel-{name}"] for name in gauge)
        )
        # The rules sidebar: the asked topic first; a coach's drive instead of fuel.
        sidebar = reverse(
            "characters:xhr_sidebar",
            kwargs={"pk": coach.pk, "sidebar_template": "vehicle_rules"},
        )
        response = self.client.get(sidebar, {"topic": "damage"})
        keys = [rule.key for rule in response.context["rules"]]
        self.assertEqual(keys[0], "damage")
        self.assertNotIn("autopilot", keys)
        fuel_rule = next(r for r in response.context["rules"] if r.key == "fuel")
        self.assertEqual(fuel_rule.title, coach.vehicle.get_drive_display())

    def change(self, row, mode, value=None, user=None):
        if user is not None:
            self.client.force_login(user)
        url = reverse(
            "characters:xhr_character_vehicle",
            kwargs={"pk": self.character.pk, "vehicle_pk": row.pk, "mode": mode},
        )
        return self.client.post(url + (f"?value={value}" if value is not None else ""))

    def test_the_tab_links_the_vehicles_material(self):
        """VM1: a canon vehicle's type links its page and an installed
        machinery its page from the slot's dialog. The tab itself has no link
        to the Material list (the user didn't want it)."""
        row = self.own()
        row.install(self.mount, self.gun)
        html = self.client.get(self.fragment).content.decode()
        self.assertNotIn(f'href="{reverse("vehicles:vehicle_list")}"', html)
        self.assertIn(f'href="{self.vehicle.get_absolute_url()}"', html)
        dialog = self.client.get(
            reverse(
                "characters:xhr_vehicle_slot",
                kwargs={
                    "pk": self.character.pk,
                    "vehicle_pk": row.pk,
                    "mount_pk": self.mount.pk,
                },
            )
        ).content.decode()
        self.assertIn(f'href="{self.gun.get_absolute_url()}"', dialog)
        # Homebrew has no Material page.
        type(self.vehicle).objects.filter(pk=self.vehicle.pk).update(is_homebrew=True)
        html = self.client.get(self.fragment).content.decode()
        self.assertNotIn(f'href="{self.vehicle.get_absolute_url()}"', html)

    def test_the_tab_needs_the_extension_vehicles_to_add(self):
        picker = reverse(
            "characters:xhr_character_objects",
            kwargs={"pk": self.character.pk, "object_type": "vehicle"},
        )
        self.assertNotContains(self.client.get(self.url), 'id="tab-vehicles"')
        self.assertEqual(self.client.get(picker).status_code, 404)
        # One held from before: shown, without the add button.
        self.own()
        self.assertContains(self.client.get(self.url), 'id="tab-vehicles"')
        add_button = f'data-modal-url="{picker}"'
        self.assertNotContains(self.client.get(self.fragment), add_button)
        # With the extension the picker lists the epoch's vehicles as cards.
        self.character.extensions.add(self.vehicles)
        self.assertContains(self.client.get(self.fragment), add_button)
        self.assertContains(self.client.get(picker), "Libelle")
        self.client.post(picker, {"object_id": self.vehicle.pk, "action": "add"})
        self.assertEqual(self.character.charactervehicle_set.count(), 2)
        # The panel's tabs offer it too.
        from apps.characters.templatetags.characters_extras import panel_tabs

        self.assertIn(
            "vehicles",
            [
                tab["key"]
                for tab in panel_tabs(Context({"show_vehicles": True}), "sheet")
            ],
        )

    def test_the_state_in_play_changes_within_the_vehicles_values(self):
        row = self.own()
        for mode, value, field, expected in (
            ("damage", None, "structure_damage", 1),
            ("repair", None, "structure_damage", 0),
            ("repair", None, "structure_damage", 0),  # not below 0
            ("fuel", 1, "fuel", 1),
            ("engine_hit", None, "engine_hits", 1),
            ("engine_repair", None, "engine_hits", 0),
            ("steering_hit", None, "steering_hits", 1),
            ("burning", None, "is_burning", True),
            ("spend_shield", None, "shields_used", 1),
            ("spend_shield", None, "shields_used", 2),
            ("spend_shield", None, "shields_used", 2),  # not above the shields
            ("restore_shield", None, "shields_used", 1),
        ):
            with self.subTest(mode=mode):
                self.assertEqual(self.change(row, mode, value).status_code, 200)
                row.refresh_from_db()
                self.assertEqual(getattr(row, field), expected)
        for _ in range(3):
            self.change(row, "spend_protection", self.normal.pk)
        self.assertEqual(row.charactervehicleprotectionused_set.get().value, 2)
        self.change(row, "recover")
        row.refresh_from_db()
        self.assertFalse(row.charactervehicleprotectionused_set.exists())
        self.assertEqual(row.shields_used, 0)
        # The name is edited inline on the plate (inline_edit.js's protocol).
        name_url = reverse(
            "characters:xhr_vehicle_name",
            kwargs={"pk": self.character.pk, "vehicle_pk": row.pk},
        )
        response = self.client.post(name_url, {"field": "name", "value": " <Brummer> "})
        self.assertEqual(
            response.json(), {"value": "<Brummer>", "html": "&lt;Brummer&gt;"}
        )
        response = self.client.post(name_url, {"field": "name", "value": ""})
        self.assertEqual(response.json(), {"value": "", "html": row.vehicle.name})
        self.assertEqual(
            self.client.post(name_url, {"field": "type", "value": "x"}).status_code, 400
        )
        for mode, value in (
            ("fuel", 7),
            ("spend_protection", 9999),
            ("fly", None),
            ("rename", "x"),
        ):
            with self.subTest(refused=mode):
                self.assertEqual(self.change(row, mode, value).status_code, 404)
        # Viewers change nothing.
        self.client.force_login(self.viewer)
        self.assertEqual(
            self.client.post(name_url, {"field": "name", "value": "Mine"}).status_code,
            403,
        )
        response = self.change(row, "damage", user=self.viewer)
        row.refresh_from_db()
        self.assertEqual(
            (response.json()["status"], row.structure_damage), ("forbidden", 0)
        )

    def test_the_current_tempo_goes_from_0_to_the_top_speed(self):
        row = self.own()
        self.assertEqual((row.current_speed, row.current_tempo), (0, 0))
        for mode, expected in (
            ("brake", 0),  # not below 0
            ("accelerate", 1),
            ("accelerate", 2),
            ("accelerate", 3),
            ("accelerate", 4),
            ("accelerate", 4),  # not above the top speed 4
            ("brake", 3),
        ):
            with self.subTest(mode=mode, expected=expected):
                self.assertEqual(self.change(row, mode).status_code, 200)
                row.refresh_from_db()
                self.assertEqual(row.current_speed, expected)
        # An engine hit lowers the top speed; the tempo follows it down and
        # brakes from there.
        self.change(row, "engine_hit")
        row.refresh_from_db()
        self.assertEqual((row.speed, row.current_speed, row.current_tempo), (3, 3, 3))
        self.change(row, "engine_hit")
        row.refresh_from_db()
        self.assertEqual((row.speed, row.current_tempo), (2, 2))
        self.change(row, "brake")
        row.refresh_from_db()
        self.assertEqual(row.current_speed, 1)
        # A stale copy that changes another value leaves the tempo alone.
        stale = type(row).objects.get(pk=row.pk)
        self.change(row, "accelerate")
        stale.is_burning = True
        stale.save(update_fields=["is_burning"])
        self.change(row, "damage")
        row.refresh_from_db()
        self.assertEqual((row.current_speed, row.structure_damage), (2, 1))
        # Two steps from two requests both count: the UPDATE adds in the database.
        CharacterVehicle = type(row)
        CharacterVehicle.objects.filter(pk=row.pk).update(
            current_speed=0, engine_hits=0
        )
        first, second = (
            CharacterVehicle.objects.get(pk=row.pk),
            CharacterVehicle.objects.get(pk=row.pk),
        )
        first.change_tempo(1)
        second.change_tempo(1)
        self.assertEqual(second.current_speed, 2)
        # Viewers change nothing.
        response = self.change(row, "accelerate", user=self.viewer)
        self.assertEqual(response.json()["status"], "forbidden")
        self.assertEqual(CharacterVehicle.objects.get(pk=row.pk).current_speed, 2)

    def test_the_tab_shows_the_tempo_gauge(self):
        row = self.own()
        row.current_speed = 3
        row.save(update_fields=["current_speed"])

        response = self.client.get(self.fragment)

        self.assertContains(response, "vehicle-tempo-steps")
        self.assertContains(response, "<strong>3</strong>", html=True)
        accelerate = reverse(
            "characters:xhr_character_vehicle",
            kwargs={
                "pk": self.character.pk,
                "vehicle_pk": row.pk,
                "mode": "accelerate",
            },
        )
        self.assertContains(response, accelerate)
        self.assertContains(response, 'class="is-reached"', count=3)

    def test_the_rolls_follow_the_values_and_the_weapons(self):
        from apps.characters.vehicle_sheet import vehicle_rolls

        row = self.own()
        row.install(self.mount, self.gun)
        row.steering_hits = 1
        rolls = {roll.key: roll for roll in vehicle_rolls(row, row.values(), 5, 4)}
        # Fahren 5 + handling 2 - 1 (steering); a helicopter needs Luftfahrt.
        self.assertEqual(rolls["drive"].dice, 6)
        self.assertIn("+2", rolls["drive"].description)
        self.assertEqual(rolls["sensors"].dice, 2)
        self.assertNotIn("autopilot", rolls)  # 0: it needs a driver
        attack = next(roll for key, roll in rolls.items() if key.startswith("attack-"))
        # Schießen 4 + Salve 2 + damage potential 3.
        self.assertEqual(attack.dice, 9)
        # Shooting from the vehicle counts its current tempo, not the top speed 4.
        for current, penalty in ((0, "no penalty"), (2, "+1"), (4, "+2")):
            with self.subTest(current_tempo=current), translation.override("en"):
                row.current_speed = current
                rolls = vehicle_rolls(row, row.values(), 5, 4)
                attack = next(roll for roll in rolls if roll.key.startswith("attack-"))
                self.assertIn(penalty, attack.description)
        # A failed weapon has no attack.
        row.charactervehiclemachinery_set.update(is_operational=False)
        row.forget_values()
        self.assertFalse(
            any(
                key.startswith("attack-")
                for key in (r.key for r in vehicle_rolls(row, row.values(), 5, 4))
            )
        )
        # The tab shows the rolls as dice buttons of the character.
        response = self.client.get(self.fragment)
        self.assertContains(response, f'data-dice-character="{self.character.pk}"')

    def test_a_wire_pilot_jacks_into_one_vehicle_with_a_working_data_jack(self):
        from django.core.exceptions import ValidationError

        from apps.body_modifications.models import (
            BodyModification,
            BodyModificationType,
            SocketLocation,
        )
        from apps.characters.vehicle_sheet import Slot, vehicle_panels
        from apps.knowledge.kinds.character_gear import VehiclesRelation

        heli = self.own()
        heli.install(self.mount, self.gun)
        second = self.character.charactervehicle_set.create(vehicle=self.vehicle)

        def toggle(row):
            return self.client.post(
                reverse(
                    "characters:xhr_character_vehicle",
                    kwargs={
                        "pk": self.character.pk,
                        "vehicle_pk": row.pk,
                        "mode": "jacked_in",
                    },
                )
            )

        def panel(row):
            self.character.clear_aspect_modifiers_cache()
            return next(p for p in vehicle_panels(self.character) if p.row.pk == row.pk)

        rows = VehiclesRelation().for_user(self.owner)
        # Without a data jack: no wire pilot.
        self.assertEqual(toggle(heli).status_code, 404)
        self.assertFalse(panel(heli).can_wire_pilot)
        with self.assertRaises(ValidationError):
            rows.update(self.character, heli, {"jacked_in": True})
        plain = {roll.key: roll.dice for roll in panel(heli).rolls}

        jack_mod = BodyModification.objects.create(
            name_de="Datenbuchse",
            type=BodyModificationType.objects.create(name_de="Verbesserungen"),
            price=0,
            activation="a",
            energy_consumption_ma=0,
            allows_wire_piloting=True,
        )
        jack = self.character.characterbodymodification_set.create(
            body_modification=jack_mod,
            socket_location=SocketLocation.objects.create(
                name_de="Kopf", identifier="head"
            ),
            is_active=True,
        )
        self.assertEqual(toggle(heli).status_code, 200)
        wired = panel(heli)
        self.assertTrue(wired.jacked_in)
        # +1 die on Fahren, the sensors and the mounts' weapons.
        self.assertEqual(
            {roll.key: roll.dice for roll in wired.rolls},
            {key: dice + 1 for key, dice in plain.items()},
        )
        heli.refresh_from_db()
        self.assertTrue(rows.row_values(heli)["jacked_in"])
        # One vehicle at a time: jacking into the second jacks out of the first.
        toggle(second)
        heli.refresh_from_db()
        self.assertEqual((heli.jacked_in, panel(second).jacked_in), (False, True))
        # The data jack switched off jacks the wire pilot out.
        self.client.post(
            reverse(
                "characters:xhr_modify_body_modification",
                kwargs={
                    "pk": self.character.pk,
                    "body_modification_pk": jack.pk,
                    "mode": "switch_active",
                },
            )
        )
        second.refresh_from_db()
        self.assertFalse(second.jacked_in)
        self.assertEqual(toggle(second).status_code, 404)
        # The mount's caption names its position only once.
        for name, label, text in (
            ("Steuerbordrumpf", "Steuerbord", "Steuerbordrumpf"),
            ("Bug des Steuerbordrumpfs", "Bug", "Bug des Steuerbordrumpfs"),
            ("Dach", "Fahrerseite", "Fahrerseite, Dach"),
        ):
            with self.subTest(name=name):
                mount = SimpleNamespace(name=name)
                self.assertEqual(
                    Slot(mount, "top", "", position_label=label).place_text, text
                )

    def slot(self, row, user=None, **params):
        if user is not None:
            self.client.force_login(user)
        url = reverse(
            "characters:xhr_vehicle_slot",
            kwargs={
                "pk": self.character.pk,
                "vehicle_pk": row.pk,
                "mount_pk": self.mount.pk,
            },
        )
        return url + (
            "?" + "&".join(f"{k}={v}" for k, v in params.items()) if params else ""
        )

    def test_the_slot_dialog_shows_each_machinery_with_its_description(self):
        """VH9: name, kind and size, the description (a long one opens in place)
        and the actions in their own column, for the installed and the fitting."""
        from apps.vehicles.models import VehicleMachinery

        self.character.extensions.add(self.vehicles)
        self.gun.extensions.add(self.epoch)
        self.gun.description_de = "Ein MG auf einem [[drehkranz|Drehkranz]]."
        self.gun.save()
        long_text = "Zwei Läufe und ein Zielcomputer. " * 10
        cannon = VehicleMachinery.objects.create(
            name_de="Doppelläufige Hochgeschwindigkeits-Gaußkanone mit Zielerfassungsmodul",
            kind="weapon",
            size=2,
            description_de=long_text,
        )
        cannon.extensions.add(self.epoch)
        row = self.own()
        row.install(self.mount, self.gun)

        response = self.client.get(self.slot(row))

        self.assertEqual(response.status_code, 200)
        html = response.content.decode()
        # The installed one and the choice (the installed one is no choice) each
        # have a text and an action column.
        self.assertEqual(list(response.context["choices"]), [cannon])
        self.assertEqual(html.count('class="vehicle-slot-choice-text"'), 2)
        self.assertEqual(html.count('class="vehicle-slot-choice-actions"'), 2)
        # A short description in full, wiki links as plain text.
        self.assertContains(response, "Ein MG auf einem Drehkranz.", count=1)
        # A long one: its start, the whole text behind "More".
        self.assertContains(
            response, '<details class="vehicle-slot-description">', count=1
        )
        self.assertContains(response, "Zwei Läufe und ein Zielcomputer. Zwei")
        self.assertContains(response, cannon.name_de)

    def test_the_damage_table_sits_right_under_the_structure(self):
        self.own()

        html = self.client.get(self.fragment).content.decode()

        structure = html.index("vehicle-gauge vehicle-structure")
        damage = html.index("vehicle-gauge vehicle-damage")
        tempo = html.index("vehicle-gauge vehicle-tempo")
        self.assertLess(structure, damage)
        self.assertLess(damage, tempo)
        self.assertEqual(html.count("vehicle-gauge vehicle-damage"), 1)

    def test_a_slot_installs_buys_and_removes_fitting_machinery(self):
        from apps.armory.models import CurrencyMapUnit
        from apps.vehicles.models import VehicleMachinery

        self.character.extensions.add(self.vehicles)
        self.gun.extensions.add(self.epoch)
        self.gun.price = 30
        self.gun.save()
        too_big = VehicleMachinery.objects.create(
            name_de="Kanone", kind="weapon", size=3
        )
        too_big.extensions.add(self.epoch)
        other_kind = VehicleMachinery.objects.create(
            name_de="Winde", kind="equipment", size=1
        )
        other_kind.extensions.add(self.epoch)
        coin = CurrencyMapUnit.objects.create(
            currency_map=self.character.currency_map,
            name_de="Münze",
            value=1,
            is_common=True,
        )
        purse = self.character.charactercurrency_set.create(
            currency_map_unit=coin, quantity=40
        )
        row = self.own()

        # The dialog offers what fits: the mount's kind, not larger.
        dialog = self.client.get(self.slot(row))
        self.assertEqual(list(dialog.context["choices"]), [self.gun])
        self.assertEqual(
            self.client.get(self.slot(row, user=self.viewer)).status_code, 403
        )
        self.client.force_login(self.owner)
        for refused in (too_big, other_kind):
            with self.subTest(refused=refused.name_de):
                response = self.client.post(
                    self.slot(row, action="install", machinery=refused.pk)
                )
                self.assertEqual(response.status_code, 404)
        # Bought: paid like gear; a second time there is not enough money.
        self.client.post(self.slot(row, action="install", machinery=self.gun.pk, buy=1))
        purse.refresh_from_db()
        self.assertEqual(
            (row.charactervehiclemachinery_set.get().machinery, purse.quantity),
            (self.gun, 10),
        )
        self.assertEqual(
            self.client.post(
                self.slot(row, action="install", machinery=self.gun.pk, buy=1)
            ).status_code,
            400,
        )
        self.client.post(self.slot(row, action="operational"))
        self.assertFalse(row.charactervehiclemachinery_set.get().is_operational)
        self.client.post(self.slot(row, action="remove"))
        self.assertFalse(row.charactervehiclemachinery_set.exists())
        # Without the extension: only the operational toggle (state in play).
        row.install(self.mount, self.gun)
        self.character.extensions.remove(self.vehicles)
        self.assertEqual(
            self.client.post(self.slot(row, action="remove")).status_code, 404
        )
        self.client.post(self.slot(row, action="operational"))
        self.assertFalse(row.charactervehiclemachinery_set.get().is_operational)
        # The tab's slot opens the dialog for editors only.
        self.assertContains(
            self.client.get(self.fragment), f'data-modal-url="{self.slot(row)}"'
        )
        self.client.force_login(self.viewer)
        self.assertNotContains(
            self.client.get(self.fragment), f'data-modal-url="{self.slot(row)}"'
        )

    def test_the_pdf_fills_the_vehicle_page(self):
        from apps.characters.sheet_pdf import _vehicle_values
        from apps.vehicles.models import Vehicle, VehicleType

        row = self.own()
        row.install(self.mount, self.gun)
        row.structure_damage = 3
        row.fuel = 1
        row.engine_hits = 1
        # Above the top speed after the engine hit (3): the sheet prints 3.
        row.current_speed = 4
        row.save()
        drones = VehicleType.objects.create(name_de="Drohnen", kind="drone")
        drone = Vehicle.objects.create(
            name_de="Wespe", type=drones, autopilot=3, structure=4
        )
        self.character.charactervehicle_set.create(vehicle=drone, current_speed=2)
        values = _vehicle_values(self.character)
        self.assertEqual(
            {
                name: values[f"vehicle-1-{name}"]
                for name in (
                    "name",
                    "handling",
                    "speed",
                    "current-speed",
                    "structure",
                    "structure-max",
                    "fuel-reserve",
                    "fuel-full",
                )
            },
            {
                "name": "Libelle",
                "handling": "+2",
                "speed": 3,
                "current-speed": 3,
                "structure": 7,
                "structure-max": 10,
                "fuel-reserve": True,
                "fuel-full": False,
            },
        )
        self.assertEqual(
            (values["vehicle-1-protection-1"], values["vehicle-1-protection-2"]),
            ("N", "N"),
        )
        self.assertEqual(values["vehicle-1-mounts-1-1"], "Lafette / MG")
        self.assertIn("Antrieb -1", values["vehicle-1-damage"])
        # Drones go to the drones table.
        self.assertEqual((values["drones-1-1"], values["drones-1-8"]), ("Wespe", 3))
        # Column 3 is the top speed, column 10 the current tempo.
        self.assertEqual((values["drones-1-3"], values["drones-1-10"]), (3, 2))
        self.assertNotIn("vehicle-2-name", values)

    def test_the_pdf_ticks_the_new_conditions_by_their_english_name(self):
        """The sheet's condition fields are ``condition-<field_key(name_en)>``:
        the conditions the rulebook added match their fields."""
        from apps.characters.sheet_pdf import _condition_values
        from apps.rules.models import StatusEffect

        names = ("Disoriented", "Paralysed", "Prone", "Grappled", "Blind", "Exhausted")
        for name in names:
            effect = StatusEffect.objects.create(name_de=name, name_en=name)
            self.character.characterstatuseffect_set.create(status_effect=effect)

        values = _condition_values(self.character)

        for field in (
            "disoriented",
            "paralysed",
            "prone",
            "grappled",
            "blind",
            "exhausted",
        ):
            with self.subTest(field=field):
                self.assertIs(values[f"condition-{field}"], True)


class FavoriteButtonTests(TestCase):
    """The favourite star (shared/_favorite_button.html, MN1): a fixed name with
    aria-pressed for the state, and an id from its URL so htmx keeps the focus
    on the swapped button."""

    def test_the_toggle_keeps_the_name_and_the_id_and_flips_the_state(self):
        from django.utils import translation

        user = User.objects.create_user("fav-owner")
        character = make_character(user)
        self.client.force_login(user)
        url = reverse("characters:xhr_toggle_favorite", kwargs={"pk": character.pk})
        with translation.override("de"):
            first = self.client.post(url).content.decode()
            second = self.client.post(url).content.decode()
        button_id = f'id="favorite-{slugify(url)}"'
        for text, pressed in ((first, "true"), (second, "false")):
            with self.subTest(pressed=pressed):
                self.assertIn(button_id, text)
                self.assertIn(f'aria-pressed="{pressed}"', text)
                self.assertIn('aria-label="Favorit"', text)
                self.assertNotIn("favorites", text)


class AttackModeCritTests(TestCase):
    """RB4: burst fire (an attack mode with ``can_crit`` off) cannot crit; its
    attack rolls say so, and the saved roll counts no crits."""

    @classmethod
    def setUpTestData(cls):
        from apps.armory.models import AttackMode

        cls.owner = User.objects.create_user("crit-owner")
        cls.character = make_character(cls.owner)
        weapon = Weapon.objects.create(
            name_de="Sturmgewehr",
            type=WeaponType.objects.create(name_de="Gewehre"),
            weight=4,
            price=10,
        )
        cls.burst = AttackMode.objects.create(name_de="Feuerstoß", can_crit=False)
        cls.single = AttackMode.objects.create(name_de="Einzelschuss")
        weapon.attack_modes.add(cls.burst, cls.single)
        cls.row = cls.character.characterweapon_set.create(weapon=weapon)

    @patch(
        "apps.characters.models.CharacterWeapon.value_for_attack_mode",
        return_value=3,
    )
    @patch("apps.characters.views.gear.roll_and_send")
    def test_the_attack_roll_carries_the_mode_and_counts_no_crits(
        self, roll_and_send, _value
    ):
        from apps.campaigns.models import Roll

        self.client.force_login(self.owner)
        for mode, can_crit in ((self.burst, False), (self.single, True)):
            with self.subTest(mode=mode.name):
                self.client.post(
                    reverse(
                        "characters:attack",
                        kwargs={
                            "characterweapon_pk": self.row.pk,
                            "attack_mode_pk": mode.pk,
                        },
                    )
                )
                self.assertEqual(roll_and_send.call_args.kwargs["can_crit"], can_crit)

                roll = Roll.objects.create(
                    character=self.character,
                    results_csv="17,11,3",
                    minimum_roll=5,
                    can_crit=can_crit,
                )
                self.assertEqual(
                    (roll.crit_count, roll.successes_count),
                    (2 if can_crit else 0, 2),
                )

        # A broken weapon can neither attack nor parry: nothing is rolled and
        # no ammunition is used.
        roll_and_send.reset_mock()
        self.row.refresh_from_db()
        capacity_used = self.row.capacity_used
        type(self.row).objects.filter(pk=self.row.pk).update(condition=0)
        response = self.client.post(
            reverse(
                "characters:attack",
                kwargs={
                    "characterweapon_pk": self.row.pk,
                    "attack_mode_pk": self.single.pk,
                },
            )
        )
        self.assertEqual(response.status_code, 400)
        roll_and_send.assert_not_called()
        self.row.refresh_from_db()
        self.assertEqual(self.row.capacity_used, capacity_used)


class WeaponModificationModalTests(TestCase):
    """WM1: the weapon's modification modal lists what fits the weapon by
    type (no empty types), marks what is installed and what a one-per-weapon
    type replaces, shows the common currency, and admin links only to staff
    who may change modifications."""

    @classmethod
    def setUpTestData(cls):
        from apps.armory.models import (
            CurrencyMapUnit,
            Keyword,
            WeaponModification,
            WeaponModificationType,
        )

        cls.owner = User.objects.create_user("wm-owner")
        cls.character = make_character(cls.owner)
        cls.coins = CurrencyMapUnit.objects.create(
            currency_map=cls.character.currency_map, name_de="Taler", is_common=True
        )
        core = Extension.objects.create(
            name_de="Kern", identifier="wm-core", is_mandatory=True
        )
        pistols = WeaponType.objects.create(name_de="Pistolen")
        rifles = WeaponType.objects.create(name_de="Gewehre")
        weapon = Weapon.objects.create(
            name_de="Pistole", type=pistols, weight=1, price=1
        )
        cls.row = cls.character.characterweapon_set.create(weapon=weapon)
        sights = WeaponModificationType.objects.create(
            name_de="Visiere", unique_equip=True
        )
        barrels = WeaponModificationType.objects.create(name_de="Lauf")
        stocks = WeaponModificationType.objects.create(name_de="Schaft")
        capacity = Keyword.objects.create(identifier="wm-capacity", name_de="Kapazität")

        def mod(name, mod_type, weapon_type, price=10):
            obj = WeaponModification.objects.create(
                name_de=name, type=mod_type, price=price
            )
            obj.extensions.add(core)
            obj.available_for_weapon_types.add(weapon_type)
            return obj

        cls.red_dot = mod("Rotpunkt", sights, pistols)
        cls.holo = mod("Holo", sights, pistols, price=80)
        cls.silencer = mod("Schalldämpfer", barrels, pistols)
        cls.silencer.weaponmodificationkeyword_set.create(keyword=capacity, value=-1)
        mod("Kolben", stocks, rifles)
        cls.row.modifications.add(cls.red_dot)

    def context(self, user):
        self.client.force_login(user)
        response = self.client.get(
            reverse(
                "characters:xhr_add_weapon_modification",
                kwargs={"pk": self.character.pk},
            ),
            {"character_weapon_id": self.row.pk},
        )
        self.assertEqual(response.status_code, 200)
        return response.context

    def test_the_modal_shows_what_fits_and_what_is_installed(self):
        context = self.context(self.owner)

        groups = {
            str(group.type): {
                str(option.modification): (
                    option.installed,
                    [str(m) for m in option.replaces],
                    [(row.keyword.name, row.value) for row in option.keywords],
                )
                for option in group.options
            }
            for group in context["groups"]
        }
        # The stock only fits rifles: its type is left out.
        self.assertEqual(
            groups,
            {
                "Lauf": {"Schalldämpfer": (False, [], [("Kapazität", -1)])},
                "Visiere": {
                    "Holo": (False, ["Rotpunkt"], []),
                    "Rotpunkt": (True, [], []),
                },
            },
        )
        self.assertEqual(context["installed"], [self.red_dot])
        self.assertEqual(context["currency_unit"], self.coins)
        self.assertFalse(context["show_admin_links"])

    def test_admin_links_only_for_staff_who_may_change_modifications(self):
        from django.contrib.auth.models import Permission

        staff = User.objects.create_user("wm-staff", is_staff=True)
        self.character.created_by = staff
        self.character.save()
        self.assertFalse(self.context(staff)["show_admin_links"])
        staff.user_permissions.add(
            Permission.objects.get(codename="change_weaponmodification")
        )
        staff = User.objects.get(pk=staff.pk)
        self.assertTrue(self.context(staff)["show_admin_links"])

    # WM2: the modal stays open; every action leads back to it.

    def post_add(self, user, modification, row=None):
        self.client.force_login(user)
        return self.client.post(
            reverse(
                "characters:xhr_add_weapon_modification",
                kwargs={"pk": self.character.pk},
            ),
            {
                "weapon_modification_pk": modification.pk,
                "character_weapon_pk": (row or self.row).pk,
            },
        )

    def post_remove(self, user, modification, row=None, **data):
        self.client.force_login(user)
        return self.client.post(
            reverse(
                "characters:xhr_remove_weapon_modification",
                kwargs={
                    "pk": self.character.pk,
                    "weapon_pk": (row or self.row).pk,
                    "weapon_modification_pk": modification.pk,
                },
            ),
            data,
        )

    def test_add_replace_and_remove_lead_back_to_the_modal(self):
        for action, post, done, message, installed in (
            (
                "add",
                lambda: self.post_add(self.owner, self.silencer),
                "added",
                "Schalldämpfer installed.",
                ["Rotpunkt", "Schalldämpfer"],
            ),
            (
                "replace",
                lambda: self.post_add(self.owner, self.holo),
                "replaced",
                "Holo installed, replacing Rotpunkt.",
                ["Holo", "Schalldämpfer"],
            ),
            (
                "remove",
                lambda: self.post_remove(self.owner, self.holo, return_to="modal"),
                "removed",
                "Holo removed.",
                ["Schalldämpfer"],
            ),
        ):
            with self.subTest(action=action), translation.override("en"):
                response = post()
                self.assertEqual(response.status_code, 302)
                self.assertIn(f"done={done}", response.url)
                followed = self.client.get(
                    response.url, headers={"accept-language": "en"}
                )
                self.assertEqual(followed.context["done"], done)
                self.assertEqual(str(followed.context["done_message"]), message)
                self.assertTrue(followed.context["may_edit"])
                self.assertEqual(
                    sorted(str(m) for m in self.row.modifications.all()), installed
                )

    def test_adding_twice_installs_once_and_a_misfit_is_refused_in_the_modal(self):
        from apps.armory.models import WeaponModification

        self.post_add(self.owner, self.silencer)
        self.post_add(self.owner, self.silencer)
        self.assertEqual(self.row.modifications.filter(pk=self.silencer.pk).count(), 1)

        stock = WeaponModification.objects.get(name_de="Kolben")
        response = self.post_add(self.owner, stock)
        self.assertEqual(response.status_code, 400)
        self.assertIn("error_message", response.context)
        self.assertFalse(self.row.modifications.filter(pk=stock.pk).exists())

    def test_remove_takes_it_off_that_weapon_only(self):
        other = self.character.characterweapon_set.create(weapon=self.row.weapon)
        other.modifications.add(self.red_dot)

        # The weapon sidebar's remove keeps its JSON answer.
        response = self.post_remove(self.owner, self.red_dot)
        self.assertJSONEqual(response.content, {"status": "ok"})
        self.assertFalse(self.row.modifications.exists())
        self.assertEqual(list(other.modifications.all()), [self.red_dot])

    def test_only_editors_change_modifications(self):
        stranger = User.objects.create_user("wm-stranger")
        self.client.force_login(stranger)
        url = reverse(
            "characters:xhr_add_weapon_modification", kwargs={"pk": self.character.pk}
        )
        response = self.client.get(url, {"character_weapon_id": self.row.pk})
        self.assertEqual(response.status_code, 403)
        self.assertEqual(self.post_add(stranger, self.silencer).status_code, 403)
        response = self.post_remove(stranger, self.red_dot, return_to="modal")
        self.assertJSONEqual(response.content, {"status": "forbidden"})
        self.assertEqual(list(self.row.modifications.all()), [self.red_dot])


class CivicScoreTests(TestCase):
    """The civic score of Sternlos characters (extension project2070): the
    templates' base_civic_score plus the change in play, shown in 0..100,
    with one star per 20 points begun."""

    def setUp(self):
        from apps.rules.models import TemplateModifier

        self.owner = User.objects.create_user("civic-owner")
        self.stranger = User.objects.create_user("civic-stranger")
        self.character = make_character(self.owner)
        self.character.extensions.add(
            Extension.objects.create(
                name_de="Epoch", identifier="civic-epoch", type="e"
            )
        )
        self.sternlos = Extension.objects.create(
            name_de="Sternlos", identifier="project2070", type="w"
        )
        self.character.extensions.add(self.sternlos)
        category = TemplateCategory.objects.create(
            name_de="Lebensumstände", sort_order=1
        )
        self.template = Template.objects.create(
            name_de="Bürger Basis", name_en="Citizen Basic", category=category
        )
        TemplateModifier.objects.create(
            template=self.template, aspect="base_civic_score", aspect_modifier=40
        )
        self.character.charactertemplate_set.create(template=self.template)

    def fresh(self):
        return Character.objects.get(pk=self.character.pk)

    def set_gained(self, value):
        Character.objects.filter(pk=self.character.pk).update(civic_score_gained=value)

    def step(self, step, user=None):
        self.client.force_login(user or self.owner)
        return self.client.post(
            reverse(
                "characters:modify_civic_score",
                kwargs={"pk": self.character.pk, "step": step},
            )
        )

    def sidebar(self):
        return self.client.get(
            reverse(
                "characters:xhr_sidebar",
                kwargs={"pk": self.character.pk, "sidebar_template": "civic_score"},
            )
        )

    def test_breakdown_has_the_templates_and_the_change_in_play_but_no_lineage(self):
        from apps.characters.breakdown import MANUAL, TEMPLATE

        self.set_gained(-5)
        with translation.override("en"):
            breakdown = self.fresh().civic_score_breakdown()

        self.assertEqual(breakdown.total, 35)
        self.assertEqual(
            [(e.kind, str(e.label), e.amount) for e in breakdown.entries],
            [(TEMPLATE, "Citizen Basic", 40), (MANUAL, "Changed in play", -5)],
        )

    def test_without_sources_the_change_in_play_is_the_one_line(self):
        from apps.characters.breakdown import MANUAL

        self.character.charactertemplate_set.all().delete()
        breakdown = self.fresh().civic_score_breakdown()

        self.assertEqual(breakdown.total, 0)
        self.assertEqual([e.kind for e in breakdown.entries], [MANUAL])

    def test_score_is_clamped_and_stars_round_up(self):
        self.character.charactertemplate_set.all().delete()
        for total, score, stars in (
            (0, 0, 0),
            (1, 1, 1),
            (20, 20, 1),
            (21, 21, 2),
            (40, 40, 2),
            (41, 41, 3),
            (80, 80, 4),
            (81, 81, 5),
            (100, 100, 5),
            (130, 100, 5),
            (-10, 0, 0),
        ):
            with self.subTest(total=total):
                self.set_gained(total)
                character = self.fresh()
                self.assertEqual(character.civic_score, score)
                self.assertEqual(character.civic_stars, stars)

    def test_stepper_changes_the_part_gained_in_play_within_0_to_100(self):
        for step, score, gained in (
            ("plus5", 45, 5),
            ("minus1", 44, 4),
            ("plus1", 45, 5),
            ("minus5", 40, 0),
        ):
            with self.subTest(step=step):
                response = self.step(step)
                self.assertJSONEqual(response.content, {"status": "ok", "value": score})
                self.assertEqual(self.fresh().civic_score_gained, gained)

        # A step past an end stops there.
        self.set_gained(58)
        self.step("plus5")
        self.assertEqual(
            (self.fresh().civic_score, self.fresh().civic_score_gained), (100, 60)
        )
        self.step("plus1")
        self.assertEqual(self.fresh().civic_score_gained, 60)
        self.set_gained(-38)
        self.step("minus5")
        self.assertEqual(
            (self.fresh().civic_score, self.fresh().civic_score_gained), (0, -40)
        )

        # Out of range (a template changed): the step starts from the shown value.
        self.set_gained(90)
        self.step("minus1")
        self.assertEqual(
            (self.fresh().civic_score, self.fresh().civic_score_gained), (99, 59)
        )

    def test_stepper_needs_edit_rights_sternlos_and_a_known_step(self):
        self.assertEqual(self.step("plus5", self.stranger).status_code, 403)
        self.client.logout()
        response = self.client.post(
            reverse(
                "characters:modify_civic_score",
                kwargs={"pk": self.character.pk, "step": "plus5"},
            )
        )
        self.assertEqual(response.status_code, 403)
        self.assertEqual(self.step("plus7").status_code, 404)
        self.character.extensions.remove(self.sternlos)
        self.assertEqual(self.step("plus5").status_code, 404)
        self.assertEqual(self.fresh().civic_score_gained, 0)

    def test_sidebar_shows_the_stepper_to_editors_and_the_breakdown(self):
        self.client.force_login(self.owner)
        response = self.client.get(
            reverse(
                "characters:xhr_sidebar",
                kwargs={"pk": self.character.pk, "sidebar_template": "civic_score"},
            ),
            headers={"accept-language": "en"},
        )

        self.assertContains(response, "Where the civic score comes from")
        self.assertContains(response, "Citizen Basic")
        self.assertContains(
            response,
            reverse(
                "characters:modify_civic_score",
                kwargs={"pk": self.character.pk, "step": "minus5"},
            ),
        )
        self.assertContains(response, "2 of 5 stars")

        self.client.force_login(self.stranger)
        response = self.sidebar()
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "sidebar-step-text")

    def test_sidebar_turns_off_the_buttons_at_the_ends(self):
        self.client.force_login(self.owner)
        self.set_gained(-40)
        response = self.sidebar()
        self.assertEqual(response.content.decode().count(" disabled"), 2)
        self.assertContains(response, "is-unrated")

    def test_sidebar_and_tile_only_for_sternlos(self):
        from apps.characters.views.sheet import sheet_section_context

        self.client.force_login(self.owner)
        status = reverse(
            "characters:xhr_detail_fragment",
            kwargs={"pk": self.character.pk, "fragment_template": "status"},
        )
        self.assertContains(self.client.get(status), "character-vital-civic")
        self.assertTrue(sheet_section_context(self.fresh())["show_civic"])

        self.character.extensions.remove(self.sternlos)
        self.assertNotContains(self.client.get(status), "character-vital-civic")
        self.assertEqual(self.sidebar().status_code, 404)
        self.assertFalse(sheet_section_context(self.fresh())["show_civic"])

    def test_page_header_shows_the_score_instead_of_the_decoration(self):
        """The character page's header carries the modifier that hides the
        Sternlos theme's decorative rating; a Sternlos character shows its
        own civic score there, reloaded with the status tiles."""
        self.client.force_login(self.owner)
        detail = reverse("characters:detail", kwargs={"slug": self.character.slug})
        header = reverse(
            "characters:xhr_detail_fragment",
            kwargs={"pk": self.character.pk, "fragment_template": "header_civic"},
        )
        self.set_gained(15)
        response = self.client.get(detail)
        self.assertContains(response, "in-page-header-character")
        self.assertContains(response, "civic-header-chip")
        self.assertContains(response, header)
        with translation.override("de"):
            fragment = self.client.get(header)
        self.assertContains(fragment, "55<")
        self.assertNotContains(fragment, "unbewertet")

        self.set_gained(-40)
        with translation.override("de"):
            self.assertContains(self.client.get(header), "unbewertet")

        self.character.extensions.remove(self.sternlos)
        response = self.client.get(detail)
        self.assertContains(response, "in-page-header-character")
        self.assertNotContains(response, "civic-header-chip")
        self.assertNotContains(self.client.get(header), "civic-header-chip")

    def test_unrated_reads_as_unrated(self):
        self.client.force_login(self.owner)
        self.set_gained(-40)
        with translation.override("de"):
            response = self.client.get(
                reverse(
                    "characters:xhr_detail_fragment",
                    kwargs={"pk": self.character.pk, "fragment_template": "status"},
                )
            )
        self.assertContains(response, "unbewertet")
        self.assertContains(response, "Bürgerwert")

    def test_clone_copies_the_change_in_play(self):
        self.set_gained(12)

        clone = self.fresh().clone()

        self.assertEqual(clone.civic_score_gained, 12)

    def test_the_pdf_fills_the_score_and_ticks_one_star_per_20_points_begun(self):
        from apps.characters.sheet_pdf import _extension_values

        sheet = make_form_pdf(
            [("civic-score", "/Tx", 30)]
            + [(f"civic-star-{star}", "/Btn", 10) for star in range(1, 6)]
        )
        for gained, score, stars in ((-40, 0, 0), (15, 55, 3), (60, 100, 5)):
            with self.subTest(score=score):
                self.set_gained(gained)
                values = _extension_values(self.fresh())
                sheet.seek(0)
                fields = PdfReader(
                    BytesIO(fill_character_sheet(sheet, values))
                ).get_fields()

                self.assertEqual(fields["civic-score"]["/V"], str(score))
                self.assertEqual(
                    [
                        fields[f"civic-star-{star}"].get("/V") == "/Yes"
                        for star in range(1, 6)
                    ],
                    [star <= stars for star in range(1, 6)],
                )

        # Sheets of other worlds have no civic fields: the values are dropped.
        fields = PdfReader(
            BytesIO(fill_character_sheet(make_form_pdf([("name", "/Tx", 200)]), values))
        ).get_fields()
        self.assertEqual(list(fields), ["name"])
        # Characters without Sternlos get no civic values.
        self.character.extensions.remove(self.sternlos)
        self.assertNotIn("civic-score", _extension_values(self.fresh()))

    def test_the_pdf_computes_the_civic_score_once(self):
        from apps.characters.sheet_pdf import _civic_values

        character = self.fresh()
        with patch.object(
            Character,
            "civic_score_breakdown",
            autospec=True,
            side_effect=Character.civic_score_breakdown,
        ) as breakdown:
            values = _civic_values(character)
        self.assertEqual(breakdown.call_count, 1)
        self.assertEqual(values["civic-score"], 40)
        self.assertTrue(values["civic-star-2"])
        self.assertFalse(values["civic-star-3"])


class WikiOriginalTests(TestCase):
    """The original of a wiki page's person belongs to the page: its editors
    edit it, who may view the world sees it, and only copies are played."""

    @classmethod
    def setUpTestData(cls):
        from apps.campaigns.models import Campaign
        from apps.plots.models import Plot, PlotElement
        from apps.worlds.models import WikiPage

        cls.users = {
            name: User.objects.create_user(f"original-{name}")
            for name in ("author", "member", "stranger")
        }
        cls.users["staff"] = User.objects.create_user("original-staff", is_staff=True)
        cls.users["anonymous"] = AnonymousUser()
        cls.world = World.objects.create(
            name_de="Eigene", slug="original-w", created_by=cls.users["author"]
        )
        cls.world.members.add(cls.users["member"])
        cls.page = WikiPage.objects.create(
            name_de="Thyria", slug="original-thyria", world=cls.world, is_person=True
        )
        cls.original = make_character(None, name="Thyria", wiki_page=cls.page)
        cls.original.characternote_set.create(
            subject="Geheim", text="", is_private=True
        )
        cls.original.characternote_set.create(
            subject="Bekannt", text="", is_private=False
        )
        cls.page.character = cls.original
        cls.page.save()

        extensions = {
            "world_extension": Extension.objects.create(
                name_de="Welt", identifier="original-w", type="w"
            ),
            "epoch_extension": Extension.objects.create(
                name_de="Epoche", identifier="original-e", type="e"
            ),
        }
        # The sheet's header needs an epoch.
        cls.original.extensions.add(extensions["epoch_extension"])
        cls.gm = User.objects.create_user("original-gm")
        cls.campaign = Campaign.objects.create(
            name="Runde",
            created_by=cls.gm,
            currency_map=CurrencyMap.objects.create(name="Taler"),
            **extensions,
        )
        cls.plot = Plot.objects.create(
            name="Plot",
            player_abstract="",
            gm_description="",
            created_by=cls.gm,
            campaign=cls.campaign,
            **extensions,
        )
        cls.element = PlotElement.objects.create(plot=cls.plot, name="Szene")

    def publish(self):
        World.objects.filter(pk=self.world.pk).update(visibility="public")

    def test_the_page_and_its_world_decide_who_edits_and_sees_it(self):
        def allowed(check):
            original = Character.objects.get(pk=self.original.pk)
            return {name for name, user in self.users.items() if check(original, user)}

        authors = {"author", "member"}
        sheet = self.original.get_absolute_url()
        for state, change, editors, viewers in (
            ("private", {}, authors, authors),
            ("public", {"visibility": "public"}, authors, set(self.users)),
            ("core", {"is_core": True}, {"staff"}, set(self.users)),
            (
                "inactive",
                {"is_core": False, "is_active": False},
                authors,
                authors,
            ),
        ):
            World.objects.filter(pk=self.world.pk).update(**change)
            with self.subTest(world=state):
                self.assertEqual(allowed(Character.may_edit), editors)
                self.assertEqual(allowed(Character.may_view_sheet), viewers)
                self.client.logout()
                response = self.client.get(sheet)
                expected = 200 if "anonymous" in viewers else 403
                self.assertEqual(response.status_code, expected)

    def test_the_modals_and_the_image_form_refuse_who_may_not_see_it(self):
        weapon = add_weapon(self.original)
        for name in ("anonymous", "stranger", "staff"):
            user = self.users[name] if name != "anonymous" else None
            for view, response in edit_endpoint_responses(
                self.client, user, self.original, weapon
            ):
                with self.subTest(user=name, view=view):
                    self.assertEqual(response.status_code, 403)

    def test_it_never_enters_play(self):
        from apps.plots.models import PlotElementNpc

        original = Character.objects.get(pk=self.original.pk)
        for field, value in (
            ("plot", self.plot),
            ("campaign", self.campaign),
            # Nor does it become a character of its own.
            ("created_by", self.gm),
            ("wiki_page", None),
        ):
            changed = Character.objects.get(pk=self.original.pk)
            setattr(changed, field, value)
            with self.subTest(field=field), self.assertRaises(ValidationError):
                changed.save()
        with self.assertRaises(IntegrityError), transaction.atomic():
            Character.objects.filter(pk=original.pk).update(plot=self.plot)
        with self.assertRaises(ValidationError):
            PlotElementNpc(plotelement=self.element, character=original).full_clean()

        self.assertRaises(ProtectedError, original.delete)

    @patch.object(Character, "get_attribute_value", return_value=1)
    @patch.object(CharacterRecipe, "brewing_pool", return_value=1)
    def test_the_server_refuses_its_counters_and_changes_those_of_a_copy(self, *_):
        from apps.armory.models import ProtectionType, RiotGearProtection
        from apps.campaigns.consumers import send_roll
        from apps.characters.models import CharacterRiotGearProtectionUsed

        gear = RiotGear.objects.create(
            name_de="Weste",
            type=RiotGearType.objects.create(name_de="Westen"),
            weight=1,
            price=1,
        )
        kind = ProtectionType.objects.create(name_de="Ballistik", letter_de="b")
        RiotGearProtection.objects.create(riot_gear=gear, protection_type=kind, value=3)
        recipe = Recipe.objects.create(
            name_de="Trank",
            category=RecipeCategory.objects.create(name_de="Tränke"),
            difficulty=RecipeDifficulty.objects.create(name_de="Leicht"),
        )
        self.original.characterattribute_set.create(
            attribute=Attribute.objects.create(
                name_de="Schnelligkeit", identifier="quickness"
            )
        )
        # What was rolled before it became an original stays with it.
        self.original.latest_initiative = 7
        self.original.save()
        author = self.users["author"]
        copy = self.original.clone(created_by=author)
        self.assertEqual(copy.latest_initiative, 0)
        extensions = [
            Extension.objects.create(name_de=name, identifier=name, type="x")
            for name in ("project2070", "potions")
        ]
        for character in (self.original, copy):
            character.extensions.add(*extensions)
            worn = character.characterriotgear_set.create(
                riot_gear=gear, is_equipped=True
            )
            CharacterRiotGearProtectionUsed.objects.create(
                character_riot_gear=worn, protection_type=kind, value=1
            )
            character.characterrecipe_set.create(recipe=recipe, prepared_amount=1)
            Character.objects.filter(pk=character.pk).update(
                health=3,
                arcana=2,
                grace=2,
                attitude=50,
                stress=2,
                bonus_dice_used=1,
                civic_score_gained=50,
            )

        def state(character):
            """All that the counters change."""
            row = Character.objects.filter(pk=character.pk).values().get()
            del row["modified_at"]
            return (
                row,
                list(
                    CharacterRiotGearProtectionUsed.objects.filter(
                        character_riot_gear__character=character
                    ).values_list("value")
                ),
                list(character.characterrecipe_set.values_list("prepared_amount")),
                character.reputation_awards.count(),
                character.roll_set.count(),
            )

        shield = {"protection_type_pk": kind.pk, "riot_gear_pk": gear.pk}
        self.client.force_login(author)
        for view, template, button in (
            ("xhr_sidebar", "protection", "/protection/"),
            ("xhr_sidebar", "recipe", "/use/"),
            ("xhr_detail_fragment", "recipes", "/use/"),
            ("xhr_sidebar", "combat", 'data-dice-save-to="initiative"'),
            ("xhr_sidebar", "initiative", 'data-dice-save-to="initiative"'),
        ):
            for character, offered in ((self.original, False), (copy, True)):
                pk = character.pk
                if template == "recipe":
                    pk = character.characterrecipe_set.get().pk
                key = f"{view.removeprefix('xhr_').removeprefix('detail_')}_template"
                url = reverse(f"characters:{view}", kwargs={"pk": pk, key: template})
                with self.subTest(template=template, offered=offered):
                    html = self.client.get(url).content.decode()
                    self.assertEqual(button in html, offered)

        for name, kwargs, data in (
            ("modify_health", {"mode": "wound"}, {}),
            ("modify_arcana", {"mode": "use"}, {}),
            ("modify_grace", {"mode": "use"}, {}),
            ("modify_attitude", {"mode": "use"}, {}),
            ("modify_stress", {"kind": "stress", "mode": "remove"}, {}),
            ("modify_dice", {"mode": "remove_bonus"}, {}),
            ("modify_civic_score", {"step": next(iter(CIVIC_SCORE_STEPS))}, {}),
            ("xhr_modify_reputation", {}, {"amount": "2", "reason": "Mut"}),
            ("spend_protection", shield, {}),
            ("unspend_protection", shield, {}),
            ("restore_protection", {}, {}),
            ("recipe_action", {"mode": "use"}, {}),
            ("recipe_action", {"mode": "brew"}, {}),
            ("xhr_rest", {}, {}),
        ):
            for character, refused in ((self.original, True), (copy, False)):
                pk = character.pk
                if name == "recipe_action":
                    pk = character.characterrecipe_set.get().pk
                before = state(character)
                with self.subTest(counter=name, original=refused, **kwargs):
                    response = self.client.post(
                        reverse(f"characters:{name}", kwargs={"pk": pk, **kwargs}), data
                    )
                    self.assertEqual(response.status_code == 403, refused)
                    self.assertEqual(state(character) == before, refused)

        # Its dice may roll, but the result isn't stored.
        for character, stored in ((self.original, False), (copy, True)):
            with self.subTest(counter="initiative", original=not stored):
                roll = send_roll(
                    character.pk, "9d6", "Initiative", "", save_to="initiative"
                )
                character.refresh_from_db()
                self.assertEqual(
                    character.latest_initiative, roll.get_sum() if stored else 7
                )

    def test_copies_have_a_creator_and_no_private_notes(self):
        def add_to_plot():
            return self.client.post(
                reverse(
                    "plots:add_plot_npc",
                    kwargs={
                        "pk": self.element.pk,
                        "character_pk": self.original.pk,
                    },
                )
            ).status_code

        with self.assertRaises(ValueError):
            self.original.clone()
        self.client.force_login(self.gm)
        self.assertEqual(add_to_plot(), 403)
        self.publish()
        self.assertEqual(add_to_plot(), 200)
        npc = self.element.npc.get()

        member = self.users["member"]
        self.client.force_login(member)
        self.client.post(
            reverse("characters:clone", kwargs={"slug": self.original.slug})
        )
        duplicate = member.character_set.get()

        for copy, creator, plot in (
            (npc, self.gm, self.plot),
            (duplicate, member, None),
        ):
            with self.subTest(copy=creator.username):
                self.assertEqual(
                    (copy.created_by, copy.plot, copy.wiki_page, copy.is_original),
                    (creator, plot, self.page, False),
                )
                self.assertEqual(copy.characternote_set.get().subject, "Bekannt")
        # A copy's own private notes come along.
        npc.characternote_set.create(subject="Plan", text="", is_private=True)
        self.assertEqual(npc.clone(plot=self.plot).characternote_set.count(), 2)


class StaleCounterTests(TestCase):
    """A counter click starts from a character loaded before another write
    (another tab, the table, MCP, a brew): it changes only its own fields, from
    their current values, and its clamps hold against those
    (``Character.change_counters``)."""

    def setUp(self):
        patcher = patch.object(Character, "get_attribute_value", return_value=0)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.owner = User.objects.create_user("stale-owner")
        self.character = make_character(self.owner, health=6, arcana=4)

    def stale(self):
        return Character.objects.get(pk=self.character.pk)

    def elsewhere(self, **values):
        """Another write, after the stale copy was loaded."""
        Character.objects.filter(pk=self.character.pk).update(**values)

    def stored(self, *fields):
        return tuple(
            Character.objects.filter(pk=self.character.pk).values_list(*fields).get()
        )

    def test_each_counter_keeps_the_other_writes_and_its_clamps(self):
        max_health = self.stale().max_health
        cases = [
            # (name, values written elsewhere, click, fields, expected)
            (
                "health",
                {"health": 3, "bonus_dice_used": 2},
                lambda c: c.modify_health("heal"),
                ("health", "bonus_dice_used"),
                (4, 2),
            ),
            (
                "health at its maximum",
                {"health": max_health, "grace": 2},
                lambda c: c.modify_health("heal"),
                ("health", "grace"),
                (max_health, 2),
            ),
            (
                "boost",
                {"boost": 1, "health": 2},
                lambda c: c.modify_health("wound"),
                ("boost", "health"),
                (0, 2),
            ),
            (
                "dice",
                {"bonus_dice_used": 3, "health": 2},
                lambda c: c.modify_dice("remove_bonus"),
                ("bonus_dice_used", "health"),
                (4, 2),
            ),
            (
                "arcana",
                {"arcana": 1, "attitude": 70},
                lambda c: c.modify_arcana("use"),
                ("arcana", "attitude"),
                (0, 70),
            ),
            (
                "arcana at 0",
                {"arcana": 0, "attitude": 60},
                lambda c: c.modify_arcana("use"),
                ("arcana", "attitude"),
                (0, 60),
            ),
            (
                "grace",
                {"grace": 5, "health": 1},
                lambda c: c.modify_grace("restore"),
                ("grace", "health"),
                (6, 1),
            ),
            (
                "attitude up to 100",
                {"attitude": 98, "grace": 3},
                lambda c: c.modify_attitude("restore"),
                ("attitude", "grace"),
                (100, 3),
            ),
            (
                "quirks healed follow the gained",
                {"quirks_gained": 2, "quirks_healed": 2, "arcana": 1},
                lambda c: c.modify_stress("quirks_gained", "remove"),
                ("quirks_gained", "quirks_healed", "arcana"),
                (1, 1, 1),
            ),
            (
                "stress at its maximum",
                {"stress": 10, "health": 2},
                lambda c: c.modify_stress("stress", "gain"),
                ("stress", "health"),
                (10, 2),
            ),
            (
                "civic score up to 100",
                {"civic_score_gained": 90, "health": 2},
                lambda c: c.modify_civic_score(20),
                ("civic_score_gained", "health"),
                (100, 2),
            ),
            (
                "reputation",
                {"reputation": 10, "health": 1},
                lambda c: c.award_reputation(2, "Found it"),
                ("reputation", "health"),
                (12, 1),
            ),
        ]
        for name, values, click, fields, expected in cases:
            with self.subTest(name):
                self.elsewhere(
                    health=6,
                    boost=0,
                    arcana=4,
                    grace=0,
                    attitude=50,
                    bonus_dice_used=0,
                    stress=0,
                    quirks_gained=0,
                    quirks_healed=0,
                    civic_score_gained=0,
                    reputation=0,
                )
                stale = self.stale()
                self.elsewhere(**values)

                click(stale)

                self.assertEqual(self.stored(*fields), expected)
                # The instance holds what was saved.
                self.assertEqual(
                    tuple(getattr(stale, f) for f in fields[:1]), expected[:1]
                )

    def test_a_spell_spends_the_arcana_the_character_has_now(self):
        stale = self.stale()
        self.elsewhere(arcana=1)

        self.assertFalse(stale.spend_arcana(2))
        self.assertEqual(self.stored("arcana"), (1,))
        self.assertTrue(stale.spend_arcana(1))
        self.assertEqual(self.stored("arcana"), (0,))

    def test_a_rest_writes_only_what_it_restores(self):
        from apps.characters.views.counters import XhrCharacterRestView

        stale = self.stale()
        self.elsewhere(
            health=2, bonus_dice_used=3, civic_score_gained=40, description="Scarred"
        )
        request = RequestFactory().post("/")
        request.user = self.owner
        with patch("apps.characters.views.counters.roll_and_send", return_value=[1, 1]):
            XhrCharacterRestView().edit(request, stale)

        # No success: the health stays as the other write left it.
        self.assertEqual(
            self.stored(
                "health", "bonus_dice_used", "civic_score_gained", "description"
            ),
            (2, 0, 40, "Scarred"),
        )

    def test_an_mcp_write_saves_only_its_fields(self):
        from apps.knowledge.docs import Context
        from apps.knowledge.kinds.data import CharacterDoc

        stale = self.stale()
        self.elsewhere(health=2, bonus_dice_used=3)
        doc = CharacterDoc(Context(self.owner, "en"), slug=stale.slug)
        with patch("apps.knowledge.kinds.data.readable_character", return_value=stale):
            doc.write({"name": "Renamed"})

        self.assertEqual(
            self.stored("name", "health", "bonus_dice_used"), ("Renamed", 2, 3)
        )


class CharacterShowsItsWikiPageTests(TestCase):
    """A character without a text or image shows those of its wiki page
    (``apps.worlds.shown``) in every place, to whoever may read the page."""

    OPENINGS = {"de": "Der Wikieinstieg", "en": "The wiki opening"}

    @classmethod
    def setUpTestData(cls):
        from apps.campaigns.models import Campaign
        from apps.plots.models import Plot, PlotElement
        from phasesix.test_utils import illustrated_wiki_page

        cls.gm, cls.player, cls.stranger = (
            User.objects.create_user(f"page-{name}")
            for name in ("gm", "player", "stranger")
        )
        cls.world = World.objects.create(
            name_de="Core", slug="page-core", is_core=True, brand_name_de="Core"
        )
        cls.page = illustrated_wiki_page(cls.world, "thyria")
        epoch = Extension.objects.create(name_de="E", identifier="page-e", type="e")
        extensions = {
            "world_extension": Extension.objects.create(
                name_de="W", identifier="page-w", type="w"
            ),
            "epoch_extension": epoch,
        }
        cls.campaign = Campaign.objects.create(
            name="Runde",
            created_by=cls.gm,
            currency_map=CurrencyMap.objects.create(name="Taler"),
            **extensions,
        )
        cls.plot = Plot.objects.create(
            name="Plot",
            player_abstract="",
            gm_description="",
            created_by=cls.gm,
            campaign=cls.campaign,
            **extensions,
        )
        cls.pc = make_character(
            cls.player, name="Thyria", wiki_page=cls.page, campaign=cls.campaign
        )
        cls.npc = make_character(
            cls.gm, name="Kopie", wiki_page=cls.page, plot=cls.plot
        )
        cls.element = PlotElement.objects.create(plot=cls.plot, name="Szene")
        for character in (cls.pc, cls.npc):
            character.extensions.add(epoch)
        for identifier in ("deftness", "quickness"):
            cls.pc.characterattribute_set.create(
                attribute=Attribute.objects.create(
                    name_de=identifier, identifier=identifier, kind="phy"
                )
            )

    def set_world(self, **values):
        World.objects.filter(pk=self.world.pk).update(
            **{"is_core": False, "visibility": "private", "created_by": None, **values}
        )

    def fresh(self, character):
        return Character.objects.get(pk=character.pk)

    def places(self):
        """``{name: (render(character, user), shows the text, its picture)}``."""
        from django.template.loader import get_template
        from sorl.thumbnail import get_thumbnail

        from apps.characters.forms import CharacterImageForm
        from apps.portal.templatetags.portal_extras import image_url
        from apps.worlds.wiki_links import WikiLinks

        def template(name, variable="object", **extra):
            def render(character, user):
                context = {
                    "user": user,
                    variable: character,
                    "wiki_links": WikiLinks(),
                    "campaign": self.campaign,
                    "plot": self.plot,
                    **{
                        key: value(character) if callable(value) else value
                        for key, value in extra.items()
                    },
                }
                return get_template(name).template.render(Context(context))

            return render

        def page(name, **kwargs):
            def render(character, user):
                self.client.logout()
                if user.is_authenticated:
                    self.client.force_login(user)
                url = reverse(
                    name,
                    kwargs={
                        key: getattr(character, key) if value is None else value
                        for key, value in kwargs.items()
                    },
                )
                response = self.client.get(
                    url, headers={"accept-language": translation.get_language()}
                )
                self.assertEqual(response.status_code, 200)
                return response.content.decode()

            return render

        picture = self.page
        crop = picture.get_image_crop()
        large = get_thumbnail(picture.image, "1600x1600", upscale=False, quality=90)
        return {
            "sheet": (
                page("characters:detail", slug=None),
                True,
                image_url(picture, "600x600"),
            ),
            "sheet, description": (
                page(
                    "characters:xhr_detail_fragment",
                    pk=None,
                    fragment_template="description",
                ),
                True,
                image_url(picture, "160x160"),
            ),
            "panel header": (
                template("characters/includes/character_panel_header.html"),
                False,
                large.url,
            ),
            "edit sidebar": (
                template(
                    "characters/sidebar/character.html",
                    character_form=lambda c: CharacterImageForm(instance=c),
                ),
                False,
                get_thumbnail(picture.image, "600x600", crop=crop).url,
            ),
            "tile": (
                template("characters/_character_list_widget.html", "character"),
                False,
                image_url(picture, "120x120"),
            ),
            "printed story": (
                template("characters/pdf/cards/story/story.html"),
                True,
                None,
            ),
            "campaign sidebar": (
                template("campaigns/sidebar/character.html"),
                True,
                image_url(picture, "600x600"),
            ),
            "large portrait": (
                template("campaigns/sidebar/character_portrait.html"),
                False,
                large.url,
            ),
            "join dialog": (
                template(
                    "campaigns/sidebar/join.html",
                    free_pregens=lambda c: [c],
                    object=self.campaign,
                ),
                True,
                get_thumbnail(picture.image, "96x96", crop=crop).url,
            ),
            "chronicle": (
                template("plots/_chronicle_cast_member.html", "character"),
                True,
                picture.image.url,
            ),
            "NPC dialog": (
                template(
                    "plots/xhr_plot_npc_modal.html",
                    plot_element=self.element,
                    form=lambda c: CharacterImageForm(instance=c),
                ),
                False,
                picture.image.url,
            ),
            "start page": (
                template(
                    "portal/index/_square_visual.html", "image_object", size="600x600"
                ),
                False,
                # Without a focal point it keeps the upper part.
                get_thumbnail(picture.image, "600x600", crop="50% 20%").url,
            ),
            "wrap-up, cast": (
                template(
                    "portal/wrapup/_cast.html",
                    wrapup=lambda c: {
                        "cast": {"top": [{"character": c, "rolls": 1, "play_days": 1}]},
                        "hero": {"characters_played": 1},
                    },
                ),
                False,
                image_url(picture, "400x400"),
            ),
            "wrap-up, roll": (
                template(
                    "portal/wrapup/_record_card.html",
                    roll=lambda c: {"character": c, "character_id": c.pk},
                    deleted_character_ids=set(),
                    sheet_character_ids=set(),
                    roll_detail_ids=set(),
                ),
                False,
                image_url(picture, "160x160"),
            ),
        }

    def test_every_place_shows_the_page_to_its_readers(self):
        anonymous = AnonymousUser()
        for state, world, user, shown in (
            ("core", {"is_core": True}, anonymous, True),
            ("private, a stranger", {}, self.stranger, False),
            ("private, its author", {"created_by": self.stranger}, self.stranger, True),
        ):
            self.set_world(**world)
            for name, (render, has_text, picture) in self.places().items():
                for language, opening in self.OPENINGS.items():
                    with (
                        self.subTest(place=name, state=state, language=language),
                        translation.override(language),
                    ):
                        html = render(self.fresh(self.pc), user)
                        if has_text:
                            self.assertEqual(opening in html, shown)
                        if picture:
                            self.assertEqual(picture in html, shown)

    def test_an_own_text_and_image_win_and_without_a_page_nothing_changes(self):
        """An own text counts for both languages. A figure in disguise shows
        nothing of the page behind it."""
        from phasesix.test_utils import illustrated_wiki_page

        image = illustrated_wiki_page(self.world, "maske").image.name
        disguised = make_character(
            self.gm,
            name="Fremder",
            wiki_page=self.page,
            description="Ein **Fremder**.",
            image=image,
        )
        plain = make_character(
            self.gm, name="Ohne", description="Ein **Fremder**.", image=image
        )
        empty = make_character(self.gm, name="Leer")
        for character in (disguised, plain, empty):
            character.extensions.add(self.campaign.epoch_extension)
        for name, (render, has_text, picture) in self.places().items():
            for language, opening in self.OPENINGS.items():
                with self.subTest(place=name), translation.override(language):
                    for character in (disguised, plain, empty):
                        html = render(self.fresh(character), AnonymousUser())
                        self.assertNotIn(opening, html)
                        if picture:
                            self.assertNotIn(picture, html)
                        if has_text and character is not empty:
                            self.assertRegex(html, "Ein (<strong>)?Fremder")

    def test_the_game_master_shows_the_players_only_what_they_may_see(self):
        from django.template.loader import get_template

        for state, world, shown in (
            ("core", {"is_core": True}, True),
            # The game master's own private world is not the campaign's.
            ("private", {"created_by": self.gm}, False),
        ):
            self.set_world(**world)
            for name in ("character_portrait", "_character_gm_actions"):
                with self.subTest(state=state, template=name):
                    html = get_template(f"campaigns/sidebar/{name}.html").template
                    html = html.render(
                        Context(
                            {
                                "user": self.gm,
                                "object": self.fresh(self.npc),
                                "campaign": self.campaign,
                                "may_edit": True,
                            }
                        )
                    )
                    self.assertEqual('data-show-command="show_npc"' in html, shown)

            self.client.force_login(self.gm)
            self.pc.contact_set.all().delete()
            with self.subTest(state=state, place="player contacts"):
                url = reverse(
                    "campaigns:xhr_add_npc_to_player_contacts",
                    kwargs={
                        "campaign_pk": self.campaign.pk,
                        "character_pk": self.npc.pk,
                    },
                )
                self.client.post(url, headers={"accept-language": "de"})
                self.assertEqual(
                    self.pc.contact_set.get().description,
                    "Der Wikieinstieg über [[thyria|das Tier]]." if shown else "",
                )

    def test_the_sheet_pdf_and_the_prompt_ask_for_their_reader(self):
        from apps.characters.openai import CharacterRandomFillService
        from apps.characters.sheet_pdf import character_sheet_values

        def values(user):
            pc = self.fresh(self.pc)
            for language in self.OPENINGS:
                sheet = character_sheet_values(pc, language, user)["description"]
                with translation.override(language):
                    prompt = CharacterRandomFillService(
                        pc, user
                    )._openai_random_fill_prompt()
                yield from (self.OPENINGS[language] in t for t in (sheet, prompt))

        self.set_world(created_by=self.stranger)
        self.assertEqual(list(values(self.stranger)), [True] * 4)
        self.assertEqual(list(values(self.player)), [False] * 4)

    def test_output_for_nobody_in_particular_takes_only_public_pages(self):
        """The Discord avatar and the start page's lead image."""
        from apps.characters.openai import CharacterLeadImageService

        for world, shown in (
            ({"is_core": True}, True),
            ({"visibility": "public"}, True),
            ({"created_by": self.player}, False),
        ):
            with self.subTest(world):
                self.set_world(**world)
                pc = self.fresh(self.pc)
                self.assertEqual(pc.get_image_url() == self.page.get_image_url(), shown)
                lead = CharacterLeadImageService(pc, self.world)
                self.assertEqual(lead.pictured == self.page, shown)

    def test_the_forms_say_what_shows_while_they_are_empty(self):
        self.client.force_login(self.player)
        url = reverse("characters:xhr_edit_description", kwargs={"pk": self.pc.pk})
        for world, hinted in (({"is_core": True}, True), ({}, False)):
            self.set_world(**world)
            field = self.client.get(url).context["form"].fields["description"]
            self.assertEqual("Thyria" in str(field.help_text), hinted)
        # The form holds the character's own text, so a save doesn't copy the page's.
        self.client.post(url, {"description": "", "size": "170"})
        self.assertFalse(self.fresh(self.pc).description)

    def test_only_a_visitors_character_is_announced_as_deleted_tomorrow(self):
        original = make_character(None, name="Original", wiki_page=self.page)
        visitors = make_character(None, name="Gast")
        for character, announced in ((original, False), (visitors, True)):
            character.extensions.add(self.campaign.epoch_extension)
            response = self.client.get(
                character.get_absolute_url(), headers={"accept-language": "en"}
            )
            self.assertEqual("deleted by tomorrow" in response.text, announced)
