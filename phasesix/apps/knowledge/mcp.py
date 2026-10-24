"""The MCP endpoint (stateless JSON-RPC over Streamable HTTP) and the mirror.

Both authenticate with an ``Authorization: Bearer`` header only, never the
session, so CSRF does not apply. Every POST gets one ``application/json``
answer; notifications get 202 and GET on the MCP endpoint 405.
"""

import json
import logging
import re

from django.core.exceptions import (
    NON_FIELD_ERRORS,
    ObjectDoesNotExist,
    PermissionDenied,
    ValidationError,
)
from django.db import transaction
from django.http import Http404, HttpResponse, JsonResponse
from django.urls import Resolver404, resolve, reverse
from django.utils import translation
from django.utils.decorators import method_decorator
from django.utils.translation.trans_real import parse_accept_lang_header
from django.views import View
from django.views.decorators.csrf import csrf_exempt
from django_ratelimit.core import is_ratelimited

from apps.knowledge import docs
from apps.knowledge.docs import LANGUAGES, PATHS_URLCONF, Context, index
from apps.knowledge.models import AccessToken
from apps.knowledge.prompts import INSTRUCTIONS, PROMPTS
from apps.portal.models import user_may_use_ai

logger = logging.getLogger(__name__)

# 2025-03-26 is left out: it still had batches, which this server rejects.
PROTOCOL_VERSIONS = ("2025-06-18", "2025-11-25")
RATE = "120/m"
SEARCH_LIMIT = 30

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
        "description": "Find documents whose title or text contains the query.",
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


def open_doc(ctx, path):
    """The ``Doc`` at ``path``; ``/plots/12`` falls back to ``/plots/12/index.md``."""
    path = str(path).strip()
    candidates = [normalize(path)]
    if not path.endswith("/") and "." not in path.rsplit("/", 1)[-1]:
        candidates.append(normalize(path + "/"))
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


def tool_search(ctx, args):
    query = _string(args, "query").strip()
    scope = normalize(args.get("path") or "/").removesuffix(".md")
    scope = scope.removesuffix("/index")
    results = [
        (
            entry
            for entry in search(ctx, query)
            if entry.path == scope + ".md" or entry.path.startswith(scope + "/")
        )
        for search in docs.SEARCHERS
    ]
    # One result per searcher in turn, so a kind with many hits leaves room
    # for the best hits of the others.
    entries, seen = [], set()
    while results and len(entries) < SEARCH_LIMIT:
        for found in list(results):
            entry = next(found, None)
            if entry is None:
                results.remove(found)
            elif entry.path not in seen and len(entries) < SEARCH_LIMIT:
                seen.add(entry.path)
                entries.append(entry)
    if not entries:
        return f"# Search: {query}\n\nNo matches.\n"
    return index(f"Search: {query}", {"Results": entries})


def tool_write(ctx, args):
    fields = args.get("fields")
    if not isinstance(fields, dict):
        raise ToolError("'fields' must be an object of field values.")
    doc = open_doc(ctx, _string(args, "path"))
    with transaction.atomic():
        path = doc.write(fields)
    return f"Saved {path}"


def tool_delete(ctx, args):
    doc = open_doc(ctx, _string(args, "path"))
    with transaction.atomic():
        doc.delete()
    return f"Deleted {doc.path}"


TOOL_FUNCTIONS = {
    "read": tool_read,
    "search": tool_search,
    "write": tool_write,
    "delete": tool_delete,
}


def run_tool(ctx, name, args):
    """The tool's text; raises ``ToolError`` with the HTTP status to map to.

    Errors are formatted inside the override too, so Django's lazy validation
    messages come out in the requested language.
    """
    with translation.override(ctx.lang):
        try:
            return TOOL_FUNCTIONS[name](ctx, args)
        except (Http404, ObjectDoesNotExist) as error:
            raise ToolError(error_message(error) or "Not found.", 404) from error
        except PermissionDenied as error:
            message = error_message(error) or "Permission denied."
            raise ToolError(message, 403) from error
        except ValidationError as error:
            raise ToolError(error_message(error), 400) from error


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


class TokenAuthMixin:
    """Bearer token, ``may_use_ai`` and the rate limit, before any handler."""

    def dispatch(self, request, *args, **kwargs):
        scheme, _, token = request.headers.get("Authorization", "").partition(" ")
        if scheme.lower() != "bearer" or not token.strip():
            return self.unauthorized()
        if is_ratelimited(
            request,
            group="knowledge",
            key="header:authorization",
            rate=RATE,
            increment=True,
        ):
            return HttpResponse("Too many requests.", status=429)
        user = AccessToken.authenticate(token.strip())
        if user is None:
            return self.unauthorized()
        if not user_may_use_ai(user):
            return HttpResponse("LLM access is not enabled for you.", status=403)
        self.user = user
        return super().dispatch(request, *args, **kwargs)

    def unauthorized(self):
        response = HttpResponse("A valid bearer token is required.", status=401)
        response["WWW-Authenticate"] = 'Bearer realm="phasesix"'
        return response


@method_decorator(csrf_exempt, name="dispatch")
class McpView(TokenAuthMixin, View):
    http_method_names = ["post"]

    def post(self, request):
        try:
            message = json.loads(request.body)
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
            ctx = Context(self.user, preferred_language(self.user, lang))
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


class MirrorView(TokenAuthMixin, View):
    """``GET /llm/<path>``: the ``read`` tool as plain HTTP, for fetch tools."""

    http_method_names = ["get"]

    def get(self, request, path=""):
        lang = preferred_language(
            self.user, request.GET.get("lang"), *accepted_languages(request)
        )
        try:
            text = run_tool(Context(self.user, lang), "read", {"path": path or "/"})
        except ToolError as error:
            return HttpResponse(
                str(error), status=error.status, content_type="text/plain"
            )
        text = mirror_paths(text, reverse("knowledge:mirror-root"))
        return HttpResponse(text, content_type="text/markdown; charset=utf-8")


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
