from io import BytesIO, StringIO

from django.conf import settings
from django.contrib.auth.models import AnonymousUser, User
from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.db import IntegrityError, connection, transaction
from django.template import Context
from django.template import Template as Template_
from django.template.loader import get_template
from django.test import RequestFactory, TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import translation
from django.utils.safestring import mark_safe
from PIL import Image

from apps.armory.models import ProtectionType
from apps.characters.models import Character, CharacterFoe
from apps.homebrew.forms import CreateFoeForm
from apps.magic.models import SpellOrigin
from apps.portal.templatetags.portal_extras import og_figure_url
from apps.rules import protection
from apps.rules.models import (
    Attribute,
    Extension,
    Foe,
    FoeAction,
    FoeFeature,
    FoeProtection,
    FoeType,
    Lineage,
    Skill,
    Template,
    TemplateCategory,
    TemplateModifier,
    filter_for_extensions,
    modifiers_for_qs,
)
from apps.rules.templatetags.rules_extras import object_modifiers, replace_wiki_tags
from apps.table_phasesix.tests.utils import linked_record, make_table, make_token
from apps.worlds.models import WikiPage, WikiPageImage, World
from phasesix.test_utils import admin_change_form_data, illustrated_wiki_page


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

    def test_for_extensions_accepts_a_single_extension(self):
        for extensions, names in (
            (self.epoch, ["core", "epoch", "epoch+other"]),
            (
                Extension.objects.filter(pk=self.other.pk),
                ["core", "epoch+other", "other"],
            ),
            # Content of several selected extensions is returned once per match.
            (
                Extension.objects.filter(pk__in=[self.epoch.pk, self.other.pk]),
                ["core", "epoch", "epoch+other", "epoch+other", "other"],
            ),
        ):
            with self.subTest(names=names):
                queryset = Lineage.objects.for_extensions(extensions)

                self.assertEqual(self.names(queryset), names)

    def test_extension_for_world_returns_world_content_extensions(self):
        self.assertEqual(
            set(Extension.objects.for_world(self.world)),
            {self.core, self.epoch, self.fixed, self.world_extension},
        )
        self.assertEqual(
            self.names(Lineage.objects.for_world(self.world)),
            ["core", "epoch", "epoch+other", "fixed", "world"],
        )
        self.assertNotIn(self.inactive, Extension.objects.for_world(None))
        self.assertIn(self.other, Extension.objects.for_world(None))
        self.assertEqual(
            set(Extension.objects.selectable(Extension.TYPE_EXTENSION)),
            {self.fixed, self.other},
        )
        self.assertEqual(
            list(Extension.objects.selectable(Extension.TYPE_EPOCH)), [self.epoch]
        )

    def test_foes_hidden_in_a_world_are_missing_where_it_is_the_only_world(self):
        neighbour = World.objects.create(
            name_de="Neighbour",
            brand_name_de="Neighbour",
            slug="neighbour",
            extension=Extension.objects.create(
                name_de="Neighbour",
                identifier="neighbour",
                type="w",
                fixed_epoch=self.epoch,
            ),
        )
        beasts = FoeType.objects.create(name_de="Beasts")
        for name in ("Hidden", "Shown"):
            foe = Foe.objects.create(name_de=name, type=beasts)
            foe.extensions.add(self.epoch)
            if name == "Hidden":
                foe.hidden_in_worlds.add(self.world_extension)
        everything = ["Hidden", "Shown"]
        of_world = Extension.objects.for_world(self.world)
        of_neighbour = Extension.objects.for_world(neighbour)

        for label, queryset, names in (
            ("for_world", Foe.objects.for_world(self.world), ["Shown"]),
            ("for_world, neighbour", Foe.objects.for_world(neighbour), everything),
            ("extensions", Foe.objects.for_extensions(of_world), ["Shown"]),
            ("neighbour", Foe.objects.for_extensions(of_neighbour), everything),
            ("no world", Foe.objects.for_extensions(self.epoch), everything),
            (
                "every world",
                Foe.objects.for_extensions(Extension.objects.for_world(None)),
                everything,
            ),
            ("type", beasts.child_item_qs(extension_qs=of_world), ["Shown"]),
            ("filter", filter_for_extensions(Foe.objects.all(), of_world), ["Shown"]),
        ):
            with self.subTest(label), self.assertNumQueries(1):
                self.assertEqual(self.names(queryset), names)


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

    def test_variants_on_offer_fit_the_character(self):
        from apps.campaigns.models import Campaign

        world = Extension.objects.get(identifier="no-w")
        other = Extension.objects.get(identifier="no-e")
        core = Extension.objects.create(
            name_de="Core", identifier="no-core", is_mandatory=True
        )
        campaign = Campaign(pk=1)
        category = TemplateCategory.objects.create(name_de="Modelle")

        def variant(name, extension=world, lineage=self.human, **fields):
            template = Template.objects.create(
                name_de=name, category=category, variant_of=lineage, **fields
            )
            template.extensions.add(extension)
            return template

        variant("B")
        variant("A", core).extensions.add(world)
        variant("Elsewhere", other)
        variant("Lizard", lineage=self.lizard)
        variant("Npc", npc_only=True)
        variant("Brewed", is_homebrew=True, homebrew_character=self.pc)
        extensions = Extension.objects.filter(pk=world.pk)
        for options, names in (
            ({}, ["B", "A"]),
            ({"for_npc": True}, ["B", "A", "Npc"]),
            ({"character": self.pc}, ["B", "A", "Brewed"]),
            ({"character": self.npc, "campaign": campaign}, ["B", "A"]),
            # None fits: all of them, as if the extensions did not matter.
            ({"of": "no-e", "lineage": self.lizard}, ["Lizard"]),
        ):
            with self.subTest(options=options):
                options = dict(options)
                lineage = options.pop("lineage", self.human)
                chosen = extensions
                if "of" in options:
                    chosen = Extension.objects.filter(identifier=options.pop("of"))
                on_offer = lineage.variants_on_offer(chosen, **options)
                self.assertEqual([t.name_de for t in on_offer], names)

        # Hidden in the world: not on offer, not even where none is left.
        Template.objects.get(name_de="A").hidden_in_worlds.add(world)
        lizard = Template.objects.get(name_de="Lizard")
        self.assertEqual(list(self.lizard.variants_on_offer(extensions)), [lizard])
        lizard.hidden_in_worlds.add(world)
        self.assertEqual(
            [t.name_de for t in self.human.variants_on_offer(extensions)], ["B"]
        )
        self.assertFalse(self.lizard.variants_on_offer(extensions).exists())

    def test_a_canon_variant_needs_a_canon_lineage(self):
        category = TemplateCategory.objects.create(name_de="Modelle")
        variant = Template.objects.create(
            name_de="Hausgeist", category=category, variant_of=self.human
        )
        variant.clean()
        self.human.clean()
        self.human.is_homebrew = True
        with self.assertRaises(ValidationError):
            self.human.clean()
        variant.variant_of = Lineage.objects.create(name_de="Moorvolk", is_homebrew=1)
        with self.assertRaises(ValidationError):
            variant.clean()
        variant.is_homebrew = True
        variant.clean()

    def test_the_admin_sets_and_lists_variants(self):
        from django.contrib.auth.models import User

        category = TemplateCategory.objects.create(name_de="Modelle")
        template = Template.objects.create(name_de="Hausgeist", category=category)
        world = Extension.objects.get(identifier="no-w")
        template.extensions.add(world)
        self.client.force_login(User.objects.create_superuser("variant-admin"))
        url = reverse("admin:rules_template_change", args=[template.pk])
        data = admin_change_form_data(self.client.get(url))
        self.client.post(
            url, data | {"variant_of": self.human.pk, "hidden_in_worlds": [world.pk]}
        )
        template.refresh_from_db()
        self.assertEqual(template.variant_of, self.human)
        self.assertEqual(list(template.hidden_in_worlds.all()), [world])
        response = self.client.get(
            reverse("admin:rules_lineage_change", args=[self.human.pk])
        )
        self.assertContains(response, url)

    def test_no_lizard_folk_without_the_tirakan_extension(self):
        # The data migration ran on the empty test database.
        self.assertFalse(Lineage.objects.filter(name_de="Echsen").exists())


