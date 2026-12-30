"""Vehicle Gatepass module: site-wise gatepass requests, document uploads, approvals, and circular sticker print."""
import calendar
import csv
import io
import json
import mimetypes
import re
import uuid
from datetime import date, datetime, timedelta
from pathlib import Path

from flask import (
    Blueprint,
    Response,
    abort,
    current_app,
    flash,
    g,
    has_request_context,
    jsonify,
    redirect,
    render_template,
    request,
    send_file,
    session,
    url_for,
)
from markupsafe import escape as html_escape
from sqlalchemy import or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import joinedload, selectinload
from werkzeug.utils import secure_filename

from core import approvals
from core.access import can, holders
from core.db import db
from core.mail import send_mail
from core.models import AppGrant, AppSetting, ApprovalTask, Employee, Notification, Site, emp_in_site, log_activity
from core.notify import mark_read, notify
from core.registry import get_setting, is_app_enabled_for_site, set_setting
from core.security import permission_required

from .models import (
    DEFAULT_DOC_SCHEMA,
    GatepassDocument,
    GatepassRequest,
    GatepassType,
    ensure_vgp_tables_ready,
)

CODE = "vehicle_gatepass"
bp = Blueprint(CODE, __name__, template_folder="templates")

ALLOWED_EXTS = {".pdf", ".png", ".jpg", ".jpeg"}
_EXT_MIME_MAP = {
    ".pdf": "application/pdf",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
}
_HEX_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
_EMAIL_RE = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]{2,}$")


def _norm_vehicle_no(value):
    return re.sub(r"[\s-]+", "", (value or "").strip().upper())


def _clean_hex_color(value, default):
    val = (value or "").strip()
    return val.lower() if _HEX_COLOR_RE.match(val) else default


def _csv_safe(value):
    s = "" if value is None else str(value)
    if s and s[0] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + s
    return s


def _has_valid_magic(ext, header_bytes):
    if ext == ".pdf":
        return header_bytes.lstrip().startswith(b"%PDF-")
    if ext == ".png":
        return header_bytes.startswith(b"\x89PNG\r\n\x1a\n")
    if ext in (".jpg", ".jpeg"):
        return header_bytes.startswith(b"\xff\xd8\xff")
    return False


def P(*perms):
    return permission_required(CODE, *perms)


@bp.before_request
def _enforce_site_enabled():
    ensure_vgp_tables_ready()
    if not g.get("site") or not is_app_enabled_for_site(CODE, g.site_id):
        flash("Vehicle Gatepass is not enabled for this site. Super Admin can enable it under Administration -> Sites.", "error")
        return redirect(url_for("main.home"))
    return None


# ---------------------------------------------------------------- helpers
def _parse_date(val):
    val = (val or "").strip()
    if not val:
        return None
    for fmt in ("%Y-%m-%d", "%d-%m-%Y"):
        try:
            return datetime.strptime(val, fmt).date()
        except ValueError:
            continue
    return None


def _request_prefix(site):
    sid = site.id if site else None
    val = get_setting(CODE, "request_prefix", site_id=sid)
    if val is None:
        return "VGP"
    return str(val).strip()


def _req_no_format(site):
    sid = site.id if site else None
    fmt = (get_setting(CODE, "req_no_format", site_id=sid) or "{site}-{year}-{seq}").strip()
    if "{seq}" not in fmt:
        fmt = f"{fmt}-{{seq}}" if fmt else "{seq}"
    return fmt


def _req_no_start_seq(site):
    sid = site.id if site else None
    try:
        return max(1, int(get_setting(CODE, "req_no_start_seq", site_id=sid) or 1))
    except (TypeError, ValueError):
        return 1


def _format_req_sequence(sequence):
    return str(sequence).zfill(2)


def _format_req_no(fmt, prefix, site_code, year, seq_str):
    body = (
        fmt.replace("{site}", site_code or "")
           .replace("{year}", str(year))
           .replace("{seq}", seq_str)
    )
    body = re.sub(r"-{2,}", "-", body).strip("-")
    out = f"{prefix}-{body}" if prefix and body else (prefix or body)
    return out[:30]


def _sample_req_no(site):
    prefix = _request_prefix(site)
    site_code = (site.code or str(site.id)).strip() if site else "SITE"
    year = datetime.now().year
    fmt = _req_no_format(site)
    start_seq = _req_no_start_seq(site)
    return _format_req_no(fmt, prefix, site_code, year, _format_req_sequence(start_seq))


def _next_req_no(site, offset=0):
    prefix = _request_prefix(site)
    site_code = (site.code or str(site.id)).strip()
    year = datetime.now().year
    fmt = _req_no_format(site)
    start_seq = _req_no_start_seq(site)

    # Build a SQL LIKE pattern and a regex to extract the numeric sequence from matching req_nos
    like = _format_req_no(fmt, prefix, site_code, year, "%")
    seq_regex_str = "^" + re.escape(_format_req_no(fmt, prefix, site_code, year, "__SEQ__")).replace("__SEQ__", r"(\d+)") + "$"
    seq_re = re.compile(seq_regex_str)

    existing = db.session.query(GatepassRequest.req_no).filter(GatepassRequest.req_no.like(like)).all()
    max_seq = 0
    for (req_no,) in existing:
        m = seq_re.match(req_no or "")
        if m:
            max_seq = max(max_seq, int(m.group(1)))
        else:
            try:
                max_seq = max(max_seq, int((req_no or "").rsplit("-", 1)[-1]))
            except (TypeError, ValueError):
                pass
    sequence = max(max_seq + 1, start_seq) + offset
    return _format_req_no(fmt, prefix, site_code, year, _format_req_sequence(sequence))


def _site_pass_title(site):
    if site and site.name:
        return site.name
    return current_app.config.get("COMPANY_NAME", "JSW Port")


STICKER_FONT_CHOICES = [
    ("Arial, Helvetica, sans-serif", "Arial (Default)"),
    ("Roboto, sans-serif", "Roboto"),
    ("'Segoe UI', Tahoma, sans-serif", "Segoe UI"),
    ("Verdana, Geneva, sans-serif", "Verdana"),
    ("Tahoma, Geneva, sans-serif", "Tahoma"),
    ("Georgia, serif", "Georgia (Serif)"),
    ("'Times New Roman', Times, serif", "Times New Roman"),
    ("'Courier New', monospace", "Courier New (Mono)"),
]


_STICKER_SHAPES = ("circle", "rounded", "square", "landscape")
_STICKER_SIZES = ("sm", "md", "lg")
_STICKER_ALIGNS = ("center", "left")


def _sticker_style(site_id=None):
    return {
        "font": "Arial, Helvetica, sans-serif",
        "font_size": 15,
        "font_bold": False,
        "layout_shape": "circle",
        "sticker_size": "md",
        "border_width": 0,
        "border_color": "#000000",
        "text_align": "center",
        "show_site": True,
        "show_email": True,
        "show_name": True,
        "show_phone": True,
        "show_valid_till": True,
        "show_req_no": False,
    }


def _normalize_type_style(raw):
    st = _sticker_style()
    if not isinstance(raw, dict):
        return st
    valid_fonts = {f for f, _ in STICKER_FONT_CHOICES}
    font_val = (raw.get("font") or "").strip()
    if font_val in valid_fonts:
        st["font"] = font_val
    try:
        st["font_size"] = max(10, min(int(raw.get("font_size") or 15), 24))
    except (TypeError, ValueError):
        st["font_size"] = 15
    if "font_bold" in raw:
        st["font_bold"] = bool(raw["font_bold"])
    shape = (raw.get("layout_shape") or "").strip().lower()
    if shape in _STICKER_SHAPES:
        st["layout_shape"] = shape
    sz = (raw.get("sticker_size") or "").strip().lower()
    if sz in _STICKER_SIZES:
        st["sticker_size"] = sz
    try:
        st["border_width"] = max(0, min(int(raw.get("border_width") or 0), 8))
    except (TypeError, ValueError):
        st["border_width"] = 0
    st["border_color"] = _clean_hex_color(raw.get("border_color"), "#000000")
    align = (raw.get("text_align") or "").strip().lower()
    if align in _STICKER_ALIGNS:
        st["text_align"] = align
    for flag in ("show_site", "show_email", "show_name", "show_phone", "show_valid_till", "show_req_no"):
        if flag in raw:
            st[flag] = bool(raw[flag])
    return st


def _get_type_style(gt_id, site_id):
    if gt_id:
        row = db.session.get(AppSetting, (CODE, f"type_style_{gt_id}"))
        if row and isinstance(row.data, dict):
            return _normalize_type_style(row.data)
    return _sticker_style(site_id)


def _save_type_style(gt_id, style_data):
    st = _normalize_type_style(style_data)
    row = db.session.get(AppSetting, (CODE, f"type_style_{gt_id}")) or AppSetting(
        app_code=CODE,
        key=f"type_style_{gt_id}",
    )
    row.value = json.dumps(st)
    db.session.add(row)


def _bulk_type_styles(type_ids, site_id):
    clean_ids = {tid for tid in type_ids if tid}
    if not clean_ids:
        return {}
    keys = [f"type_style_{tid}" for tid in clean_ids]
    rows = AppSetting.query.filter(
        AppSetting.app_code == CODE,
        AppSetting.key.in_(keys),
    ).all()
    by_key = {r.key: r.data for r in rows if r.data and isinstance(r.data, dict)}
    return {
        tid: _normalize_type_style(by_key.get(f"type_style_{tid}"))
        for tid in clean_ids
    }


def _get_type_approver_ids(gt_id):
    if not gt_id:
        return []
    row = db.session.get(AppSetting, (CODE, f"type_approvers_{gt_id}"))
    if row and isinstance(row.data, list):
        return [str(x).strip() for x in row.data if str(x).strip()]
    return []


