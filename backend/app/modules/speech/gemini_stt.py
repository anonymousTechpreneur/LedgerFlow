"""Gemini AI Studio speech-to-text adapter."""

from __future__ import annotations

import time
from dataclasses import dataclass
from io import BytesIO

from google import genai
from google.genai import errors

from app.core.config import Settings
from app.core.logging import get_logger

log = get_logger(__name__)


class GeminiSTTError(Exception):
    """Gemini returned no usable transcript."""


@dataclass(frozen=True)
class TranscriptResult:
    """Transcript text and optional metadata returned by the speech provider."""

    text: str
    confidence: float | None
    language_code: str | None
    latency_ms: int


class GeminiSTTClient:
    """Transcribe audio files with the Gemini Interactions API."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        api_key = settings.GEMINI_API_KEY.get_secret_value().strip()
        self._client = (
            genai.Client(
                api_key=api_key,
                http_options={"api_version": "v1beta"},
            )
            if api_key
            else None
        )

    @property
    def is_configured(self) -> bool:
        """Return whether both the Gemini API key and transcription model are set."""
        return self._client is not None and bool(self._settings.GEMINI_STT_MODEL.strip())

    def transcribe(self, audio_bytes: bytes, mime_type: str) -> TranscriptResult:
        """Upload audio for transcription and delete the temporary file afterward."""
        if not self.is_configured or self._client is None:
            raise GeminiSTTError("Gemini transcription is not configured.")

        transcription_config: dict[str, object] = {}
        languages = self._settings.gemini_stt_language_list
        if languages:
            transcription_config["language_codes"] = languages

        started = time.perf_counter()
        audio_file = self._client.files.upload(
            file=BytesIO(audio_bytes),
            config={"mime_type": mime_type},
        )
        if not audio_file.name:
            log.warning("gemini_stt.upload_missing_file_name")
            raise GeminiSTTError("Gemini file upload returned no file name.")

        try:
            if not audio_file.uri:
                raise GeminiSTTError("Gemini file upload returned no audio URI.")

            response = self._client.interactions.create(
                model=self._settings.GEMINI_STT_MODEL,
                input=[
                    {
                        "type": "audio",
                        "uri": audio_file.uri,
                        "mime_type": audio_file.mime_type or mime_type,
                    }
                ],
                generation_config={"transcription_config": transcription_config},
                timeout=self._settings.GEMINI_STT_TIMEOUT_S,
            )
            transcript = (response.output_text or "").strip()
            if not transcript:
                raise GeminiSTTError("Gemini returned an empty transcript.")

            return TranscriptResult(
                text=transcript,
                confidence=None,
                language_code=None,
                latency_ms=max(1, int((time.perf_counter() - started) * 1000)),
            )
        finally:
            try:
                self._client.files.delete(name=audio_file.name)
            except errors.APIError as exc:
                log.warning("gemini_stt.file_cleanup_error", status_code=exc.code)
