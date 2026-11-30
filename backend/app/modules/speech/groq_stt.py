"""Groq Whisper speech-to-text adapter."""

from __future__ import annotations

import time
from dataclasses import dataclass

from groq import Groq

from app.core.config import Settings


class GroqSTTError(Exception):
    """Groq returned no usable transcript."""


@dataclass(frozen=True)
class TranscriptResult:
    """Transcript text and optional metadata returned by the speech provider."""

    text: str
    confidence: float | None
    language_code: str | None
    latency_ms: int


class GroqSTTClient:
    """Transcribe audio with Groq's Whisper API."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        key = settings.GROQ_API_KEY.get_secret_value().strip()
        self._client = (
            Groq(api_key=key, timeout=settings.GROQ_STT_TIMEOUT_S, max_retries=0) if key else None
        )

    @property
    def is_configured(self) -> bool:
        """Return whether both the Groq key and transcription model are set."""
        return self._client is not None and bool(self._settings.GROQ_STT_MODEL.strip())

    def transcribe(self, audio_bytes: bytes, mime_type: str) -> TranscriptResult:
        """Transcribe an audio upload without retaining it locally."""
        if not self.is_configured or self._client is None:
            raise GroqSTTError("Groq transcription is not configured.")
        extensions = {
            "audio/wav": "wav", "audio/x-wav": "wav", "audio/mpeg": "mp3",
            "audio/mp4": "m4a", "audio/ogg": "ogg", "audio/webm": "webm",
            "video/webm": "webm", "application/octet-stream": "wav",
        }
        extension = extensions.get(mime_type)
        if extension is None:
            raise GroqSTTError("Unsupported audio type. Use WAV, MP3, M4A, OGG, or WEBM.")
        started = time.perf_counter()
        response = self._client.audio.transcriptions.create(
            model=self._settings.GROQ_STT_MODEL,
            file=(f"recording.{extension}", audio_bytes, mime_type),
            response_format="verbose_json",
        )
        transcript = response.text.strip()
        if not transcript:
            raise GroqSTTError("Groq returned an empty transcript.")
        return TranscriptResult(
            text=transcript,
            confidence=None,
            language_code=getattr(response, "language", None),
            latency_ms=max(1, int((time.perf_counter() - started) * 1000)),
        )
