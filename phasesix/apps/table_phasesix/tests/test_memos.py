"""What the host keeps instead of reading it again (SW18): a table instance's scope, foes
and plot items (``bridge.table_memo``), and the states a token sync computes
(``providers.tokens.remembered_states``)."""

from unittest import mock

from django.contrib.auth.models import AnonymousUser
from django.test import TestCase, TransactionTestCase
from taflor_server import api
from taflor_server.host import ROLE_DENIED, ROLE_VIEWER

from apps.campaigns.models import Campaign
from apps.characters.models import Character
from apps.plots.models import Handout
from apps.rules.models import Foe
from apps.table_links.models import ObjectLink
from apps.table_phasesix import bridge
from apps.table_phasesix.host import PhaseSixHost
from apps.table_phasesix.providers import adventure
from apps.table_phasesix.providers import tokens as sources
from apps.table_phasesix.tests.token_fixtures import create_sources, place, ref
from apps.table_phasesix.tests.utils import image_bytes, make_table, make_token


def fresh(table):
    """Another instance of ``table``, as the next request or connection gets it."""
    return bridge.table_model().objects.get(pk=table.pk)


class TableMemoTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        create_sources(cls)

    def test_a_table_instance_keeps_its_scope_briefly(self):
        table = fresh(self.table)
        with self.assertNumQueries(1):
            scope = bridge.scope_of(table)
        with self.assertNumQueries(0):
            self.assertIs(bridge.scope_of(table), scope)
        with self.subTest("fresh"), self.assertNumQueries(1):
            self.assertIsNot(bridge.scope_of(table, fresh=True), scope)
        other = fresh(self.table)
        with self.subTest("another instance"), self.assertNumQueries(1):
            bridge.scope_of(other)

        with self.subTest("a campaign saved in this process"):
            bridge.scope_of(table)
            Campaign.objects.get(pk=self.campaign.pk).save()
            with self.assertNumQueries(1):
                bridge.scope_of(table)

        with self.subTest("after MEMO_SECONDS"):
            bridge.scope_of(table)
            later = bridge.time.monotonic() + bridge.MEMO_SECONDS
            with (
                mock.patch.object(bridge.time, "monotonic", return_value=later),
                self.assertNumQueries(1),
            ):
                bridge.scope_of(table)

    def test_roles_read_the_scope_fresh(self):
        """A change the memo can't see (another process, a queryset update) still
        changes a role at the next check."""
        host = PhaseSixHost()
        table = fresh(self.table)
        self.assertEqual(host.role_for(table, AnonymousUser()), ROLE_DENIED)
        bridge.scope_of(table)
        Campaign.objects.filter(pk=self.campaign.pk).update(
            visibility=Campaign.Visibility.PUBLIC
        )
        self.assertEqual(host.role_for(table, AnonymousUser()), ROLE_VIEWER)
        Campaign.objects.filter(pk=self.campaign.pk).update(
            visibility=Campaign.Visibility.PARTICIPANTS
        )
        self.assertEqual(
            host.recheck_role(table, AnonymousUser(), ROLE_VIEWER), ROLE_DENIED
        )

    def test_shaping_a_table_reads_each_foe_and_the_plot_items_once(self):
        for _index in range(3):
            place(self.table, self.serpent)
        place(self.table, self.ghoul)
        plot = self.campaign.get_or_create_plot()
        for name in ("Letter", "Map"):
            make_token(
                self.table, name, handout=Handout.objects.create(plot=plot, name=name)
            )
        table = fresh(self.table)
        objects = list(table.tableobject_set.all())
        bridge.scope_of(table)
        with self.assertNumQueries(3):
            shapes = [
                (sources.extend_object(obj, gm), adventure.extend_object(obj, gm))
                for obj in objects
                for gm in (False, True)
            ]
        roles = sorted(
            foe["foe"]["role"] for foe, _item in shapes if foe and foe.get("foe")
        )
        self.assertEqual(roles, ["minion", "minion"] + ["solo"] * 6)
        self.assertEqual(
            sorted(item["plot_item"]["name"] for _foe, item in shapes if item),
            ["Letter", "Map"],
        )

        # A foe saved in this process is read again.
        serpent = Foe.objects.get(pk=self.serpent.pk)
        serpent.role = "boss"
        serpent.save()
        token = next(
            obj for obj in objects if sources.api.source_of(obj) == ref(self.serpent)
        )
        self.assertEqual(sources.extend_object(token, True)["foe"]["role"], "boss")

    def test_plot_item_changes_drop_the_memo(self):
        """Duplicating a kept picture (its links come from ``bulk_create``, without
        ``post_save``) and deleting a link or a handout are seen at once, with the memo
        still warm."""
        plot = self.campaign.get_or_create_plot()
        letter = make_token(
            self.table,
            "Letter",
            handout=Handout.objects.create(plot=plot, name="Letter"),
        )
        table = fresh(self.table)

        def plot_item(obj):
            obj.table = table
            item = adventure.extend_object(obj, True).get("plot_item")
            return item and item["name"]

        self.assertEqual(plot_item(letter), "Letter")
        with self.subTest("duplicated"):
            copy = api.create_file_object(
                self.table, None, image_bytes(), "image/png", 0, 0, name="Letter"
            )
            self.assertIsNone(plot_item(copy))
            api.objects_duplicated.send(
                sender=None, table=self.table, copies=[(letter, copy)], user=None
            )
            self.assertEqual(plot_item(copy), "Letter")
        with self.subTest("a link deleted"):
            ObjectLink.objects.get(table_object=copy).delete()
            self.assertIsNone(plot_item(copy))
        with self.subTest("the handout deleted"):
            Handout.objects.get(name="Letter").delete()
            self.assertIsNone(plot_item(letter))


class RememberedStatesTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        create_sources(cls)

    def test_states_are_computed_once_per_block_and_handed_out_as_copies(self):
        provider = sources.PhaseSixTokens()
        second = make_table(self.campaign, "Second")
        with (
            mock.patch.object(
                sources, "_character_state", wraps=sources._character_state
            ) as state,
            mock.patch.object(
                sources, "_initiative", wraps=sources._initiative
            ) as initiative,
        ):
            # A record carries no start data and no initiative: resolving computes
            # neither.
            provider.resolve(self.table, ref(self.character))
            self.assertEqual((state.call_count, initiative.call_count), (0, 0))
            with sources.remembered_states():
                first = provider.initial_data(self.table, ref(self.character))
                first["health"]["value"] = -1
                again = provider.initial_data(second, ref(self.character))
                provider.initiative(self.table, ref(self.character))
                provider.initiative(second, ref(self.character))
                self.assertEqual(state.call_count, 1)
                self.assertEqual(initiative.call_count, 1)
                self.assertNotEqual(again["health"]["value"], -1)
                with sources.remembered_states():
                    provider.initial_data(self.table, ref(self.character))
                self.assertEqual(state.call_count, 1)
            # Outside a block every call computes.
            provider.initial_data(self.table, ref(self.character))
            provider.initial_data(self.table, ref(self.character))
        self.assertEqual(state.call_count, 3)

    def test_resolve_and_initial_data_share_one_instance_in_a_block(self):
        """So what the instance caches (the modifier ledger, which initiative and health
        both read) is built once."""
        provider = sources.PhaseSixTokens()
        scope = bridge.scope_of(self.table)

        def record():
            return provider._get(scope, ref(self.character))[1]

        self.assertIsNot(record(), record())
        with sources.remembered_states():
            first = record()
            self.assertIs(record(), first)
            # A save gives a new modified_at: the next read keeps the new instance.
            first.save()
            self.assertIsNot(record(), first)

    def test_a_saved_character_is_computed_again(self):
        provider = sources.PhaseSixTokens()
        with sources.remembered_states():
            provider.initial_data(self.table, ref(self.character))
            character = Character.objects.get(pk=self.character.pk)
            character.health = 1
            character.save()
            data = provider.initial_data(self.table, ref(self.character))
        self.assertEqual(data["health"]["value"], 1)


class SyncOnceTests(TransactionTestCase):
    """A character save syncs its tokens on two tables and sends them: the health
    breakdown is computed once, not once per table again, and the initiative not at all
    (only the combat asks for it)."""

    def setUp(self):
        create_sources(self)
        place(self.table, self.character)
        place(make_table(self.campaign, "Second"), self.character)

    def test_a_save_computes_the_state_once(self):
        with (
            mock.patch("taflor_server.protocol.group_send") as sent,
            mock.patch.object(
                sources, "_character_state", wraps=sources._character_state
            ) as state,
            mock.patch.object(
                sources, "_initiative", wraps=sources._initiative
            ) as initiative,
            mock.patch.object(
                sources.PhaseSixTokens,
                "resolve",
                autospec=True,
                side_effect=sources.PhaseSixTokens.resolve,
            ) as resolve,
        ):
            character = Character.objects.get(pk=self.character.pk)
            character.health = 1
            character.save()
        # Each table's broadcast resolved the character again (sync_source forgets it).
        self.assertEqual(resolve.call_count, 2)
        self.assertEqual(state.call_count, 1)
        self.assertEqual(initiative.call_count, 0)
        self.assertTrue(sent.called)
