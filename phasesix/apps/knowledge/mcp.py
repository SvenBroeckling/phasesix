"""The MCP endpoint (stateless JSON-RPC over Streamable HTTP) and the mirror.

Both authenticate with an ``Authorization: Bearer`` header only, never the
session, so CSRF does not apply. Every POST gets one ``application/json``
answer; notifications get 202 and GET on the MCP endpoint 405. The mirror
answers GET with Markdown and takes image uploads with PUT or POST.

The upload URLs of the ``image_upload_url`` and ``table_upload_url`` tools
stand in for the bearer token: their signature names the user and token, and
they work only once.
"""

import base64
import binascii
import hashlib
import json
import logging
import re
import tempfile

from django.conf import settings
from django.core import signing
from django.core.cache import cache
from django.core.exceptions import (
    NON_FIELD_ERRORS,
    ObjectDoesNotExist,
    PermissionDenied,
    ValidationError,
)
from django.core.files import File
from django.db import transaction
from django.http import (
    Http404,
    HttpResponse,
    HttpResponsePermanentRedirect,
    JsonResponse,
)
from django.http.multipartparser import MultiPartParserError
from django.urls import Resolver404, resolve, reverse
from django.utils import translation
from django.utils.decorators import method_decorator
from django.utils.translation.trans_real import parse_accept_lang_header
from django.views import View
from django.views.decorators.csrf import csrf_exempt
from django_ratelimit.core import is_ratelimited
from taflor_server import api
from taflor_server.api import remove_files_on_error

from apps.knowledge import docs
from apps.knowledge import search as site_search
from apps.knowledge.docs import (
    LANGUAGES,
    PATHS_URLCONF,
    Context,
    absolute_url,
    index,
    read_frontmatter,
)
from apps.knowledge.images import (
    TABLE_UPLOAD_URL_SALT,
    TOO_LARGE,
    UPLOAD_URL_MAX_AGE,
    UPLOAD_URL_SALT,
    load_image,
    sign_upload,
    too_large,
    unsign_upload,
)
from apps.knowledge.models import AccessToken, token_digest
from apps.knowledge.prompts import INSTRUCTIONS, PROMPTS
from apps.portal.models import user_may_use_ai
from apps.table_phasesix import docs as table_docs
from apps.worlds.middleware import renamed_world_slug

logger = logging.getLogger(__name__)

# 2025-03-26 is left out: it still had batches, which this server rejects.
PROTOCOL_VERSIONS = ("2025-06-18", "2025-11-25")
RATE = "120/m"
SEARCH_LIMIT = 30
# Site search hits the search tool lists before its own searchers' results.
SITE_FIRST = 20
# Room for the multipart framing around a file of the largest size.
MULTIPART_OVERHEAD_BYTES = 64 * 1024

PARSE_ERROR = -32700
INVALID_REQUEST = -32600
METHOD_NOT_FOUND = -32601
INVALID_PARAMS = -32602
INTERNAL_ERROR = -32603

LANG_PROPERTY = {
    "type": "string",
    "enum": list(LANGUAGES),
    "description": "Language of translated documents; defaults to the user's.",
}
PATH_PROPERTY = {"type": "string", "description": "A document path, e.g. /index.md."}
IMAGE_OPTIONS = ("slot", "caption", "copyright", "copyright_url")
# The model field lengths (WikiPageImage.caption, image_copyright, ...); a slot
# may hold an extension's identifier (main:<world>).
IMAGE_OPTION_LENGTHS = {
    "filename": 100,
    "slot": 40,
    "caption": 120,
    "copyright": 40,
    "copyright_url": 150,
}
IMAGE_PROPERTIES = {
    "filename": {
        "type": "string",
        "description": "A file name for the image, e.g. portrait.png.",
    },
    "slot": {
        "type": "string",
        "description": "One of the document's image_slots.",
        "default": "main",
    },
    "caption": {
        "type": "string",
        "description": "Caption of an additional image, at most 120 characters.",
    },
    "copyright": {
        "type": "string",
        "description": "Artist or copyright holder, at most 40 characters.",
    },
    "copyright_url": {
        "type": "string",
        "description": "Where the image comes from, at most 150 characters.",
    },
}

