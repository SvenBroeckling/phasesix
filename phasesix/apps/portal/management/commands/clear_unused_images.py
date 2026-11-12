import contextlib
import os
import posixpath
import re
import time
import unicodedata
from urllib.parse import unquote

from django.apps import apps
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, models
from django.db.models import FileField

from phasesix.models import image_upload_path

# Top level MEDIA_ROOT directories that belong to no FileField but must stay:
# the sorl-thumbnail cache and static_thumbnail()'s cache.
PROTECTED_DIRS = {"cache", "static_thumbnails"}

# Text and JSON columns that name files without keeping them in use: the sorl
# thumbnail index lists every image it ever thumbnailed and its cache files.
IGNORED_TEXT_MODELS = {"thumbnail.kvstore"}

# Files younger than this are never deleted: an upload can be written before
# the row that references it is committed.
DEFAULT_MIN_AGE_HOURS = 48

# The brake: a run that would delete more than this share of the files (or of
# the bytes) in the scanned directories deletes nothing and reports instead,
# so a broken reference query can never wipe the media. Below
# BRAKE_MIN_FILES files it never triggers.
DEFAULT_MAX_SHARE = 0.1
BRAKE_MIN_FILES = 50


def normalize_path(path):
    path = posixpath.normpath(path.replace(os.sep, "/"))
    while path.startswith("./"):
        path = path[2:]
    return "" if path == "." else path


def path_variants(path):
    """``path`` as stored and in Unicode NFC, so a name the file system keeps
    decomposed still matches the reference."""
    path = normalize_path(path)
    return {path, unicodedata.normalize("NFC", path)}


def is_inside(path, directory):
    return path == directory or path.startswith(directory + "/")


def directory_size(path):
    size = 0
    for root, _dirs, files in os.walk(path):
        for filename in files:
            try:
                size += os.lstat(os.path.join(root, filename)).st_size
            except OSError:
                pass
    return size


def megabytes(size):
    return size / 1024 / 1024