def png_file(name, size=(4, 3)):
    buffer = BytesIO()
    Image.new("RGB", size, "red").save(buffer, format="PNG")
    return SimpleUploadedFile(name, buffer.getvalue())


class TemplateImageTests(TestCase):
    """A template's image is a whole figure on a transparent background."""

    def template(self, mode="RGBA", format="PNG"):
        """A template with a 20 x 30 image: red, transparent at the edges
        unless ``mode`` has no alpha."""
        image = Image.new("RGBA", (20, 30), (0, 0, 0, 0))
        image.paste((255, 0, 0, 255), (5, 5, 15, 25))
        if mode == "P":
            image = image.quantize(8)
        elif mode == "RGB":
            image = Image.new("RGB", (20, 30), "red")
        buffer = BytesIO()
        image.save(buffer, format=format)
        template = Template.objects.create(
            name_de=mode, category=TemplateCategory.objects.create(name_de=mode)
        )
        template.image.save("figure.png", ContentFile(buffer.getvalue()))
        return template

    def open(self, url):
        name = url.removeprefix(settings.MEDIA_URL)
        with default_storage.open(name) as file:
            image = Image.open(BytesIO(file.read()))
            image.load()
        return image

    def test_thumbnails_keep_the_whole_figure_and_its_transparency(self):
        for mode, format, alpha in (
            ("RGBA", "PNG", 0),
            ("RGBA", "WEBP", 0),
            ("P", "PNG", 0),
            ("RGB", "JPEG", 255),
        ):
            with self.subTest(mode=mode, format=format):
                template = self.template(mode, format)
                # A square box: contained, not cropped.
                image = self.open(template.get_image_url("15x15"))
                self.assertEqual(image.size, (10, 15))
                self.assertEqual(image.convert("RGBA").getpixel((0, 0))[3], alpha)

                # Social media get an opaque one on the brand's background.
                url = og_figure_url(Context({}), template.image)
                image = self.open(url)
                self.assertEqual((image.format, image.size), ("JPEG", (1200, 630)))
                corner = image.getpixel((0, 0))
                for value, expected in zip(corner, (16, 21, 27), strict=True):
                    self.assertAlmostEqual(value, expected, delta=4)
                self.assertGreater(image.getpixel((600, 315))[0], 200)
                if not alpha:
                    # Beside the figure, inside its transparent margin.
                    self.assertLess(image.getpixel((591, 315))[0], 60)
        self.assertIsNone(Template(name_de="None").get_image_url())

    def test_saving_as_new_in_the_admin_keeps_the_images_per_world(self):
        world = Extension.objects.create(name_de="W", identifier="w-test", type="w")
        template = self.template()
        template.extensions.add(world)
        template.world_images.create(
            world=world, image="template_images/w.png", image_copyright="Painter"
        )
        self.client.force_login(User.objects.create_superuser("admin"))
        url = reverse("admin:rules_template_change", args=[template.pk])
        data = admin_change_form_data(self.client.get(url))

        response = self.client.post(url, data | {"_saveasnew": "1"})

        self.assertEqual(response.status_code, 302)
        copy = Template.objects.exclude(pk=template.pk).get(name_de=template.name_de)
        for owner in (template, copy):
            row = owner.world_images.get()
            self.assertEqual(
                (row.world, row.image.name, row.image_copyright),
                (world, "template_images/w.png", "Painter"),
            )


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
        # An upload without a file once left such a row behind.
        WikiPageImage.objects.create(
            wiki_page=cls.page, caption="Missing", slug="missing"
        )

    def render(self, text):
        return replace_wiki_tags(mark_safe(text), self.world)

    def test_unknown_image_tags_are_removed(self):
        self.assertEqual(self.render("a {{nothing|image-end}} b"), "a  b")
        self.assertEqual(self.render("a {{missing}} b"), "a  b")

        html = self.render("{{harbour|image-start,w-50}} {{nothing|x}} {{evil|y}}")
        # The known tags on the same line still render, with all their classes.
        self.assertEqual(html.count("<img "), 2)
        self.assertIn('data-gallery="hafen"', html)
        self.assertIn(f'href="{self.harbour.image.url}"', html)
        self.assertIn('class="img-fluid image-start w-50"', html)

    def test_wiki_links_keep_their_label(self):
        html = self.render("Im [[hafen|<em>Hafen</em>]].")

        self.assertEqual(
            html, f'Im <a href="{self.page.get_absolute_url()}"><em>Hafen</em></a>.'
        )

    def test_wiki_links_of_many_texts_look_up_the_pages_once(self):
        # A card list links the same pages from hundreds of texts.
        with self.assertNumQueries(1):
            for _ in range(3):
                html = self.render(
                    "[[hafen|Hafen]], [[hafen|Kai]] und [[nirgends|Nichts]]"
                )

        url = self.page.get_absolute_url()
        self.assertEqual(
            html, f'<a href="{url}">Hafen</a>, <a href="{url}">Kai</a> und Nichts'
        )


class FoeWidgetRenderingTests(TestCase):
    def test_object_widget_renders_foe_description_without_request(self):
        from django.template import Template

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

    def test_motives_follow_the_requests_user_before_the_contexts(self):
        from django.contrib.auth.models import User
        from django.test import RequestFactory

        from apps.armory.models import CurrencyMap
        from apps.campaigns.models import Campaign
        from apps.rules.models import Foe, FoeType
        from apps.rules.templatetags.rules_extras import foe_motives_shown

        game_master = User.objects.create_user("motives-gm")
        player = User.objects.create_user("motives-player")
        curator = User.objects.create_user("motives-curator", is_staff=True)
        campaign = Campaign.objects.create(
            name="Motives",
            created_by=game_master,
            world_extension=Extension.objects.create(
                name_de="World", identifier="motives-world", type="w"
            ),
            epoch_extension=Extension.objects.create(
                name_de="Epoch", identifier="motives-epoch", type="e"
            ),
            currency_map=CurrencyMap.objects.create(name="Coins"),
        )
        foe = Foe.objects.create(
            name_de="Moorhexe",
            type=FoeType.objects.create(name_de="Hexen"),
            is_homebrew=True,
            homebrew_campaign=campaign,
            created_by=game_master,
            visible_to_players=True,
            motives_and_tactics_de="Lauert.",
        )

        def request_of(user):
            request = RequestFactory().get("/")
            request.user = user
            return request

        for case, context, shown in (
            # A request decides, whatever ``user`` the context carries.
            (
                "player's request",
                {"request": request_of(player), "user": game_master},
                False,
            ),
            (
                "game master's request",
                {"request": request_of(game_master), "user": player},
                True,
            ),
            # Staff may change any homebrew foe, so they read its motives.
            ("staff's request", {"request": request_of(curator)}, True),
            # Without a request (object_widget's own context), ``user`` does.
            ("game master, no request", {"user": game_master}, True),
            ("player, no request", {"user": player}, False),
            ("nobody", {}, False),
        ):
            with self.subTest(case):
                self.assertEqual(foe_motives_shown(Context(context), foe), shown)
                # The stat block of the card and of the foe's page.
                block = get_template("rules/_foe_card_stat_block.html").template
                html = block.render(Context({**context, "foe": foe}))
                self.assertEqual("Lauert." in html, shown)


