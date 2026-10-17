"""The free 3D sites a prop can be imported from: links, metadata, licences, downloads.

Each site turns a link into a ``Remote`` (name, author, licence, thumbnail)
and fetches its model as one .glb. Only CC0, CC-BY and CC-BY-SA are allowed;
anything else (NC, ND, editorial, …) is listed but refused on import.

- Poly Pizza: ``poly.pizza/m/<id>``, API v1.1 with ``POLY_PIZZA_API_KEY``.
- Poly Haven: ``polyhaven.com/a/<slug>``, public API (no key, own
  User-Agent), CC0; the 1k glTF is packed into a .glb. The table credits
  "Powered by Poly Haven" through the source.
- Sketchfab: ``sketchfab.com/3d-models/<name>-<uid>``; metadata is public,
  downloads need ``SKETCHFAB_API_TOKEN`` (the admin's own token).
- Any other https link ending in ``.glb``: fetched as is; the licence comes
  from the import form.

The API responses' field names were taken from their docs and third-party
clients; lookups are case-insensitive (Poly Pizza's docs show both
``Title`` and ``title``) so small differences don't break the import.
"""

import io
import posixpath
import re
import zipfile
from dataclasses import dataclass, field
from urllib.parse import quote, urlsplit

from django.conf import settings
from django.core.cache import cache
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy

from apps.table.models import TableProp
from apps.table.prop_import import glb
from apps.table.prop_import.fetch import FetchError, fetch, fetch_json

MAX_THUMBNAIL_BYTES = 5 * 1024 * 1024
SEARCH_LIMIT = 24
# Unpacked size cap of a Sketchfab glTF archive, against zip bombs.
MAX_ARCHIVE_FILES = 400


def max_model_bytes():
    return int(settings.TABLE_PROP_MAX_MB * 1024 * 1024)


class ImportRefused(Exception):
    """The link can't be imported; the message is for the admin."""


@dataclass
class Remote:
    """A model on a site, before it is imported."""

    source: str
    source_url: str
    remote_id: str
    name: str
    author: str = ""
    author_url: str = ""
    license: str | None = None  # TableProp.LICENSE_*, None when not allowed
    license_label: str = ""
    thumbnail_url: str = ""
    extra: dict = field(default_factory=dict)

    @property
    def allowed(self):
        return self.license is not None

    def refusal(self):
        return _(
            "License %(license)s is not allowed (only CC0, CC-BY and CC-BY-SA)."
        ) % {"license": self.license_label or _("unknown")}


def pick(data, *names, default=""):
    """``data[name]`` for the first name present, ignoring case."""
    if not isinstance(data, dict):
        return default
    lowered = {str(key).lower(): value for key, value in data.items()}
    for name in names:
        value = lowered.get(name.lower())
        if value not in (None, ""):
            return value
    return default


WORDS = {
    "attribution": "by",
    "sharealike": "sa",
    "share-alike": "sa",
    "noncommercial": "nc",
    "non-commercial": "nc",
    "noderivatives": "nd",
    "noderivs": "nd",
    "no-derivatives": "nd",
}
REFUSED = {"nc", "nd", "ed", "editorial", "st", "standard"}


def license_code(label, cc_by_version="4.0"):
    """Our licence code for a site's label or slug ("CC-BY 3.0", "by-sa",
    "CC Attribution", "CC0 Public Domain"), None if it's not allowed."""
    text = str(label or "").strip().lower()
    for word, short in WORDS.items():
        text = text.replace(word, short)
    tokens = set(re.split(r"[^a-z0-9.]+", text)) - {""}
    if not tokens:
        return None
    if "cc0" in tokens or "public" in tokens and "domain" in tokens:
        return TableProp.LICENSE_CC0
    if (
        tokens & REFUSED
        or "by" not in tokens
        and not any(t.startswith("by") for t in tokens)
    ):
        return None
    tokens |= {part for token in tokens for part in token.split("-")}
    stated = next((t for t in tokens if re.fullmatch(r"\d\.\d", t)), None)
    if "sa" in tokens:
        # We only offer CC-BY-SA 4.0; an unversioned "by-sa" is the current one.
        return TableProp.LICENSE_CC_BY_SA_4 if stated in (None, "4.0") else None
    version = stated or cc_by_version
    return {"3.0": TableProp.LICENSE_CC_BY_3, "4.0": TableProp.LICENSE_CC_BY_4}.get(
        version
    )


