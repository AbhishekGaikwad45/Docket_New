"""Vehicle Gatepass data models: site-wise Gatepass Types, Requests, and Documents."""
import json
import re
from datetime import date, datetime, timedelta

from sqlalchemy import inspect

from core.db import db

_HEX_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")

STATUS_LABELS = {
    "pending": "Pending",
    "approved": "Approved",
    "rejected": "Rejected",
    "cancelled": "Cancelled",
}

STATUS_BADGES = {
    "pending": "b-pending",
    "approved": "b-approved",
    "rejected": "b-rejected",
    "cancelled": "b-cancelled",
}

DEFAULT_DOC_SCHEMA = [
    {"key": "rc", "label": "RC Document", "required": True, "has_expiry": True, "has_comment": False},
    {"key": "dl", "label": "Driver licence", "required": True, "has_expiry": True, "has_comment": False},
    {"key": "wo", "label": "Work Order", "required": False, "has_expiry": True, "has_comment": False},
    {"key": "insurance", "label": "Upload Insurance", "required": True, "has_expiry": True, "has_comment": False},
    {"key": "emission", "label": "Emission Card", "required": False, "has_expiry": False, "has_comment": False},
    {"key": "additional", "label": "Additional Documents", "required": False, "has_expiry": False, "has_comment": True},
]


class GatepassType(db.Model):
    """Site-specific Vehicle Gatepass Type stored per site in DB."""

    __tablename__ = "vgp_types"
    __table_args__ = (db.UniqueConstraint("site_id", "name", name="uq_vgp_types_site_name"),)

    id = db.Column(db.Integer, primary_key=True)
    site_id = db.Column(db.Integer, db.ForeignKey("sites.id", ondelete="CASCADE"), nullable=False, index=True)
    name = db.Column(db.String(150), nullable=False)
    code = db.Column(db.String(50))
    description = db.Column(db.String(255))
    sticker_color = db.Column(db.String(20), nullable=False, default="#ffff00")
    sticker_text_color = db.Column(db.String(20), nullable=False, default="#000000")
    default_validity_days = db.Column(db.Integer, nullable=False, default=365)
    required_docs_json = db.Column(db.Text, nullable=False, default="[]")
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime, default=datetime.now, nullable=False)

    site = db.relationship("core.models.Site")

    @property
    def doc_schema(self):
        try:
            data = json.loads(self.required_docs_json or "[]")
            if isinstance(data, list) and data:
                return data
        except (TypeError, ValueError):
            pass
        return list(DEFAULT_DOC_SCHEMA)

    def to_dict(self):
        return {
            "id": self.id,
            "site_id": self.site_id,
            "name": self.name,
            "code": self.code or "",
            "description": self.description or "",
            "sticker_color": self.sticker_color or "#ffff00",
            "sticker_text_color": self.sticker_text_color or "#000000",
            "default_validity_days": self.default_validity_days or 365,
            "docs": self.doc_schema,
        }

    def __str__(self):
        return self.name