class FoeEncounterFieldsTests(TestCase):
    """Role, tier, motives, group size and features of a foe (foe revamp)."""

    #: The keys ``Foe.as_dict`` had before; the LaTeX rulebook reads them.
    DUMP_KEYS = {
        "name",
        "short_description",
        "type",
        "health",
        "movement",
        "strength",
        "dexterity",
        "mind",
        "stress_test_succeeded_stress",
        "stress_test_failed_stress",
        "resistances",
        "weaknesses",
        "actions",
        "extensions",
    }
    NEW_KEYS = {
        "role",
        "role_display",
        "tier",
        "motives_and_tactics",
        "group_size",
        "features",
        "protections",
        "action_count",
    }

    @classmethod
    def setUpTestData(cls):
        cls.foe = Foe.objects.create(
            name_de="Legionär",
            name_en="Legionary",
            type=FoeType.objects.create(name_de="Menschen", name_en="Humans"),
        )

    def test_foe_form_names_strength_and_mind_as_the_cards_do(self):
        request = RequestFactory().get("/")
        request.user = AnonymousUser()
        with translation.override("de"):
            form = CreateFoeForm(character=None, campaign=None, request=request)
            labels = [str(form[name].label) for name in ("strength", "mind")]
            skill_kind = Skill(kind="m").get_kind_display()
        self.assertEqual(labels, ["Stärke", "Geist"])
        # The skill kind keeps its own word for the same msgid.
        self.assertEqual(skill_kind, "geistig")

    def test_tier_and_group_size_stay_in_their_bounds(self):
        for field, value, valid in (
            ("tier", None, True),
            ("tier", Foe.TIER_MIN, True),
            ("tier", Foe.TIER_MAX, True),
            ("tier", Foe.TIER_MIN - 1, False),
            ("tier", Foe.TIER_MAX + 1, False),
            ("group_size", None, True),
            ("group_size", 1, True),
            ("group_size", 0, False),
            ("role", "", True),
            ("role", Foe.Role.HORDE, True),
            ("role", "dragon", False),
        ):
            with self.subTest(field=field, value=value):
                foe = Foe.objects.get(pk=self.foe.pk)
                setattr(foe, field, value)
                if valid:
                    foe.full_clean()
                else:
                    with self.assertRaises(ValidationError) as raised:
                        foe.full_clean()
                    self.assertIn(field, raised.exception.message_dict)
        # The database refuses what the validators would let through elsewhere.
        for field, value in (("tier", 0), ("tier", 5), ("group_size", 0)):
            with self.subTest(constraint=field, value=value):
                with self.assertRaises(IntegrityError), transaction.atomic():
                    Foe.objects.filter(pk=self.foe.pk).update(**{field: value})

    def test_the_admin_refuses_a_group_size_outside_minions_and_hordes(self):
        from django.forms import modelform_factory

        from apps.rules.admin import FoeAdminForm

        form_class = modelform_factory(
            Foe, form=FoeAdminForm, fields=["role", "group_size"]
        )
        for role, size, valid in (
            ("minion", 5, True),
            ("horde", Foe.GROUP_SIZE_MAX, True),
            ("bruiser", None, True),
            ("bruiser", 5, False),
            ("", 2, False),
            ("horde", Foe.GROUP_SIZE_MAX + 1, False),
        ):
            with self.subTest(role=role, size=size):
                form = form_class(
                    {"role": role, "group_size": size or ""}, instance=self.foe
                )
                self.assertEqual(form.is_valid(), valid, form.errors)
                if not valid:
                    self.assertEqual(list(form.errors), ["group_size"])

    def test_as_dict_adds_the_encounter_keys_and_keeps_the_others(self):
        with translation.override("en"):
            values = self.foe.as_dict()
        self.assertEqual(set(values), self.DUMP_KEYS | self.NEW_KEYS)
        self.assertEqual(
            {key: values[key] for key in self.NEW_KEYS},
            {
                "role": None,
                "role_display": None,
                "tier": None,
                "motives_and_tactics": None,
                "group_size": None,
                "features": [],
                "protections": [],
                "action_count": 2,
            },
        )

        Foe.objects.filter(pk=self.foe.pk).update(
            role=Foe.Role.MINION,
            tier=2,
            group_size=6,
            actions=1,
            motives_and_tactics_de="Hält die Reihe.",
            motives_and_tactics_en="Holds the line.",
        )
        # Features come in their order, then by creation.
        for name, kind, ordering in (
            ("Gegenangriff", FoeFeature.Kind.REACTION, 2),
            ("Schildwall", FoeFeature.Kind.PASSIVE, 1),
            ("Ruft Verstärkung", FoeFeature.Kind.ACTION, 2),
        ):
            FoeFeature.objects.create(
                foe=self.foe,
                name_de=name,
                description_de=f"{name}.",
                kind=kind,
                ordering=ordering,
            )
        foe = Foe.objects.get(pk=self.foe.pk)
        with translation.override("en"):
            values = foe.as_dict()

        self.assertEqual(set(values), self.DUMP_KEYS | self.NEW_KEYS)
        self.assertEqual(
            (values["name"], values["type"], values["health"], values["actions"]),
            ("Legionary", "Humans", 6, []),
        )
        self.assertEqual(
            {key: values[key] for key in self.NEW_KEYS - {"features", "protections"}},
            {
                "role": "minion",
                "role_display": "Minion",
                "tier": 2,
                "motives_and_tactics": "Holds the line.",
                "group_size": 6,
                "action_count": 1,
            },
        )
        self.assertEqual(
            values["features"],
            [
                {
                    "name": "Schildwall",
                    "kind": "passive",
                    "description": "Schildwall.",
                },
                {
                    "name": "Gegenangriff",
                    "kind": "reaction",
                    "description": "Gegenangriff.",
                },
                {
                    "name": "Ruft Verstärkung",
                    "kind": "action",
                    "description": "Ruft Verstärkung.",
                },
            ],
        )
        self.assertEqual(str(foe.foefeature_set.first()), "Schildwall")

    @override_settings(ALLOWED_HOSTS=["*"])
    def test_admin_adds_changes_and_deletes_features_of_a_foe(self):
        from django.contrib.auth.models import User

        # The admin requires an extension.
        self.foe.extensions.add(
            Extension.objects.create(name_de="Kern", identifier="admin-core")
        )
        # German names only: transmeta's getter fails on an empty English
        # name while the admin writes its change message without a language.
        kept = FoeFeature.objects.create(
            foe=self.foe, name_de="Schildwall", description_de="Hält stand."
        )
        dropped = FoeFeature.objects.create(
            foe=self.foe, name_de="Flucht", description_de="Läuft weg."
        )
        self.client.force_login(User.objects.create_superuser("foe-admin"))
        url = reverse("admin:rules_foe_change", args=[self.foe.pk])
        data = admin_change_form_data(self.client.get(url))
        forms = {
            data[f"foefeature_set-{n}-id"]: n
            for n in range(int(data["foefeature_set-TOTAL_FORMS"]))
        }
        data[f"foefeature_set-{forms[kept.pk]}-name_de"] = "Eiserner Schildwall"
        data[f"foefeature_set-{forms[dropped.pk]}-DELETE"] = "on"
        data.update(
            {
                "foefeature_set-TOTAL_FORMS": "3",
                "foefeature_set-2-foe": self.foe.pk,
                "foefeature_set-2-name_de": "Ruft Verstärkung",
                "foefeature_set-2-description_de": "Zwei weitere kommen.",
                "foefeature_set-2-kind": FoeFeature.Kind.ACTION,
                "foefeature_set-2-ordering": "5",
            }
        )

        with translation.override("en"):
            response = self.client.post(url, data)

        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            list(self.foe.foefeature_set.values_list("name_de", "kind", "ordering")),
            [("Eiserner Schildwall", "passive", 0), ("Ruft Verstärkung", "action", 5)],
        )
        self.assertFalse(FoeFeature.objects.filter(pk=dropped.pk).exists())
        # Without a language str() gives the German name.
        with translation.override(None):
            self.assertEqual(str(kept), "Schildwall")

    def test_admin_saves_an_action_without_an_effect(self):
        from django.contrib.auth.models import User

        self.foe.extensions.add(
            Extension.objects.create(name_de="Kern", identifier="admin-core-2")
        )
        self.client.force_login(User.objects.create_superuser("foe-action-admin"))
        url = reverse("admin:rules_foe_change", args=[self.foe.pk])
        data = admin_change_form_data(self.client.get(url))
        n = int(data["foeaction_set-TOTAL_FORMS"])
        data.update(
            {
                "foeaction_set-TOTAL_FORMS": str(n + 1),
                f"foeaction_set-{n}-foe": self.foe.pk,
                f"foeaction_set-{n}-name_de": "Schlag",
                f"foeaction_set-{n}-skill": "5",
                f"foeaction_set-{n}-effect_de": "",
                f"foeaction_set-{n}-effect_en": "",
            }
        )

        with translation.override("en"):
            response = self.client.post(url, data)

        self.assertEqual(response.status_code, 302)
        action = self.foe.foeaction_set.get(name_de="Schlag")
        self.assertEqual((action.skill, action.effect_de), (5, ""))

    def test_extension_identifiers_are_unique(self):
        Extension.objects.create(name_de="Kern", identifier="unique-core")
        with self.assertRaises(IntegrityError), transaction.atomic():
            Extension.objects.create(name_de="Kern 2", identifier="unique-core")


