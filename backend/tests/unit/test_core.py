from pathlib import Path

from fastapi.testclient import TestClient

from app.core.config import Settings
from app.core.crypto import FieldCipher, hash_token, sign_csrf
from app.core.secrets import load_or_generate_secrets
from app.main import create_app


def test_settings_defaults_zero_secret_boot() -> None:
    s = Settings()
    assert s.APP_ENV == "local"
    assert s.LLM_INTENT_MODEL == ""
    assert s.SEED_DEMO is True


def test_secrets_generated_and_reused(tmp_path: Path) -> None:
    first = load_or_generate_secrets(tmp_path)
    second = load_or_generate_secrets(tmp_path)
    assert first.app_secret_key == second.app_secret_key
    assert first.field_encryption_key == second.field_encryption_key
    assert (tmp_path / "secrets" / "app_secret_key").exists()


def test_field_cipher_round_trip(tmp_path: Path) -> None:
    sec = load_or_generate_secrets(tmp_path)
    cipher = FieldCipher(sec.field_encryption_key)
    enc = cipher.encrypt("9876543210")
    assert enc is not None and enc != "9876543210"
    assert cipher.decrypt(enc) == "9876543210"
    assert hash_token("abc") != "abc"
    assert len(sign_csrf("tok", sec.app_secret_key)) == 64


def test_health_and_capabilities_headers(tmp_path: Path) -> None:
    app = create_app(Settings(DATA_DIR=tmp_path))
    with TestClient(app) as client:
        r = client.get("/api/v1/health")
        assert r.status_code == 200
        assert r.json()["status"] in ("ok", "degraded")  # DB not available in unit tests
        assert "X-Trace-Id" in r.headers

        caps = client.get("/api/v1/capabilities")
        assert caps.status_code == 200
        body = caps.json()
        assert body["llm"]["configured"] is False
