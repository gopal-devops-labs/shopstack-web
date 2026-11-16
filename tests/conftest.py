"""Test fixtures for the web tier.

The web tier is tested on its own, without the API's code: its API calls go to
an in-memory fake (fake_api.py) through ContractCheckingTransport, which checks
every request and response against the pinned API contract
(contract/shopstack-api.openapi.json). A test fails if the web tier calls
something the contract doesn't have, sends a body of the wrong shape, or if the
fake answers in a way the real API never would.

`web` / `make_web` use the stateful fake (whole user journeys). `web_with_transport`
lets a test supply its own handler, to simulate an API that is down, slow or broken.
"""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

import httpx
import pytest
from fake_api import FakeShopStackApi
from fastapi.testclient import TestClient
from openapi_contract import ContractViolation, OpenApiContract

from shopstack_web.config import Settings as WebSettings
from shopstack_web.main import create_app as create_web

CONTRACT_FILE = Path(__file__).resolve().parents[1] / "contract" / "shopstack-api.openapi.json"


class ContractCheckingTransport(httpx.BaseTransport):
    """Sends web→API calls to `handler` and records every contract violation.

    Violations are recorded rather than raised, because the web tier would turn an
    exception into a 500 page and hide the real cause. The fixtures fail the test
    at teardown if anything was recorded."""

    def __init__(self, handler, contract: OpenApiContract):
        self.handler = handler
        self.contract = contract
        self.violations: list[str] = []
        self.calls: list[tuple[str, str, int]] = []

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content) if request.content else None
        try:
            self.contract.check_request(request.method, request.url.path, dict(request.url.params), body)
        except ContractViolation as exc:
            self.violations.append(str(exc))
        response = self.handler(request)  # may raise, to simulate network failures
        try:
            payload = response.json() if response.content else None
            op = self.contract.check_response(request.method, request.url.path, response.status_code, payload)
            self.calls.append((op.method, op.template, response.status_code))
        except ContractViolation as exc:
            self.violations.append(str(exc))
        except ValueError:
            self.violations.append(f"{request.method} {request.url.path}: response is not JSON")
        return response


@pytest.fixture(scope="session")
def contract() -> OpenApiContract:
    return OpenApiContract(json.loads(CONTRACT_FILE.read_text()))


@pytest.fixture
def web_settings() -> WebSettings:
    return WebSettings(api_base_url="http://api.test", log_format="text", environment="test", app_version="9.9.9")


@pytest.fixture
def fake_api(contract) -> FakeShopStackApi:
    return FakeShopStackApi(contract)


@pytest.fixture
def transports():
    """Every transport a test creates; each must finish with no contract violations."""
    created: list[ContractCheckingTransport] = []
    yield created
    violations = [v for t in created for v in t.violations]
    if violations:
        pytest.fail("API contract violations:\n  " + "\n  ".join(violations), pytrace=False)


def _client(app) -> TestClient:
    client = TestClient(app, follow_redirects=False)
    client.__enter__()
    return client


@pytest.fixture
def make_web(web_settings, fake_api, contract, transports):
    """make_web(**setting_overrides) -> TestClient for the web tier wired to the fake API."""
    clients = []

    def _make(**overrides) -> TestClient:
        transport = ContractCheckingTransport(fake_api, contract)
        transports.append(transport)
        http = httpx.Client(base_url="http://api.test", transport=transport)
        clients.append(_client(create_web(replace(web_settings, **overrides), http_client=http)))
        return clients[-1]

    yield _make
    for client in clients:
        client.__exit__(None, None, None)


@pytest.fixture
def web(make_web) -> TestClient:
    return make_web()


@pytest.fixture
def web_with_transport(web_settings, contract, transports):
    """web_with_transport(handler) -> web TestClient whose API calls go to `handler`
    (a function taking an httpx.Request and returning a Response or raising)."""
    clients = []

    def _make(handler) -> TestClient:
        transport = ContractCheckingTransport(handler, contract)
        transports.append(transport)
        http = httpx.Client(base_url="http://api.test", transport=transport)
        clients.append(_client(create_web(web_settings, http_client=http)))
        return clients[-1]

    yield _make
    for client in clients:
        client.__exit__(None, None, None)
