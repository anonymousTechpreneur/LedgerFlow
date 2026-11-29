from __future__ import annotations

from io import BytesIO
from types import SimpleNamespace

import pytest
from pydantic import SecretStr

from app.core.config import Settings
from app.modules.speech import gemini_stt


def test_transcribe_uses_gemini_interactions_with_file_upload(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, object] = {}
    audio_file = SimpleNamespace(
        name="files/test-audio",
        uri="https://generativelanguage.googleapis.com/v1beta/files/test-audio",
        mime_type="audio/webm",
    )

    class FakeFiles:
        def upload(self, *, file: BytesIO, config: dict[str, str]) -> SimpleNamespace:
            captured["uploaded_audio"] = file.read()
            captured["upload_config"] = config
            return audio_file

        def delete(self, *, name: str) -> None:
            captured["deleted_file_name"] = name

    class FakeInteractions:
        def create(self, **kwargs: object) -> SimpleNamespace:
            captured.update(kwargs)
            return SimpleNamespace(output_text="Ramesh ne do kilo chawal liye")

    def fake_client(**kwargs: object) -> SimpleNamespace:
        captured["client_config"] = kwargs
        return SimpleNamespace(interactions=FakeInteractions(), files=FakeFiles())

    monkeypatch.setattr(gemini_stt.genai, "Client", fake_client)
    settings = Settings(
        GEMINI_API_KEY=SecretStr("test-key"),
        GEMINI_STT_MODEL="gemini-3.5-transcribe",
        GEMINI_STT_LANGUAGES="hi-IN,en-IN",
        GEMINI_STT_TIMEOUT_S=45,
    )

    result = gemini_stt.GeminiSTTClient(settings).transcribe(b"sample audio", "audio/webm")

    assert result.text == "Ramesh ne do kilo chawal liye"
    assert result.confidence is None
    assert result.language_code is None
    assert captured["uploaded_audio"] == b"sample audio"
    assert captured["upload_config"] == {"mime_type": "audio/webm"}
    assert captured["model"] == "gemini-3.5-transcribe"
    assert captured["input"] == [
        {
            "type": "audio",
            "uri": audio_file.uri,
            "mime_type": "audio/webm",
        }
    ]
    assert captured["generation_config"] == {
        "transcription_config": {"language_codes": ["hi-IN", "en-IN"]}
    }
    assert captured["timeout"] == 45
    assert captured["deleted_file_name"] == "files/test-audio"
    assert captured["client_config"] == {
        "api_key": "test-key",
        "http_options": {"api_version": "v1beta"},
    }


def test_transcribe_rejects_empty_model_output(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, str] = {}
    audio_file = SimpleNamespace(
        name="files/test-audio",
        uri="https://generativelanguage.googleapis.com/v1beta/files/test-audio",
        mime_type="audio/webm",
    )

    class FakeFiles:
        def upload(self, **kwargs: object) -> SimpleNamespace:
            return audio_file

        def delete(self, *, name: str) -> None:
            captured["deleted_file_name"] = name

    class FakeInteractions:
        def create(self, **kwargs: object) -> SimpleNamespace:
            return SimpleNamespace(output_text="  ")

    monkeypatch.setattr(
        gemini_stt.genai,
        "Client",
        lambda **kwargs: SimpleNamespace(
            interactions=FakeInteractions(),
            files=FakeFiles(),
        ),
    )
    settings = Settings(GEMINI_API_KEY=SecretStr("test-key"))

    with pytest.raises(gemini_stt.GeminiSTTError, match="empty transcript"):
        gemini_stt.GeminiSTTClient(settings).transcribe(b"sample audio", "audio/webm")
    assert captured["deleted_file_name"] == "files/test-audio"


def test_transcribe_cleans_up_upload_without_uri(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, str] = {}
    audio_file = SimpleNamespace(name="files/test-audio", uri=None, mime_type=None)

    class FakeFiles:
        def upload(self, **kwargs: object) -> SimpleNamespace:
            return audio_file

        def delete(self, *, name: str) -> None:
            captured["deleted_file_name"] = name

    monkeypatch.setattr(
        gemini_stt.genai,
        "Client",
        lambda **kwargs: SimpleNamespace(
            interactions=SimpleNamespace(),
            files=FakeFiles(),
        ),
    )
    settings = Settings(GEMINI_API_KEY=SecretStr("test-key"))

    with pytest.raises(gemini_stt.GeminiSTTError, match="no audio URI"):
        gemini_stt.GeminiSTTClient(settings).transcribe(b"sample audio", "audio/webm")
    assert captured["deleted_file_name"] == "files/test-audio"
