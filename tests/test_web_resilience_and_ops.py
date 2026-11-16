"""How the web tier behaves when the API misbehaves, plus probes, metrics,
request-ID propagation, settings and tracing."""

import httpx
import pytest

from shopstack_web.config import ConfigError, load_settings


def api_down(request: httpx.Request) -> httpx.Response:
    raise httpx.ConnectError("connection refused", request=request)


def api_slow(request: httpx.Request) -> httpx.Response:
    raise httpx.ReadTimeout("timed out", request=request)


def api_broken(_request: httpx.Request) -> httpx.Response:
    return httpx.Response(500, json={"error": "internal_error"})


@pytest.mark.parametrize("handler", [api_down, api_slow, api_broken])
def test_api_failures_show_friendly_503(web_with_transport, handler):
    web = web_with_transport(handler)
    response = web.get("/")
    assert response.status_code == 503
    assert "temporarily unavailable" in response.text
    assert response.headers["X-Request-ID"] in response.text  # reference for support


def test_probes_stay_healthy_when_api_is_down(web_with_transport):
    web = web_with_transport(api_down)
    assert web.get("/healthz").status_code == 200
    assert web.get("/readyz").status_code == 200


def test_request_id_is_forwarded_to_api(web_with_transport):
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["request_id"] = request.headers.get("x-request-id")
        return httpx.Response(200, json=[])

    web = web_with_transport(handler)
    web.get("/", headers={"X-Request-ID": "trace-me-123"})
    assert seen["request_id"] == "trace-me-123"


def test_api_call_metrics(web_with_transport):
    web = web_with_transport(api_down)
    web.get("/")
    metrics = web.get("/metrics").text
    assert 'shopstack_web_api_calls_total{operation="list_products",outcome="unreachable"} 1.0' in metrics
    assert 'http_requests_total{method="GET",route="/",status="503"} 1.0' in metrics


def test_version_endpoint(web):
    body = web.get("/version").json()
    assert body["service"] == "shopstack-web"
    assert body["version"] == "9.9.9"


def test_settings_validation(tmp_path):
    assert load_settings({}).api_base_url == "http://localhost:8000"
    assert load_settings({"API_BASE_URL": "http://api:8000/"}).api_base_url == "http://api:8000"
    banner = tmp_path / "flag"
    banner.write_text("true")
    assert load_settings({"FEATURE_PROMO_BANNER_FILE": str(banner)}).feature_promo_banner is True
    for bad in ({"API_BASE_URL": "api:8000"}, {"API_TIMEOUT_SECONDS": "0"}, {"FEATURE_PROMO_BANNER": "maybe"}):
        with pytest.raises(ConfigError):
            load_settings(bad)


def test_tracing_propagates_trace_context_to_api(web_settings):
    from dataclasses import replace

    from fastapi.testclient import TestClient
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

    from shopstack_web.main import create_app

    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["traceparent"] = request.headers.get("traceparent")
        return httpx.Response(200, json=[])

    exporter = InMemorySpanExporter()
    fake_api = httpx.Client(base_url="http://api.test", transport=httpx.MockTransport(handler))
    app = create_app(replace(web_settings, otel_enabled=True), http_client=fake_api, span_exporter=exporter)
    with TestClient(app) as client:
        assert client.get("/").status_code == 200
    assert seen["traceparent"]  # W3C trace context reaches the API tier
    trace_ids = {span.context.trace_id for span in exporter.get_finished_spans()}
    assert len(trace_ids) == 1  # the page request and the API call share one trace
