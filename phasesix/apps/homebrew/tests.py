import re
from types import SimpleNamespace
from unittest.mock import patch

from django.contrib.auth.models import AnonymousUser, User
from django.core.exceptions import ValidationError
from django.test import RequestFactory, TestCase
from django.urls import reverse

from apps.armory.models import (
    CurrencyMap,
    Item,
    ItemType,
    ProtectionType,
    RiotGear,
    RiotGearType,
    Weapon,
    WeaponType,
)
from apps.campaigns.models import Campaign
from apps.characters.models import Character, Pronoun
from apps.curators_desk.ai import translate_to_english
from apps.homebrew.canon import TRANSLATION_TIMEOUT, promote
from apps.homebrew.forms import CreateRecipeForm
from apps.homebrew.models import (
    exclude_foreign_homebrew,
    exclude_homebrew,
    has_lore,
    lore_plot_of,
    make_lore,
    own_homebrew_q,
)
from apps.homebrew.visibility import ShownBecause, sees_campaign_secrets
from apps.horror.models import Quirk, QuirkCategory
from apps.plots.models import Plot, PlotElement, PlotElementFoe
from apps.potions.models import RecipeCategory, RecipeDifficulty
from apps.rules.models import Extension, Foe, FoeAction, FoeFeature, FoeType, Lineage
from phasesix.test_utils import formset_data


class CreateRecipeFormTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user("recipe-gm")
        cls.campaign = Campaign.objects.create(
            name="Recipe campaign",
            created_by=cls.user,
            world_extension=Extension.objects.create(
                name_de="World", identifier="recipe-world", type="w"
            ),
            epoch_extension=Extension.objects.create(
                name_de="Epoch", identifier="recipe-epoch", type="e"
            ),
            currency_map=CurrencyMap.objects.create(name="Coins"),
        )
        cls.category = RecipeCategory.objects.create(name_de="Potions")
        cls.difficulty = RecipeDifficulty.objects.create(name_de="Easy")

    def test_saving_for_a_campaign_adds_the_recipe_to_the_campaign(self):
        form = CreateRecipeForm(
            data={
                "name_de": "Healing draught",
                "category": self.category.pk,
                "difficulty": self.difficulty.pk,
                "expected_amount": 1,
            },
            character=None,
            campaign=self.campaign,
            request=SimpleNamespace(user=self.user, POST={}),
        )
        self.assertTrue(form.is_valid(), form.errors)

        recipe = form.save()

        self.assertTrue(recipe.is_homebrew)
        self.assertEqual(recipe.homebrew_campaign, self.campaign)
        self.assertEqual(
            list(self.campaign.campaignrecipe_set.values_list("recipe", flat=True)),
            [recipe.pk],
        )


