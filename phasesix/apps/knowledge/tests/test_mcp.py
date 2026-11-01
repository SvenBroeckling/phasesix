import base64
import hashlib
import io
import os
import re
import time
from datetime import date
from decimal import Decimal
from unittest import mock
from urllib.parse import urlsplit

from django.conf import settings
from django.core import signing
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.http import Http404
from django.test import Client, SimpleTestCase, override_settings
from django.test.client import BOUNDARY, MULTIPART_CONTENT, encode_multipart
from django.urls import path as route
from django.utils import translation
from django.utils.translation import gettext_lazy
from PIL import Image

from apps.knowledge import (
    docs,
    paths,  # noqa: F401 (registers the relations)
)
from apps.knowledge.docs import Doc, Entry, frontmatter, read_frontmatter
from apps.knowledge.images import UPLOAD_URL_SALT, load_image, sign_upload
from apps.knowledge.kinds import root
from apps.knowledge.kinds.character_relations import RELATIONS
from apps.knowledge.mcp import normalize, preferred_language
from apps.knowledge.models import AccessToken
from apps.knowledge.prompts import INSTRUCTIONS, PROMPTS
from apps.knowledge.tests.utils import (
    MCP_URL,
    KnowledgeTestCase,
    create_campaign,
    create_plot,
    create_user,
    image_bytes,
)
from apps.rules.models import Extension


class FailingDoc(Doc):
    """Raises what ``/fail/<kind>.md`` names; writes report path and language."""

    errors = {
        "missing": Http404("No such thing."),
        "denied": PermissionDenied("Not yours."),
        "invalid": ValidationError({"name": ["This field cannot be blank."]}),
        "crash": RuntimeError("boom"),
    }

    def read(self):
        if self.kind in self.errors:
            raise self.errors[self.kind]
        if self.kind == "linked":
            return docs.document(
                "test",
                "Linked",
                "[One](/plots/1.md), not ](https://example.com/x.md) "
                "or [rules](/rules/weapons/)",
                resource="/plots/1/",
                parent="/plots/1.md",
                children=["/plots/1/elements/2.md"],
                note="/not-a-document",
            )
        return f"lang={translation.get_language()}"

    def write(self, fields):
        if not fields:
            raise ValidationError("fields must not be empty")
        if self.kind == "extension":
            docs.assign(Extension(type="x"), fields, ["identifier"])
        return f"/fail/{self.kind}-{translation.get_language()}.md"

    def delete(self):
        pass


class ImageDoc(Doc):
    """Records its uploads in ``uploads``; only the ``main`` slot exists."""

    uploads = []

    def read(self):
        return docs.document("image", "Image", image_slots=["main"])

    def upload_image(self, image, **options):
        if options["slot"] != "main":
            raise ValidationError("unknown slot; image_slots: main")
        self.uploads.append((image.name, image.read(), options))
        return "https://example.com/media/image.png"


urlpatterns = [
    *root.patterns,
    route("fail/index.md", FailingDoc, {"kind": "list"}, name="fail-index"),
    route("fail/<slug:kind>.md", FailingDoc, name="fail"),
    route("img/<slug:kind>.md", ImageDoc, name="img"),
]

TEST_PATHS = mock.patch("apps.knowledge.mcp.PATHS_URLCONF", __name__)