class GatepassRequest(db.Model):
    """Site-scoped Vehicle Gatepass Request."""

    __tablename__ = "vgp_requests"

    id = db.Column(db.Integer, primary_key=True)
    site_id = db.Column(db.Integer, db.ForeignKey("sites.id", ondelete="SET NULL"), index=True)
    req_no = db.Column(db.String(30), unique=True, index=True)
    applicant_id = db.Column(db.String(50), db.ForeignKey("employees.employee_id"), nullable=False, index=True)
    gatepass_type_id = db.Column(db.Integer, db.ForeignKey("vgp_types.id", ondelete="SET NULL"), index=True)
    gatepass_type_name = db.Column(db.String(150), nullable=False)
    vehicle_no = db.Column(db.String(50), nullable=False, index=True)
    contact_name = db.Column(db.String(150), nullable=False)
    contact_email = db.Column(db.String(150))
    contact_phone = db.Column(db.String(50), nullable=False)

    status = db.Column(db.String(20), nullable=False, default="pending", index=True)
    valid_till = db.Column(db.Date)
    rejection_comment = db.Column(db.Text)
    decided_by_id = db.Column(db.String(50), db.ForeignKey("employees.employee_id"))
    decided_at = db.Column(db.DateTime)
    submitted_at = db.Column(db.DateTime)

    created_at = db.Column(db.DateTime, default=datetime.now, nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.now, onupdate=datetime.now, nullable=False)

    applicant = db.relationship("Employee", foreign_keys=[applicant_id])
    decided_by = db.relationship("Employee", foreign_keys=[decided_by_id])
    site = db.relationship("core.models.Site")
    gatepass_type = db.relationship("GatepassType")
    documents = db.relationship(
        "GatepassDocument",
        back_populates="request",
        cascade="all, delete-orphan",
        order_by="GatepassDocument.id",
    )

    approval_endpoint = "vehicle_gatepass.request_view"

    @property
    def approval_args(self):
        return {"req_id": self.id}

    @property
    def approval_title(self):
        who = self.applicant.name if self.applicant else self.contact_name
        return f"{self.req_no} ({self.gatepass_type_name}) - {self.vehicle_no} by {who}"

    @property
    def status_label(self):
        return STATUS_LABELS.get(self.status, self.status)

    @property
    def status_badge(self):
        return STATUS_BADGES.get(self.status, "")

    @property
    def earliest_doc_expiry(self):
        dates = [d.expiry_date for d in self.documents if d.expiry_date is not None]
        return min(dates) if dates else None

    @property
    def suggested_valid_till(self):
        if self.valid_till:
            return self.valid_till
        earliest = self.earliest_doc_expiry
        if earliest:
            return earliest
        days = (self.gatepass_type.default_validity_days if self.gatepass_type else 365) or 365
        return date.today() + timedelta(days=days)

    @property
    def sticker_color(self):
        c = (self.gatepass_type.sticker_color if self.gatepass_type else None) or "#ffff00"
        return c if _HEX_COLOR_RE.match(c) else "#ffff00"

    @property
    def sticker_text_color(self):
        c = (self.gatepass_type.sticker_text_color if self.gatepass_type else None) or "#000000"
        return c if _HEX_COLOR_RE.match(c) else "#000000"

    @property
    def email_summary_rows(self):
        return [
            ("Gatepass Type", self.gatepass_type_name),
            ("Vehicle Number", self.vehicle_no),
            ("Contact Name", self.contact_name),
            ("Contact Email", self.contact_email or "-"),
            ("Contact Phone", self.contact_phone),
            ("Valid Till", self.valid_till.strftime("%d %b %Y") if self.valid_till else "-"),
        ]

    def approval_context(self):
        tname = (self.gatepass_type_name or "").lower()
        ctx = {
            "is_contractor": "contractor" in tname or "hired" in tname,
            "is_self": "self" in tname,
            "is_heavy_equipment": "payloader" in tname or "equipment" in tname,
        }
        if self.gatepass_type_id:
            ctx[f"type_{self.gatepass_type_id}"] = True
        return ctx


class GatepassDocument(db.Model):
    """Uploaded document attached to a Vehicle Gatepass Request."""

    __tablename__ = "vgp_documents"

    id = db.Column(db.Integer, primary_key=True)
    request_id = db.Column(
        db.Integer,
        db.ForeignKey("vgp_requests.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    doc_key = db.Column(db.String(50), nullable=False)
    doc_label = db.Column(db.String(150), nullable=False)
    expiry_date = db.Column(db.Date)
    comment = db.Column(db.Text)
    file_name = db.Column(db.String(255), nullable=False)
    stored_path = db.Column(db.String(500), nullable=False)
    content_type = db.Column(db.String(120))
    uploaded_at = db.Column(db.DateTime, default=datetime.now, nullable=False)

    request = db.relationship("GatepassRequest", back_populates="documents")


def ensure_vgp_tables_ready():
    """Ensure vgp_* tables exist on older databases before alembic runs."""
    try:
        insp = inspect(db.engine)
        for tbl in (GatepassType.__table__, GatepassRequest.__table__, GatepassDocument.__table__):
            if not insp.has_table(tbl.name):
                tbl.create(db.engine, checkfirst=True)
    except Exception:
        db.session.rollback()
