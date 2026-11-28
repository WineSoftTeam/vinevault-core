"""Small dependency-free post-deployment check for Core and the UI."""

from __future__ import annotations

import argparse
import sys
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from urllib.parse import urljoin


def check_url(label: str, url: str, timeout: float) -> bool:
    target = url.rstrip("/") if label == "backend" else urljoin(url.rstrip("/") + "/", "")
    request = Request(target, headers={"User-Agent": "vinevault-smoke-check/1"})
    try:
        with urlopen(request, timeout=timeout) as response:
            status = response.status
    except HTTPError as exc:
        print(f"{label}: HTTP {exc.code} ({target})", file=sys.stderr)
        return False
    except URLError as exc:
        print(f"{label}: no responde ({exc.reason})", file=sys.stderr)
        return False
    except TimeoutError:
        print(f"{label}: timeout ({target})", file=sys.stderr)
        return False

    if status != 200:
        print(f"{label}: HTTP {status}, se esperaba 200 ({target})", file=sys.stderr)
        return False
    print(f"{label}: OK (HTTP 200)")
    return True


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--backend-url", required=True, help="Public Core URL")
    parser.add_argument("--frontend-url", help="Public Netlify URL")
    parser.add_argument("--timeout", type=float, default=15)
    args = parser.parse_args()

    backend_health = urljoin(args.backend_url.rstrip("/") + "/", "health")
    checks = [check_url("backend", backend_health, args.timeout)]
    if args.frontend_url:
        checks.append(check_url("frontend", args.frontend_url, args.timeout))
    return 0 if all(checks) else 1


if __name__ == "__main__":
    raise SystemExit(main())