class ProtocolTest(KnowledgeTestCase):
    def test_initialize_echoes_a_supported_protocol_version(self):
        result = self.rpc("initialize", protocolVersion="2025-06-18")["result"]
        self.assertEqual(result["protocolVersion"], "2025-06-18")
        self.assertEqual(result["instructions"], INSTRUCTIONS)
        self.assertEqual(set(result["capabilities"]), {"tools", "prompts"})

    def test_initialize_answers_an_unknown_version_with_the_newest(self):
        for version in ("2024-11-05", "2025-03-26"):
            with self.subTest(version=version):
                result = self.rpc("initialize", protocolVersion=version)["result"]
                self.assertEqual(result["protocolVersion"], "2025-11-25")

    def test_client_responses_are_accepted_without_a_body(self):
        response = self.post_rpc({"jsonrpc": "2.0", "id": 5, "result": {}})
        self.assertEqual(response.status_code, 202)

    def test_ping_returns_an_empty_result(self):
        self.assertEqual(self.rpc("ping"), {"jsonrpc": "2.0", "id": 1, "result": {}})

    def test_notifications_are_accepted_without_a_body(self):
        response = self.post_rpc(
            {"jsonrpc": "2.0", "method": "notifications/initialized"}
        )
        self.assertEqual(response.status_code, 202)
        self.assertEqual(response.content, b"")

    def test_get_is_not_allowed(self):
        response = self.client.get(MCP_URL, headers=self.auth())
        self.assertEqual(response.status_code, 405)

    def test_invalid_json_is_a_parse_error(self):
        response = self.client.post(
            MCP_URL, "{", content_type="application/json", headers=self.auth()
        )
        self.assertEqual(response.json()["error"]["code"], -32700)

    def test_batches_are_invalid_requests(self):
        response = self.post_rpc([{"jsonrpc": "2.0", "id": 1, "method": "ping"}])
        self.assertEqual(response.json()["error"]["code"], -32600)

    def test_unknown_methods_are_not_found(self):
        body = self.rpc("resources/list")
        self.assertEqual(body["error"]["code"], -32601)

    def test_params_must_be_an_object(self):
        response = self.post_rpc(
            {"jsonrpc": "2.0", "id": 7, "method": "ping", "params": [1]}
        )
        self.assertEqual(response.json()["id"], 7)
        self.assertEqual(response.json()["error"]["code"], -32602)

    def test_tools_list_offers_the_seven_tools(self):
        tools = self.rpc("tools/list")["result"]["tools"]
        self.assertEqual(
            [tool["name"] for tool in tools],
            [
                "read",
                "search",
                "write",
                "delete",
                "upload_image",
                "image_upload_url",
                "table_upload_url",
            ],
        )
        for tool in tools:
            self.assertEqual(tool["inputSchema"]["type"], "object")

    def test_unknown_tools_are_invalid_params(self):
        body = self.rpc("tools/call", name="shell", arguments={})
        self.assertEqual(body["error"]["code"], -32602)

    def test_prompts_list_offers_the_entry_points(self):
        prompts = self.rpc("prompts/list")["result"]["prompts"]
        self.assertEqual(
            [p["name"] for p in prompts], ["plot", "world", "data", "table"]
        )
        plot = prompts[0]
        self.assertEqual(
            [(a["name"], a["required"]) for a in plot["arguments"]],
            [("plot", True), ("goal", False)],
        )

    def test_prompts_get_renders_instructions_and_task(self):
        result = self.rpc(
            "prompts/get", name="plot", arguments={"plot": "12", "goal": "A heist"}
        )["result"]
        text = result["messages"][0]["content"]["text"]
        self.assertEqual(result["messages"][0]["role"], "user")
        self.assertTrue(text.startswith(INSTRUCTIONS))
        self.assertIn("/plots/12.md", text)
        self.assertIn("Goal: A heist", text)

    def test_instructions_explain_the_content_and_the_tools(self):
        for text in (
            "image_upload_url(path, slot)",
            'search(query, path="/worlds/<slug>")',
            "NPCs belong to the plot",
            "/campaigns/<slug>/foes/",
            "available.md",
            "table_upload_url(path, fields)",
            "A virtual table (/tables/<id>.md)",
            'then write the same path with lang="en"',
        ):
            self.assertIn(text, INSTRUCTIONS)

    def test_the_data_prompt_names_every_character_relation(self):
        notes = PROMPTS["data"].notes
        names = [relation.name for relation in RELATIONS]
        self.assertIn("weapons", names)
        for name in names:
            with self.subTest(name=name):
                self.assertRegex(notes, rf"(?<![\w-]){re.escape(name)}(?![\w-])")

    def test_the_plot_prompt_points_at_campaign_and_world(self):
        result = self.rpc("prompts/get", name="plot", arguments={"plot": "12"})
        text = result["result"]["messages"][0]["content"]["text"]
        self.assertIn('frontmatter "campaign"', text)
        self.assertIn("research the world's wiki", text)
        self.assertIn("/campaigns/<slug>/foes/", text)
        self.assertIn('its frontmatter "tables"', text)

    def test_the_table_prompt_takes_a_campaign_or_a_plot(self):
        for scope, expected in (
            ("bernstedt", "the campaign at /campaigns/bernstedt.md"),
            ("/campaigns/bernstedt.md", "/campaigns/bernstedt/tables/index.md"),
            ("campaigns/12", "the campaign at /campaigns/12.md"),
            (12, "the plot at /plots/12.md"),
            ("/plots/12.md", "/plots/12/tables/index.md"),
        ):
            with self.subTest(scope=scope):
                result = self.rpc(
                    "prompts/get",
                    name="table",
                    arguments={"scope": scope, "goal": "The ambush"},
                )
                text = result["result"]["messages"][0]["content"]["text"]
                self.assertTrue(text.startswith(INSTRUCTIONS))
                self.assertIn(expected, text)
                self.assertIn("Goal: The ambush", text)
                self.assertIn("Building a table:", text)

    def test_the_table_prompt_covers_the_building_steps(self):
        notes = PROMPTS["table"].notes
        for text in (
            "search the world's wiki",
            "/tables/<id>/sources.md",
            "map layer",
            "table_upload_url(path, fields)",
            '"hidden": true',
            "gm_notes",
            '{"on": "<map id>", "col": c, "row": r}',
            "never land on a map",
            "props and paths sparingly",
            '"start_view"',
            "Read the table again",
        ):
            with self.subTest(text=text):
                self.assertIn(text, notes)

    def test_the_data_prompt_covers_relations_and_foes(self):
        result = self.rpc("prompts/get", name="data", arguments={})
        text = result["result"]["messages"][0]["content"]["text"]
        self.assertIn("/characters/<slug>/<relation>/", text)
        self.assertIn('"buy"', text)
        self.assertIn("/foes/<slug>/actions/", text)

    def test_read_frontmatter_reads_what_frontmatter_writes(self):
        values = {"title": "A --- B", "image_slots": ["main"], "editable": True}
        text = frontmatter(**values, empty=None) + "\n# A\n\n---\n"
        self.assertEqual(read_frontmatter(text), values)
        self.assertEqual(read_frontmatter("# No frontmatter\n"), {})

    def test_prompts_get_accepts_plot_ids_and_paths(self):
        for plot in (12, "12", "/plots/12.md", "plots/12"):
            with self.subTest(plot=plot):
                result = self.rpc("prompts/get", name="plot", arguments={"plot": plot})
                text = result["result"]["messages"][0]["content"]["text"]
                self.assertIn("Work on the plot at /plots/12.md.", text)

    def test_prompts_get_validates_arguments(self):
        for name, arguments in (
            ("plot", {"plot": "abc"}),
            ("plot", {"plot": True}),
            ("plot", {"plot": "12", "goal": ["x"]}),
            ("world", {"world": "tirakan", "lang": "fr"}),
            ("table", {"scope": "/worlds/tirakan.md"}),
            ("table", {"scope": "a b"}),
            ("table", {"scope": True}),
        ):
            with self.subTest(arguments=arguments):
                body = self.rpc("prompts/get", name=name, arguments=arguments)
                self.assertEqual(body["error"]["code"], -32602)

    def test_the_world_prompt_starts_at_the_world_index(self):
        result = self.rpc(
            "prompts/get", name="world", arguments={"world": "tirakan", "lang": "de"}
        )
        text = result["result"]["messages"][0]["content"]["text"]
        self.assertIn("/worlds/tirakan/index.md", text)
        self.assertIn('search(query, path="/worlds/tirakan")', text)
        self.assertNotIn("/wiki/index.md", text)

    def test_prompts_get_needs_required_arguments(self):
        body = self.rpc("prompts/get", name="world", arguments={"world": "tirakan"})
        self.assertEqual(body["error"]["code"], -32602)

    def test_prompts_get_rejects_unknown_prompts(self):
        self.assertEqual(self.rpc("prompts/get", name="x")["error"]["code"], -32602)


