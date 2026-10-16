"""Importing table props from free 3D sites: fetch safety, glb handling, sites, admin.

No test touches the network: ``requests.get`` and DNS are replaced by a fake
web (``FakeWeb``) that serves fixture responses per URL.
"""

import base64
import io
import json
import socket
import struct
import zipfile
from unittest.mock import patch

from django.contrib.auth.models import Permission, User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from django.utils import translation
from PIL import Image

from apps.rules.models import Extension
from apps.table.models import TableProp
from apps.table.prop_import import fetch, glb, importer, sources

# ---- fixtures ---------------------------------------------------------------------------


def triangle_gltf(scale=1.0, external=True):
    """A one-triangle glTF, 1 m wide in x and z (times ``scale``), with its buffer."""
    positions = struct.pack("<9f", -0.5, 0, -0.5, 0.5, 0, -0.5, 0.5, 0.3, 0.5)
    buffer = {"byteLength": len(positions)}
    if external:
        buffer["uri"] = "scene.bin"
    else:
        buffer["uri"] = (
            "data:application/octet-stream;base64,"
            + base64.b64encode(positions).decode()
        )
    gltf = {
        "asset": {"version": "2.0"},
        "scene": 0,
        "scenes": [{"nodes": [0]}],
        "nodes": [{"mesh": 0, "scale": [scale, scale, scale]}],
        "meshes": [{"primitives": [{"attributes": {"POSITION": 0}}]}],
        "accessors": [
            {
                "bufferView": 0,
                "componentType": 5126,
                "count": 3,
                "type": "VEC3",
                "min": [-0.5, 0, -0.5],
                "max": [0.5, 0.3, 0.5],
            }
        ],
        "bufferViews": [{"buffer": 0, "byteLength": len(positions)}],
        "buffers": [buffer],
    }
    return gltf, positions


def tiny_glb(scale=1.0):
    gltf, positions = triangle_gltf(scale)
    return glb.pack(
        "scene.gltf", {"scene.gltf": json.dumps(gltf).encode(), "scene.bin": positions}
    )


def png_bytes():
    buffer = io.BytesIO()
    Image.new("RGB", (8, 8), "green").save(buffer, "PNG")
    return buffer.getvalue()


class FakeResponse:
    def __init__(self, body=b"", status=200, headers=None):
        self.body = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.status_code = status
        self.headers = {"Content-Length": str(len(self.body)), **(headers or {})}

    @property
    def is_redirect(self):
        return (
            self.status_code in (301, 302, 303, 307, 308) and "Location" in self.headers
        )

    def iter_content(self, size):
        for start in range(0, len(self.body), size):
            yield self.body[start : start + size]

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class FakeWeb:
    """``requests.get`` and DNS for the tests: URL → response, host → address."""

    def __init__(self, test, pages=None, addresses=None):
        self.pages = pages or {}
        self.addresses = addresses or {}
        self.calls = []
        patcher = patch(
            "apps.table.prop_import.fetch.requests.get", side_effect=self.get
        )
        dns = patch(
            "apps.table.prop_import.fetch.socket.getaddrinfo", side_effect=self.resolve
        )
        test.addCleanup(patcher.stop)
        test.addCleanup(dns.stop)
        patcher.start()
        dns.start()

    def get(self, url, headers=None, **kwargs):
        self.calls.append((url, dict(headers or {})))
        page = self.pages.get(url)
        if page is None:
            return FakeResponse(b"not found", status=404)
        return page() if callable(page) else page

    def resolve(self, host, port, **kwargs):
        address = self.addresses.get(host, "93.184.215.14")
        family = socket.AF_INET6 if ":" in address else socket.AF_INET
        return [(family, socket.SOCK_STREAM, 6, "", (address, port))]


def worlds():
    return [
        Extension.objects.get_or_create(
            identifier=identifier, defaults={"name_de": identifier, "type": "w"}
        )[0]
        for identifier in ("tirakan", "phasesix")
    ]


# ---- fetch ------------------------------------------------------------------------------


