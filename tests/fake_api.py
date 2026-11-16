"""An in-memory fake of the ShopStack API, for testing the web tier on its own.

It answers like the real API does (same paths, status codes, bodies and headers)
for the operations the web tier uses, keeps state (stock, orders) so whole user
journeys can be tested, and validates order bodies with the value rules from the
pinned contract, so invalid input gets the same 422 the real API sends.

The fake is only trustworthy while it matches the real API. That is what
ContractCheckingTransport (conftest.py) enforces: every request the web tier
sends and every response the fake returns is checked against the pinned
contract/shopstack-api.openapi.json, and the test fails on any mismatch.
"""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime

import httpx
from openapi_contract import OpenApiContract

# Same sample catalog as shopstack-api's seed.py: (sku, name, description, price_cents, stock)
CATALOG = [
    ("KB-1001", "Mechanical Keyboard", "Tenkeyless keyboard with hot-swappable switches.", 8999, 25),
    ("MN-2001", "27-inch Monitor", "QHD IPS monitor with a height-adjustable stand.", 27900, 10),
    ("HS-3001", "Noise-cancelling Headset", "Wireless headset with a boom microphone.", 12950, 15),
    ("DK-4001", "USB-C Dock", "Dual-display dock with 100 W pass-through charging.", 15900, 8),
    ("MS-5001", "Ergonomic Mouse", "Vertical mouse that reduces wrist strain.", 4999, 40),
    ("LS-6001", "Laptop Stand", "Aluminium stand with six height settings.", 3950, 3),
    ("WC-7001", "1080p Webcam", "Webcam with a privacy shutter and dual microphones.", 6900, 0),
    ("DL-8001", "LED Desk Lamp", "Dimmable lamp with a USB charging port.", 3499, 12),
]
PRODUCT_PATH = re.compile(r"^/api/v1/products/(\d+)$")
ORDER_PATH = re.compile(r"^/api/v1/orders/(\d+)$")


def _now() -> str:
    return datetime.now(UTC).isoformat()


class FakeShopStackApi:
    def __init__(self, contract: OpenApiContract, version: str = "1.0.0-fake"):
        self.contract = contract
        self.version = version
        created = _now()
        self.products = {
            i: {"id": i, "sku": sku, "name": name, "description": desc, "price_cents": cents, "stock": stock,
                "created_at": created, "updated_at": created}
            for i, (sku, name, desc, cents, stock) in enumerate(CATALOG, start=1)
        }  # fmt: skip
        self.orders: dict[int, dict] = {}

    # ------------------------------------------------------------------ helpers
    def _reply(self, status: int, body) -> httpx.Response:
        headers = {"X-App-Version": self.version, "X-Served-By": "fake-api"}
        return httpx.Response(status, json=body, headers=headers)

    def _error(self, status: int, error: str, message: str, **extra) -> httpx.Response:
        return self._reply(status, {"error": error, "message": message, **extra})

    @staticmethod
    def _product_out(p: dict) -> dict:
        return {
            "id": p["id"],
            "sku": p["sku"],
            "name": p["name"],
            "description": p["description"],
            "price": round(p["price_cents"] / 100, 2),
            "stock": p["stock"],
            "in_stock": p["stock"] > 0,
            "created_at": p["created_at"],
            "updated_at": p["updated_at"],
        }

    # ------------------------------------------------------------------ routes
    def __call__(self, request: httpx.Request) -> httpx.Response:
        method, path, params = request.method, request.url.path, request.url.params
        if method == "GET" and path == "/api/v1/products":
            query = (params.get("q") or "").lower()
            found = [p for p in self.products.values() if query in p["name"].lower() or query in p["sku"].lower()]
            return self._reply(200, [self._product_out(p) for p in found])
        if method == "GET" and (match := PRODUCT_PATH.match(path)):
            product = self.products.get(int(match[1]))
            if product is None:
                return self._error(404, "not_found", f"product {match[1]} not found")
            return self._reply(200, self._product_out(product))
        if method == "POST" and path == "/api/v1/orders":
            return self._place_order(request)
        if method == "GET" and path == "/api/v1/orders":
            email = (params.get("email") or "").strip().lower()
            if len(email) < 3:
                return self._error(422, "validation_failed", "email: too short", details=["email: too short"])
            mine = sorted((o for o in self.orders.values() if o["customer_email"] == email), key=lambda o: -o["id"])
            return self._reply(200, mine)
        if method == "GET" and (match := ORDER_PATH.match(path)):
            order = self.orders.get(int(match[1]))
            if order is None:
                return self._error(404, "not_found", f"order {match[1]} not found")
            return self._reply(200, order)
        return self._error(404, "not_found", "Not Found")

    def _place_order(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        if isinstance(body.get("customer_email"), str):  # the real API normalizes before validating
            body["customer_email"] = body["customer_email"].strip().lower()
        errors = self.contract.request_body_errors("POST", "/api/v1/orders", body)
        if errors:
            return self._error(422, "validation_failed", "; ".join(errors), details=errors)

        wanted: dict[int, int] = {}
        for item in body["items"]:
            wanted[item["product_id"]] = wanted.get(item["product_id"], 0) + item["quantity"]
        for product_id in sorted(wanted):
            if product_id not in self.products:
                return self._error(404, "not_found", f"product {product_id} not found")
        for product_id in sorted(wanted):  # all-or-nothing, like the real API
            available = self.products[product_id]["stock"]
            if available < wanted[product_id]:
                message = f"Only {available} left in stock for product {product_id} (requested {wanted[product_id]})"
                return self._error(409, "insufficient_stock", message, product_id=product_id, available=available)

        items, total_cents = [], 0
        for product_id in sorted(wanted):
            product, quantity = self.products[product_id], wanted[product_id]
            product["stock"] -= quantity
            total_cents += product["price_cents"] * quantity
            items.append(
                {
                    "product_id": product_id,
                    "product_name": product["name"],
                    "quantity": quantity,
                    "unit_price": round(product["price_cents"] / 100, 2),
                    "line_total": round(product["price_cents"] * quantity / 100, 2),
                }
            )
        order_id = len(self.orders) + 1
        self.orders[order_id] = {
            "id": order_id,
            "customer_email": body["customer_email"],
            "status": "PLACED",
            "total": round(total_cents / 100, 2),
            "created_at": _now(),
            "items": items,
        }
        return self._reply(201, self.orders[order_id])
