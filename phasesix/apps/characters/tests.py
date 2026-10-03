import ast
import inspect
import os
import textwrap
from base64 import b64encode
from types import SimpleNamespace
from unittest.mock import Mock, PropertyMock, patch
from uuid import uuid4

from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.template import Context
from django.test import RequestFactory, SimpleTestCase, TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils.text import slugify

from apps.armory.models import (
    CurrencyMap,
    CurrencyMapUnit,
    Item,
    ItemType,
    RiotGear,
    RiotGearType,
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
from apps.characters.views import CreateCharacterInfoView
from apps.portal.templatetags.portal_extras import create_character_url
from apps.potions.models import (
    Recipe,
    RecipeCategory,
    RecipeDifficulty,
    RecipeIngredient,
    RecipeIngredientUnit,
)
from apps.rules.models import Extension, Lineage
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
        self.world = World.objects.create(name_de="Tirakan", brand_name_de="Tirakan")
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
        self.buy(self.tool)

        self.assertFalse(self.character.characteritem_set.exists())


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


class CharacterTemplateSkillTests(TestCase):
    def setUp(self):
        from apps.rules.models import Attribute, Skill, Template, TemplateCategory

        self.owner = User.objects.create_user("skilled")
        self.character = make_character(self.owner)
        core = Extension.objects.create(
            name_de="Core", identifier="core-skills", is_mandatory=True
        )
        self.quickness = Attribute.objects.create(
            name_de="Schnelligkeit", identifier="quickness", kind="phy"
        )
        self.character.characterattribute_set.create(
            attribute=self.quickness, modifier=2
        )
        self.shooting = Skill.objects.create(
            name_de="Schießen",
            name_en="Shooting",
            identifier="shooting",
            kind="p",
            reference_attribute_1=self.quickness,
            reference_attribute_2=self.quickness,
        )
        self.shooting.extensions.add(core)
        self.character.characterskill_set.create(skill=self.shooting)
        category = TemplateCategory.objects.create(name_de="Training")
        self.template = Template.objects.create(name_de="Marksman", category=category)
        self.template.templatemodifier_set.create(skill=self.shooting, skill_modifier=2)

    def test_character_without_templates_has_no_skills(self):
        self.assertFalse(self.character.skills.exists())

    def test_template_grants_skill_with_template_value(self):
        self.character.charactertemplate_set.create(template=self.template)

        skill = self.character.skills.get()

        self.assertEqual(skill.skill, self.shooting)
        self.assertEqual(skill.value, 2)

    def test_removing_template_hides_skill(self):
        character_template = self.character.charactertemplate_set.create(
            template=self.template
        )
        character_template.delete()

        self.assertFalse(self.character.skills.exists())

    def test_weapon_attack_dice_still_add_reference_attribute(self):
        from apps.armory.models import AttackMode, Weapon, WeaponType
        from apps.characters.models import CharacterWeapon

        self.character.charactertemplate_set.create(template=self.template)
        weapon = Weapon.objects.create(
            name_de="Bow",
            type=WeaponType.objects.create(name_de="Bows"),
            weight=1,
            price=1,
        )
        character_weapon = CharacterWeapon.objects.create(
            character=self.character, weapon=weapon
        )
        attack_mode = AttackMode.objects.create(name_de="Single", dice_bonus=1)

        # Template +2, quickness 1 + 2, attack mode +1.
        self.assertEqual(character_weapon.value_for_attack_mode(attack_mode), 6)

    def test_combat_skill_lookup_survives_renaming(self):
        self.shooting.name_en = "Marksmanship"
        self.shooting.save()

        self.assertEqual(
            self.character.characterskill_set.ranged_combat_skill().skill,
            self.shooting,
        )


class SkillIdentifierMigrationTests(SimpleTestCase):
    def setUp(self):
        from importlib import import_module

        self.skill_identifiers = import_module(
            "apps.rules.migrations.0030_skill_identifier_backfill"
        ).skill_identifiers

    def test_slugifies_english_name_with_underscores(self):
        skills = [
            SimpleNamespace(pk=1, name_en="Hand to Hand Combat", name_de="Nahkampf"),
            SimpleNamespace(pk=2, name_en="", name_de="Täuschen und Betrügen"),
        ]

        self.assertEqual(
            self.skill_identifiers(skills),
            {1: "hand_to_hand_combat", 2: "tauschen_und_betrugen"},
        )

    def test_falls_back_to_pk_and_deduplicates(self):
        skills = [
            SimpleNamespace(pk=3, name_en="Shooting", name_de=""),
            SimpleNamespace(pk=4, name_en="shooting", name_de=""),
            SimpleNamespace(pk=5, name_en=None, name_de="!!!"),
        ]

        self.assertEqual(
            self.skill_identifiers(skills),
            {3: "shooting", 4: "shooting_2", 5: "skill_5"},
        )
