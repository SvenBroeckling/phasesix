from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase, tag

BEFORE = "0011_prop_credits"
AFTER = "0014_remove_tableobject_campaign_foe"
CAMPAIGNS = "0035_remove_scene_and_handout"


@tag("slow")
class FoeTokenMigrationTests(TransactionTestCase):
    """Migrations 0012-0014: foe tokens keep the foe and health of their CampaignFoe."""

    def migrate(self, table_migration):
        """Migrate the table app to ``table_migration``, campaigns to the last state
        with CampaignFoe and every other app to its latest."""
        executor = MigrationExecutor(connection)
        pinned = {"table": table_migration, "campaigns": CAMPAIGNS}
        targets = [
            (app, pinned.get(app, migration))
            for app, migration in executor.loader.graph.leaf_nodes()
        ]
        executor.migrate(targets)
        return executor.loader.project_state(targets).apps

    def setUp(self):
        latest = MigrationExecutor(connection).loader.graph.leaf_nodes()
        self.addCleanup(lambda: MigrationExecutor(connection).migrate(latest))
        old = self.migrate(BEFORE)

        def create(app, model_name, **fields):
            return old.get_model(app, model_name).objects.create(**fields)

        owner = create("auth", "User", username="migration-gm")
        campaign = create(
            "campaigns",
            "Campaign",
            name="Crypt",
            created_by=owner,
            world_extension=create(
                "rules", "Extension", name_de="World", identifier="m-world", type="w"
            ),
            epoch_extension=create(
                "rules", "Extension", name_de="Epoch", identifier="m-epoch", type="e"
            ),
            currency_map=create("armory", "CurrencyMap", name="Coins"),
        )
        self.foe_id = create(
            "rules",
            "Foe",
            name_de="Ghul",
            slug="m-ghul",
            health=14,
            type=create("rules", "FoeType", name_de="Untot"),
        ).pk
        campaign_foe = create(
            "campaigns", "CampaignFoe", campaign=campaign, foe_id=self.foe_id, health=3
        )
        table = create("table", "Table", campaign=campaign, name="Crypt")
        self.foe_token_id = create(
            "table",
            "TableObject",
            table=table,
            kind="token",
            campaign_foe=campaign_foe,
            data={"shape": "square", "health": {"value": 9, "max": 14}},
        ).pk
        self.note_id = create("table", "TableObject", table=table, kind="note").pk
        self.campaign_id = campaign.pk

    def test_foe_tokens_take_over_foe_and_health(self):
        new = self.migrate(AFTER)
        TableObject = new.get_model("table", "TableObject")

        token = TableObject.objects.get(pk=self.foe_token_id)
        self.assertEqual(token.foe_id, self.foe_id)
        self.assertEqual(
            token.data, {"shape": "square", "health": {"value": 3, "max": 14}}
        )
        self.assertIsNone(TableObject.objects.get(pk=self.note_id).foe_id)
        self.assertNotIn(
            "campaign_foe", {f.name for f in TableObject._meta.get_fields()}
        )

    def test_backwards_gives_each_foe_token_a_campaign_foe(self):
        TableObject = self.migrate(AFTER).get_model("table", "TableObject")
        TableObject.objects.filter(pk=self.foe_token_id).update(
            data={"health": {"value": 5, "max": 14}}
        )

        old = self.migrate(BEFORE)

        token = old.get_model("table", "TableObject").objects.get(pk=self.foe_token_id)
        self.assertEqual(token.campaign_foe.campaign_id, self.campaign_id)
        self.assertEqual(token.campaign_foe.foe_id, self.foe_id)
        self.assertEqual(token.campaign_foe.health, 5)
        self.assertIsNone(
            old.get_model("table", "TableObject")
            .objects.get(pk=self.note_id)
            .campaign_foe_id
        )