class CreateHomebrewChildRowsTests(TestCase):
    """The "Create Homebrew" form saves its object with every formset of child
    rows (a foe's actions, features and protection, armour's protection), or
    nothing and shows the errors."""

    @classmethod
    def setUpTestData(cls):
        cls.game_master = User.objects.create_user("rows-gm")
        cls.campaign = Campaign.objects.create(
            name="Rows campaign",
            created_by=cls.game_master,
            world_extension=Extension.objects.create(
                name_de="World", identifier="rows-world", type="w"
            ),
            epoch_extension=Extension.objects.create(
                name_de="Epoch", identifier="rows-epoch", type="e"
            ),
            currency_map=CurrencyMap.objects.create(name="Coins"),
        )
        cls.foe_type = FoeType.objects.create(name_de="Bestien")
        cls.armour_type = RiotGearType.objects.create(name_de="Rüstung")
        cls.normal = ProtectionType.objects.create(name_de="Normaler Schutz")
        cls.fire = ProtectionType.objects.create(name_de="Feuerschutz")

    def setUp(self):
        self.client.force_login(self.game_master)

    def create(self, object_type, fields, **rows):
        url = reverse(
            "characters:xhr_character_objects", kwargs={"object_type": object_type}
        )
        data = {"action": "create_homebrew", **fields}
        for prefix, prefix_rows in rows.items():
            if prefix_rows is not None:  # None: no management form at all
                data.update(formset_data(prefix, prefix_rows))
        return self.client.post(f"{url}?campaign_pk={self.campaign.pk}", data)

    def foe(self, name="Höhlenbär", role="bruiser", group_size=1, **rows):
        fields = {
            "name_de": name,
            "type": self.foe_type.pk,
            "role": role,
            "tier": 2,
            "group_size": group_size,
            "short_description_de": "Groß.",
            "motives_and_tactics_de": "Verteidigt die Höhle, flieht vor Feuer.",
            "health": 12,
            "movement": 4,
            "strength": 4,
            "dexterity": 2,
            "mind": 1,
            "actions": 2,
            "stress_test_succeeded_stress": 0,
            "stress_test_failed_stress": 1,
        }
        rows = {
            "foeaction_set": [{"name_de": "Prankenhieb", "skill": 7, "effect_de": "3"}],
            "foefeature_set": [],
            "foeprotection_set": [],
            **rows,
        }
        return self.create("foe", fields, **rows)

    def test_a_new_foe_keeps_its_encounter_fields_features_and_protection(self):
        response = self.foe(
            foefeature_set=[
                {
                    "name_de": "Gegenangriff",
                    "kind": "reaction",
                    "description_de": "Schlägt zurück.",
                    "ordering": 2,
                },
                {
                    "name_de": "Dickes Fell",
                    "kind": "passive",
                    "description_de": ".",
                    "ordering": 1,
                },
                # An empty row is left out.
                {"name_de": "", "kind": "passive", "description_de": "", "ordering": 0},
            ],
            foeprotection_set=[
                {"protection_type": self.normal.pk, "value": 2},
                {"protection_type": self.fire.pk, "value": 1},
                {"protection_type": "", "value": 1},
            ],
        )

        self.assertEqual(response.status_code, 302)
        foe = Foe.objects.get(name_de="Höhlenbär")
        # A bruiser has no group size, whatever was posted.
        self.assertEqual(
            (foe.role, foe.tier, foe.group_size, foe.motives_and_tactics_de),
            ("bruiser", 2, None, "Verteidigt die Höhle, flieht vor Feuer."),
        )
        self.assertEqual(
            [(f.name_de, f.kind) for f in foe.foefeature_set.all()],
            [("Dickes Fell", "passive"), ("Gegenangriff", "reaction")],
        )
        self.assertEqual(
            [(p.protection_type, p.value) for p in foe.foeprotection_set.all()],
            [(self.normal, 2), (self.fire, 1)],
        )
        self.assertEqual(foe.foeaction_set.get().name_de, "Prankenhieb")
        self.assertEqual(list(self.campaign.plot.unassigned_foes()), [foe])
        # A minion keeps it, up to the bound the MCP has too.
        self.assertEqual(self.foe("Ratten", role="minion").status_code, 302)
        self.assertEqual(Foe.objects.get(name_de="Ratten").group_size, 1)
        response = self.foe("Mäuse", role="minion", group_size=Foe.GROUP_SIZE_MAX + 1)
        self.assertEqual(response.status_code, 400)
        form = response.context["character_object"].homebrew_form
        self.assertEqual(list(form.errors), ["group_size"])
        self.assertFalse(Foe.objects.filter(name_de="Mäuse").exists())

    def test_a_mistyped_row_blocks_the_save_and_shows_its_errors(self):
        good = {
            "name_de": "Fell",
            "kind": "passive",
            "description_de": ".",
            "ordering": 0,
        }
        cases = {
            "feature without description": {
                "foefeature_set": [{**good, "description_de": ""}]
            },
            "feature of no kind": {"foefeature_set": [{**good, "kind": "dann"}]},
            "protection 0": {
                "foeprotection_set": [{"protection_type": self.normal.pk, "value": 0}]
            },
            "protection 21": {
                "foeprotection_set": [{"protection_type": self.normal.pk, "value": 21}]
            },
            "one kind twice": {
                "foeprotection_set": [
                    {"protection_type": self.normal.pk, "value": 1},
                    {"protection_type": self.normal.pk, "value": 2},
                ]
            },
            "no management form": {"foeprotection_set": None},
        }
        for case, rows in cases.items():
            with self.subTest(case=case):
                response = self.foe(**rows)

                self.assertEqual(response.status_code, 400)
                character_object = response.context["character_object"]
                self.assertTrue(character_object.opens_on_create)
                form = character_object.homebrew_form
                self.assertTrue(form.is_bound)
                self.assertTrue(
                    any(
                        any(formset.errors) or formset.non_form_errors()
                        for formset in form.formsets
                    )
                )
                self.assertFalse(Foe.objects.filter(name_de="Höhlenbär").exists())

    def test_a_kind_twice_in_a_new_foe_is_named_on_its_rows(self):
        response = self.foe(
            foeprotection_set=[
                {"protection_type": self.normal.pk, "value": 1},
                {"protection_type": self.fire.pk, "value": 1},
                {"protection_type": self.normal.pk, "value": 2},
            ]
        )

        self.assertEqual(response.status_code, 400)
        formset = response.context["character_object"].homebrew_form.formsets[2]
        errors = [form.errors.get("protection_type", []) for form in formset.forms]
        self.assertEqual(len(errors[0]), 1)
        self.assertIn("Normaler Schutz", errors[0][0])
        self.assertEqual(errors, [errors[0], [], errors[0]])
        self.assertEqual(list(formset.non_form_errors()), errors[0])

    def test_a_refused_foe_from_the_campaign_page_keeps_its_list_omitted(self):
        # The campaign's "new foe" modal opens the picker without its card
        # list; a refused create answers with a form that posts the same way.
        url = reverse("characters:xhr_character_objects", kwargs={"object_type": "foe"})
        response = self.client.post(
            f"{url}?campaign_pk={self.campaign.pk}&omit_category_list=true",
            {
                "action": "create_homebrew",
                "name_de": "",
                "type": self.foe_type.pk,
                **formset_data("foeaction_set"),
                **formset_data("foefeature_set"),
                **formset_data("foeprotection_set"),
            },
        )

        self.assertEqual(response.status_code, 400)
        character_object = response.context["character_object"]
        self.assertTrue(character_object.omit_category_qs)
        self.assertIn("name_de", character_object.homebrew_form.errors)
        actions = [
            action
            for action in re.findall(
                r'<form[^>]*\saction="([^"]*)"', response.content.decode()
            )
            if "campaign_pk=" in action
        ]
        self.assertEqual(len(actions), 1)
        self.assertIn("omit_category_list=true", actions[0].replace("&amp;", "&"))

    def test_other_types_still_save_their_one_formset(self):
        fields = {
            "name_de": "Kettenhemd",
            "rules_de": "Klirrt beim Schleichen.",
            "type": self.armour_type.pk,
            "encumbrance": 1,
            "weight": 5,
            "price": 20,
            "concealment": 0,
        }
        response = self.create(
            "riot_gear",
            fields,
            riotgearprotection_set=[{"protection_type": "", "value": "x"}],
        )
        self.assertEqual(response.status_code, 400)

        response = self.create(
            "riot_gear",
            fields,
            riotgearprotection_set=[{"protection_type": self.normal.pk, "value": 3}],
        )

        self.assertEqual(response.status_code, 302)
        armour = RiotGear.objects.get(name_de="Kettenhemd")
        self.assertEqual(armour.rules_de, "Klirrt beim Schleichen.")
        self.assertEqual(
            [(p.protection_type, p.value) for p in armour.riotgearprotection_set.all()],
            [(self.normal, 3)],
        )

    def test_every_gear_form_says_what_belongs_in_description_and_rules(self):
        # Creating for the campaign or a character, editing in the campaign,
        # as plot lore of a master and on the curators desk.
        curator = User.objects.create_superuser("rows-curator")
        self.campaign.created_by = curator
        self.campaign.save()
        character = Character.objects.create(
            name="Brewer",
            created_by=curator,
            campaign=self.campaign,
            pronoun=Pronoun.objects.create(nominative_de="sie", dative_de="ihr"),
            lineage=Lineage.objects.create(name_de="Mensch"),
            currency_map=self.campaign.currency_map,
        )
        master = Plot.objects.create(
            name="Master",
            created_by=curator,
            world_extension=self.campaign.world_extension,
            epoch_extension=self.campaign.epoch_extension,
        )
        self.client.force_login(curator)
        fields = {"weight": 1, "price": 1, "is_homebrew": True}
        types = {
            "weapon": (Weapon, WeaponType.objects.create(name_de="Klinge")),
            "riot_gear": (RiotGear, self.armour_type),
            "item": (Item, ItemType.objects.create(name_de="Werkzeug")),
        }
        for object_type, (model, gear_type) in types.items():
            brewed = model.objects.create(
                name_de="Gebraut",
                type=gear_type,
                homebrew_campaign=self.campaign,
                **fields,
            )
            lore = model.objects.create(
                name_de="Sage", type=gear_type, homebrew_plot=master, **fields
            )
            create = reverse(
                "characters:xhr_character_objects", kwargs={"object_type": object_type}
            )
            review = reverse("curators_desk:update_homebrew")
            urls = {
                "campaign": f"{create}?campaign_pk={self.campaign.pk}",
                "character": reverse(
                    "characters:xhr_character_objects",
                    kwargs={"pk": character.pk, "object_type": object_type},
                ),
                "campaign edit": reverse(
                    "campaigns:xhr_update_homebrew",
                    kwargs={
                        "pk": self.campaign.pk,
                        "object_type": object_type,
                        "homebrew_pk": brewed.pk,
                    },
                ),
                "plot lore": reverse(
                    "curators_desk:update_master_plot_lore",
                    kwargs={
                        "pk": master.pk,
                        "object_type": object_type,
                        "lore_pk": lore.pk,
                    },
                ),
                "review": f"{review}?model_name={model.__name__}&object_id={brewed.pk}",
            }
            for place, url in urls.items():
                with self.subTest(object_type=object_type, place=place):
                    response = self.client.get(url, headers={"accept-language": "en"})
                    html = response.content.decode()
                    both = place not in ("campaign", "character")
                    # The rules come right after the description.
                    names = re.findall(r'<textarea[^>]*\bname="([^"]+)"', html)
                    names = [name.rpartition("-")[2] for name in names]
                    expected = ["description_de", "rules_de"]
                    if both:
                        expected = [
                            "description_de",
                            "description_en",
                            "rules_de",
                            "rules_en",
                        ]
                    self.assertEqual(names, expected)
                    # Each field names its hint for screen readers.
                    for name in expected:
                        tag = re.search(
                            rf'<textarea[^>]*\bname="(?:[^"]*-)?{name}"[^>]*>', html
                        )[0]
                        hint_id = re.search(r'aria-describedby="([^"]+)"', tag)[1]
                        hint = re.search(rf'id="{hint_id}"[^>]*>([^<]+)<', html)[1]
                        start = "What it looks like"
                        if name.startswith("rules"):
                            start = "What it does in play"
                        self.assertTrue(hint.startswith(start), hint)


class PromoteTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user("canon-curator")
        cls.user.profile.may_use_ai = True
        cls.user.profile.save()
        cls.epoch = Extension.objects.create(
            name_de="Epoch", identifier="promote-epoch", type="e"
        )
        cls.world = Extension.objects.create(
            name_de="World", identifier="promote-world", type="w"
        )
        cls.campaign = Campaign.objects.create(
            name="Promote campaign",
            created_by=cls.user,
            world_extension=cls.world,
            epoch_extension=cls.epoch,
            currency_map=CurrencyMap.objects.create(name="Coins"),
        )
        cls.foe = Foe.objects.create(
            name_de="Sumpfhexe",
            name_en="Bog witch",
            short_description_de="Lauert im Schilf.",
            type=FoeType.objects.create(name_de="Hexen"),
            is_homebrew=True,
            keep_as_homebrew=True,
            homebrew_campaign=cls.campaign,
            created_by=cls.user,
        )
        cls.foe.extensions.add(cls.epoch)
        cls.action = FoeAction.objects.create(
            foe=cls.foe, name_de="Fluch", effect_de="Lähmt ein Ziel."
        )
        cls.feature = FoeFeature.objects.create(
            foe=cls.foe, name_de="Schilfgang", description_de="Ungesehen im Schilf."
        )
        cls.protection = cls.foe.foeprotection_set.create(
            protection_type=ProtectionType.objects.create(name_de="Schuppen"), value=2
        )
        cls.quirk = Quirk.objects.create(
            name_de="Abergläubisch",
            category=QuirkCategory.objects.create(name_de="Geist"),
            is_homebrew=True,
            homebrew_campaign=cls.campaign,
        )

    def promote(self):
        return promote([self.foe, self.quirk], extensions=[self.world], user=self.user)

    def test_promoting_keeps_the_object_and_translates_in_one_call(self):
        pk, slug = self.foe.pk, self.foe.slug

        def translate(payload, timeout=None):
            return {key: f"EN {german}" for key, german in payload.items()}

        with patch(
            "apps.homebrew.canon.translate_to_english", side_effect=translate
        ) as translator:
            report = self.promote()

        foe = Foe.objects.get(pk=pk)
        self.assertFalse(foe.is_homebrew)
        self.assertFalse(foe.keep_as_homebrew)
        self.assertEqual(foe.slug, slug)
        self.assertEqual(foe.homebrew_campaign, self.campaign)
        self.assertEqual(foe.created_by, self.user)
        self.assertCountEqual(foe.extensions.all(), [self.epoch, self.world])
        self.quirk.refresh_from_db()
        self.assertFalse(self.quirk.is_homebrew)
        self.assertEqual(report.promoted, [self.foe, self.quirk])

        translator.assert_called_once()
        self.assertEqual(
            set(translator.call_args.args[0]),
            {
                f"rules.foe:{self.foe.pk}:short_description",
                f"rules.foeaction:{self.action.pk}:name",
                f"rules.foeaction:{self.action.pk}:effect",
                f"rules.foefeature:{self.feature.pk}:name",
                f"rules.foefeature:{self.feature.pk}:description",
                f"horror.quirk:{self.quirk.pk}:name",
            },
        )
        self.foe.refresh_from_db()
        self.action.refresh_from_db()
        self.assertEqual(self.foe.name_en, "Bog witch")
        self.assertEqual(self.foe.short_description_en, "EN Lauert im Schilf.")
        self.assertEqual(self.action.effect_en, "EN Lähmt ein Ziel.")
        # The features stay the foe's and get their English too.
        self.assertEqual(
            list(foe.foefeature_set.values_list("pk", "name_en", "description_en")),
            [(self.feature.pk, "EN Schilfgang", "EN Ungesehen im Schilf.")],
        )
        # Its protection stays too; it has no texts to translate.
        self.assertEqual(list(foe.foeprotection_set.all()), [self.protection])
        self.assertEqual(report.translated, 6)
        self.assertEqual(report.untranslated, [])

    def test_a_missing_answer_leaves_its_object_untranslated(self):
        answer = {f"horror.quirk:{self.quirk.pk}:name": "Superstitious"}
        with patch("apps.homebrew.canon.translate_to_english", return_value=answer):
            report = self.promote()

        self.assertEqual(report.translated, 1)
        self.assertEqual(report.untranslated, [self.foe])
        self.assertEqual(report.reason, "")

    def test_the_batched_call_has_its_own_timeout(self):
        with patch("apps.curators_desk.ai.get_client") as get_client:
            client = get_client.return_value.with_options.return_value
            client.responses.create.return_value.output_text = "{}"
            self.promote()

        get_client.return_value.with_options.assert_called_once_with(
            timeout=TRANSLATION_TIMEOUT
        )
        client.responses.create.assert_called_once()

        # The curator's desk keeps the client default.
        with patch("apps.curators_desk.ai.get_client") as get_client:
            get_client.return_value.responses.create.return_value.output_text = "{}"
            translate_to_english({"name_de": "Fluch"})

        get_client.return_value.with_options.assert_not_called()
        get_client.return_value.responses.create.assert_called_once()


