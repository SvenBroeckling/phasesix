from django.test import TestCase

from apps.magic.models import BaseSpell, SpellOrigin, SpellType, SpellVariant
from apps.rules.models import (
    Attribute,
    Extension,
    Template,
    TemplateCategory,
    TemplateModifier,
)


class BaseSpellDetailViewTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        attribute = Attribute.objects.create(
            name_de="Geist", identifier="mind", kind="per"
        )
        spell_type = SpellType.objects.create(
            name_de="Hexerei", reference_attribute=attribute
        )
        variant = SpellVariant.objects.create(name_de="Angriff")
        origin = SpellOrigin.objects.create(name_de="Arkan")
        spell_fields = {
            "type": spell_type,
            "variant": variant,
            "origin": origin,
            "spell_point_cost": 2,
        }
        cls.spell = BaseSpell.objects.create(
            name_de="Feuerball",
            rules_de="Ein Ball aus Feuer.",
            arcana_cost=3,
            range=12,
            **spell_fields,
        )
        cls.other_spell = BaseSpell.objects.create(
            name_de="Eislanze", rules_de="Eine Lanze aus Eis.", **spell_fields
        )
        core = Extension.objects.create(
            name_de="Kern", identifier="spell-core", is_mandatory=True
        )
        cls.unlocking_template = Template.objects.create(
            name_de="Arkane Studien",
            category=TemplateCategory.objects.create(name_de="Magie"),
        )
        cls.unlocking_template.extensions.add(core)
        TemplateModifier.objects.create(
            template=cls.unlocking_template, unlocks_spell_origin=origin
        )
        cls.homebrew_spell = BaseSpell.objects.create(
            name_de="Hausgebraut",
            rules_de="Nur am eigenen Tisch.",
            is_homebrew=True,
            **spell_fields,
        )

    def test_spell_detail_shows_rules_and_open_graph_tags(self):
        response = self.client.get(self.spell.get_absolute_url())

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["navigation"], "spell_origin_list")
        self.assertContains(response, "Ein Ball aus Feuer.")
        self.assertContains(response, '<meta property="og:title" content="Feuerball"/>')
        self.assertContains(
            response, '<meta property="og:description" content="Ein Ball aus Feuer."/>'
        )
        self.assertEqual(list(response.context["related_objects"]), [self.other_spell])
        self.assertEqual(
            list(response.context["unlocking_templates"]), [self.unlocking_template]
        )
        # The spell view scopes its own queryset: homebrew spells have no page.
        response = self.client.get(self.homebrew_spell.get_absolute_url())
        self.assertEqual(response.status_code, 404)
