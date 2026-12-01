from unittest import mock

from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext

from apps.characters.models import Character
from apps.rules.models import Foe, FoeType
from apps.table import signals
from apps.table.models import Table, TableObject
from apps.table.tests.utils import create_table_world


def table_callbacks(callbacks):
    """The on-commit callbacks without the search index's (``apps.search.signals``),
    which every character save queues as well."""
    return [
        c
        for c in callbacks
        if getattr(getattr(c, "func", c), "__module__", "") != "apps.search.signals"
    ]


class TokenHealthSyncTests(TestCase):
    """Token health follows the linked character; a foe token keeps its own."""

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
        self.foe = foe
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

    def test_a_click_on_a_stale_character_syncs_the_saved_health(self):
        """A click on a character loaded before another change counts from the
        stored health, and the tokens get what was saved, even when that is
        the health the stale copy started from (``Character.change_counters``)."""
        stale = Character.objects.get(pk=self.character.pk)
        self.committed(lambda: self.character.modify_health("wound"))
        self.token.refresh_from_db()
        self.assertEqual(self.token.data["health"]["value"], 5)

        sent = self.committed(lambda: stale.modify_health("heal"))

        self.token.refresh_from_db()
        self.assertEqual(self.token.data["health"], {"value": 6, "max": 8})
        self.assertTrue(sent)

    def test_without_tokens_the_sync_is_one_query(self):
        self.token.delete()
        self.character.health = 3
        with (
            mock.patch("apps.table.protocol.group_send") as group_send,
            self.captureOnCommitCallbacks() as callbacks,
        ):
            self.character.save()
        (sync,) = table_callbacks(callbacks)
        with self.assertNumQueries(1):
            sync()
        group_send.assert_not_called()

        # Update fields without health are ignored; saved, a change is noticed.
        self.character.health = 2
        with self.captureOnCommitCallbacks() as callbacks:
            self.character.save(update_fields=["description"])
        self.assertEqual(table_callbacks(callbacks), [])
        with self.captureOnCommitCallbacks() as callbacks:
            self.character.save(update_fields=["health"])
        self.assertEqual(len(table_callbacks(callbacks)), 1)

        # Foe tokens keep their own health.
        foe_token = self.add_token(foe=self.foe, health={"value": 4, "max": 6})
        foe = Foe.objects.get(pk=self.foe.pk)
        foe.health = 10
        self.assertEqual(self.committed(foe.save), [])
        foe_token.refresh_from_db()
        self.assertEqual(foe_token.data["health"], {"value": 4, "max": 6})

    def test_gm_edit_on_the_table_stays_until_the_health_changes(self):
        self.token.data = {**self.token.data, "health": {"value": 2, "max": 8}}
        self.token.save()

        # Saves that keep the health cost nothing.
        self.character.description = "Scarred"
        with (
            mock.patch("apps.table.protocol.group_send") as group_send,
            self.captureOnCommitCallbacks(execute=True) as callbacks,
            CaptureQueriesContext(connection) as queries,
        ):
            self.character.save()
        self.assertEqual(table_callbacks(callbacks), [])
        self.assertFalse(
            [q for q in queries.captured_queries if "table_tableobject" in q["sql"]]
        )
        group_send.assert_not_called()
        sent = self.committed(lambda: self.character.modify_health("boost"))
        self.assertEqual(sent, [])  # boost is not health
        self.token.refresh_from_db()
        self.assertEqual(self.token.data["health"], {"value": 2, "max": 8})

        # Character damage updates and broadcasts the token.
        self.character.boost = 0
        self.character.save(update_fields=["boost"])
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

    def test_tokens_that_already_match_are_not_broadcast(self):
        # Tokens on every table follow.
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

        # A token that already matches is not broadcast, a hidden one reaches
        # the GM only.
        self.token.data = {**self.token.data, "health": {"value": 6, "max": 8}}
        self.token.save()
        other_token.hidden = True
        other_token.save()
        sent = self.committed(lambda: self.character.modify_health("wound"))
        self.assertEqual(len(sent), 1)
        group, message = sent[0]
        self.assertEqual(group, other_table.gm_group)
        self.assertEqual(message["type"], "object.upserted")
        self.assertEqual(message["object"]["data"]["health"]["value"], 6)

        # The sync writes the committed health, not the stale instance: the late
        # callback of an older save must not bring its value back.
        stale = Character.objects.get(pk=self.character.pk)
        stale.health = 2
        Character.objects.filter(pk=self.character.pk).update(health=7)
        with mock.patch("apps.table.protocol.group_send"):
            signals.sync_token_health(stale)
        self.token.refresh_from_db()
        self.assertEqual(self.token.data["health"], {"value": 7, "max": 8})

        # The maximum follows a new lineage.
        self.character.refresh_from_db()
        self.character.lineage = self.character.lineage.__class__.objects.create(
            name_de="Giant", base_max_health=12
        )
        self.committed(self.character.save)
        self.token.refresh_from_db()
        self.assertEqual(self.token.data["health"], {"value": 7, "max": 12})

        # A failed broadcast does not fail the health change.
        with (
            mock.patch(
                "apps.table.protocol.group_send", side_effect=OSError("redis down")
            ),
            self.assertLogs(level="ERROR"),
            self.captureOnCommitCallbacks(execute=True),
        ):
            self.character.modify_health("wound")
        self.token.refresh_from_db()
        self.assertEqual(self.token.data["health"], {"value": 6, "max": 12})
