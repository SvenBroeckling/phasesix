import os
import shutil
import tempfile
import time
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import override_settings
from django.urls import reverse
from sorl.thumbnail import get_thumbnail

from apps.forum.models import Board, Post, Thread
from apps.plots.management.commands.randomize_plot_image_names import Command
from apps.plots.models import Handout, Location, Plot, PlotElement
from apps.plots.tests.test_plots import OwnPlotTestCase
from apps.plots.uploads import has_random_name
from apps.search.models import SearchDocument
from apps.table_phasesix.tests.utils import image_bytes


class PlotImageNameTests(OwnPlotTestCase):
    def setUp(self):
        super().setUp()
        media_root = tempfile.mkdtemp(prefix="plot-image-names-")
        self.addCleanup(shutil.rmtree, media_root, ignore_errors=True)
        override = override_settings(MEDIA_ROOT=media_root)
        override.enable()
        self.addCleanup(override.disable)
        self.media_root = Path(media_root)

    def old_file(self, name):
        """A file as it was stored under the name of its upload, three days ago."""
        default_storage.save(name, ContentFile(image_bytes()))
        self.age(name)
        return name

    def age(self, name):
        then = time.time() - 72 * 3600
        os.utime(self.media_root / name, (then, then))

    def handout(self, image, name="Letter"):
        return Handout.objects.create(plot=self.plot, name=name, image=image)

    def rename(self, *args):
        out = StringIO()
        call_command("randomize_plot_image_names", *args, stdout=out, stderr=out)
        return out.getvalue()

    def image_name(self, obj, field="image"):
        obj.refresh_from_db()
        return getattr(obj, field).name

    def test_uploads_and_copies_get_random_names(self):
        element = PlotElement.objects.create(plot=self.plot, name="Scene")
        for kind, model in (("handout", Handout), ("location", Location)):
            with self.subTest(kind=kind):
                response = self.client.post(
                    reverse(
                        f"plots:create_{kind}", kwargs={"plot_element_pk": element.pk}
                    ),
                    {
                        "name": "Cellar",
                        "image": SimpleUploadedFile("The-Butler.PNG", image_bytes()),
                    },
                )
                self.assertLess(response.status_code, 400)
                name = model.objects.get(name="Cellar").image.name
                self.assertTrue(name.startswith(f"plot_{kind}_images/"), name)
                self.assertTrue(name.endswith(".png"), name)
                self.assertTrue(has_random_name(name), name)
        self.plot.image.save("cover.png", ContentFile(image_bytes()))
        self.plot.backdrop_image.save("wide.png", ContentFile(image_bytes()))

        copy = self.plot.clone()

        for original, copied in (
            (self.plot.image, copy.image),
            (self.plot.backdrop_image, copy.backdrop_image),
            (self.plot.handouts.get().image, copy.handouts.get().image),
            (self.plot.locations.get().image, copy.locations.get().image),
        ):
            with self.subTest(original=original.name):
                self.assertTrue(has_random_name(original.name))
                self.assertTrue(has_random_name(copied.name))
                self.assertNotEqual(original.name, copied.name)
                self.assertEqual(
                    os.path.dirname(original.name), os.path.dirname(copied.name)
                )

    def test_clear_unused_images_knows_the_folders(self):
        self.plot.image.save("cover.png", ContentFile(image_bytes()))
        self.plot.backdrop_image.save("wide.png", ContentFile(image_bytes()))
        handout, location = Handout(plot=self.plot), Location(plot=self.plot)
        for item in (handout, location):
            item.image.save("map.png", ContentFile(image_bytes()))
        used = [
            self.plot.image.name,
            self.plot.backdrop_image.name,
            handout.image.name,
            location.image.name,
        ]
        unused = [self.old_file(f"{os.path.dirname(name)}/orphan.png") for name in used]
        for name in used:
            self.age(name)
        out = StringIO()

        call_command("clear_unused_images", "--delete", stdout=out, stderr=out)

        self.assertNotIn("Skipping plots", out.getvalue())
        for name in used:
            self.assertTrue(default_storage.exists(name), name)
        for name in unused:
            self.assertFalse(default_storage.exists(name), name)

    def test_command_renames_guessable_names(self):
        names = {
            (self.handout("plot_handout_images/letter.png"), "image"),
            # The UUID of a table object, which players may know.
            (
                self.handout(
                    "plot_handout_images/0f8fad5bd9cb469fa16570867728950e.png"
                ),
                "image",
            ),
            (self.plot, "image"),
            (self.plot, "backdrop_image"),
        }
        self.plot.image = "plot_images/cover.png"
        self.plot.backdrop_image = "plot_backdrop_images/wide.png"
        self.plot.save()
        old = {(obj, field): getattr(obj, field).name for obj, field in names}
        for name in old.values():
            self.old_file(name)
        SearchDocument.objects.update_or_create(
            kind="plot",
            object_id=self.plot.pk,
            lang="de",
            defaults={"title": "Moor", "url": "/", "image": "plot_images/cover.png"},
        )
        thumbnail = get_thumbnail("plot_handout_images/letter.png", "5x5").name
        unused = self.old_file("plot_handout_images/replaced.png")
        random = Handout(plot=self.plot, name="New")
        random.image.save("new.png", ContentFile(image_bytes()))

        output = self.rename()

        self.assertIn("would rename 4 images, would delete 5 old files", output)
        for (obj, field), name in old.items():
            self.assertEqual(self.image_name(obj, field), name)
            self.assertTrue(default_storage.exists(name))
        self.assertTrue(default_storage.exists(thumbnail))
        self.assertTrue(default_storage.exists(unused))

        output = self.rename("--rename")

        self.assertIn("Renamed 4 images, deleted 5 old files; 0 old files", output)
        for (obj, field), name in old.items():
            new = self.image_name(obj, field)
            self.assertTrue(has_random_name(new), new)
            self.assertEqual(os.path.dirname(new), os.path.dirname(name))
            self.assertTrue(default_storage.exists(new))
            self.assertFalse(default_storage.exists(name))
        self.assertEqual(
            SearchDocument.objects.get(kind="plot", object_id=self.plot.pk).image,
            self.plot.image.name,
        )
        self.assertFalse(default_storage.exists(thumbnail))
        self.assertFalse(default_storage.exists(unused))
        kept = random.image.name
        self.assertEqual(self.image_name(random), kept)
        self.assertIn("Renamed 0 images, deleted 0 old files", self.rename("--rename"))

    def test_command_keeps_old_files_that_are_still_named(self):
        shared = self.old_file("plot_handout_images/shared.png")
        first, second = self.handout(shared), self.handout(shared)
        cover = self.old_file("plot_images/cover.png")
        Plot.objects.filter(pk=self.plot.pk).update(image=cover)
        self.Campaign.objects.filter(pk=self.campaign.pk).update(image=cover)
        linked = self.old_file("plot_handout_images/Brücke.png")
        in_text = self.handout(linked)
        thumbnailed = self.old_file("plot_handout_images/seal.png")
        self.handout(thumbnailed)
        thumbnail = get_thumbnail(thumbnailed, "5x5").name
        post = Post.objects.create(
            thread=Thread.objects.create(
                board=Board.objects.create(name="General", language="de"), name="Map"
            ),
            text="![](/media/plot_handout_images/Br%C3%BCcke.png) "
            f"![](/media/{thumbnail})",
        )
        gone = self.handout("plot_handout_images/gone.png")

        for args in ((), ("--rename",), ("--rename",)):
            with self.subTest(args=args):
                output = self.rename(*args)
                self.assertIn("3 old files stay, 1 files missing, 0 failed", output)
                self.assertIn(
                    f"{cover}, named by campaigns.Campaign.image {self.campaign.pk}",
                    output,
                )
                self.assertIn(f"{linked}, named by forum.Post.text {post.pk}", output)
                self.assertIn(
                    f"{thumbnailed}, named by forum.Post.text {post.pk}", output
                )
                self.assertIn("File missing, row left as it is", output)

        names = {self.image_name(first), self.image_name(second)}
        self.assertEqual(len(names), 2)
        for name in (*names, self.image_name(in_text), self.image_name(self.plot)):
            self.assertTrue(has_random_name(name), name)
            self.assertTrue(default_storage.exists(name))
        self.assertFalse(default_storage.exists(shared))
        for name in (cover, linked, thumbnailed, thumbnail):
            self.assertTrue(default_storage.exists(name), name)
        self.assertEqual(self.image_name(gone), "plot_handout_images/gone.png")

    def test_command_keeps_a_file_whose_old_name_was_saved_back(self):
        old = self.old_file("plot_handout_images/letter.png")
        stale = self.handout(old)
        uses = Command.uses

        def save_back(command, *args, **kwargs):
            found = uses(command, *args, **kwargs)
            # A request that loaded the whole row before the renaming.
            stale.save()
            return found

        with patch.object(Command, "uses", save_back):
            output = self.rename("--rename")

        self.assertIn(
            f"Old file stays: {old}, named by plots.Handout.image {stale.pk}", output
        )
        self.assertIn("deleted 0 old files; 1 old files stay", output)
        self.assertEqual(self.image_name(stale), old)
        self.assertTrue(default_storage.exists(old))

        self.rename("--rename")
        self.assertTrue(has_random_name(self.image_name(stale)))
        self.assertFalse(default_storage.exists(old))

    def test_command_goes_on_after_an_abort_and_a_change_in_between(self):
        handouts = [
            self.handout(self.old_file(f"plot_handout_images/{number}.png"))
            for number in range(3)
        ]
        rename = Command.rename

        def abort(command, model, field, pk, name):
            if pk == handouts[1].pk:
                raise KeyboardInterrupt
            return rename(command, model, field, pk, name)

        with (
            patch.object(Command, "rename", abort),
            self.assertRaises(KeyboardInterrupt),
        ):
            self.rename("--rename")
        for handout in handouts:
            self.assertTrue(default_storage.exists(self.image_name(handout)))

        replaced = self.old_file("plot_handout_images/other.png")

        def replace(command, model, field, pk, name):
            if pk == handouts[2].pk:
                Handout.objects.filter(pk=pk).update(image=replaced)
            return rename(command, model, field, pk, name)

        with patch.object(Command, "rename", replace):
            output = self.rename("--rename")
        self.assertIn("Changed meanwhile, skipped", output)
        self.assertEqual(self.image_name(handouts[2]), replaced)
        self.assertTrue(default_storage.exists(replaced))

        self.rename("--rename")

        left = {
            path.name for path in (self.media_root / "plot_handout_images").iterdir()
        }
        self.assertEqual(
            left, {os.path.basename(self.image_name(handout)) for handout in handouts}
        )
        self.assertTrue(all(map(has_random_name, left)))