# ---- Poly Pizza ---------------------------------------------------------------------------


class PolyPizza:
    key = TableProp.SOURCE_POLY_PIZZA
    label = "Poly Pizza"
    api = "https://api.poly.pizza/v1.1"
    hosts = ("api.poly.pizza", "poly.pizza", "static.poly.pizza", ".poly.pizza")
    pattern = re.compile(r"^https?://(?:www\.)?poly\.pizza/m/([A-Za-z0-9_-]+)")

    @classmethod
    def available(cls):
        return bool(settings.POLY_PIZZA_API_KEY)

    @classmethod
    def match(cls, url):
        found = cls.pattern.match(url.strip())
        return found.group(1) if found else None

    @classmethod
    def _headers(cls):
        if not cls.available():
            raise ImportRefused(
                _("Poly Pizza needs an API key (setting POLY_PIZZA_API_KEY).")
            )
        return {"X-Auth-Token": settings.POLY_PIZZA_API_KEY}

    @classmethod
    def _remote(cls, data):
        model_id = str(pick(data, "ID", "id", "PublicID"))
        creator = pick(data, "Creator", "creator", default={})
        label = str(pick(data, "Licence", "License", "license"))
        # Poly Pizza's CC-BY models carry 3.0 (from Google Poly) unless they say otherwise.
        return Remote(
            source=cls.key,
            source_url=f"https://poly.pizza/m/{model_id}",
            remote_id=model_id,
            name=str(pick(data, "Title", "title", "Name")) or model_id,
            author=str(pick(creator, "Username", "name", "DisplayName")),
            author_url=str(pick(creator, "PURL", "url", "ProfileURL")),
            license=license_code(label, cc_by_version="3.0"),
            license_label=label,
            thumbnail_url=str(pick(data, "Thumbnail", "thumbnail")),
            extra={"download": str(pick(data, "Download", "download"))},
        )

    @classmethod
    def info(cls, model_id):
        data = fetch_json(
            f"{cls.api}/model/{quote(model_id)}", cls.hosts, cls._headers()
        )
        nested = pick(data, "model", default=None)
        return cls._remote(nested if isinstance(nested, dict) else data)

    @classmethod
    def model(cls, remote):
        url = remote.extra.get("download")
        if not url:
            raise ImportRefused(_("Poly Pizza offers no .glb for this model."))
        return fetch(url, cls.hosts, max_model_bytes())

    @classmethod
    def search(cls, query):
        data = fetch_json(
            f"{cls.api}/search/{quote(query)}?limit={SEARCH_LIMIT}",
            cls.hosts,
            cls._headers(),
        )
        results = pick(data, "results", default=[]) if isinstance(data, dict) else data
        return [
            cls._remote(item)
            for item in results[:SEARCH_LIMIT]
            if isinstance(item, dict)
        ]


# ---- Poly Haven ---------------------------------------------------------------------------


