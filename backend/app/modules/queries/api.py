"""Query API: template queries and optional freeform SQL agent."""

from __future__ import annotations

import json
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel

from app.modules.auth.api import get_current_principal
from app.modules.auth.schemas import Principal
from app.modules.queries.schemas import QueryResult
from app.modules.queries.template_service import TEMPLATES

router = APIRouter(prefix="/api/v1/firms/{firm_id}", tags=["queries"])


class FreeformRequest(BaseModel):
    question: str


@router.get("/query", response_model=QueryResult)
def run_template_query(
    firm_id: UUID,
    request: Request,
    template: str,
    params: str = "{}",
    principal: Principal = Depends(get_current_principal),
) -> Any:
    """Run a named template query.

    ``params`` is a JSON-encoded dict passed as a query string value.
    """
    if template not in TEMPLATES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unknown template '{template}'. Valid: {sorted(TEMPLATES)}",
        )
    try:
        parsed: dict[str, Any] = json.loads(params)
    except json.JSONDecodeError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Invalid params JSON: {exc}") from exc

    c = request.app.state.container
    db = request.state.db
    svc = c.query_service_factory(db) if c.query_service_factory else None
    if svc is None:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Query service not available.")
    try:
        result = svc.run_template(principal.business_id, firm_id, template, parsed)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return result


@router.post("/freeform-query", response_model=QueryResult)
async def run_freeform_query(
    firm_id: UUID,
    body: FreeformRequest,
    request: Request,
    principal: Principal = Depends(get_current_principal),
) -> Any:
    """Run an AI-generated SQL query against analytics views.

    Requires SQL_AGENT_ENABLED=true and a configured LLM.
    """
    c = request.app.state.container
    db = request.state.db
    svc = c.query_service_factory(db) if c.query_service_factory else None
    if svc is None:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Query service not available.")
    result = await svc.run_freeform(principal.business_id, firm_id, body.question)
    return result
