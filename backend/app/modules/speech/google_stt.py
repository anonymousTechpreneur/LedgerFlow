"""Google Cloud Speech-to-Text v2 adapter (REST, not streaming).

Uses the Google Cloud STT REST API with chirp_2 model for Hindi/English.
No gRPC dependency — pure httpx calls so we stay lightweight.
Gracefully returns None when GOOGLE_APPLICATION_CREDENTIALS is not set.
"""

from __future__ import annotations

import base64
import json
import time
from pathlib import Path
from typing import Any

import httpx

from app.core.config import Settings
from app.core.logging import get_logger

log = get_logger(__name__)

_TOKEN_URL = "https://oauth2.googleapis.com/token"
_SCOPE = "https://www.googleapis.com/auth/cloud-platform"


class TranscriptResult:
    """STT result container."""

    def __init__(self, text: str, confidence: float, language_code: str, latency_ms: int) -> None:
        self.text = text
        self.confidence = confidence
        self.language_code = language_code
        self.latency_ms = latency_ms


def _load_service_account_key(credentials_path: str) -> dict[str, Any] | None:
    """Load service account JSON from path or return None if not set."""
    if not credentials_path.strip():
        return None
    p = Path(credentials_path.strip())
    if not p.exists():
        log.warning("google_stt.credentials_missing", path=str(p))
        return None
    try:
        return json.loads(p.read_text())
    except Exception as exc:
        log.warning("google_stt.credentials_parse_error", error=str(exc))
        return None


def _get_access_token(sa_key: dict[str, Any], timeout: float = 10.0) -> str:
    """Exchange service account key for a short-lived Bearer token."""
    import jwt as _jwt  # pyjwt; optional dep

    now = int(time.time())
    claim = {
        "iss": sa_key["client_email"],
        "scope": _SCOPE,
        "aud": _TOKEN_URL,
        "exp": now + 3600,
        "iat": now,
    }
    signed = _jwt.encode(claim, sa_key["private_key"], algorithm="RS256")
    resp = httpx.post(
        _TOKEN_URL,
        data={"grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer", "assertion": signed},
        timeout=timeout,
    )
    resp.raise_for_status()
    return resp.json()["access_token"]  # type: ignore[index]


class GoogleSTTClient:
    """Thin wrapper around Google STT v2 Recognize REST endpoint.

    Raises nothing — returns None on any error so the caller can degrade gracefully.
    """

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._sa_key = _load_service_account_key(settings.GOOGLE_APPLICATION_CREDENTIALS)

    @property
    def is_configured(self) -> bool:
        """True when credentials and project are set."""
        return self._sa_key is not None and bool(self._settings.GOOGLE_STT_PROJECT_ID.strip())

    def transcribe(self, audio_bytes: bytes, mime_type: str = "audio/wav") -> TranscriptResult | None:
        """Send audio to Google STT and return the best transcript, or None."""
        if not self.is_configured:
            log.debug("google_stt.not_configured")
            return None

        try:
            token = _get_access_token(self._sa_key, timeout=self._settings.LLM_TIMEOUT_S)  # type: ignore[arg-type]
        except Exception as exc:
            log.warning("google_stt.token_error", error=str(exc))
            return None

        project = self._settings.GOOGLE_STT_PROJECT_ID.strip()
        location = self._settings.GOOGLE_STT_LOCATION.strip() or "global"
        recognizer = f"projects/{project}/locations/{location}/recognizers/_"
        url = f"https://speech.googleapis.com/v2/{recognizer}:recognize"

        audio_b64 = base64.b64encode(audio_bytes).decode()
        payload = {
            "config": {
                "autoDecodingConfig": {},
                "model": self._settings.GOOGLE_STT_MODEL or "chirp_2",
                "languageCodes": self._settings.google_stt_language_list,
                "features": {"enableAutomaticPunctuation": True},
            },
            "content": audio_b64,
        }

        t0 = time.perf_counter()
        try:
            resp = httpx.post(
                url,
                json=payload,
                headers={"Authorization": f"Bearer {token}"},
                timeout=self._settings.LLM_TIMEOUT_S,
            )
            resp.raise_for_status()
        except Exception as exc:
            log.warning("google_stt.request_error", error=str(exc))
            return None

        latency_ms = int((time.perf_counter() - t0) * 1000)
        data = resp.json()
        results = data.get("results") or []
        if not results:
            log.debug("google_stt.empty_result")
            return None

        best = results[0]
        alternatives = best.get("alternatives") or []
        if not alternatives:
            return None

        alt = alternatives[0]
        transcript = alt.get("transcript", "").strip()
        confidence = float(alt.get("confidence", 0.0))
        lang = best.get("languageCode", self._settings.GOOGLE_STT_LANGUAGES.split(",")[0])

        log.info("google_stt.transcribed", latency_ms=latency_ms, confidence=confidence, lang=lang)
        return TranscriptResult(text=transcript, confidence=confidence, language_code=lang, latency_ms=latency_ms)