def _bulk_type_approvers(type_ids):
    clean_ids = {tid for tid in type_ids if tid}
    if not clean_ids:
        return {}
    keys = [f"type_approvers_{tid}" for tid in clean_ids]
    rows = AppSetting.query.filter(
        AppSetting.app_code == CODE,
        AppSetting.key.in_(keys),
    ).all()
    raw_map = {}
    all_emp_ids = set()
    for r in rows:
        tid = int(r.key.rsplit("_", 1)[-1])
        ids = [str(x).strip() for x in (r.data or []) if str(x).strip()] if isinstance(r.data, list) else []
        raw_map[tid] = ids
        all_emp_ids.update(ids)
    emp_by_id = {}
    if all_emp_ids:
        for e in Employee.query.filter(Employee.employee_id.in_(all_emp_ids)).all():
            if e.is_active:
                emp_by_id[e.employee_id] = e
    return {
        tid: [emp_by_id[eid] for eid in raw_map.get(tid, []) if eid in emp_by_id]
        for tid in clean_ids
    }


def _save_type_approvers(gt_id, raw_emp_ids):
    clean = []
    seen = set()
    for eid in (raw_emp_ids or []):
        v = (eid or "").strip()
        if v and v not in seen:
            seen.add(v)
            clean.append(v)
    if clean:
        valid = {
            e.employee_id
            for e in Employee.query.filter(Employee.employee_id.in_(clean)).all()
            if e.is_active
        }
        clean = [v for v in clean if v in valid]
    row = db.session.get(AppSetting, (CODE, f"type_approvers_{gt_id}"))
    if clean:
        if row is None:
            row = AppSetting(app_code=CODE, key=f"type_approvers_{gt_id}")
        row.value = json.dumps(clean)
        db.session.add(row)
    elif row is not None:
        db.session.delete(row)


def _assigned_type_ids_for_emp(emp, site_id):
    if not emp or not site_id:
        return set()
    type_ids = [t.id for t in GatepassType.query.with_entities(GatepassType.id).filter_by(site_id=site_id).all()]
    if not type_ids:
        return set()
    by_type = _bulk_type_approvers(type_ids)
    return {tid for tid, emps in by_type.items() if any(e.employee_id == emp.employee_id for e in emps)}


def _is_admin_default_approver(site_id):
    if not site_id:
        return True
    row = db.session.get(AppSetting, (CODE, f"admin_can_approve__site_{site_id}"))
    if row is not None and row.data is not None:
        return bool(row.data)
    return True


def _save_admin_default_approver(site_id, enabled):
    key = f"admin_can_approve__site_{site_id}"
    row = db.session.get(AppSetting, (CODE, key)) or AppSetting(app_code=CODE, key=key)
    row.value = json.dumps(bool(enabled))
    db.session.add(row)


def _can_approve_req(emp, req):
    if emp is None or req is None:
        return False
    if emp.employee_id == req.applicant_id:
        return False
    admin_enabled = _is_admin_default_approver(req.site_id)
    is_admin = can(emp, CODE, "admin")
    assigned_ids = _get_type_approver_ids(req.gatepass_type_id)
    if assigned_ids:
        if emp.employee_id in assigned_ids:
            return True
        if admin_enabled and is_admin:
            return True
        open_tasks = ApprovalTask.query.filter_by(app_code=CODE, ref_id=req.id, status="pending").all()
        return any(f",{emp.employee_id}," in (t.candidates or "") for t in open_tasks)
    if is_admin:
        return admin_enabled
    if can(emp, CODE, "approver"):
        return True
    # Also allow an active org-chart candidate on a pending task for this request
    open_tasks = ApprovalTask.query.filter_by(app_code=CODE, ref_id=req.id, status="pending").all()
    return any(f",{emp.employee_id}," in (t.candidates or "") for t in open_tasks)


def _can_open_approvals(emp, site_id=None):
    sid = site_id or getattr(g, "site_id", None)
    return _can_review(emp) or bool(_assigned_type_ids_for_emp(emp, sid)) or _can_print_bulk(emp, sid)


def _resolve_site_employee_input(raw_val, site_id):
    raw_val = (raw_val or "").strip()
    if not raw_val:
        return None
    cand = raw_val.split(" · ")[0].strip()
    emp = db.session.get(Employee, cand)
    if emp is None:
        emp = Employee.query.filter(Employee.name.ilike(raw_val)).first()
    if emp is None or not emp.is_active:
        return None
    if site_id and emp.all_site_ids and not emp.belongs_to_site(site_id):
        return None
    return emp


def _pass_remaining_days_info(valid_till, today=None):
    """Return human-readable remaining/overdue day text + state for any approved pass."""
    if not valid_till:
        return None
    ref = today or date.today()
    diff = (valid_till - ref).days
    if diff < 0:
        ago = -diff
        txt = "Expired yesterday" if ago == 1 else f"Expired {ago} days ago"
        return {"state": "expired", "days": diff, "text": txt}
    if diff == 0:
        return {"state": "today", "days": 0, "text": "Expires today"}
    if diff == 1:
        return {"state": "soon", "days": 1, "text": "1 day remaining"}
    return {"state": "soon" if diff <= 15 else "ok", "days": diff, "text": f"{diff} days remaining"}


def _has_direct_print_grant(emp, site_id):
    """True when emp has an explicit (non-'all') print grant or is app/site/super admin."""
    if emp is None or not site_id or not can(emp, CODE, "print", site_id=site_id):
        return False
    if can(emp, CODE, "admin", site_id=site_id):
        return True
    cache = g.setdefault("_vgp_direct_print_cache", {})
    key = (emp.employee_id, site_id)
    if key not in cache:
        q = AppGrant.query.filter_by(app_code=CODE, permission="print").filter(
            (AppGrant.site_id == site_id) | (AppGrant.site_id.is_(None)),
            AppGrant.subject_type != "all",
        )
        cache[key] = any(gr.matches(emp, site_id=site_id) for gr in q)
    return cache[key]


def _can_print_req(emp, req):
    if emp is None or req is None or not req.site_id:
        return False
    if not can(emp, CODE, "print", site_id=req.site_id):
        return False
    return (
        req.applicant_id == emp.employee_id
        or _can_review(emp)
        or can(emp, CODE, "reports", site_id=req.site_id)
        or _has_direct_print_grant(emp, req.site_id)
        or _can_approve_req(emp, req)
    )


def _can_print_bulk(emp, site_id):
    if emp is None or not site_id:
        return False
    if not can(emp, CODE, "print", site_id=site_id):
        return False
    return (
        can(emp, CODE, "admin", site_id=site_id)
        or can(emp, CODE, "security", site_id=site_id)
        or can(emp, CODE, "approver", site_id=site_id)
        or can(emp, CODE, "reports", site_id=site_id)
        or _has_direct_print_grant(emp, site_id)
    )


def _my_pending_count(emp, sid):
    if not emp or not sid:
        return 0
    return GatepassRequest.query.filter_by(
        site_id=sid, applicant_id=emp.employee_id, status="pending"
    ).count()


@bp.before_app_request
def _clear_vgp_request_caches():
    g.pop("_vgp_style_cache", None)
    g.pop("_vgp_direct_print_cache", None)


@bp.app_context_processor
def _vgp_nav_helpers():
    return {
        "vgp_can_open_approvals": lambda emp: _can_open_approvals(emp, g.get("site_id")),
        "vgp_pending_count": lambda emp: _pending_approvals_count(emp, g.get("site_id")),
        "vgp_my_pending_count": lambda emp: _my_pending_count(emp, g.get("site_id")),
        "vgp_can_print_req": _can_print_req,
        "vgp_can_print_bulk": lambda emp: _can_print_bulk(emp, g.get("site_id")),
        "vgp_remaining_days": _pass_remaining_days_info,
    }


def _config_approvals_context(site_id):
    types = _active_types(site_id) if site_id else []
    by_type = _bulk_type_approvers([t.id for t in types])
    emp_q = Employee.query
    if site_id:
        emp_q = emp_q.filter(emp_in_site(site_id, include_unassigned=True))
    emps = emp_q.order_by(Employee.name).all()
    site_employees = [
        {"id": e.employee_id, "name": e.name, "dept": e.department or ""}
        for e in emps if e.is_active
    ]
    return {
        "vgp_types": types,
        "vgp_type_approvers": by_type,
        "vgp_site_employees": site_employees,
        "vgp_admin_can_approve": _is_admin_default_approver(site_id),
    }


def _handle_config_approvals_post(site_id):
    if not site_id:
        flash("Select a site first.", "error")
        return False
    action = request.form.get("action")
    if action == "toggle_admin_approver":
        enabled = request.form.get("admin_can_approve") == "1"
        _save_admin_default_approver(site_id, enabled)
        db.session.commit()
        flash(
            "Site Admin / Admins enabled as default gatepass approver."
            if enabled
            else "Site Admin / Admins will NOT approve gatepasses unless explicitly assigned to a type.",
            "info",
        )
        return True
    type_id = request.form.get("type_id", type=int)
    gt = db.session.get(GatepassType, type_id) if type_id else None
    if not gt or gt.site_id != site_id:
        flash("Invalid Gatepass Type for this site.", "error")
        return False

    cur_ids = _get_type_approver_ids(gt.id)
    if action == "add_approver":
        emp = _resolve_site_employee_input(request.form.get("employee_id"), site_id)
        if emp is None:
            flash("Select a valid active employee.", "error")
            return False
        if emp.employee_id not in cur_ids:
            cur_ids.append(emp.employee_id)
            _save_type_approvers(gt.id, cur_ids)
            db.session.commit()
            flash(f"Assigned {emp.name} as approver for '{gt.name}'.", "success")
        else:
            flash(f"{emp.name} is already assigned to '{gt.name}'.", "info")
    elif action == "remove_approver":
        eid = (request.form.get("employee_id") or "").strip()
        new_ids = [x for x in cur_ids if x != eid]
        _save_type_approvers(gt.id, new_ids)
        db.session.commit()
        flash(f"Updated approvers for '{gt.name}'.", "info")
    elif action == "clear_approvers":
        _save_type_approvers(gt.id, [])
        db.session.commit()
        flash(f"Reset '{gt.name}' to default Site Approvers.", "info")
    return True