class AuthTest(KnowledgeTestCase):
    def assertUnauthorized(self, response):
        self.assertEqual(response.status_code, 401)
        self.assertTrue(response["WWW-Authenticate"].startswith("Bearer"))

    def test_a_request_without_token_is_unauthorized(self):
        self.assertUnauthorized(self.client.post(MCP_URL, "{}", "application/json"))
        self.assertUnauthorized(self.client.get("/llm/index.md"))
        self.assertUnauthorized(
            self.client.put("/llm/index.md", image_bytes(), "image/png")
        )

    def test_a_session_alone_is_not_enough(self):
        self.client.force_login(self.user)
        self.assertUnauthorized(self.client.get("/llm/index.md"))

    def test_an_unknown_token_is_unauthorized(self):
        self.assertUnauthorized(self.mirror("index.md", token="p6_wrong"))
        self.assertUnauthorized(
            self.client.get("/llm/index.md", headers={"Authorization": "Basic x"})
        )

    def test_a_revoked_token_is_unauthorized(self):
        AccessToken.objects.filter(user=self.user).delete()
        self.assertUnauthorized(self.mirror("index.md"))

    def test_an_inactive_user_is_unauthorized(self):
        self.user.is_active = False
        self.user.save()
        self.assertUnauthorized(self.mirror("index.md"))

    def test_a_user_without_ai_access_is_forbidden(self):
        user = create_user("no-ai", may_use_ai=False)
        token = AccessToken.issue(user)
        self.assertEqual(self.mirror("index.md", token=token).status_code, 403)
        self.assertEqual(self.upload("index.md", token=token).status_code, 403)

    def test_only_the_digest_is_stored(self):
        access_token = AccessToken.objects.get(user=self.user)
        self.assertTrue(self.token.startswith("p6_"))
        self.assertEqual(
            access_token.digest, hashlib.sha256(self.token.encode()).hexdigest()
        )
        self.assertEqual(access_token.prefix, self.token[:8])
        stored = [str(value) for value in vars(access_token).values()]
        self.assertNotIn(self.token, stored)

    def test_a_new_token_replaces_the_old_one(self):
        new_token = AccessToken.issue(self.user)
        self.assertEqual(AccessToken.objects.filter(user=self.user).count(), 1)
        self.assertUnauthorized(self.mirror("index.md"))
        self.assertEqual(self.mirror("index.md", token=new_token).status_code, 200)

    def test_use_is_recorded(self):
        self.mirror("index.md")
        self.assertIsNotNone(AccessToken.objects.get(user=self.user).last_used_at)

    def test_too_many_requests_are_rate_limited(self):
        with mock.patch("apps.knowledge.mcp.RATE", "2/m"):
            self.assertEqual(self.mirror("index.md").status_code, 200)
            self.assertEqual(self.mirror("index.md").status_code, 200)
            self.assertEqual(self.mirror("index.md").status_code, 429)
            self.assertEqual(self.rpc_status(), 429)

    def rpc_status(self):
        return self.post_rpc({"jsonrpc": "2.0", "id": 1, "method": "ping"}).status_code


