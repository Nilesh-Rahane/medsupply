"""MedSupply AI Assistant read-only endpoints."""

from fastapi import APIRouter, Depends

from app.core.auth import AuthenticatedPrincipal, UserRole, require_roles
from app.core.database import db_manager
from app.models.assistant import (
    AssistantChatRequest,
    AssistantChatResponse,
    AssistantHealthResponse,
    AssistantSuggestionsResponse,
    RagIngestRequest,
    RagIngestResponse,
    RagStatusResponse,
)
from app.services.assistant_service import AssistantService

router = APIRouter()


@router.get("/health", response_model=AssistantHealthResponse)
def get_assistant_health() -> AssistantHealthResponse:
    """Report assistant configuration and availability without exposing secrets or calling Gemini."""
    db = db_manager.get_db()
    return AssistantService(db).get_health()


@router.get("/suggestions", response_model=AssistantSuggestionsResponse)
def get_assistant_suggestions(
    principal: AuthenticatedPrincipal = Depends(
        require_roles(UserRole.ADMIN, UserRole.FACILITY_MANAGER, UserRole.INVENTORY_OPERATOR, UserRole.VIEWER)
    ),
) -> AssistantSuggestionsResponse:
    """Return suggested read-only questions scoped to the authenticated principal's role and facilities."""
    db = db_manager.get_db()
    return AssistantService(db).get_suggestions(principal)


@router.post("/chat", response_model=AssistantChatResponse)
@router.post("/query", response_model=AssistantChatResponse, include_in_schema=False)
async def chat_with_assistant(
    payload: AssistantChatRequest,
    principal: AuthenticatedPrincipal = Depends(
        require_roles(UserRole.ADMIN, UserRole.FACILITY_MANAGER, UserRole.INVENTORY_OPERATOR, UserRole.VIEWER)
    ),
) -> AssistantChatResponse:
    """Answer operational questions strictly grounded in authorized MedSupply service outputs and RAG docs."""
    db = db_manager.get_db()
    return await AssistantService(db).chat(payload, principal)


@router.get("/rag/status", response_model=RagStatusResponse)
def get_rag_status(
    _principal: AuthenticatedPrincipal = Depends(
        require_roles(UserRole.ADMIN, UserRole.FACILITY_MANAGER, UserRole.INVENTORY_OPERATOR, UserRole.VIEWER)
    ),
) -> RagStatusResponse:
    """Return read-only RAG document index and vector backend status."""
    db = db_manager.get_db()
    return AssistantService(db).get_rag_status()


@router.post("/rag/ingest", response_model=RagIngestResponse)
async def ingest_rag_documents(
    payload: RagIngestRequest,
    _principal: AuthenticatedPrincipal = Depends(require_roles(UserRole.ADMIN)),
) -> RagIngestResponse:
    """Admin-only incremental ingestion of allowlisted MedSupply documentation."""
    db = db_manager.get_db()
    return await AssistantService(db).ingest_rag_documents(payload)
