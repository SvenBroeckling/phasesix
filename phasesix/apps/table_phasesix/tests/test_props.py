"""The props a table offers: its campaign's or plot's world, epoch, extensions and the core."""

from django.apps import apps
from django.test import TestCase

from apps.rules.models import Extension
from apps.table_links.models import PropExtension
from apps.table_phasesix.host import PhaseSixHost
from apps.table_phasesix.tests.utils import create_table_world

TableProp = apps.get_model("table", "TableProp")


def make_prop(identifier, *extensions):
    prop = TableProp.objects.create(
        identifier=identifier,
        names={"en": identifier.title()},
        procedural="props-basic:candle",
    )
    for extension in extensions:
        PropExtension.objects.create(prop=prop, extension=extension)
    return prop


class PropTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        create_table_world(cls)
        cls.world = cls.campaign.world_extension
        cls.other_world = Extension.objects.create(
            name_de="Other", identifier="other-world", type="w"
        )
        core = Extension.objects.create(
            name_de="Core", identifier="core", type="x", is_mandatory=True
        )
        cls.chest = make_prop("chest", core)
        cls.candle = make_prop("candle", cls.world)
        cls.lamp = make_prop("lamp", cls.other_world)
        cls.loose = make_prop("loose")

    def offered(self, table):
        return list(PhaseSixHost().table_props(table, TableProp.objects.active()))

    def test_a_table_offers_its_worlds_props_and_the_core(self):
        self.assertEqual(self.offered(self.table), [self.candle, self.chest])
        self.assertEqual(self.offered(self.master_table), [self.candle, self.chest])
        # Another world sees its own props, not the first world's.
        self.campaign.world_extension = self.other_world
        self.campaign.save()
        self.assertEqual(self.offered(self.table), [self.chest, self.lamp])
        # The campaign's extensions add theirs, inactive props never come.
        self.campaign.extensions.add(self.world)
        self.candle.is_active = False
        self.candle.save()
        self.assertEqual(self.offered(self.table), [self.chest, self.lamp])