def _handle_config_settings_post(app_def, site_id):
    pending = []
    for key, spec in app_def.all_settings.items():
        raw = request.form.get(key)
        if spec["type"] in ("bool", "checkbox"):
            value = raw == "1"
        elif spec["type"] == "int":
            try:
                value = int((raw or "").strip())
            except (TypeError, ValueError):
                flash(f"{spec['label']}: enter a whole number.", "error")
                return False
            lo = spec.get("min")
            hi = spec.get("max")
            if lo is not None and value < lo:
                flash(f"{spec['label']}: must be at least {lo}.", "error")
                return False
            if hi is not None and value > hi:
                flash(f"{spec['label']}: cannot exceed {hi}.", "error")
                return False
        elif spec["type"] == "choice":
            if raw not in spec["choices"]:
                flash(f"{spec['label']}: select a valid option.", "error")
                return False
            value = raw
        else:
            value = (raw or "").strip()
            if spec.get("uppercase"):
                value = value.upper()
            min_len = spec.get("min_len")
            max_len = spec.get("max_len")
            if min_len is not None and len(value) < min_len:
                flash(
                    f"{spec['label']}: required (at least {min_len} character{'s' if min_len != 1 else ''}).",
                    "error",
                )
                return False
            if max_len is not None and len(value) > max_len:
                flash(f"{spec['label']}: cannot exceed {max_len} characters.", "error")
                return False
            pat = spec.get("pattern")
            if pat and value and not re.match(pat, value):
                flash(f"{spec['label']}: use only letters, numbers, '-' or '_'.", "error")
                return False
        pending.append((key, value))
    for key, value in pending:
        set_setting(CODE, key, value, site_id=site_id)
    return True


def _can_review(emp):
    return (
        can(emp, CODE, "approver")
        or can(emp, CODE, "security")
        or can(emp, CODE, "admin")
    )


def _can_approve(emp):
    return can(emp, CODE, "approver") or can(emp, CODE, "admin")


def _can_view_request(req, emp):
    return (
        req.applicant_id == emp.employee_id
        or _can_review(emp)
        or can(emp, CODE, "reports")
        or _can_approve_req(emp, req)
        or _can_print_req(emp, req)
    )


def _active_types(site_id):
    return (
        GatepassType.query
        .filter_by(site_id=site_id, is_active=True)
        .order_by(GatepassType.id)
        .all()
    )


def _approver_recipients(site_id):
    seen = {}
    for emp in holders(CODE, "approver", site_id=site_id):
        seen[emp.employee_id] = emp
    if _is_admin_default_approver(site_id):
        for emp in holders(CODE, "admin", site_id=site_id):
            seen[emp.employee_id] = emp
        site_admins = (
            Employee.query
            .filter(Employee.status == "Active", Employee.is_site_admin.is_(True), emp_in_site(site_id, include_unassigned=True))
            .all()
        )
        for emp in site_admins:
            seen[emp.employee_id] = emp
    return list(seen.values())


def _upload_dir(site_id):
    p = Path(current_app.instance_path) / "uploads" / "vehicle_gatepass" / str(site_id or "default")
    p.mkdir(parents=True, exist_ok=True)
    return p


def _validate_upload_doc(file_storage, site_id):
    orig_name = Path(file_storage.filename or "").name
    ext = Path(orig_name).suffix.lower()
    allowed_mode = get_setting(CODE, "allowed_file_types", site_id=site_id) or "PDF, PNG & JPG"
    allowed_exts = {".pdf"} if allowed_mode == "PDF Only" else ALLOWED_EXTS
    if ext not in allowed_exts:
        msg_exts = "PDF" if allowed_mode == "PDF Only" else "PDF, PNG, JPG"
        raise ValueError(f"Unsupported file type for '{orig_name}'. Allowed: {msg_exts}.")
    max_mb = get_setting(CODE, "max_upload_mb", site_id=site_id) or 10
    stream = file_storage.stream
    stream.seek(0, io.SEEK_END)
    size = stream.tell()
    stream.seek(0)
    if size <= 0:
        raise ValueError(f"Uploaded file '{orig_name}' is empty.")
    if size > max_mb * 1024 * 1024:
        raise ValueError(f"File '{orig_name}' exceeds the {max_mb} MB limit.")
    header = stream.read(32)
    stream.seek(0)
    if not _has_valid_magic(ext, header):
        raise ValueError(f"File '{orig_name}' contents do not match {ext.upper()} format.")
    return orig_name, ext, _EXT_MIME_MAP[ext]


def _save_uploaded_doc(file_storage, site_id, prefix):
    orig_name, ext, ctype = _validate_upload_doc(file_storage, site_id)
    safe = secure_filename(orig_name) or f"document{ext}"
    unique_name = f"{prefix}_{uuid.uuid4().hex[:8]}_{safe}"
    dest = _upload_dir(site_id) / unique_name
    file_storage.save(dest)
    rel_path = f"{site_id or 'default'}/{unique_name}"
    return orig_name, rel_path, ctype, dest


# ---------------------------------------------------------------- app hooks (used by core/home/tasks)
def approval_record(ref_id):
    return db.session.get(GatepassRequest, ref_id)


def on_approval(ref_id, outcome, actor, remarks):
    req = db.session.get(GatepassRequest, ref_id)
    if not req:
        return
    if outcome == "approved":
        req.status = "approved"
        vt = req.valid_till or req.suggested_valid_till
        if req.site_id:
            if get_setting(CODE, "cap_validity_to_doc_expiry", site_id=req.site_id) and req.earliest_doc_expiry:
                vt = min(vt, req.earliest_doc_expiry)
            max_val_days = get_setting(CODE, "max_validity_days", site_id=req.site_id)
            if max_val_days and int(max_val_days) > 0:
                vt = min(vt, date.today() + timedelta(days=int(max_val_days)))
        req.valid_till = vt
        req.decided_by_id = actor.employee_id if actor else None
        req.decided_at = datetime.now()
        if req.applicant:
            notify(
                [req.applicant],
                CODE,
                req.id,
                f"Gatepass {req.req_no} approved",
                url_for("vehicle_gatepass.request_view", req_id=req.id),
                f"Vehicle {req.vehicle_no} ({req.gatepass_type_name}) approved till {req.valid_till:%d %b %Y}.",
            )
    elif outcome in ("rejected", "returned"):
        req.status = "rejected"
        req.rejection_comment = remarks or req.rejection_comment
        req.decided_by_id = actor.employee_id if actor else None
        req.decided_at = datetime.now()
        if req.applicant:
            notify(
                [req.applicant],
                CODE,
                req.id,
                f"Gatepass {req.req_no} rejected",
                url_for("vehicle_gatepass.request_view", req_id=req.id),
                remarks or "Gatepass request was rejected.",
            )


def _pending_approvals_count(emp, sid):
    if not sid or not _can_open_approvals(emp, sid):
        return 0
    is_admin = can(emp, CODE, "admin")
    admin_enabled = _is_admin_default_approver(sid)
    if is_admin and admin_enabled:
        return GatepassRequest.query.filter_by(site_id=sid, status="pending").count()
    pending_rows = GatepassRequest.query.filter_by(site_id=sid, status="pending").all()
    if not pending_rows:
        return 0
    by_type = _bulk_type_approvers([r.gatepass_type_id for r in pending_rows])
    is_global_app = (not is_admin) and can(emp, CODE, "approver")
    cnt = 0
    for r in pending_rows:
        assigned = by_type.get(r.gatepass_type_id, [])
        if assigned:
            if any(e.employee_id == emp.employee_id for e in assigned):
                cnt += 1
        elif is_global_app:
            cnt += 1
    return cnt


def badge(emp):
    sid = getattr(g, "site_id", None)
    return _pending_approvals_count(emp, sid)


def user_requests(emp):
    q = GatepassRequest.query.filter_by(applicant_id=emp.employee_id)
    if g.get("site_id"):
        q = q.filter_by(site_id=g.site_id)
    return q.order_by(GatepassRequest.updated_at.desc()).limit(25).all()


def _default_home_for_user(emp):
    if can(emp, CODE, "admin"):
        return url_for("vehicle_gatepass.dashboard")
    if can(emp, CODE, "use") or can(emp, CODE, "approver"):
        return url_for("vehicle_gatepass.request_page")
    if can(emp, CODE, "security"):
        return url_for("vehicle_gatepass.approvals_page")
    if can(emp, CODE, "masters"):
        return url_for("vehicle_gatepass.masters_page")
    if can(emp, CODE, "reports"):
        return url_for("vehicle_gatepass.reports")
    return url_for("main.home")


# ---------------------------------------------------------------- routes
@bp.get("/")
@P("use", "approver", "security", "masters", "reports", "admin")
def index():
    return redirect(_default_home_for_user(g.user))


