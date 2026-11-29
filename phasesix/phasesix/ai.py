"""Shared helpers for the OpenAI API. Prompts live in the apps that use them."""

import json
import re

from django.conf import settings
from openai import OpenAI


def get_client(**options):
    """An OpenAI client; ``options`` (``timeout``, ``max_retries``, ...) go to it."""
    if not settings.OPENAI_API_KEY:
        raise ValueError("OpenAI API key is not configured.")
    return OpenAI(api_key=settings.OPENAI_API_KEY, **options)


def response_text(response):
    """Return the text of a Responses API result for both SDK result shapes."""
    output_text = getattr(response, "output_text", None)
    if not output_text and getattr(response, "output", None):
        output_text = response.output[0].content[0].text
    return output_text


def parse_json_object(text, tolerant=False):
    """Parse the outermost ``{...}`` object in a model answer.

    With ``tolerant``, a Markdown code fence is unwrapped first and trailing
    commas are removed when the plain parse fails.
    """
    if tolerant:
        fenced_match = re.search(r"```(?:json)?\s*(.*?)```", text, re.DOTALL)
        if fenced_match:
            text = fenced_match.group(1)

    start = text.find("{")
    end = text.rfind("}")
    if start == -1 or end == -1 or end <= start:
        raise ValueError("Invalid JSON response")
    payload = text[start : end + 1]

    try:
        return json.loads(payload)
    except json.JSONDecodeError:
        if not tolerant:
            raise
        return json.loads(re.sub(r",\s*([}\]])", r"\1", payload))