class FoeProtectionTests(TestCase):
    """Protection of a foe and what each instance of it spends."""

    @classmethod
    def setUpTestData(cls):
        cls.normal = ProtectionType.objects.create(
            name_de="Normaler Schutz", name_en="Normal Protection", letter_de="N"
        )
        # Translated letter, and no English name (the admin's change message).
        cls.poison = ProtectionType.objects.create(
            name_de="Giftschutz", letter_de="G", letter_en="P"
        )
        cls.dragon = Foe.objects.create(
            name_de="Drache",
            name_en="Dragon",
            type=FoeType.objects.create(name_de="Ungeheuer", name_en="Monsters"),
        )
        # Created in reverse: the protection type's order counts, not the row's.
        cls.poison_points = FoeProtection.objects.create(
            foe=cls.dragon, protection_type=cls.poison, value=2
        )
        cls.normal_points = FoeProtection.objects.create(
            foe=cls.dragon, protection_type=cls.normal, value=3
        )

    def test_values_and_one_row_per_kind(self):
        for value, valid in (
            (1, True),
            (FoeProtection.MAX_VALUE, True),
            (0, False),
            (FoeProtection.MAX_VALUE + 1, False),
        ):
            with self.subTest(value=value):
                row = FoeProtection(
                    foe=self.dragon, protection_type=self.poison, value=value
                )
                if valid:
                    row.full_clean(validate_constraints=False)
                else:
                    with self.assertRaises(ValidationError):
                        row.full_clean(validate_constraints=False)
        # One row per kind: in validation and in the database.
        with self.assertRaises(ValidationError):
            FoeProtection(foe=self.dragon, protection_type=self.poison).full_clean()
        with self.assertRaises(IntegrityError), transaction.atomic():
            FoeProtection.objects.create(foe=self.dragon, protection_type=self.normal)
        # Writes without validation (the ORM, the MCP) stay in range too.
        for value in (0, FoeProtection.MAX_VALUE + 1):
            with self.subTest(constraint=value):
                with self.assertRaises(IntegrityError), transaction.atomic():
                    FoeProtection.objects.filter(pk=self.normal_points.pk).update(
                        value=value
                    )

    def test_as_dict_lists_the_kinds_in_their_order_in_the_language(self):
        for language, expected in (
            ("de", [("Normaler Schutz", "N", 3), ("Giftschutz", "G", 2)]),
            ("en", [("Normal Protection", "N", 3), ("Giftschutz", "P", 2)]),
        ):
            with self.subTest(language=language), translation.override(language):
                self.assertEqual(
                    [
                        (row["type"], row["letter"], row["value"])
                        for row in Foe.objects.get(pk=self.dragon.pk).as_dict()[
                            "protections"
                        ]
                    ],
                    expected,
                )
        with translation.override(None):
            self.assertEqual(str(self.poison_points), "Giftschutz 2")

    def test_spending_and_restoring_stays_within_the_foe_protection(self):
        rows = list(self.dragon.foeprotection_set.all())
        poison = str(self.poison.pk)
        normal = str(self.normal.pk)

        used = protection.spend(rows, {}, self.poison)
        used = protection.spend(rows, used, self.poison_points, amount=5)
        self.assertEqual(used, {poison: 2}, "at most the foe's value")
        used = protection.spend(rows, used, self.normal.pk)
        used = protection.restore(rows, used, poison)
        self.assertEqual(used, {poison: 1, normal: 1})
        used = protection.restore(rows, used, poison, amount=3)
        self.assertEqual(used, {normal: 1}, "nothing below zero, no empty keys")
        self.assertEqual(protection.restore_all(), {})
        self.assertEqual(
            [
                (state.protection_type, state.value, state.used, state.available)
                for state in protection.states(rows, used)
            ],
            [(self.normal, 3, 1, 2), (self.poison, 2, 0, 2)],
        )
        for bad in (
            {"protection_type": 999},
            *(
                {"protection_type": poison, "amount": a}
                for a in (0, -1, "2", 1.0, True)
            ),
        ):
            with self.subTest(bad=bad):
                for change in (protection.spend, protection.restore):
                    with self.assertRaises(ValueError):
                        change(rows, used, **bad)
        # A token's stored mapping that no longer fits the foe: kinds it lost
        # go, spent points above the value are clamped, junk counts as none.
        stale = {normal: 9, poison: "x", "999": 2}
        self.assertEqual(protection.normalized(rows, stale), {normal: 3})
        self.assertEqual(protection.restore(rows, stale, normal), {normal: 2})
        # Token data any client may have written: not a dict, or counts that
        # are no ints, count as nothing spent.
        for junk in (
            [1, 2],
            "x",
            5,
            None,
            {normal: float("inf"), poison: True},
            {normal: "2", poison: 1.5},
        ):
            with self.subTest(junk=junk):
                self.assertEqual(protection.normalized(rows, junk), {})
                self.assertEqual(
                    [state.used for state in protection.states(rows, junk)], [0, 0]
                )
                self.assertEqual(protection.spend(rows, junk, normal), {normal: 1})
                self.assertEqual(protection.restore(rows, junk, normal), {})

    def test_a_companion_spends_and_restores_its_own_protection(self):
        companion = CharacterFoe.objects.create(
            character=self.make_character(), foe=self.dragon
        )
        other = CharacterFoe.objects.create(
            character=companion.character, foe=self.dragon
        )

        rows = companion.spend_protection(self.normal, amount=2)
        self.assertEqual([(row.value, row.used) for row in rows], [(3, 2), (2, 0)])
        companion.spend_protection(self.poison)
        companion.restore_protection(self.normal)
        companion.refresh_from_db()
        self.assertEqual(
            companion.protection_used,
            {str(self.normal.pk): 1, str(self.poison.pk): 1},
        )
        other.refresh_from_db()
        self.assertEqual(other.protection_used, {}, "every companion spends its own")

        # The foe's protection is lowered and a kind removed after use.
        FoeProtection.objects.filter(pk=self.normal_points.pk).update(value=1)
        companion.spend_protection(self.normal)
        self.poison_points.delete()
        rows = companion.restore_protection(self.normal)
        companion.refresh_from_db()
        self.assertEqual([(row.value, row.used) for row in rows], [(1, 0)])
        self.assertEqual(companion.protection_used, {})
        with self.assertRaises(ValueError):
            companion.spend_protection(self.poison)

        companion.spend_protection(self.normal)
        self.assertEqual(companion.restore_all_protection()[0].used, 0)
        companion.refresh_from_db()
        self.assertEqual(companion.protection_used, {})

        # A health click on an instance loaded before a spend keeps the spend.
        stale = CharacterFoe.objects.get(pk=companion.pk)
        companion.spend_protection(self.normal)
        stale.modify_health("boost")
        companion.refresh_from_db()
        self.assertEqual(
            (companion.boost, companion.protection_used),
            (stale.boost, {str(self.normal.pk): 1}),
        )

    def make_character(self):
        from django.contrib.auth.models import User

        from apps.armory.models import CurrencyMap
        from apps.characters.models import Pronoun

        return Character.objects.create(
            name="Tamer",
            created_by=User.objects.create_user("tamer"),
            pronoun=Pronoun.objects.create(nominative_de="sie", dative_de="ihr"),
            currency_map=CurrencyMap.objects.create(name="Coins"),
            lineage=Lineage.objects.create(name_de="Mensch"),
        )

    @override_settings(ALLOWED_HOSTS=["*"])
    def test_admin_saves_a_foe_protection(self):
        from django.contrib.auth.models import User

        self.dragon.extensions.add(
            Extension.objects.create(name_de="Kern", identifier="protect-core")
        )
        self.client.force_login(User.objects.create_superuser("protect-admin"))
        url = reverse("admin:rules_foe_change", args=[self.dragon.pk])
        data = admin_change_form_data(self.client.get(url))
        prefix = "foeprotection_set"
        forms = {
            data[f"{prefix}-{n}-id"]: n
            for n in range(int(data[f"{prefix}-TOTAL_FORMS"]))
        }
        data[f"{prefix}-{forms[self.normal_points.pk]}-value"] = "4"
        data[f"{prefix}-{forms[self.poison_points.pk]}-DELETE"] = "on"
        shock = ProtectionType.objects.create(name_de="Schockschutz", letter_de="S")
        data.update(
            {
                f"{prefix}-TOTAL_FORMS": "3",
                f"{prefix}-2-foe": self.dragon.pk,
                f"{prefix}-2-protection_type": shock.pk,
                f"{prefix}-2-value": "1",
            }
        )

        with translation.override("en"):
            response = self.client.post(url, data)

        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            list(self.dragon.foeprotection_set.values_list("protection_type", "value")),
            [(self.normal.pk, 4), (shock.pk, 1)],
        )


