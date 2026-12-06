"""The campaign's rolls as Taflor's roll log (T29): stored entries, history
pages and old rolls in the entry shape."""

from django.contrib.auth.models import User
from django.test import TestCase

from apps.campaigns.models import Campaign, Roll
from apps.table_phasesix import dice, roll_log


def table_entry(**fields):
    """A log entry as Taflor's core hands it to ``RollLog.record``."""
    return {
        "roll_id": "4f1c0ffee",
        "at": 1765000000000,
        "roller": "Runner",
        "actor": {"provider": "phasesix", "kind": "character", "id": "1"},
        "color_user_id": 7,
        "by_user_id": 7,
        "header": "Shooting",
        "description": "",
        "roll_string": "3d6+1",
        "modifier": 1,
        "total": 19,
        "classes": ["crit", "success"],
        "dice": [
            {"value": 6, "sides": 6, "exploded": True},
            {"value": 5, "sides": 6, "exploded": False},
            {"value": 4, "sides": 6, "exploded": False},
            {"value": 2, "sides": 6, "exploded": False},
        ],
        "ext": {"phasesix": {"minimum": 4, "can_crit": True}},
        "hidden": True,
        **fields,
    }


class CampaignRollLogTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        from apps.armory.models import CurrencyMap
        from apps.characters.models import Character, Pronoun
        from apps.rules.models import Extension, Lineage

        cls.gm = User.objects.create_user("log-gm")
        cls.player = User.objects.create_user("log-player")
        currency = CurrencyMap.objects.create(name="Coins")
        cls.campaign = Campaign.objects.create(
            name="Log campaign",
            created_by=cls.gm,
            world_extension=Extension.objects.create(
                name_de="World", identifier="log-world", type="w"
            ),
            epoch_extension=Extension.objects.create(
                name_de="Epoch", identifier="log-epoch", type="e"
            ),
            currency_map=currency,
        )
        cls.other = Campaign.objects.create(
            name="Other campaign",
            created_by=cls.gm,
            world_extension=cls.campaign.world_extension,
            epoch_extension=cls.campaign.epoch_extension,
            currency_map=currency,
        )
        cls.character = Character.objects.create(
            name="Runner",
            created_by=cls.player,
            campaign=cls.campaign,
            lineage=Lineage.objects.create(name_de="Human"),
            pronoun=Pronoun.objects.create(
                nominative_de="they",
                dative_de="them",
                possessive_de="their",
                copula_verb_de="are",
            ),
            currency_map=currency,
        )

    def setUp(self):
        self.log = roll_log.CampaignRollLog(self.campaign)

    def record(self, entry=None, visibility="all"):
        return self.log.record(
            None, None, self.gm, None, None, visibility, entry or table_entry()
        )

    def test_record_keeps_the_entry_and_fills_the_columns(self):
        entry = table_entry()
        roll = self.record(entry)
        roll.refresh_from_db()
        self.assertEqual(roll.entry, entry)
        self.assertEqual(roll.campaign, self.campaign)
        self.assertEqual(roll.get_dice_list(), [11, 4, 2])
        self.assertEqual(roll.get_sum(), 18)
        self.assertEqual(roll.minimum_roll, 4)
        self.assertTrue(roll.can_crit)
        self.assertEqual((roll.crit_count, roll.successes_count), (1, 2))
        self.assertEqual((roll.header, roll.roll_string), ("Shooting", "3d6+1"))

        long = self.record(
            table_entry(header="x" * 300, roll_string="9" * 40, modifier=None, ext={})
        )
        self.assertEqual(len(long.header), 120)
        self.assertEqual(len(long.roll_string), 20)
        self.assertEqual((long.modifier, long.minimum_roll), (0, dice.DEFAULT_MINIMUM))

    def test_only_open_rolls_are_logged(self):
        self.assertIsNone(self.record(visibility="gm"))
        self.assertFalse(Roll.objects.exists())

    def test_history_is_newest_first_in_pages_with_a_cursor(self):
        rolls = [self.record(table_entry(roll_id=f"r{n}")) for n in range(5)]
        Roll.objects.create(campaign=self.other, results_csv="3")
        first = self.log.history(None, self.player, None, 2)
        self.assertEqual([e["roll_id"] for e in first["records"]], ["r4", "r3"])
        self.assertEqual(first["cursor"], str(rolls[3].pk))
        # A new roll does not shift the older pages.
        self.record(table_entry(roll_id="r5"))
        second = self.log.history(None, self.player, first["cursor"], 2)
        self.assertEqual([e["roll_id"] for e in second["records"]], ["r2", "r1"])
        last = self.log.history(None, self.gm, second["cursor"], 2)
        self.assertEqual([e["roll_id"] for e in last["records"]], ["r0"])
        self.assertIsNone(last["cursor"])
        # The stored entry comes back unchanged. The core shapes it per reader.
        self.assertEqual(last["records"][0], table_entry(roll_id="r0"))

    def test_old_rolls_map_to_the_entry_shape_without_roller_or_actor(self):
        old = Roll.objects.create(
            campaign=self.campaign,
            character=self.character,
            header="Shooting",
            description="Pistol",
            roll_string="3d6+1",
            results_csv="17,11,3",
            modifier=1,
            minimum_roll=5,
        )
        burst = Roll.objects.create(
            campaign=self.campaign,
            roll_string="2d6",
            results_csv="11,2",
            can_crit=False,
        )
        d20 = Roll.objects.create(
            campaign=self.campaign, roll_string="1d20", results_csv="17"
        )
        entries = {
            e["roll_id"]: e
            for e in self.log.history(None, self.player, None, 10)["records"]
        }
        self.assertEqual(
            entries[f"phasesix-{old.pk}"],
            {
                "roll_id": f"phasesix-{old.pk}",
                "at": int(old.created_at.timestamp() * 1000),
                "roller": None,
                "actor": None,
                "color_user_id": self.player.pk,
                "by_user_id": None,
                "header": "Shooting",
                "description": "Pistol",
                "roll_string": "3d6+1",
                "modifier": 1,
                "total": 32,
                "classes": ["megacrit", "crit", "success"],
                "dice": [
                    {"value": 6, "sides": 6, "exploded": True},
                    {"value": 6, "sides": 6, "exploded": True},
                    {"value": 5, "sides": 6, "exploded": False},
                    {"value": 6, "sides": 6, "exploded": True},
                    {"value": 5, "sides": 6, "exploded": False},
                    {"value": 3, "sides": 6, "exploded": False},
                ],
                "ext": {"phasesix": {"minimum": 5, "can_crit": True}},
            },
        )
        burst_entry = entries[f"phasesix-{burst.pk}"]
        self.assertEqual(burst_entry["classes"], ["success"])
        self.assertEqual(
            burst_entry["ext"], {"phasesix": {"minimum": 5, "can_crit": False}}
        )
        self.assertIsNone(burst_entry["color_user_id"])
        d20_entry = entries[f"phasesix-{d20.pk}"]
        self.assertEqual(
            d20_entry["dice"], [{"value": 17, "sides": 20, "exploded": False}]
        )
        self.assertEqual(d20_entry["classes"], ["success"])
