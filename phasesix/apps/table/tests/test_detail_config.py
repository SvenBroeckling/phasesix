from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from apps.armory.models import CurrencyMap
from apps.campaigns.models import Campaign
from apps.characters.models import Character, Pronoun
from apps.rules.models import Extension, Lineage
from apps.table.models import Table


class TableDetailConfigPlayersTest(TestCase):
    """The detail page's ``players`` list feeds the GM's "controlled by" choices."""

    @classmethod
    def setUpTestData(cls):
        cls.gm = User.objects.create_user("gm")
        cls.anna = User.objects.create_user("anna")
        cls.bert = User.objects.create_user("bert")
        cls.npc_owner = User.objects.create_user("npc-owner")
        cls.outsider = User.objects.create_user("outsider")
        cls.currency = CurrencyMap.objects.create(name="Coins")
        cls.campaign = cls.create_campaign("Sunken Crypt")
        other_campaign = cls.create_campaign("Elsewhere")
        cls.pronoun = Pronoun.objects.create(
            nominative_de="sie",
            dative_de="ihr",
            possessive_de="ihr",
            copula_verb_de="ist",
        )
        cls.lineage = Lineage.objects.create(name_de="Mensch")

        cls.character(cls.anna, "Zed", campaign=cls.campaign)
        cls.character(cls.anna, "Abel", campaign=cls.campaign)
        cls.character(cls.bert, "Wren", campaign=cls.campaign)
        # The GM's own character, an NPC and a PC in another campaign are not players here.
        cls.character(cls.gm, "GM pet", campaign=cls.campaign)
        cls.character(cls.npc_owner, "Ferryman", plot=cls.campaign.get_or_create_plot())
        cls.character(cls.outsider, "Stranger", campaign=other_campaign)
        cls.table = Table.objects.create(campaign=cls.campaign, name="Crypt")

    @classmethod
    def create_campaign(cls, name):
        return Campaign.objects.create(
            name=name,
            created_by=cls.gm,
            world_extension=Extension.objects.create(
                name_de=f"World {name}", identifier=f"world-{name}", type="w"
            ),
            epoch_extension=Extension.objects.create(
                name_de=f"Epoch {name}", identifier=f"epoch-{name}", type="e"
            ),
            currency_map=cls.currency,
        )

    @classmethod
    def character(cls, user, name, **campaigns):
        return Character.objects.create(
            name=name,
            created_by=user,
            lineage=cls.lineage,
            pronoun=cls.pronoun,
            currency_map=cls.currency,
            **campaigns,
        )

    def config_for(self, user):
        self.client.force_login(user)
        response = self.client.get(
            reverse("table:detail", kwargs={"pk": self.table.pk})
        )
        self.assertEqual(response.status_code, 200)
        # No brand world on this domain: the PhaseSix look (brand mapping: test_sandbox).
        self.assertEqual(response.context["table_brand"], "phasesix")
        return response.context["config"]

    def test_players_are_pc_owners_grouped_without_gm_and_npc_owners(self):
        config = self.config_for(self.gm)
        self.assertEqual(
            config["players"],
            [
                {"user_id": self.anna.pk, "name": "anna (Abel, Zed)"},
                {"user_id": self.bert.pk, "name": "bert (Wren)"},
            ],
        )
        self.assertIn("status.open", config["labels"])
        self.assertIs(config["debug"], False)
        # Players get the same list.
        self.assertEqual(self.config_for(self.bert)["players"], config["players"])
        self.assertEqual(config["gm_user_ids"], [self.gm.pk])
