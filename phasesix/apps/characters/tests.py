import ast
import inspect
import os
import re
import textwrap
from base64 import b64encode
from decimal import Decimal
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import Mock, PropertyMock, patch
from urllib.parse import urlencode
from uuid import uuid4

from django.contrib.auth.models import User
from django.core.files.base import ContentFile
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.template import Context
from django.test import RequestFactory, SimpleTestCase, TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils.text import slugify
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
from apps.characters.forms import AddCharacterToStartPageForm
from apps.characters.models import (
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
from apps.worlds.models import World, WorldLeadImage
from phasesix.migration_testing import MigratedBackTestCase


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

    def test_shared_creation_link_keeps_direct_wizard_for_other_worlds(self):
        request = self.factory.get("/")
        request.world = self.world(identifier="nexus")

        url = create_character_url(Context({"request": request}))

        self.assertEqual(
            url,
            reverse(
                "characters:create_character_data",
                kwargs={"world_pk": 10, "epoch_pk": 20},
            ),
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

    def test_brew_consumes_ingredients_and_tracks_prepared_amount(self):
        CharacterItem.objects.create(
            character=self.character,
            item=self.herb,
            quantity=4,
        )

        response = self.client.post(
            reverse(
                "characters:recipe_action",
                kwargs={"pk": self.character_recipe.id, "mode": "brew"},
            )
        )

        self.assertEqual(response.status_code, 200)
        self.character_recipe.refresh_from_db()
        self.assertEqual(self.character_recipe.prepared_amount, 2)
        self.assertEqual(
            self.character.characteritem_set.get(item=self.herb).quantity,
            1,
        )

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


class CharacterStartPageImageTests(TestCase):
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

    def test_only_superusers_can_open_start_page_action(self):
        self.client.force_login(self.user)

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 403)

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

    def test_only_superusers_can_open_the_removal_action(self):
        self.client.force_login(self.user)

        response = self.client.get(self.remove_url)

        self.assertEqual(response.status_code, 403)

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

    @override_settings(OPENAI_API_KEY="test-key")
    def test_service_saves_transparent_openai_image_as_world_lead_image(self):
        png = b"\x89PNG\r\n\x1a\ntransparent-image"
        response = SimpleNamespace(
            data=[SimpleNamespace(b64_json=b64encode(png).decode())]
        )

        with patch("phasesix.ai.OpenAI") as openai:
            openai.return_value.images.edit.return_value = response
            lead_image = CharacterLeadImageService(self.character, self.world).create()

        self.assertEqual(lead_image.world, self.world)
        self.assertEqual(lead_image.character, self.character)
        self.assertEqual(lead_image.image.read(), png)
        self.assertEqual(
            openai.return_value.images.edit.call_args.kwargs["background"],
            "transparent",
        )
        image_upload = openai.return_value.images.edit.call_args.kwargs["image"]
        self.assertEqual(image_upload[0], os.path.basename(self.character.image.name))
        with self.character.image.open("rb") as image:
            self.assertEqual(image_upload[1], image.read())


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
        response = self.post("modify_health", self.owner, pk=pk, mode="heal")
        self.assertJSONEqual(response.content, {"status": "ok"})
        self.assertCharacter(health=4)

        self.post("modify_health", pk=pk, mode="boost")
        self.assertCharacter(health=4, boost=1)

        self.post("modify_health", pk=pk, mode="wound")
        self.assertCharacter(health=4, boost=0)

        self.post("modify_health", pk=pk, mode="wound")
        self.assertCharacter(health=3, boost=0)

    def test_health_heal_is_capped_at_max_health(self):
        self.character.health = 6
        self.character.save()

        self.post("modify_health", self.owner, pk=self.character.pk, mode="heal")

        self.assertCharacter(health=6)

    def test_health_wound_stops_at_zero(self):
        self.character.health = 0
        self.character.save()

        self.post("modify_health", self.owner, pk=self.character.pk, mode="wound")

        self.assertCharacter(health=0)

    def test_health_for_stranger_answers_ok_without_changes(self):
        response = self.post(
            "modify_health", self.stranger, pk=self.character.pk, mode="heal"
        )

        self.assertJSONEqual(response.content, {"status": "ok"})
        self.assertCharacter(health=3)

    def test_health_for_anonymous_answers_ok_without_changes(self):
        response = self.post("modify_health", pk=self.character.pk, mode="wound")

        self.assertJSONEqual(response.content, {"status": "ok"})
        self.assertCharacter(health=3)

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
        for mode in ("remove_bonus", "remove_destiny", "remove_reroll"):
            self.post("modify_dice", self.owner, pk=pk, mode=mode)
        self.assertCharacter(bonus_dice_used=1, destiny_dice_used=1, rerolls_used=1)

        for mode in ("add_bonus", "add_destiny", "add_reroll"):
            self.post("modify_dice", pk=pk, mode=mode)
        self.assertCharacter(bonus_dice_used=0, destiny_dice_used=0, rerolls_used=0)

    def test_dice_for_stranger_answers_ok_without_changes(self):
        response = self.post(
            "modify_dice", self.stranger, pk=self.character.pk, mode="remove_bonus"
        )

        self.assertJSONEqual(response.content, {"status": "ok"})
        self.assertCharacter(bonus_dice_used=0)

    def test_stress_and_base_stress(self):
        pk = self.character.pk
        self.post("modify_stress", self.owner, pk=pk, kind="stress", mode="gain")
        self.assertCharacter(stress=1)

        self.post("modify_stress", pk=pk, kind="base_stress", mode="gain")
        self.post("modify_stress", pk=pk, kind="base_stress", mode="gain")
        self.assertCharacter(base_stress=2, stress=2)

        self.post("modify_stress", pk=pk, kind="stress", mode="remove")
        self.assertCharacter(stress=2)

    def test_grace_and_attitude(self):
        pk = self.character.pk
        self.post("modify_grace", self.owner, pk=pk, mode="restore")
        self.post("modify_attitude", pk=pk, mode="use")
        self.assertCharacter(grace=1, attitude=45)

        self.post("modify_grace", self.stranger, pk=pk, mode="restore")
        self.assertCharacter(grace=1)

    def test_unknown_dice_mode_changes_nothing(self):
        self.post("modify_dice", self.owner, pk=self.character.pk, mode="add_nothing")

        self.assertCharacter(bonus_dice_used=0, destiny_dice_used=0, rerolls_used=0)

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

    def test_quirks_healed_never_exceed_quirks_gained(self):
        pk = self.character.pk
        self.post("modify_stress", self.owner, pk=pk, kind="quirks_healed", mode="gain")
        self.assertCharacter(quirks_healed=0)

        self.post("modify_stress", pk=pk, kind="quirks_gained", mode="gain")
        self.post("modify_stress", pk=pk, kind="quirks_healed", mode="gain")
        self.assertCharacter(quirks_gained=1, quirks_healed=1)

        self.post("modify_stress", pk=pk, kind="quirks_gained", mode="remove")
        self.assertCharacter(quirks_gained=0, quirks_healed=0)

    def test_unknown_stress_kind_is_ignored(self):
        response = self.post(
            "modify_stress", self.owner, pk=self.character.pk, kind="nope", mode="gain"
        )

        self.assertJSONEqual(response.content, {"status": "ok"})

    def test_unknown_character_object_type_is_not_found(self):
        self.client.force_login(self.owner)

        response = self.client.get(
            reverse(
                "characters:xhr_character_objects",
                kwargs={"pk": self.character.pk, "object_type": "nonsense"},
            )
        )

        self.assertEqual(response.status_code, 404)

    def test_missing_character_is_not_found(self):
        response = self.post("modify_health", self.owner, pk=999999, mode="heal")

        self.assertEqual(response.status_code, 404)

    @patch("apps.characters.views.counters.roll_and_send", return_value=[])
    def test_rest_for_stranger_is_forbidden(self, roll_and_send):
        response = self.post("xhr_rest", self.stranger, pk=self.character.pk)

        self.assertEqual(response.status_code, 403)
        roll_and_send.assert_not_called()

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

        response = self.post("xhr_rest", self.owner, pk=self.character.pk)

        self.assertRedirects(
            response, self.character.get_absolute_url(), fetch_redirect_response=False
        )
        self.assertCharacter(bonus_dice_used=0, boost=0)

    @patch.object(
        Character, "rest_wound_dice", new_callable=PropertyMock, return_value=0
    )
    @patch("apps.characters.views.counters.roll_and_send", return_value=[])
    def test_rest_without_horror_resets_used_dice(self, roll_and_send, rest_wound_dice):
        self.character.bonus_dice_used = 2
        self.character.save()

        self.post("xhr_rest", self.owner, pk=self.character.pk)

        self.assertCharacter(bonus_dice_used=0)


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
        self.assertTrue(
            CharacterItem.objects.filter(pk=self.character_item.pk).exists()
        )

    def test_item_of_another_character_cannot_be_removed(self):
        stranger_character = make_character(self.stranger, name="Other")
        self.client.force_login(self.stranger)

        response = self.modify_item("remove", character=stranger_character)

        self.assertEqual(response.status_code, 404)
        self.assertTrue(
            CharacterItem.objects.filter(pk=self.character_item.pk).exists()
        )

    def test_riot_gear_condition_and_equipped_toggle(self):
        self.client.force_login(self.owner)
        url_kwargs = {"pk": self.character.pk, "riot_gear_pk": self.riot_gear.pk}

        self.client.post(
            reverse(
                "characters:xhr_riot_gear_condition",
                kwargs={**url_kwargs, "mode": "damage"},
            )
        )
        was_equipped = self.riot_gear.is_equipped
        self.client.post(
            reverse("characters:xhr_toggle_riot_gear_equipped", kwargs=url_kwargs)
        )

        self.riot_gear.refresh_from_db()
        self.assertEqual(self.riot_gear.condition, 90)
        self.assertEqual(self.riot_gear.is_equipped, not was_equipped)

    def test_riot_gear_condition_for_stranger_answers_forbidden(self):
        self.client.force_login(self.stranger)

        response = self.client.post(
            reverse(
                "characters:xhr_riot_gear_condition",
                kwargs={
                    "pk": self.character.pk,
                    "riot_gear_pk": self.riot_gear.pk,
                    "mode": "damage",
                },
            )
        )

        self.assertJSONEqual(response.content, {"status": "forbidden"})
        self.riot_gear.refresh_from_db()
        self.assertEqual(self.riot_gear.condition, 100)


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
            {"description": "changed"},
        )

        self.character.refresh_from_db()
        self.assertEqual(self.character.description, "changed")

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

    def test_pays_from_common_unit(self):
        self.set_purse(copper=5)

        self.assertTrue(self.character.subtract_currency(3))

        self.assertEqual(self.purse(), {"Copper": 2, "Gold": 0})

    def test_breaks_larger_unit_when_common_is_short(self):
        self.set_purse(copper=0, gold=1)

        self.assertTrue(self.character.subtract_currency(3))

        self.assertEqual(self.purse(), {"Copper": 7, "Gold": 0})

    def test_breaks_only_as_many_larger_units_as_needed(self):
        self.set_purse(copper=1, gold=3)

        self.assertTrue(self.character.subtract_currency(15))

        self.assertEqual(self.purse(), {"Copper": 6, "Gold": 1})
        self.assertEqual(self.purse_value(), 16)

    def test_insufficient_funds_fail_without_changes(self):
        self.set_purse(copper=2, gold=0)

        self.assertFalse(self.character.subtract_currency(3))

        self.assertEqual(self.purse(), {"Copper": 2, "Gold": 0})

    def test_paying_never_increases_total_value(self):
        self.set_purse(copper=5, gold=1)

        self.assertTrue(self.character.subtract_currency(3))

        self.assertEqual(self.purse_value(), 12)


