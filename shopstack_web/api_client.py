"""HTTP client for the API tier.

- Forwards the X-Request-ID header, so one ID follows a request through both tiers.
- Uses a short timeout: a slow API must not tie up every web worker.
- Turns connection errors, timeouts and 5xx answers into ApiUnavailable, which the
  web tier shows as a friendly 503 page. 4xx answers become ApiError.
- Records which API version and host answered, for the page footer (handy for
  seeing blue/green or canary traffic splits in the browser).
- No retries here on purpose: retries belong in one place (a service mesh,
  gateway or this client), and adding them is a good later exercise.
"""

from __future__ import annotations

import time
from contextvars import ContextVar
from typing import Any

import httpx

from .observability import Metrics, request_id_var

api_meta_var: ContextVar[dict | None] = ContextVar("api_meta", default=None)


class ApiUnavailable(Exception):  # noqa: N818 - reads better at call sites
    """The API could not be reached, timed out or failed (5xx)."""


class ApiError(Exception):
    """The API rejected the request (4xx)."""

    def __init__(self, status: int, error: str, message: str):
        super().__init__(message)
        self.status = status
        self.error = error
        self.message = message


class ApiClient:
    def __init__(
        self,
        base_url: str,
        timeout: float,
        metrics: Metrics | None = None,
        http_client: httpx.Client | None = None,
    ):
        self.http = http_client or httpx.Client(
            base_url=base_url, timeout=timeout, headers={"User-Agent": "shopstack-web"}
        )
        self.timeout = timeout
        self.metrics = metrics

    def close(self) -> None:
        self.http.close()

    def _call(self, operation: str, method: str, path: str, **kwargs) -> Any:
        headers = {}
        request_id = request_id_var.get()
        if request_id != "-":
            headers["X-Request-ID"] = request_id
        start = time.perf_counter()
        outcome = "error"
        try:
            try:
                response = self.http.request(method, path, headers=headers, **kwargs)
            except httpx.TimeoutException as exc:
                outcome = "timeout"
                raise ApiUnavailable(f"API timed out after {self.timeout}s ({operation})") from exc
            except httpx.TransportError as exc:
                outcome = "unreachable"
                raise ApiUnavailable(f"API unreachable ({operation}): {type(exc).__name__}") from exc

            api_meta_var.set(
                {"version": response.headers.get("x-app-version"), "host": response.headers.get("x-served-by")}
            )
            if response.status_code >= 500:
                outcome = "server_error"
                raise ApiUnavailable(f"API returned {response.status_code} ({operation})")
            if response.status_code >= 400:
                outcome = "client_error"
                body = _json_or_empty(response)
                raise ApiError(
                    response.status_code,
                    str(body.get("error", "error")),
                    str(body.get("message", f"API returned {response.status_code}")),
                )
            outcome = "ok"
            return response.json()
        finally:
            if self.metrics:
                self.metrics.api_calls.labels(operation, outcome).inc()
                self.metrics.api_latency.labels(operation).observe(time.perf_counter() - start)

    def list_products(self, query: str | None = None) -> list[dict]:
        return self._call("list_products", "GET", "/api/v1/products", params={"q": query} if query else None)

    def get_product(self, product_id: int) -> dict:
        return self._call("get_product", "GET", f"/api/v1/products/{product_id}")

    def place_order(self, customer_email: str, product_id: int, quantity: int) -> dict:
        body = {"customer_email": customer_email, "items": [{"product_id": product_id, "quantity": quantity}]}
        return self._call("place_order", "POST", "/api/v1/orders", json=body)

    def get_order(self, order_id: int) -> dict:
        return self._call("get_order", "GET", f"/api/v1/orders/{order_id}")

    def list_orders(self, customer_email: str) -> list[dict]:
        return self._call("list_orders", "GET", "/api/v1/orders", params={"email": customer_email})


def _json_or_empty(response: httpx.Response) -> dict:
    try:
        body = response.json()
    except ValueError:
        return {}
    return body if isinstance(body, dict) else {}