class PlotLoreTests(TestCase):
    """Homebrew owned by a master plot: plot lore."""

    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user("lore-curator", is_staff=True)
        cls.epoch = Extension.objects.create(
            name_de="Epoch", identifier="lore-epoch", type="e"
        )
        cls.world = Extension.objects.create(
            name_de="World", identifier="lore-world", type="w"
        )
        cls.currency = CurrencyMap.objects.create(name="Coins")
        cls.campaign = cls.create_campaign("Source campaign")
        cls.other_campaign = cls.create_campaign("Other campaign")
        cls.master = cls.create_plot("Master")
        cls.other_master = cls.create_plot("Other master")
        cls.campaign_plot = cls.create_plot("Campaign plot", campaign=cls.campaign)
        cls.adopted_plot = cls.create_plot(
            "Adopted plot", campaign=cls.other_campaign, cloned_from=cls.master
        )
        character_fields = {
            "pronoun": Pronoun.objects.create(nominative_de="they", dative_de="them"),
            "lineage": Lineage.objects.create(name_de="Mensch"),
            "currency_map": cls.currency,
            "created_by": cls.user,
        }
        cls.npc = Character.objects.create(
            name="Hermit", plot=cls.master, **character_fields
        )
        cls.campaign_npc = Character.objects.create(
            name="Ferryman", plot=cls.campaign_plot, **character_fields
        )
        cls.hero = Character.objects.create(
            name="Hero", campaign=cls.other_campaign, **character_fields
        )
        cls.foe_type = FoeType.objects.create(name_de="Geister")
        cls.lore_foe = make_lore(cls.create_foe("Moorgeist"), cls.master)
        cls.other_lore_foe = make_lore(cls.create_foe("Irrlicht"), cls.other_master)
        cls.campaign_foe = cls.create_foe(
            "Golem", is_homebrew=True, homebrew_campaign=cls.other_campaign
        )
        cls.hero_foe = cls.create_foe(
            "Hund", is_homebrew=True, homebrew_character=cls.hero
        )
        cls.npc_foe = cls.create_foe(
            "Rabe", is_homebrew=True, homebrew_character=cls.npc
        )
        cls.canon_foe = cls.create_foe("Wolf")
        cls.lore_item = make_lore(
            Item.objects.create(
                name_de="Moorlaterne",
                type=ItemType.objects.create(name_de="Werkzeug"),
                weight=1,
                price=1,
                created_by=cls.user,
            ),
            cls.master,
        )

    @classmethod
    def create_campaign(cls, name):
        return Campaign.objects.create(
            name=name,
            created_by=cls.user,
            world_extension=cls.world,
            epoch_extension=cls.epoch,
            currency_map=cls.currency,
        )

    @classmethod
    def create_plot(cls, name, **fields):
        return Plot.objects.create(
            name=name,
            player_abstract="",
            gm_description="",
            epoch_extension=cls.epoch,
            world_extension=cls.world,
            created_by=cls.user,
            **fields,
        )

    @classmethod
    def create_foe(cls, name, **fields):
        return Foe.objects.create(
            name_de=name, type=cls.foe_type, created_by=cls.user, **fields
        )

    def test_validation_rejects_lore_of_a_campaign_plot(self):
        foe = self.create_foe("Sumpfhexe", is_homebrew=True)
        foe.homebrew_plot = self.campaign_plot

        with self.assertRaises(ValidationError) as raised:
            foe.full_clean()
        self.assertIn("homebrew_plot", raised.exception.message_dict)

        foe.homebrew_plot = self.master
        foe.full_clean()

        # make_lore refuses campaign and adopted plots ...
        for plot in (self.campaign_plot, self.adopted_plot):
            with self.subTest(plot=plot.name):
                foe = self.create_foe("Sumpfhexe", is_homebrew=True)
                with self.assertRaises(ValidationError):
                    make_lore(foe, plot)
                foe.refresh_from_db()
                self.assertIsNone(foe.homebrew_plot)
        # ... and gives a master sole ownership.
        foe = self.create_foe(
            "Sumpfhexe", is_homebrew=False, homebrew_campaign=self.campaign
        )
        make_lore(foe, self.master)
        foe.refresh_from_db()
        self.assertTrue(foe.is_homebrew)
        self.assertTrue(foe.is_lore)
        self.assertEqual(foe.homebrew_plot, self.master)
        self.assertIsNone(foe.homebrew_campaign)
        self.assertIsNone(foe.homebrew_character)

    def test_the_master_and_its_npcs_own_its_lore(self):
        self.assertEqual(
            list(Foe.objects.homebrew(plot=self.master, secrets=True)), [self.lore_foe]
        )
        self.assertEqual(list(Foe.objects.lore(self.master)), [self.lore_foe])
        self.assertCountEqual(
            Foe.objects.homebrew(
                character=self.npc, plot=lore_plot_of(self.npc), secrets=True
            ),
            [self.npc_foe, self.lore_foe],
        )
        self.assertCountEqual(Foe.objects.lore(), [self.lore_foe, self.other_lore_foe])
        self.assertFalse(
            Foe.objects.homebrew(plot=self.campaign_plot, secrets=True).exists()
        )
        # Only NPCs of a master use its lore.
        self.assertEqual(lore_plot_of(self.npc), self.master)
        self.assertIsNone(lore_plot_of(self.campaign_npc))
        self.assertIsNone(lore_plot_of(self.hero))
        self.assertIsNone(lore_plot_of(None))
        # The master's lore lists every lore model in homebrew tab order.
        lore = self.master.lore()
        self.assertEqual(list(lore)[:2], [Item, Weapon])
        self.assertLess(list(lore).index(Foe), list(lore).index(FoeAction))
        self.assertNotIn(Plot, lore)
        self.assertEqual(list(lore[Item]), [self.lore_item])
        self.assertEqual(list(lore[Foe]), [self.lore_foe])
        self.assertFalse(lore[Quirk].exists())
        self.assertFalse(
            any(queryset.exists() for queryset in self.campaign_plot.lore().values())
        )

        # Even lore that also names a campaign or character stays the master's.
        Foe.objects.filter(pk=self.lore_foe.pk).update(
            homebrew_campaign=self.other_campaign, homebrew_character=self.hero
        )
        self.assertEqual(
            list(Foe.objects.homebrew(campaign=self.other_campaign)),
            [self.campaign_foe],
        )
        self.assertEqual(
            list(Foe.objects.homebrew(character=self.hero, secrets=True)),
            [self.hero_foe],
        )
        self.assertNotIn(
            self.lore_foe,
            Foe.objects.filter(own_homebrew_q(self.hero, self.other_campaign)),
        )

        # Deleting the master deletes its lore, and only its lore.
        self.master.delete_with_content()
        self.assertFalse(Foe.objects.filter(pk=self.lore_foe.pk).exists())
        self.assertFalse(Item.objects.filter(pk=self.lore_item.pk).exists())
        self.assertTrue(Foe.objects.filter(pk=self.other_lore_foe.pk).exists())
        self.assertTrue(Foe.objects.filter(pk=self.campaign_foe.pk).exists())

    def test_lore_is_foreign_to_everyone_but_its_master(self):
        foes = Foe.objects.all()

        self.assertCountEqual(
            exclude_foreign_homebrew(foes, self.hero, self.other_campaign),
            [self.canon_foe, self.campaign_foe, self.hero_foe],
        )
        self.assertCountEqual(
            exclude_foreign_homebrew(foes, self.npc, plot=self.master),
            [self.canon_foe, self.npc_foe, self.lore_foe],
        )
        self.assertNotIn(self.lore_foe, foes.without_homebrew())
        self.assertNotIn(self.lore_foe, exclude_homebrew(foes))
        # Models without lore pass through.
        self.assertIn(
            self.master,
            exclude_foreign_homebrew(Plot.objects.all(), plot=self.master),
        )
        self.assertFalse(has_lore(Plot))
        self.assertTrue(has_lore(Foe))

        # Promoting lore makes it canon.
        with patch("apps.homebrew.canon.translate_to_english", return_value={}):
            promote([self.lore_foe], extensions=[self.world], user=self.user)
        self.lore_foe.refresh_from_db()
        self.assertFalse(self.lore_foe.is_homebrew)
        self.assertIsNone(self.lore_foe.homebrew_plot)
        self.assertIn(self.world, self.lore_foe.extensions.all())


