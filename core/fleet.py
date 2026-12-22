"""Shared site fleet/location masters (gh_vehicles & gh_locations) shared across modules."""
from sqlalchemy import inspect, text

from core.db import db


class Vehicle(db.Model):
    __tablename__ = "gh_vehicles"
    id = db.Column(db.Integer, primary_key=True)
    site_id = db.Column(db.Integer, db.ForeignKey("sites.id", ondelete="SET NULL"), index=True)
    reg_no = db.Column(db.String(30), unique=True, nullable=False)
    model = db.Column(db.String(100))
    vehicle_type = db.Column(db.String(50))
    seats = db.Column(db.Integer, default=4)
    ownership = db.Column(db.String(30), default="Company")
    driver_name = db.Column(db.String(150))
    driver_phone = db.Column(db.String(50))
    is_active = db.Column(db.Boolean, default=True, nullable=False)
    site = db.relationship("core.models.Site")

    def __str__(self):
        return f"{self.reg_no} ({self.model or self.vehicle_type or 'vehicle'})"


class Location(db.Model):
    __tablename__ = "gh_locations"
    id = db.Column(db.Integer, primary_key=True)
    site_id = db.Column(db.Integer, db.ForeignKey("sites.id", ondelete="SET NULL"), index=True)
    point_name = db.Column(db.String(150), nullable=False)
    city = db.Column(db.String(100))
    state = db.Column(db.String(100))
    location_type = db.Column(db.String(50), default="Domestic", nullable=False)  # Domestic / Outstation
    ticket_required = db.Column(db.Boolean, default=False, nullable=False)
    is_active = db.Column(db.Boolean, default=True, nullable=False)
    site = db.relationship("core.models.Site")

    def __str__(self):
        parts = [self.point_name]
        if self.city:
            parts.append(self.city)
        return ", ".join(parts)


VEHICLE_MASTER_SPEC = (
    Vehicle,
    "Vehicles",
    [
        ("reg_no", "Registration no.", "text", True),
        ("model", "Model", "text", False),
        ("vehicle_type", "Type", ["Sedan", "MUV", "SUV", "Tempo Traveller", "Bus"], False),
        ("seats", "Seats", "int", False),
        ("ownership", "Ownership", ["Company", "Leased"], False),
        ("driver_name", "Default driver", "text", False),
        ("driver_phone", "Driver phone", "text", False),
    ],
)

LOCATION_MASTER_SPEC = (
    Location,
    "Pickup & drop locations",
    [
        ("point_name", "Point / Station / Airport", "text", True),
        ("city", "City", "text", False),
        ("state", "State", "text", False),
        ("location_type", "Type", ["Domestic", "Outstation"], True),
    ],
)


def ensure_location_ticket_ready():
    """Ensure gh_locations has ticket_required column on older databases."""
    try:
        insp = inspect(db.engine)
        if not insp.has_table(Location.__tablename__):
            return
        cols = {c["name"] for c in insp.get_columns(Location.__tablename__)}
        if "ticket_required" not in cols:
            bool_default = "FALSE" if db.engine.dialect.name == "postgresql" else "0"
            with db.engine.begin() as conn:
                conn.execute(text(
                    f"ALTER TABLE {Location.__tablename__} ADD COLUMN ticket_required BOOLEAN NOT NULL DEFAULT {bool_default}"
                ))
    except Exception:
        pass