class FetchTests(SimpleTestCase):
    def setUp(self):
        translation.activate("en")
        self.addCleanup(translation.deactivate)
        self.web = FakeWeb(
            self, pages={"https://cdn.example/model.glb": FakeResponse(b"x" * 10)}
        )

    def test_only_https_on_allowed_public_hosts(self):
        self.assertEqual(
            fetch.fetch("https://cdn.example/model.glb", ("cdn.example",), 100),
            b"x" * 10,
        )
        with translation.override("en"):
            for url, hosts, message in (
                ("http://cdn.example/model.glb", ("cdn.example",), "Only https"),
                ("https://other.example/model.glb", ("cdn.example",), "not allowed"),
                (
                    "https://cdn.example:8443/model.glb",
                    ("cdn.example",),
                    "standard https port",
                ),
                (
                    "https://user:pw@cdn.example/model.glb",
                    ("cdn.example",),
                    "Not a valid link",
                ),
            ):
                with (
                    self.subTest(url=url),
                    self.assertRaisesMessage(fetch.FetchError, message),
                ):
                    fetch.fetch(url, hosts, 100)

    def test_suffix_hosts(self):
        self.assertTrue(fetch.host_allowed("media.sketchfab.com", (".sketchfab.com",)))
        self.assertTrue(fetch.host_allowed("sketchfab.com", (".sketchfab.com",)))
        self.assertFalse(fetch.host_allowed("evilsketchfab.com", (".sketchfab.com",)))
        self.assertTrue(fetch.host_allowed("anything.example", None))

    def test_private_addresses_are_refused(self):
        for address in (
            "127.0.0.1",
            "10.1.2.3",
            "192.168.0.5",
            "169.254.169.254",
            "::1",
            "fd00::1",
            "100.64.0.1",
        ):
            self.web.addresses["cdn.example"] = address
            with self.subTest(address=address), self.assertRaises(fetch.FetchError):
                fetch.fetch("https://cdn.example/model.glb", ("cdn.example",), 100)
        self.assertEqual(self.web.calls, [])

    def test_redirects_are_checked_like_the_first_request(self):
        self.web.pages["https://cdn.example/a.glb"] = FakeResponse(
            status=302, headers={"Location": "https://internal.example/model.glb"}
        )
        self.web.addresses["internal.example"] = "10.0.0.7"
        with self.assertRaisesMessage(fetch.FetchError, "public address"):
            fetch.fetch("https://cdn.example/a.glb", None, 100)
        self.web.pages["https://cdn.example/b.glb"] = FakeResponse(
            status=301, headers={"Location": "https://elsewhere.example/model.glb"}
        )
        with self.assertRaisesMessage(fetch.FetchError, "not allowed"):
            fetch.fetch("https://cdn.example/b.glb", ("cdn.example",), 100)

    def test_redirects_drop_the_api_key(self):
        self.web.pages["https://cdn.example/r.glb"] = FakeResponse(
            status=302, headers={"Location": "/model.glb"}
        )
        fetch.fetch(
            "https://cdn.example/r.glb",
            ("cdn.example",),
            100,
            headers={"X-Auth-Token": "secret"},
        )
        self.assertEqual(self.web.calls[0][1]["X-Auth-Token"], "secret")
        self.assertNotIn("X-Auth-Token", self.web.calls[1][1])
        self.assertIn("PhaseSix", self.web.calls[1][1]["User-Agent"])

    def test_redirect_loops_end(self):
        self.web.pages["https://cdn.example/loop"] = FakeResponse(
            status=302, headers={"Location": "/loop"}
        )
        with self.assertRaisesMessage(fetch.FetchError, "Too many redirects"):
            fetch.fetch("https://cdn.example/loop", ("cdn.example",), 100)

    def test_size_cap_by_header_and_by_stream(self):
        with self.assertRaisesMessage(fetch.FetchError, "larger than"):
            fetch.fetch("https://cdn.example/model.glb", ("cdn.example",), 5)
        lying = FakeResponse(b"y" * 500_000)
        lying.headers["Content-Length"] = "10"
        self.web.pages["https://cdn.example/lie.glb"] = lying
        with self.assertRaisesMessage(fetch.FetchError, "larger than"):
            fetch.fetch("https://cdn.example/lie.glb", ("cdn.example",), 100_000)

    def test_errors_name_the_url_but_never_the_key(self):
        with self.assertRaises(fetch.FetchError) as raised:
            fetch.fetch(
                "https://cdn.example/missing.glb",
                ("cdn.example",),
                100,
                headers={"X-Auth-Token": "secret"},
            )
        self.assertIn("404", str(raised.exception))
        self.assertNotIn("secret", str(raised.exception))