@TEST_PATHS
class ToolTest(KnowledgeTestCase):
    def test_read_normalises_paths(self):
        for path in ("/index.md", "index.md", "/", "index"):
            with self.subTest(path=path):
                self.assertIn("okf_version", self.call("read", path=path))

    def test_read_falls_back_to_the_index_of_a_folder(self):
        self.assertEqual(self.call("read", path="/fail"), "lang=en")

    def test_unknown_paths_are_tool_errors(self):
        text = self.call("read", path="/nowhere.md", expect_error=True)
        self.assertIn("/nowhere.md", text)

    def test_kind_errors_are_tool_errors(self):
        for kind, message in (
            ("missing", "No such thing."),
            ("denied", "Not yours."),
            ("invalid", "name: This field cannot be blank."),
        ):
            with self.subTest(kind=kind):
                text = self.call("read", path=f"/fail/{kind}.md", expect_error=True)
                self.assertEqual(text, message)

    def test_tools_use_the_requested_or_profile_language(self):
        self.assertEqual(self.call("read", path="/fail/x.md", lang="de"), "lang=de")
        self.assertEqual(self.call("read", path="/fail/x.md"), "lang=en")
        self.user.profile.settings_language_preference = "de"
        self.user.profile.save()
        self.assertEqual(self.call("read", path="/fail/x.md"), "lang=de")

    def test_unexpected_errors_are_logged_internal_errors(self):
        with self.assertLogs("apps.knowledge.mcp", "ERROR") as logs:
            body = self.rpc(
                "tools/call", name="read", arguments={"path": "/fail/crash"}
            )
        self.assertEqual(body["error"], {"code": -32603, "message": "Internal error"})
        self.assertIn("boom", logs.output[0])

    def test_unknown_languages_are_tool_errors(self):
        self.call("read", path="/index.md", lang="fr", expect_error=True)

    def test_write_returns_the_saved_path(self):
        text = self.call("write", path="/fail/", fields={"a": 1}, lang="de")
        self.assertEqual(text, "Saved /fail/list-de.md")

    def test_write_needs_a_fields_object(self):
        self.call("write", path="/fail/x.md", fields="name", expect_error=True)
        text = self.call("write", path="/fail/x.md", fields={}, expect_error=True)
        self.assertEqual(text, "fields must not be empty")

    def test_documents_are_read_only_by_default(self):
        text = self.call("write", path="/index.md", fields={"a": 1}, expect_error=True)
        self.assertEqual(text, "This document is read-only.")
        self.call("delete", path="/index.md", expect_error=True)

    def test_delete_reports_the_deleted_path(self):
        self.assertEqual(self.call("delete", path="fail/x"), "Deleted /fail/x.md")

    def test_missing_arguments_are_tool_errors(self):
        self.call("read", expect_error=True)
        self.call("search", query=" ", expect_error=True)

    def test_search_merges_scopes_and_caps_results(self):
        def plots(ctx, query):
            yield Entry("/plots/1.md", "One", query)
            yield Entry("/plots/1/elements/2.md", "Two", "")
            yield Entry("/plots/12.md", "Twelve", "")
            yield Entry("/plots/1.md", "One again", "")

        def many(ctx, query):
            return [Entry(f"/foes/{n}.md", f"Foe {n}", "") for n in range(50)]

        with mock.patch.object(docs, "SEARCHERS", [plots, many]):
            scoped = self.call("search", query="orc", path="/plots/1")
            everything = self.call("search", query="orc")
        self.assertIn("* [One](/plots/1.md) - orc", scoped)
        self.assertIn("/plots/1/elements/2.md", scoped)
        self.assertNotIn("/plots/12.md", scoped)
        self.assertNotIn("One again", scoped)
        self.assertEqual(everything.count("\n* "), 30)

    def test_search_takes_the_searchers_in_turn(self):
        def wiki(ctx, query):
            return [Entry(f"/worlds/w/wiki/{n}.md", f"Page {n}", "") for n in range(50)]

        def characters(ctx, query):
            return [
                Entry("/characters/a.md", "A", ""),
                Entry("/characters/b.md", "B", ""),
            ]

        with mock.patch.object(docs, "SEARCHERS", [wiki, characters]):
            text = self.call("search", query="a")
        lines = [line for line in text.splitlines() if line.startswith("* ")]
        self.assertEqual(len(lines), 30)
        self.assertEqual(
            lines[:4],
            [
                "* [Page 0](/worlds/w/wiki/0.md)",
                "* [A](/characters/a.md)",
                "* [Page 1](/worlds/w/wiki/1.md)",
                "* [B](/characters/b.md)",
            ],
        )

    def test_an_empty_search_says_so(self):
        with mock.patch.object(docs, "SEARCHERS", [lambda ctx, query: []]):
            text = self.call("search", query="nothing")
        self.assertEqual(text, "# Search: nothing\n\nNo matches.\n")

    def test_validation_errors_use_the_requested_language(self):
        for lang, message in (
            ("en", "identifier: This field cannot be blank."),
            ("de", "identifier: Dieses Feld darf nicht leer sein."),
        ):
            with self.subTest(lang=lang):
                text = self.call(
                    "write",
                    path="/fail/extension.md",
                    fields={"identifier": ""},
                    lang=lang,
                    expect_error=True,
                )
                self.assertEqual(text, message)