TOOLS = [
    {
        "name": "read",
        "description": "Read the Markdown document at a path. Start at /index.md.",
        "inputSchema": {
            "type": "object",
            "properties": {"path": PATH_PROPERTY, "lang": LANG_PROPERTY},
            "required": ["path"],
        },
        "annotations": {"readOnlyHint": True},
    },
    {
        "name": "search",
        "description": (
            "Search the site by relevance: wiki pages, worlds, rules material, "
            "spells, foes, the rulebook, characters, campaigns, master plots, "
            "the forum, and your plots' contents. Your own content comes first. "
            "Hits with a document path can be read; the others are web pages."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "path": {
                    "type": "string",
                    "description": "Only search below this path.",
                    "default": "/",
                },
                "lang": LANG_PROPERTY,
            },
            "required": ["query"],
        },
        "annotations": {"readOnlyHint": True},
    },
    {
        "name": "write",
        "description": (
            "Change the fields of a document, or create one by writing to a "
            "list (a path ending in / or index.md). Only the fields listed in "
            "the document's frontmatter are writable. Returns the saved path."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": PATH_PROPERTY,
                "fields": {"type": "object", "description": "Field values."},
                "lang": LANG_PROPERTY,
            },
            "required": ["path", "fields"],
        },
        "annotations": {"destructiveHint": False},
    },
    {
        "name": "delete",
        "description": "Delete the document at a path.",
        "inputSchema": {
            "type": "object",
            "properties": {"path": PATH_PROPERTY},
            "required": ["path"],
        },
        "annotations": {"destructiveHint": True},
    },
    {
        "name": "upload_image",
        "description": (
            "Upload a JPEG, PNG, WebP or GIF image to a document whose "
            "frontmatter lists image_slots; it replaces the image in that slot. "
            "Meant for small images: if you can run shell commands, get an "
            "upload URL with image_upload_url and upload the file with curl "
            "instead. Returns the image URL. Generate images for a world's "
            "content as /worlds/<slug>/image-prompt.md describes."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": PATH_PROPERTY,
                "data": {
                    "type": "string",
                    "description": (
                        "The image as base64, or as a data URL "
                        "(data:image/png;base64,...)."
                    ),
                },
                **IMAGE_PROPERTIES,
            },
            "required": ["path", "data"],
        },
        "annotations": {"destructiveHint": False},
    },
    {
        "name": "image_upload_url",
        "description": (
            "Get a URL to upload a JPEG, PNG, WebP or GIF image file, also a "
            "large one, to a document whose frontmatter lists image_slots, if "
            "you can run shell commands: "
            'curl -T portrait.png "<url>" or curl -F file=@portrait.png '
            '"<url>" uploads it without an Authorization header and replaces '
            "the image in that slot. The URL works for one upload and expires "
            f"after {UPLOAD_URL_MAX_AGE // 60} minutes. Generate images for a "
            "world's content as /worlds/<slug>/image-prompt.md describes."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {"path": PATH_PROPERTY, **IMAGE_PROPERTIES},
            "required": ["path"],
        },
        "annotations": {"destructiveHint": False},
    },
    {
        "name": "table_upload_url",
        "description": (
            "Get a URL to put a map, image, audio or video file on a virtual "
            "table, if you can run shell commands: path is the table's object "
            "list (/tables/<id>/objects/index.md), fields are the fields its "
            "intro lists for the kind (kind, name, position, hidden, ...; "
            'columns and grid for a map). curl -T map.jpg "<url>" or curl -F '
            'file=@map.jpg "<url>" uploads the file without an Authorization '
            "header and creates the object; the answer is JSON with its path. "
            "An image is also kept as a handout of the table's plot and a map "
            'as a location, unless keep_as is "none" or it has no name (the '
            "name field or the uploaded file's name); the answer's kept_as "
            "says what was kept. "
            "The URL works for one upload and expires after "
            f"{UPLOAD_URL_MAX_AGE // 60} minutes. Generate maps and images as "
            "the image prompt of the campaign's world "
            "(/worlds/<slug>/image-prompt.md) describes."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": PATH_PROPERTY,
                "fields": {
                    "type": "object",
                    "description": 'Field values, e.g. {"kind": "map", "columns": 30}.',
                },
            },
            "required": ["path", "fields"],
        },
        "annotations": {"destructiveHint": False},
    },
]


class ToolError(Exception):
    """A tool failure the LLM can fix; its status is used by the mirror."""

    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


class RpcError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def normalize(path):
    """A leading ``/``; ``.../`` means ``.../index.md``; no suffix means ``.md``."""
    path = "/" + str(path).strip().lstrip("/")
    if path.endswith("/"):
        return path + "index.md"
    if "." not in path.rsplit("/", 1)[-1]:
        return path + ".md"
    return path


WORLD_PATH = re.compile(r"^/worlds/([^/.]+)(?=[/.]|$)")