# ---- glb ------------------------------------------------------------------------------


class GlbTests(SimpleTestCase):
    def setUp(self):
        translation.activate("en")
        self.addCleanup(translation.deactivate)

    def test_a_packed_model_is_a_valid_self_contained_glb(self):
        data = tiny_glb()
        gltf, binary = glb.parse(data)
        self.assertEqual(data[:4], b"glTF")
        self.assertNotIn("uri", gltf["buffers"][0])
        self.assertEqual(len(binary) % 4, 0)

    def test_broken_files_are_refused(self):
        data = tiny_glb()
        broken = {
            "not a glb": b"hello world, not a model at all",
            "version 1": data[:4] + struct.pack("<I", 1) + data[8:],
            "truncated": data[:-8],
        }
        for name, content in broken.items():
            with self.subTest(name), self.assertRaises(glb.GlbError):
                glb.parse(content)

    def test_external_files_and_meshless_models_are_refused(self):
        gltf, _positions = triangle_gltf()
        text = json.dumps(gltf).encode()
        text += b" " * (-len(text) % 4)
        external = (
            b"glTF"
            + struct.pack("<II", 2, 12 + 8 + len(text))
            + struct.pack("<II", len(text), glb.JSON_CHUNK)
            + text
        )
        with self.assertRaisesMessage(glb.GlbError, "external files"):
            glb.parse(external)
        gltf, positions = triangle_gltf(external=False)
        gltf["meshes"] = []
        packed = json.dumps(gltf).encode()
        with self.assertRaisesMessage(glb.GlbError, "no mesh"):
            glb.pack("a.gltf", {"a.gltf": packed})

    def test_the_size_follows_node_transforms_and_is_clamped(self):
        self.assertEqual(glb.model_size(tiny_glb()), 1.0)
        self.assertEqual(glb.model_size(tiny_glb(scale=0.25)), 0.25)
        self.assertEqual(glb.model_size(tiny_glb(scale=0.001)), glb.MIN_SIZE)
        self.assertEqual(glb.model_size(tiny_glb(scale=1000)), glb.MAX_SIZE)
        self.assertEqual(glb.model_size(b"junk", default=0.3), 0.3)

    def test_rotation_is_part_of_the_size(self):
        gltf, positions = triangle_gltf()
        # 45° about y: the 1 m square's diagonal becomes its x extent.
        gltf["nodes"][0]["rotation"] = [0, 0.38268343, 0, 0.92387953]
        data = glb.pack(
            "s.gltf", {"s.gltf": json.dumps(gltf).encode(), "scene.bin": positions}
        )
        self.assertAlmostEqual(glb.model_size(data), 1.414, places=2)

    def test_images_are_embedded(self):
        gltf, positions = triangle_gltf()
        gltf["images"] = [{"uri": "textures/wood%20diff.png"}]
        files = {
            "model/s.gltf": json.dumps(gltf).encode(),
            "model/scene.bin": positions,
            "model/textures/wood diff.png": png_bytes(),
        }
        packed, _bin = glb.parse(glb.pack("model/s.gltf", files))
        image = packed["images"][0]
        self.assertEqual(image["mimeType"], "image/png")
        self.assertNotIn("uri", image)
        self.assertEqual(
            packed["bufferViews"][image["bufferView"]]["byteLength"], len(png_bytes())
        )

    def test_paths_may_not_leave_the_model_folder(self):
        gltf, positions = triangle_gltf()
        gltf["buffers"][0]["uri"] = "../../etc/passwd"
        with self.assertRaisesMessage(glb.GlbError, "outside its folder"):
            glb.pack(
                "s.gltf", {"s.gltf": json.dumps(gltf).encode(), "scene.bin": positions}
            )
        gltf["buffers"][0]["uri"] = "missing.bin"
        with self.assertRaisesMessage(glb.GlbError, "missing"):
            glb.pack("s.gltf", {"s.gltf": json.dumps(gltf).encode()})


# ---- licences and links -------------------------------------------------------------------