@override_settings(ALLOWED_HOSTS=["*"])
class RulesDetailViewTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        Extension.objects.all().delete()
        core = Extension.objects.create(
            name_de="Core", identifier="core", is_mandatory=True
        )
        cls.tirakan = tirakan = Extension.objects.create(
            name_de="Tirakan", identifier="tirakan", type="w"
        )
        cls.nexus = nexus = Extension.objects.create(
            name_de="Nexus", identifier="nexus", type="w"
        )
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

    def get(self, obj, host="tirakan.test"):
        return self.client.get(obj.get_absolute_url(), headers={"host": host})

    def test_a_template_shows_the_image_of_the_sites_world(self):
        """On its page and card: the world's own, else the template's, and never
        that of another world."""
        self.template.extensions.add(Extension.objects.get(identifier="core"))
        self.template.world_images.create(
            world=self.tirakan, image=png_file("tirakan.png")
        )
        cases = (
            # The template's own image, what Tirakan and Nexus show.
            (None, "tirakan", None),
            ("main.png", "tirakan", "main"),
        )
        list_url = reverse("rules:template_list")
        for main, tirakan, nexus in cases:
            if main:
                self.template.image.save(main, png_file(main))
            holders = {
                "tirakan": self.template.world_images.get(),
                "main": self.template,
            }
            for host, shown in (("tirakan.test", tirakan), ("nexus.test", nexus)):
                pages = {
                    "page": self.get(self.template, host=host),
                    "card": self.client.get(list_url, headers={"host": host}),
                }
                for place, response in pages.items():
                    for name, holder in holders.items():
                        url = holder.get_image_url("480x720")
                        with self.subTest(main=main, host=host, place=place, name=name):
                            if url is None:
                                continue
                            check = (
                                self.assertContains
                                if name == shown
                                else self.assertNotContains
                            )
                            check(response, url)

        self.tirakan.delete()
        self.assertFalse(self.template.world_images.exists())
        self.assertEqual(self.get(self.template, host="nexus.test").status_code, 200)

    def test_an_action_without_an_effect_renders_cleanly(self):
        FoeAction.objects.create(foe=self.foe, name_de="Schlag", skill=5)

        response = self.get(self.foe)

        self.assertContains(response, "Schlag")
        # Only the setUp action has an effect; no empty effect markup.
        self.assertContains(response, "foe-statblock-action-effect", count=1)
        self.assertEqual(
            FoeAction.objects.get(name_de="Schlag").as_dict()["effect"], ""
        )

    def test_foe_detail_offers_no_rolls(self):
        response = self.get(self.foe)

        self.assertEqual(list(response.context["related_objects"]), [self.other_foe])
        self.assertContains(response, "Treten")
        self.assertNotContains(response, "dice-roll")
        self.assertNotContains(response, "data-dice-campaign")
        # Material pages show only the world's content and never homebrew.
        self.assertEqual(self.get(self.foe, host="nexus.test").status_code, 404)
        self.assertEqual(self.get(self.homebrew_foe).status_code, 404)

    def test_foe_detail_shows_the_image_and_what_the_card_leaves_out(self):
        """The card leaves out the default of two actions and what a kind of
        protection does."""
        self.assertEqual(self.foe.actions, 2)
        protection_type = ProtectionType.objects.create(
            name_de="Normaler Schutz", description_de="Verhindert einen Treffer."
        )
        FoeProtection.objects.create(
            foe=self.foe, protection_type=protection_type, value=3
        )
        left_out = ("Aktionen pro Runde", "Verhindert einen Treffer.")
        card = self.client.get(
            reverse("rules:foe_list"), headers={"host": "tirakan.test"}
        )
        for text in left_out:
            self.assertNotContains(card, text)
        for size, shape in (
            (None, None),
            ((20, 30), "has-image"),
            ((30, 20), "has-wide-image"),
        ):
            with self.subTest(size=size):
                if size:
                    self.foe.image.save("foe.png", png_file("foe.png", size=size))
                response = self.get(self.foe)

                for text in left_out:
                    self.assertContains(response, text)
                if shape is None:
                    self.assertNotContains(response, "foe-page-image")
                    self.assertNotContains(response, "toggle-lightbox")
                    continue
                self.assertContains(response, f'class="foe-page {shape}"')
                self.assertContains(
                    response,
                    f'class="foe-page-image toggle-lightbox" href="{self.foe.get_image_url("1400")}"',
                )

    def test_template_detail_shows_no_requirements(self):
        """Template prerequisites are abolished: no Requirements or Unlocks card."""
        response = self.get(self.template)

        self.assertEqual(response.status_code, 200)
        self.assertNotIn("required_templates", response.context)
        self.assertNotIn("unlocked_templates", response.context)
        self.assertNotContains(response, "fa-unlock")
        self.assertNotContains(response, "lineage-rules")

        # A variant's page has the rules of its lineage too.
        self.template.variant_of = Lineage.objects.create(
            name_de="Android", rules_de="Atmet nicht."
        )
        self.template.save()
        response = self.get(self.template)
        self.assertContains(response, "Atmet nicht.", count=1)
        self.assertContains(response, "Kämpft mit dem Schwert.")

    def test_foe_list_links_to_foe_detail(self):
        response = self.client.get(
            reverse("rules:foe_list"), headers={"host": "tirakan.test"}
        )

        self.assertContains(response, f'href="{self.foe.get_absolute_url()}"')

    def foe_list(self, host):
        """The card list object of the public foe card list on ``host``."""
        response = self.client.get(reverse("rules:foe_list"), headers={"host": host})
        return response.context["character_object"]

    def offered_filters(self, character_object):
        """What that card list offers to filter by: ``(param, choices)`` of every
        filter with something to choose from, in the order its form shows them."""
        return [
            (card_filter.param, card_filter.choices)
            for card_filter in character_object.card_filters
            if card_filter.choices
        ]

    def test_foe_list_filters_by_world_only_where_worlds_meet(self):
        # One world among the listed foes and no role or tier: nothing to choose.
        self.assertEqual(self.offered_filters(self.foe_list("testserver")), [])

        # Two worlds and a foe of both: the worlds by their shown names before
        # role and tier, and that foe is found by either world.
        hydra = Foe.objects.create(
            name_de="Hydra", type=self.foe.type, role="bruiser", tier=2
        )
        hydra.extensions.add(self.tirakan, self.nexus)
        generic = self.foe_list("testserver")
        offered = self.offered_filters(generic)
        self.assertEqual(
            [param for param, _choices in offered], ["world", "role", "tier"]
        )
        self.assertEqual(
            dict(offered)["world"], [("nexus", "Nexus"), ("tirakan", "Tirakan")]
        )
        for world in ("nexus", "tirakan"):
            _q, chosen = generic.read_search({"world": world})
            self.assertIn(hydra, generic.narrow(Foe.objects.all(), chosen=chosen))

        # A world brand's page serves one world and never filters by it, even
        # though this one lists that foe of two worlds.
        brand = self.foe_list("tirakan.test")
        self.assertNotIn("world", dict(self.offered_filters(brand)))

    def test_a_hidden_foe_is_missing_on_the_brand_of_that_world_only(self):
        epoch = Extension.objects.create(
            name_de="Epoche", identifier="shared-epoch", type="e"
        )
        for world in (self.tirakan, self.nexus):
            world.fixed_epoch = epoch
            world.save()
        officer = Foe.objects.create(name_de="Polizist", type=self.foe.type)
        officer.extensions.add(epoch)
        officer.hidden_in_worlds.add(self.tirakan)

        for host, shown in (
            ("tirakan.test", False),
            ("nexus.test", True),
            ("testserver", True),
        ):
            with self.subTest(host=host):
                self.assertEqual(
                    self.get(officer, host=host).status_code, 200 if shown else 404
                )
                foes = self.foe_list(host)
                pane = str(officer.type_id)
                self.assertEqual(foes.counts("polizist")[pane], int(shown))
                self.assertEqual(officer in foes.pane_page(pane).objects, shown)

    def test_npc_only_template_is_listed_and_marked(self):
        Template.objects.filter(pk=self.template.pk).update(npc_only=True)

        detail = self.get(self.template)
        listing = self.client.get(
            reverse("rules:template_list"), headers={"host": "tirakan.test"}
        )

        self.assertContains(detail, "fa-user-lock")
        self.assertContains(listing, f'href="{self.template.get_absolute_url()}"')
        self.assertContains(listing, "fa-user-lock")