class PolyHaven:
    key = TableProp.SOURCE_POLY_HAVEN
    label = "Poly Haven"
    api = "https://api.polyhaven.com"
    hosts = (
        "api.polyhaven.com",
        "dl.polyhaven.org",
        "cdn.polyhaven.com",
        ".polyhaven.org",
        ".polyhaven.com",
    )
    pattern = re.compile(r"^https?://(?:www\.)?polyhaven\.com/a/([A-Za-z0-9_-]+)")
    # Poly Haven's model type in /info.
    MODEL_TYPE = 2
    RESOLUTIONS = ("1k", "2k", "4k")

    @classmethod
    def available(cls):
        return True

    @classmethod
    def match(cls, url):
        found = cls.pattern.match(url.strip())
        return found.group(1) if found else None

    @classmethod
    def _remote(cls, slug, data):
        authors = data.get("authors") or {}
        return Remote(
            source=cls.key,
            source_url=f"https://polyhaven.com/a/{slug}",
            remote_id=slug,
            name=str(data.get("name") or slug),
            author=", ".join(authors) if isinstance(authors, dict) else str(authors),
            license=TableProp.LICENSE_CC0,
            license_label="CC0",
            thumbnail_url=str(data.get("thumbnail_url") or ""),
        )

    @classmethod
    def info(cls, slug):
        data = fetch_json(f"{cls.api}/info/{quote(slug)}", cls.hosts)
        if data.get("type") != cls.MODEL_TYPE:
            raise ImportRefused(_("This Poly Haven asset is not a 3D model."))
        return cls._remote(slug, data)

    @classmethod
    def model(cls, remote):
        files = fetch_json(f"{cls.api}/files/{quote(remote.remote_id)}", cls.hosts)
        variants = files.get("gltf") or {}
        resolution = next((r for r in cls.RESOLUTIONS if r in variants), None)
        entry = (variants.get(resolution) or {}).get("gltf") if resolution else None
        if not entry or not entry.get("url"):
            raise ImportRefused(_("Poly Haven offers no glTF for this model."))
        budget = max_model_bytes()
        name = posixpath.basename(urlsplit(entry["url"]).path) or "model.gltf"
        contents = {name: fetch(entry["url"], cls.hosts, budget)}
        used = len(contents[name])
        for path, include in (entry.get("include") or {}).items():
            data = fetch(include["url"], cls.hosts, max(budget - used, 1))
            used += len(data)
            contents[posixpath.normpath(path)] = data
        return glb.pack(name, contents)

    @classmethod
    def _assets(cls):
        assets = cache.get("table:polyhaven:models")
        if assets is None:
            assets = fetch_json(f"{cls.api}/assets?type=models", cls.hosts)
            cache.set("table:polyhaven:models", assets, 60 * 60)
        return assets

    @classmethod
    def search(cls, query):
        words = query.lower().split()
        results = []
        for slug, data in cls._assets().items():
            text = " ".join(
                [
                    slug,
                    str(data.get("name", "")),
                    *map(str, data.get("tags", [])),
                    *map(str, data.get("categories", [])),
                ]
            ).lower()
            if all(word in text for word in words):
                results.append(cls._remote(slug, data))
            if len(results) >= SEARCH_LIMIT:
                break
        return results


# ---- Sketchfab ----------------------------------------------------------------------------


class Sketchfab:
    key = TableProp.SOURCE_SKETCHFAB
    label = "Sketchfab"
    api = "https://api.sketchfab.com/v3"
    # Signed downloads come from Sketchfab's storage; more hosts can be allowed in settings.
    hosts = (
        "api.sketchfab.com",
        "sketchfab.com",
        ".sketchfab.com",
        "sketchfab-prod-media.s3.amazonaws.com",
    )
    pattern = re.compile(
        r"^https?://(?:www\.)?sketchfab\.com/(?:3d-models/(?:[^/?#]*-)?|models/)([0-9a-f]{32})"
    )

    @classmethod
    def all_hosts(cls):
        return (*cls.hosts, *getattr(settings, "TABLE_PROP_IMPORT_EXTRA_HOSTS", ()))

    @classmethod
    def available(cls):
        return bool(settings.SKETCHFAB_API_TOKEN)

    @classmethod
    def match(cls, url):
        found = cls.pattern.match(url.strip())
        return found.group(1) if found else None

    @classmethod
    def info(cls, uid):
        data = fetch_json(f"{cls.api}/models/{uid}", cls.all_hosts())
        license_data = data.get("license") or {}
        if isinstance(license_data, dict):
            label = str(license_data.get("label") or license_data.get("slug") or "")
            code = license_code(license_data.get("slug") or label)
        else:
            label = str(license_data)
            code = license_code(label)
        user = data.get("user") or {}
        images = (data.get("thumbnails") or {}).get("images") or []
        images = [
            image for image in images if isinstance(image, dict) and image.get("url")
        ]
        fitting = [image for image in images if (image.get("width") or 0) <= 1024]
        thumbnail = max(
            fitting or images, key=lambda image: image.get("width") or 0, default={}
        )
        remote = Remote(
            source=cls.key,
            source_url=data.get("viewerUrl")
            or f"https://sketchfab.com/3d-models/{uid}",
            remote_id=uid,
            name=str(data.get("name") or uid),
            author=str(user.get("displayName") or user.get("username") or ""),
            author_url=str(user.get("profileUrl") or ""),
            license=code,
            license_label=label,
            thumbnail_url=str(thumbnail.get("url") or ""),
        )
        if not data.get("isDownloadable", True):
            remote.license = None
            remote.license_label = _("not downloadable")
        return remote

    @classmethod
    def model(cls, remote):
        if not cls.available():
            raise ImportRefused(
                _("Sketchfab downloads need a token (setting SKETCHFAB_API_TOKEN).")
            )
        links = fetch_json(
            f"{cls.api}/models/{remote.remote_id}/download",
            cls.all_hosts(),
            {"Authorization": f"Token {settings.SKETCHFAB_API_TOKEN}"},
        )
        if (links.get("glb") or {}).get("url"):
            return fetch(links["glb"]["url"], cls.all_hosts(), max_model_bytes())
        if (links.get("gltf") or {}).get("url"):
            archive = fetch(links["gltf"]["url"], cls.all_hosts(), max_model_bytes())
            return unpack_archive(archive)
        raise ImportRefused(_("Sketchfab offers no glTF download for this model."))

    @classmethod
    def search(cls, query):
        return []


