from io import BytesIO

from django.contrib.auth.models import AnonymousUser
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.template import Context, Engine
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from django.utils.safestring import mark_safe
from PIL import Image

from apps.rules.models import (
    Attribute,
    Extension,
    Foe,
    FoeAction,
    FoeType,
    Knowledge,
    Lineage,
    Skill,
    Template,
    TemplateCategory,
    TemplateModifier,
    TemplateRequirement,
    modifiers_for_qs,
)
from apps.rules.templatetags.rules_extras import replace_wiki_tags, to_first_linebreak
from apps.worlds.models import WikiPage, WikiPageImage, World
from phasesix.migration_testing import MigratedBackTestCase


class ExtensionScopingTests(TestCase):
    """Characterize content scoping before consolidating the querysets."""

    @classmethod
    def setUpTestData(cls):
        # Some migrations seed extensions; start from a known set.
        Extension.objects.all().delete()
        cls.core = Extension.objects.create(
            name_de="Core", identifier="core", is_mandatory=True
        )
        cls.epoch = Extension.objects.create(
            name_de="Epoch", identifier="epoch", type="e"
        )
        cls.fixed = Extension.objects.create(name_de="Fixed", identifier="fixed")
        cls.other = Extension.objects.create(name_de="Other", identifier="other")
        cls.inactive = Extension.objects.create(
            name_de="Inactive", identifier="inactive", is_active=False
        )
        cls.world_extension = Extension.objects.create(
            name_de="World", identifier="world", type="w", fixed_epoch=cls.epoch
        )
        cls.world_extension.fixed_extensions.add(cls.fixed)
        cls.world = World.objects.create(
            name_de="World",
            brand_name_de="World",
            slug="world",
            extension=cls.world_extension,
        )

        Lineage.objects.all().delete()
        cls.lineages = {}
        for name, extensions in {
            "core": [cls.core],
            "epoch": [cls.epoch],
            "fixed": [cls.fixed],
            "other": [cls.other],
            "world": [cls.world_extension],
            "epoch+other": [cls.epoch, cls.other],
            "none": [],
        }.items():
            lineage = Lineage.objects.create(name_de=name)
            lineage.extensions.set(extensions)
            cls.lineages[name] = lineage

    def names(self, queryset):
        return sorted(lineage.name_de for lineage in queryset)

    def test_for_extensions_includes_selected_and_mandatory(self):
        queryset = Lineage.objects.for_extensions(
            Extension.objects.filter(pk=self.other.pk)
        )

        self.assertEqual(self.names(queryset), ["core", "epoch+other", "other"])

    def test_for_extensions_accepts_a_single_extension(self):
        queryset = Lineage.objects.for_extensions(self.epoch)

        self.assertEqual(self.names(queryset), ["core", "epoch", "epoch+other"])

    def test_for_extensions_returns_duplicates_for_multiple_matches(self):
        queryset = Lineage.objects.for_extensions(
            Extension.objects.filter(pk__in=[self.epoch.pk, self.other.pk])
        )

        self.assertEqual(
            self.names(queryset),
            ["core", "epoch", "epoch+other", "epoch+other", "other"],
        )

    def test_for_world_includes_world_epoch_fixed_and_core(self):
        queryset = Lineage.objects.for_world(self.world)

        self.assertEqual(
            self.names(queryset), ["core", "epoch", "epoch+other", "fixed", "world"]
        )

    def test_extension_for_world_none_returns_active_extensions(self):
        self.assertNotIn(self.inactive, Extension.objects.for_world(None))
        self.assertIn(self.other, Extension.objects.for_world(None))

    def test_extension_for_world_returns_world_content_extensions(self):
        self.assertEqual(
            set(Extension.objects.for_world(self.world)),
            {self.core, self.epoch, self.fixed, self.world_extension},
        )

    def test_selectable_returns_active_optional_extensions_of_one_type(self):
        self.assertEqual(
            set(Extension.objects.selectable(Extension.TYPE_EXTENSION)),
            {self.fixed, self.other},
        )
        self.assertEqual(
            list(Extension.objects.selectable(Extension.TYPE_EPOCH)), [self.epoch]
        )


class NpcOnlyQuerySetTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        from django.contrib.auth.models import User

        from apps.armory.models import CurrencyMap
        from apps.characters.models import Character, Pronoun
        from apps.plots.models import Plot

        epoch = Extension.objects.create(name_de="Epoch", identifier="no-e", type="e")
        world = Extension.objects.create(name_de="World", identifier="no-w", type="w")
        cls.human = Lineage.objects.create(name_de="Mensch")
        cls.lizard = Lineage.objects.create(name_de="Schlangenvolk", npc_only=True)
        plot = Plot.objects.create(
            name="Plot",
            player_abstract="",
            gm_description="",
            epoch_extension=epoch,
            world_extension=world,
            created_by=User.objects.create_user("npc-only-gm"),
        )
        fields = {
            "lineage": cls.human,
            "pronoun": Pronoun.objects.create(nominative_de="sie", dative_de="ihr"),
            "currency_map": CurrencyMap.objects.create(name="Coins"),
        }
        cls.pc = Character.objects.create(name="Player", **fields)
        cls.npc = Character.objects.create(name="Npc", plot=plot, **fields)

    def test_playable_leaves_out_npc_only_lineages(self):
        lineages = Lineage.objects.filter(pk__in=[self.human.pk, self.lizard.pk])

        self.assertEqual(list(lineages.playable()), [self.human])
        self.assertEqual(list(lineages.choosable_for(self.pc)), [self.human])
        self.assertCountEqual(
            lineages.choosable_for(self.npc), [self.human, self.lizard]
        )

    def test_no_lizard_folk_without_the_tirakan_extension(self):
        # The data migration ran on the empty test database.
        self.assertFalse(Lineage.objects.filter(name_de="Echsen").exists())


class ToFirstLinebreakTests(SimpleTestCase):
    def test_returns_first_line(self):
        self.assertEqual(to_first_linebreak("First\nSecond"), "First")

    def test_empty_or_missing_text_gives_empty_string(self):
        for value in (None, ""):
            with self.subTest(value=value):
                self.assertEqual(to_first_linebreak(value), "")


class ReplaceWikiTagsTests(SimpleTestCase):
    def test_without_world_shows_link_label_as_text(self):
        self.assertEqual(
            replace_wiki_tags("Tiere der [[die-stamme-der-barbaren|Barbaren]]", None),
            "Tiere der Barbaren",
        )


def png_file(name):
    buffer = BytesIO()
    Image.new("RGB", (4, 3), "red").save(buffer, format="PNG")
    return SimpleUploadedFile(name, buffer.getvalue())


class ReplaceWikiImageTagsTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.world = World.objects.create(
            name_de="Bilder", brand_name_de="Bilder", slug="bilder"
        )
        cls.page = WikiPage.objects.create(
            name_de="Hafen", slug="hafen", world=cls.world
        )
        cls.harbour = WikiPageImage.objects.create(
            wiki_page=cls.page, caption="Harbour", image=png_file("harbour.png")
        )
        cls.evil = WikiPageImage.objects.create(
            wiki_page=cls.page,
            caption='x" onerror="alert(1)',
            slug="evil",
            image=png_file("evil.png"),
        )

    def render(self, text):
        return replace_wiki_tags(mark_safe(text), self.world)

    def test_image_tags_render_with_their_classes(self):
        html = self.render("<p>{{harbour|image-end}}</p>")

        self.assertIn('data-gallery="hafen"', html)
        self.assertIn(f'href="{self.harbour.image.url}"', html)
        self.assertIn('class="img-fluid image-end"', html)
        self.assertIn('alt="Harbour"', html)

    def test_classes_may_be_separated_by_commas(self):
        html = self.render("{{harbour|image-start,w-50}}")

        self.assertIn('class="img-fluid image-start w-50"', html)

    def test_two_image_tags_on_one_line_both_render(self):
        html = self.render("{{harbour|image-start}} and {{evil|image-end}}")

        self.assertIn('alt="Harbour"', html)
        self.assertIn("image-end", html)
        self.assertIn(" and ", html)

    def test_unknown_image_tags_are_removed(self):
        self.assertEqual(self.render("a {{nothing|image-end}} b"), "a  b")

    def test_captions_are_escaped(self):
        html = self.render("{{evil|image-end}}")

        self.assertIn('alt="x&quot; onerror=&quot;alert(1)"', html)
        self.assertNotIn('onerror="', html)

    def test_unsafe_classes_are_dropped(self):
        html = self.render('{{harbour|image-start,x" onload="alert(1)}}')

        self.assertIn('class="img-fluid image-start"', html)
        self.assertNotIn("onload", html)

    def test_wiki_links_keep_their_label(self):
        html = self.render("Im [[hafen|<em>Hafen</em>]].")

        self.assertEqual(
            html, f'Im <a href="{self.page.get_absolute_url()}"><em>Hafen</em></a>.'
        )


