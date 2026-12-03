"""
Single entry point for Gemini calls.

Every agent goes through generate_text or generate_structured so retries with
backoff are applied in one place. Errors are raised, never swallowed: callers
decide whether a failure is fatal or can degrade gracefully.
"""

import asyncio
import weakref
from typing import List, Optional, Tuple, Type, TypeVar

from google import genai
from google.genai import types
from pydantic import BaseModel

from config import Config
from models import Source
from utils.retry_utils import async_retry_with_backoff

T = TypeVar("T", bound=BaseModel)

# One semaphore per event loop: an asyncio.Semaphore cannot be shared across
# loops, and the Streamlit app runs each diagnostic journey in its own loop.
_concurrency_limits: "weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Semaphore]" = (
    weakref.WeakKeyDictionary()
)


def _concurrency_limit() -> asyncio.Semaphore:
    loop = asyncio.get_running_loop()
    if loop not in _concurrency_limits:
        _concurrency_limits[loop] = asyncio.Semaphore(Config.MAX_CONCURRENT_GEMINI_CALLS)
    return _concurrency_limits[loop]


@async_retry_with_backoff(
    max_retries=Config.MAX_RETRIES,
    initial_delay=Config.INITIAL_RETRY_DELAY,
    max_delay=Config.MAX_RETRY_DELAY,
)
async def _generate(client: genai.Client, prompt: str, config: Optional[dict] = None) -> types.GenerateContentResponse:
    # Held per attempt, so a call waiting to retry does not block the others
    async with _concurrency_limit():
        response = await client.aio.models.generate_content(
            model=Config.MODEL_NAME,
            contents=prompt,
            config={'system_instruction': Config.SYSTEM_PROMPT, **(config or {})},
        )
    if not response.text:
        raise RuntimeError("Gemini returned an empty response")
    return response


async def generate_text(client: genai.Client, prompt: str) -> str:
    """Generate free text."""
    return (await _generate(client, prompt)).text


async def generate_grounded(client: genai.Client, prompt: str) -> Tuple[str, List[Source]]:
    """Generate text grounded with Google Search, with the web pages it relied on."""
    response = await _generate(client, prompt, {'tools': [{'google_search': {}}]})
    return response.text, _grounding_sources(response)


def _grounding_sources(response: types.GenerateContentResponse) -> List[Source]:
    sources = {}
    for candidate in response.candidates or []:
        metadata = candidate.grounding_metadata
        for chunk in (metadata.grounding_chunks or []) if metadata else []:
            web = chunk.web
            if web and web.uri and web.uri not in sources:
                sources[web.uri] = Source(title=web.title or web.domain or web.uri, url=web.uri)
    return list(sources.values())


async def generate_structured(client: genai.Client, prompt: str, schema: Type[T]) -> T:
    """
    Generate JSON constrained to `schema` and validate it.

    Raises pydantic.ValidationError if the response does not match: the SDK's
    response.parsed would silently be None instead.
    """
    response = await _generate(client, prompt, {
        'response_mime_type': 'application/json',
        'response_schema': schema,
    })
    return schema.model_validate_json(response.text)
