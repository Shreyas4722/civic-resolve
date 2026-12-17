from typing import List, Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.database import get_db
from app.services import wards as service

router = APIRouter(prefix="/wards", tags=["Wards"])


class WardOut(BaseModel):
    ward_no: int
    name: str
    zone: str
    latitude: float
    longitude: float
    area_km2: Optional[float] = None

    model_config = {"from_attributes": True}


@router.get("", response_model=List[WardOut], summary="BBMP's 243 wards with their centre points")
def list_wards(db: Session = Depends(get_db)):
    return service.list_wards(db)


@router.get("/locate", response_model=Optional[WardOut], summary="The ward a point is in (nearest ward centre)")
def locate(lat: float = Query(..., ge=-90, le=90), lon: float = Query(..., ge=-180, le=180),
           db: Session = Depends(get_db)):
    return service.nearest_ward(db, lat, lon)
