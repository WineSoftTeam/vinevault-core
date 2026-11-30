import pytest
from pydantic import ValidationError

from app.core.config import Settings


def test_production_normalization_and_process_environment_precedence(monkeypatch, tmp_path):
    dotenv = tmp_path / ".env"
    dotenv.write_text("ENVIRONMENT=development\nGEMINI_ENABLED=true\n")
    monkeypatch.setenv("ENVIRONMENT", " Production ")
    monkeypatch.setenv("SECRET_KEY", "synthetic-test-key-" * 3)
    monkeypatch.setenv("GEMINI_API_KEY", "")
    value = Settings(_env_file=dotenv)
    assert value.ENVIRONMENT == "production"
    assert value.gemini_configuration_status == "not_configured"


@pytest.mark.parametrize("secret", ["", "short", "tu_clave_secreta_muy_segura_aqui"])
def test_production_never_accepts_insecure_jwt_secret(secret):
    with pytest.raises(ValidationError):
        Settings(_env_file=None, ENVIRONMENT="production", SECRET_KEY=secret)


def test_environment_typos_and_arbitrary_revision_are_not_reported_as_production():
    with pytest.raises(ValidationError):
        Settings(_env_file=None, ENVIRONMENT="prodution")
    assert Settings(_env_file=None, RENDER_GIT_COMMIT="not-a-commit").deployment_revision is None


def test_disabling_gemini_prevents_clients_even_with_a_key(monkeypatch):
    from app.core.config import settings
    from app.inventory_intelligence.domain.services.gemini_service import AnalysisUnavailableError
    from app.inventory_intelligence.infrastructure.gemini.gemini_client import GeminiClientImpl
    from app.inventory_intelligence.infrastructure.gemini.wine_autocomplete_client import GeminiWineAutocompleteClient

    monkeypatch.setattr(settings, "GEMINI_ENABLED", False)
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "synthetic-test-key")
    with pytest.raises(AnalysisUnavailableError):
        GeminiClientImpl()._create_client()
    with pytest.raises(RuntimeError, match="not configured"):
        GeminiWineAutocompleteClient()._create_client()
