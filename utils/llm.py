"""
Single entry point for Gemini calls.

Every agent goes through generate_text or generate_structured so retries with
backoff are applied in one place. Errors are raised, never swallowed: callers
decide whether a failure is fatal or can degrade gracefully.
"""

from typing import Optional, Type, TypeVar

from google import genai
from pydantic import BaseModel

from config import Config
from utils.retry_utils import async_retry_with_backoff

T = TypeVar("T", bound=BaseModel)


@async_retry_with_backoff(
    max_retries=Config.MAX_RETRIES,
    initial_delay=Config.INITIAL_RETRY_DELAY,
    max_delay=Config.MAX_RETRY_DELAY,
)
async def _generate(client: genai.Client, prompt: str, config: Optional[dict] = None) -> str:
    response = await client.aio.models.generate_content(
        model=Config.MODEL_NAME,
        contents=prompt,
        config={'system_instruction': Config.SYSTEM_PROMPT, **(config or {})},
    )
    if not response.text:
        raise RuntimeError("Gemini returned an empty response")
    return response.text


async def generate_text(client: genai.Client, prompt: str, google_search: bool = False) -> str:
    """Generate free text, optionally grounded with Google Search."""
    config = {'tools': [{'google_search': {}}]} if google_search else None
    return await _generate(client, prompt, config)


async def generate_structured(client: genai.Client, prompt: str, schema: Type[T]) -> T:
    """
    Generate JSON constrained to `schema` and validate it.

    Raises pydantic.ValidationError if the response does not match: the SDK's
    response.parsed would silently be None instead.
    """
    text = await _generate(client, prompt, {
        'response_mime_type': 'application/json',
        'response_schema': schema,
    })
    return schema.model_validate_json(text)
