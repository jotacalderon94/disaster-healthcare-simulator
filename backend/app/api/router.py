"""Top-level API router."""

from fastapi import APIRouter

from app.api.routes import health, population

api_router = APIRouter()
api_router.include_router(health.router, prefix="/api", tags=["health"])
api_router.include_router(population.router, prefix="/api", tags=["population"])