class ObjectModifiersTests(TestCase):
    """A sidebar shows its "Modifiers" section only when the list has rows."""

    def test_rows_that_give_nothing_leave_the_modifiers_empty(self):
        strength = Attribute.objects.create(
            name_de="Stärke", identifier="strength", kind="phy"
        )
        category = TemplateCategory.objects.create(name_de="Charakter")
        template = Template.objects.create(name_de="Glück", category=category)
        TemplateModifier.objects.create(
            template=template, attribute=strength, attribute_modifier=1
        )
        TemplateModifier.objects.create(
            template=template, attribute=strength, attribute_modifier=-1
        )
        TemplateModifier.objects.create(template=template)
        TemplateModifier.objects.create(template=template, allows_priest_actions=True)
        rows = template.templatemodifier_set.all()

        self.assertFalse(object_modifiers(rows))
        widget = Template_("{% load rules_extras %}{% modifier_widget rows %}")
        self.assertNotIn("modifier-row", widget.render(Context({"rows": rows})))

        TemplateModifier.objects.create(
            template=template, attribute=strength, attribute_modifier=2
        )
        self.assertEqual(
            object_modifiers(template.templatemodifier_set.all()),
            {"attributes": {"Stärke": "+2"}},
        )


class TemplateListQueryTests(TestCase):
    """The template list fetches its cards' data per category, not per card."""

    @classmethod
    def setUpTestData(cls):
        from django.contrib.auth.models import User

        Extension.objects.all().delete()
        cls.core = Extension.objects.create(
            name_de="Core", identifier="core", is_mandatory=True
        )
        cls.author = User.objects.create_user("template-author")
        cls.strength = Attribute.objects.create(
            name_de="Stärke", identifier="strength", kind="phy"
        )
        cls.magic_skill = Skill.objects.create(
            name_de="Zaubern",
            kind="p",
            is_magical=True,
            reference_attribute_1=cls.strength,
        )
        cls.origin = SpellOrigin.objects.create(name_de="Quelle")
        cls.combat = TemplateCategory.objects.create(name_de="Kampf", sort_order=1)
        cls.magic = TemplateCategory.objects.create(name_de="Magie", sort_order=2)
        cls.add_templates(1)

    @classmethod
    def add_templates(cls, count):
        """``count`` templates per category, each with modifiers and a creator."""
        for category in (cls.combat, cls.magic):
            start = category.template_set.count()
            for number in range(start, start + count):
                template = Template.objects.create(
                    name_de=f"{category.name_de} {number}",
                    rules_de="Regeln",
                    category=category,
                    created_by=cls.author,
                )
                template.extensions.add(cls.core)
                TemplateModifier.objects.create(
                    template=template, attribute=cls.strength, attribute_modifier=1
                )
                TemplateModifier.objects.create(
                    template=template,
                    skill=cls.magic_skill,
                    skill_modifier=2,
                    allows_priest_actions=True,
                )
                TemplateModifier.objects.create(
                    template=template, unlocks_spell_origin=cls.origin
                )

    def count_list_queries(self, **params):
        with CaptureQueriesContext(connection) as queries:
            response = self.client.get(reverse("rules:template_list"), params)
        self.assertEqual(response.status_code, 200)
        return len(queries), response

    def test_query_count_does_not_grow_with_the_templates(self):
        # The page with its open tab, and the other tab loading as it opens.
        magic = {"pane": str(self.magic.pk)}
        few = self.count_list_queries()[0], self.count_list_queries(**magic)[0]
        self.add_templates(5)

        many_page, page = self.count_list_queries()
        many_tab, tab = self.count_list_queries(**magic)

        self.assertEqual((many_page, many_tab), few)
        self.assertContains(page, "Kampf 5")
        self.assertContains(tab, "Magie 5")

    def test_prefetched_flags_match_the_queried_ones(self):
        plain = Template.objects.create(name_de="Schlicht", category=self.combat)
        TemplateModifier.objects.create(
            template=plain, attribute=self.strength, attribute_modifier=1
        )
        aspect = Template.objects.create(name_de="Arkan", category=self.combat)
        TemplateModifier.objects.create(
            template=aspect, aspect="base_max_arcana", aspect_modifier=1
        )

        world = Extension.objects.create(name_de="W", identifier="w-test", type="w")
        plain.world_images.create(world=world, image="w.png")

        for template in Template.objects.for_cards():
            fresh = Template.objects.get(pk=template.pk)
            with self.assertNumQueries(0):
                figure = template.image_for(world.pk)
                is_magic = template.is_magic_template
                allows_priest = template.has_allows_priest_action
                modifiers = modifiers_for_qs(template.templatemodifier_set.all())
            self.assertEqual(figure, fresh.image_for(world.pk), template)
            self.assertEqual(is_magic, fresh.is_magic_template, template)
            self.assertEqual(allows_priest, fresh.has_allows_priest_action, template)
            self.assertEqual(
                modifiers, modifiers_for_qs(fresh.templatemodifier_set.all())
            )

        self.assertFalse(plain.is_magic_template)
        self.assertTrue(aspect.is_magic_template)
        for language, name in (("en", "Max arcana"), ("de", "Max Arkana")):
            with translation.override(language):
                modifiers = modifiers_for_qs(aspect.templatemodifier_set.all())
            self.assertEqual(modifiers, {"aspects": {name: "+1"}})


