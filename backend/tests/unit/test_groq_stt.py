from types import SimpleNamespace

import pytest
from pydantic import SecretStr

from app.core.config import Settings
from app.modules.speech import groq_stt


def test_transcribe_sends_audio_to_groq(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, object] = {}

    def create(**kwargs: object) -> SimpleNamespace:
        captured.update(kwargs)
        return SimpleNamespace(text="Ramesh ne do kilo chawal liye", language="hindi")

    def client(**kwargs: object) -> SimpleNamespace:
        captured["client"] = kwargs
        return SimpleNamespace(audio=SimpleNamespace(transcriptions=SimpleNamespace(create=create)))

    monkeypatch.setattr(groq_stt, "Groq", client)
    settings = Settings(
        _env_file=None, GROQ_API_KEY=SecretStr("test-key"),
        GROQ_STT_MODEL="whisper-large-v3-turbo", GROQ_STT_TIMEOUT_S=45,
    )
    result = groq_stt.GroqSTTClient(settings).transcribe(b"sample audio", "audio/webm")

    assert result.text == "Ramesh ne do kilo chawal liye"
    assert result.language_code == "hindi"
    assert captured["file"] == ("recording.webm", b"sample audio", "audio/webm")
    assert captured["model"] == "whisper-large-v3-turbo"
    assert captured["response_format"] == "verbose_json"
    assert captured["client"] == {"api_key": "test-key", "timeout": 45, "max_retries": 0}


def test_transcribe_rejects_empty_response_and_unsupported_audio(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        groq_stt, "Groq",
        lambda **_kwargs: SimpleNamespace(audio=SimpleNamespace(
            transcriptions=SimpleNamespace(create=lambda **_kwargs: SimpleNamespace(text="  ")),
        )),
    )
    client = groq_stt.GroqSTTClient(Settings(_env_file=None, GROQ_API_KEY=SecretStr("test-key")))
    with pytest.raises(groq_stt.GroqSTTError, match="empty transcript"):
        client.transcribe(b"audio", "audio/wav")
    with pytest.raises(groq_stt.GroqSTTError, match="Unsupported audio"):
        client.transcribe(b"audio", "audio/unknown")


def test_transcribe_requires_key() -> None:
    client = groq_stt.GroqSTTClient(Settings(_env_file=None))
    assert not client.is_configured
    with pytest.raises(groq_stt.GroqSTTError, match="not configured"):
        client.transcribe(b"audio", "audio/wav")