def current_world_path(path):
    """``/worlds/<old slug>…`` of a renamed world as ``/worlds/<new slug>…``
    (SL1); every other path as it is."""
    match = WORLD_PATH.match(path)
    new = match and renamed_world_slug(match[1])
    return f"/worlds/{new}{path[match.end() :]}" if new else path


def open_doc(ctx, path):
    """The ``Doc`` at ``path``; ``/plots/12`` falls back to ``/plots/12/index.md``.
    The old path of a renamed world opens the document at its new path."""
    path = str(path).strip()
    candidates = [current_world_path(normalize(path))]
    if not path.endswith("/") and "." not in path.rsplit("/", 1)[-1]:
        candidates.append(current_world_path(normalize(path + "/")))
    for candidate in candidates:
        try:
            match = resolve(candidate, urlconf=PATHS_URLCONF)
        except Resolver404:
            continue
        doc = match.func(ctx, **match.kwargs)
        doc.path = candidate
        return doc
    raise ToolError(f"No document at {candidates[0]}. Start at /index.md.", 404)


def error_message(error):
    if isinstance(error, ValidationError):
        if hasattr(error, "error_dict"):
            return "; ".join(
                " ".join(messages)
                if field == NON_FIELD_ERRORS
                else f"{field}: {' '.join(messages)}"
                for field, messages in error.message_dict.items()
            )
        return " ".join(error.messages)
    return str(error)


def _string(args, name):
    value = args.get(name)
    if not isinstance(value, str) or not value.strip():
        raise ToolError(f"'{name}' must be a non-empty string.")
    return value


def tool_read(ctx, args):
    return open_doc(ctx, _string(args, "path")).read()


def _round_robin(iterators):
    """One item of each iterator in turn, until all are exhausted."""
    iterators = list(iterators)
    while iterators:
        for iterator in list(iterators):
            item = next(iterator, None)
            if item is None:
                iterators.remove(iterator)
            else:
                yield item


def tool_search(ctx, args):
    """The site search (ranked, own content first, public content too) and this
    server's own searchers, which find what the site search leaves out: plot
    internals as far as ``PlotView`` shows them, the homebrew of the user's
    campaigns, own unpublished pages."""
    query = _string(args, "query").strip()
    scope = current_world_path(normalize(args.get("path") or "/"))
    scope = scope.removesuffix(".md")
    scope = scope.removesuffix("/index")

    def in_scope(entry):
        return entry.path == scope + ".md" or entry.path.startswith(scope + "/")

    site = [
        entry
        for entry in site_search.tool_entries(ctx, query, scope or "/", SEARCH_LIMIT)
        if not entry.path.startswith("/") or in_scope(entry)
    ]
    # One result per searcher in turn, so a kind with many hits leaves room
    # for the best hits of the others.
    own = _round_robin(
        (entry for entry in search(ctx, query) if in_scope(entry))
        for search in docs.SEARCHERS
    )
    entries, seen = [], set()

    def add(entries_to_add):
        for entry in entries_to_add:
            if len(entries) >= SEARCH_LIMIT:
                return
            if entry.path not in seen:
                seen.add(entry.path)
                entries.append(entry)

    # The best site hits first, then this server's, then the other site hits.
    add(site[:SITE_FIRST])
    add(own)
    add(site[SITE_FIRST:])
    if not entries:
        return f"# Search: {query}\n\nNo matches.\n"
    return index(f"Search: {query}", {"Results": entries})


def tool_write(ctx, args):
    fields = args.get("fields")
    if not isinstance(fields, dict):
        raise ToolError("'fields' must be an object of field values.")
    doc = open_doc(ctx, _string(args, "path"))
    # A table file stored by a failing write goes with its row.
    with remove_files_on_error(), transaction.atomic():
        path = doc.write(fields)
    return f"Saved {path}"


def tool_delete(ctx, args):
    doc = open_doc(ctx, _string(args, "path"))
    with remove_files_on_error(), transaction.atomic():
        doc.delete()
    return f"Deleted {doc.path}"


def decode_image(data):
    """The bytes of base64 ``data`` or of a ``data:...;base64,`` URL."""
    if data.startswith("data:"):
        header, comma, data = data.partition(",")
        if not comma or not header.lower().endswith(";base64"):
            raise ToolError(
                "A data URL must be base64-encoded, like data:image/png;base64,..."
            )
    data = "".join(data.split())
    if len(data) // 4 * 3 > settings.KNOWLEDGE_MAX_IMAGE_BYTES + 2:
        raise too_large()
    try:
        return base64.b64decode(data, validate=True)
    except (binascii.Error, ValueError) as error:
        raise ToolError("'data' is not valid base64.") from error


