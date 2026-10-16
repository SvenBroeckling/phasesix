"""Turning a link or an uploaded .glb into a TableProp.

New props are created inactive, so an admin reviews them (live preview on the
change form) before the table offers them. Smart defaults fill everything:
the site's name in every language, the size from the model's bounding box,
the credits, the thumbnail as preview and the worlds the admin picked last.

Importing a link again (same ``source_url``) updates the model, the preview
and the credits, and keeps what the admin edited: names, size, light, worlds
and whether it is active.
"""

import io
from dataclasses import dataclass

from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from django.db import transaction
from django.utils.text import slugify
from django.utils.translation import gettext as _
from PIL import Image, UnidentifiedImageError

from apps.rules.models import Extension
from apps.table.models import TableProp
from apps.table.prop_import import glb
from apps.table.prop_import.fetch import FetchError
from apps.table.prop_import.sources import (
    ImportRefused,
    Remote,
    max_model_bytes,
    site_by_key,
    site_for,
    thumbnail,
)

MAX_PREVIEW_PIXELS = 4096 * 4096


@dataclass
class Result:
    link: str
    prop: TableProp | None = None
    created: bool = False
    error: str = ""

    @property
    def ok(self):
        return self.prop is not None


def default_extensions():
    """Every world, when the admin has no last choice."""
    return list(Extension.objects.filter(type="w"))


def unique_identifier(name, exclude=None):
    base = slugify(name)[:50].strip("-") or "prop"
    identifier, number = base, 2
    queryset = (
        TableProp.objects.exclude(pk=exclude.pk) if exclude else TableProp.objects
    )
    while queryset.filter(identifier=identifier).exists():
        identifier = f"{base}-{number}"
        number += 1
    return identifier


def preview_file(data, name):
    """The thumbnail as a stored image, or None when it isn't a readable image."""
    if not data:
        return None
    try:
        with Image.open(io.BytesIO(data)) as image:
            if image.width * image.height > MAX_PREVIEW_PIXELS:
                return None
            image.verify()
            extension = {"JPEG": "jpg", "PNG": "png", "WEBP": "webp"}.get(image.format)
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError):
        return None
    if extension is None:
        return None
    return ContentFile(data, name=f"{name}.{extension}")


def save_prop(remote, model, preview=None, extensions=None, license=None):
    """Create or update the prop of ``remote`` with ``model`` (.glb bytes)."""
    glb.validate(model)
    license = remote.license or license
    if license is None:
        raise ImportRefused(remote.refusal())
    with transaction.atomic():
        prop = (
            TableProp.objects.select_for_update()
            .filter(source_url=remote.source_url)
            .first()
            if remote.source_url
            else None
        )
        created = prop is None
        if created:
            prop = TableProp(
                name_de=remote.name[:80],
                name_en=remote.name[:80],
                identifier=unique_identifier(remote.name),
                size=glb.model_size(model),
                is_active=False,
            )
        prop.source = remote.source
        prop.source_url = remote.source_url
        prop.author = remote.author[:120]
        prop.author_url = remote.author_url
        prop.license = license
        prop.procedural = ""
        old_files = [prop.model_file.name if prop.model_file else None]
        prop.model_file.save(f"{prop.identifier}.glb", ContentFile(model), save=False)
        preview = preview_file(preview, prop.identifier)
        if preview is not None:
            old_files.append(prop.preview.name if prop.preview else None)
            prop.preview.save(preview.name, preview, save=False)
        try:
            prop.full_clean(exclude=["extensions"])
        except ValidationError as error:
            raise ImportRefused(" ".join(error.messages)) from None
        prop.save()
        if created:
            prop.extensions.set(
                extensions if extensions is not None else default_extensions()
            )
    storage = prop.model_file.storage
    for name in old_files:
        if name and name not in (prop.model_file.name, prop.preview.name):
            transaction.on_commit(lambda name=name: storage.delete(name))
    return prop, created


def import_link(link, extensions=None, license=None):
    """Import one link; failures come back as ``Result.error``, never raised."""
    link = link.strip()
    try:
        site, remote_id = site_for(link)
        if site.key == TableProp.SOURCE_DIRECT and not license:
            raise ImportRefused(
                _("Choose the license of a direct link in the form: %(url)s")
                % {"url": link}
            )
        remote = site.info(remote_id)
        if not remote.allowed and site.key != TableProp.SOURCE_DIRECT:
            raise ImportRefused(remote.refusal())
        model = site.model(remote)
        prop, created = save_prop(
            remote,
            model,
            thumbnail(remote, site),
            extensions=extensions,
            license=license,
        )
    except (ImportRefused, FetchError, glb.GlbError) as error:
        return Result(link, error=str(error))
    except Exception as error:  # a site's answer we didn't expect
        return Result(
            link, error=_("Import failed: %(error)s") % {"error": type(error).__name__}
        )
    return Result(link, prop=prop, created=created)


def import_links(text, extensions=None, license=None):
    """One result per non-empty line of ``text`` (duplicates once)."""
    links = list(
        dict.fromkeys(line.strip() for line in text.splitlines() if line.strip())
    )
    return [import_link(link, extensions=extensions, license=license) for link in links]


def import_upload(
    upload, name, license, author="", author_url="", source_url="", extensions=None
):
    """A .glb from the admin's computer (Kenney, Quaternius, own work)."""
    try:
        if upload.size > max_model_bytes():
            raise ImportRefused(_("The file is too large."))
        model = upload.read()
        remote = Remote(
            source=TableProp.SOURCE_OWN
            if license == TableProp.LICENSE_OWN
            else TableProp.SOURCE_DIRECT,
            source_url=source_url,
            remote_id=source_url,
            name=name
            or upload.name.rsplit(".", 1)[0]
            .replace("_", " ")
            .replace("-", " ")
            .strip()
            .capitalize(),
            author=author,
            author_url=author_url,
            license=license,
            license_label=license,
        )
        prop, created = save_prop(remote, model, extensions=extensions)
    except (ImportRefused, glb.GlbError) as error:
        return Result(upload.name, error=str(error))
    return Result(upload.name, prop=prop, created=created)


def search(site_key, query):
    """``(results, error)`` of a site search."""
    site = site_by_key(site_key)
    if site is None or not query.strip():
        return [], ""
    try:
        return site.search(query.strip()), ""
    except (ImportRefused, FetchError) as error:
        return [], str(error)
    except Exception as error:
        return [], _("Search failed: %(error)s") % {"error": type(error).__name__}
