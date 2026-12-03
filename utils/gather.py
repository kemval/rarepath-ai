"""Run independent tasks concurrently when some of them may fail."""

import asyncio
import logging
from typing import Awaitable, Iterable, List, TypeVar

logger = logging.getLogger(f"rarepath.{__name__}")

T = TypeVar("T")


async def gather_partial(tasks: Iterable[Awaitable[T]], what: str) -> List[T]:
    """
    Await tasks concurrently and return the successful results, in order.

    Failures are logged and skipped, so one bad search does not hide the
    others; if every task fails, the last error is raised so the caller can
    report the step as failed.
    """
    results = await asyncio.gather(*tasks, return_exceptions=True)
    errors = [r for r in results if isinstance(r, BaseException)]
    for error in errors:
        logger.warning("%s failed: %s", what, error)
    if errors and len(errors) == len(results):
        raise errors[-1]
    return [r for r in results if not isinstance(r, BaseException)]
