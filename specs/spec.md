# shopstack-web specification

> **Status: as-built.** Written on Nov 21, 2026 from the v1.0.0 code and tests, after the service was built and tested. It records what the service does today and why.
>
> **From now on this file is the source of truth for behavior.** A behavior change starts as a change here (a new or edited requirement with its acceptance criteria), reviewed before any code is written. See [Changing this spec](#10-changing-this-spec).

## Contents

1. [Purpose and scope](#1-purpose-and-scope)
2. [Context](#2-context)
3. [Design rules](#3-design-rules)
4. [Functional requirements](#4-functional-requirements)
5. [Non-functional requirements](#5-non-functional-requirements)
6. [Interfaces](#6-interfaces)
7. [Out of scope](#7-out-of-scope)
8. [Open questions found while writing this spec](#8-open-questions-found-while-writing-this-spec)
9. [Traceability](#9-traceability)
10. [Changing this spec](#10-changing-this-spec)

## 1. Purpose and scope

`shopstack-web` is the user-interface tier of ShopStack, a small three-tier store used as the workload for DevOps and platform-engineering labs. It:

- serves server-rendered HTML pages: browse and search products, place an order, see an order, look up order history
- gets all its data from `shopstack-api` over HTTP and never touches the database
- is stateless (no sessions, no local files), so any number of copies can run behind a load balancer
- shows which web and API versions served each page, so blue/green and canary traffic splits are visible in the browser

The service must behave the same on a laptop, in a container, on a VM and on Kubernetes, configured only through environment variables.

It must also run unchanged on the cloud platforms, **Azure first and AWS second**, with each platform's managed services supplied only through configuration:

| Need | Azure (first) | AWS (second) |
| --- | --- | --- |
| Kubernetes | Azure Kubernetes Service (AKS) | Amazon EKS |
| Public entry point (load balancer, TLS) | Application Gateway for Containers or Azure Front Door | Application Load Balancer (AWS Load Balancer Controller) or CloudFront |
| Web application firewall | Azure WAF | AWS WAF |
| Container registry | Azure Container Registry | Amazon ECR |
| Monitoring | Azure Monitor (managed Prometheus, Application Insights) | Amazon CloudWatch (Amazon Managed Service for Prometheus, X-Ray) |

The code has no cloud SDK or cloud-specific logic. The API's location is just `API_BASE_URL` (CFG-02). The web tier has no secrets today. If it ever needs one, it arrives as a file through `NAME_FILE` (CFG-01). Metrics and traces leave through the standard `/metrics` endpoint and OTLP (OPS-03, OPS-07). The cloud resources themselves belong in the platform repos (`shopstack-azure`, then `shopstack-aws`), not here.

## 2. Context

| Who | Uses the web tier for |
| --- | --- |
| Shoppers (a browser) | The store pages. |
| `shopstack-api` | The web tier is a *consumer* of the API. It depends only on its pinned copy of the API contract, `contract/shopstack-api.openapi.json`. |
| The platform (Compose, Kubernetes, load balancers, Prometheus) | Health and readiness probes, `/version` and `/metrics`. |
| Deployment strategies (milestone 5) | The promo-banner feature flag and the version footer make blue/green and canary releases visible. |

Design decisions behind this split are recorded in the `shopstack` repo: ADR 0001 (one repository per deployable) and ADR 0002 (API contract and contract tests).

## 3. Design rules

| Rule | Why |
| --- | --- |
| **The API is the only data source.** No database, no cache, no local files. | One owner for business rules (stock, prices, validation). The web tier stays stateless and scales horizontally. |
| **Readiness does not check the API.** | If the API is down, every web copy would leave the load balancer and shoppers would get a connection error. Staying ready lets the web tier show a friendly "temporarily unavailable" page instead. |
| **No retries in the web tier.** | Retries belong in one place (a service mesh, a gateway or this client), or they multiply. Adding them is a later exercise. |
| **Short timeout on API calls** (`API_TIMEOUT_SECONDS`, default 3) | A slow API must not tie up every web worker. |
| **The API's error codes decide the page, not its messages.** | The web tier branches on the API's `error` code and status. Messages can change without breaking the web tier. |

## 4. Functional requirements

Each requirement has an ID. "Verified by" names the test in `tests/` that proves it. **Untested** means the behavior exists in the code but no test checks it (see [section 9](#9-traceability)).

### 4.1 Pages (`PG`)

| ID | Requirement | Verified by |
| --- | --- | --- |
| PG-01 | `/` lists the products with name, SKU, price (formatted `$1,234.56`) and stock ("N in stock" or out of stock). Each product links to its page. | `test_home_page_lists_products` |
| PG-02 | The search box (`?q=`, up to 100 characters) passes the search to the API. With no results the page says "No products found for …". | `test_search` |
| PG-03 | `/products/{id}` shows the name, SKU, description, price, stock and an order form (quantity 1–10, email). For an out-of-stock product the "Buy now" button is disabled. An unknown product shows a 404 "Product not found" page. | `test_product_page`, `test_unknown_product_is_404_page` (the disabled button is untested) |
| PG-04 | Submitting the form (`POST /orders` with `product_id` > 0, `quantity` 1–10 and `email` up to 254 characters) places a one-product order through the API. On success the browser is redirected (303) to the order's page. | `test_place_order_and_view_confirmation` |
| PG-05 | If the API rejects the order, the product page is shown again with the same status code, the reason (for example "Only 3 left in stock"), and the email the shopper typed. For an invalid email the message is "Please enter a valid email address." | `test_not_enough_stock_shows_message_on_product_page`, `test_invalid_email_shows_message` |
| PG-06 | Form values outside the limits in PG-04 show a 422 "Invalid input" page. | `test_invalid_form_input_shows_error_page` |
| PG-07 | `/orders/{id}` shows the order number, status, date, email, lines (product, quantity, unit price, line total) and total, plus a link to that email's order history. An unknown order shows a 404 "Order not found" page. | `test_place_order_and_view_confirmation`, `test_unknown_order_and_page` |
| PG-08 | `/orders` shows an email lookup form. With `?email=`, it lists that customer's orders as the API returns them (newest first), each linking to its order page, or "No orders found for …". If the API rejects the email, the form is shown again with status 400 and the API's message. | `test_order_history` (the 400 case is untested) |
| PG-09 | Any other path shows a 404 "Page not found" HTML page. | `test_unknown_order_and_page` |

### 4.2 Resilience (`RES`)

| ID | Requirement | Verified by |
| --- | --- | --- |
| RES-01 | If the API can't be reached, times out or answers 5xx, the page is a 503 "Store temporarily unavailable" with the request ID as a support reference. | `test_api_failures_show_friendly_503` (three cases: refused, timeout, 500) |
| RES-02 | `/healthz` and `/readyz` stay 200 while the API is down (design rule in section 3). | `test_probes_stay_healthy_when_api_is_down` |
| RES-03 | An unexpected error returns 500 with a generic "Internal error" body. Details go to the logs only. | Untested |

### 4.3 Operations (`OPS`)

| ID | Requirement | Verified by |
| --- | --- | --- |
| OPS-01 | `GET /healthz` and `GET /readyz` return 200 whenever the process is up. | `test_probes_stay_healthy_when_api_is_down` |
| OPS-02 | `GET /version` returns `service`, `version`, `git_sha`, `build_time`, `environment` and `host`. | `test_version_endpoint` |
| OPS-03 | `GET /metrics` serves Prometheus metrics: `http_requests_total{method,route,status}`, `http_request_duration_seconds`, `http_requests_in_flight`, `shopstack_build_info`, `shopstack_web_api_calls_total{operation,outcome}` and `shopstack_web_api_call_duration_seconds{operation}`. The outcome is one of `ok`, `client_error`, `server_error`, `timeout` and `unreachable`. | `test_api_call_metrics` |
| OPS-04 | Every response carries `X-Request-ID`. An incoming ID is reused only if it matches `^[A-Za-z0-9._-]{1,64}$`; otherwise a new one is generated. The same ID is sent to the API on every call, so one ID follows a request through both tiers. | `test_request_id_is_forwarded_to_api`, `test_static_css_and_security_headers` |
| OPS-05 | The page footer shows the web version, short git SHA, web host, the API version and host that answered (from the API's response headers), the environment and the request ID. `SHOW_BUILD_INFO=false` hides these. The author credit is always shown. | `test_footer_shows_both_tier_versions`, `test_build_info_can_be_hidden`, `test_footer_credits_the_author` |
| OPS-06 | Logs are JSON (or text with `LOG_FORMAT=text`), one line per request, with the request ID. Requests to `/healthz`, `/readyz`, `/metrics` and `/static/` aren't logged. Paths are logged without the query string. | Untested |
| OPS-07 | With `OTEL_ENABLED=true`, page requests produce OpenTelemetry spans, and the trace context (`traceparent`) is passed to the API so one trace covers both tiers. | `test_tracing_propagates_trace_context_to_api` |
| OPS-08 | Feature flag `FEATURE_PROMO_BANNER` (default off) shows a banner with `PROMO_BANNER_TEXT` on every page. | `test_promo_banner_feature_flag` |

### 4.4 Configuration (`CFG`)

| ID | Requirement | Verified by |
| --- | --- | --- |
| CFG-01 | Every setting comes from an environment variable. For any setting, `NAME_FILE` (a path to a file) takes priority over `NAME`. | `test_settings_validation` |
| CFG-02 | `API_BASE_URL` (default `http://localhost:8000`) must start with `http://` or `https://`, and a trailing `/` is removed. | `test_settings_validation` |
| CFG-03 | Invalid settings stop the service with a clear message, for example `API_TIMEOUT_SECONDS` outside 0.1–60 or a boolean that isn't true/false. | `test_settings_validation` |

### 4.5 API contract (`CTR`)

| ID | Requirement | Verified by |
| --- | --- | --- |
| CTR-01 | The web tier depends only on a pinned copy of the API contract, `contract/shopstack-api.openapi.json`, taken from a released API tag. It must be the `/api/v1` contract. | `test_pinned_contract_is_api_v1` |
| CTR-02 | Every request the API client sends is valid according to the pinned contract. | `test_every_api_client_call_is_in_the_contract`, `test_checker_catches_bad_requests` |
| CTR-03 | The fake API used by the tests answers exactly as the contract says, error responses included, so the tests can't pass against an API that doesn't exist. | `test_fake_error_responses_match_the_contract`, `test_checker_catches_a_drifting_fake` |
| CTR-04 | The pin is updated with `make update-contract API_CONTRACT=vX.Y.Z`. The API is always deployed before a web release that uses new API fields. | Process (`shopstack` README, "How a change moves across the repos") |

## 5. Non-functional requirements

| ID | Requirement | Verified by |
| --- | --- | --- |
| NFR-SEC-01 | Every response sets `Content-Security-Policy: default-src 'self'; img-src 'self' data:; frame-ancestors 'none'; form-action 'self'; base-uri 'none'`, plus `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY` and `Referrer-Policy: same-origin`. | `test_static_css_and_security_headers` (checks the CSP and frame headers) |
| NFR-SEC-02 | Everything shown in a page is HTML-escaped. Templates have no inline scripts or styles, so the CSP needs no exceptions. | `test_html_is_escaped` |
| NFR-SEC-03 | No API documentation endpoints (`/docs`, `/openapi.json`) are served by the web tier. | Untested |
| NFR-SEC-04 | The container image runs as a non-root user (uid 10001) with no build tools or pip. Container hardening is defined in the system repo's Compose stack (`shopstack/compose/`) and, from milestone 4, in this repo's Helm chart. | `shopstack/compose/README.md` verified behavior |
| NFR-REL-01 | API calls time out after `API_TIMEOUT_SECONDS` (default 3 s). | `test_api_failures_show_friendly_503` (timeout case) |
| NFR-REL-02 | Stateless: runs with a read-only root filesystem and any number of copies. | `shopstack/compose/README.md` (read-only filesystem verified) |
| NFR-REL-03 | On SIGTERM the service finishes in-flight requests (Uvicorn graceful shutdown, 20 s in the container image). | Container image settings |
| NFR-PORT-01 | Configuration only through environment variables or `*_FILE` files. No cloud SDK is needed to run. | By design |
| NFR-PERF-01 | **No performance targets for the lab** (decision Q7). | — |

## 6. Interfaces

| Interface | Where it's specified |
| --- | --- |
| Pages | Section 4.1 of this spec |
| API it consumes | [`contract/shopstack-api.openapi.json`](../contract/shopstack-api.openapi.json) (pinned copy) |
| Settings | Environment variables: see the README's Configuration section |
| Static files | `/static/styles.css` |

## 7. Out of scope

Out of scope for v1. These aren't bugs:

- sign-in, carts, ordering several products at once, payments
- an admin UI (products are managed through the API)
- JavaScript in the pages
- retries and caching of API answers (section 3)
- TLS and rate limiting (they belong at the ingress or gateway)

## 8. Open questions found while writing this spec

| # | Question | Current behavior | Suggested decision |
| --- | --- | --- | --- |
| Q1 | **Who may see an order?** | Anyone can open `/orders/{id}` or look up an email's history (same gap as the API's Q1). The email is also part of the history page's URL (`?email=`), so it lands in browser history and in the logs of any proxy in between. | **Decided Nov 21, 2026 (same as api Q1): keep for the lab, out of scope.** Sign-in may be considered later. If it comes, show only the signed-in shopper's orders and drop the email from URLs. |
| Q2 | **CSRF protection for the order form?** | None. Low risk today because there are no cookies or sessions, and the CSP restricts where forms may post (`form-action 'self'`). | Add CSRF tokens together with sign-in. |
| Q3 | **One product per order?** | The page orders one product at a time, while the API accepts up to 20 lines. | Keep it (no cart in v1). Add a cart only if a later milestone needs multi-line orders. |
| Q4 | **Should unexpected errors show an HTML page?** | A 500 is plain text "Internal error", unlike every other error, which is an HTML page with the request ID. | Show the normal error page with the request ID. |
| Q5 | **Could the startup log expose a secret?** | The startup log line includes the full `API_BASE_URL`. If the URL ever contained credentials, they would be logged. | State the rule "no credentials in `API_BASE_URL`", or mask the URL as the API does with `DATABASE_URL`. |
| Q6 | **Which currency?** | `$` is hard-coded in the price format. | **Decided Nov 21, 2026 (same as api Q6): single currency, USD.** The `$` format is correct. |
| Q7 | **What are the performance targets?** | None defined. | **Decided Nov 21, 2026 (same as api Q7): no performance targets for the lab.** |

## 9. Traceability

**Requirements without a test** (behavior exists, nothing checks it):

| Requirement | Missing test |
| --- | --- |
| PG-03 | "Buy now" is disabled for an out-of-stock product |
| PG-08 | An email the API rejects shows the form again with 400 |
| RES-03 | Unexpected error returns a generic 500 and logs the details |
| OPS-06 | Request log line contents, including no query string |
| NFR-SEC-01 | `nosniff` and `Referrer-Policy` headers (only the CSP and frame headers are checked) |
| NFR-SEC-03 | `/docs` and `/openapi.json` return 404 |

**Tests without a requirement:** none. Each of the 33 tests (27 test functions, some run with several inputs) maps to at least one requirement above.

## 10. Changing this spec

1. **Start with the spec.** Add or change requirements, with new IDs for new behavior. Never reuse an ID. Update the acceptance criteria and, if needed, section 8.
2. **For larger work** (a new feature or a milestone), add a folder `specs/<feature>/` with `plan.md` (technical approach) and `tasks.md` (small, checkable steps).
3. **Get the spec reviewed** before writing code. The pull request links the requirement IDs it implements.
4. **Every new requirement gets a test,** named in "Verified by". If the web tier needs a newer API contract, update the pin in the same pull request (CTR-04).
