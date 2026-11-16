"""ShopStack web (user-interface tier).

Server-rendered HTML pages that call the API tier over HTTP. The web tier is
stateless (no sessions, no local files), so any number of copies can run behind
a load balancer.

Run locally:  uvicorn --factory shopstack_web.main:create_app --port 8080
"""

import logging
import re
import socket
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated

import httpx
from fastapi import FastAPI, Form, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.exceptions import HTTPException as StarletteHTTPException

from . import SERVICE_NAME
from .api_client import ApiClient, ApiError, ApiUnavailable, api_meta_var
from .config import Settings, load_settings
from .observability import Metrics, configure_logging, request_id_var, setup_tracing

log = logging.getLogger("shopstack.web")
HOST = socket.gethostname()
HERE = Path(__file__).parent
REQUEST_ID_PATTERN = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
OPS_PATHS = ("/healthz", "/readyz", "/metrics")
CSP = "default-src 'self'; img-src 'self' data:; frame-ancestors 'none'; form-action 'self'; base-uri 'none'"


def money(value: float | int | None) -> str:
    return f"${(value or 0):,.2f}"


def create_app(settings: Settings | None = None, http_client: httpx.Client | None = None, span_exporter=None):
    settings = settings or load_settings()
    configure_logging(SERVICE_NAME, settings.log_level, settings.log_format)
    metrics = Metrics(SERVICE_NAME, settings.app_version, settings.git_sha)
    api = ApiClient(settings.api_base_url, settings.api_timeout_seconds, metrics, http_client)
    templates = Jinja2Templates(directory=str(HERE / "templates"))
    templates.env.filters["money"] = money

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        log.info(
            "starting",
            extra={
                "fields": {
                    "version": settings.app_version,
                    "git_sha": settings.git_sha,
                    "environment": settings.environment,
                    "api_base_url": settings.api_base_url,
                    "promo_banner": settings.feature_promo_banner,
                    "tracing": settings.otel_enabled,
                }
            },
        )
        yield
        log.info("stopping")
        api.close()

    app = FastAPI(title="ShopStack Web", version=settings.app_version, docs_url=None, redoc_url=None,
                  openapi_url=None, lifespan=lifespan)  # fmt: skip
    app.mount("/static", StaticFiles(directory=str(HERE / "static")), name="static")

    def render(request: Request, template: str, status_code: int = 200, **context) -> Response:
        context.update(
            settings=settings,
            web_host=HOST,
            api_meta=api_meta_var.get(),
            request_id=request_id_var.get(),
        )
        return templates.TemplateResponse(request, template, context, status_code=status_code)

    def unavailable(request: Request, exc: ApiUnavailable) -> Response:
        log.warning("api unavailable", extra={"fields": {"error": str(exc)}})
        return render(
            request,
            "error.html",
            status_code=503,
            title="Store temporarily unavailable",
            message="We couldn't reach the store service. Please try again in a moment.",
        )

    # ---------------------------------------------------------------- middleware
    @app.middleware("http")
    async def request_context(request: Request, call_next):
        incoming = request.headers.get("x-request-id", "")
        request_id = incoming if REQUEST_ID_PATTERN.match(incoming) else uuid.uuid4().hex
        token = request_id_var.set(request_id)
        path = request.url.path
        start = time.perf_counter()
        metrics.in_flight.inc()
        try:
            response = await call_next(request)
        except Exception:
            log.exception("unhandled error", extra={"fields": {"path": path}})
            response = Response("Internal error", status_code=500, media_type="text/plain")
        finally:
            metrics.in_flight.dec()
        elapsed = time.perf_counter() - start
        route = getattr(request.scope.get("route"), "path", "unmatched")
        metrics.observe(request.method, route, response.status_code, elapsed)
        response.headers["X-Request-ID"] = request_id
        response.headers["X-Served-By"] = HOST
        response.headers["X-App-Version"] = settings.app_version
        response.headers["Content-Security-Policy"] = CSP
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "same-origin"
        if path not in OPS_PATHS and not path.startswith("/static/"):
            log.info(
                "request",
                extra={
                    "fields": {
                        "method": request.method,
                        "path": path,
                        "route": route,
                        "status": response.status_code,
                        "duration_ms": round(elapsed * 1000, 1),
                    }
                },
            )
        request_id_var.reset(token)
        return response

    @app.exception_handler(StarletteHTTPException)
    async def http_error(request: Request, exc: StarletteHTTPException):
        if exc.status_code == 404:
            return render(request, "error.html", 404, title="Page not found", message="That page doesn't exist.")
        return render(request, "error.html", exc.status_code, title="Something went wrong", message=str(exc.detail))

    @app.exception_handler(RequestValidationError)
    async def bad_input(request: Request, _exc: RequestValidationError):
        return render(request, "error.html", 422, title="Invalid input", message="Please check the form and try again.")

    # ---------------------------------------------------------- ops endpoints
    @app.get("/healthz")
    def healthz():
        """Liveness: the process is up."""
        return {"status": "ok"}

    @app.get("/readyz")
    def readyz():
        """Readiness: this tier can serve pages. It deliberately does NOT check the
        API: if the API is down, every web copy would leave the load balancer and
        users would get a connection error instead of a friendly 'unavailable' page."""
        return {"status": "ready"}

    @app.get("/version")
    def version():
        return {
            "service": SERVICE_NAME,
            "version": settings.app_version,
            "git_sha": settings.git_sha,
            "build_time": settings.build_time,
            "environment": settings.environment,
            "host": HOST,
        }

    @app.get("/metrics")
    def prometheus_metrics():
        body, content_type = metrics.render()
        return Response(body, media_type=content_type)

    # ---------------------------------------------------------------- pages
    @app.get("/")
    def index(request: Request, q: Annotated[str | None, Query(max_length=100)] = None):
        try:
            products = api.list_products(q)
        except ApiUnavailable as exc:
            return unavailable(request, exc)
        return render(request, "index.html", products=products, query=q or "")

    @app.get("/products/{product_id}")
    def product_page(request: Request, product_id: int):
        try:
            product = api.get_product(product_id)
        except ApiUnavailable as exc:
            return unavailable(request, exc)
        except ApiError as exc:
            if exc.status == 404:
                return render(request, "error.html", 404, title="Product not found", message=exc.message)
            raise
        return render(request, "product.html", product=product, form_error=None, email="")

    @app.post("/orders")
    def place_order(
        request: Request,
        product_id: Annotated[int, Form(gt=0)],
        quantity: Annotated[int, Form(ge=1, le=10)],
        email: Annotated[str, Form(max_length=254)],
    ):
        try:
            order = api.place_order(email, product_id, quantity)
        except ApiUnavailable as exc:
            return unavailable(request, exc)
        except ApiError as exc:
            if exc.status == 404:
                return render(request, "error.html", 404, title="Product not found", message=exc.message)
            try:  # show the product page again with the reason (e.g. not enough stock)
                product = api.get_product(product_id)
            except (ApiError, ApiUnavailable):
                return render(request, "error.html", exc.status, title="Order not placed", message=exc.message)
            message = "Please enter a valid email address." if exc.error == "validation_failed" else exc.message
            return render(request, "product.html", exc.status, product=product, form_error=message, email=email)
        return RedirectResponse(f"/orders/{order['id']}", status_code=303)

    @app.get("/orders")
    def order_history(request: Request, email: Annotated[str | None, Query(max_length=254)] = None):
        orders = None
        if email:
            try:
                orders = api.list_orders(email)
            except ApiUnavailable as exc:
                return unavailable(request, exc)
            except ApiError as exc:
                return render(request, "orders.html", 400, orders=None, email=email, form_error=exc.message)
        return render(request, "orders.html", orders=orders, email=email or "", form_error=None)

    @app.get("/orders/{order_id}")
    def order_page(request: Request, order_id: int):
        try:
            order = api.get_order(order_id)
        except ApiUnavailable as exc:
            return unavailable(request, exc)
        except ApiError as exc:
            if exc.status == 404:
                return render(request, "error.html", 404, title="Order not found", message=exc.message)
            raise
        return render(request, "order.html", order=order)

    setup_tracing(app, settings, api.http, exporter=span_exporter)
    return app