class Command(BaseCommand):
    help = (
        "Reports files in FileField and ImageField upload directories that nothing "
        "references: no file field of any model, and no text or JSON field (markdown "
        "links, revision history, table data). Runs as a dry run unless --delete is "
        f"given. Never deletes files younger than --min-age hours (default "
        f"{DEFAULT_MIN_AGE_HOURS}), and deletes nothing if more than --max-share of the "
        f"scanned files or bytes would go (default {DEFAULT_MAX_SHARE:.0%})."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--delete",
            action="store_true",
            help="Actually delete the unused files instead of only listing them.",
        )
        parser.add_argument(
            "--min-age",
            type=float,
            default=DEFAULT_MIN_AGE_HOURS,
            metavar="HOURS",
            help="Keep files modified within this many hours "
            f"(default {DEFAULT_MIN_AGE_HOURS}).",
        )
        parser.add_argument(
            "--max-share",
            type=float,
            default=DEFAULT_MAX_SHARE,
            metavar="FRACTION",
            help="Delete nothing if more than this share of the scanned files or "
            f"bytes would go (default {DEFAULT_MAX_SHARE}; 1 turns the brake off, "
            "e.g. for a first cleanup after checking the dry run).",
        )

    def file_fields(self):
        for model in apps.get_models():
            for field in model._meta.concrete_fields:
                if isinstance(field, FileField):
                    yield model, field

    def referenced_paths(self):
        """Every file name stored in any FileField of any model."""
        referenced = set()
        for model, field in self.file_fields():
            if model._meta.proxy:
                continue
            # The base manager: a default manager that hides rows must not
            # hide the files they use.
            names = (
                model._base_manager.exclude(**{f"{field.attname}__isnull": True})
                .exclude(**{field.attname: ""})
                .values_list(field.attname, flat=True)
                .distinct()
            )
            for name in names:
                referenced |= path_variants(name)
        return referenced

    def text_fields(self):
        for model in apps.get_models():
            meta = model._meta
            if (
                meta.proxy
                or not meta.managed
                or meta.label_lower in IGNORED_TEXT_MODELS
            ):
                continue
            for field in meta.concrete_fields:
                if isinstance(field, FileField):
                    continue
                if isinstance(
                    field, (models.CharField, models.TextField, models.JSONField)
                ):
                    yield model, field

    def text_referenced_paths(self, roots):
        """Paths below ``roots`` named in any Char, Text or JSON field: markdown
        image links (``/media/forum_images/…``), file names in revision history
        or in JSON data. They keep their files even without a file field."""
        if not roots:
            return set()
        alternatives = "|".join(re.escape(root) for root in sorted(roots))
        # A path starts at a root directory not glued to a preceding name
        # (``/media/`` or a quote may precede it) and runs to a delimiter.
        path_re = re.compile(
            rf"(?<![\w.-])((?:{alternatives})/[^\s\"'()<>\[\]?#\\,|]+)"
        )
        sql_re = rf"({alternatives})/"
        quote = connection.ops.quote_name
        referenced = set()
        with connection.cursor() as cursor:
            for model, field in self.text_fields():
                column, table = quote(field.column), quote(model._meta.db_table)
                cursor.execute(
                    f"SELECT {column}::text FROM {table} WHERE {column}::text ~ %s",
                    [sql_re],
                )
                for (value,) in cursor.fetchall():
                    for match in path_re.finditer(value or ""):
                        path = match.group(1).rstrip(".:;")
                        referenced |= path_variants(path) | path_variants(unquote(path))
        return referenced

    def upload_directory(self, model, field):
        """The MEDIA_ROOT relative directory a field uploads to, or None."""
        upload_to = field.upload_to
        if callable(upload_to):
            if upload_to is image_upload_path:
                directory = getattr(model, "image_upload_to", None) or ""
            else:
                try:
                    generated = field.generate_filename(model(), "x")
                except Exception:
                    return None
                # Keep the fixed part: ``table/<pk>/x`` of an unsaved instance
                # is ``table/None/x``, and its directory is ``table``.
                parts = []
                for part in posixpath.dirname(generated).split("/"):
                    if part == "None":
                        break
                    parts.append(part)
                directory = "/".join(parts)
        else:
            # Keep only the fixed part of strftime style paths like "files/%Y/%m".
            parts = []
            for part in str(upload_to).split("/"):
                if "%" in part:
                    break
                parts.append(part)
            directory = "/".join(parts)
        directory = normalize_path(directory)
        return directory or None

    def owned_directories(self):
        """Map each scanned directory to the fields that upload into it."""
        directories = {}
        for model, field in self.file_fields():
            directory = self.upload_directory(model, field)
            label = f"{model._meta.label}.{field.name}"
            if directory is None:
                self.stderr.write(
                    self.style.WARNING(
                        f"Skipping {label}: cannot resolve its upload directory"
                    )
                )
                continue
            if directory.split("/")[0] in PROTECTED_DIRS:
                self.stderr.write(
                    self.style.WARNING(
                        f"Skipping {label}: {directory} is a protected directory"
                    )
                )
                continue
            directories.setdefault(directory, set()).add(label)
        return directories

    def handle(self, *args, **options):
        delete = options["delete"]
        min_age = options["min_age"] * 3600
        max_share = options["max_share"]
        if min_age < 0 or not 0 < max_share <= 1:
            raise CommandError("--min-age must be >= 0 and --max-share in (0, 1].")
        media_root = settings.MEDIA_ROOT
        directories = self.owned_directories()

        # Nested directories are scanned as part of their outermost parent.
        scan_roots = {}
        for directory in sorted(directories):
            parent = next(
                (root for root in scan_roots if is_inside(directory, root)), None
            )
            if parent is None:
                scan_roots[directory] = set(directories[directory])
            else:
                scan_roots[parent] |= directories[directory]

        file_referenced = self.referenced_paths()
        text_referenced = self.text_referenced_paths(scan_roots)

        now = time.time()
        candidates = {}
        scanned_count = scanned_size = too_young = text_kept = 0
        for directory in scan_roots:
            full_directory = os.path.join(media_root, directory)
            if not os.path.isdir(full_directory):
                continue
            for root, _dirs, files in os.walk(full_directory):
                for filename in sorted(files):
                    file_path = os.path.join(root, filename)
                    relative_path = normalize_path(
                        os.path.relpath(file_path, media_root)
                    )
                    stat = os.lstat(file_path)
                    scanned_count += 1
                    scanned_size += stat.st_size
                    variants = path_variants(relative_path)
                    if variants & file_referenced:
                        continue
                    if variants & text_referenced:
                        text_kept += 1
                        continue
                    if now - stat.st_mtime < min_age:
                        too_young += 1
                        continue
                    candidates.setdefault(directory, []).append(
                        (relative_path, file_path, stat.st_size)
                    )

        count = sum(len(files) for files in candidates.values())
        size = sum(
            file_size for files in candidates.values() for *_, file_size in files
        )
        brake = count > BRAKE_MIN_FILES and (
            count > max_share * scanned_count or size > max_share * scanned_size
        )

        stats = {}
        for directory, files in candidates.items():
            for relative_path, file_path, _size in files:
                if delete and not brake:
                    # Gone already: another run (a retried task) was first.
                    with contextlib.suppress(FileNotFoundError):
                        os.remove(file_path)
                    self.stdout.write(f"Deleted: {relative_path}")
                else:
                    self.stdout.write(f"Would delete: {relative_path}")
            stats[directory] = (
                scan_roots[directory],
                len(files),
                sum(file_size for *_, file_size in files),
            )

        self.write_summary(stats, delete and not brake)
        self.stdout.write(
            f"Scanned {scanned_count} files ({megabytes(scanned_size):.2f} MB) in "
            f"{len(scan_roots)} directories; {len(file_referenced)} file field "
            f"references; kept {text_kept} files named only in text or JSON fields "
            f"and {too_young} files younger than {options['min_age']:g} hours."
        )
        self.write_unowned_directories(media_root, scan_roots)
        if brake:
            message = (
                f"Brake: {count} files ({megabytes(size):.2f} MB) are more than "
                f"{max_share:.0%} of the scanned {scanned_count} files "
                f"({megabytes(scanned_size):.2f} MB). "
            )
            if delete:
                raise CommandError(
                    message + "Nothing was deleted. Check the dry run, then run once "
                    "with a higher --max-share if the list is right."
                )
            self.stdout.write(
                self.style.WARNING(message + "--delete would refuse to run.")
            )

    def write_summary(self, stats, deleted):
        total_count = sum(count for _owners, count, _size in stats.values())
        total_size = sum(size for _owners, _count, size in stats.values())
        if stats:
            self.stdout.write("\nUnused files per directory:")
            self.stdout.write("-" * 72)
            self.stdout.write(f"{'Directory':<40} {'Count':>10} {'Size (MB)':>12}")
            self.stdout.write("-" * 72)
            for directory in sorted(stats):
                owners, count, size = stats[directory]
                self.stdout.write(
                    f"{directory:<40} {count:>10} {megabytes(size):>12.2f}"
                )
                self.stdout.write(f"  fields: {', '.join(sorted(owners))}")
            self.stdout.write("-" * 72)

        if deleted:
            message = f"Total: deleted {total_count} files, freed {megabytes(total_size):.2f} MB"
        else:
            message = (
                f"Dry run: {total_count} unused files, {megabytes(total_size):.2f} MB. "
                "Run with --delete to remove them."
            )
        self.stdout.write(self.style.SUCCESS(message))

    def write_unowned_directories(self, media_root, scan_roots):
        if not os.path.isdir(media_root):
            return
        owned_top_level = {directory.split("/")[0] for directory in scan_roots}
        unowned = sorted(
            entry
            for entry in os.listdir(media_root)
            if os.path.isdir(os.path.join(media_root, entry))
            and entry not in owned_top_level
        )
        if not unowned:
            return
        self.stdout.write("\nDirectories not owned by any field (left untouched):")
        for entry in unowned:
            size = directory_size(os.path.join(media_root, entry))
            note = " (protected)" if entry in PROTECTED_DIRS else ""
            self.stdout.write(f"  {entry:<40} {megabytes(size):>12.2f} MB{note}")