class ConvertPassiveFoeActionsTests(TestCase):
    """``convert_passive_foe_actions``: canon skill-0 actions become features."""

    @classmethod
    def setUpTestData(cls):
        cls.type = FoeType.objects.create(name_de="Geister")
        cls.foe = Foe.objects.create(name_de="Spuk", slug="spuk", type=cls.type)
        cls.homebrew_foe = Foe.objects.create(
            name_de="Hausgeist", slug="hausgeist", type=cls.type, is_homebrew=True
        )

    def action(self, name, skill=0, foe=None, **values):
        defaults = {
            "name_en": f"{name} (en)",
            "effect_de": f"{name} wirkt.",
            "effect_en": f"{name} works.",
        }
        return FoeAction.objects.create(
            foe=foe or self.foe, name_de=name, skill=skill, **(defaults | values)
        )

    def run_command(self, *args):
        out = StringIO()
        call_command("convert_passive_foe_actions", *args, stdout=out)
        return out.getvalue()

    def test_apply_converts_canon_skill_0_actions_once(self):
        FoeFeature.objects.create(
            foe=self.foe, name_de="Kalt", description_de="Kalt.", ordering=3
        )
        first = self.action("Durchscheinend", visible_to_players=False)
        attack = self.action("Kralle", skill=4)
        second = self.action("Lichtscheu")
        kept = [
            attack,
            self.action("Poltern", foe=self.homebrew_foe),
            self.action("Eigenbau", is_homebrew=True),
        ]

        listing = self.run_command()

        self.assertEqual(FoeFeature.objects.count(), 1)
        self.assertEqual(FoeAction.objects.count(), 5)
        self.assertIn(f"convert  spuk (Spuk), action #{first.pk}", listing)
        self.assertIn("ordering 5", listing)
        self.assertIn("Dry run: 2 to convert, 0 skipped", listing)

        self.assertIn("Converted 2 actions, skipped 0.", self.run_command("--apply"))

        features = FoeFeature.objects.filter(foe=self.foe).exclude(name_de="Kalt")
        self.assertEqual(
            list(
                features.values_list(
                    "name_de",
                    "name_en",
                    "description_de",
                    "description_en",
                    "kind",
                    "ordering",
                    "visible_to_players",
                    "is_homebrew",
                )
            ),
            [
                (
                    "Durchscheinend",
                    "Durchscheinend (en)",
                    "Durchscheinend wirkt.",
                    "Durchscheinend works.",
                    FoeFeature.Kind.PASSIVE,
                    4,
                    False,
                    False,
                ),
                (
                    "Lichtscheu",
                    "Lichtscheu (en)",
                    "Lichtscheu wirkt.",
                    "Lichtscheu works.",
                    FoeFeature.Kind.PASSIVE,
                    5,
                    True,
                    False,
                ),
            ],
        )
        self.assertFalse(FoeAction.objects.filter(pk__in=[first.pk, second.pk]))
        self.assertQuerySetEqual(FoeAction.objects.order_by("pk"), kept, ordered=False)

        self.assertIn("Converted 0 actions, skipped 0.", self.run_command("--apply"))
        self.assertEqual(FoeFeature.objects.count(), 3)

    def test_rows_a_feature_cannot_hold_are_skipped(self):
        FoeFeature.objects.create(
            foe=self.foe, name_de="Kalt", name_en="Cold", description_de="Kalt."
        )
        source = self.action("Vorlage")
        skipped = {
            "clash": self.action("Eisig", name_en=" COLD"),
            "copy": self.action("Abklatsch", copied_from=source),
            "too long": self.action("Lang" * 31),
            "no effect": self.action("Leer", effect_de=""),
        }
        twin = self.action("Doppelt")
        twin_again = self.action("Doppelt")

        listing = self.run_command("--apply")

        for reason, text in (
            ("clash", 'the foe has a feature named "cold" (en)'),
            ("copy", f"it is a copy of action #{source.pk}"),
            ("too long", "name_de: Ensure this value has at most 120 characters"),
            ("no effect", "description_de: This field cannot be blank."),
        ):
            with self.subTest(reason):
                self.assertIn(f"action #{skipped[reason].pk}", listing)
                self.assertIn(text, listing)
                self.assertTrue(FoeAction.objects.filter(pk=skipped[reason].pk))
        self.assertIn(f"actions #{skipped['copy'].pk} are copies of it", listing)
        self.assertIn(f"convert  spuk (Spuk), action #{twin.pk}", listing)
        self.assertIn(f"skip     spuk (Spuk), action #{twin_again.pk}", listing)
        self.assertEqual(
            set(FoeAction.objects.values_list("pk", flat=True)),
            {source.pk, twin_again.pk, *(a.pk for a in skipped.values())},
        )
        self.assertEqual(
            list(self.foe.foefeature_set.values_list("name_de", flat=True)),
            ["Kalt", "Doppelt"],
        )
        self.assertIn("Converted 1 actions, skipped 6.", listing)