class FoeWidgetRenderingTests(TestCase):
    def test_object_widget_renders_foe_description_without_request(self):
        from django.contrib.auth.models import AnonymousUser
        from django.template import Context, Template

        from apps.rules.models import Foe, FoeType

        foe = Foe.objects.create(
            name_de="Streifenpferd",
            short_description_de="Geritten von [[die-stamme-der-barbaren|Barbaren]]",
            type=FoeType.objects.create(name_de="Tiere"),
        )

        html = Template("{% load armory_extras %}{% object_widget foe %}").render(
            Context({"foe": foe, "user": AnonymousUser()})
        )

        self.assertIn("Geritten von Barbaren", html)
        self.assertNotIn("[[", html)


@override_settings(ALLOWED_HOSTS=["*"])
class RulesDetailViewTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        Extension.objects.all().delete()
        core = Extension.objects.create(
            name_de="Core", identifier="core", is_mandatory=True
        )
        tirakan = Extension.objects.create(
            name_de="Tirakan", identifier="tirakan", type="w"
        )
        nexus = Extension.objects.create(name_de="Nexus", identifier="nexus", type="w")
        World.objects.create(
            name_de="Tirakan",
            brand_name_de="Tirakan",
            slug="tirakan",
            extension=tirakan,
            dns_domain_name="tirakan.test",
            brand_logo="brand_logos/tirakan.png",
        )
        World.objects.create(
            name_de="Nexus",
            brand_name_de="Nexus",
            slug="nexus",
            extension=nexus,
            dns_domain_name="nexus.test",
            brand_logo="brand_logos/nexus.png",
        )

        beasts = FoeType.objects.create(name_de="Tiere")
        cls.wiki_world = World.objects.get(slug="tirakan")
        wiki_page = WikiPage.objects.create(
            name_de="Streifenpferd", slug="streifenpferd", world=cls.wiki_world
        )
        cls.foe = Foe.objects.create(
            name_de="Streifenpferd",
            short_description_de="Ein gestreiftes Pferd.",
            type=beasts,
            wiki_page=wiki_page,
            health=9,
        )
        cls.foe.extensions.add(tirakan)
        FoeAction.objects.create(
            foe=cls.foe, name_de="Treten", skill=7, effect_de="Tritt kräftig zu."
        )
        cls.other_foe = Foe.objects.create(name_de="Ratte", type=beasts)
        cls.other_foe.extensions.add(core)
        cls.homebrew_foe = Foe.objects.create(
            name_de="Hausgebraut", type=beasts, is_homebrew=True
        )
        cls.homebrew_foe.extensions.add(core)

        category = TemplateCategory.objects.create(name_de="Kampf")
        cls.template = Template.objects.create(
            name_de="Schwertkampf",
            rules_de="Kämpft mit dem Schwert.",
            category=category,
            cost=2,
        )
        cls.template.extensions.add(tirakan)
        cls.requirement = Template.objects.create(
            name_de="Grundlagen", category=category
        )
        cls.requirement.extensions.add(core)
        TemplateRequirement.objects.create(
            template=cls.template, required_template=cls.requirement
        )
        TemplateModifier.objects.create(
            template=cls.template,
            attribute=Attribute.objects.create(
                name_de="Stärke", identifier="strength", kind="phy"
            ),
            attribute_modifier=1,
        )
        cls.homebrew_template = Template.objects.create(
            name_de="Hausregel", category=category, is_homebrew=True
        )
        cls.homebrew_template.extensions.add(core)

    def get(self, obj, host="tirakan.test"):
        return self.client.get(obj.get_absolute_url(), headers={"host": host})

    def test_foe_detail_shows_stat_block_actions_and_world_description_link(self):
        response = self.get(self.foe)

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "rules/foe_detail.html")
        self.assertEqual(response.context["navigation"], "foe_list")
        self.assertContains(response, "Ein gestreiftes Pferd.")
        self.assertContains(response, "Treten")
        self.assertContains(response, self.foe.wiki_page.get_absolute_url())
        self.assertContains(response, "Weltbeschreibung")
        self.assertContains(response, self.other_foe.get_absolute_url())

    def test_foe_detail_offers_no_rolls(self):
        response = self.get(self.foe)

        self.assertContains(response, "Treten")
        self.assertNotContains(response, "dice-roll")
        self.assertNotContains(response, "data-dice-campaign")

    def test_foe_detail_has_open_graph_tags(self):
        response = self.get(self.foe)

        self.assertContains(
            response, '<meta property="og:title" content="Streifenpferd"/>', html=False
        )
        self.assertContains(
            response,
            '<meta property="og:description" content="Ein gestreiftes Pferd."/>',
        )

    def test_foe_of_another_world_is_not_found(self):
        self.assertEqual(self.get(self.foe, host="nexus.test").status_code, 404)

    def test_homebrew_foe_is_not_found(self):
        self.assertEqual(self.get(self.homebrew_foe).status_code, 404)

    def test_template_detail_shows_rules_cost_and_requirements(self):
        response = self.get(self.template)

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "rules/template_detail.html")
        self.assertEqual(response.context["navigation"], "template_list")
        self.assertContains(response, "Kämpft mit dem Schwert.")
        self.assertContains(response, self.requirement.get_absolute_url())
        self.assertContains(
            response, '<meta property="og:title" content="Schwertkampf"/>'
        )

    def test_template_detail_shows_modifiers_as_stat_tiles(self):
        response = self.get(self.template)

        self.assertContains(response, "material-detail-stat")
        self.assertContains(response, "Stärke")
        self.assertContains(response, "+1")

    def test_required_template_lists_the_templates_it_unlocks(self):
        response = self.get(self.requirement)

        self.assertEqual(list(response.context["unlocked_templates"]), [self.template])
        self.assertContains(response, self.template.get_absolute_url())

    def test_template_of_another_world_is_not_found(self):
        self.assertEqual(self.get(self.template, host="nexus.test").status_code, 404)

    def test_homebrew_template_is_not_found(self):
        self.assertEqual(self.get(self.homebrew_template).status_code, 404)

    def test_foe_list_links_to_foe_detail(self):
        response = self.client.get(
            reverse("rules:foe_list"), headers={"host": "tirakan.test"}
        )

        self.assertContains(response, f'href="{self.foe.get_absolute_url()}"')

    def test_template_list_links_to_template_detail(self):
        response = self.client.get(
            reverse("rules:template_list"), headers={"host": "tirakan.test"}
        )

        self.assertContains(response, f'href="{self.template.get_absolute_url()}"')

    def test_npc_only_template_is_listed_and_marked(self):
        Template.objects.filter(pk=self.template.pk).update(npc_only=True)

        detail = self.get(self.template)
        listing = self.client.get(
            reverse("rules:template_list"), headers={"host": "tirakan.test"}
        )

        self.assertContains(detail, "fa-user-lock")
        self.assertContains(listing, f'href="{self.template.get_absolute_url()}"')
        self.assertContains(listing, "fa-user-lock")

    def test_foe_widget_without_link_flag_keeps_plain_title(self):
        html = (
            Engine.get_default()
            .from_string("{% load rules_extras %}{% foe_widget foe %}")
            .render(Context({"foe": self.foe, "user": AnonymousUser()}))
        )

        self.assertNotIn(self.foe.get_absolute_url(), html)


