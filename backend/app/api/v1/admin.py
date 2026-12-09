"""Admin and synthetic data seeding endpoints protected by ADMIN RBAC."""

from typing import Optional
from fastapi import APIRouter, Body, Depends
from pydantic import BaseModel

from app.core.auth import AuthenticatedPrincipal, UserRole, require_roles
from app.core.database import db_manager
from app.models.common import SeedSummaryResponse
from app.services.seed_service import SeedService

router = APIRouter()


class SeedRequest(BaseModel):
    dry_run: bool = False
    overwrite_existing: bool = False


@router.post("/seed", response_model=SeedSummaryResponse)
def seed_database(
    payload: Optional[SeedRequest] = Body(default=None),
    principal: AuthenticatedPrincipal = Depends(require_roles(UserRole.ADMIN)),
) -> SeedSummaryResponse:
    """Admin-only simulated data seeder supporting dry-run and explicit overwrite protection."""
    req = payload or SeedRequest()
    db = db_manager.get_db()
    service = SeedService(db)
    return service.seed_all(
        actor=principal.actor_id,
        dry_run=req.dry_run,
        overwrite_existing=req.overwrite_existing,
    )