@TEST_PATHS
class MirrorTest(KnowledgeTestCase):
    def test_documents_are_served_as_markdown(self):
        response = self.mirror("index.md")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "text/markdown; charset=utf-8")
        self.assertEqual(self.mirror("").content, response.content)

    def test_mirror_paths_stay_below_the_mirror(self):
        text = self.mirror("fail/linked.md").content.decode()
        self.assertIn('parent: "/llm/plots/1.md"', text)
        self.assertIn('children: ["/llm/plots/1/elements/2.md"]', text)
        self.assertIn('note: "/not-a-document"', text)
        self.assertIn(f'resource: "{settings.BASE_URL}/plots/1/"', text)
        self.assertIn("[One](/llm/plots/1.md)", text)
        self.assertIn("](https://example.com/x.md)", text)
        self.assertIn("[rules](/rules/weapons/)", text)
        self.assertIn(
            "](/llm/plots/index.md)", self.mirror("index.md").content.decode()
        )

    def test_tools_keep_root_absolute_paths(self):
        text = self.call("read", path="/fail/linked.md")
        self.assertIn('parent: "/plots/1.md"', text)
        self.assertIn("[One](/plots/1.md)", text)

    def test_errors_map_to_http_statuses(self):
        for path, status in (
            ("nowhere.md", 404),
            ("fail/missing.md", 404),
            ("fail/denied.md", 403),
            ("fail/invalid.md", 400),
        ):
            with self.subTest(path=path):
                self.assertEqual(self.mirror(path).status_code, status)

    def test_language_comes_from_query_then_accept_language(self):
        self.assertEqual(self.mirror("fail/x.md?lang=de").content, b"lang=de")
        response = self.mirror("fail/x.md", headers={"Accept-Language": "de-DE,en"})
        self.assertEqual(response.content, b"lang=de")
        self.assertEqual(self.mirror("fail/x.md").content, b"lang=en")

    def test_the_mirror_only_takes_images(self):
        response = self.client.delete("/llm/index.md", headers=self.auth())
        self.assertEqual(response.status_code, 405)
        response = self.client.post(
            "/llm/index.md", b"", "image/png", headers=self.auth()
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn(b"curl -T image.png", response.content)


@TEST_PATHS
class UploadTest(KnowledgeTestCase):
    OPTIONS = {
        "slot": "main",
        "caption": "At the gate",
        "copyright": "Artist",
        "copyright_url": "https://example.com/artist",
    }

    def setUp(self):
        super().setUp()
        ImageDoc.uploads.clear()

    def upload_tool(self, data, expect_error=False, **arguments):
        if isinstance(data, bytes):
            data = base64.b64encode(data).decode()
        arguments.setdefault("path", "/img/x.md")
        return self.call(
            "upload_image", expect_error=expect_error, data=data, **arguments
        )

    def test_base64_reaches_the_document(self):
        text = self.upload_tool(
            image_bytes(), filename="My Portrait!.png", **self.OPTIONS
        )
        self.assertEqual(
            text,
            "Saved image: https://example.com/media/image.png (document /img/x.md)",
        )
        self.assertEqual(
            ImageDoc.uploads, [("my-portrait.png", image_bytes(), self.OPTIONS)]
        )

    def test_data_urls_are_accepted_and_the_format_is_detected(self):
        encoded = base64.b64encode(image_bytes("JPEG")).decode()
        data = "data:image/png;base64," + "\n".join(
            encoded[i : i + 40] for i in range(0, len(encoded), 40)
        )
        self.upload_tool(data, filename="scene.png")
        name, content, options = ImageDoc.uploads[0]
        self.assertEqual((name, content), ("scene.jpg", image_bytes("JPEG")))
        self.assertEqual(
            options,
            {"slot": "main", "caption": "", "copyright": "", "copyright_url": ""},
        )

    def test_the_raw_mirror_body_reaches_the_document(self):
        response = self.upload("img/x.md", filename="npc.webp", **self.OPTIONS)
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(
            response.json(),
            {"path": "/llm/img/x.md", "image": "https://example.com/media/image.png"},
        )
        self.assertEqual(ImageDoc.uploads, [("npc.png", image_bytes(), self.OPTIONS)])

    def test_a_multipart_mirror_upload_reaches_the_document(self):
        response = self.upload(
            "img/x",
            image_bytes("GIF"),
            multipart=True,
            filename="Map.gif",
            **self.OPTIONS,
        )
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()["path"], "/llm/img/x.md")
        self.assertEqual(
            ImageDoc.uploads, [("map.gif", image_bytes("GIF"), self.OPTIONS)]
        )

    def test_multipart_also_works_with_put(self):
        body = encode_multipart(
            BOUNDARY,
            {"file": SimpleUploadedFile("a.png", image_bytes()), "caption": "c"},
        )
        response = self.client.put(
            "/llm/img/x.md", body, MULTIPART_CONTENT, headers=self.auth()
        )
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(ImageDoc.uploads[0][0], "a.png")
        self.assertEqual(ImageDoc.uploads[0][2]["caption"], "c")

    def test_the_mirror_needs_no_csrf_token(self):
        client = Client(enforce_csrf_checks=True)
        response = client.put(
            "/llm/img/x.md", image_bytes(), "image/png", headers=self.auth()
        )
        self.assertEqual(response.status_code, 200, response.content)

    def test_files_that_are_no_supported_images_are_refused(self):
        svg = b'<svg xmlns="http://www.w3.org/2000/svg" width="1" height="1"/>'
        for data in (b"hello", svg, image_bytes("BMP"), image_bytes()[:30]):
            with self.subTest(data=data[:10]):
                text = self.upload_tool(data, expect_error=True)
                self.assertEqual(
                    text, "The file is not a JPEG, PNG, WebP or GIF image."
                )
                self.assertEqual(self.upload("img/x.md", data).status_code, 400)
        self.assertEqual(ImageDoc.uploads, [])

    def test_bad_base64_and_arguments_are_refused(self):
        for data, message in (
            ("not base64!", "'data' is not valid base64."),
            ("data:image/png,abc", "A data URL must be base64-encoded"),
            ("", "'data' must be a non-empty string."),
        ):
            with self.subTest(data=data):
                self.assertIn(message, self.upload_tool(data, expect_error=True))
        text = self.upload_tool(image_bytes(), caption=1, expect_error=True)
        self.assertEqual(text, "'caption' must be a string.")
        self.assertEqual(ImageDoc.uploads, [])

    @override_settings(KNOWLEDGE_MAX_IMAGE_BYTES=50)
    def test_oversize_images_are_refused_with_the_limit(self):
        data = image_bytes(size=(64, 64)) + b"\0" * 100
        text = self.upload_tool(data, expect_error=True)
        self.assertIn("limit is", text)
        self.assertEqual(self.upload("img/x.md", data).status_code, 413)
        response = self.upload("img/x.md", data, multipart=True)
        self.assertEqual(response.status_code, 413)
        self.assertIn(b"limit is", response.content)
        self.assertEqual(ImageDoc.uploads, [])

    @override_settings(KNOWLEDGE_MAX_IMAGE_BYTES=0)
    def test_oversize_mcp_requests_are_refused(self):
        response = self.post_rpc({"data": "A" * (1024 * 1024 + 1)})
        self.assertEqual(response.status_code, 413)

    @override_settings(TABLE_MAX_IMAGE_PIXELS=3)
    def test_images_with_too_many_pixels_are_refused(self):
        text = self.upload_tool(image_bytes(size=(2, 2)), expect_error=True)
        self.assertEqual(text, "The image has more than 0 megapixels.")
        self.assertEqual(self.upload("img/x.md").status_code, 400)

    def test_documents_without_images_say_so(self):
        for path in ("/index.md", "/fail/x.md"):
            with self.subTest(path=path):
                text = self.upload_tool(image_bytes(), path=path, expect_error=True)
                self.assertEqual(text, "This document has no image to upload.")
                response = self.upload(path)
                self.assertEqual(response.status_code, 403)
                self.assertEqual(
                    response.content, b"This document has no image to upload."
                )

    def test_kind_errors_map_to_http_statuses(self):
        response = self.upload("img/x.md", slot="backdrop")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.content, b"unknown slot; image_slots: main")
        self.assertEqual(self.upload("nowhere.md").status_code, 404)
        response = self.upload("img/x.md", multipart=True, filename="a.png", caption="")
        self.assertEqual(response.status_code, 200)
        response = self.client.post(
            "/llm/img/x.md", {"caption": "no file"}, headers=self.auth()
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn(b"'file'", response.content)


@TEST_PATHS
class UploadUrlTest(KnowledgeTestCase):
    OPTIONS = {
        "slot": "main",
        "caption": "At the gate",
        "copyright": "Artist",
        "copyright_url": "https://example.com/artist",
    }

    def setUp(self):
        super().setUp()
        ImageDoc.uploads.clear()
        # No Authorization header and CSRF checks like a plain curl.
        self.curl = Client(enforce_csrf_checks=True)

    def upload_url(self, path="/img/x.md", **arguments):
        """The site path of the URL the ``image_upload_url`` tool returns."""
        text = self.call("image_upload_url", path=path, **arguments)
        url = re.search(r"https?://\S+/llm/upload/[^\s\"]+", text).group()
        self.assertTrue(url.startswith(settings.BASE_URL))
        return urlsplit(url).path

    def put(self, url, data=None):
        data = image_bytes() if data is None else data
        return self.curl.put(url, data, "image/png")

    def signed_url(self, access_token, **payload):
        """An upload URL signed like the tool's, with ``payload`` changed."""
        signed = sign_upload(
            access_token, "/img/x.md", {"filename": "", **self.OPTIONS}
        )
        values = {**signing.loads(signed, salt=UPLOAD_URL_SALT), **payload}
        return f"/llm/upload/{signing.dumps(values, salt=UPLOAD_URL_SALT)}"

    def assertRefused(self, response, status, message):
        self.assertEqual(response.status_code, status, response.content)
        self.assertIn(message, response.content.decode())
        self.assertEqual(ImageDoc.uploads, [])

    def test_a_raw_upload_needs_no_authorization(self):
        url = self.upload_url(filename="npc.webp", **self.OPTIONS)
        response = self.put(url)
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(
            response.json(),
            {"path": "/llm/img/x.md", "image": "https://example.com/media/image.png"},
        )
        self.assertEqual(ImageDoc.uploads, [("npc.png", image_bytes(), self.OPTIONS)])

    def test_a_multipart_upload_takes_the_options_from_the_url(self):
        url = self.upload_url("/img/x", **self.OPTIONS)
        file = SimpleUploadedFile("Map.gif", image_bytes("GIF"))
        response = self.curl.post(url, {"file": file, "caption": "ignored"})
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()["path"], "/llm/img/x.md")
        self.assertEqual(
            ImageDoc.uploads, [("map.gif", image_bytes("GIF"), self.OPTIONS)]
        )

    def test_overlong_options_are_refused_before_signing(self):
        for name, length in (("caption", 121), ("copyright", 41), ("filename", 101)):
            with self.subTest(name=name):
                text = self.call(
                    "image_upload_url",
                    path="/img/x.md",
                    expect_error=True,
                    **{name: "x" * length},
                )
                self.assertIn(f"'{name}' is longer than {length - 1} characters", text)
        self.assertIn(
            "/llm/upload/",
            self.call("image_upload_url", path="/img/x.md", caption="x" * 120),
        )

    def test_the_tool_text_explains_the_upload(self):
        text = self.call("image_upload_url", path="/img/x.md")
        self.assertIn("for one upload within 15 minutes", text)
        self.assertIn('curl -T portrait.png "http', text)
        self.assertIn("without an Authorization header", text)

    def test_the_url_works_once(self):
        url = self.upload_url()
        self.assertEqual(self.put(url).status_code, 200)
        self.assertEqual(len(ImageDoc.uploads), 1)
        response = self.put(url)
        self.assertEqual(response.status_code, 410)
        self.assertIn(b"already been used", response.content)
        self.assertEqual(len(ImageDoc.uploads), 1)
        self.assertEqual(self.put(self.upload_url()).status_code, 200)

    def test_a_failed_upload_leaves_the_url_usable(self):
        url = self.upload_url()
        response = self.put(url, b"hello")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(
            response.content, b"The file is not a JPEG, PNG, WebP or GIF image."
        )
        self.assertEqual(self.put(url).status_code, 200)

    def test_an_expired_url_is_refused(self):
        sixteen_minutes_ago = time.time() - 16 * 60
        with mock.patch(
            "django.core.signing.time.time", return_value=sixteen_minutes_ago
        ):
            url = self.upload_url()
        self.assertRefused(self.put(url), 410, "expired")

    def test_a_tampered_url_is_refused(self):
        url = self.upload_url()
        signed = url.removeprefix("/llm/upload/")
        payload = signing.loads(signed, salt=UPLOAD_URL_SALT)
        forged = signing.dumps(payload, key="not-the-secret", salt=UPLOAD_URL_SALT)
        for bad in (signed[:-2], signed + "x", forged, "x"):
            with self.subTest(bad=bad[-6:]):
                response = self.put(f"/llm/upload/{bad}")
                self.assertRefused(response, 400, "not a valid upload URL")

    def test_a_revoked_or_replaced_token_kills_the_url(self):
        url = self.upload_url()
        AccessToken.issue(self.user)
        self.assertRefused(self.put(url), 403, "has been revoked")
        AccessToken.objects.filter(user=self.user).delete()
        self.assertRefused(self.put(url), 403, "has been revoked")

    def test_a_url_for_another_users_token_is_refused(self):
        other = create_user("other")
        AccessToken.issue(other)
        url = self.signed_url(AccessToken.objects.get(user=other), user=self.user.pk)
        self.assertRefused(self.put(url), 403, "has been revoked")

    def test_inactive_users_and_users_without_ai_access_are_refused(self):
        url = self.upload_url()
        self.user.is_active = False
        self.user.save()
        self.assertRefused(self.put(url), 403, "has been revoked")
        user = create_user("no-ai", may_use_ai=False)
        AccessToken.issue(user)
        url = self.signed_url(AccessToken.objects.get(user=user))
        self.assertRefused(self.put(url), 403, "not enabled")

    def test_the_tool_checks_document_and_slot(self):
        for path, slot, message in (
            ("/nowhere.md", "main", "No document at /nowhere.md"),
            ("/index.md", "main", "This document has no image you may upload."),
            ("/fail/denied.md", "main", "Not yours."),
            (
                "/img/x.md",
                "backdrop",
                "Unknown image slot 'backdrop'; image_slots: main.",
            ),
        ):
            with self.subTest(path=path, slot=slot):
                text = self.call(
                    "image_upload_url", path=path, slot=slot, expect_error=True
                )
                self.assertIn(message, text)
        text = self.call(
            "image_upload_url", path="/img/x.md", caption=1, expect_error=True
        )
        self.assertEqual(text, "'caption' must be a string.")

    @override_settings(KNOWLEDGE_MAX_IMAGE_BYTES=50)
    def test_oversize_images_are_refused_with_the_limit(self):
        data = image_bytes(size=(64, 64)) + b"\0" * 100
        self.assertRefused(self.put(self.upload_url(), data), 413, "limit is")
        file = SimpleUploadedFile("big.png", data)
        response = self.curl.post(self.upload_url(), {"file": file})
        self.assertRefused(response, 413, "limit is")

    def test_upload_urls_are_rate_limited_per_user(self):
        first, second = self.upload_url(), self.upload_url()
        with mock.patch("apps.knowledge.mcp.RATE", "1/m"):
            self.assertEqual(self.put(first).status_code, 200)
            self.assertEqual(self.put(second).status_code, 429)

    def test_only_uploads_are_accepted(self):
        url = self.upload_url()
        self.assertEqual(self.curl.get(url).status_code, 405)
        self.assertEqual(self.curl.delete(url).status_code, 405)
        self.assertEqual(self.put(url).status_code, 200)


