"""Top-level API router."""

from fastapi import APIRouter

from app.api.routes import accessibility, disasters, health, hospitals, population, simulations

api_router = APIRouter()
api_router.include_router(health.router, prefix="/api", tags=["health"])
api_router.include_router(population.router, prefix="/api", tags=["population"])
api_router.include_router(hospitals.router, prefix="/api", tags=["hospitals"])
api_router.include_router(disasters.router, prefix="/api", tags=["disasters"])
api_router.include_router(simulations.router, prefix="/api", tags=["simulations"])
api_router.include_router(accessibility.router, prefix="/api", tags=["accessibility"])
