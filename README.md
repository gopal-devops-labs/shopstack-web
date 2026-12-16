# shopstack-web

The **web tier (user interface)** of ShopStack, a small three-tier sample store used as the workload for a series of DevOps / DevSecOps / platform-engineering labs. It renders HTML on the server (FastAPI + Jinja2, no JavaScript build) and gets all its data from the API tier over HTTP. It never touches the database.

<ins>**About this project:**</ins> a personal lab project by Gopal Sudarsanam. I set the requirements and made the architecture decisions (see the ADRs in the [`shopstack`](https://github.com/gopal-devops-labs/shopstack) repo), and **built it with AI pair-programming (Claude Code)**. I review, test and run every change myself, and use it as the workload for my DevOps and platform-engineering labs.

| Part of ShopStack | Repository |
| --- | --- |
| System docs, end-to-end smoke test, run-everything script | [`shopstack`](https://github.com/gopal-devops-labs/shopstack) |
| API tier (middleware, owns the database) | [`shopstack-api`](https://github.com/gopal-devops-labs/shopstack-api) |
| **Web tier** (this repo) | `shopstack-web` |

This repo is one independently built, versioned and deployed unit. It doesn't contain or install any API code: it depends only on the API's **HTTP contract**, pinned in [`contract/shopstack-api.openapi.json`](contract/shopstack-api.openapi.json). What the web tier must do, requirement by requirement, is in [`specs/spec.md`](specs/spec.md).

> **Scope:** application code, tests and local developer tooling. The Dockerfile arrives here in Project 1. Kubernetes, Helm, Terraform, Ansible and pipelines live in the platform repos.

## Quick start

Prerequisites: macOS or Linux, Python 3.12 or newer (3.13 recommended) and `make`.

```bash
git clone https://github.com/gopal-devops-labs/shopstack-web.git
cd shopstack-web
make setup      # .venv, pinned dependencies, test tools, .env from .env.example
make test       # 32 tests, about 1 second; no API or database needed
make run        # serves on :8080, calling the API at API_BASE_URL (default http://localhost:8000)
```

Without a running API, pages show a friendly "temporarily unavailable" page and the probes stay healthy. That is deliberate (see [design decisions](#design-decisions-and-limits)). To run the whole store, use the [`shopstack`](https://github.com/gopal-devops-labs/shopstack) system repo: `make bootstrap && make run`.

**As a shopper:** the home page lists products (search by name or SKU); open one, enter a quantity (1-10) and an email, and click **Buy now**; **My orders** finds orders by email. Try buying 5 Laptop Stands (only 3 exist): the order is refused and the form keeps what you typed.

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

Tried during the split: renaming `price` to `unit_price` in the pinned contract made 11 web tests fail with `'unit_price' is a required property`. That is the early warning you want before such an API release reaches an environment.

### Updating the pinned API contract

```bash
make update-contract API_CONTRACT=v1.1.0             # from a shopstack-api release tag on GitHub
make update-contract API_CONTRACT=../shopstack-api   # from a local checkout, before the API is released
make test                                            # failures = this web release isn't compatible with that API
```

Commit the updated contract together with any web changes it needs. The file's `info.version` records which API release it came from.

## Repository layout

```text
shopstack-web/
├── Makefile                          # make help
├── Dockerfile                        # container image (two stages, non-root)
├── .dockerignore                     # allow-list of files sent to the image build
├── pyproject.toml                    # package, direct dependencies, ruff and pytest settings
├── requirements.txt                  # full pinned dependency tree
├── requirements-dev.txt              # pytest, ruff, jsonschema
├── .env.example
├── contract/shopstack-api.openapi.json   # pinned API contract this release is tested against
├── chart/                                # Helm chart (milestone 4): see chart/README.md
├── specs/spec.md                         # requirements with IDs, each traced to its tests
├── scripts/
│   ├── run_local.sh                  # serve on :8080
│   ├── smoke_test.py                 # post-deploy smoke test for this service
│   ├── update_api_contract.sh        # pin a new API contract version
│   └── lock_requirements.sh
├── shopstack_web/
│   ├── main.py                       # FastAPI app: pages, probes
│   ├── api_client.py                 # HTTP client for the API tier
│   ├── config.py
│   ├── observability.py
│   ├── templates/                    # Jinja2 HTML
│   └── static/                       # CSS (no JavaScript)
└── tests/
    ├── fake_api.py                   # in-memory fake of the API
    ├── openapi_contract.py           # OpenAPI checker (same file in shopstack-api)
    ├── conftest.py                   # contract-checked wiring
    └── test_*.py
```

## Configuration

Environment variables; any can also come from a file via `NAME_FILE` (the file wins). Invalid values stop the service at startup.

| Variable | Default | Description |
| --- | --- | --- |
| `API_BASE_URL` | `http://localhost:8000` | Where the API is: a Kubernetes Service name, load balancer or VM address. |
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

## Helm chart

[`chart/`](chart/README.md) deploys the web tier on Kubernetes: Pod Security `restricted`, no secrets, HPA, PodDisruptionBudget, NetworkPolicy (in from the configured sources; out to the API pods only) and a `helm test` pod. CI lints, renders, validates and scans it on every pull request, requires a version bump when it changes, and publishes and signs new versions from `main`:

```bash
helm upgrade --install shopstack-web oci://ghcr.io/gopal-devops-labs/charts/shopstack-web --version 0.1.2 \
  --namespace shopstack --values my-environment.yaml --wait --rollback-on-failure
```

Deploy the API first. Every value, what the platform provides and how to verify the signature: [chart/README.md](chart/README.md). The kind lab that runs it, with the results of nine failure drills: [shopstack `kind/`](https://github.com/gopal-devops-labs/shopstack/tree/main/kind).

## Contract for platform projects

| Topic | Value |
| --- | --- |
| Image | `Dockerfile` in this repo; runs as uid 10001, port 8080 ([Container image](#container-image)) |
| Install (without containers) | `pip install -r requirements.txt && pip install --no-deps .` |
| Start command | `uvicorn --factory shopstack_web.main:create_app --host 0.0.0.0 --port 8080` (the image's default command) |
| Kubernetes | Helm chart `oci://ghcr.io/gopal-devops-labs/charts/shopstack-web` ([chart/README.md](chart/README.md)) |
| Release step | none |
| Liveness / readiness | `/healthz` / `/readyz` |
| Metrics | `/metrics` on port 8080 |
| Logs | JSON on stdout |
| Secrets | none |
| Required settings | `API_BASE_URL` |
| Writable disk | none (read-only root filesystem is fine) |
| Scaling | Horizontal, stateless |
| Depends on | `shopstack-api` `/api/v1`, a version compatible with the pinned contract. Deploy the API first. |
| Post-deploy check | `python scripts/smoke_test.py --url ...` (read-only) |

## Versioning and releases

Semantic Versioning on git tags (`v1.0.0`), recorded in [CHANGELOG.md](CHANGELOG.md). A web release states which API contract it was tested against (the pinned file's `info.version`).

- **CI (milestone 3):** every pull request and push to `main` runs [`.github/workflows/ci.yml`](.github/workflows/ci.yml), built from the shared library [`shopstack-ci`](https://github.com/gopal-devops-labs/shopstack-ci) (`@v1`): ruff, pip-audit, pytest (contract tests against the pinned API contract), gitleaks, actionlint, ShellCheck, then hadolint, one image build and a Trivy gate. The `chart` job (milestone 4) lints, renders, validates (kubeconform) and scans (Trivy) the Helm chart and fails a pull request that changes it without raising its version. Pushes to `main` publish `ghcr.io/gopal-devops-labs/shopstack-web:sha-<7>` with an SBOM attestation and a keyless cosign signature; there is no `latest` tag. A new chart version is published to `oci://ghcr.io/gopal-devops-labs/charts/shopstack-web` and signed. The web image has no smoke test of its own (it needs an API); the end-to-end smoke test in `shopstack` covers it.
- **Releasing:** raise the version in `pyproject.toml` and `shopstack_web/__init__.py`, move the CHANGELOG entries under `## [X.Y.Z] - date`, commit, then push a tag `vX.Y.Z`. [`release.yml`](.github/workflows/release.yml) refuses a tag that doesn't match, then publishes `X.Y.Z` and `X.Y`, signs, attests and creates the GitHub Release with the SBOM. 1.1.0 (Dec 15, 2026) was the first release built this way.

## Troubleshooting

| Symptom | Likely cause and fix |
| --- | --- |
| Pages say "Store temporarily unavailable" | The web tier can't reach the API: check `API_BASE_URL`, the API's `/readyz`, and `shopstack_web_api_calls_total` for `timeout` vs `unreachable`. |
| A test fails with `API contract violations:` | The web tier or the fake no longer matches the pinned contract. Read the listed violation: fix the web code or the fake, not the contract file. |
| Many tests fail after `make update-contract` | The new API version isn't compatible with this web release. Adapt the web tier, or ask the API team whether the change should have been a new major version. |
| Port 8080 in use | `WEB_PORT=8081 make run`. |

## Design decisions and limits

- **Readiness ignores the API.** If it checked the API, an API outage would pull every web copy out of the load balancer, and users would get connection errors instead of the friendly page.
- **No retries in the API client.** Retries belong in one layer (client, gateway or service mesh). Adding them with backoff, for safe requests only, is a good platform exercise.
- **A fake plus contract checks, not the real API, in unit tests.** The repos stay independent and the tests stay fast. Whether the deployed versions really work together is checked by the end-to-end smoke test in the `shopstack` system repo after each deploy.
- **Copied, not shared:** `observability.py`, the settings helpers and `tests/openapi_contract.py` are also in `shopstack-api`. A shared package would need a private package feed; for two services the copy is the cheaper coupling.

## License

Shared as is under the [MIT license](LICENSE): fork it and use it freely. It
isn't maintained for outside contributions, so issues and pull requests are
turned off.