def upload(ctx, path, data, filename="", **options):
    """``(document path, image URL)`` of ``data`` uploaded to the doc at ``path``."""
    doc = open_doc(ctx, path)
    image = load_image(data, filename)
    with remove_files_on_error(), transaction.atomic():
        url = doc.upload_image(image, **options)
    return doc.path, url


def image_options(args):
    """``filename`` and ``IMAGE_OPTIONS`` from tool arguments; ``slot`` defaults to main.

    Lengths are capped here, before an upload URL signs them, so a long
    caption cannot make the URL too long for a proxy.
    """
    options = {}
    for name in ("filename", *IMAGE_OPTIONS):
        value = args.get(name)
        if value is not None and not isinstance(value, str):
            raise ToolError(f"'{name}' must be a string.")
        if value and len(value) > IMAGE_OPTION_LENGTHS[name]:
            raise ToolError(
                f"'{name}' is longer than {IMAGE_OPTION_LENGTHS[name]} characters."
            )
        options[name] = value or ""
    options["slot"] = options["slot"] or "main"
    return options


def tool_upload_image(ctx, args):
    options = image_options(args)
    data = decode_image(_string(args, "data"))
    path, url = upload(ctx, _string(args, "path"), data, **options)
    return f"Saved image: {url} (document {path})"


def image_slots(doc):
    """The frontmatter ``image_slots`` of ``doc``: empty unless the reader may upload."""
    return read_frontmatter(doc.read()).get("image_slots", [])


def tool_image_upload_url(ctx, args):
    options = image_options(args)
    doc = open_doc(ctx, _string(args, "path"))
    slots = image_slots(doc)
    if not slots:
        raise PermissionDenied("This document has no image you may upload.")
    if options["slot"] not in slots:
        raise ValidationError(
            f"Unknown image slot '{options['slot']}'; image_slots: {', '.join(slots)}."
        )
    signed = sign_upload(ctx.access_token, doc.path, options)
    url = absolute_url(reverse("knowledge:upload", args=[signed]))
    return (
        f"Upload URL for slot {options['slot']} of {doc.path}, for one upload "
        f"within {UPLOAD_URL_MAX_AGE // 60} minutes:\n\n{url}\n\n"
        f'Upload the file with curl -T portrait.png "{url}" or curl -F '
        f'file=@portrait.png "{url}", without an Authorization header. The '
        "answer is JSON with the image URL. A failed upload leaves the URL "
        "usable; after a successful one, get a new URL."
    )


def tool_table_upload_url(ctx, args):
    doc = open_doc(ctx, _string(args, "path"))
    fields = args.get("fields")
    table = table_docs.check_upload(doc, fields)
    signed = sign_upload(ctx.access_token, doc.path, fields, salt=TABLE_UPLOAD_URL_SALT)
    url = absolute_url(reverse("knowledge:table-upload", args=[signed]))
    return (
        f"Upload URL for a {fields['kind']} on the table {table.name}, for one "
        f"upload within {UPLOAD_URL_MAX_AGE // 60} minutes:\n\n{url}\n\n"
        f'Upload the file with curl -T map.jpg "{url}" or curl -F '
        f'file=@map.jpg "{url}", without an Authorization header, at most '
        f"{settings.TABLE_MAX_UPLOAD_MB} MB. The answer is JSON with the "
        "object's path; the object is placed when the file arrives. A failed "
        "upload leaves the URL usable; after a successful one, get a new URL."
    )


TOOL_FUNCTIONS = {
    "read": tool_read,
    "search": tool_search,
    "write": tool_write,
    "delete": tool_delete,
    "upload_image": tool_upload_image,
    "image_upload_url": tool_image_upload_url,
    "table_upload_url": tool_table_upload_url,
}


def run_tool(ctx, name, args):
    """The tool's text; raises ``ToolError`` with the HTTP status to map to."""
    return run(ctx, TOOL_FUNCTIONS[name], args)


def run(ctx, function, *args):
    """``function(ctx, *args)``, with a kind's errors turned into ``ToolError``.

    Errors are formatted inside the override too, so Django's lazy validation
    messages come out in the requested language.
    """
    with translation.override(ctx.lang):
        try:
            return function(ctx, *args)
        except (Http404, ObjectDoesNotExist) as error:
            raise ToolError(error_message(error) or "Not found.", 404) from error
        except PermissionDenied as error:
            message = error_message(error) or "Permission denied."
            raise ToolError(message, 403) from error
        except ValidationError as error:
            status = 413 if getattr(error, "code", None) == TOO_LARGE else 400
            raise ToolError(error_message(error), status) from error


