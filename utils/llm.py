"""
Single entry point for Gemini calls.

Every agent goes through generate_text so retries with backoff are applied
in one place. Errors are raised, never swallowed: callers decide whether a
failure is fatal or can degrade gracefully.
"""

from google import genai

from config import Config
from utils.retry_utils import async_retry_with_backoff


@async_retry_with_backoff(
    max_retries=Config.MAX_RETRIES,
    initial_delay=Config.INITIAL_RETRY_DELAY,
    max_delay=Config.MAX_RETRY_DELAY,
)
async def generate_text(client: genai.Client, prompt: str, google_search: bool = False) -> str:
    """Generate text with Gemini, optionally grounded with Google Search."""
    config = {'tools': [{'google_search': {}}]} if google_search else None
    response = await client.aio.models.generate_content(
        model=Config.MODEL_NAME,
        contents=prompt,
        config=config,
    )
    if not response.text:
        raise RuntimeError("Gemini returned an empty response")
    return response.text