class LicenseAndLinkTests(SimpleTestCase):
    def test_only_cc0_by_and_by_sa_are_allowed(self):
        for label, code in (
            ("CC0 1.0", TableProp.LICENSE_CC0),
            ("cc0", TableProp.LICENSE_CC0),
            ("CC0 Public Domain", TableProp.LICENSE_CC0),
            ("CC-BY 3.0", TableProp.LICENSE_CC_BY_3),
            ("CC-BY 4.0", TableProp.LICENSE_CC_BY_4),
            ("by", TableProp.LICENSE_CC_BY_4),
            ("CC Attribution", TableProp.LICENSE_CC_BY_4),
            ("by-sa", TableProp.LICENSE_CC_BY_SA_4),
            ("CC Attribution-ShareAlike", TableProp.LICENSE_CC_BY_SA_4),
            ("by-nc", None),
            ("CC Attribution-NonCommercial", None),
            ("CC-BY-NC-SA 4.0", None),
            ("CC-BY-ND", None),
            ("ed", None),
            ("st", None),
            ("MIT", None),
            ("", None),
        ):
            with self.subTest(label):
                self.assertEqual(sources.license_code(label), code)
        self.assertEqual(
            sources.license_code("CC-BY", cc_by_version="3.0"),
            TableProp.LICENSE_CC_BY_3,
        )

    def test_links_are_recognised_per_site(self):
        for url, site, remote_id in (
            ("https://poly.pizza/m/AbC-12_x", sources.PolyPizza, "AbC-12_x"),
            (
                "https://polyhaven.com/a/wooden_chair_01",
                sources.PolyHaven,
                "wooden_chair_01",
            ),
            (
                "https://sketchfab.com/3d-models/old-lantern-0123456789abcdef0123456789abcdef",
                sources.Sketchfab,
                "0123456789abcdef0123456789abcdef",
            ),
            (
                "https://sketchfab.com/models/0123456789abcdef0123456789abcdef",
                sources.Sketchfab,
                "0123456789abcdef0123456789abcdef",
            ),
            (
                "https://example.org/packs/barrel.glb",
                sources.Direct,
                "https://example.org/packs/barrel.glb",
            ),
        ):
            with self.subTest(url):
                self.assertEqual(sources.site_for(url), (site, remote_id))
        with self.assertRaises(sources.ImportRefused):
            sources.site_for("https://example.org/page.html")


# ---- the sites ---------------------------------------------------------------------------

POLY_PIZZA_MODEL = {
    "ID": "Ab12",
    "Title": "Wooden Barrel",
    "Creator": {"Username": "Quaternius", "PURL": "https://poly.pizza/u/Quaternius"},
    "Licence": "CC0 1.0",
    "Download": "https://static.poly.pizza/Ab12.glb",
    "Thumbnail": "https://static.poly.pizza/Ab12.webp",
}


