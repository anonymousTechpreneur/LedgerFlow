"""Speech transcription API: POST /firms/{firm_id}/transcribe."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, UploadFile, status

from app.modules.auth.api import get_current_principal
from app.modules.auth.schemas import Principal
from app.modules.speech.google_stt import GoogleSTTClient

router = APIRouter(prefix="/api/v1/firms/{firm_id}", tags=["speech"])


@router.post("/transcribe")
async def transcribe_audio(
    firm_id: UUID,
    request: Request,
    file: UploadFile,
    principal: Principal = Depends(get_current_principal),
) -> dict[str, object]:
    """Transcribe uploaded audio (WAV/OGG/WEBM) via Google STT.

    Returns ``{text, confidence, language_code, latency_ms}`` or raises 503.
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

    client = GoogleSTTClient(settings)
    if not client.is_configured:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Google STT not configured. Set GOOGLE_STT_PROJECT_ID and GOOGLE_APPLICATION_CREDENTIALS.",
        )

    mime = file.content_type or "audio/wav"
    result = client.transcribe(audio_bytes, mime_type=mime)
    if result is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Speech recognition failed. Try again or type your input.",
        )

    if result.confidence < settings.STT_MIN_CONFIDENCE:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "LOW_CONFIDENCE",
                "text": result.text,
                "confidence": result.confidence,
                "message": "Confidence too low. Please speak clearly or type your input.",
            },
        )

    return {
        "text": result.text,
        "confidence": result.confidence,
        "language_code": result.language_code,
        "latency_ms": result.latency_ms,
    }