def unpack_archive(archive):
    """A .glb from a zip holding a .glb or a .gltf with its files, within the size cap."""
    budget = max_model_bytes()
    try:
        with zipfile.ZipFile(io.BytesIO(archive)) as zipped:
            members = [info for info in zipped.infolist() if not info.is_dir()]
            if (
                len(members) > MAX_ARCHIVE_FILES
                or sum(info.file_size for info in members) > budget
            ):
                raise ImportRefused(_("The model archive is too large."))
            files = {
                posixpath.normpath(info.filename): zipped.read(info) for info in members
            }
    except zipfile.BadZipFile:
        raise ImportRefused(_("The model archive is broken.")) from None
    for path, data in files.items():
        if path.lower().endswith(".glb"):
            return data
    gltf = sorted(path for path in files if path.lower().endswith(".gltf"))
    if not gltf:
        raise ImportRefused(_("The archive contains no glTF model."))
    return glb.pack(gltf[0], files)


# ---- direct links -------------------------------------------------------------------------


class Direct:
    key = TableProp.SOURCE_DIRECT
    label = gettext_lazy("direct link")
    # Any public https host; the admin typed the link.
    hosts = None

    @classmethod
    def available(cls):
        return True

    @classmethod
    def match(cls, url):
        path = urlsplit(url.strip()).path.lower()
        return url.strip() if path.endswith(".glb") else None

    @classmethod
    def info(cls, url):
        name = posixpath.splitext(posixpath.basename(urlsplit(url).path))[0]
        return Remote(
            source=cls.key,
            source_url=url,
            remote_id=url,
            name=re.sub(r"[-_]+", " ", name).strip().capitalize() or "Model",
            license=None,
            license_label="",
        )

    @classmethod
    def model(cls, remote):
        return fetch(remote.source_url, cls.hosts, max_model_bytes())

    @classmethod
    def search(cls, query):
        return []


SITES = (PolyPizza, PolyHaven, Sketchfab, Direct)
SEARCHABLE = (PolyPizza, PolyHaven)


def site_for(url):
    """``(site, id)`` for a link, or raise ImportRefused for an unknown site."""
    for site in SITES:
        remote_id = site.match(url)
        if remote_id:
            return site, remote_id
    raise ImportRefused(
        _(
            "Unknown site: %(url)s (Poly Pizza, Poly Haven, Sketchfab or a link to a .glb)."
        )
        % {"url": url}
    )


def site_by_key(key):
    return next((site for site in SITES if site.key == key), None)


def thumbnail(remote, site):
    """The thumbnail's bytes, or None when there is none or it can't be loaded."""
    if not remote.thumbnail_url:
        return None
    hosts = site.all_hosts() if hasattr(site, "all_hosts") else site.hosts
    try:
        return fetch(remote.thumbnail_url, hosts, MAX_THUMBNAIL_BYTES)
    except FetchError:
        return None
