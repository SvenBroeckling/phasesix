import posixpath
import re
import time
from collections import defaultdict
from urllib.parse import unquote

from cachalot.api import cachalot_disabled
from django.core.files.storage import default_storage
from django.core.management.base import BaseCommand
from django.db import connection, transaction
from sorl.thumbnail import default as sorl
from sorl.thumbnail import delete as delete_thumbnails
from sorl.thumbnail.images import ImageFile

from apps.plots.models import Handout, Location, Plot
from apps.plots.uploads import has_random_name, random_name
from apps.portal.management.commands.clear_unused_images import (
    DEFAULT_MIN_AGE_HOURS,
)
from apps.portal.management.commands.clear_unused_images import (
    Command as ClearUnusedImages,
)
from apps.search.models import SearchDocument

IMAGE_FIELDS = (
    (Handout, "image"),
    (Location, "image"),
    (Plot, "image"),
    (Plot, "backdrop_image"),
)


def spellings(text):
    """``text`` as stored, with its JSON escapes and with its URL quoting undone."""
    unescaped = re.sub(
        r"\\u([0-9a-fA-F]{4})", lambda match: chr(int(match[1], 16)), text
    )
    return {text, unescaped, unquote(text), unquote(unescaped)}


class Command(BaseCommand):
    help = (
        "Gives the images of plots, locations and handouts that still have the name of "
        "the uploaded file a random one, so nobody can guess the address of a hidden "
        "image. Only reports unless --rename is given. Copies each file, saves the row "
        "and deletes the old files with their thumbnails at the end, except those that "
        "another row or a text still names; it lists them. Can be run again at any time."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--rename",
            action="store_true",
            help="Actually rename the files instead of only listing them.",
        )

    def handle(self, *args, rename=False, **options):
        self.scanner = ClearUnusedImages()
        rows = self.guessable_rows()
        old_names = set(rows) | self.leftovers()
        missing = {name for name in rows if not default_storage.exists(name)}
        failed = renamed = 0

        for name, owners in sorted(rows.items()):
            for model, field, pk in owners:
                label = f"{model._meta.label}.{field} {pk}: {name}"
                if name in missing:
                    self.stdout.write(f"File missing, row left as it is: {label}")
                elif not rename:
                    renamed += 1
                    self.stdout.write(f"Would rename: {label}")
                else:
                    try:
                        done = self.rename(model, field, pk, name)
                    except OSError as error:
                        failed += 1
                        self.stdout.write(f"Failed, row left as it is: {label}")
                        self.stderr.write(str(error))
                        continue
                    renamed += done
                    self.stdout.write(
                        f"Renamed: {label}"
                        if done
                        else f"Changed meanwhile, skipped: {label}"
                    )

        # Looked up after the renaming, so a row saved with its old name in the
        # meantime keeps its file.
        uses = self.uses(old_names - missing, ignore_targets=not rename)
        deleted = 0
        for name in sorted(old_names - missing):
            if rename and name not in uses:
                # The thumbnails first: after an abort the file is still there and
                # the next run finds both again.
                delete_thumbnails(name, delete_file=False)
                # Again right before the deletion: a request that loaded its row
                # before the renaming may have saved the old name back by now.
                uses.update(self.file_uses([name]))
            if name in uses:
                self.stdout.write(
                    f"Old file stays: {name}, named by {', '.join(uses[name])}"
                )
                continue
            deleted += 1
            if rename:
                default_storage.delete(name)
            elif name not in rows:
                self.stdout.write(f"Would delete, nothing uses it: {name}")

        self.stdout.write(
            self.style.SUCCESS(
                f"{'Renamed' if rename else 'Dry run: would rename'} {renamed} images, "
                f"{'deleted' if rename else 'would delete'} {deleted} old files; "
                f"{len(uses)} old files stay, {len(missing)} files missing, "
                f"{failed} failed."
            )
        )
        self.stdout.write(
            "Links to the old addresses from outside the database (chats, bookmarks, "
            "pages still open) stop working."
            if rename
            else "Run with --rename to change the files."
        )

    def guessable_rows(self):
        """``{file name: [(model, field, pk)]}`` of the images without a random name."""
        rows = defaultdict(list)
        for model, field in IMAGE_FIELDS:
            images = (
                model._base_manager.exclude(**{f"{field}__isnull": True})
                .exclude(**{field: ""})
                .order_by("pk")
                .values_list("pk", field)
            )
            for pk, name in images:
                if not has_random_name(name):
                    rows[name].append((model, field, pk))
        return rows

    def leftovers(self):
        """Old files of the upload folders, such as an aborted run or a replaced
        image leaves behind. As in ``clear_unused_images``, young ones don't count."""
        newest = time.time() - DEFAULT_MIN_AGE_HOURS * 3600
        names = set()
        for model, field in IMAGE_FIELDS:
            folder = model._meta.get_field(field).upload_to.directory
            if not default_storage.exists(folder):
                continue
            for filename in default_storage.listdir(folder)[1]:
                name = posixpath.join(folder, filename)
                if (
                    not has_random_name(name)
                    and default_storage.get_modified_time(name).timestamp() < newest
                ):
                    names.add(name)
        return names

    def rename(self, model, field, pk, name):
        """Copy the file to a random name and put that into the row; False if the row
        got another image in the meantime."""
        with default_storage.open(name, "rb") as source:
            new_name = default_storage.save(
                posixpath.join(posixpath.dirname(name), random_name(name)), source
            )
        with transaction.atomic():
            # An update of this one column: no other change to the row gets lost.
            updated = model._base_manager.filter(pk=pk, **{field: name}).update(
                **{field: new_name}
            )
            if updated and model is Plot:
                # The search index keeps the name of a master plot's image.
                SearchDocument.objects.filter(
                    kind="plot", object_id=pk, image=name
                ).update(image=new_name)
        if not updated:
            default_storage.delete(new_name)
        return bool(updated)

    def file_uses(self, names, ignore_targets=False):
        """The part of ``uses`` that file fields make up, always from the database."""
        uses = defaultdict(list)
        with cachalot_disabled():
            for model, field in self.scanner.file_fields():
                if model._meta.proxy or (
                    ignore_targets and (model, field.name) in IMAGE_FIELDS
                ):
                    continue
                for pk, name in model._base_manager.filter(
                    **{f"{field.name}__in": names}
                ).values_list("pk", field.name):
                    uses[name].append(f"{model._meta.label}.{field.name} {pk}")
        return uses

    def uses(self, names, ignore_targets=False):
        """``{name: [where]}`` for the ``names`` that a file field or a text names, or
        whose thumbnails a text names. ``ignore_targets`` leaves out the rows a real
        run would rename."""
        uses = self.file_uses(names, ignore_targets)
        if not names:
            return uses

        sought = {name: name for name in names}
        for name in names:
            for thumbnail in self.thumbnails(name):
                sought[thumbnail] = name
        folders = {posixpath.dirname(path) for path in sought}
        # Thumbnails lie in folders of their own (``cache/ab/cd``).
        folders = {path.split("/")[0] for path in folders}
        pattern = f"({'|'.join(re.escape(folder) for folder in sorted(folders))})/"
        quote = connection.ops.quote_name
        with connection.cursor() as cursor:
            for model, field in self.scanner.text_fields():
                if model is SearchDocument and field.name == "image":
                    continue
                column, table = quote(field.column), quote(model._meta.db_table)
                pk_column = quote(model._meta.pk_fields[0].column)
                cursor.execute(
                    f"SELECT {pk_column}::text, {column}::text FROM {table} "
                    f"WHERE {column}::text ~ %s",
                    [pattern],
                )
                for pk, value in cursor.fetchall():
                    texts = spellings(value)
                    where = f"{model._meta.label}.{field.name} {pk}"
                    for path, name in sought.items():
                        if where not in uses.get(name, ()) and any(
                            path in text for text in texts
                        ):
                            uses[name].append(where)
        return uses

    def thumbnails(self, name):
        """The names of the thumbnails made of the image ``name``."""
        store = sorl.kvstore
        keys = store._get(ImageFile(name).key, identity="thumbnails") or []
        return [image.name for image in map(store._get, keys) if image is not None]
