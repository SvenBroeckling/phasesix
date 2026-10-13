import os
import posixpath

from django.apps import apps
from django.conf import settings
from django.core.management.base import BaseCommand
from django.db.models import FileField

from phasesix.models import image_upload_path

# Top level MEDIA_ROOT directories that belong to no FileField but must stay.
PROTECTED_DIRS = {"cache"}  # sorl-thumbnail cache


def normalize_path(path):
    path = posixpath.normpath(path.replace(os.sep, "/"))
    while path.startswith("./"):
        path = path[2:]
    return "" if path == "." else path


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
        "Reports files in FileField and ImageField upload directories that no "
        "field references. Runs as a dry run unless --delete is given."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--delete",
            action="store_true",
            help="Actually delete the unused files instead of only listing them.",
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
            names = (
                model._default_manager.exclude(**{f"{field.attname}__isnull": True})
                .exclude(**{field.attname: ""})
                .values_list(field.attname, flat=True)
                .distinct()
            )
            referenced.update(normalize_path(name) for name in names)
        return referenced

    def upload_directory(self, model, field):
        """The MEDIA_ROOT relative directory a field uploads to, or None."""
        upload_to = field.upload_to
        if callable(upload_to):
            if upload_to is image_upload_path:
                directory = getattr(model, "image_upload_to", None) or ""
            else:
                try:
                    directory = posixpath.dirname(field.generate_filename(model(), "x"))
                except Exception:
                    return None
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
        media_root = settings.MEDIA_ROOT
        referenced = self.referenced_paths()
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

        stats = {}
        for directory, owners in scan_roots.items():
            full_directory = os.path.join(media_root, directory)
            if not os.path.isdir(full_directory):
                continue
            count = size = 0
            for root, _dirs, files in os.walk(full_directory):
                for filename in sorted(files):
                    file_path = os.path.join(root, filename)
                    relative_path = normalize_path(
                        os.path.relpath(file_path, media_root)
                    )
                    if relative_path in referenced:
                        continue
                    file_size = os.lstat(file_path).st_size
                    if delete:
                        os.remove(file_path)
                        self.stdout.write(f"Deleted: {relative_path}")
                    else:
                        self.stdout.write(f"Would delete: {relative_path}")
                    count += 1
                    size += file_size
            if count:
                stats[directory] = (owners, count, size)

        self.write_summary(stats, delete)
        self.write_unowned_directories(media_root, scan_roots)

    def write_summary(self, stats, delete):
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

        if delete:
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
