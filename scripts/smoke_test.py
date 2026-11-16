#!/usr/bin/env python3
"""Smoke test for a running ShopStack web tier (any platform).

Uses only the Python standard library, so it runs anywhere Python 3 does.

    python scripts/smoke_test.py --url http://localhost:8080

Read-only. Checks the web tier's own endpoints and that the home page renders
products, which needs a working API behind it. The full end-to-end check (web +
API + placing an order) lives in the shopstack system repo.
Exit code 0 = all checks passed, 1 = a check failed.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.request

RESULTS: list[tuple[bool, str]] = []


def request(url: str, timeout: float = 5.0) -> tuple[int, str]:
    req = urllib.request.Request(url)
    req.add_header("X-Request-ID", f"smoke-web-{int(time.time())}")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 - URL comes from the operator
            return resp.status, resp.read().decode()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode(errors="replace")


def check(name: str, ok: bool, detail: str = "") -> bool:
    RESULTS.append((ok, name))
    print(f"[{'PASS' if ok else 'FAIL'}] {name}{f'  ({detail})' if detail else ''}")
    return ok


def run(url: str, retries: int) -> None:
    for attempt in range(1, retries + 1):  # wait for the process right after a deploy
        try:
            if request(f"{url}/healthz")[0] == 200:
                break
        except OSError:
            pass
        if attempt < retries:
            time.sleep(3)
    try:
        status, _ = request(f"{url}/healthz")
        check("/healthz is 200", status == 200, f"got {status}")
        status, _ = request(f"{url}/readyz")
        check("/readyz is 200", status == 200, f"got {status}")
        status, body = request(f"{url}/version")
        version = json.loads(body) if status == 200 else {}
        check("/version", status == 200, f"{version.get('version')} {version.get('git_sha')}")
        status, body = request(f"{url}/metrics")
        check("/metrics exposes http_requests_total", status == 200 and "http_requests_total" in body)
        status, body = request(f"{url}/static/styles.css")
        check("static files are served", status == 200, f"got {status}")
        status, body = request(f"{url}/")
        detail = "API unreachable from the web tier?" if status == 503 else f"got {status}"
        check("home page renders products (needs the API)", status == 200 and "Products" in body, detail)
    except OSError as exc:
        check(f"web reachable at {url}", False, str(exc))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--url", default="http://localhost:8080", help="web base URL")
    parser.add_argument("--retries", type=int, default=10, help="wait for the process up to N x 3 seconds")
    args = parser.parse_args()
    run(args.url.rstrip("/"), args.retries)
    failed = [name for ok, name in RESULTS if not ok]
    print(f"\n{len(RESULTS) - len(failed)}/{len(RESULTS)} checks passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