class LizardFolkMigrationTests(MigratedBackTestCase):
    """rules/0030 creates the NPC-only Lizard Folk of Tirakan, and takes them back."""

    migrate_to = [("rules", "0029_lineage_npc_only_template_npc_only")]
    migrated = [("rules", "0030_lizard_folk")]
    # The test only migrates up to rules/0030, so the columns of later
    # migrations (homebrew_plot) are added while migrated back.

    def setUp(self):
        super().setUp()
        from apps.magic.models import SpellOrigin

        self.tirakan = Extension.objects.create(
            name_de="Tirakan", identifier="tirakan", type="w"
        )
        category = TemplateCategory.objects.create(
            name_de="Abstammung", allow_for_reputation=False
        )
        human = Template.objects.create(name_de="Meridian", category=category, cost=0)
        human.extensions.add(self.tirakan)
        Lineage.objects.create(name_de="Meridian", template=human).extensions.add(
            self.tirakan
        )
        self.category = category
        for identifier in ("strength", "resistance", "endurance"):
            Attribute.objects.create(name_de=identifier, identifier=identifier)
        reference = Attribute.objects.get(identifier="strength")
        for name in ("Intimidation", "Hand to Hand Combat", "Stealth"):
            Skill.objects.create(
                name_de=name,
                name_en=name,
                kind="p",
                reference_attribute_1=reference,
                reference_attribute_2=reference,
            )
        Knowledge.objects.create(name_de="Schwimmen", name_en="Swimming")
        self.origin = SpellOrigin.objects.create(
            name_de="Echsenmagie", name_en="Lizard Folk Magick"
        )

    def migrate(self, targets):
        MigrationExecutor(connection).migrate(targets)

    def test_round_trip(self):
        self.migrate(self.migrated)

        lineage = Lineage.objects.get(name_de="Echsen")
        template = lineage.template
        self.assertEqual(lineage.name_en, "Lizard Folk")
        self.assertTrue(lineage.npc_only)
        self.assertEqual(list(lineage.extensions.all()), [self.tirakan])
        self.assertEqual((template.name_de, template.cost), ("Echsen", 0))
        self.assertTrue(template.npc_only)
        self.assertEqual(template.category, self.category)
        self.assertEqual(list(template.extensions.all()), [self.tirakan])
        self.assertIn("*Kaltblütig*", template.rules_de)
        self.assertIn("*Cold-blooded*", template.rules_en)
        modifiers = modifiers_for_qs(template.templatemodifier_set.all())
        self.assertEqual(modifiers["aspects"], {"Schutz": "+1"})
        self.assertEqual(
            set(modifiers["attributes"]), {"strength", "resistance", "endurance"}
        )
        self.assertEqual(
            modifiers["skills"],
            {"Intimidation": "+2", "Hand to Hand Combat": "+1", "Stealth": "+1"},
        )
        self.assertEqual(modifiers["knowledge"], {"Schwimmen": "+2"})
        self.assertEqual(modifiers["spell_origins"], {"Echsenmagie": True})

        self.migrate(self.migrate_to)

        self.assertFalse(Lineage.objects.filter(name_de="Echsen").exists())
        self.assertFalse(Template.objects.filter(name_de="Echsen").exists())
        self.assertTrue(Lineage.objects.filter(name_de="Meridian").exists())

    def test_reverse_keeps_a_lineage_in_use(self):
        from apps.armory.models import CurrencyMap
        from apps.characters.models import Character, Pronoun

        self.migrate(self.migrated)
        lineage = Lineage.objects.get(name_de="Echsen")
        Character.objects.create(
            name="Echsenkrieger",
            lineage=lineage,
            pronoun=Pronoun.objects.create(nominative_de="sie", dative_de="ihr"),
            currency_map=CurrencyMap.objects.create(name="Coins"),
        )

        self.migrate(self.migrate_to)

        self.assertTrue(Lineage.objects.filter(pk=lineage.pk).exists())
        self.assertTrue(Template.objects.filter(pk=lineage.template_id).exists())