class CharacterCloneCoverageTests(SimpleTestCase):
    """Fail when a new Character field is neither cloned nor explicitly skipped."""

    NOT_CLONED = {
        "id",
        "created_at",
        "modified_at",
        "slug",
        "extensions",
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
        from apps.rules.models import Attribute, Skill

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
        self.pronoun = Pronoun.objects.create(nominative_de="they", dative_de="them")
        self.skill_count = Skill.objects.count()
        self.attribute_count = Attribute.objects.count()
        self.url = reverse(
            "characters:create_character_data",
            kwargs={"world_pk": self.world.pk, "epoch_pk": self.epoch.pk},
        )

    def test_lineage_in_several_extensions_is_offered_once(self):
        response = self.client.get(self.url)

        lineages = list(response.context["form"].fields["lineage"].queryset)
        self.assertEqual(lineages.count(self.lineage), 1)

    def test_creates_character_with_skills_attributes_and_seed_money(self):
        self.client.force_login(self.user)

        response = self.client.post(
            self.url,
            {
                "name": "New hero",
                "pronoun": self.pronoun.pk,
                "lineage": self.lineage.pk,
                "currency_map": self.currency_map.pk,
                "seed_money": 150,
                "epoch": self.epoch.pk,
                "world": self.world.pk,
                "attitude": 50,
            },
        )

        character = Character.objects.get(name="New hero")
        self.assertRedirects(
            response,
            reverse(
                "characters:create_character_constructed", kwargs={"pk": character.pk}
            ),
            fetch_redirect_response=False,
        )
        self.assertEqual(character.created_by, self.user)
        self.assertEqual(set(character.extensions.all()), {self.epoch, self.world})
        self.assertEqual(character.characterskill_set.count(), self.skill_count)
        self.assertEqual(character.characterattribute_set.count(), self.attribute_count)
        self.assertEqual(character.charactercurrency_set.get().quantity, 150)

    def test_data_page_uses_floating_fields_and_sums_up_the_choices(self):
        response = self.client.get(self.url)

        # All but the hidden entity and attitude.
        self.assertContains(response, 'form-floating"', count=8)
        summary = response.context["creation_summary"]
        self.assertEqual((summary["world"], summary["epoch"]), (self.world, self.epoch))
        self.assertContains(response, "creation-form-summary")

    def test_invalid_data_shows_the_errors_in_floating_fields(self):
        self.client.force_login(self.user)

        response = self.client.post(
            self.url,
            {
                "pronoun": self.pronoun.pk,
                "lineage": self.lineage.pk,
                "currency_map": self.currency_map.pk,
                "seed_money": 150,
                "epoch": self.epoch.pk,
                "world": self.world.pk,
                "attitude": 50,
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertFalse(Character.objects.filter(created_by=self.user).exists())
        self.assertRegex(
            response.content.decode(),
            r'form-floating">\s*<input[^>]*name="name"[^>]*is-invalid',
        )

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
        self.assertEqual(response.status_code, 302)
        self.assertEqual(character.campaign, campaign)
        self.assertEqual(character.charactercurrency_set.get().quantity, 300)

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
        element = self.campaign_plot_element(self.user)
        self.client.force_login(self.user)

        self.post_plot_npc(element)

        npc = Character.objects.get(name="Plot npc")
        self.assertEqual(npc.plot, element.plot)
        self.assertEqual(npc.npc_campaign, element.plot.campaign)
        self.assertIn(npc, element.npc.all())

    def npc_only_lineage(self):
        lineage = Lineage.objects.create(name_de="Echsen", npc_only=True)
        lineage.extensions.add(self.world)
        return lineage

    def test_players_cannot_choose_an_npc_only_lineage(self):
        lizard = self.npc_only_lineage()
        self.client.force_login(self.user)

        response = self.client.get(self.url)
        self.assertNotIn(lizard, response.context["form"].fields["lineage"].queryset)
        response = self.client.post(
            self.url,
            {
                "name": "Lizard hero",
                "pronoun": self.pronoun.pk,
                "lineage": lizard.pk,
                "currency_map": self.currency_map.pk,
                "seed_money": 0,
                "epoch": self.epoch.pk,
                "world": self.world.pk,
                "attitude": 50,
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertFalse(Character.objects.filter(name="Lizard hero").exists())

    def test_npc_of_a_plot_element_may_have_an_npc_only_lineage(self):
        lizard = self.npc_only_lineage()
        element = self.campaign_plot_element(self.user)
        self.client.force_login(self.user)

        self.post_plot_npc(element, lineage=lizard)

        self.assertEqual(Character.objects.get(name="Plot npc").lineage, lizard)

    def test_npc_for_a_foreign_campaign_plot_is_not_created(self):
        element = self.campaign_plot_element(User.objects.create_user("other-gm"))
        self.client.force_login(self.user)

        response = self.post_plot_npc(element)

        self.assertEqual(response.status_code, 403)
        self.assertFalse(Character.objects.filter(name="Plot npc").exists())


class BackfillPlotNpcCampaignTests(MigratedBackTestCase):
    """characters/0040, run on the schema that still has npc_campaign."""

    migrate_to = [
        ("characters", "0040_backfill_plot_npc_campaign"),
        ("plots", "0027_campaign_npcs_and_foes_into_plots"),
        ("campaigns", "0035_remove_scene_and_handout"),
    ]

    def test_plot_npcs_of_a_campaign_plot_get_the_campaign(self):
        import importlib

        from apps.campaigns.models import Campaign
        from apps.plots.models import Plot

        migration = importlib.import_module(
            "apps.characters.migrations.0040_backfill_plot_npc_campaign"
        )
        user = User.objects.create_user("backfill-gm")
        epoch = Extension.objects.create(
            name_de="Epoch", identifier="epoch-b", type="e"
        )
        world = Extension.objects.create(
            name_de="World", identifier="world-b", type="w"
        )
        currency_map = CurrencyMap.objects.create(name="Coins")
        campaign, other_campaign = (
            Campaign.objects.create(
                name=name,
                created_by=user,
                world_extension=world,
                epoch_extension=epoch,
                currency_map=currency_map,
            )
            for name in ("Campaign", "Other campaign")
        )
        plot_fields = {
            "player_abstract": "",
            "gm_description": "",
            "epoch_extension": epoch,
            "world_extension": world,
            "created_by": user,
        }
        plot = Plot.objects.create(name="Plot", campaign=campaign, **plot_fields)
        template = Plot.objects.create(name="Template", **plot_fields)
        character_fields = {
            "pronoun": Pronoun.objects.create(nominative_de="they", dative_de="them"),
            "lineage": Lineage.objects.create(name_de="Human"),
            "currency_map": currency_map,
            "created_by": user,
        }
        plot_npc = Character.objects.create(name="Npc", plot=plot, **character_fields)
        template_npc = Character.objects.create(
            name="Template npc", plot=template, **character_fields
        )
        player = Character.objects.create(
            name="Player", plot=plot, campaign=campaign, **character_fields
        )
        elsewhere = Character.objects.create(
            name="Elsewhere", plot=plot, **character_fields
        )
        OldCharacter = self.old_apps.get_model("characters", "Character")
        OldCharacter.objects.filter(pk=elsewhere.pk).update(
            npc_campaign_id=other_campaign.pk
        )

        migration.backfill_plot_npc_campaign(self.old_apps, None)

        npc_campaigns = dict(OldCharacter.objects.values_list("pk", "npc_campaign"))
        self.assertEqual(npc_campaigns[plot_npc.pk], campaign.pk)
        self.assertIsNone(npc_campaigns[template_npc.pk])
        self.assertIsNone(npc_campaigns[player.pk])
        self.assertEqual(npc_campaigns[elsewhere.pk], other_campaign.pk)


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

    def test_modal_shows_money_and_marks_items_that_are_too_expensive(self):
        self.character.charactercurrency_set.create(
            currency_map_unit=CurrencyMapUnit.objects.get(name_de="Copper"),
            quantity=7,
        )
        expensive = Item.objects.create(
            name_de="Golden tool", type=self.tool.type, weight=1, price=50
        )
        expensive.extensions.add(*self.tool.extensions.all())
        self.client.force_login(self.owner)

        response = self.client.get(
            reverse(
                "characters:xhr_character_objects",
                kwargs={"pk": self.character.pk, "object_type": "item"},
            )
        )

        self.assertContains(response, 'data-budget-available="7"')
        self.assertContains(response, 'data-budget-spend-action="buy"')
        self.assertContains(response, 'data-budget-cost="50"')
        self.assertContains(response, "searchable-object-card is-unaffordable", count=1)
        # Items can still be added for free, so their cards are not faded out.
        self.assertNotContains(response, "blocks-when-unaffordable")

    def test_currency_cost_is_charged_in_whole_common_units(self):
        request = RequestFactory().get("/")
        item_object = self.item_object(request, self.character)

        self.assertEqual(item_object.get_cost(Mock(price=Decimal("2.5"))), 3)
        self.assertEqual(item_object.get_cost(Mock(price=0)), 0)

    def test_templates_are_budgeted_with_available_reputation(self):
        from apps.characters.character_objects import TemplateObject

        request = RequestFactory().get("/")
        with patch.object(
            Character, "reputation_available", new_callable=PropertyMock, return_value=4
        ):
            template_object = TemplateObject(request, self.character)
            budget = template_object.budget

        self.assertEqual((budget.available, budget.spend_action), (4, "add"))
        self.assertTrue(budget.blocks_card)
        self.assertEqual(template_object.get_cost(Mock(cost=6)), 6)

    def test_spells_cannot_exceed_the_spell_points(self):
        from apps.characters.character_objects import SpellObject

        request = RequestFactory().get("/")
        spell_object = SpellObject(request, self.character)
        with (
            patch.object(
                Character,
                "spell_points_available",
                new_callable=PropertyMock,
                return_value=1,
            ),
            patch.object(
                SpellObject, "get_object", return_value=Mock(spell_point_cost=2)
            ),
            self.assertRaises(ValueError),
        ):
            spell_object.add(1)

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

    def test_campaign_modal_has_no_budget(self):
        request = RequestFactory().get("/")

        self.assertIsNone(self.item_object(request, None).budget)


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

    def test_sheet_modal_hides_npc_only_templates_from_player_characters(self):
        response = self.client.get(self.objects_url(self.pc))

        self.assertContains(response, "Brawler")
        self.assertNotContains(response, "Scales")

    def test_sheet_modal_offers_npc_only_templates_to_plot_npcs(self):
        response = self.client.get(self.objects_url(self.npc))

        self.assertContains(response, "Scales")
        self.assertContains(response, "fa-user-lock")

    def test_player_character_cannot_add_an_npc_only_template(self):
        response = self.client.post(
            self.objects_url(self.pc), {"action": "add", "object_id": self.npc_only.pk}
        )

        # Not in a player character's catalog at all (see ``choosable``).
        self.assertEqual(response.status_code, 404)
        self.assertFalse(self.pc.charactertemplate_set.exists())

    def test_plot_npc_adds_an_npc_only_template(self):
        self.client.post(
            self.objects_url(self.npc), {"action": "add", "object_id": self.npc_only.pk}
        )

        self.assertTrue(
            self.npc.charactertemplate_set.filter(template=self.npc_only).exists()
        )

    def test_constructed_creation_hides_npc_only_templates(self):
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

    def test_ai_random_fill_offers_npc_only_templates_to_plot_npcs_only(self):
        from apps.characters.openai import CharacterRandomFillService

        def offered(character):
            options = CharacterRandomFillService(
                character
            )._openai_random_fill_options()
            return {option["pk"] for option in options["Template"]}

        self.assertEqual(offered(self.pc), {self.playable.pk})
        self.assertEqual(offered(self.npc), {self.playable.pk, self.npc_only.pk})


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

    def test_extension_identifiers_are_loaded_once(self):
        character = Character.objects.get(pk=self.character.pk)

        with self.assertNumQueries(1):
            first = character.extension_enabled
            second = character.extension_enabled

        self.assertIs(first, second)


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

    def test_owner_sees_story_hooks_without_description(self):
        response = self.get_description(self.owner)

        self.assertContains(response, 'class="story-hooks"')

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

    def test_unknown_facts_open_the_edit_modal_for_the_owner(self):
        response = self.get_description(self.owner)

        self.assertContains(response, 'class="character-fact is-unknown"', count=3)
        self.assertContains(
            response,
            reverse(
                "characters:xhr_edit_description", kwargs={"pk": self.character.pk}
            ),
        )

    def test_owner_can_set_size_weight_and_birthdate(self):
        self.client.force_login(self.owner)

        self.client.post(
            reverse(
                "characters:xhr_edit_description", kwargs={"pk": self.character.pk}
            ),
            {"description": "", "size": 180, "weight": 75, "date_of_birth": "Spring"},
        )

        self.character.refresh_from_db()
        self.assertEqual(
            (self.character.size, self.character.weight, self.character.date_of_birth),
            (180, 75, "Spring"),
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

    def test_award_adds_reputation_and_logs_the_reason(self):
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

    def test_negative_amount_corrects_reputation(self):
        self.client.force_login(self.owner)

        self.client.post(self.url, {"amount": "-2"})

        self.character.refresh_from_db()
        self.assertEqual(self.character.reputation, 8)
        self.assertEqual(self.character.reputation_awards.get().amount, -2)

    def test_invalid_or_zero_amount_changes_nothing(self):
        self.client.force_login(self.owner)

        self.client.post(self.url, {"amount": "lots"})
        self.client.post(self.url, {"amount": "0"})

        self.character.refresh_from_db()
        self.assertEqual(self.character.reputation, 10)
        self.assertFalse(self.character.reputation_awards.exists())

    def test_stranger_cannot_award_reputation(self):
        self.client.force_login(self.stranger)

        response = self.client.post(self.url, {"amount": "5"})

        self.assertEqual(response.status_code, 403)
        self.character.refresh_from_db()
        self.assertEqual(self.character.reputation, 10)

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

    def test_core_tabs_render_and_sheet_is_active(self):
        response = self.client.get(self.url)

        self.assertContains(
            response, 'class="tab-pane fade show active" id="v-sheet"', html=False
        )
        for pane in ("v-combat", "v-gear", "v-story", "v-notes"):
            self.assertContains(response, f'id="{pane}"')

    def test_module_tabs_are_hidden_without_their_extensions(self):
        response = self.client.get(self.url)

        self.assertNotContains(response, 'id="v-magic"')
        self.assertNotContains(response, 'id="v-body-mind"')
        self.assertNotContains(response, 'id="v-recipes"')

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

    def test_pantheon_opens_the_magic_tab_without_magic(self):
        self.enable("pantheon")

        response = self.client.get(self.url)

        self.assertContains(response, 'id="v-magic"')
        self.assertContains(response, self.fragment_url("pantheon"))
        self.assertNotContains(response, self.fragment_url("magic"))

    def test_panes_load_when_their_tab_is_shown(self):
        response = self.client.get(self.url)

        self.assertNotContains(response, "intersect")
        self.assertContains(response, 'hx-trigger="pane-shown, refresh-fragments')
        self.assertContains(response, "data-pane-loader", count=6)

    def test_note_creation_is_not_nested_in_the_tab_list(self):
        response = self.client.get(self.url)

        self.assertNotContains(response, "create_note")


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

    def test_cuts_text_that_overflows_the_field(self):
        fields = self.fill({"name": "A very long name " * 10})

        self.assertTrue(fields["name"]["/V"].endswith("..."))
        self.assertLess(len(fields["name"]["/V"]), 50)

    def test_spreads_the_description_over_its_lines(self):
        fields = self.fill({"description": "word " * 30})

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

    def test_returns_404_without_an_uploaded_sheet(self):
        self.assertEqual(self.client.get(self.url).status_code, 404)

    def test_returns_the_filled_sheet_of_the_phasesix_world_book(self):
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
        values.assert_called_once_with(self.character, "en")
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

    def test_players_strangers_and_anonymous_users_are_refused(self):
        urls = self.sheet_urls(self.npc)
        urls["note_sidebar"] = reverse(
            "characters:xhr_sidebar",
            kwargs={"pk": self.note.pk, "sidebar_template": "note"},
        )
        for user in (self.player, self.stranger, self.staff, None):
            for name, url in urls.items():
                with self.subTest(user=user, view=name):
                    self.assertEqual(self.get_as(user, url).status_code, 403)

    def test_game_master_and_creator_may_open_the_sheet(self):
        for user in (self.game_master, self.creator):
            for name, url in self.sheet_urls(self.npc).items():
                with self.subTest(user=user, view=name):
                    response = self.get_as(user, url)
                    # Without an uploaded sheet PDF the PDF view answers 404.
                    expected = 404 if name == "pdf" else 200
                    self.assertEqual(response.status_code, expected)

    def test_master_npc_sheet_is_for_staff_and_its_creator(self):
        url = reverse("characters:detail", kwargs={"slug": self.master_npc.slug})
        for user, status in (
            (self.staff, 200),
            (self.creator, 200),
            (self.game_master, 403),
            (self.stranger, 403),
            (None, 403),
        ):
            with self.subTest(user=user):
                self.assertEqual(self.get_as(user, url).status_code, status)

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

    def test_campaign_sidebar_links_the_npc_sheet_only_for_the_game_master(self):
        url = reverse(
            "campaigns:xhr_character_sidebar",
            kwargs={"pk": self.npc.pk, "sidebar_template": "character"},
        )
        sheet_url = self.npc.get_absolute_url()

        response = self.get_as(self.game_master, url)
        self.assertTrue(response.context["may_open_sheet"])
        self.assertContains(response, f'href="{sheet_url}"')

        for response in (
            self.get_as(self.player, url),
            self.get_as(self.game_master, f"{url}?as_player=1"),
        ):
            self.assertEqual(response.status_code, 200)
            self.assertFalse(response.context["may_open_sheet"])
            self.assertNotContains(response, f'href="{sheet_url}"')

    def test_campaign_sidebar_still_links_player_characters(self):
        url = reverse(
            "campaigns:xhr_character_sidebar",
            kwargs={"pk": self.pc.pk, "sidebar_template": "character"},
        )

        response = self.get_as(self.stranger, url)

        self.assertTrue(response.context["may_open_sheet"])
        self.assertContains(response, f'href="{self.pc.get_absolute_url()}"')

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

    def test_campaign_sidebar_embeds_the_table_panel_for_the_game_master(self):
        response = self.get_as(self.game_master, self.campaign_sidebar_url(self.npc))

        self.assertTrue(response.context["show_game_values"])
        self.assertContains(
            response,
            f'<iframe class="character-panel-embed-frame" src="{self.panel_url(self.npc)}"',
        )
        # The campaign page shows the rolls itself, so the panel stays embedded-quiet.
        panel = self.get_as(self.game_master, self.panel_url(self.npc))
        self.assertEqual(panel.status_code, 200)
        self.assertContains(panel, 'data-embedded="table"')
        for fragment in self.PANEL_FRAGMENTS:
            with self.subTest(fragment=fragment):
                url = self.fragment_url(self.npc, fragment)
                self.assertContains(panel, f'hx-get="{url}"')
                self.assertEqual(self.get_as(self.game_master, url).status_code, 200)

    def test_campaign_sidebar_shows_players_no_game_values(self):
        # Every character's fragments: ".../xhr_detail_fragment/<pk>/<fragment>".
        fragment_prefix = self.fragment_url(self.npc, "status").rsplit("/", 2)[0]
        panel_prefix = self.panel_url(self.npc).rsplit("/", 2)[0]
        for name, user, character, query in (
            ("player", self.player, self.npc, ""),
            ("preview", self.game_master, self.npc, "?as_player=1"),
            ("player character", self.stranger, self.pc, ""),
        ):
            with self.subTest(viewer=name):
                response = self.get_as(
                    user, self.campaign_sidebar_url(character) + query
                )
                self.assertEqual(response.status_code, 200)
                self.assertFalse(response.context["show_game_values"])
                self.assertNotContains(response, "<iframe")
                self.assertNotContains(response, panel_prefix)
                self.assertNotContains(response, fragment_prefix)
                self.assertNotContains(response, "fa-heart")
                self.assertContains(response, character.name)

    def test_players_may_not_load_the_npc_panel_or_its_fragments(self):
        self.assertEqual(
            self.get_as(self.player, self.panel_url(self.npc)).status_code, 403
        )
        for fragment in self.PANEL_FRAGMENTS:
            with self.subTest(fragment=fragment):
                response = self.get_as(
                    self.player, self.fragment_url(self.npc, fragment)
                )
                self.assertEqual(response.status_code, 403)

    def test_start_page_does_not_link_plot_npc_sheets(self):
        gif = (
            b"GIF89a\x01\x00\x01\x00\x80\x00\x00\x00\x00\x00\xff\xff\xff!"
            b"\xf9\x04\x01\x00\x00\x00\x00,\x00\x00\x00\x00\x01\x00\x01\x00"
            b"\x00\x02\x02D\x01\x00;"
        )
        for character in (self.pc, self.npc):
            character.may_appear_on_start_page = True
            character.image.save("face.gif", ContentFile(gif))
        WorldLeadImage.objects.create(
            world=World.objects.create(name_de="Tirakan"),
            character=self.npc,
            image=SimpleUploadedFile("lead.gif", gif, content_type="image/gif"),
        )

        response = self.get_as(None, reverse("index"))

        self.assertEqual(response.context["showcase_character"], self.pc)
        self.assertNotContains(response, self.npc.get_absolute_url())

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

    def test_search_does_not_list_plot_npcs(self):
        self.npc.description = "Knows the hidden pass"
        self.npc.save()
        url = reverse("portal:xhr_search_results")

        for query in (
            {"q": "Guide"},
            {"q": "hidden pass", "search_descriptions": "on"},
        ):
            with self.subTest(query=query):
                response = self.get_as(None, f"{url}?{urlencode(query)}")
                self.assertEqual(list(response.context["characters"]), [])
        response = self.get_as(None, f"{url}?q=Hero")
        self.assertEqual(list(response.context["characters"]), [self.pc])


class CharacterRandomFillHomebrewTests(TestCase):
    """The AI random fill offers and adds canon content and the homebrew of the
    character and its campaign, never other characters' or campaigns' homebrew."""

    @classmethod
    def setUpTestData(cls):
        from apps.campaigns.models import Campaign
        from apps.plots.models import Plot
        from apps.rules.models import Foe, FoeType

        player = User.objects.create_user("fill-player")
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
        cls.foreign = [
            content(
                "Other campaign", is_homebrew=True, homebrew_campaign=other_campaign
            ),
            content("Other character", is_homebrew=True, homebrew_character=stranger),
            content("Orphaned", is_homebrew=True),
        ]

    def options(self, character):
        from apps.characters.openai import CharacterRandomFillService

        options = CharacterRandomFillService(character)._openai_random_fill_options()
        return {
            model: {option["name"] for option in options[model]}
            for model in ("Item", "Foe")
        }

    def test_options_leave_out_foreign_homebrew(self):
        self.assertEqual(
            self.options(self.character),
            {
                "Item": {"Canon", "Own", "Campaign"},
                "Foe": {"Canon", "Own", "Campaign"},
            },
        )

    def test_an_npc_is_offered_the_homebrew_of_its_plots_campaign(self):
        self.assertEqual(
            self.options(self.npc),
            {"Item": {"Canon", "Campaign"}, "Foe": {"Canon", "Campaign"}},
        )

    def test_foreign_homebrew_is_not_added_by_id(self):
        from apps.characters.openai import CharacterRandomFillService

        allowed = [self.canon, self.own, self.campaign_homebrew]
        everything = allowed + self.foreign

        added = CharacterRandomFillService(self.character)._apply_openai_random_fill(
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

    def test_notes_link_the_wiki_of_the_characters_world(self):
        response = self.notes(self.owner)

        self.assertContains(response, self.link)
        # A page of another world shows its label.
        self.assertContains(response, "not abroad.")
        self.assertNotContains(response, "/fremd")

    def test_the_note_editor_keeps_the_raw_text_and_offers_wiki_links(self):
        response = self.sidebar(self.owner, "note", self.note.pk)

        self.assertContains(response, "Ride to [[asgoran|the city]]")
        self.assertNotContains(response, self.link)
        self.assertContains(response, f'data-wiki-links-url="{self.suggestions_url}"')
        self.assertContains(response, "data-wiki-link-insert")

    def test_a_new_note_offers_wiki_links(self):
        response = self.sidebar(self.owner, "create_note", self.character.pk)

        self.assertContains(response, f'data-wiki-links-url="{self.suggestions_url}"')

    def test_viewers_read_the_linked_note(self):
        response = self.sidebar(self.viewer, "note", self.note.pk)

        self.assertContains(response, self.link)
        self.assertNotContains(response, "data-wiki-links-url")

    def test_without_a_world_links_show_their_label_and_no_suggestions(self):
        loner = make_character(self.owner, name="Loner")
        loner.characternote_set.create(text="Ride to [[asgoran|the city]].")

        self.assertContains(self.notes(self.owner, loner), "Ride to the city.")
        response = self.sidebar(self.owner, "create_note", loner.pk)
        self.assertNotContains(response, "data-wiki-links-url")
        self.assertNotContains(response, "data-wiki-link-insert")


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

    def test_a_campaign_character_adds_canon_and_its_own_homebrew_only(self):
        self.assert_catalog(
            self.hero,
            accepted=("canon", "own", "campaign"),
            rejected=(
                "other campaign",
                "other character",
                "orphan",
                "lore",
                "other lore",
            ),
        )

    def test_a_master_npc_adds_canon_and_its_masters_lore_only(self):
        self.assert_catalog(
            self.npc,
            accepted=("canon", "lore"),
            rejected=("own", "campaign", "other campaign", "orphan", "other lore"),
        )

    def test_a_character_without_campaign_adds_canon_and_its_own_homebrew_only(self):
        self.assert_catalog(
            self.stranger,
            accepted=("canon", "other character"),
            rejected=("own", "campaign", "other campaign", "orphan", "lore"),
        )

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
            with self.subTest(object_type=cls.object_type):
                source = inspect.getsource(cls.add)
                self.assertIn("self.get_object(pk)", source)
                self.assertNotIn(".objects.get(", source)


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
        for action in ("add", "buy"):
            with self.subTest(action=action):
                few = self.queries(action, self.item(f"{action} first"))
                for number in range(5):
                    self.item(f"{action} more {number}")
                many = self.queries(action, self.item(f"{action} last"))
                self.assertEqual(few, many)

    def test_buying_resolves_the_object_once(self):
        from apps.characters.character_objects import CharacterObject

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
        self.assertEqual(self.character.charactercurrency_set.get().quantity, 97)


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

    def picker(self, object_type):
        url = reverse(
            "characters:xhr_character_objects",
            kwargs={"pk": self.character.pk, "object_type": object_type},
        )
        with CaptureQueriesContext(connection) as context:
            response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        return response, len(context)

    def test_picker_queries_do_not_grow_with_the_cards_of_a_category(self):
        for object_type, add in (
            ("item", self.add_item),
            ("weapon", self.add_weapon),
            ("template", self.add_template),
        ):
            with self.subTest(object_type=object_type):
                for category in ("Tools", "Rope"):
                    add(category)
                response, few = self.picker(object_type)
                for _number in range(4):
                    for category in ("Tools", "Rope"):
                        add(category)
                response, many = self.picker(object_type)
                self.assertEqual(few, many)
                self.assertContains(response, f"Tools {object_type}", count=5)

    def test_picker_lists_each_category_with_its_cards_once(self):
        self.add_item("Tools")
        self.add_item("Rope")
        ItemType.objects.create(name_de="Empty")

        response, _queries = self.picker("item")

        listing = response.context["character_object"].category_listing
        self.assertEqual(
            sorted((category.name_de, len(objects)) for category, objects in listing),
            [("Rope", 1), ("Tools", 1)],
        )
        self.assertContains(response, 'category-item" id="nav-item-', count=2)
