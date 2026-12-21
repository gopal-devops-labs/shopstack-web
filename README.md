# shopstack-web

[![ci](https://github.com/gopal-devops-labs/shopstack-web/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/gopal-devops-labs/shopstack-web/actions/workflows/ci.yml?query=branch%3Amain) [![release](https://github.com/gopal-devops-labs/shopstack-web/actions/workflows/release.yml/badge.svg)](https://github.com/gopal-devops-labs/shopstack-web/actions/workflows/release.yml)

The web tier of ShopStack, a small three-tier store (web → API → PostgreSQL) used as the workload for DevOps, DevSecOps and platform-engineering labs. It renders HTML on the server and gets all its data from the API over HTTP. It has no database access and no secrets.

This repo shows one service team shipping a stateless front end the enterprise way: a hardened image built once and signed, an SBOM, a Helm chart that passes Pod Security `restricted`, and tests that hold the team to the API's published contract without needing the API.

> **About this project:** a personal lab project by Gopal Sudarsanam, built with AI pair-programming (Claude Code). I made the architecture and platform decisions, and I review, test and run every change myself.

## What this repo delivers

| Artifact | Where | Controls |
| --- | --- | --- |
| Container image | `ghcr.io/gopal-devops-labs/shopstack-web:X.Y.Z` | Non-root (uid 10001), no pip or build tools, OS patches at build time, Trivy gate, SBOM attestation, keyless cosign signature. No `latest` tag. |
| Helm chart | `oci://ghcr.io/gopal-devops-labs/charts/shopstack-web` | Pod Security `restricted`, read-only root filesystem, NetworkPolicy (out to the API only), PodDisruptionBudget, HPA, `helm test`. Signed; a version is never overwritten. |
| Pinned API contract | [`contract/shopstack-api.openapi.json`](contract/shopstack-api.openapi.json) | Copied from an API release; every request the web tier sends, and every answer its fake API gives in tests, is checked against it. |
| Local stack | [`compose.yaml`](compose.yaml) | Same hardening as Kubernetes; joins the shared `shopstack` network to reach the API. |

## Run it locally

Needs Docker with Compose v2 (Colima or Docker Desktop), `make` and `python3`.

```bash
git clone https://github.com/gopal-devops-labs/shopstack-web.git && cd shopstack-web
make compose-test     # build the image, start the web tier, run the smoke test
```

- Store: <http://localhost:8080>. It calls the API at `http://shopstack-api:8000` on the shared Docker network `shopstack`. Start the API's own Compose stack to see products; without it, pages show a friendly "temporarily unavailable" message and the probes stay healthy, by design.
- Probes and telemetry: `/healthz`, `/readyz`, `/version`, `/metrics`
- `make compose-logs`, `make compose-down`
- Use the published image instead of building: `WEB_IMAGE=ghcr.io/gopal-devops-labs/shopstack-web:1.1.1 make compose-up`

Without containers (Python 3.12+): `make setup`, `make test` (no API or database needed), `make run`.

## Delivery pipeline

Built from the shared reusable workflows in `gopal-devops-labs/shopstack-ci`, pinned to `@v1`. Third-party actions are pinned by commit SHA, and every job gets the least-privilege token it needs (`contents: read` by default; `packages: write` and `id-token: write` only where it publishes and signs).

| When | What runs |
| --- | --- |
| Every pull request | ruff, pip-audit, pytest with every API call checked against the pinned contract, gitleaks (full history), actionlint, ShellCheck, hadolint, **one** image build, Trivy gate (fixable HIGH/CRITICAL; fixable findings of every severity also go to GitHub code scanning). Chart: lint, render, kubeconform, Trivy misconfiguration gate, and a failure if the chart changed without a version bump. |
| Push to `main` | Push `sha-<7>`, attach a signed SPDX SBOM, sign with cosign (keyless, GitHub OIDC). Publish and sign a new chart version. |
| Tag `vX.Y.Z` | Refuse a tag that doesn't match the code; publish `X.Y.Z` and `X.Y`, sign, attest, and create the GitHub Release with the SBOM. |

The image has no smoke test in CI because it needs a running API; the smoke test runs against each environment after deploy.

**Verify before you deploy.** The signing identity is the shared workflow, not this repo, so only the platform's image job can produce a trusted signature:

```bash
IMAGE=ghcr.io/gopal-devops-labs/shopstack-web
DIGEST=$(docker buildx imagetools inspect $IMAGE:1.1.1 --format '{{json .Manifest.Digest}}' | tr -d '"')
cosign verify $IMAGE@$DIGEST \
  --certificate-identity-regexp '^https://github.com/gopal-devops-labs/shopstack-ci/\.github/workflows/container-image\.yml@' \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com
```

Releasing: raise the version in `pyproject.toml` and `shopstack_web/__init__.py`, update [CHANGELOG.md](CHANGELOG.md) (including which API contract the release was tested against), merge, then push the tag `vX.Y.Z`.

## Deploy on Kubernetes

```bash
helm upgrade --install shopstack-web oci://ghcr.io/gopal-devops-labs/charts/shopstack-web --version 0.4.2 \
  --namespace shopstack --values my-environment.yaml --wait --rollback-on-failure
```

The platform provides the namespace (Pod Security `restricted`) and the API, deployed first. Every value, and how to verify the chart's signature: [chart/README.md](chart/README.md).

## Operating it

| Concern | How |
| --- | --- |
| Health | `/healthz` (liveness), `/readyz` (deliberately ignores the API, so an API outage doesn't pull every web pod out of the load balancer) |
| Dependency | API calls have a timeout; failures show a friendly 503 page with a support reference. `shopstack_web_api_calls_total{outcome}` separates `timeout`, `unreachable` and `server_error` |
| Telemetry | JSON logs; request IDs forwarded to the API so one ID ties both tiers' logs together; Prometheus metrics; OpenTelemetry traces propagated to the API |
| Releases | Stateless: no release step, no writable disk, any number of copies. The footer shows which web and API versions answered, so canary and blue/green splits are visible |
| Feature flag | `FEATURE_PROMO_BANNER` for canary and A/B demos |

Every setting, how the contract checks work, the image details and troubleshooting: [docs/reference.md](docs/reference.md).

## Design decisions

- **Depend on the API's published contract, not its code.** The pinned copy is updated with `make update-contract API_CONTRACT=vX.Y.Z`; failing tests mean this release isn't compatible with that API.
- **A contract-checked fake API in tests, not the real one.** Whole user journeys run in about a second, and a trial rename of a field in the contract failed 11 tests: the warning arrives before an incompatible API reaches an environment.
- **Readiness ignores the API**, and the API client has no retries: retries belong in one layer (client, gateway or service mesh).

## License

Shared as is under the [MIT license](LICENSE): fork it and use it freely. It isn't maintained for outside contributions, so issues and pull requests are turned off.