class SaveImageTest(KnowledgeTestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.campaign = create_campaign("Saga", cls.user)

    def test_save_image_stores_the_file_and_copyright(self):
        self.campaign.image_focal_x = 10
        self.campaign.save()
        image = load_image(image_bytes(), "gate.png")
        docs.save_image(
            self.campaign, image, copyright="Artist", copyright_url="https://a.example"
        )
        self.campaign.refresh_from_db()
        self.assertRegex(self.campaign.image.name, r"^campaign_images/gate.*\.png$")
        self.assertTrue(self.campaign.image.path.startswith(settings.MEDIA_ROOT))
        self.assertTrue(os.path.exists(self.campaign.image.path))
        self.assertEqual(self.campaign.image_focal_x, 50)
        self.assertEqual(self.campaign.image_copyright, "Artist")
        self.assertEqual(self.campaign.image_copyright_url, "https://a.example")
        self.assertEqual(
            docs.image_url(self.campaign.image),
            docs.absolute_url(self.campaign.image.url),
        )
        self.assertTrue(docs.image_url(self.campaign.image).startswith("http"))

    def test_save_image_sets_the_backdrop_copyright(self):
        self.campaign.backdrop_image_focal_y = 10
        self.campaign.save()
        image = load_image(image_bytes(), "sky.png")
        docs.save_image(self.campaign, image, field="backdrop_image", copyright="Me")
        self.campaign.refresh_from_db()
        self.assertTrue(
            self.campaign.backdrop_image.name.startswith("campaign_backdrop")
        )
        self.assertEqual(self.campaign.backdrop_image_focal_y, 50)
        self.assertEqual(self.campaign.backdrop_copyright, "Me")
        self.assertFalse(self.campaign.image)

    def test_save_image_validates_the_copyright(self):
        image = load_image(image_bytes(), "gate.png")
        with self.assertRaises(ValidationError):
            docs.save_image(self.campaign, image, copyright="x" * 41)
        self.campaign.refresh_from_db()
        self.assertFalse(self.campaign.image)

    def test_image_url_is_none_without_a_file(self):
        self.assertIsNone(docs.image_url(self.campaign.image))
        self.assertIsNone(docs.image_url(None))


class LoadImageTest(SimpleTestCase):
    def test_file_names_are_slugified_with_the_detected_suffix(self):
        for filename, data, expected in (
            ("../../etc/Évil Name.PNG", image_bytes("JPEG"), "evil-name.jpg"),
            ("C:\\Users\\me\\pic.webp", image_bytes("WEBP"), "pic.webp"),
            ("", image_bytes(), "image.png"),
            ("...", image_bytes("GIF"), "image.gif"),
        ):
            with self.subTest(filename=filename):
                self.assertEqual(load_image(data, filename).name, expected)

    def test_multi_picture_camera_jpegs_are_accepted(self):
        frame = Image.new("RGB", (2, 2))
        buffer = io.BytesIO()
        frame.save(buffer, "MPO", save_all=True, append_images=[frame.copy()])
        self.assertEqual(load_image(buffer.getvalue(), "photo").name, "photo.jpg")


class RootTest(KnowledgeTestCase):
    def test_root_index_lists_the_three_entry_points(self):
        text = self.call("read", path="/index.md")
        self.assertTrue(text.startswith('---\nokf_version: "0.2"\n---\n'))
        for heading in ("## Plots", "## Worlds", "## Game data"):
            self.assertIn(heading, text)
        for entry_path in (
            "/plots/index.md",
            "/worlds/index.md",
            "/characters/index.md",
            "/campaigns/index.md",
        ):
            self.assertIn(f"]({entry_path})", text)

    def test_plots_index_lists_plots_by_role(self):
        player = create_user("player")
        stranger = create_user("stranger")
        own = create_campaign("Own", self.user)
        played = create_campaign("Played", player, players=[self.user])
        other = create_campaign("Other", stranger)
        own_plot = create_plot("Own plot", self.user, own)
        played_plot = create_plot("Played plot", player, played)
        create_plot("Other plot", stranger, other)
        create_plot("Master", stranger, extensions_from=other)

        text = self.call("read", path="/plots/index.md")
        game_master, player_part = text.split("## Player")
        self.assertIn(f"* [Own plot](/plots/{own_plot.pk}.md) - Own", game_master)
        self.assertIn(f"[Played plot](/plots/{played_plot.pk}.md)", player_part)
        self.assertNotIn("Other plot", text)
        self.assertNotIn("Master", text)

        self.user.is_staff = True
        self.user.save()
        self.assertIn("## Master plots", self.call("read", path="/plots/index.md"))

    def test_plots_index_leaves_out_a_campaign_name_equal_to_the_title(self):
        plot = create_plot("Same", self.user, create_campaign("Same", self.user))
        text = self.call("read", path="/plots/index.md")
        self.assertIn(f"* [Same](/plots/{plot.pk}.md)\n", text)


class DocsTest(SimpleTestCase):
    def test_document_writes_json_frontmatter(self):
        text = docs.document(
            "plot",
            'The "Heist"',
            "Body\n",
            description="Ä plot",
            resource="/plots/1/",
            editable=True,
            fields={"name": "text"},
            lang=None,
        )
        self.assertEqual(
            text,
            "---\n"
            'type: "plot"\n'
            'title: "The \\"Heist\\""\n'
            'description: "Ä plot"\n'
            f'resource: "{settings.BASE_URL}/plots/1/"\n'
            "editable: true\n"
            'fields: {"name": "text"}\n'
            "---\n\n"
            '# The "Heist"\n\n'
            "Body\n",
        )

    def test_frontmatter_writes_other_values_as_strings(self):
        with translation.override("en"):
            text = docs.frontmatter(
                title=gettext_lazy("Plots"),
                day=date(2026, 10, 24),
                price=Decimal("1.5"),
            )
        self.assertEqual(
            text, '---\ntitle: "Plots"\nday: "2026-10-24"\nprice: "1.5"\n---\n'
        )

    def test_index_lists_entries_per_section(self):
        text = docs.index(
            "Plots",
            {"Mine": [Entry("/plots/1.md", "A [b]", "x\ny")], "Empty": []},
            intro="Intro",
        )
        self.assertEqual(
            text,
            "# Plots\n\nIntro\n\n## Mine\n\n* [A \\[b\\]](/plots/1.md) - x y"
            "\n\n## Empty\n\nNothing here yet.\n",
        )

    def test_normalize(self):
        for given, expected in (
            ("", "/index.md"),
            ("/", "/index.md"),
            ("plots/", "/plots/index.md"),
            ("/plots/1", "/plots/1.md"),
            ("/plots/1.md", "/plots/1.md"),
        ):
            with self.subTest(given=given):
                self.assertEqual(normalize(given), expected)

    def test_preferred_language_falls_back_to_english(self):
        self.assertEqual(preferred_language(None, "fr", "de"), "de")
        self.assertEqual(preferred_language(None), "en")

    def test_link_reverses_bundle_paths(self):
        self.assertEqual(docs.link("plots"), "/plots/index.md")


class AssignTest(KnowledgeTestCase):
    def test_assign_whitelists_and_translates(self):
        extension = Extension(identifier="x", type="x")
        with self.assertRaisesMessage(
            ValidationError, "unknown field 'type'; writable: name"
        ):
            docs.assign(extension, {"type": "w"}, ["name"], translated=["name"])
        with translation.override("en"):
            docs.assign(extension, {"name": "Lore"}, ["name"], translated=["name"])
        self.assertEqual(extension.name_en, "Lore")
        with self.assertRaises(ValidationError):
            docs.assign(extension, {"name": "x" * 500}, ["name"], translated=["name"])

    def test_assign_checks_json_types(self):
        allowed = ["identifier", "ordering", "is_active", "year_range"]
        for fields, message in (
            ({"identifier": ["a"]}, "identifier: expected a string"),
            ({"identifier": 5}, "identifier: expected a string"),
            ({"identifier": None}, "identifier: expected a string"),
            ({"ordering": "3"}, "ordering: expected an integer"),
            ({"ordering": True}, "ordering: expected an integer"),
            ({"is_active": 1}, "is_active: expected true or false"),
            ({"year_range": {}}, "year_range: expected a string"),
        ):
            with self.subTest(fields=fields):
                with self.assertRaisesMessage(ValidationError, message):
                    docs.assign(
                        Extension(type="x"), fields, allowed, translated=["year_range"]
                    )

        extension = Extension(type="x")
        with translation.override("en"):
            docs.assign(
                extension,
                {
                    "identifier": "x",
                    "ordering": 2,
                    "is_active": False,
                    "year_range": None,
                },
                allowed,
                translated=["year_range"],
            )
        self.assertEqual(
            (extension.identifier, extension.ordering, extension.is_active),
            ("x", 2, False),
        )
        self.assertIsNone(extension.year_range_en)
