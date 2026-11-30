"""Speech transcription API: POST /firms/{firm_id}/transcribe."""

from __future__ import annotations

import asyncio
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, UploadFile, status
from groq import APIConnectionError, APIError, APIStatusError
from pydantic import ValidationError

from app.core.logging import get_logger
from app.modules.auth.api import get_current_principal
from app.modules.auth.schemas import Principal
from app.modules.speech.groq_stt import GroqSTTClient, GroqSTTError

router = APIRouter(prefix="/api/v1/firms/{firm_id}", tags=["speech"])
log = get_logger(__name__)


@router.post("/transcribe")
async def transcribe_audio(
    firm_id: UUID,
    request: Request,
    file: UploadFile,
    principal: Principal = Depends(get_current_principal),
) -> dict[str, object]:
    """Transcribe uploaded audio (WAV/OGG/WEBM) with Groq Whisper.

    Returns transcript text with nullable confidence and language metadata.
    Max audio size controlled by STT_MAX_AUDIO_BYTES setting.
    """
    c = request.app.state.container
    settings = c.settings

    if not file.content_type or not any(
        file.content_type.startswith(t)
        for t in ("audio/", "video/webm", "application/octet-stream")
    ):
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail="Expected an audio file (WAV, OGG, WEBM, etc.).",
        )

    audio_bytes = await file.read()
    if len(audio_bytes) > settings.STT_MAX_AUDIO_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"Audio exceeds {settings.STT_MAX_AUDIO_BYTES} bytes.",
        )
    if not audio_bytes:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Empty audio file.")

    client = GroqSTTClient(settings)
    if not client.is_configured:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Groq transcription is not configured. Set GROQ_API_KEY.",
        )

    mime = file.content_type.split(";", 1)[0] if file.content_type else "audio/wav"
    try:
        result = await asyncio.to_thread(client.transcribe, audio_bytes, mime)
    except APIStatusError as exc:
        log.warning("groq_stt.api_error", status_code=exc.status_code)
        if exc.status_code == 429:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Groq transcription rate limit reached. Wait and retry.",
            ) from exc
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Groq transcription failed. Check the API key, model, and API access.",
        ) from exc
    except (APIError, APIConnectionError) as exc:
        log.warning("groq_stt.api_error", error_type=type(exc).__name__)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Groq transcription failed. Check the API key, model, and API access.",
        ) from exc
    except ValidationError as exc:
        log.error("groq_stt.schema_error", error_type=type(exc).__name__)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=(
                "Groq transcription request or response was invalid. Check the model configuration."
            ),
        ) from exc
    except GroqSTTError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
        ) from exc

    return {
        "text": result.text,
        "confidence": result.confidence,
        "language_code": result.language_code,
        "latency_ms": result.latency_ms,
    }
