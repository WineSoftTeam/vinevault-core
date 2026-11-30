import io
import json
from unittest.mock import patch

import pytest

from scripts.smoke_check import check_url, main, validate_health


def health():
    return {'status': 'ok', 'environment': 'production', 'revision': 'a' * 40,
            'checks': {'database': 'ok'}}


def test_expected_release_matches():
    validate_health(health(), 'production', 'A' * 40)


@pytest.mark.parametrize('payload,environment,revision', [
    (health(), 'staging', None), (health(), None, 'b' * 40),
    ({**health(), 'revision': None}, None, 'a' * 40),
    ({**health(), 'status': 'degraded'}, None, None),
    ({**health(), 'checks': {'database': 'error'}}, None, None),
    ({}, None, None), ([], None, None),
])
def test_wrong_release_or_database_is_rejected(payload, environment, revision):
    with pytest.raises(ValueError):
        validate_health(payload, environment, revision)


@pytest.mark.parametrize('body,expected', [(json.dumps(health()).encode(), True), (b'<html>', False)])
def test_http_200_is_not_sufficient(body, expected):
    response = io.BytesIO(body)
    response.status = 200
    with patch('scripts.smoke_check.urlopen', return_value=response):
        assert check_url('backend', 'https://core.example/health', 1, 'production', 'a' * 40) is expected


def test_cli_environment_defaults(monkeypatch):
    monkeypatch.setenv('EXPECTED_ENVIRONMENT', 'production')
    monkeypatch.setenv('EXPECTED_REVISION', 'a' * 40)
    monkeypatch.setattr('sys.argv', ['smoke', '--backend-url', 'https://core.example'])
    with patch('scripts.smoke_check.check_url', return_value=True) as check:
        assert main() == 0
        check.assert_called_once_with('backend', 'https://core.example/health', 15, 'production', 'a' * 40)
