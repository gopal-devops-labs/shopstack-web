# Changelog

All notable changes to shopstack-web. Format: [Keep a Changelog](https://keepachangelog.com/en/1.1.0/); versions follow [Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added
- `LICENSE`: all rights reserved (published for viewing as a portfolio). Author and license file declared in `pyproject.toml`.
- Footer credit: "ShopStack, a lab project by Gopal Sudarsanam", shown on every page.

## [1.0.0] - 2026-11-16

First release as its own repository. Before this, the web tier lived in `services/web` of the `shopstack` repo (version 0.1.0). Tested against shopstack-api contract 1.0.0.

### Changed
- Tests no longer import or run the API's code. They use an in-memory fake API, and every request and response is checked against the pinned API contract (`contract/shopstack-api.openapi.json`).

### Added
- Contract tests (`tests/test_web_contract.py`) and `make update-contract` / `scripts/update_api_contract.sh` to pin a new API contract version.
- Service-only `scripts/run_local.sh` and `scripts/smoke_test.py`.
