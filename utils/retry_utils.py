"""
Retry utilities with exponential backoff for API calls
Handles rate limiting and transient errors
"""

import asyncio
import functools
import logging
from typing import Any, Callable

import aiohttp
from google.genai import errors as genai_errors

logger = logging.getLogger(f"rarepath.{__name__}")


class RetryConfig:
    """Configuration for retry behavior"""
    MAX_RETRIES = 5
    INITIAL_DELAY = 2.0  # seconds
    MAX_DELAY = 60.0  # seconds
    BACKOFF_MULTIPLIER = 2.0
    RETRY_STATUS_CODES = {429, 500, 502, 503, 504}  # rate limit and transient server errors


def is_retriable(error: Exception) -> bool:
    """
    Rate limits, transient server errors and dropped connections are worth
    retrying. Uses the HTTP status when the error carries one (google-genai
    APIError.code, aiohttp ClientResponseError.status); the message is only a
    fallback, since it may contain unrelated numbers such as IDs in a URL.
    """
    if isinstance(error, (aiohttp.ClientConnectionError, asyncio.TimeoutError)):
        return True
    if isinstance(error, aiohttp.ClientResponseError):
        return error.status in RetryConfig.RETRY_STATUS_CODES
    if isinstance(error, genai_errors.APIError):
        return error.code in RetryConfig.RETRY_STATUS_CODES
    message = str(error)
    return any(marker in message for marker in ("429", "RESOURCE_EXHAUSTED", "500", "503"))


def async_retry_with_backoff(
    max_retries: int = RetryConfig.MAX_RETRIES,
    initial_delay: float = RetryConfig.INITIAL_DELAY,
    max_delay: float = RetryConfig.MAX_DELAY,
    backoff_multiplier: float = RetryConfig.BACKOFF_MULTIPLIER
):
    """
    Decorator for async functions that implements exponential backoff retry logic
    
    Args:
        max_retries: Maximum number of retry attempts
        initial_delay: Initial delay in seconds before first retry
        max_delay: Maximum delay between retries
        backoff_multiplier: Multiplier for exponential backoff
    
    Usage:
        @async_retry_with_backoff(max_retries=3)
        async def my_api_call():
            return await client.generate_content(...)
    """
    def decorator(func: Callable) -> Callable:
        @functools.wraps(func)
        async def wrapper(*args, **kwargs) -> Any:
            delay = initial_delay
            last_exception = None
            
            for attempt in range(max_retries + 1):
                try:
                    return await func(*args, **kwargs)
                    
                except Exception as e:
                    last_exception = e
                    error_msg = str(e)

                    if not is_retriable(e):
                        # Not a retriable error, raise immediately
                        logger.error(f"Non-retriable error in {func.__name__}: {error_msg}")
                        raise
                    
                    if attempt < max_retries:
                        # Calculate delay with jitter
                        jitter = delay * 0.1  # 10% jitter
                        actual_delay = min(delay + jitter, max_delay)
                        
                        logger.warning(
                            f"Attempt {attempt + 1}/{max_retries} failed for {func.__name__}. "
                            f"Retrying in {actual_delay:.2f}s. Error: {error_msg[:100]}"
                        )
                        
                        await asyncio.sleep(actual_delay)
                        delay *= backoff_multiplier
                    else:
                        logger.error(
                            f"All {max_retries} retry attempts failed for {func.__name__}. "
                            f"Final error: {error_msg[:100]}"
                        )
            
            # All retries exhausted
            raise last_exception
        
        return wrapper
    return decorator