def _shift_month(d, offset):
    total_months = d.year * 12 + (d.month - 1) + offset
    return date(total_months // 12, total_months % 12 + 1, 1)


@bp.get("/dashboard")
@P("admin")
def dashboard():
    sid = g.site_id
    today = date.today()
    soon_cutoff = today + timedelta(days=30)

    # Lightweight column projection avoids hydrating full ORM objects for large site histories
    all_site_rows = (
        db.session.query(
            GatepassRequest.status,
            GatepassRequest.valid_till,
            GatepassRequest.gatepass_type_id,
            GatepassRequest.gatepass_type_name,
            GatepassRequest.created_at,
            GatepassRequest.vehicle_no,
        )
        .filter(GatepassRequest.site_id == sid)
        .order_by(GatepassRequest.created_at.desc())
        .all()
    )

    site_pending = sum(1 for r in all_site_rows if r.status == "pending")
    site_approved = sum(1 for r in all_site_rows if r.status == "approved")
    site_rejected = sum(1 for r in all_site_rows if r.status == "rejected")
    expiring_rows = sorted(
        [
            r for r in all_site_rows
            if r.status == "approved" and r.valid_till and today <= r.valid_till <= soon_cutoff
        ],
        key=lambda r: r.valid_till,
    )
    expired_count = sum(
        1
        for r in all_site_rows
        if r.status == "approved" and r.valid_till and r.valid_till < today
    )
    decided_total = site_approved + site_rejected
    approval_rate = round((site_approved / decided_total) * 100) if decided_total else 0

    types = _active_types(sid)
    stats = {
        "site_total": len(all_site_rows),
        "site_pending": site_pending,
        "site_approved": site_approved,
        "site_rejected": site_rejected,
        "expiring_soon": len(expiring_rows),
        "expired_count": expired_count,
        "approval_rate": approval_rate,
        "active_types": len(types),
    }

    type_palette = ["#ff6384", "#36a2eb", "#ffce56", "#4bc0c0", "#9966ff", "#ff9f40", "#10b981", "#6366f1"]
    type_chart_data = []
    known_type_ids = set()
    for idx, gt in enumerate(types):
        known_type_ids.add(gt.id)
        pending_c = sum(1 for r in all_site_rows if r.gatepass_type_id == gt.id and r.status == "pending")
        approved_c = sum(1 for r in all_site_rows if r.gatepass_type_id == gt.id and r.status == "approved")
        rejected_c = sum(1 for r in all_site_rows if r.gatepass_type_id == gt.id and r.status == "rejected")
        type_chart_data.append({
            "id": gt.id,
            "name": gt.name,
            "code": gt.code or gt.name[:6],
            "sticker_color": _clean_hex_color(gt.sticker_color, "#3b82f6"),
            "chart_color": type_palette[idx % len(type_palette)],
            "pending": pending_c,
            "approved": approved_c,
            "rejected": rejected_c,
            "total": pending_c + approved_c + rejected_c,
        })

    # Include requests whose GatepassType was later deleted/deactivated so totals stay consistent
    extra_names = {}
    for r in all_site_rows:
        if r.gatepass_type_id not in known_type_ids:
            bucket = extra_names.setdefault(r.gatepass_type_name or "Other", {"pending": 0, "approved": 0, "rejected": 0})
            if r.status in bucket:
                bucket[r.status] += 1
    for ename, counts in extra_names.items():
        idx = len(type_chart_data)
        type_chart_data.append({
            "id": "",
            "name": ename,
            "code": ename[:6],
            "sticker_color": "#94a3b8",
            "chart_color": type_palette[idx % len(type_palette)],
            "pending": counts["pending"],
            "approved": counts["approved"],
            "rejected": counts["rejected"],
            "total": counts["pending"] + counts["approved"] + counts["rejected"],
        })

    month_starts = [_shift_month(today.replace(day=1), -i) for i in range(11, -1, -1)]
    month_map = {
        m.strftime("%Y-%m"): {
            "label": m.strftime("%Y-%m"),
            "full_label": m.strftime("%b %Y"),
            "total": 0,
            "approved": 0,
            "pending": 0,
            "rejected": 0,
        }
        for m in month_starts
    }
    for r in all_site_rows:
        if r.created_at:
            key = r.created_at.strftime("%Y-%m")
            if key in month_map:
                month_map[key]["total"] += 1
                if r.status in ("approved", "pending", "rejected"):
                    month_map[key][r.status] += 1

    expiry_date_map = {}
    for r in expiring_rows:
        d_key = r.valid_till.strftime("%Y-%m-%d")
        entry = expiry_date_map.setdefault(d_key, {"date": d_key, "count": 0, "vehicles": []})
        entry["count"] += 1
        if len(entry["vehicles"]) < 5:
            entry["vehicles"].append(r.vehicle_no)

    approved_non_expired = max(0, site_approved - expired_count)
    chart_payload = {
        "status": [
            {"key": "pending", "label": "Pending", "value": site_pending, "color": "#f59e0b"},
            {"key": "approved", "label": "Approved", "value": approved_non_expired, "color": "#389e3c"},
            {"key": "rejected", "label": "Rejected", "value": site_rejected, "color": "#ef4444"},
            {"key": "expired", "label": "Expired", "value": expired_count, "color": "#9ca3af"},
        ],
        "types": type_chart_data,
        "monthly": list(month_map.values()),
        "expiries": list(expiry_date_map.values()),
        "reports_url": url_for("vehicle_gatepass.reports"),
    }

    return render_template(
        "vehicle_gatepass/dashboard.html",
        stats=stats,
        chart_payload=chart_payload,
        site_pass_title=_site_pass_title(g.site),
    )


def _is_contractor_gatepass_type(gt_name, gt_code=None):
    tname = (gt_name or "").lower()
    tcode = (gt_code or "").lower()
    return (
        "contractor" in tname
        or "hired" in tname
        or "vendor" in tname
        or "cont" in tcode
    )


def _subtract_months(dt, months):
    total_months = dt.year * 12 + (dt.month - 1) - months
    year, month0 = divmod(total_months, 12)
    month = month0 + 1
    last_day = calendar.monthrange(year, month)[1]
    return dt.replace(year=year, month=month, day=min(dt.day, last_day))


def _pass_limit_period_months(site_id):
    raw = get_setting(CODE, "pass_limit_period_months", site_id=site_id)
    if raw is None:
        return 12
    try:
        return max(0, int(raw))
    except (TypeError, ValueError):
        return 12


def _pass_limit_scope_text(period_months):
    if period_months <= 0:
        return "active"
    if period_months == 1:
        return "in the last 1 month"
    return f"in the last {period_months} months"


def _count_user_active_passes(emp_id, site_id, is_contractor=None, period_months=None):
    today = date.today()
    if period_months is None:
        period_months = _pass_limit_period_months(site_id)
    q = (
        GatepassRequest.query
        .options(joinedload(GatepassRequest.gatepass_type))
        .filter(
            GatepassRequest.site_id == site_id,
            GatepassRequest.applicant_id == emp_id,
            GatepassRequest.status.in_(("pending", "approved")),
        )
    )
    if period_months > 0:
        cutoff = _subtract_months(datetime.now(), period_months)
        q = q.filter(GatepassRequest.created_at >= cutoff)
    rows = q.all()
    cnt = 0
    for r in rows:
        if period_months == 0 and r.status == "approved" and r.valid_till and r.valid_till < today:
            continue
        if is_contractor is not None:
            r_code = r.gatepass_type.code if r.gatepass_type else ""
            if _is_contractor_gatepass_type(r.gatepass_type_name, r_code) != is_contractor:
                continue
        cnt += 1
    return cnt


def _type_approval_context(gt):
    if not gt:
        return {}
    tname = (gt.name or "").lower()
    return {
        f"type_{gt.id}": True,
        "is_contractor": _is_contractor_gatepass_type(gt.name, gt.code),
        "is_self": "self" in tname,
        "is_heavy_equipment": "payloader" in tname or "equipment" in tname,
    }


@bp.get("/api/types")
@P("use", "approver", "security", "masters", "reports", "admin")
def api_types():
    types = _active_types(g.site_id)
    return jsonify([t.to_dict() for t in types])


@bp.get("/api/approval-preview")
@P("use", "approver", "admin")
def api_approval_preview():
    sid = g.site_id
    type_id = request.args.get("type_id", type=int)
    gt = db.session.get(GatepassType, type_id) if type_id else None
    if gt and gt.site_id != sid:
        gt = None
    assigned = _bulk_type_approvers([gt.id]).get(gt.id, []) if gt else []
    if assigned:
        names = [e.name for e in assigned if e.employee_id != g.user.employee_id] or [e.name for e in assigned]
        return jsonify({
            "has_chart": True,
            "steps": [{"label": f"{gt.name} Approver", "approvers": names, "note": "", "error": ""}],
        })
    return jsonify({"has_chart": False, "steps": []})


@bp.route("/request", methods=["GET", "POST"])
@bp.route("/new", methods=["GET", "POST"])
@P("use", "approver", "admin")
def request_page():
    sid = g.site_id
    types = _active_types(sid)
    if request.method == "POST":
        type_id = request.form.get("gatepass_type_id", type=int)
        gt = db.session.get(GatepassType, type_id) if type_id else None
        if not gt or gt.site_id != sid or not gt.is_active:
            flash("Please select a valid Gatepass Type for this site.", "error")
            return redirect(url_for("vehicle_gatepass.request_page"))

        vehicle_no = (request.form.get("vehicle_no") or "").strip().upper()
        contact_name = (request.form.get("contact_name") or "").strip()
        contact_email = (request.form.get("contact_email") or "").strip()
        contact_phone = (request.form.get("contact_phone") or "").strip()

        if not vehicle_no or not contact_name or not contact_phone:
            flash("Vehicle Number, Contact Name, and Contact Phone are required.", "error")
            return redirect(url_for("vehicle_gatepass.request_page"))

        if contact_email and not _EMAIL_RE.match(contact_email):
            flash("Enter a valid Contact Email address.", "error")
            return redirect(url_for("vehicle_gatepass.request_page"))

        if len(vehicle_no) > 50 or len(contact_name) > 150 or len(contact_email) > 150 or len(contact_phone) > 50:
            flash("One or more input fields exceed the allowed length.", "error")
            return redirect(url_for("vehicle_gatepass.request_page"))

        if get_setting(CODE, "block_duplicate_vehicle", site_id=sid) and vehicle_no != "UNKNOWN":
            today = date.today()
            norm_vno = _norm_vehicle_no(vehicle_no)
            existing_active = (
                GatepassRequest.query
                .filter(
                    GatepassRequest.site_id == sid,
                    or_(
                        GatepassRequest.status == "pending",
                        GatepassRequest.status == "approved",
                    ),
                )
                .all()
            )
            blocking = next(
                (
                    r for r in existing_active
                    if _norm_vehicle_no(r.vehicle_no) == norm_vno
                    and (r.status == "pending" or r.valid_till is None or r.valid_till >= today)
                ),
                None,
            )
            if blocking:
                flash(
                    f"Vehicle '{vehicle_no}' already has an active {blocking.status_label.lower()} gatepass ({blocking.req_no}).",
                    "error",
                )
                return redirect(url_for("vehicle_gatepass.request_page"))

        is_cont = _is_contractor_gatepass_type(gt.name, gt.code)
        limit_key = "max_passes_contractor" if is_cont else "max_passes_per_person"
        pass_limit = get_setting(CODE, limit_key, site_id=sid)
        period_months = _pass_limit_period_months(sid)
        if pass_limit is not None and int(pass_limit) > 0:
            active_cnt = _count_user_active_passes(
                g.user.employee_id, sid, is_contractor=is_cont, period_months=period_months
            )
            if active_cnt >= int(pass_limit):
                kind_label = "contractor" if is_cont else "personal"
                scope_text = _pass_limit_scope_text(period_months)
                flash(
                    f"Maximum {kind_label} gatepass limit reached ({active_cnt}/{int(pass_limit)} {scope_text}). "
                    f"Cancel a pending pass or wait until an older pass falls outside the limit period.",
                    "error",
                )
                return redirect(url_for("vehicle_gatepass.request_page"))

        block_past_docs = bool(get_setting(CODE, "block_expired_doc_upload", site_id=sid))
        # Validate all document slots & uploaded files BEFORE creating rows or writing to disk
        pending_uploads = []
        try:
            for slot in gt.doc_schema:
                key = slot["key"]
                label = slot["label"]
                fobj = request.files.get(f"doc_file_{key}")
                has_file = bool(fobj and fobj.filename)
                if slot.get("required") and not has_file:
                    raise ValueError(f"'{label}' PDF upload is required for {gt.name}.")
                if has_file:
                    _validate_upload_doc(fobj, sid)
                    raw_exp = (request.form.get(f"doc_expiry_{key}") or "").strip()
                    exp_date = _parse_date(raw_exp) if slot.get("has_expiry") else None
                    if slot.get("has_expiry") and slot.get("required") and not exp_date:
                        raise ValueError(f"Expiry Date is required for '{label}'.")
                    if slot.get("has_expiry") and raw_exp and not exp_date:
                        raise ValueError(f"Invalid Expiry Date for '{label}'.")
                    if block_past_docs and exp_date and exp_date < date.today():
                        raise ValueError(f"Expiry Date for '{label}' cannot be in the past.")
                    comment = (request.form.get(f"doc_comment_{key}") or "").strip() if slot.get("has_comment") else ""
                    pending_uploads.append((key, label, fobj, exp_date, comment))
        except ValueError as exc:
            flash(str(exc), "error")
            return redirect(url_for("vehicle_gatepass.request_page"))

        # Allocate unique req_no safely with retry on concurrent unique collisions
        req = None
        for attempt in range(5):
            candidate_no = _next_req_no(g.site, offset=attempt)
            candidate_req = GatepassRequest(
                site_id=sid,
                req_no=candidate_no,
                applicant_id=g.user.employee_id,
                gatepass_type_id=gt.id,
                gatepass_type_name=gt.name,
                vehicle_no=vehicle_no,
                contact_name=contact_name,
                contact_email=contact_email,
                contact_phone=contact_phone,
                status="pending",
                submitted_at=datetime.now(),
            )
            try:
                with db.session.begin_nested():
                    db.session.add(candidate_req)
                    db.session.flush()
                req = candidate_req
                break
            except IntegrityError:
                continue

        if req is None:
            db.session.rollback()
            flash("Unable to generate a unique request number right now. Please try again.", "error")
            return redirect(url_for("vehicle_gatepass.request_page"))

        saved_paths = []
        try:
            for key, label, fobj, exp_date, comment in pending_uploads:
                orig_name, rel_path, ctype, dest_path = _save_uploaded_doc(fobj, sid, f"{req.req_no}_{key}")
                saved_paths.append(dest_path)
                db.session.add(GatepassDocument(
                    request_id=req.id,
                    doc_key=key,
                    doc_label=label,
                    expiry_date=exp_date,
                    comment=comment,
                    file_name=orig_name,
                    stored_path=rel_path,
                    content_type=ctype,
                ))

            # Direct Gatepass Type approvers take priority; otherwise site approvers
            assigned_emps = _bulk_type_approvers([gt.id]).get(gt.id, [])
            if assigned_emps:
                recipients = [e for e in assigned_emps if e.employee_id != g.user.employee_id]
                if not recipients:
                    recipients = [a for a in _approver_recipients(sid) if a.employee_id != g.user.employee_id]
                if recipients:
                    db.session.add(ApprovalTask(
                        app_code=CODE,
                        ref_id=req.id,
                        round=1,
                        position=0,
                        label=f"{gt.name} Approval",
                        candidates="," + ",".join(e.employee_id for e in recipients) + ",",
                        status="pending",
                        activated_at=datetime.now(),
                    ))
                    notify(
                        recipients,
                        CODE,
                        req.id,
                        f"Gatepass request {req.req_no} ({req.vehicle_no})",
                        url_for("vehicle_gatepass.approvals_page"),
                        f"{g.user.name} requested {req.gatepass_type_name} for {req.vehicle_no}.",
                        kind="action",
                        email=False,
                    )
                    emails = [e.email for e in recipients if e.email]
                    if emails:
                        send_mail(
                            emails,
                            f"[{g.site.name}] Vehicle Gatepass Request {req.req_no} - {req.vehicle_no}",
                            f"Gatepass Type: {req.gatepass_type_name}\nVehicle Number: {req.vehicle_no}\n"
                            f"Requested By: {g.user.name} ({g.user.employee_id})\nContact: {req.contact_name} / {req.contact_phone}\n",
                        )
            elif req.status == "pending":
                approvers = [a for a in _approver_recipients(sid) if a.employee_id != g.user.employee_id]
                if approvers:
                    notify(
                        approvers,
                        CODE,
                        req.id,
                        f"Gatepass request {req.req_no} ({req.vehicle_no})",
                        url_for("vehicle_gatepass.approvals_page"),
                        f"{g.user.name} requested {req.gatepass_type_name} for {req.vehicle_no}.",
                        kind="action",
                        email=False,
                    )
                emails = [a.email for a in approvers if a.email]
                if emails:
                    send_mail(
                        emails,
                        f"[{g.site.name}] Vehicle Gatepass Request {req.req_no} - {req.vehicle_no}",
                        f"Gatepass Type: {req.gatepass_type_name}\nVehicle Number: {req.vehicle_no}\n"
                        f"Requested By: {g.user.name} ({g.user.employee_id})\nContact: {req.contact_name} / {req.contact_phone}\n",
                    )

            log_activity(CODE, req.id, g.user, "submitted", f"{req.gatepass_type_name} for {req.vehicle_no}")
            db.session.commit()
        except (ValueError, approvals.ApprovalError, IntegrityError) as exc:
            db.session.rollback()
            for p in saved_paths:
                p.unlink(missing_ok=True)
            msg = str(exc) if not isinstance(exc, IntegrityError) else "Concurrent submission conflict; please try again."
            flash(msg, "error")
            return redirect(url_for("vehicle_gatepass.request_page"))

        flash(f"Gatepass request {req.req_no} submitted for {req.vehicle_no}.", "success")
        return redirect(url_for("vehicle_gatepass.my_requests"))

    selected_type_id = request.args.get("type_id", type=int) or (types[0].id if types else None)
    type_approvers_map = _bulk_type_approvers([t.id for t in types])
    has_any_direct = any(type_approvers_map.get(t.id) for t in types)
    approval_plans = {}
    if has_any_direct:
        for t in types:
            assigned = type_approvers_map.get(t.id, [])
            if assigned:
                names = [e.name for e in assigned if e.employee_id != g.user.employee_id] or [e.name for e in assigned]
                approval_plans[t.id] = [{"label": f"{t.name} Approver", "approvers": names, "note": "", "error": ""}]
            else:
                approval_plans[t.id] = []
    period_months = _pass_limit_period_months(sid)
    pass_limits = {
        "personal_active": _count_user_active_passes(
            g.user.employee_id, sid, is_contractor=False, period_months=period_months
        ),
        "personal_limit": int(get_setting(CODE, "max_passes_per_person", site_id=sid) or 0),
        "contractor_active": _count_user_active_passes(
            g.user.employee_id, sid, is_contractor=True, period_months=period_months
        ),
        "contractor_limit": int(get_setting(CODE, "max_passes_contractor", site_id=sid) or 0),
        "period_months": period_months,
        "scope_text": _pass_limit_scope_text(period_months),
    }
    return render_template(
        "vehicle_gatepass/request_form.html",
        types=types,
        types_json=[{**t.to_dict(), "is_contractor": _is_contractor_gatepass_type(t.name, t.code)} for t in types],
        selected_type_id=selected_type_id,
        has_chart=has_any_direct,
        approval_plans=approval_plans,
        site_pass_title=_site_pass_title(g.site),
        allowed_file_types=get_setting(CODE, "allowed_file_types", site_id=sid) or "PDF, PNG & JPG",
        pass_limits=pass_limits,
    )


@bp.get("/my")
@P("use", "approver", "security", "admin")
def my_requests():
    sid = g.site_id
    status_filter = (request.args.get("status") or "all").strip().lower()
    q_text = (request.args.get("q") or "").strip()

    query = GatepassRequest.query.filter_by(site_id=sid, applicant_id=g.user.employee_id)
    if status_filter != "all":
        query = query.filter_by(status=status_filter)
    if q_text:
        like = f"%{q_text}%"
        query = query.filter(
            or_(
                GatepassRequest.vehicle_no.ilike(like),
                GatepassRequest.req_no.ilike(like),
                GatepassRequest.gatepass_type_name.ilike(like),
                GatepassRequest.contact_name.ilike(like),
            )
        )
    rows = query.order_by(GatepassRequest.created_at.desc()).all()
    return render_template(
        "vehicle_gatepass/my_requests.html",
        rows=rows,
        status_filter=status_filter,
        q_text=q_text,
    )


@bp.get("/request/<int:req_id>")
@P("use", "approver", "security", "reports", "print", "admin")
def request_view(req_id):
    req = db.session.get(GatepassRequest, req_id) or abort(404)
    if req.site_id != g.site_id:
        abort(404)
    if not _can_view_request(req, g.user):
        abort(403)
    mark_read(g.user, CODE, req.id)
    db.session.commit()
    tasks = (
        ApprovalTask.query
        .filter_by(app_code=CODE, ref_id=req.id)
        .order_by(ApprovalTask.round.desc(), ApprovalTask.position)
        .all()
    )
    return render_template(
        "vehicle_gatepass/request_view.html",
        req=req,
        tasks=tasks,
        can_approve=_can_approve_req(g.user, req),
        site_pass_title=_site_pass_title(g.site),
    )


@bp.post("/request/<int:req_id>/cancel")
@P("use", "approver", "admin")
def cancel_request(req_id):
    req = db.session.get(GatepassRequest, req_id) or abort(404)
    if req.site_id != g.site_id:
        abort(404)
    if req.applicant_id != g.user.employee_id and not can(g.user, CODE, "admin"):
        abort(403)
    if req.status != "pending":
        flash("Only pending gatepass requests can be cancelled.", "error")
        return redirect(request.referrer or url_for("vehicle_gatepass.request_page"))
    req.status = "cancelled"
    approvals.cancel(CODE, req.id)
    log_activity(CODE, req.id, g.user, "cancelled", "Cancelled by requester")
    db.session.commit()
    flash(f"Gatepass request {req.req_no} cancelled.", "info")
    return redirect(request.referrer or url_for("vehicle_gatepass.request_page"))


@bp.get("/request/<int:req_id>/files")
@P("use", "approver", "security", "reports", "print", "admin")
def request_files_json(req_id):
    req = db.session.get(GatepassRequest, req_id) or abort(404)
    if req.site_id != g.site_id:
        abort(404)
    if not _can_view_request(req, g.user):
        abort(403)
    return jsonify({
        "req_id": req.id,
        "req_no": req.req_no,
        "vehicle_no": req.vehicle_no,
        "files": [
            {
                "id": d.id,
                "doc_key": d.doc_key,
                "doc_label": d.doc_label,
                "file_name": d.file_name,
                "expiry_date": d.expiry_date.strftime("%b. %d, %Y") if d.expiry_date else "-",
                "comment": d.comment or "",
                "url": url_for("vehicle_gatepass.view_file", doc_id=d.id),
            }
            for d in req.documents
        ],
    })


@bp.get("/files/<int:doc_id>")
@P("use", "approver", "security", "reports", "print", "admin")
def view_file(doc_id):
    doc = db.session.get(GatepassDocument, doc_id) or abort(404)
    req = doc.request
    if not req or req.site_id != g.site_id:
        abort(404)
    if not _can_view_request(req, g.user):
        abort(403)
    base_dir = (Path(current_app.instance_path) / "uploads" / "vehicle_gatepass").resolve()
    full_path = (base_dir / doc.stored_path).resolve()
    if not full_path.is_relative_to(base_dir) or not full_path.is_file():
        abort(404)
    ext = full_path.suffix.lower()
    safe_mime = _EXT_MIME_MAP.get(ext, "application/octet-stream")
    resp = send_file(
        full_path,
        mimetype=safe_mime,
        as_attachment=(safe_mime == "application/octet-stream"),
        download_name=doc.file_name,
    )
    resp.headers["X-Content-Type-Options"] = "nosniff"
    return resp


@bp.get("/approvals")
@P("use", "approver", "security", "print", "admin")
def approvals_page():
    sid = g.site_id
    if not _can_open_approvals(g.user, sid):
        abort(403)
    status_filter = (request.args.get("status") or "all").strip().lower()
    type_id = request.args.get("type_id", type=int)
    q_text = (request.args.get("q") or "").strip()

    query = (
        GatepassRequest.query
        .options(joinedload(GatepassRequest.applicant), selectinload(GatepassRequest.documents))
        .filter_by(site_id=sid)
    )
    if status_filter != "all":
        query = query.filter_by(status=status_filter)
    if type_id:
        query = query.filter_by(gatepass_type_id=type_id)
    if q_text:
        like = f"%{q_text}%"
        query = query.filter(
            or_(
                GatepassRequest.vehicle_no.ilike(like),
                GatepassRequest.req_no.ilike(like),
                GatepassRequest.contact_name.ilike(like),
                GatepassRequest.applicant_id.ilike(like),
            )
        )
    all_rows = query.order_by(GatepassRequest.created_at.desc()).all()

    # Pre-fetch approval context in bulk to avoid N+1 queries per row
    all_ids = [r.id for r in all_rows]
    pending_tasks = {}
    task_candidates_by_ref = {}
    if all_ids:
        open_tasks = (
            ApprovalTask.query
            .filter(
                ApprovalTask.app_code == CODE,
                ApprovalTask.ref_id.in_(all_ids),
                ApprovalTask.status == "pending",
            )
            .all()
        )
        for t in open_tasks:
            pending_tasks[t.ref_id] = t
            task_candidates_by_ref.setdefault(t.ref_id, []).append(t.candidates or "")

    admin_enabled = _is_admin_default_approver(sid)
    is_admin = can(g.user, CODE, "admin")
    is_approver = can(g.user, CODE, "approver")
    type_approver_ids = {
        tid: {e.employee_id for e in emps}
        for tid, emps in _bulk_type_approvers([r.gatepass_type_id for r in all_rows if r.gatepass_type_id]).items()
    }
    emp_id = g.user.employee_id

    def _can_approve_fast(r):
        if emp_id == r.applicant_id:
            return False
        assigned_ids = type_approver_ids.get(r.gatepass_type_id)
        if assigned_ids:
            if emp_id in assigned_ids or (admin_enabled and is_admin):
                return True
            return any(f",{emp_id}," in c for c in task_candidates_by_ref.get(r.id, ()))
        if is_admin:
            return admin_enabled
        if is_approver:
            return True
        return any(f",{emp_id}," in c for c in task_candidates_by_ref.get(r.id, ()))

    is_admin_or_sec = is_admin or can(g.user, CODE, "security")
    approvable_ids = set()
    rows = []
    for r in all_rows:
        can_appr = _can_approve_fast(r)
        if is_admin_or_sec or can_appr or (r.status == "approved" and _can_print_req(g.user, r)):
            rows.append(r)
            if can_appr:
                approvable_ids.add(r.id)

    types = GatepassType.query.filter_by(site_id=sid).order_by(GatepassType.name).all()
    return render_template(
        "vehicle_gatepass/approvals.html",
        rows=rows,
        types=types,
        status_filter=status_filter,
        selected_type_id=type_id,
        q_text=q_text,
        pending_tasks=pending_tasks,
        approvable_ids=approvable_ids,
        can_approve=bool(approvable_ids),
        site_pass_title=_site_pass_title(g.site),
    )


@bp.post("/request/<int:req_id>/approve")
@P("use", "approver", "admin")
def approve_request(req_id):
    req = db.session.get(GatepassRequest, req_id) or abort(404)
    if req.site_id != g.site_id:
        abort(404)
    if not _can_approve_req(g.user, req):
        abort(403)
    if req.status != "pending":
        flash("Only pending requests can be approved.", "error")
        return redirect(request.referrer or url_for("vehicle_gatepass.approvals_page"))

    raw_valid_till = (request.form.get("valid_till") or "").strip()
    if raw_valid_till:
        valid_till = _parse_date(raw_valid_till)
        if valid_till is None:
            flash("Enter a valid date for Valid Till.", "error")
            return redirect(request.referrer or url_for("vehicle_gatepass.approvals_page"))
    else:
        valid_till = req.suggested_valid_till
    if get_setting(CODE, "cap_validity_to_doc_expiry", site_id=g.site_id):
        earliest_doc = req.earliest_doc_expiry
        if earliest_doc and valid_till > earliest_doc:
            flash(f"Valid Till cannot exceed earliest uploaded document expiry ({earliest_doc:%d-%m-%Y}).", "error")
            return redirect(request.referrer or url_for("vehicle_gatepass.approvals_page"))
    max_val_days = get_setting(CODE, "max_validity_days", site_id=g.site_id)
    if max_val_days and int(max_val_days) > 0:
        max_allowed = date.today() + timedelta(days=int(max_val_days))
        if valid_till > max_allowed:
            flash(f"Valid Till cannot exceed {int(max_val_days)} days from today ({max_allowed:%d-%m-%Y}).", "error")
            return redirect(request.referrer or url_for("vehicle_gatepass.approvals_page"))
    now = datetime.now()
    # Atomic state guard prevents concurrent double-approval races
    updated = (
        GatepassRequest.query
        .filter_by(id=req.id, site_id=g.site_id, status="pending")
        .update({
            "status": "approved",
            "valid_till": valid_till,
            "rejection_comment": None,
            "decided_by_id": g.user.employee_id,
            "decided_at": now,
        })
    )
    if not updated:
        db.session.rollback()
        flash("Only pending requests can be approved.", "error")
        return redirect(request.referrer or url_for("vehicle_gatepass.approvals_page"))
    db.session.refresh(req)

    # Complete any open approval tasks cleanly if org-chart was active
    open_tasks = ApprovalTask.query.filter(
        ApprovalTask.app_code == CODE,
        ApprovalTask.ref_id == req.id,
        ApprovalTask.status.in_(("waiting", "pending")),
    ).all()
    for t in open_tasks:
        t.status = "approved"
        t.acted_by_id = g.user.employee_id
        t.acted_at = datetime.now()

    if req.applicant:
        notify(
            [req.applicant],
            CODE,
            req.id,
            f"Gatepass {req.req_no} approved",
            url_for("vehicle_gatepass.request_view", req_id=req.id),
            f"Approved till {valid_till:%B %d, %Y} for {req.vehicle_no}.",
            email=False,
        )
        if req.applicant.email or req.contact_email:
            rcpts = [e for e in {req.applicant.email, req.contact_email} if e]
            send_mail(
                rcpts,
                f"[{g.site.name}] Vehicle Gatepass Approved: {req.vehicle_no} ({req.req_no})",
                f"Your {req.gatepass_type_name} request ({req.req_no}) for vehicle {req.vehicle_no} "
                f"has been approved till {valid_till:%d-%m-%Y}.\n",
            )

    log_activity(CODE, req.id, g.user, "approved", f"Valid till {valid_till:%d-%m-%Y}")
    db.session.commit()
    flash(f"Gatepass {req.req_no} ({req.vehicle_no}) approved till {valid_till:%B %d, %Y}.", "success")
    return redirect(request.referrer or url_for("vehicle_gatepass.approvals_page"))


@bp.post("/request/<int:req_id>/reject")
@P("use", "approver", "admin")
def reject_request(req_id):
    req = db.session.get(GatepassRequest, req_id) or abort(404)
    if req.site_id != g.site_id:
        abort(404)
    if not _can_approve_req(g.user, req):
        abort(403)
    if req.status != "pending":
        flash("Only pending requests can be rejected.", "error")
        return redirect(request.referrer or url_for("vehicle_gatepass.approvals_page"))

    comment = (request.form.get("rejection_comment") or "").strip()
    if not comment:
        flash("Please provide a Rejection Comment.", "error")
        return redirect(request.referrer or url_for("vehicle_gatepass.approvals_page"))

    now = datetime.now()
    updated = (
        GatepassRequest.query
        .filter_by(id=req.id, site_id=g.site_id, status="pending")
        .update({
            "status": "rejected",
            "rejection_comment": comment,
            "decided_by_id": g.user.employee_id,
            "decided_at": now,
        })
    )
    if not updated:
        db.session.rollback()
        flash("Only pending requests can be rejected.", "error")
        return redirect(request.referrer or url_for("vehicle_gatepass.approvals_page"))
    db.session.refresh(req)

    open_tasks = ApprovalTask.query.filter(
        ApprovalTask.app_code == CODE,
        ApprovalTask.ref_id == req.id,
        ApprovalTask.status.in_(("waiting", "pending")),
    ).all()
    for t in open_tasks:
        t.status = "rejected"
        t.remarks = comment
        t.acted_by_id = g.user.employee_id
        t.acted_at = datetime.now()

    if req.applicant:
        notify(
            [req.applicant],
            CODE,
            req.id,
            f"Gatepass {req.req_no} rejected",
            url_for("vehicle_gatepass.request_view", req_id=req.id),
            f"Vehicle {req.vehicle_no} rejected: {comment}",
            email=False,
        )
        if req.applicant.email or req.contact_email:
            rcpts = [e for e in {req.applicant.email, req.contact_email} if e]
            send_mail(
                rcpts,
                f"[{g.site.name}] Vehicle Gatepass Rejected: {req.vehicle_no} ({req.req_no})",
                f"Your {req.gatepass_type_name} request ({req.req_no}) for vehicle {req.vehicle_no} "
                f"was rejected.\nReason: {comment}\n",
            )

    log_activity(CODE, req.id, g.user, "rejected", comment)
    db.session.commit()
    flash(f"Gatepass {req.req_no} ({req.vehicle_no}) rejected.", "info")
    return redirect(request.referrer or url_for("vehicle_gatepass.approvals_page"))


@bp.get("/request/<int:req_id>/sticker")
@P("use", "approver", "security", "reports", "print", "admin")
def sticker_single(req_id):
    req = db.session.get(GatepassRequest, req_id) or abort(404)
    if req.site_id != g.site_id:
        abort(404)
    if not _can_view_request(req, g.user) or not _can_print_req(g.user, req):
        abort(403)
    if req.status != "approved":
        flash("Stickers can only be printed for approved gatepasses.", "error")
        return redirect(url_for("vehicle_gatepass.request_view", req_id=req.id))
    return render_template(
        "vehicle_gatepass/sticker_print.html",
        passes=[req],
        site_pass_title=_site_pass_title(g.site),
        sticker_style=_sticker_style(g.site_id),
        pass_styles={req.id: _get_type_style(req.gatepass_type_id, g.site_id)},
    )


@bp.get("/print")
@P("use", "approver", "security", "reports", "print", "admin")
def print_approved():
    sid = g.site_id
    if not _can_print_bulk(g.user, sid):
        abort(403)
    ids_raw = request.args.getlist("ids")
    query = GatepassRequest.query.filter_by(site_id=sid, status="approved")
    if ids_raw:
        ids = [int(x) for x in ids_raw if x.isdigit()]
        if ids:
            query = query.filter(GatepassRequest.id.in_(ids))
    type_id = request.args.get("type_id", type=int)
    if type_id:
        query = query.filter_by(gatepass_type_id=type_id)
    passes = [
        p for p in query.order_by(GatepassRequest.decided_at.desc(), GatepassRequest.id.desc()).all()
        if _can_print_req(g.user, p)
    ]
    base_style = _sticker_style(sid)
    styles_by_type = _bulk_type_styles([p.gatepass_type_id for p in passes], sid)
    return render_template(
        "vehicle_gatepass/sticker_print.html",
        passes=passes,
        site_pass_title=_site_pass_title(g.site),
        sticker_style=base_style,
        pass_styles={p.id: styles_by_type.get(p.gatepass_type_id, base_style) for p in passes},
    )


@bp.route("/masters", methods=["GET", "POST"])
@P("masters", "admin")
def masters_page():
    sid = g.site_id
    if request.method == "POST":
        action = request.form.get("action")
        if action in ("create", "update"):
            type_id = request.form.get("type_id", type=int)
            name = (request.form.get("name") or "").strip()
            code = (request.form.get("code") or "").strip().upper()
            description = (request.form.get("description") or "").strip()
            sticker_color = _clean_hex_color(request.form.get("sticker_color"), "#ffff00")
            sticker_text_color = _clean_hex_color(request.form.get("sticker_text_color"), "#000000")
            validity_days = request.form.get("default_validity_days", type=int) or 365
            layout_submitted = request.form.get("layout_fields_present") == "1"
            type_style_payload = {
                "font": (request.form.get("type_sticker_font") or "Arial, Helvetica, sans-serif").strip(),
                "font_size": request.form.get("type_sticker_font_size", type=int) or 15,
                "font_bold": request.form.get("type_sticker_bold") == "1",
                "layout_shape": request.form.get("type_layout_shape") or "circle",
                "sticker_size": request.form.get("type_sticker_size") or "md",
                "border_width": request.form.get("type_border_width", type=int) or 0,
                "border_color": request.form.get("type_border_color") or "#000000",
                "text_align": request.form.get("type_text_align") or "center",
            }
            if layout_submitted:
                for flag in ("show_site", "show_email", "show_name", "show_phone", "show_valid_till", "show_req_no"):
                    type_style_payload[flag] = request.form.get(f"type_{flag}") == "1"
            else:
                for flag in ("show_site", "show_email", "show_name", "show_phone", "show_valid_till", "show_req_no"):
                    if f"type_{flag}" in request.form:
                        type_style_payload[flag] = request.form.get(f"type_{flag}") == "1"

            if not name:
                flash("Gatepass Type name is required.", "error")
                return redirect(url_for("vehicle_gatepass.masters_page"))
            if len(name) > 150 or len(code) > 50 or len(description) > 255:
                flash("Gatepass Type fields exceed the maximum allowed length.", "error")
                return redirect(url_for("vehicle_gatepass.masters_page"))

            # Build document schema from dynamic JSON payload or fallback checkboxes
            doc_schema = []
            raw_json = (request.form.get("doc_schema_json") or "").strip()
            if raw_json:
                try:
                    parsed = json.loads(raw_json)
                    if isinstance(parsed, list):
                        seen_keys = set()
                        for idx, item in enumerate(parsed):
                            lbl = (item.get("label") or "").strip()
                            if not lbl:
                                continue
                            raw_k = (item.get("key") or lbl).strip().lower()
                            clean_k = "".join(ch if ch.isalnum() else "_" for ch in raw_k).strip("_") or f"doc_{idx + 1}"
                            base_k = clean_k
                            n = 2
                            while clean_k in seen_keys:
                                clean_k = f"{base_k}_{n}"
                                n += 1
                            seen_keys.add(clean_k)
                            doc_schema.append({
                                "key": clean_k,
                                "label": lbl,
                                "required": bool(item.get("required")),
                                "has_expiry": bool(item.get("has_expiry")),
                                "has_comment": bool(item.get("has_comment")),
                            })
                except (TypeError, ValueError):
                    doc_schema = []
            if not doc_schema:
                for base in DEFAULT_DOC_SCHEMA:
                    k = base["key"]
                    if request.form.get(f"doc_enabled_{k}") == "1":
                        lbl = (request.form.get(f"doc_label_{k}") or base["label"]).strip() or base["label"]
                        doc_schema.append({
                            "key": k,
                            "label": lbl,
                            "required": request.form.get(f"doc_required_{k}") == "1",
                            "has_expiry": request.form.get(f"doc_expiry_{k}") == "1",
                            "has_comment": request.form.get(f"doc_comment_{k}") == "1",
                        })
            if not doc_schema:
                doc_schema = list(DEFAULT_DOC_SCHEMA)

            dup_q = GatepassType.query.filter_by(site_id=sid, name=name)
            if type_id:
                dup_q = dup_q.filter(GatepassType.id != type_id)
            if dup_q.first():
                flash(f"Gatepass Type '{name}' already exists for this site.", "error")
                return redirect(url_for("vehicle_gatepass.masters_page"))

            if action == "create":
                gt = GatepassType(
                    site_id=sid,
                    name=name,
                    code=code,
                    description=description,
                    sticker_color=sticker_color,
                    sticker_text_color=sticker_text_color,
                    default_validity_days=max(1, validity_days),
                    required_docs_json=json.dumps(doc_schema),
                    is_active=True,
                )
                db.session.add(gt)
                db.session.flush()
                _save_type_style(gt.id, type_style_payload)
                _save_type_approvers(gt.id, request.form.getlist("type_approver_ids"))
                db.session.commit()
                flash(f"Added Gatepass Type '{name}' for {g.site.name}.", "success")
            else:
                gt = db.session.get(GatepassType, type_id) or abort(404)
                if gt.site_id != sid:
                    abort(404)
                gt.name = name
                gt.code = code
                gt.description = description
                gt.sticker_color = sticker_color
                gt.sticker_text_color = sticker_text_color
                gt.default_validity_days = max(1, validity_days)
                gt.required_docs_json = json.dumps(doc_schema)
                _save_type_style(gt.id, type_style_payload)
                _save_type_approvers(gt.id, request.form.getlist("type_approver_ids"))
                db.session.commit()
                flash(f"Updated Gatepass Type '{name}'.", "success")
        elif action == "toggle":
            type_id = request.form.get("type_id", type=int)
            gt = db.session.get(GatepassType, type_id) or abort(404)
            if gt.site_id != sid:
                abort(404)
            gt.is_active = not gt.is_active
            db.session.commit()
            flash(f"Gatepass Type '{gt.name}' {'activated' if gt.is_active else 'deactivated'}.", "info")
        elif action == "delete":
            type_id = request.form.get("type_id", type=int)
            gt = db.session.get(GatepassType, type_id) or abort(404)
            if gt.site_id != sid:
                abort(404)
            name = gt.name
            # Preserve historical requests by detaching the FK reference before deleting the type
            GatepassRequest.query.filter_by(gatepass_type_id=gt.id).update({"gatepass_type_id": None})
            style_row = db.session.get(AppSetting, (CODE, f"type_style_{gt.id}"))
            if style_row:
                db.session.delete(style_row)
            app_row = db.session.get(AppSetting, (CODE, f"type_approvers_{gt.id}"))
            if app_row:
                db.session.delete(app_row)
            db.session.delete(gt)
            db.session.commit()
            flash(f"Deleted Gatepass Type '{name}'.", "info")
        elif action == "copy_from_site":
            src_site_id = request.form.get("source_site_id", type=int)
            if not src_site_id or src_site_id == sid:
                flash("Select another site to copy Gatepass Types from.", "error")
            else:
                src_types = GatepassType.query.filter_by(site_id=src_site_id).order_by(GatepassType.id).all()
                added = 0
                for st in src_types:
                    if GatepassType.query.filter_by(site_id=sid, name=st.name).first():
                        continue
                    new_gt = GatepassType(
                        site_id=sid,
                        name=st.name,
                        code=st.code,
                        description=st.description,
                        sticker_color=st.sticker_color,
                        sticker_text_color=st.sticker_text_color,
                        default_validity_days=st.default_validity_days,
                        required_docs_json=st.required_docs_json,
                        is_active=st.is_active,
                    )
                    db.session.add(new_gt)
                    db.session.flush()
                    st_style = _get_type_style(st.id, src_site_id)
                    _save_type_style(new_gt.id, st_style)
                    added += 1
                db.session.commit()
                flash(f"Copied {added} Gatepass Type(s) to {g.site.name}.", "success" if added else "info")
        return redirect(url_for("vehicle_gatepass.masters_page"))

    types = GatepassType.query.filter_by(site_id=sid).order_by(GatepassType.id).all()
    base_style = _sticker_style(sid)
    styles_by_type = _bulk_type_styles([t.id for t in types], sid)
    approvers_by_type = _bulk_type_approvers([t.id for t in types])
    type_styles = {t.id: styles_by_type.get(t.id, base_style) for t in types}
    type_dicts = {}
    for t in types:
        d = t.to_dict()
        d["style"] = type_styles[t.id]
        d["approvers"] = [
            {"id": e.employee_id, "name": e.name}
            for e in approvers_by_type.get(t.id, [])
        ]
        type_dicts[t.id] = d
    site_emps = (
        Employee.query
        .filter(emp_in_site(sid, include_unassigned=True))
        .order_by(Employee.name)
        .all()
    )
    site_employees = [
        {"id": e.employee_id, "name": e.name, "dept": e.department or ""}
        for e in site_emps if e.is_active
    ]
    other_sites = Site.query.filter(Site.id != sid, Site.is_active.is_(True)).order_by(Site.name).all()
    return render_template(
        "vehicle_gatepass/masters.html",
        types=types,
        type_styles=type_styles,
        type_approvers=approvers_by_type,
        type_dicts=type_dicts,
        site_employees=site_employees,
        other_sites=other_sites,
        default_docs=DEFAULT_DOC_SCHEMA,
        font_choices=STICKER_FONT_CHOICES,
        sticker_style=_sticker_style(sid),
        request_prefix=_request_prefix(g.site),
        request_year=datetime.now().year,
        sample_req_no=_sample_req_no(g.site),
    )


@bp.get("/reports")
@P("reports", "approver", "security", "admin")
def reports():
    sid = g.site_id
    status_filter = (request.args.get("status") or "all").strip().lower()
    type_id = request.args.get("type_id", type=int)
    from_d = _parse_date(request.args.get("from_date"))
    to_d = _parse_date(request.args.get("to_date"))

    query = GatepassRequest.query.options(joinedload(GatepassRequest.applicant)).filter_by(site_id=sid)
    if status_filter != "all":
        query = query.filter_by(status=status_filter)
    if type_id:
        query = query.filter_by(gatepass_type_id=type_id)
    if from_d:
        query = query.filter(GatepassRequest.created_at >= datetime.combine(from_d, datetime.min.time()))
    if to_d:
        query = query.filter(GatepassRequest.created_at <= datetime.combine(to_d, datetime.max.time()))

    rows = query.order_by(GatepassRequest.created_at.desc()).all()

    if request.args.get("export") == "csv":
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow([
            "Req No", "Site", "Gatepass Type", "Vehicle Number",
            "Contact Name", "Contact Email", "Contact Phone",
            "Requested By", "Status", "Created On", "Valid Till", "Rejection Comment",
        ])
        site_name = g.site.name if g.site else ""
        site_code = (g.site.code if g.site and g.site.code else "site")
        for r in rows:
            w.writerow([
                _csv_safe(r.req_no),
                _csv_safe(site_name),
                _csv_safe(r.gatepass_type_name),
                _csv_safe(r.vehicle_no),
                _csv_safe(r.contact_name),
                _csv_safe(r.contact_email or ""),
                _csv_safe(r.contact_phone),
                _csv_safe(r.applicant.label if r.applicant else r.applicant_id),
                _csv_safe(r.status_label),
                r.created_at.strftime("%Y-%m-%d %H:%M"),
                r.valid_till.strftime("%Y-%m-%d") if r.valid_till else "",
                _csv_safe(r.rejection_comment or ""),
            ])
        return Response(
            buf.getvalue(),
            mimetype="text/csv",
            headers={"Content-Disposition": f"attachment; filename=vehicle_gatepass_{site_code}_{date.today():%Y%m%d}.csv"},
        )

    types = GatepassType.query.filter_by(site_id=sid).order_by(GatepassType.name).all()
    return render_template(
        "vehicle_gatepass/reports.html",
        rows=rows,
        types=types,
        status_filter=status_filter,
        selected_type_id=type_id,
        from_date=from_d.strftime("%Y-%m-%d") if from_d else "",
        to_date=to_d.strftime("%Y-%m-%d") if to_d else "",
    )


def _seed_demo():
    """Ensure default 'use -> all' grant exists for every active site."""
    for site in Site.query.filter_by(is_active=True).order_by(Site.id).all():
        if not AppGrant.query.filter_by(site_id=site.id, app_code=CODE, permission="use").first():
            db.session.add(AppGrant(site_id=site.id, app_code=CODE, permission="use", subject_type="all", subject_value=""))











