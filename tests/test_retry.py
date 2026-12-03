import asyncio

import aiohttp
import pytest
from aiohttp import RequestInfo
from google.genai import errors
from multidict import CIMultiDict, CIMultiDictProxy
from yarl import URL

from utils.retry_utils import is_retriable


def http_error(status: int, url: str = "https://example.org/") -> aiohttp.ClientResponseError:
    info = RequestInfo(URL(url), "GET", CIMultiDictProxy(CIMultiDict()), URL(url))
    return aiohttp.ClientResponseError(info, (), status=status, message="error")


@pytest.mark.parametrize("error, retriable", [
    (errors.APIError(429, {'error': {'code': 429, 'message': 'quota', 'status': 'RESOURCE_EXHAUSTED'}}), True),
    (errors.APIError(503, {'error': {'code': 503, 'message': 'overloaded', 'status': 'UNAVAILABLE'}}), True),
    (errors.APIError(400, {'error': {'code': 400, 'message': 'bad', 'status': 'INVALID_ARGUMENT'}}), False),
    (http_error(429), True),
    (http_error(502), True),
    # a client error whose URL happens to contain "500" must not be retried
    (http_error(400, "https://eutils.ncbi.nlm.nih.gov/efetch.fcgi?id=31500123"), False),
    (aiohttp.ClientConnectionError("connection reset"), True),
    (asyncio.TimeoutError(), True),
    (Exception("429 RESOURCE_EXHAUSTED"), True),
    (ValueError("invalid API key"), False),
])
def test_is_retriable(error, retriable):
    assert is_retriable(error) is retriable
