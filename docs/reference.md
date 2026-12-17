# shopstack-web reference

Details behind the [README](../README.md): how the tests check the API contract, every setting, the operational endpoints, the image, troubleshooting and design decisions.

## Contents

- [How this repo is tested without the API](#how-this-repo-is-tested-without-the-api)
- [Configuration](#configuration)
- [Operational features](#operational-features)
- [Container image](#container-image)
- [What the platform needs to know](#what-the-platform-needs-to-know)
- [Troubleshooting](#troubleshooting)
- [Design decisions and limits](#design-decisions-and-limits)

## How this repo is tested without the API

```mermaid
flowchart LR
    tests["pytest"] --> web["web tier<br/>(real app)"]
    web -->|"httpx calls"| check["ContractCheckingTransport<br/>checks every request and response"]
    check --> fake["FakeShopStackApi<br/>(in memory, stateful)"]
    contract[("contract/<br/>shopstack-api.openapi.json<br/>pinned from an API release")] -.-> check
    contract -.->|"value rules → 422"| fake
```

- **The fake API** (`tests/fake_api.py`) behaves like the real one for the five operations this tier uses: same paths, status codes, bodies, headers, stock and order state. Whole user journeys (browse, order, out-of-stock, history) run in about a second.
- **Every call is checked against the pinned contract** (`tests/conftest.py`). A test fails if the web tier calls a path or method the contract doesn't have, sends a body with wrong field names or types, or if the fake answers with something the real API never would. Without this check a fake slowly drifts from reality and the tests keep passing while production breaks.
- **Failure behavior** (API down, timing out, returning 500) uses small handlers per test, and these go through the same checks.
- `tests/test_web_contract.py` covers the contract directly and proves the checks work: a renamed request field, a wrong type, an unknown path and a drifting fake are all caught.

Tried when the contract checks were introduced: renaming `price` to `unit_price` in the pinned contract made 11 web tests fail with `'unit_price' is a required property`. That is the early warning you want before such an API release reaches an environment.

### Updating the pinned API contract

```bash
make update-contract API_CONTRACT=v1.1.0          # from an API release tag on GitHub
make update-contract API_CONTRACT=/path/to/api    # from a local checkout of the API, before it is released
make test                                         # failures = this web release isn't compatible with that API
```

Commit the updated contract together with any web changes it needs. The file's `info.version` records which API release it came from.

## Configuration

Environment variables; any can also come from a file via `NAME_FILE` (the file wins). Invalid values stop the service at startup.

| Variable | Default | Description |
| --- | --- | --- |
| `API_BASE_URL` | `http://localhost:8000` | Where the API is: a Kubernetes Service name, load balancer or VM address. The Compose stack sets `http://shopstack-api:8000` (override with `WEB_API_BASE_URL`). |
| `API_TIMEOUT_SECONDS` | `3` | Per-call timeout. After it, the user sees a friendly 503 page. |
| `STORE_NAME` | `ShopStack` | Header and title. |
| `FEATURE_PROMO_BANNER` | `false` | Feature flag: a banner on every page (canary and A/B demos). |
| `PROMO_BANNER_TEXT` | `Free shipping ...` | Banner text. |
| `SHOW_BUILD_INFO` | `true` | Footer shows web version and host, the API version and host that answered, environment and request ID. |
| `APP_ENV`, `APP_VERSION`, `GIT_SHA`, `BUILD_TIME` | `local`, package version, `unknown` | Shown in `/version`, metrics and logs. |
| `LOG_LEVEL`, `LOG_FORMAT` | `INFO`, `json` | |
| `OTEL_ENABLED`, `OTEL_SERVICE_NAME`, `OTEL_EXPORTER_OTLP_ENDPOINT` | `false`, `shopstack-web`, SDK default | Tracing. |

This tier has **no secrets**.

## Operational features

| Endpoint | Purpose | Notes |
| --- | --- | --- |
| `GET /healthz` | Liveness | Process is up. |
| `GET /readyz` | Readiness | Always ready; deliberately does not check the API (see below). |
| `GET /version` | What is running | Service, version, git SHA, build time, environment, host. |
| `GET /metrics` | Prometheus | Don't expose through the public ingress. |

- **Headers:** `X-Request-ID`, `X-Served-By`, `X-App-Version`, `Content-Security-Policy` (`default-src 'self'`), `X-Frame-Options`, `X-Content-Type-Options`, `Referrer-Policy`.
- **Request IDs:** an incoming `X-Request-ID` is kept or created, forwarded to the API, and shown on error pages as a support reference. One ID ties both tiers' logs together.
- **Metrics:** `http_requests_total`, `http_request_duration_seconds`, `http_requests_in_flight`, `shopstack_build_info`, plus the dependency view: `shopstack_web_api_calls_total{operation,outcome}` (`ok`, `timeout`, `unreachable`, `server_error`, `client_error`) and `shopstack_web_api_call_duration_seconds{operation}`.
- **Traces:** with `OTEL_ENABLED=true`, the W3C `traceparent` header is added to API calls, so one trace covers browser request → web → API → SQL.
- **Feature flag:** `FEATURE_PROMO_BANNER=true`. Deploy a canary with it on and watch the traffic split in the footer.

## Container image

The image is this service's release artifact: built once, then deployed unchanged to every environment. Only configuration (mainly `API_BASE_URL`) differs.

```bash
make image            # docker build -t shopstack-web:dev (with version, git SHA, build time)
make image-scan       # Trivy: fails on HIGH/CRITICAL vulnerabilities that have a fix
make image-run        # serve on http://localhost:8080, calling an API on this machine's :8000
```

- **Two stages.** The build stage installs the pinned `requirements.txt` and the service into `/opt/venv`; the runtime stage copies only that folder onto a clean `python:3.13-slim-trixie`. No compilers, pip caches, tests or source tree ship.
- **Non-root:** user `app`, uid/gid `10001`, so Kubernetes can enforce `runAsNonRoot`.
- **Smaller attack surface:** Debian security updates are applied at build time, and pip is removed from the runtime image (nothing is installed at runtime).
- **Build metadata:** `APP_VERSION`, `GIT_SHA` and `BUILD_TIME` build arguments become environment variables (shown by `/version`) and OCI labels.
- **Graceful shutdown:** Uvicorn runs as PID 1 (exec form) and drains requests for up to 20 seconds after SIGTERM.
- **`.dockerignore` is an allow-list,** so `.env`, `.git`, `.venv` and local databases can never end up in the image.
- **Stateless:** no volumes and no writable disk needed, so a read-only root filesystem works.

## What the platform needs to know

| Topic | Value |
| --- | --- |
| Image | `Dockerfile`; runs as uid 10001, port 8080 ([Container image](#container-image)) |
| Install (without containers) | `pip install -r requirements.txt && pip install --no-deps .` |
| Start command | `uvicorn --factory shopstack_web.main:create_app --host 0.0.0.0 --port 8080` (the image's default command) |
| Kubernetes | Helm chart `oci://ghcr.io/gopal-devops-labs/charts/shopstack-web` ([chart/README.md](../chart/README.md)) |
| Release step | none |
| Liveness / readiness | `/healthz` / `/readyz` |
| Metrics | `/metrics` on port 8080 |
| Logs | JSON on stdout |
| Secrets | none |
| Required settings | `API_BASE_URL` |
| Writable disk | none (read-only root filesystem is fine) |
| Scaling | Horizontal, stateless |
| Depends on | The ShopStack API `/api/v1`, a version compatible with the pinned contract. Deploy the API first. |
| Post-deploy check | `python scripts/smoke_test.py --url ...` (read-only) |

## Troubleshooting

| Symptom | Likely cause and fix |
| --- | --- |
| Pages say "Store temporarily unavailable" | The web tier can't reach the API: check `API_BASE_URL`, the API's `/readyz`, and `shopstack_web_api_calls_total` for `timeout` vs `unreachable`. With Compose, the API's own Compose project must be running on the `shopstack` network. |
| `network shopstack declared as external, but could not be found` | You ran `docker compose up` directly. Run `make compose-network` once (or use `make compose-up`). |
| A test fails with `API contract violations:` | The web tier or the fake no longer matches the pinned contract. Read the listed violation: fix the web code or the fake, not the contract file. |
| Many tests fail after `make update-contract` | The new API version isn't compatible with this web release. Adapt the web tier, or ask the API team whether the change should have been a new major version. |
| Port 8080 in use | `WEB_PORT=8081 make run`. |

## Design decisions and limits

- **Readiness ignores the API.** If it checked the API, an API outage would pull every web copy out of the load balancer, and users would get connection errors instead of the friendly page.
- **No retries in the API client.** Retries belong in one layer (client, gateway or service mesh). Adding them with backoff, for safe requests only, is a good platform exercise.
- **A fake plus contract checks, not the real API, in unit tests.** The repos stay independent and the tests stay fast. Whether the deployed versions really work together is checked by a smoke test against each environment after deploy.
- **Copied, not shared:** `observability.py`, the settings helpers and `tests/openapi_contract.py` are small enough that each service keeps its own copy. A shared package would need a private package feed (Azure Artifacts ↔ AWS CodeArtifact, or Artifactory); for two services the copy is the cheaper coupling.