class FoeMergeTests(TestCase):
    """``merge_foe`` (FM1): every reference to the old foe moves to the new
    one, clashes merge, the old foe goes; a dry run changes nothing."""

    @classmethod
    def setUpTestData(cls):
        from django.contrib.auth.models import User

        from apps.characters.tests import make_character
        from apps.knowledge.tests.utils import create_campaign, create_plot
        from apps.plots.models import PlotElement

        cls.admin = User.objects.create_superuser("merge-admin")
        foe_type = FoeType.objects.create(name_de="Tier")
        cls.campaign = create_campaign("Merge", cls.admin)
        cls.plot = create_plot("Merge plot", cls.admin, campaign=cls.campaign)
        cls.scene = PlotElement.objects.create(plot=cls.plot, name="Wald")
        cls.other_scene = PlotElement.objects.create(plot=cls.plot, name="Höhle")
        cls.world = World.objects.create(
            name_de="Merge", brand_name_de="Merge", slug="merge-world"
        )
        cls.character = make_character(cls.admin)
        cls.foe_type = foe_type

    def setUp(self):

        from apps.plots.models import PlotElementFoe, PlotFoe

        self.old = Foe.objects.create(name_de="Wolf", slug="wolf", type=self.foe_type)
        self.new = Foe.objects.create(
            name_de="Wolf", slug="core-wolf", type=self.foe_type
        )
        self.old.foeaction_set.create(name_de="Biss")
        self.old.wiki_page = WikiPage.objects.create(
            world=self.world, slug="wolf", name_de="Wolf", created_by=self.admin
        )
        self.old.save()
        # Both foes in one scene and in the pool: clashes.
        PlotElementFoe.objects.create(plotelement=self.scene, foe=self.old, count=3)
        PlotElementFoe.objects.create(plotelement=self.scene, foe=self.new, count=2)
        PlotElementFoe.objects.create(
            plotelement=self.other_scene, foe=self.old, count=4
        )
        PlotFoe.objects.get_or_create(plot=self.plot, foe=self.new)
        self.character_foe = CharacterFoe.objects.create(
            character=self.character, foe=self.old, name="Fang"
        )
        table = make_table(self.campaign, "Lichtung")
        self.token = make_token(table, "Token", foe=self.old)
        self.copy = Foe.objects.create(
            name_de="Wolf", slug="wolf-copy", type=self.foe_type, copied_from=self.old
        )

    def state(self):
        from apps.plots.models import PlotElementFoe, PlotFoe

        return {
            "scenes": sorted(
                PlotElementFoe.objects.values_list(
                    "plotelement__name", "foe__slug", "count"
                )
            ),
            "pool": sorted(PlotFoe.objects.values_list("foe__slug", flat=True)),
            "character": CharacterFoe.objects.get(pk=self.character_foe.pk).foe.slug,
            "token": linked_record(self.token).slug,
            "source": type(self.token).objects.get(pk=self.token.pk).source["id"],
            "copy": Foe.objects.get(pk=self.copy.pk).copied_from.slug,
            "old": Foe.objects.filter(slug="wolf").exists(),
        }

    def test_every_reference_moves_and_clashes_merge(self):
        from apps.rules.foe_merge import merge_foe

        result = merge_foe("wolf", "core-wolf")
        self.assertEqual(
            self.state(),
            {
                # The forest adds up 3 + 2; the cave's link moves.
                "scenes": [("Höhle", "core-wolf", 4), ("Wald", "core-wolf", 5)],
                "pool": ["core-wolf"],
                "character": "core-wolf",
                "token": "core-wolf",
                "source": str(self.new.pk),
                "copy": "core-wolf",
                "old": False,
            },
        )
        self.assertEqual(result.merged["plots.PlotElementFoe.foe"], 1)
        self.assertEqual(result.repointed["plots.PlotElementFoe.foe"], 1)
        self.assertEqual(result.merged["plots.PlotFoe.foe"], 1)
        self.assertFalse(FoeAction.objects.filter(name_de="Biss").exists())
        self.new.refresh_from_db()
        self.assertEqual(self.new.wiki_page.slug, "wolf")

    def test_a_dry_run_changes_nothing(self):
        before = self.state()
        out = StringIO()
        call_command("merge_foe", "wolf", "core-wolf", "--dry-run", stdout=out)
        self.assertEqual(self.state(), before)
        text = out.getvalue()
        self.assertIn("wolf -> core-wolf (dry run)", text)
        self.assertIn("plots.PlotElementFoe.foe: would repoint 1, would merge 1", text)
        self.assertIn("table.TableObject.source: would repoint 1", text)
        self.assertIn("would delete wolf with 1 Foe, 1 FoeAction", text)
        # The generic command applies the foe's rules (slugs, counts, wiki page).
        generic = StringIO()
        call_command(
            "merge_objects",
            "rules.Foe",
            "wolf",
            "core-wolf",
            "--dry-run",
            stdout=generic,
        )
        self.assertEqual(generic.getvalue(), text)
        self.assertEqual(self.state(), before)

    def test_refusals(self):
        from unittest.mock import patch

        from django.core.management.base import CommandError

        from apps.rules import foe_merge

        for old, new, message in (
            ("nope", "core-wolf", "no foe with the slug 'nope'"),
            ("wolf", "wolf", "into itself"),
        ):
            with self.subTest(old=old, new=new):
                with self.assertRaisesMessage(CommandError, message):
                    call_command("merge_foe", old, new)
        # A reference the merge would miss stops the delete; nothing changes.
        before = self.state()
        references = [
            (model, field)
            for model, field in foe_merge.foe_references()
            if model is not CharacterFoe
        ]
        with patch.object(foe_merge, "foe_references", return_value=references):
            with self.assertRaisesMessage(
                foe_merge.MergeError,
                "would also delete rows of characters.CharacterFoe",
            ):
                foe_merge.merge_foe("wolf", "core-wolf")
        self.assertEqual(self.state(), before)

    def test_the_admin_action_previews_then_merges(self):
        self.client.force_login(self.admin)
        url = reverse("admin:rules_foe_changelist")
        post = {"action": "merge_into", "_selected_action": [self.old.pk]}
        response = self.client.post(url, post)
        self.assertContains(response, "core-wolf")
        response = self.client.post(url, {**post, "new": self.new.pk})
        self.assertContains(response, "would repoint")
        self.assertTrue(Foe.objects.filter(slug="wolf").exists())
        response = self.client.post(
            url, {**post, "new": self.new.pk, "confirm": "wolf:core-wolf"}
        )
        self.assertEqual(response.status_code, 302)
        self.assertFalse(Foe.objects.filter(slug="wolf").exists())


@override_settings(ALLOWED_HOSTS=["*"])
class FoeShowsItsWikiPageTests(TestCase):
    """A foe without a text or image of its own (``apps.worlds.shown``)."""

    @classmethod
    def setUpTestData(cls):
        cls.extension = Extension.objects.create(
            name_de="Tirakan", identifier="shown-tirakan", type="w"
        )
        cls.world = World.objects.create(
            name_de="Tirakan",
            brand_name_de="Tirakan",
            slug="shown-tirakan",
            extension=cls.extension,
            is_core=True,
            dns_domain_name="tirakan.test",
            brand_logo="brand_logos/tirakan.png",
        )
        cls.page = illustrated_wiki_page(cls.world, "reitdrache")
        cls.type = FoeType.objects.create(name_de="Tiere")
        cls.foe = cls.create("Reitdrache", wiki_page=cls.page)
        cls.opening = f'Der Wikieinstieg über <a href="{cls.page.get_absolute_url()}">das Tier</a>.'

    @classmethod
    def create(cls, name, **fields):
        foe = Foe.objects.create(name_de=name, type=cls.type, **fields)
        foe.extensions.add(cls.extension)
        return foe

    def get(self, url):
        return self.client.get(url, headers={"host": "tirakan.test"})

    def test_the_foes_page_shows_text_image_and_page_description(self):
        response = self.get(self.foe.get_absolute_url())
        self.assertContains(response, self.opening)
        self.assertContains(response, 'class="foe-page has-wide-image"')
        self.assertContains(response, f'href="{self.page.get_image_url("1400")}"')
        self.assertContains(response, self.page.get_image_url("1200x630"))
        self.assertContains(response, 'content="Der Wikieinstieg über das Tier."')

    def test_the_card_shows_text_and_image_and_the_list_finds_the_text(self):
        self.create("Ratte", short_description_de="Klein.")
        url = reverse("rules:foe_list")
        card = self.get(url)
        self.assertContains(card, self.opening)
        self.assertContains(card, self.page.get_image_url("800x450"))
        for query, count in (("wikieinstieg", 1), ("Mehr.", 0), ("klein", 1)):
            with self.subTest(query=query):
                answer = self.get(f"{url}?search=1&q={query}").json()
                self.assertEqual(sum(answer["counts"].values()), count)

    def test_the_rulebook_and_the_export_show_only_what_anyone_may_read(self):
        from types import SimpleNamespace

        from django.template.loader import render_to_string

        from apps.rulebook.appendixes import FoesAppendix

        def printed():
            book = SimpleNamespace(world=SimpleNamespace(extension=self.extension))
            foes = FoesAppendix(book).get_queryset()
            return render_to_string(
                "rulebook/pdf/appendix/foes.html", {"object_list": foes}
            )

        def exported():
            return self.type.as_dict()["objects"][0]["short_description"]

        self.assertIn(self.opening, printed())
        self.assertEqual(exported(), "Der Wikieinstieg über [[reitdrache|das Tier]].")
        World.objects.filter(pk=self.world.pk).update(
            is_core=False, visibility=World.Visibility.PRIVATE
        )
        self.assertNotIn("Wikieinstieg", printed())
        self.assertIsNone(exported())

    def test_the_admin_tells_inherited_from_missing_texts(self):
        self.create("Ohne")
        self.create(
            "Eigen",
            short_description_de="Lang genug.",
            short_description_en="Long enough.",
        )
        half = illustrated_wiki_page(self.world, "halb", text_en="")
        self.create("Halb", wiki_page=half)
        inactive = illustrated_wiki_page(self.world, "still", is_active=False)
        self.create("Still", wiki_page=inactive)
        self.client.force_login(User.objects.create_superuser("shown-admin"))
        url = reverse("admin:rules_foe_changelist")
        for value, names in (
            ("yes", {"Ohne", "Halb", "Still"}),
            ("inherited", {"Reitdrache", "Halb"}),
            ("no", {"Eigen"}),
        ):
            with self.subTest(value=value):
                response = self.client.get(url, {"short_short_description": value})
                found = response.context["cl"].queryset
                self.assertEqual({foe.name_de for foe in found}, names)
        # The form keeps the foe's own, empty values.
        form = (
            self.client.get(reverse("admin:rules_foe_change", args=[self.foe.pk]))
            .context["adminform"]
            .form
        )
        self.assertFalse(form["short_description_de"].value())
        self.assertFalse(form["image"].value())
