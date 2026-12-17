from sqlalchemy import Column, Float, Integer, String

from app.database import Base


class Ward(Base):
    """One of BBMP's 243 wards (app/data/bbmp/wards.csv). Only each ward's centre point is
    known, not its boundary, so an incident's ward is the ward whose centre is nearest."""

    __tablename__ = "wards"

    ward_no = Column(Integer, primary_key=True, autoincrement=False)
    name = Column(String(100), nullable=False, index=True)
    zone = Column(String(60), nullable=False, index=True)
    latitude = Column(Float, nullable=False)   # centre point
    longitude = Column(Float, nullable=False)
    area_km2 = Column(Float, nullable=True)

    def __repr__(self):
        return f"<Ward({self.ward_no} {self.name}, {self.zone})>"
