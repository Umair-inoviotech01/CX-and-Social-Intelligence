import time
from typing import Any

import httpx

RETRYABLE_STATUS = {429, 500, 502, 503, 504}
MAX_ATTEMPTS = 5
BASE_DELAY_SECONDS = 0.5


class HttpRequestError(RuntimeError):
    def __init__(
        self,
        message: str,
        status_code: int | None = None,
        payload: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.payload = payload or {}


def request_json(
    client: httpx.Client,
    url: str,
    *,
    params: dict[str, Any],
    sleep: Any | None = None,
) -> dict[str, Any]:
    sleeper = sleep or time.sleep
    last_error: Exception | None = None
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            response = client.get(url, params=params)
        except httpx.TransportError as exc:
            last_error = exc
            if attempt == MAX_ATTEMPTS:
                raise HttpRequestError(f"request failed: {exc}") from exc
            sleeper(BASE_DELAY_SECONDS * (2 ** (attempt - 1)))
            continue

        if response.status_code in RETRYABLE_STATUS:
            last_error = HttpRequestError(
                f"retryable HTTP {response.status_code}",
                status_code=response.status_code,
            )
            if attempt == MAX_ATTEMPTS:
                raise last_error
            sleeper(BASE_DELAY_SECONDS * (2 ** (attempt - 1)))
            continue

        payload = _safe_json(response)
        if response.status_code >= 400:
            raise HttpRequestError(
                _error_message(payload, response.status_code),
                status_code=response.status_code,
                payload=payload,
            )
        return payload

    raise HttpRequestError(f"request failed: {last_error}")


def _safe_json(response: httpx.Response) -> dict[str, Any]:
    try:
        payload = response.json()
    except ValueError:
        return {}
    return payload if isinstance(payload, dict) else {}


def _error_message(payload: dict[str, Any], status_code: int) -> str:
    error = payload.get("error")
    if isinstance(error, dict) and error.get("message"):
        return str(error["message"])
    return f"HTTP {status_code}"