@override_settings(POLY_PIZZA_API_KEY="pp-key", SKETCHFAB_API_TOKEN="sf-token")
class ImportTests(TestCase):
    def setUp(self):
        self.worlds = worlds()
        self.model = tiny_glb(scale=0.6)
        self.web = FakeWeb(
            self,
            pages={
                "https://api.poly.pizza/v1.1/model/Ab12": FakeResponse(
                    POLY_PIZZA_MODEL
                ),
                "https://static.poly.pizza/Ab12.glb": FakeResponse(self.model),
                "https://static.poly.pizza/Ab12.webp": FakeResponse(png_bytes()),
            },
        )

    def test_a_poly_pizza_link_becomes_an_inactive_prop_with_credits(self):
        result = importer.import_link("https://poly.pizza/m/Ab12")

        self.assertTrue(result.ok, result.error)
        prop = result.prop
        self.assertTrue(result.created)
        self.assertFalse(prop.is_active)
        self.assertEqual(
            (prop.name_de, prop.name_en, prop.identifier),
            ("Wooden Barrel", "Wooden Barrel", "wooden-barrel"),
        )
        self.assertEqual(prop.size, 0.6)
        self.assertEqual(set(prop.extensions.all()), set(self.worlds))
        self.assertTrue(prop.model_file.name.endswith(".glb"))
        self.assertTrue(prop.preview.name.endswith(".png"))
        self.assertEqual(
            prop.as_dict()["credit"],
            {
                "author": "Quaternius",
                "author_url": "https://poly.pizza/u/Quaternius",
                "source": "Poly Pizza",
                "source_url": "https://poly.pizza/m/Ab12",
                "license": "CC0",
                "license_url": "https://creativecommons.org/publicdomain/zero/1.0/",
            },
        )
        self.assertEqual(self.web.calls[0][1]["X-Auth-Token"], "pp-key")
        self.assertNotIn("X-Auth-Token", self.web.calls[1][1])

    def test_camel_case_answers_work_too(self):
        self.web.pages["https://api.poly.pizza/v1.1/model/Ab12"] = FakeResponse(
            {
                "id": "Ab12",
                "title": "Barrel",
                "creator": {"name": "Q", "url": "https://poly.pizza/u/Q"},
                "license": "CC-BY",
                "download": "https://static.poly.pizza/Ab12.glb",
            }
        )
        prop = importer.import_link("https://poly.pizza/m/Ab12").prop
        self.assertEqual((prop.author, prop.license), ("Q", TableProp.LICENSE_CC_BY_3))

    def test_reimport_updates_model_and_credits_but_keeps_the_admins_edits(self):
        prop = importer.import_link("https://poly.pizza/m/Ab12").prop
        prop.name_de, prop.size, prop.light_color, prop.is_active = (
            "Fass",
            0.9,
            "#ffaa00",
            True,
        )
        prop.save()
        prop.extensions.set(self.worlds[:1])
        old_model = prop.model_file.name
        self.web.pages["https://api.poly.pizza/v1.1/model/Ab12"] = FakeResponse(
            {**POLY_PIZZA_MODEL, "Title": "Barrel v2", "Creator": {"Username": "Q2"}}
        )

        result = importer.import_link("https://poly.pizza/m/Ab12")

        self.assertFalse(result.created)
        prop.refresh_from_db()
        self.assertEqual(
            TableProp.objects.filter(source_url="https://poly.pizza/m/Ab12").count(), 1
        )
        self.assertEqual(
            (prop.name_de, prop.name_en, prop.size, prop.light_color, prop.is_active),
            ("Fass", "Wooden Barrel", 0.9, "#ffaa00", True),
        )
        self.assertEqual(list(prop.extensions.all()), self.worlds[:1])
        self.assertEqual(prop.author, "Q2")
        self.assertNotEqual(prop.model_file.name, old_model)

    @override_settings(POLY_PIZZA_API_KEY="")
    def test_poly_pizza_needs_its_key(self):
        with translation.override("en"):
            result = importer.import_link("https://poly.pizza/m/Ab12")
        self.assertIn("POLY_PIZZA_API_KEY", result.error)
        self.assertEqual(self.web.calls, [])

    def test_licences_we_dont_allow_are_refused(self):
        self.web.pages["https://api.poly.pizza/v1.1/model/Ab12"] = FakeResponse(
            {**POLY_PIZZA_MODEL, "Licence": "CC-BY-NC 4.0"}
        )
        with translation.override("en"):
            result = importer.import_link("https://poly.pizza/m/Ab12")
        self.assertIn("not allowed", result.error)
        self.assertFalse(TableProp.objects.exists())
        self.assertNotIn(
            "https://static.poly.pizza/Ab12.glb", [url for url, _h in self.web.calls]
        )

    def test_a_poly_haven_gltf_is_packed_into_a_glb(self):
        gltf, positions = triangle_gltf(scale=2)
        gltf["images"] = [{"uri": "textures/chair_diff_1k.png"}]
        dl = "https://dl.polyhaven.org/file/ph-assets/Models/gltf/1k/chair"
        self.web.pages.update(
            {
                "https://api.polyhaven.com/info/chair": FakeResponse(
                    {
                        "name": "Chair",
                        "type": 2,
                        "authors": {"Jane Doe": "All"},
                        "thumbnail_url": "https://cdn.polyhaven.com/chair.png",
                    }
                ),
                "https://api.polyhaven.com/files/chair": FakeResponse(
                    {
                        "gltf": {
                            "1k": {
                                "gltf": {
                                    "url": f"{dl}/chair_1k.gltf",
                                    "include": {
                                        "scene.bin": {"url": f"{dl}/scene.bin"},
                                        "textures/chair_diff_1k.png": {
                                            "url": f"{dl}/textures/chair_diff_1k.png"
                                        },
                                    },
                                }
                            }
                        }
                    }
                ),
                f"{dl}/chair_1k.gltf": FakeResponse(json.dumps(gltf).encode()),
                f"{dl}/scene.bin": FakeResponse(positions),
                f"{dl}/textures/chair_diff_1k.png": FakeResponse(png_bytes()),
                "https://cdn.polyhaven.com/chair.png": FakeResponse(png_bytes()),
            }
        )

        result = importer.import_link("https://polyhaven.com/a/chair")

        self.assertTrue(result.ok, result.error)
        prop = result.prop
        self.assertEqual(
            (prop.source, prop.license, prop.author, prop.size),
            ("polyhaven", "cc0", "Jane Doe", 2.0),
        )
        packed, _bin = glb.parse(prop.model_file.read())
        self.assertEqual(packed["images"][0]["mimeType"], "image/png")
        self.assertEqual(prop.as_dict()["credit"]["source"], "Poly Haven")
        self.assertTrue(
            all("PhaseSix" in headers["User-Agent"] for _url, headers in self.web.calls)
        )

    def test_a_poly_haven_texture_set_is_refused(self):
        self.web.pages["https://api.polyhaven.com/info/bricks"] = FakeResponse(
            {"name": "Bricks", "type": 1}
        )
        with translation.override("en"):
            self.assertIn(
                "not a 3D model",
                importer.import_link("https://polyhaven.com/a/bricks").error,
            )

    def sketchfab(self, license_data, download):
        uid = "0123456789abcdef0123456789abcdef"
        self.web.pages.update(
            {
                f"https://api.sketchfab.com/v3/models/{uid}": FakeResponse(
                    {
                        "uid": uid,
                        "name": "Old Lantern",
                        "viewerUrl": f"https://sketchfab.com/3d-models/old-lantern-{uid}",
                        "isDownloadable": True,
                        "license": license_data,
                        "user": {
                            "displayName": "Ada",
                            "profileUrl": "https://sketchfab.com/ada",
                        },
                        "thumbnails": {
                            "images": [
                                {
                                    "url": "https://media.sketchfab.com/t/big.png",
                                    "width": 1920,
                                },
                                {
                                    "url": "https://media.sketchfab.com/t/small.png",
                                    "width": 720,
                                },
                            ]
                        },
                    }
                ),
                f"https://api.sketchfab.com/v3/models/{uid}/download": FakeResponse(
                    download
                ),
                "https://media.sketchfab.com/t/small.png": FakeResponse(png_bytes()),
            }
        )
        return f"https://sketchfab.com/3d-models/old-lantern-{uid}"

    def test_sketchfab_cc_by_with_the_token(self):
        link = self.sketchfab(
            {"slug": "by", "label": "CC Attribution"},
            {
                "glb": {
                    "url": "https://sketchfab-prod-media.s3.amazonaws.com/archives/l.glb",
                    "expires": 300,
                }
            },
        )
        self.web.pages[
            "https://sketchfab-prod-media.s3.amazonaws.com/archives/l.glb"
        ] = FakeResponse(self.model)

        result = importer.import_link(link)

        self.assertTrue(result.ok, result.error)
        self.assertEqual(
            (result.prop.license, result.prop.author, result.prop.author_url),
            ("cc-by-4.0", "Ada", "https://sketchfab.com/ada"),
        )
        self.assertEqual(result.prop.as_dict()["credit"]["source"], "Sketchfab")
        download = [h for url, h in self.web.calls if url.endswith("/download")][0]
        self.assertEqual(download["Authorization"], "Token sf-token")
        self.assertIn(
            "https://media.sketchfab.com/t/small.png",
            [url for url, _h in self.web.calls],
        )

    def test_sketchfab_gltf_archives_are_unpacked(self):
        gltf, positions = triangle_gltf()
        archive = io.BytesIO()
        with zipfile.ZipFile(archive, "w") as zipped:
            zipped.writestr("scene.gltf", json.dumps(gltf))
            zipped.writestr("scene.bin", positions)
        link = self.sketchfab(
            {"slug": "cc0"},
            {
                "gltf": {
                    "url": "https://sketchfab-prod-media.s3.amazonaws.com/archives/l.zip"
                }
            },
        )
        self.web.pages[
            "https://sketchfab-prod-media.s3.amazonaws.com/archives/l.zip"
        ] = FakeResponse(archive.getvalue())

        result = importer.import_link(link)

        self.assertTrue(result.ok, result.error)
        self.assertEqual(result.prop.license, "cc0")

    def test_sketchfab_noncommercial_is_refused_before_the_download(self):
        link = self.sketchfab(
            {"slug": "by-nc", "label": "CC Attribution-NonCommercial"}, {}
        )
        with translation.override("en"):
            result = importer.import_link(link)
        self.assertIn("CC Attribution-NonCommercial", result.error)
        self.assertFalse(
            [url for url, _h in self.web.calls if url.endswith("/download")]
        )

    def test_a_direct_link_needs_its_license(self):
        self.web.pages["https://example.org/packs/old_barrel.glb"] = FakeResponse(
            self.model
        )
        with translation.override("en"):
            self.assertIn(
                "license",
                importer.import_link("https://example.org/packs/old_barrel.glb").error,
            )

        result = importer.import_link(
            "https://example.org/packs/old_barrel.glb", license="cc0"
        )

        self.assertTrue(result.ok, result.error)
        self.assertEqual(
            (result.prop.name_en, result.prop.source, result.prop.license),
            ("Old barrel", "direct", "cc0"),
        )

    def test_a_broken_model_is_refused(self):
        self.web.pages["https://static.poly.pizza/Ab12.glb"] = FakeResponse(
            b"<html>nope</html>"
        )
        with translation.override("en"):
            self.assertIn(
                "not a .glb", importer.import_link("https://poly.pizza/m/Ab12").error
            )
        self.assertFalse(TableProp.objects.exists())

    def test_many_links_at_once(self):
        results = importer.import_links(
            "https://poly.pizza/m/Ab12\n\nhttps://example.org/x.html\nhttps://poly.pizza/m/Ab12\n"
        )
        self.assertEqual([result.ok for result in results], [True, False])

    def test_an_upload(self):
        upload = SimpleUploadedFile("crate_small.glb", self.model)
        result = importer.import_upload(
            upload,
            "",
            TableProp.LICENSE_CC_BY_4,
            author="Kenney",
            source_url="https://kenney.nl/assets/x",
        )
        self.assertTrue(result.ok, result.error)
        self.assertEqual(
            (result.prop.name_en, result.prop.license, result.prop.source),
            ("Crate small", "cc-by-4.0", "direct"),
        )
        own = importer.import_upload(
            SimpleUploadedFile("mine.glb", self.model), "My lamp", TableProp.LICENSE_OWN
        )
        self.assertEqual(own.prop.source, "own")
        self.assertIsNone(own.prop.credit())
        self.assertFalse(
            importer.import_upload(SimpleUploadedFile("x.glb", b"junk"), "", "cc0").ok
        )

    def test_poly_haven_search_filters_the_cached_list(self):
        self.web.pages["https://api.polyhaven.com/assets?type=models"] = FakeResponse(
            {
                "wooden_chair": {
                    "name": "Wooden Chair",
                    "type": 2,
                    "tags": ["furniture"],
                    "authors": {"A": "All"},
                },
                "lantern_01": {"name": "Lantern", "type": 2, "tags": ["light"]},
            }
        )
        found, error = importer.search("polyhaven", "chair")
        self.assertEqual(([r.name for r in found], error), (["Wooden Chair"], ""))
        found, _error = importer.search("polyhaven", "light")
        self.assertEqual(
            [r.source_url for r in found], ["https://polyhaven.com/a/lantern_01"]
        )
        self.assertEqual(len([url for url, _h in self.web.calls if "assets" in url]), 1)