def preferred_language(user, *requested):
    """The first supported of ``requested``, the profile's language, or ``en``."""
    for lang in requested:
        if lang in LANGUAGES:
            return lang
    profile = getattr(user, "profile", None)
    lang = (getattr(profile, "settings_language_preference", "") or "").lower()
    return lang if lang in LANGUAGES else "en"


def accepted_languages(request):
    header = request.headers.get("Accept-Language", "")
    return [lang.split("-")[0].lower() for lang, _ in parse_accept_lang_header(header)]


def user_ratelimited(request, user):
    """Count the request against ``user``'s ``RATE``, whichever token it used.

    Staff have no limit and are not counted.
    """
    if user.is_staff:
        return False
    return is_ratelimited(
        request,
        group="knowledge",
        key=lambda group, request: f"user:{user.pk}",
        rate=RATE,
        increment=True,
    )


def is_staff_token(token):
    """Whether ``token`` is an active staff user's.

    One query that leaves ``last_used_at`` alone, unlike
    ``AccessToken.authenticate``: a refused request does not use the token.
    """
    return AccessToken.objects.filter(
        digest=token_digest(token), user__is_active=True, user__is_staff=True
    ).exists()


class TokenAuthMixin:
    """Bearer token, ``may_use_ai`` and the rate limit, before any handler."""

    def dispatch(self, request, *args, **kwargs):
        scheme, _, token = request.headers.get("Authorization", "").partition(" ")
        if scheme.lower() != "bearer" or not token.strip():
            return self.unauthorized()
        token = token.strip()
        # Counted before the token is looked up, so invalid ones are limited
        # too. Only above the limit does it matter whether it is staff's.
        limited = is_ratelimited(
            request,
            group="knowledge",
            key="header:authorization",
            rate=RATE,
            increment=True,
        )
        if limited and not is_staff_token(token):
            return HttpResponse("Too many requests.", status=429)
        access_token = AccessToken.authenticate(token)
        if access_token is None:
            return self.unauthorized()
        user = access_token.user
        if not user_may_use_ai(user):
            return HttpResponse("LLM access is not enabled for you.", status=403)
        # The header limit above counts per token; this one keeps several
        # tokens from multiplying the user's quota.
        if user_ratelimited(request, user):
            return HttpResponse("Too many requests.", status=429)
        self.user = user
        self.access_token = access_token
        return super().dispatch(request, *args, **kwargs)

    def unauthorized(self):
        response = HttpResponse("A valid bearer token is required.", status=401)
        response["WWW-Authenticate"] = 'Bearer realm="phasesix"'
        return response


