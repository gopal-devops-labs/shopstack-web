"""Consumer side of contract testing: the web tier and its fake API keep to the
API contract pinned in contract/shopstack-api.openapi.json.

Every other web test is also checked (see ContractCheckingTransport in conftest.py).
These tests cover the contract itself and prove the checks catch real drift."""

import httpx
import pytest
from openapi_contract import ContractViolation

from shopstack_web.api_client import ApiClient


def test_pinned_contract_is_api_v1(contract):
    assert contract.version.split(".")[0] == "1"  # this web release is written against /api/v1
    assert all(path.startswith(("/api/v1/", "/healthz", "/readyz", "/version")) for path in contract.document["paths"])


def test_every_api_client_call_is_in_the_contract(contract, fake_api):
    """Exercise each ApiClient method against the fake through the contract checker."""
    from conftest import ContractCheckingTransport

    transport = ContractCheckingTransport(fake_api, contract)
    api = ApiClient("http://api.test", 3, http_client=httpx.Client(base_url="http://api.test", transport=transport))
    api.list_products()
    api.list_products("lamp")
    api.get_product(1)
    order = api.place_order("pat@example.com", 1, 1)
    api.get_order(order["id"])
    api.list_orders("pat@example.com")
    assert transport.violations == []
    used = {(method, template) for method, template, _ in transport.calls}
    assert used == {
        ("GET", "/api/v1/products"),
        ("GET", "/api/v1/products/{product_id}"),
        ("POST", "/api/v1/orders"),
        ("GET", "/api/v1/orders/{order_id}"),
        ("GET", "/api/v1/orders"),
    }


def test_fake_error_responses_match_the_contract(contract, fake_api):
    """The fake's 404, 409 and 422 bodies have the documented shapes."""
    from conftest import ContractCheckingTransport

    transport = ContractCheckingTransport(fake_api, contract)
    http = httpx.Client(base_url="http://api.test", transport=transport)
    assert http.get("/api/v1/products/999").status_code == 404
    order = {"customer_email": "pat@example.com", "items": [{"product_id": 6, "quantity": 5}]}
    assert http.post("/api/v1/orders", json=order).status_code == 409
    order = {"customer_email": "nope", "items": [{"product_id": 1, "quantity": 1}]}
    assert http.post("/api/v1/orders", json=order).status_code == 422
    assert http.get("/api/v1/orders", params={"email": "x"}).status_code == 422
    assert transport.violations == []


@pytest.mark.parametrize(
    ("method", "path", "body", "message"),
    [
        ("GET", "/api/v2/products", None, "path not in contract"),
        ("DELETE", "/api/v1/products/1", None, "method not in contract"),
        ("POST", "/api/v1/orders", {"email": "a@b.co", "items": []}, "'email' was unexpected"),  # renamed field
        ("POST", "/api/v1/orders", {"customer_email": "a@b.co", "items": [{"product_id": "1", "quantity": 1}]},
         "product_id"),  # wrong type
    ],
)  # fmt: skip
def test_checker_catches_bad_requests(contract, method, path, body, message):
    with pytest.raises(ContractViolation, match=message):
        contract.check_request(method, path, None, body)


def test_checker_catches_a_drifting_fake(contract):
    """If someone 'fixes' a test by making the fake return something the real API never would."""
    from conftest import ContractCheckingTransport

    def drifted(_request):
        return httpx.Response(200, json=[{"id": 1, "name": "Keyboard", "price": "89.99"}])  # missing fields, wrong type

    transport = ContractCheckingTransport(drifted, contract)
    httpx.Client(base_url="http://api.test", transport=transport).get("/api/v1/products")
    assert len(transport.violations) == 1
    assert "response 200 to GET /api/v1/products" in transport.violations[0]
