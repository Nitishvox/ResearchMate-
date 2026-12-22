"""HTTP GET with a shared rate limiter and retries."""

from __future__ import annotations

import asyncio
from collections.abc import Mapping

import httpx

from app.core.limiter import RateLimiter

RETRYABLE_STATUS = frozenset({429, 500, 502, 503, 504})
MAX_RETRIES = 3
BASE_DELAY_SECONDS = 4.0
MAX_DELAY_SECONDS = 30.0

# Tests replace this with a fake function so they do not wait.
sleep = asyncio.sleep


async def get_with_retries(
    client: httpx.AsyncClient,
    url: str,
    *,
    params: Mapping[str, str | int],
    limiter: RateLimiter,
    headers: Mapping[str, str] | None = None,
    max_retries: int = MAX_RETRIES,
) -> httpx.Response:
    """GET a URL through a shared limiter. Retry 429, 5xx and network errors.

    Every attempt, including retries, waits on the limiter. The wait between
    attempts doubles each time. Returns the last response, or raises the last
    network error if no response arrived.
    """
    last_error: httpx.TransportError | None = None
    for attempt in range(max_retries + 1):
        await limiter.acquire()
        try:
            response = await client.get(url, params=params, headers=headers)
        except httpx.TransportError as exc:
            last_error = exc
        else:
            last_error = None
            if response.status_code not in RETRYABLE_STATUS or attempt == max_retries:
                return response
        if attempt < max_retries:
            await sleep(min(BASE_DELAY_SECONDS * (2**attempt), MAX_DELAY_SECONDS))
    assert last_error is not None
    raise last_error