@method_decorator(csrf_exempt, name="dispatch")
class McpView(TokenAuthMixin, View):
    http_method_names = ["post"]

    def post(self, request):
        # Room for an upload_image call with the largest image as base64.
        limit = settings.KNOWLEDGE_MAX_IMAGE_BYTES * 4 // 3 + 1024 * 1024
        body = read_body(request, limit)
        if body is None:
            return HttpResponse(
                f"The request is larger than {limit // 1024 // 1024} MB.", status=413
            )
        try:
            message = json.loads(body)
        except ValueError:
            return rpc_error(None, PARSE_ERROR, "Parse error")
        if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
            return rpc_error(None, INVALID_REQUEST, "Invalid request")
        if "id" not in message or "method" not in message:
            # A notification, or the client's response to a server request.
            return HttpResponse(status=202)
        request_id = message["id"]
        method = message.get("method")
        handler = self.methods.get(method) if isinstance(method, str) else None
        if handler is None:
            return rpc_error(request_id, METHOD_NOT_FOUND, f"Unknown method {method}")
        params = message.get("params") or {}
        if not isinstance(params, dict):
            return rpc_error(request_id, INVALID_PARAMS, "params must be an object")
        try:
            result = handler(self, params)
        except RpcError as error:
            return rpc_error(request_id, error.code, str(error))
        except Exception:
            logger.exception("MCP %s failed", method)
            return rpc_error(request_id, INTERNAL_ERROR, "Internal error")
        return JsonResponse({"jsonrpc": "2.0", "id": request_id, "result": result})

    def initialize(self, params):
        version = params.get("protocolVersion")
        return {
            "protocolVersion": (
                version if version in PROTOCOL_VERSIONS else PROTOCOL_VERSIONS[-1]
            ),
            "capabilities": {
                "tools": {"listChanged": False},
                "prompts": {"listChanged": False},
            },
            "serverInfo": {"name": "phasesix", "title": "PhaseSix", "version": "1"},
            "instructions": INSTRUCTIONS,
        }

    def ping(self, params):
        return {}

    def tools_list(self, params):
        return {"tools": TOOLS}

    def tools_call(self, params):
        name = params.get("name")
        if name not in TOOL_FUNCTIONS:
            raise RpcError(INVALID_PARAMS, f"Unknown tool {name}")
        args = params.get("arguments") or {}
        try:
            if not isinstance(args, dict):
                raise ToolError("arguments must be an object.")
            lang = args.get("lang")
            if lang is not None and lang not in LANGUAGES:
                raise ToolError(f"lang must be one of {', '.join(LANGUAGES)}.")
            ctx = Context(
                self.user,
                preferred_language(self.user, lang),
                self.access_token,
                self.request.world,
            )
            text, is_error = run_tool(ctx, name, args), False
        except ToolError as error:
            text, is_error = str(error), True
        return {"content": [{"type": "text", "text": text}], "isError": is_error}

    def prompts_list(self, params):
        return {"prompts": [prompt.as_mcp() for prompt in PROMPTS.values()]}

    def prompts_get(self, params):
        prompt = PROMPTS.get(params.get("name"))
        if prompt is None:
            raise RpcError(INVALID_PARAMS, f"Unknown prompt {params.get('name')}")
        arguments = params.get("arguments") or {}
        if not isinstance(arguments, dict):
            raise RpcError(INVALID_PARAMS, "arguments must be an object")
        values = {}
        for argument in prompt.arguments:
            value = arguments.get(argument.name)
            if value in (None, ""):
                if argument.required:
                    raise RpcError(INVALID_PARAMS, f"Missing argument {argument.name}")
                continue
            try:
                values[argument.name] = argument.clean(value)
            except ValueError as error:
                raise RpcError(INVALID_PARAMS, f"{argument.name}: {error}") from error
        return {
            "description": prompt.description,
            "messages": [
                {
                    "role": "user",
                    "content": {"type": "text", "text": prompt.render(**values)},
                }
            ],
        }

    methods = {
        "initialize": initialize,
        "ping": ping,
        "tools/list": tools_list,
        "tools/call": tools_call,
        "prompts/list": prompts_list,
        "prompts/get": prompts_get,
    }


def rpc_error(request_id, code, message):
    return JsonResponse(
        {
            "jsonrpc": "2.0",
            "id": request_id,
            "error": {"code": code, "message": message},
        }
    )


def read_body(request, limit):
    """The raw request body, or ``None`` when it is longer than ``limit`` bytes.

    Reads the stream itself, so Django's smaller ``DATA_UPLOAD_MAX_MEMORY_SIZE``
    for ``request.body`` does not apply.
    """
    try:
        if int(request.headers.get("Content-Length") or 0) > limit:
            return None
    except ValueError:
        pass
    body = request.read(limit + 1)
    return None if len(body) > limit else body


@method_decorator(csrf_exempt, name="dispatch")
class MirrorView(TokenAuthMixin, View):
    """``GET /llm/<path>``: the ``read`` tool as plain HTTP, for fetch tools.

    ``PUT`` and ``POST`` upload an image to the document, as the raw body
    (``curl -T image.png``) with the options as query parameters, or as the
    multipart field ``file`` with the options as form fields.
    """

    http_method_names = ["get", "put", "post"]

    def context(self, request):
        lang = preferred_language(
            self.user, request.GET.get("lang"), *accepted_languages(request)
        )
        return Context(self.user, lang, self.access_token, self.request.world)

    def get(self, request, path=""):
        moved = current_world_path("/" + path).removeprefix("/")
        if moved != path:
            url = reverse("knowledge:mirror", kwargs={"path": moved})
            query = request.META.get("QUERY_STRING")
            return HttpResponsePermanentRedirect(f"{url}?{query}" if query else url)
        try:
            text = run_tool(self.context(request), "read", {"path": path or "/"})
        except ToolError as error:
            return plain_text(error)
        text = mirror_paths(text, reverse("knowledge:mirror-root"))
        return HttpResponse(text, content_type="text/markdown; charset=utf-8")

    def put(self, request, path=""):
        try:
            path, url = run(self.context(request), mirror_upload, request, path)
        except ToolError as error:
            return plain_text(error)
        return JsonResponse({"path": mirror_path(path), "image": url})

    post = put


