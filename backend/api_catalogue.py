"""Read-only catalogue endpoint (plan section 12.2)."""
from fastapi import APIRouter

from backend.catalogue import get_catalogue
from backend.spaceflight.vehicles import get_vehicles

router = APIRouter(prefix="/api/v1/catalogue")


@router.get("")
def catalogue() -> dict:
    return get_catalogue()


@router.get("/vehicles")
def vehicles() -> dict:
    """Real vehicles to start a spacecraft from, with the source of every figure."""
    return get_vehicles()
