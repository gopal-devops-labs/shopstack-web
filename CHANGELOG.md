# Changelog

All notable changes to shopstack-web. Format: [Keep a Changelog](https://keepachangelog.com/en/1.1.0/); versions follow [Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added
- Chart 0.5.0: an optional ServiceMonitor (`metrics.serviceMonitor.enabled`, `interval`, `labels`), so a Prometheus Operator scrapes `/metrics` on every web pod. In canary mode each series also carries the pod's revision (`rollouts_pod_template_hash`). Off by default; the default output is unchanged.
- Chart 0.5.0: canary `analysis` steps get three arguments from the chart (`service`, `namespace`, `canary-hash` = the new revision's pod template hash), so a platform AnalysisTemplate can measure only the canary pods. The shape of an `analysis` step is now checked by the values schema.
- Chart 0.4.0: in canary mode, going back to an older version (one of the last 2) skips the canary steps (`rollout.rollbackWindow`, Argo Rollouts `rollbackWindow`). Before, a rollback was treated as a new release and stopped at the first manual pause. Output without canary mode is unchanged.
- Chart 0.2.0: optional canary mode (`rollout.enabled`) renders an Argo Rollouts `Rollout`, with the canary steps in `rollout.steps`. Off by default; the default output is unchanged.

### Changed
- Chart 0.4.2: comments and README say exactly which releases skip the canary steps. Argo Rollouts treats a release as a rollback only when the target ReplicaSet is older than the stable one; releasing the newer version again after a rollback goes through the steps. No change to the pods.
- Chart 0.1.4: deploys web 1.1.1 by default (`appVersion`).

### Fixed
- Chart 0.4.1: the pod template no longer carries the `helm.sh/chart` label. It changed with every chart version, so any chart release restarted every pod, and in canary mode started a canary, even when the pods were unchanged. Upgrading to 0.4.1 restarts the pods once.
- Chart 0.3.0: settings are environment variables in the pod template instead of a shared ConfigMap. Before, a canary abort (or any rollback) could leave pods with the new settings: pods of the stable version started during the canary read the updated ConfigMap. The ConfigMap object is gone.

## [1.1.1] - 2026-12-17

Tested against shopstack-api contract 1.1.0 (unchanged).

### Added
- `compose.yaml`: this service's own local stack with the container hardening used on Kubernetes. It joins the shared `shopstack` Docker network and calls the API at `http://shopstack-api:8000` (override with `WEB_API_BASE_URL`). `make compose-up`, `compose-test`, `compose-down`.
- `docs/reference.md`: the detailed reference, moved out of the README.

### Changed
- The footer credit links to the lab's GitHub organization.
- README rewritten around what this repo delivers: image, chart, pinned contract, pipeline, operations.
- `make update-contract` defaults to the API release tag `v1.1.0` instead of a sibling checkout.
- Chart 0.1.3: comments only, no change to rendered objects.

## [1.1.0] - 2026-12-15

First release built and published by CI. Tested against shopstack-api contract 1.1.0.

### Added
- CI from the shared library `shopstack-ci` v1: lint, tests, dependency audit, secret scan, Dockerfile lint, image build and Trivy gate on every pull request; signed images with an SBOM attestation on `main` and on release tags (`release.yml`). Dependabot version updates.
- `Dockerfile` and `.dockerignore`: two-stage image on `python:3.13-slim-trixie`, non-root (uid 10001), Debian security updates applied, pip removed from the runtime image, OCI labels, build metadata (`APP_VERSION`, `GIT_SHA`, `BUILD_TIME`) shown by `/version`. Trivy found no fixable HIGH/CRITICAL vulnerabilities when this was added.
- `make image`, `make image-scan` (Trivy) and `make image-run`. `make image-run` serves on :8080 against an API on the host.
- `LICENSE`: MIT. Author, license (`license = "MIT"`) and license file declared in `pyproject.toml`.
- Footer credit: "ShopStack, a lab project by Gopal Sudarsanam", shown on every page.

### Changed
- Pinned shopstack-api contract 1.1.0 (`contract/shopstack-api.openapi.json`). Only the version number changed; the web tier doesn't send `PATCH`, so the API's new empty-update rule doesn't affect it. 33 tests pass against it.
- `Dockerfile`: the build metadata (`APP_VERSION`, `GIT_SHA`, `BUILD_TIME` and the OCI labels) is declared after the slow layers, so a rebuild with new metadata reuses the `apt-get upgrade` and virtual-environment layers (about 1 s instead of about 35 s). Image license label set to `MIT`.

## [1.0.0] - 2026-11-16

First release as its own repository (0.1.0 was part of a combined repository). Tested against shopstack-api contract 1.0.0.

### Changed
- Tests no longer import or run the API's code. They use an in-memory fake API, and every request and response is checked against the pinned API contract (`contract/shopstack-api.openapi.json`).

### Added
- Contract tests (`tests/test_web_contract.py`) and `make update-contract` / `scripts/update_api_contract.sh` to pin a new API contract version.
- Service-only `scripts/run_local.sh` and `scripts/smoke_test.py`.