class SearchView(TokenAuthMixin, View):
    """``GET /llm/search?q=…``: the site search as JSON for the token's user.

    Parameters: ``q``, ``type`` (comma-separated kinds), ``world`` (slug),
    ``lang``, ``limit`` (at most 50) and ``cursor`` (the previous ``next``).
    ``GET /llm/search.md?q=…&path=…`` returns the ``search`` tool's Markdown.
    """

    http_method_names = ["get"]
    markdown = False

    def get(self, request):
        lang = preferred_language(
            self.user, request.GET.get("lang"), *accepted_languages(request)
        )
        if self.markdown:
            ctx = Context(self.user, lang, self.access_token, request.world)
            arguments = {
                "query": request.GET.get("q", ""),
                "path": request.GET.get("path") or "/",
            }
            try:
                text = run_tool(ctx, "search", arguments)
            except ToolError as error:
                return plain_text(error)
            text = mirror_paths(text, reverse("knowledge:mirror-root"))
            return HttpResponse(text, content_type="text/markdown; charset=utf-8")
        with translation.override(lang):
            payload, status = site_search.search_json(
                self.user, lang, request.GET, site_world=request.world
            )
        return JsonResponse(
            payload, status=status, json_dumps_params={"ensure_ascii": False}
        )


def plain_text(error):
    return HttpResponse(str(error), status=error.status, content_type="text/plain")


@method_decorator(csrf_exempt, name="dispatch")
class UploadUrlView(View):
    """``PUT`` or ``POST /llm/upload/<signed>``: an ``image_upload_url`` upload.

    Takes the image like the mirror, with the document and options from the
    signed URL instead of the path and query. Needs no bearer token, but the
    token the URL was made with must still be the user's. A subclass serves
    another tool's URLs: it sets ``salt`` and ``tool`` and implements
    ``upload``.
    """

    http_method_names = ["put", "post"]
    salt = UPLOAD_URL_SALT
    tool = "image_upload_url"
    status = 200

    def put(self, request, signed):
        try:
            payload = unsign_upload(signed, salt=self.salt)
        except signing.SignatureExpired:
            return upload_url_error(
                f"This upload URL has expired; get a new one with {self.tool}.",
                410,
            )
        except signing.BadSignature:
            return upload_url_error(
                f"This is not a valid upload URL; get one with {self.tool}.",
                400,
            )
        access_token = (
            AccessToken.objects.select_related("user", "user__profile")
            .filter(pk=payload["token"], user=payload["user"], user__is_active=True)
            .first()
        )
        if access_token is None:
            return upload_url_error(
                "The access token this upload URL was made with has been revoked.",
                403,
            )
        user = access_token.user
        if not user_may_use_ai(user):
            return upload_url_error("LLM access is not enabled for you.", 403)
        if user_ratelimited(request, user):
            return upload_url_error("Too many requests.", 429)
        used = "knowledge:upload-url:" + hashlib.sha256(signed.encode()).hexdigest()
        if not cache.add(used, True, UPLOAD_URL_MAX_AGE + 60):
            return upload_url_error(
                "This upload URL has already been used; get a new one with "
                f"{self.tool}.",
                410,
            )
        lang = preferred_language(
            user, request.GET.get("lang"), *accepted_languages(request)
        )
        try:
            answer = run(
                Context(user, lang, access_token), self.upload, request, payload
            )
        except ToolError as error:
            # Only a successful upload uses the URL up.
            cache.delete(used)
            return plain_text(error)
        return JsonResponse(answer, status=self.status)

    post = put

    def upload(self, ctx, request, payload):
        """The JSON answer to the upload in ``request`` with the signed ``payload``."""
        path, url = signed_upload(ctx, request, payload["path"], payload["options"])
        # The document path the tools take, not the mirror's.
        return {"path": path, "image": url}


class TableUploadUrlView(UploadUrlView):
    """``PUT`` or ``POST /llm/table-upload/<signed>``: a ``table_upload_url`` upload.

    The file comes as the raw body or the multipart field ``file``, up to
    ``TABLE_MAX_UPLOAD_MB``; ``table_phasesix.docs.upload`` makes the object
    from the signed fields. Answers 201 with the object's path and, for an
    image or map, what it was kept as in the plot.
    """

    salt = TABLE_UPLOAD_URL_SALT
    tool = "table_upload_url"
    status = 201

    def upload(self, ctx, request, payload):
        file, filename, _ = receive_file(
            request, api.max_upload_bytes(), table_too_large
        )
        doc = open_doc(ctx, payload["path"])
        with remove_files_on_error(), transaction.atomic():
            obj, kept = table_docs.upload(doc, payload["options"], file, filename)
        return {
            "path": api.docs.object_path(obj),
            "id": str(obj.pk),
            "kind": obj.kind,
            "file": absolute_url(obj.file.url),
            **kept,
        }


