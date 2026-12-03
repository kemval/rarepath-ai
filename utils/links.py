"""Check that links suggested by the model point to real websites."""

import asyncio
from typing import Iterable, Set

import aiohttp

TIMEOUT = aiohttp.ClientTimeout(total=8)
# 404/410 mean the page does not exist; 5xx and connection errors mean we cannot show it now.
# Other statuses (e.g. 403 from bot protection) come from a real, live site.
DEAD_STATUSES = {404, 410}
HEADERS = {'User-Agent': "Mozilla/5.0 (compatible; RarePath-AI link check)"}


async def reachable(urls: Iterable[str]) -> Set[str]:
    """The URLs that answer with a live page; invented domains fail DNS and are dropped"""
    urls = list(dict.fromkeys(u for u in urls if u.startswith(("https://", "http://"))))
    async with aiohttp.ClientSession(timeout=TIMEOUT, headers=HEADERS) as session:
        alive = await asyncio.gather(*(_is_alive(session, url) for url in urls))
    return {url for url, ok in zip(urls, alive) if ok}


async def _is_alive(session: aiohttp.ClientSession, url: str) -> bool:
    try:
        async with session.get(url, allow_redirects=True) as response:
            return response.status not in DEAD_STATUSES and response.status < 500
    except (aiohttp.ClientError, asyncio.TimeoutError, ValueError):
        return False
