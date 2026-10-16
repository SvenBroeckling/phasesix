from unittest import mock

from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext

from apps.campaigns.models import CampaignFoe
from apps.characters.models import Character
from apps.rules.models import Foe, FoeType
from apps.table import signals
from apps.table.models import Table, TableObject
from apps.table.tests.utils import create_table_world


class TokenHealthSyncTests(TestCase):
    """Token health follows the linked character and campaign foe."""

    def setUp(self):
        create_table_world(self)
        self.character.lineage.base_max_health = 8
        self.character.lineage.save()
        self.character.health = 6
        self.character.save()
        foe = Foe.objects.create(
            name_en="Wolf",
            name_de="Wolf",
            health=6,
            type=FoeType.objects.create(name_en="Beasts"),
        )
        self.campaign_foe = CampaignFoe.objects.create(
            campaign=self.campaign, foe=foe, health=4
        )
        self.token = self.add_token(character=self.character)
        self.character = Character.objects.get(pk=self.character.pk)

    def add_token(self, table=None, hidden=False, health=None, **links):
        return TableObject.objects.create(
            table=table or self.table,
            kind=TableObject.KIND_TOKEN,
            hidden=hidden,
            data={"shape": "round", "health": health or {"value": 6, "max": 8}},
            **links,
        )

    def committed(self, change):
        """Run ``change``, commit, and return the sent ``(group, message)``s."""
        with (
            mock.patch("apps.table.protocol.group_send") as group_send,
            self.captureOnCommitCallbacks(execute=True),
        ):
            change()
        return [(c.args[0], c.args[1]) for c in group_send.call_args_list]

    def test_character_damage_updates_and_broadcasts_the_token(self):
        sent = self.committed(lambda: self.character.modify_health("wound"))
        self.token.refresh_from_db()
        self.assertEqual(self.token.data["health"], {"value": 5, "max": 8})
        self.assertEqual(self.token.data["shape"], "round")
        self.assertEqual(
            [group for group, _message in sent],
            [self.table.gm_group, self.table.players_group],
        )
        for _group, message in sent:
            self.assertEqual(message["type"], "object.upserted")
            self.assertEqual(message["object"]["id"], str(self.token.pk))
            self.assertEqual(
                message["object"]["data"]["health"], {"value": 5, "max": 8}
            )

    def test_tokens_on_every_table_follow(self):
        other_table = Table.objects.create(campaign=self.campaign, name="Harbour")
        other_token = self.add_token(table=other_table, character=self.character)
        sent = self.committed(lambda: self.character.modify_health("heal"))
        for token in (self.token, other_token):
            token.refresh_from_db()
            self.assertEqual(token.data["health"], {"value": 7, "max": 8})
        self.assertEqual(
            {group for group, _message in sent},
            {
                self.table.gm_group,
                self.table.players_group,
                other_table.gm_group,
                other_table.players_group,
            },
        )

    def test_hidden_token_reaches_the_gm_only(self):
        self.token.hidden = True
        self.token.save()
        sent = self.committed(lambda: self.character.modify_health("wound"))
        self.assertEqual(len(sent), 1)
        group, message = sent[0]
        self.assertEqual(group, self.table.gm_group)
        self.assertEqual(message["type"], "object.upserted")
        self.assertEqual(message["object"]["data"]["health"]["value"], 5)

    def test_foe_health_updates_its_token(self):
        foe_token = self.add_token(
            campaign_foe=self.campaign_foe, health={"value": 4, "max": 6}
        )
        campaign_foe = CampaignFoe.objects.get(pk=self.campaign_foe.pk)
        campaign_foe.health = 1

        sent = self.committed(campaign_foe.save)

        foe_token.refresh_from_db()
        self.assertEqual(foe_token.data["health"], {"value": 1, "max": 6})
        self.assertEqual(
            [message["object"]["id"] for _group, message in sent],
            [str(foe_token.pk)] * 2,
        )
        # The character's token is not touched.
        self.token.refresh_from_db()
        self.assertEqual(self.token.data["health"], {"value": 6, "max": 8})

    def test_without_tokens_the_sync_is_one_query(self):
        self.token.delete()
        self.character.health = 3
        with (
            mock.patch("apps.table.protocol.group_send") as group_send,
            self.captureOnCommitCallbacks() as callbacks,
        ):
            self.character.save()
        self.assertEqual(len(callbacks), 1)
        with self.assertNumQueries(1):
            callbacks[0]()
        group_send.assert_not_called()

    def test_saves_that_keep_the_health_cost_nothing(self):
        self.character.description = "Scarred"
        with (
            mock.patch("apps.table.protocol.group_send") as group_send,
            self.captureOnCommitCallbacks(execute=True) as callbacks,
            CaptureQueriesContext(connection) as queries,
        ):
            self.character.save()
        self.assertEqual(callbacks, [])
        self.assertFalse(
            [q for q in queries.captured_queries if "table_tableobject" in q["sql"]]
        )
        group_send.assert_not_called()

    def test_update_fields_without_health_are_ignored(self):
        self.character.health = 2
        with self.captureOnCommitCallbacks() as callbacks:
            self.character.save(update_fields=["description"])
        self.assertEqual(callbacks, [])
        # The health change is still noticed once it is saved.
        with self.captureOnCommitCallbacks() as callbacks:
            self.character.save(update_fields=["health"])
        self.assertEqual(len(callbacks), 1)

    def test_gm_edit_on_the_table_stays_until_the_health_changes(self):
        self.token.data = {**self.token.data, "health": {"value": 2, "max": 8}}
        self.token.save()

        self.character.description = "Scarred"
        sent = self.committed(self.character.save)
        self.assertEqual(sent, [])
        sent = self.committed(lambda: self.character.modify_health("boost"))
        self.assertEqual(sent, [])  # boost is not health
        self.token.refresh_from_db()
        self.assertEqual(self.token.data["health"], {"value": 2, "max": 8})

        self.character.boost = 0
        self.committed(lambda: self.character.modify_health("wound"))
        self.token.refresh_from_db()
        self.assertEqual(self.token.data["health"], {"value": 5, "max": 8})

    def test_tokens_that_already_match_are_not_broadcast(self):
        self.token.data = {**self.token.data, "health": {"value": 5, "max": 8}}
        self.token.save()
        sent = self.committed(lambda: self.character.modify_health("wound"))
        self.assertEqual(sent, [])

    def test_max_follows_a_new_lineage(self):
        lineage = self.character.lineage.__class__.objects.create(
            name_de="Giant", base_max_health=12
        )
        self.character.lineage = lineage
        self.committed(self.character.save)
        self.token.refresh_from_db()
        self.assertEqual(self.token.data["health"], {"value": 6, "max": 12})

    def test_sync_writes_the_committed_health_not_the_stale_instance(self):
        # Two saves whose callbacks run in the opposite order to their commits:
        # the late callback of the older save must not bring its value back.
        stale = Character.objects.get(pk=self.character.pk)
        stale.health = 2
        Character.objects.filter(pk=self.character.pk).update(health=7)

        with mock.patch("apps.table.protocol.group_send"):
            signals.sync_token_health(stale)

        self.token.refresh_from_db()
        self.assertEqual(self.token.data["health"], {"value": 7, "max": 8})

    def test_failed_broadcast_does_not_fail_the_health_change(self):
        with (
            mock.patch(
                "apps.table.protocol.group_send", side_effect=OSError("redis down")
            ),
            self.assertLogs(level="ERROR"),
            self.captureOnCommitCallbacks(execute=True),
        ):
            self.character.modify_health("wound")

        self.token.refresh_from_db()
        self.assertEqual(self.token.data["health"], {"value": 5, "max": 8})
