"""Small dependency-free post-deployment check for Core and the UI."""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from urllib.parse import urljoin, urlsplit


def validate_health(payload, expected_environment=None, expected_revision=None):
    if not isinstance(payload, dict) or payload.get('status') != 'ok':
        raise ValueError('health status is not ok')
    if payload.get('checks', {}).get('database') != 'ok':
        raise ValueError('database check is not ok')
    if expected_environment and payload.get('environment') != expected_environment:
        raise ValueError('unexpected deployment environment')
    if expected_revision and payload.get('revision') != expected_revision.lower():
        raise ValueError('unexpected deployment revision')


def check_url(label: str, url: str, timeout: float, expected_environment=None, expected_revision=None) -> bool:
    target = url.rstrip("/") if label == "backend" else urljoin(url.rstrip("/") + "/", "")
    request = Request(target, headers={"User-Agent": "vinevault-smoke-check/1"})
    try:
        with urlopen(request, timeout=timeout) as response:
            status = response.status
            if label == 'backend' and status == 200:
                validate_health(json.loads(response.read(65537)), expected_environment, expected_revision)
    except HTTPError as exc:
        print(f"{label}: HTTP {exc.code} ({target})", file=sys.stderr)
        return False
    except URLError as exc:
        print(f"{label}: connection failed", file=sys.stderr)
        return False
    except TimeoutError:
        print(f"{label}: timeout ({target})", file=sys.stderr)
        return False
    except (ValueError, TypeError, AttributeError):
        print(f'{label}: invalid health contract or deployment mismatch', file=sys.stderr)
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
    parser.add_argument('--expected-environment', default=os.environ.get('EXPECTED_ENVIRONMENT') or None,
                        choices=['development', 'test', 'staging', 'production'])
    parser.add_argument('--expected-revision', default=os.environ.get('EXPECTED_REVISION') or None)
    args = parser.parse_args()
    for url in (args.backend_url, args.frontend_url):
        if url:
            try:
                parsed = urlsplit(url)
                valid = parsed.scheme in {'https', 'http'} and parsed.hostname and not (
                    parsed.username or parsed.password or parsed.query or parsed.fragment)
            except ValueError:
                valid = False
            if not valid:
                parser.error('URLs must use HTTP(S), without credentials, query or fragment')
    if args.expected_revision and not re.fullmatch(r'[0-9a-fA-F]{40}', args.expected_revision):
        parser.error('expected revision must be a full 40-character commit SHA')

    backend_health = urljoin(args.backend_url.rstrip("/") + "/", "health")
    checks = [check_url("backend", backend_health, args.timeout, args.expected_environment, args.expected_revision)]
    if args.frontend_url:
        checks.append(check_url("frontend", args.frontend_url, args.timeout))
    return 0 if all(checks) else 1


if __name__ == "__main__":
    raise SystemExit(main())