# ---- admin ------------------------------------------------------------------------------


@override_settings(POLY_PIZZA_API_KEY="pp-key")
class ImportAdminTests(TestCase):
    def setUp(self):
        self.worlds = worlds()
        self.admin = User.objects.create_superuser("prop-admin", "a@example.com", "pw")
        self.client.force_login(self.admin)
        self.url = reverse("admin:table_tableprop_import_props")
        self.model = tiny_glb()
        self.web = FakeWeb(
            self,
            pages={
                "https://api.poly.pizza/v1.1/model/Ab12": FakeResponse(
                    POLY_PIZZA_MODEL
                ),
                "https://static.poly.pizza/Ab12.glb": FakeResponse(self.model),
                "https://api.poly.pizza/v1.1/search/barrel?limit=24": FakeResponse(
                    {
                        "total": 2,
                        "results": [
                            POLY_PIZZA_MODEL,
                            {
                                **POLY_PIZZA_MODEL,
                                "ID": "Nc1",
                                "Title": "NC Barrel",
                                "Licence": "CC-BY-NC 4.0",
                            },
                        ],
                    }
                ),
            },
        )

    def test_the_changelist_has_the_import_button_and_the_page_loads(self):
        changelist = self.client.get(reverse("admin:table_tableprop_changelist"))
        self.assertContains(changelist, self.url)
        page = self.client.get(self.url)
        self.assertContains(page, 'name="links"')
        self.assertContains(page, 'type="file"')
        self.assertContains(page, 'name="q"')

    def test_one_link_leads_to_the_new_prop(self):
        response = self.client.post(
            self.url,
            {
                "what": "links",
                "links": "https://poly.pizza/m/Ab12",
                "extensions": [self.worlds[1].pk],
            },
        )
        prop = TableProp.objects.get()
        self.assertRedirects(
            response, reverse("admin:table_tableprop_change", args=[prop.pk])
        )
        self.assertEqual(list(prop.extensions.all()), [self.worlds[1]])
        # The worlds are preselected next time.
        page = self.client.get(self.url)
        self.assertEqual(
            list(page.context["links_form"].initial["extensions"]), [self.worlds[1]]
        )

    def test_many_links_show_a_result_per_link(self):
        response = self.client.post(
            self.url,
            {
                "what": "links",
                "links": "https://poly.pizza/m/Ab12\nhttps://nowhere.example/x",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual([r.ok for r in response.context["results"]], [True, False])
        self.assertContains(response, "Wooden Barrel")

    def test_search_shows_results_and_greys_out_refused_licences(self):
        response = self.client.get(self.url, {"site": "polypizza", "q": "barrel"})
        self.assertContains(response, "Wooden Barrel")
        self.assertContains(response, "is-refused", count=1)
        self.assertContains(response, 'name="what" value="pick"', count=1)

    def test_one_click_import_from_the_search(self):
        response = self.client.post(
            self.url, {"what": "pick", "link": "https://poly.pizza/m/Ab12"}
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(
            TableProp.objects.filter(
                source_url="https://poly.pizza/m/Ab12", is_active=False
            ).exists()
        )

    def test_upload_by_form(self):
        response = self.client.post(
            self.url,
            {
                "what": "upload",
                "file": SimpleUploadedFile("crate.glb", self.model),
                "license": "cc-by-4.0",
                "author": "Kenney",
            },
        )
        prop = TableProp.objects.get()
        self.assertRedirects(
            response, reverse("admin:table_tableprop_change", args=[prop.pk])
        )
        response = self.client.post(
            self.url,
            {
                "what": "upload",
                "file": SimpleUploadedFile("c.glb", self.model),
                "license": "cc-by-4.0",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["upload_form"].errors["author"])

    def test_bulk_activate_and_deactivate(self):
        changelist = reverse("admin:table_tableprop_changelist")
        prop = importer.import_link("https://poly.pizza/m/Ab12").prop
        self.client.post(
            changelist, {"action": "activate", "_selected_action": [prop.pk]}
        )
        prop.refresh_from_db()
        self.assertTrue(prop.is_active)
        self.client.post(
            changelist, {"action": "deactivate", "_selected_action": [prop.pk]}
        )
        prop.refresh_from_db()
        self.assertFalse(prop.is_active)

    def test_the_change_form_has_the_live_preview(self):
        prop = importer.import_link("https://poly.pizza/m/Ab12").prop
        page = self.client.get(reverse("admin:table_tableprop_change", args=[prop.pk]))
        self.assertContains(page, 'class="table-prop-preview"')
        self.assertContains(page, "three-0.169.0-GLTFLoader.js")
        self.assertContains(page, '<script type="importmap">')

    def test_staff_without_the_add_permission_cannot_import(self):
        staff = User.objects.create_user("staff", is_staff=True)
        staff.user_permissions.add(Permission.objects.get(codename="view_tableprop"))
        self.client.force_login(staff)
        response = self.client.post(
            self.url, {"what": "links", "links": "https://poly.pizza/m/Ab12"}
        )
        self.assertIn(response.status_code, (302, 403))
        self.assertFalse(TableProp.objects.exists())