class PlayerVisibilityTests(TestCase):
    """Which campaign homebrew players see (``apps.homebrew.visibility``)."""

    @classmethod
    def setUpTestData(cls):
        cls.gm = User.objects.create_user("visibility-gm")
        cls.player = User.objects.create_user("visibility-player")
        epoch = Extension.objects.create(
            name_de="Epoch", identifier="visibility-epoch", type="e"
        )
        world = Extension.objects.create(
            name_de="World", identifier="visibility-world", type="w"
        )
        currency = CurrencyMap.objects.create(name="Coins")

        def campaign(name):
            return Campaign.objects.create(
                name=name,
                created_by=cls.gm,
                world_extension=world,
                epoch_extension=epoch,
                currency_map=currency,
            )

        cls.campaign = campaign("Visible campaign")
        cls.other = campaign("Other campaign")
        plot = cls.campaign.get_or_create_plot()
        cls.master = Plot.objects.create(
            name="Master",
            player_abstract="",
            gm_description="",
            epoch_extension=epoch,
            world_extension=world,
            created_by=cls.gm,
        )
        character_fields = {
            "pronoun": Pronoun.objects.create(nominative_de="they", dative_de="them"),
            "lineage": Lineage.objects.create(name_de="Mensch"),
            "currency_map": currency,
        }
        cls.hero = Character.objects.create(
            name="Hero",
            campaign=cls.campaign,
            created_by=cls.player,
            **character_fields,
        )
        npc = Character.objects.create(
            name="Innkeeper", plot=plot, created_by=cls.gm, **character_fields
        )

        item_type = ItemType.objects.create(name_de="Werkzeug")
        foe_type = FoeType.objects.create(name_de="Geister")

        def item(name, **fields):
            fields.setdefault("is_homebrew", True)
            fields.setdefault("homebrew_campaign", cls.campaign)
            return Item.objects.create(
                name_de=name, type=item_type, weight=1, price=1, **fields
            )

        def foe(name, **fields):
            fields.setdefault("homebrew_campaign", cls.campaign)
            fields.setdefault("visible_to_players", False)
            return Foe.objects.create(
                name_de=name, type=foe_type, is_homebrew=True, **fields
            )

        lore = make_lore(item("Moorlaterne", homebrew_campaign=None), cls.master)
        cls.items = {
            "hand-made, visible": item("Seil"),
            "hand-made, hidden": item("Karte", visible_to_players=False),
            "adopted copy": item("Laterne", copied_from=lore, visible_to_players=False),
            "adopted copy, shown": item("Fackel", copied_from=lore),
            "held by a player character": item("Dolch", visible_to_players=False),
            "held only by an NPC": item("Krug", visible_to_players=False),
            "player-brewed": item(
                "Amulett", homebrew_character=cls.hero, visible_to_players=False
            ),
            # The game master brews for NPCs from their sheets.
            "an NPC's, shown": item("Schürze", homebrew_character=npc),
            "an NPC's, hidden and held by it": item(
                "Schlüssel", homebrew_character=npc, visible_to_players=False
            ),
            "canon": item("Kerze", is_homebrew=False, homebrew_campaign=None),
            "another campaign's": item("Truhe", homebrew_campaign=cls.other),
            "plot lore": lore,
        }
        cls.hero.characteritem_set.create(item=cls.items["held by a player character"])
        npc.characteritem_set.create(item=cls.items["held only by an NPC"])
        npc.characteritem_set.create(item=cls.items["an NPC's, hidden and held by it"])

        hidden_scene = PlotElement.objects.create(plot=plot, name="Hidden scene")
        shown_scene = PlotElement.objects.create(
            plot=plot, name="Shown scene", is_visible=True
        )
        cls.foes = {
            "with a visible link on a hidden scene": foe("Moorgeist"),
            "with hidden links only": foe("Irrlicht"),
            "held by a player character": foe("Hund"),
            # Campaign.clone: the clone's plot links the source campaign's foes.
            "another campaign's, linked visibly": foe(
                "Golem", homebrew_campaign=cls.other, visible_to_players=True
            ),
        }
        PlotElementFoe.objects.create(
            plotelement=hidden_scene,
            foe=cls.foes["with a visible link on a hidden scene"],
            is_visible=True,
        )
        for scene in (hidden_scene, shown_scene):
            PlotElementFoe.objects.create(
                plotelement=scene, foe=cls.foes["with hidden links only"]
            )
        PlotElementFoe.objects.create(
            plotelement=shown_scene,
            foe=cls.foes["another campaign's, linked visibly"],
            is_visible=True,
        )
        cls.hero.characterfoe_set.create(foe=cls.foes["held by a player character"])

    def test_players_see_shown_player_brewed_revealed_and_held_homebrew(self):
        expected = {
            (Item, "hand-made, visible"): ShownBecause.FLAG,
            (Item, "hand-made, hidden"): None,
            (Item, "adopted copy"): None,
            (Item, "adopted copy, shown"): ShownBecause.FLAG,
            (Item, "held by a player character"): ShownBecause.HELD,
            (Item, "held only by an NPC"): None,
            (Item, "player-brewed"): ShownBecause.PLAYER_BREWED,
            (Item, "an NPC's, shown"): ShownBecause.FLAG,
            (Item, "an NPC's, hidden and held by it"): None,
            (Item, "canon"): ShownBecause.CANON,
            (Item, "another campaign's"): None,
            (Item, "plot lore"): None,
            (Foe, "with a visible link on a hidden scene"): ShownBecause.SCENE,
            (Foe, "with hidden links only"): None,
            (Foe, "held by a player character"): ShownBecause.HELD,
            (Foe, "another campaign's, linked visibly"): None,
        }
        objects = {Item: self.items, Foe: self.foes}
        for model in (Item, Foe):
            shown = set(model.objects.shown_to_players(self.campaign))
            seen = set(model.objects.homebrew(campaign=self.campaign, secrets=False))
            # The game master's listing says why, in the same one query.
            with self.assertNumQueries(1):
                annotated = {
                    obj.pk: obj
                    for obj in model.objects.all().with_player_visibility(self.campaign)
                }
                reasons = {
                    pk: obj.shown_to_players_because(self.campaign)
                    for pk, obj in annotated.items()
                }
            for (expected_model, case), reason in expected.items():
                if expected_model is not model:
                    continue
                obj = objects[model][case]
                with self.subTest(model=model.__name__, case=case):
                    self.assertEqual(obj in shown, reason is not None)
                    self.assertEqual(
                        obj in seen, reason is not None and obj.is_homebrew
                    )
                    self.assertEqual(annotated[obj.pk].shown_because, reason)
                    self.assertEqual(
                        annotated[obj.pk].shown_to_players, reason is not None
                    )
                    self.assertEqual(reasons[obj.pk], reason)
                    # Fresh, and with the brewing character loaded.
                    for loaded in (
                        model.objects.get(pk=obj.pk),
                        model.objects.select_related("homebrew_character").get(
                            pk=obj.pk
                        ),
                    ):
                        self.assertEqual(
                            loaded.shown_to_players_because(self.campaign), reason
                        )
                        self.assertEqual(
                            loaded.is_shown_to_players(self.campaign),
                            reason is not None,
                        )

        foe = Foe.objects.with_player_visibility(self.campaign).get(
            pk=self.foes["with a visible link on a hidden scene"].pk
        )
        self.assertTrue(foe.revealed_in_scene)
        self.assertFalse(foe.held_by_player_character)
        # Showing it keeps the flag first; hiding the link hides it again.
        Foe.objects.filter(pk=foe.pk).update(visible_to_players=True)
        self.assertEqual(
            Foe.objects.get(pk=foe.pk).shown_to_players_because(self.campaign),
            ShownBecause.FLAG,
        )
        Foe.objects.filter(pk=foe.pk).update(visible_to_players=False)
        PlotElementFoe.objects.filter(foe=foe).update(is_visible=False)
        self.assertFalse(Foe.objects.get(pk=foe.pk).is_shown_to_players(self.campaign))

        # Listing what players see is one query, however many objects.
        with self.assertNumQueries(1):
            list(Item.objects.homebrew(campaign=self.campaign, secrets=False))

    def test_only_the_game_master_sees_the_campaigns_secrets(self):
        everything = set(Item.objects.homebrew(campaign=self.campaign, secrets=True))
        shown = set(Item.objects.homebrew(campaign=self.campaign, secrets=False))
        self.assertLess(shown, everything)
        # The default is the safe one: a caller that forgets to choose gets
        # what players see, and a character's or master's homebrew alone
        # needs an explicit secrets=True.
        self.assertEqual(set(Item.objects.homebrew(campaign=self.campaign)), shown)
        with self.assertRaises(ValueError):
            Item.objects.homebrew(character=self.hero)
        self.assertEqual(
            set(Item.objects.homebrew_with_secrets(self.campaign)), everything
        )
        factory = RequestFactory()
        viewers = {
            "game master": ({"user": self.gm}, everything),
            "game master's player preview": (
                {"user": self.gm, "as_player": True},
                shown,
            ),
            "player": ({"user": self.player}, shown),
            "visitor": ({"user": AnonymousUser()}, shown),
            "nobody": ({}, shown),
        }
        for name, (viewer, expected) in viewers.items():
            with self.subTest(viewer=name):
                self.assertEqual(
                    set(Item.objects.homebrew_seen_by(self.campaign, **viewer)),
                    expected,
                )
        for query, expected in (("", True), ("?as_player=1", False)):
            with self.subTest(request=query):
                request = factory.get(f"/{query}")
                request.user = self.gm
                self.assertEqual(
                    sees_campaign_secrets(self.campaign, request=request), expected
                )
                request.user = self.player
                self.assertFalse(sees_campaign_secrets(self.campaign, request=request))

        # Without a campaign, or with a user and a request, nothing is
        # decided: the caller made a mistake, and no listing widens.
        mistakes = {
            "shown_to_players": lambda: Item.objects.shown_to_players(None),
            "with_player_visibility": lambda: Item.objects.with_player_visibility(None),
            "homebrew_seen_by": lambda: Item.objects.homebrew_seen_by(None, self.gm),
            "homebrew without a campaign": lambda: Item.objects.homebrew(
                character=self.hero, secrets=False
            ),
            "is_shown_to_players": lambda: self.items[
                "hand-made, hidden"
            ].is_shown_to_players(None),
            "user and request": lambda: sees_campaign_secrets(
                self.campaign, self.gm, request=request
            ),
        }
        for name, mistake in mistakes.items():
            with self.subTest(mistake=name), self.assertRaises(ValueError):
                mistake()
