"""The ``phasesix`` dice system's rules (Taflor S4-E7/E7b)."""

from unittest import mock

from django.contrib.auth.models import User
from django.test import SimpleTestCase, TestCase
from django.utils import translation

from apps.characters.models import Character, CharacterFoe
from apps.rules.models import Foe, FoeType
from apps.table_phasesix import dice


class ScriptedRng:
    """Draws the given numbers in order, then 1s."""

    def __init__(self, *draws):
        self.draws = list(draws)
        self.sides = []

    def randint(self, low, high):
        self.sides.append(high)
        return self.draws.pop(0) if self.draws else 1


class ParseTests(SimpleTestCase):
    def test_reads_dice_sides_and_modifier(self):
        for expression, plan in (
            ("3d6+1", dice.RollPlan(3, 6, 1)),
            ("d6", dice.RollPlan(1, 6, 0)),
            (" 2 D6 - 2 ", dice.RollPlan(2, 6, -2)),
            ("4d10", dice.RollPlan(4, 10, 0)),
            # An attribute of 0 rolls no die, as on the sheet.
            ("0d6", dice.RollPlan(0, 6, 0)),
            ("100d6", dice.RollPlan(100, 6, 0)),
        ):
            with self.subTest(expression=expression):
                self.assertEqual(dice.parse(expression), plan)
        self.assertEqual(dice.RollPlan(2, 6, -2).expression, "2d6-2")
        self.assertEqual(dice.RollPlan(4, 10).expression, "4d10")

    def test_refuses_what_it_cannot_roll(self):
        for expression in ("", "abc", "101d6", "3d1", "3d6*2", None, 3):
            with self.subTest(expression=expression), self.assertRaises(ValueError):
                dice.parse(expression)


class EvaluateTests(SimpleTestCase):
    def test_faces_in_throw_order_with_exploded_sixes_and_classes(self):
        # Die 1: 6, 6, 5 = 17, die 2: 3, die 3: 6, 5 = 11, in throw order.
        rng = ScriptedRng(6, 6, 5, 3, 6, 5)
        result = dice.evaluate(dice.parse("3d6+2"), {}, rng)
        self.assertEqual(
            [(face["value"], face["exploded"]) for face in result["dice"]],
            [(6, True), (6, True), (5, False), (3, False), (6, True), (5, False)],
        )
        self.assertTrue(all(face["sides"] == 6 for face in result["dice"]))
        self.assertEqual(dice.die_values(result["dice"]), [17, 3, 11])
        self.assertEqual(result["total"], 33)
        self.assertEqual(result["detail"], {"modifier": 2})
        self.assertEqual(result["expression"], "3d6+2")
        self.assertEqual(result["classes"], ["megacrit", "crit", "success"])
        self.assertEqual(result["ext"], {"phasesix": {"minimum": 5, "can_crit": True}})

    def test_minimum_and_crit_rule_come_from_the_context(self):
        cases = (
            # (context, sides, draws, classes, ext)
            ({}, 6, (4, 2), ["fail"], {"minimum": 5, "can_crit": True}),
            ({"minimum": 4}, 6, (4, 2), ["success"], {"minimum": 4, "can_crit": True}),
            # Burst fire: an 11 is a plain success.
            (
                {"can_crit": False},
                6,
                (6, 5, 1),
                ["success"],
                {"minimum": 5, "can_crit": False},
            ),
            # Only a D6 explodes and crits: a d20's 17 is a success.
            ({}, 20, (17, 2), ["success"], {"minimum": 5, "can_crit": False}),
            # A bad minimum falls back to the default.
            (
                {"minimum": True},
                6,
                (5, 1),
                ["success"],
                {"minimum": 5, "can_crit": True},
            ),
            # A minimum below 1 stays "every die succeeds".
            ({"minimum": 0}, 6, (1, 1), ["success"], {"minimum": 1, "can_crit": True}),
        )
        for context, sides, draws, classes, ext in cases:
            with self.subTest(context=context, sides=sides):
                result = dice.evaluate(
                    dice.RollPlan(2, sides), context, ScriptedRng(*draws)
                )
                self.assertEqual(result["classes"], classes)
                self.assertEqual(result["ext"], {"phasesix": ext})
        d20 = dice.evaluate(dice.RollPlan(1, 20), {}, ScriptedRng(20))
        self.assertEqual(d20["dice"], [{"value": 20, "sides": 20, "exploded": False}])

    def test_the_sender_may_rule_out_crits_but_never_choose_the_minimum(self):
        actor = {"provider": "phasesix", "kind": "character", "id": "7"}
        cases = (
            # (sent context, actor, checked context)
            ({}, None, {"minimum": 5}),
            (None, None, {"minimum": 5}),
            ({"minimum": 1}, None, {"minimum": 5}),
            ({"can_crit": True}, None, {"minimum": 5}),
            ({"can_crit": "false"}, None, {"minimum": 5}),
            ({"can_crit": False}, None, {"minimum": 5, "can_crit": False}),
            # A key "taflor" is the server's: Taflor drops the sender's.
            ({"taflor": {"actor": actor, "token": "3"}}, actor, {"minimum": 5}),
            ({"taflor": {"actor": None, "token": None}}, None, {"minimum": 5}),
            ({"taflor": "forged"}, None, {"minimum": 5}),
        )
        for context, expected_actor, checked in cases:
            with self.subTest(context=context):
                self.assertEqual(dice.context_actor(context), expected_actor)
                self.assertEqual(dice.roll_context(context), checked)
        self.assertEqual(
            dice.roll_context({"minimum": 1, "can_crit": False}, 7),
            {"minimum": 7, "can_crit": False},
        )

    def test_a_chain_of_sixes_ends(self):
        result = dice.evaluate(dice.RollPlan(1, 6), {}, ScriptedRng(*[6] * 100))
        self.assertEqual(len(result["dice"]), dice.MAX_CHAIN + 1)
        self.assertFalse(result["dice"][-1]["exploded"])
        self.assertEqual(len(dice.die_values(result["dice"])), 1)

    def test_a_stored_sum_splits_back_into_its_throws(self):
        for value, sides, chain in (
            (11, 6, [6, 5]),
            (17, 6, [6, 6, 5]),
            (4, 6, [4]),
            (12, 6, [12]),
            (11, 12, [11]),
        ):
            with self.subTest(value=value, sides=sides):
                self.assertEqual(dice.die_chain(value, sides), chain)
                self.assertEqual(
                    dice.die_values(dice.faces(dice.die_chain(value, sides), sides)),
                    [value],
                )


class InitiativeTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        from apps.armory.models import CurrencyMap
        from apps.characters.models import Pronoun
        from apps.rules.models import Lineage

        cls.character = Character.objects.create(
            name="Runner",
            created_by=User.objects.create_user("initiative-player"),
            lineage=Lineage.objects.create(name_de="Human"),
            pronoun=Pronoun.objects.create(
                nominative_de="they",
                dative_de="them",
                possessive_de="their",
                copula_verb_de="are",
            ),
            currency_map=CurrencyMap.objects.create(name="Coins"),
        )
        cls.foe = Foe.objects.create(
            name_en="Wolf", type=FoeType.objects.create(name_en="Beast"), dexterity=3
        )
        cls.pet = CharacterFoe(character=cls.character, foe=cls.foe)

    @translation.override("en")
    def test_characters_roll_quickness_foes_and_pets_dexterity(self):
        attributes = {"quickness": 4, "deftness": 2}
        with mock.patch.object(
            Character, "get_attribute_value", side_effect=attributes.__getitem__
        ):
            self.assertEqual(
                dice.initiative(self.character),
                {
                    "expression": "4d6",
                    "tiebreak": (4, 2),
                    "label": "Initiative (*Quickness*d6)",
                },
            )
        dexterity = {
            "expression": "3d6",
            "tiebreak": (3, 3),
            "label": "Initiative (*Dexterity*d6)",
        }
        self.assertEqual(dice.initiative(self.foe), dexterity)
        self.assertEqual(dice.initiative(self.pet), dexterity)

    def test_one_die_without_the_attribute_and_by_hand_with_real_dice(self):
        # The character has no attribute rows: one die, as the old table rolled.
        self.assertEqual(dice.initiative(self.character)["expression"], "1d6")
        self.foe.dexterity = 0
        self.assertEqual(dice.initiative(self.foe)["expression"], "1d6")
        self.assertEqual(
            dice.initiative(self.foe, roll_on_site=False), {"manual": True}
        )
        self.assertIsNone(dice.initiative(None))
