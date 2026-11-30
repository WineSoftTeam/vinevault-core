import pytest

from scripts.security_check import SIGNATURES, sensitive_file


@pytest.mark.parametrize('name', ['.env', '.env.production', 'backups/a.txt', 'a.sql.gz', 'a.dump', 'key.pem', 'credentials-test.json'])
def test_sensitive_paths_are_blocked(name):
    assert sensitive_file(name)


@pytest.mark.parametrize('name', ['.env.example', 'migrations/sql/schema.sql', 'app/main.py', 'package-lock.json'])
def test_safe_paths_are_allowed(name):
    assert not sensitive_file(name)


def test_high_confidence_tokens_and_private_keys_are_detected():
    for value in [b'gh' + b'p_' + b'a' * 36, b'AK' + b'IA' + b'A' * 16,
                  b'-----BEGIN ' + b'PRIVATE KEY-----']:
        assert any(pattern.search(value) for pattern in SIGNATURES)
    assert not any(pattern.search(b'GEMINI_API_KEY=') for pattern in SIGNATURES)
