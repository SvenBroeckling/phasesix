import base64
import json
import logging

from django.conf import settings

from phasesix.ai import get_client, parse_json_object, response_text

logger = logging.getLogger(__name__)


def translate_to_english(payload, timeout=None):
    """Translate a ``{field: German text}`` mapping; returns the same keys.

    ``timeout`` (seconds) replaces the client's default for this request.
    """
    prompt = (
        "Translate the following German text values into English. "
        "Return ONLY a JSON object mapping the same keys to English translations. "
        "Preserve meaning and formatting.\n\n"
        f"{json.dumps(payload, ensure_ascii=False)}"
    )
    model = settings.OPENAI_TRANSLATION_MODEL
    logger.info(
        "OpenAI translate request model=%s payload_keys=%s prompt_length=%s",
        model,
        list(payload.keys()),
        len(prompt),
    )
    client = get_client()
    if timeout is not None:
        client = client.with_options(timeout=timeout)
    response = client.responses.create(model=model, input=prompt)
    output_text = response_text(response)
    logger.info(
        "OpenAI translate response received model=%s output_length=%s",
        model,
        len(output_text or ""),
    )
    return parse_json_object(output_text or "")


def generate_square_image(prompt):
    """Return PNG bytes for a 1024x1024 illustration of ``prompt``."""
    model = settings.OPENAI_IMAGE_MODEL
    logger.info(
        "OpenAI image request model=%s size=1024x1024 prompt_length=%s",
        model,
        len(prompt),
    )
    response = get_client().images.generate(
        model=model, prompt=prompt, size="1024x1024"
    )
    image_b64 = response.data[0].b64_json
    logger.info(
        "OpenAI image response received model=%s b64_length=%s",
        model,
        len(image_b64 or ""),
    )
    return base64.b64decode(image_b64)
