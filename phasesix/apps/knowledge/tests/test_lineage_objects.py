"""The lineage documents (``kinds/lineage_objects.py``)."""

import base64
import io
import re
from urllib.parse import urlsplit

from PIL import Image

from apps.characters.models import Character
from apps.knowledge.kinds.lineage_objects import LINEAGE
from apps.knowledge.models import AccessToken
from apps.knowledge.tests.test_rules_objects import RulesObjectTestCase
from apps.knowledge.tests.utils import create_user, image_bytes
from apps.rules.admin import LineageAdmin
from apps.rules.models import Extension, Lineage, Template
from apps.worlds.models import World


class LineageDocumentsTest(RulesObjectTestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.template, cls.brewed_template = cls.objects["templates"]
        cls.lineage = cls.pc.lineage
        cls.lineage.extensions.add(cls.core)
        cls.path_ = f"/lineages/{cls.lineage.pk}.md"
        cls.list_ = f"/extensions/{cls.core.identifier}/lineages/index.md"

    def brew(self, **fields):
        lineage = Lineage.objects.create(
            name_de="Moorvolk",
            is_homebrew=True,
            homebrew_campaign=self.campaign,
            created_by=self.gm,
            **fields,
        )
        return lineage, f"/lineages/{lineage.pk}.md"

    def test_every_field_of_the_admin_is_writable(self):
        """All but the homebrew block, and every ``base_*`` field of the
        model, so one added later is not forgotten."""
        admin_fields = set()
        for _title, options in LineageAdmin.fieldsets:
            if "is_homebrew" in str(options["fields"]):
                continue
            for row in options["fields"]:
                admin_fields.update([row] if isinstance(row, str) else row)
        admin_fields = {
            name.removesuffix("_de").removesuffix("_en") for name in admin_fields
        }
        self.assertEqual({*LINEAGE.fields, "extensions"}, admin_fields)
        integers = {
            field.name
            for field in Lineage._meta.concrete_fields
            if field.name.startswith("base_")
        }
        self.assertLessEqual(integers, set(LINEAGE.ranges))
        for name, (minimum, maximum) in LINEAGE.ranges.items():
            default = Lineage._meta.get_field(name).default
            with self.subTest(name=name):
                self.assertTrue(minimum <= default <= maximum)
                self.assertIn(f"starts with {default}.", LINEAGE.fields[name])

    def test_a_superuser_creates_and_changes_canon_in_both_languages(self):
        intro = self.call("read", path=self.list_, token=self.admin_token)
        for text in ("create a canon lineage", "read live", self.path_):
            self.assertIn(text, intro)
        saved = self.write(
            self.list_,
            {
                "name": "Echsen",
                "description": "Kalt.",
                "rules": "Häutet sich.",
                "variants": [self.template.pk],
            },
            token=self.admin_token,
            lang="de",
        )
        path = saved.removeprefix("Saved ")
        lineage = Lineage.objects.get(name_de="Echsen")
        self.assertEqual(path, f"/lineages/{lineage.pk}.md")
        self.assertEqual(
            (lineage.is_homebrew, lineage.variants.get(), lineage.extensions.get()),
            (False, self.template, self.core),
        )
        new = Lineage()
        for name in LINEAGE.ranges:
            self.assertEqual(getattr(lineage, name), getattr(new, name), name)

        # A different value for every number, within its range.
        numbers = {
            name: maximum if getattr(new, name) != maximum else minimum
            for name, (minimum, maximum) in LINEAGE.ranges.items()
        }
        self.write(
            path,
            {
                "name": "Lizards",
                "description": "Cold.",
                "rules": "Sheds its skin.",
                "npc_only": True,
                **numbers,
            },
            token=self.admin_token,
        )
        lineage.refresh_from_db()
        self.assertEqual({n: getattr(lineage, n) for n in numbers}, numbers)
        self.assertEqual(
            (lineage.name_de, lineage.name_en, lineage.npc_only),
            ("Echsen", "Lizards", True),
        )
        doc = self.read(path, token=self.admin_token)
        self.assertEqual(doc["variants"], [f"/templates/{self.template.pk}.md"])
        self.assertIn("every existing character", doc["note"])
        self.assertNotIn("untranslated", doc)
        self.assertIn("## Rules\n\nSheds its skin.", doc["text"])
        self.assertIn(path, self.call("search", query="Sheds its skin"))
        # The variant's document has them under the lineage's name.
        variant = self.read(f"/templates/{self.template.pk}.md")
        self.assertIn(
            "## Rules of the lineage Lizards\n\nSheds its skin.", variant["text"]
        )

        for fields, message in (
            ({"base_minimum_roll": 7}, "base_minimum_roll: must be from 2 to 6"),
            ({"base_evasion": "1"}, "base_evasion: expected"),
            ({"template": self.template.pk}, "write variants, a list"),
            ({"is_homebrew": True}, "unknown field 'is_homebrew'"),
        ):
            with self.subTest(fields=fields):
                self.assertIn(
                    message,
                    self.write(path, fields, token=self.admin_token, expect_error=True),
                )

    def test_canon_and_its_characters_survive_their_creators_account(self):
        """``Lineage.created_by`` cascades, so canon does not name its creator."""
        creator = create_user("creator", is_superuser=True)
        self.write(
            self.list_, {"name": "Echsen"}, token=AccessToken.issue(creator), lang="de"
        )
        lineage = Lineage.objects.get(name_de="Echsen")
        self.assertIsNone(lineage.created_by)
        Character.objects.filter(pk=self.pc.pk).update(lineage=lineage)
        creator.delete()
        self.assertEqual(Character.objects.get(pk=self.pc.pk).lineage, lineage)

    def test_only_superusers_change_canon_and_see_its_list(self):
        for who, token in (
            ("staff", self.staff_token),
            ("game master", self.gm_token),
            ("player", None),
        ):
            with self.subTest(who=who):
                doc = self.read(self.path_, token=token)
                self.assertFalse(doc["editable"])
                self.assertNotIn("note", doc)
                self.write(self.path_, {"npc_only": True}, token, expect_error=True)
                self.read(self.list_, token=token, expect_error=True)
                self.write(self.list_, {"name": "X"}, token, expect_error=True)
        self.lineage.refresh_from_db()
        self.assertFalse(self.lineage.npc_only)

    def test_homebrew_follows_the_rules_of_its_campaign(self):
        lineage, path = self.brew(visible_to_players=False)
        self.read(path, expect_error=True)
        self.assertNotIn(path, self.call("search", query="Moorvolk", lang="de"))
        found = self.call("search", query="Moorvolk", token=self.gm_token, lang="de")
        self.assertIn(path, found)
        # Its campaign's homebrew may be its variant.
        self.write(path, {"variants": [self.brewed_template.pk]}, token=self.gm_token)
        self.assertEqual(lineage.variants.get(), self.brewed_template)

        # A template the reader may not see is not named.
        Template.objects.filter(pk=self.brewed_template.pk).update(
            homebrew_character=None, created_by=self.gm, visible_to_players=False
        )
        self.write(path, {"visible_to_players": True}, token=self.gm_token)
        doc = self.read(path)
        self.assertFalse(doc["editable"])
        self.assertFalse(doc.get("variants"))
        self.assertNotIn("Flink", doc["text"])
        self.assertIn(path, self.call("search", query="Moorvolk", lang="de"))

    def test_variants_are_a_list_of_templates(self):
        def make(name, **fields):
            template = Template.objects.create(
                name_de=name, category=self.talents, **fields
            )
            template.extensions.add(self.core)
            return template

        ghost, guard = make("Hausgeist"), make("Wache")
        free = make("Android")
        other = Lineage.objects.create(name_de="Echsen")
        taken = make("Natter", variant_of=other)
        brewed = make(
            "Eigenbau",
            is_homebrew=True,
            homebrew_campaign=self.campaign,
            variant_of=self.lineage,
        )

        def write(fields, expect_error=False, path=self.path_, token=None):
            return self.write(
                path, fields, token or self.admin_token, expect_error, lang="de"
            )

        def variants():
            return set(self.lineage.variants.all())

        write({"variants": [ghost.pk, "Wache", ghost.pk]})
        self.assertEqual(variants(), {ghost, guard, brewed})
        doc = self.read(self.path_, token=self.gm_token)
        paths = [f"/templates/{t.pk}.md" for t in (ghost, guard, brewed)]
        self.assertEqual(doc["variants"], paths)
        for path in paths:
            self.assertIn(path, doc["text"].split("---")[-1])
        # Homebrew the reader may not see is not listed.
        doc = self.read(self.path_, token=self.outsider_token)
        self.assertEqual(doc["variants"], paths[:2])

        # The image keeps its bytes, so its transparency too, and the lineage links it.
        for format in ("PNG", "WEBP"):
            with self.subTest(format=format):
                buffer = io.BytesIO()
                Image.new("RGBA", (4, 6), (200, 40, 40, 0)).save(buffer, format=format)
                response = self.upload(
                    paths[0],
                    buffer.getvalue(),
                    token=self.admin_token,
                    copyright="Painter",
                )
                self.assertEqual(response.status_code, 200)
                ghost.refresh_from_db()
                self.assertEqual(ghost.image_copyright, "Painter")
                with ghost.image.open() as file:
                    self.assertEqual(file.read(), buffer.getvalue())
                self.assertIn(ghost.image.url, self.read(self.path_)["text"])

        doc = self.read(paths[0], token=self.admin_token)
        self.assertEqual(doc["variant_of"], self.path_)
        self.assertNotIn("variant_of", doc["fields"])
        self.assertNotIn(
            "variant_of",
            self.read(f"/templates/{free.pk}.md", token=self.admin_token),
        )

        for fields, message in (
            ({"variants": [taken.pk]}, "already a variant of another lineage"),
            ({"variants": [brewed.pk]}, "variants: no choice"),
            ({"variants": ghost.pk}, "variants: expected a list"),
            ({"variants": [], "base_actions": 99}, "base_actions: must be"),
        ):
            with self.subTest(fields=fields):
                self.assertIn(message, write(fields, expect_error=True))
        self.assertEqual(variants(), {ghost, guard, brewed})

        # A template taken off the list is free again, homebrew stays.
        write({"variants": [guard.pk]})
        self.assertEqual(variants(), {guard, brewed})
        write({"variants": []})
        self.assertEqual(variants(), {brewed})

        path = write({"name": "Neu", "variants": [guard.pk]}, path=self.list_)
        guard.refresh_from_db()
        self.assertEqual(path, f"Saved /lineages/{guard.variant_of_id}.md")

        # A homebrew lineage takes the homebrew of its campaign only.
        lineage, path = self.brew()
        own = make("Moorgeist", is_homebrew=True, homebrew_campaign=self.campaign)
        write({"variants": [own.pk]}, path=path, token=self.gm_token)
        self.assertEqual(set(lineage.variants.all()), {own})
        self.assertIn(
            "variants: no choice",
            write(
                {"variants": [ghost.pk]},
                expect_error=True,
                path=path,
                token=self.gm_token,
            ),
        )

    def test_a_template_has_an_image_slot_per_world(self):
        epoch, other_epoch = (
            Extension.objects.create(name_de=name, identifier=name, type="e")
            for name in ("steam", "stone")
        )
        world, other, hidden = (
            Extension.objects.create(
                name_de=name, identifier=name, type="w", fixed_epoch=fixed_epoch
            )
            # The longest identifier an extension can have.
            for name, fixed_epoch in (
                ("w" * 20, epoch),
                ("elsewhere", other_epoch),
                ("hidden", epoch),
            )
        )
        World.objects.create(
            name_de="Public",
            slug="public",
            extension=world,
            visibility=World.Visibility.PUBLIC,
        )
        template = self.template
        template.extensions.set([epoch])
        template.hidden_in_worlds.add(hidden)
        path, slot = f"/templates/{template.pk}.md", f"main:{world.identifier}"
        self.lineage.variants.add(template)

        doc = self.read(path, token=self.admin_token)
        self.assertEqual(doc["image_slots"][0], "main")
        self.assertIn(slot, doc["image_slots"])
        self.assertIn("main:<world>", doc["note"])
        self.assertNotIn("world_images", doc)
        self.assertNotIn("image_slots", self.read(path, token=self.outsider_token))
        for refused in ("elsewhere", "hidden", "steam", "nowhere"):
            with self.subTest(refused=refused):
                self.assertNotIn(f"main:{refused}", doc["image_slots"])
                for tool, options in (
                    ("image_upload_url", {}),
                    (
                        "upload_image",
                        {"data": base64.b64encode(image_bytes()).decode()},
                    ),
                ):
                    answer = self.call(
                        tool,
                        token=self.admin_token,
                        expect_error=True,
                        path=path,
                        slot=f"main:{refused}",
                        **options,
                    )
                    self.assertIn(slot, answer)
        self.assertEqual(
            self.upload(path, token=self.outsider_token, slot=slot).status_code, 403
        )
        self.assertFalse(template.world_images.exists())

        self.upload(path, token=self.admin_token, copyright="Main")
        for color, painter in (("red", "One"), ("blue", "Two")):
            buffer = io.BytesIO()
            Image.new("RGBA", (4, 6), color).save(buffer, format="PNG")
            answer = self.call(
                "image_upload_url",
                token=self.admin_token,
                path=path,
                slot=slot,
                copyright=painter,
            )
            url = urlsplit(re.search(r"https?://\S+", answer)[0]).path
            response = self.client.put(url, buffer.getvalue(), content_type="image/png")
            self.assertEqual(response.status_code, 200)
            row = template.world_images.get()
            self.assertEqual((row.world, row.image_copyright), (world, painter))
            with row.image.open() as file:
                self.assertEqual(file.read(), buffer.getvalue())
        template.refresh_from_db()
        self.assertEqual(template.image_copyright, "Main")

        doc = self.read(path)
        self.assertEqual(list(doc["world_images"]), [world.identifier])
        self.assertIn(row.image.url, doc["world_images"][world.identifier])
        text = self.read(self.path_)["text"]
        self.assertIn(template.image.url, text)
        self.assertRegex(
            text, rf"\[image in {world.identifier}\]\(\S*{re.escape(row.image.url)}\)"
        )

        # Homebrew follows the rights of its other fields.
        self.brewed_template.extensions.set([epoch])
        path = f"/templates/{self.brewed_template.pk}.md"
        response = self.upload(path, token=self.gm_token, slot=slot)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.brewed_template.world_images.get().world, world)

    def test_image_slots_and_images_hide_the_worlds_the_reader_may_not_see(self):
        secret = Extension.objects.create(
            name_de="Geheim", identifier="secret-world", type="w"
        )
        World.objects.create(
            name_de="Geheimwelt",
            slug="secret",
            extension=secret,
            visibility=World.Visibility.PRIVATE,
        )
        brewed = self.brewed_template
        brewed.extensions.set([self.core])
        path, slot = f"/templates/{brewed.pk}.md", "main:secret-world"

        slots = self.read(path, token=self.gm_token)["image_slots"]
        self.assertIn("main", slots)
        self.assertNotIn(slot, slots)
        for tool, options in (
            ("image_upload_url", {}),
            ("upload_image", {"data": base64.b64encode(image_bytes()).decode()}),
        ):
            for name in (slot, "main:nowhere"):
                with self.subTest(tool=tool, name=name):
                    answer = self.call(
                        tool,
                        token=self.gm_token,
                        expect_error=True,
                        path=path,
                        slot=name,
                        **options,
                    )
                    # It names the slot asked for, and lists none of that name.
                    self.assertIn(f"Unknown image slot '{name}'", answer)
                    self.assertNotIn(
                        "secret-world", answer.partition("image_slots:")[2]
                    )
        self.assertEqual(
            self.upload(path, token=self.gm_token, slot=slot).status_code, 400
        )
        self.assertFalse(brewed.world_images.exists())

        # The images there are, in the template's and its lineage's document.
        self.lineage.variants.add(self.template)
        path = f"/templates/{self.template.pk}.md"
        response = self.upload(path, token=self.admin_token, slot=slot)
        self.assertEqual(response.status_code, 200)
        url = self.template.world_images.get().image.url
        for document in (path, self.path_):
            for token, visible in (
                (self.outsider_token, False),
                (self.admin_token, True),
            ):
                with self.subTest(document=document, visible=visible):
                    text = self.call("read", path=document, token=token)
                    self.assertEqual("secret-world" in text, visible)
                    self.assertEqual(url in text, visible)

    def test_only_superusers_hide_a_canon_template_in_worlds(self):
        world = self.campaign.world_extension
        path = f"/templates/{self.template.pk}.md"

        def write(value, path=path, token=self.admin_token, expect_error=False):
            return self.write(path, {"hidden_in_worlds": value}, token, expect_error)

        self.assertIn(
            "hidden_in_worlds", self.read(path, token=self.admin_token)["fields"]
        )
        write([world.identifier])
        self.assertEqual(self.template.hidden_in_worlds.get(), world)
        doc = self.read(path, token=self.admin_token)
        self.assertEqual(doc["hidden_in_worlds"], [world.identifier])
        self.assertNotIn("hidden_in_worlds", self.read(path, token=self.gm_token))
        brewed = f"/templates/{self.brewed_template.pk}.md"
        for options in (
            {"value": [self.core.identifier]},
            {"value": world.identifier},
            {"value": [], "path": brewed},
            {"value": [], "path": brewed, "token": self.gm_token},
        ):
            with self.subTest(options=options):
                self.assertIn("hidden_in_worlds: ", write(**options, expect_error=True))
        write([])
        self.assertFalse(self.template.hidden_in_worlds.exists())

    def test_a_lineage_cannot_be_deleted(self):
        """``Character.lineage`` cascades: its characters would go too."""
        characters = Character.objects.filter(lineage=self.lineage).count()
        self.assertTrue(characters)
        text = self.call(
            "delete", path=self.path_, token=self.admin_token, expect_error=True
        )
        self.assertIn("cannot be deleted", text)
        self.assertTrue(Lineage.objects.filter(pk=self.lineage.pk).exists())
        self.assertEqual(
            Character.objects.filter(lineage=self.lineage).count(), characters
        )
