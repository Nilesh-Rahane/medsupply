"""Root router aggregating all v1 endpoint modules."""

from fastapi import APIRouter

from app.api.v1 import (
    admin,
    analytics,
    assistant,
    audit,
    auth,
    dashboard,
    expiry,
    facilities,
    health,
    inventory,
    medicines,
    predictions,
    procurement,
    redistribution,
    reports,
    surplus,
)

api_v1_router = APIRouter()
api_v1_router.include_router(health.router, tags=["Health"])
api_v1_router.include_router(auth.router, prefix="/auth", tags=["Authentication"])
api_v1_router.include_router(admin.router, prefix="/admin", tags=["Admin"])
api_v1_router.include_router(analytics.router, prefix="/analytics", tags=["Analytics"])
api_v1_router.include_router(dashboard.router, prefix="/dashboard", tags=["Dashboard"])
api_v1_router.include_router(facilities.router, prefix="/facilities", tags=["Facilities"])
api_v1_router.include_router(medicines.router, prefix="/medicines", tags=["Medicines"])
api_v1_router.include_router(inventory.router, prefix="/inventory", tags=["Inventory"])
api_v1_router.include_router(predictions.router, prefix="/predictions", tags=["Predictions"])
api_v1_router.include_router(expiry.router, prefix="/expiry", tags=["Expiry"])
api_v1_router.include_router(surplus.router, prefix="/surplus", tags=["Surplus"])
api_v1_router.include_router(redistribution.router, prefix="/redistribution", tags=["Redistribution"])
api_v1_router.include_router(procurement.router, prefix="/procurement", tags=["Procurement"])
api_v1_router.include_router(audit.router, prefix="/audit", tags=["Audit"])
api_v1_router.include_router(assistant.router, prefix="/assistant", tags=["AI Assistant"])
api_v1_router.include_router(reports.router, prefix="/reports", tags=["Reports"])