def mirror_path(path):
    """The mirror's URL path of the document at ``path``."""
    return reverse("knowledge:mirror-root") + path.lstrip("/")


def table_too_large(size=None):
    """The ``ValidationError`` (413) for a table file above ``TABLE_MAX_UPLOAD_MB``."""
    return ValidationError(
        f"The file is larger than {settings.TABLE_MAX_UPLOAD_MB} MB.", code=TOO_LARGE
    )


def upload_url_error(message, status):
    return HttpResponse(message, status=status, content_type="text/plain")


def read_upload(request):
    """``(data, filename, form)`` of the image in a PUT or POST request.

    ``form`` holds the other fields of a multipart body, else the query.
    """
    file, filename, form = receive_file(
        request, settings.KNOWLEDGE_MAX_IMAGE_BYTES, too_large
    )
    return file.read(), filename, form


def receive_file(request, limit, too_large):
    """``(file, filename, form)`` of the file in a PUT or POST request.

    The file is the multipart field ``file`` (``form`` holds the other
    fields) or the raw body (``form`` is the query, which may name the
    ``filename``). More than ``limit`` bytes raise ``too_large(size)``, a
    body that announces a larger size before it is read.
    """
    multipart = request.content_type == "multipart/form-data"
    try:
        length = int(request.headers.get("Content-Length") or 0)
    except ValueError:
        length = 0
    if length > limit + (MULTIPART_OVERHEAD_BYTES if multipart else 0):
        raise too_large(length if not multipart else None)
    if multipart:
        try:
            if request.method == "POST":
                form, files = request.POST, request.FILES
            else:
                form, files = request.parse_file_upload(request.META, request)
        except MultiPartParserError as error:
            raise ToolError("The multipart body could not be read.") from error
        file = files.get("file")
        if file is None:
            raise ToolError("Send the file in the multipart field 'file'.")
        if file.size > limit:
            raise too_large(file.size)
        return file, file.name, form
    file = read_stream(request, limit)
    if file is None:
        raise too_large()
    if not file.size:
        raise ToolError(
            "Send the file as the request body (curl -T image.png ...) "
            "or in the multipart field 'file' (curl -F file=@image.png ...)."
        )
    return file, request.GET.get("filename", ""), request.GET


def read_stream(request, limit):
    """The raw request body as a file, or ``None`` when longer than ``limit`` bytes.

    A large body is spooled to disk, like Django's uploads.
    """
    spool = tempfile.SpooledTemporaryFile(max_size=settings.FILE_UPLOAD_MAX_MEMORY_SIZE)
    size = 0
    while chunk := request.read(64 * 1024):
        size += len(chunk)
        if size > limit:
            spool.close()
            return None
        spool.write(chunk)
    spool.seek(0)
    file = File(spool)
    file.size = size
    return file


def mirror_upload(ctx, request, path):
    """``upload`` of the image in a mirror PUT or POST request."""
    data, filename, form = read_upload(request)
    options = {name: form.get(name) or "" for name in IMAGE_OPTIONS}
    options["slot"] = options["slot"] or "main"
    return upload(ctx, path or "/", data, filename, **options)


def signed_upload(ctx, request, path, options):
    """``upload`` of the image in an upload URL request with signed ``options``."""
    data, filename, _ = read_upload(request)
    options = dict(options)
    filename = options.pop("filename") or filename
    return upload(ctx, path, data, filename, **options)


def mirror_paths(text, prefix):
    """Root-absolute document paths, rewritten to resolve below the mirror.

    Rewrites Markdown links to ``.md`` documents and ``.md`` paths in the
    frontmatter, so a fetch tool following ``/plots/index.md`` from
    ``/llm/index.md`` stays in the mirror instead of landing on the website.
    Other site links, such as ``[rules](/rules/weapons/)``, stay as written.
    """
    head, body = "", text
    if text.startswith("---\n"):
        end = text.find("\n---\n", 3) + len("\n---\n")
        head, body = text[:end], text[end:]
    head = re.sub(r'"/(?=[^"\s]*\.md")', f'"{prefix}', head)
    return head + re.sub(r"\]\(/(?=[^)\s]*\.md\))", f"]({prefix}", body)
