from flask import g

from core.db import db
from core.models import AppGrant, ApprovalNode, Employee, Site, emp_in_site
from core.registry import APPS, get_setting, is_app_enabled_for_site


def permissions_of(emp, app_code, site_id=None):
    """Set of permissions emp holds in app_code (cached for the request)."""
    if emp is None:
        return set()
    sid = site_id if site_id is not None else getattr(g, "site_id", None)
    cache = g.setdefault("_perm_cache", {})
    key = (emp.employee_id, app_code, sid)
    if key not in cache:
        if emp.is_superadmin or (emp.is_site_admin and (sid is None or emp.belongs_to_site(sid))):
            perms = set(APPS[app_code].all_permissions)
        else:
            q = AppGrant.query.filter_by(app_code=app_code)
            if sid is not None:
                q = q.filter((AppGrant.site_id == sid) | (AppGrant.site_id.is_(None)))
            matched = {gr.permission for gr in q if gr.matches(emp, site_id=sid)}
            if "admin" in matched:
                perms = set(APPS[app_code].all_permissions)
            else:
                if "deny_use" in matched:
                    matched.discard("use")
                matched.discard("deny_use")
                perms = matched
        cache[key] = perms
    return cache[key]


def can(emp, app_code, perm, site_id=None):
    return perm in permissions_of(emp, app_code, site_id=site_id)


def visible_apps(emp):
    """Apps to show on the home grid: any permission (or app-specific visibility), and live."""
    sid = getattr(g, "site_id", None)
    out = []
    for app in APPS.values():
        perms = permissions_of(emp, app.code)
        site_live = is_app_enabled_for_site(app.code, sid)
        allow_offline_admin = (not app.strict_site_enablement) and ("admin" in perms)
        if app.is_visible is not None:
            has_access = bool(perms) or (not app.require_explicit_perm_for_visible)
            if has_access and app.is_visible(emp, sid) and (site_live or allow_offline_admin):
                out.append(app)
            continue
        if perms and (site_live or allow_offline_admin):
            out.append(app)
    return out


def holders(app_code, perm, site_id=None):
    """Active employees explicitly granted perm (department/employee/email grants; 'all' is ignored)."""
    people = {}
    sid = site_id if site_id is not None else getattr(g, "site_id", None)
    q = AppGrant.query.filter_by(app_code=app_code, permission=perm)
    if sid is not None:
        q = q.filter((AppGrant.site_id == sid) | (AppGrant.site_id.is_(None)))
    for gr in q:
        if gr.subject_type == "employee":
            eq = Employee.query.filter_by(employee_id=gr.subject_value)
            if sid is not None:
                eq = eq.filter(emp_in_site(sid, include_unassigned=True))
            found = eq.all()
        elif gr.subject_type == "department":
            eq = Employee.query.filter_by(department=gr.subject_value)
            if sid is not None:
                eq = eq.filter(emp_in_site(sid, include_unassigned=True))
            found = eq.all()
        elif gr.subject_type == "email":
            eq = Employee.query.filter(Employee.email.ilike(gr.subject_value))
            if sid is not None:
                eq = eq.filter(emp_in_site(sid, include_unassigned=True))
            found = eq.all()
        else:
            found = []
        people.update({e.employee_id: e for e in found if e.is_active})
    if perm == "use":
        dq = AppGrant.query.filter_by(app_code=app_code, permission="deny_use", subject_type="employee")
        if sid is not None:
            dq = dq.filter((AppGrant.site_id == sid) | (AppGrant.site_id.is_(None)))
        for gr in dq:
            people.pop(gr.subject_value, None)
    return list(people.values())


def holder_emails(app_code, perm, site_id=None):
    """List of all recipient email strings (from employee records and direct email grants) for a permission."""
    emails = set()
    sid = site_id if site_id is not None else getattr(g, "site_id", None)
    q = AppGrant.query.filter_by(app_code=app_code, permission=perm)
    if sid is not None:
        q = q.filter((AppGrant.site_id == sid) | (AppGrant.site_id.is_(None)))

    for gr in q:
        if gr.subject_type == "email":
            em = (gr.subject_value or "").strip().lower()
            if em and "@" in em:
                emails.add(em)
        elif gr.subject_type == "employee":
            emp = Employee.query.filter_by(employee_id=gr.subject_value).first()
            if emp and emp.is_active and emp.email:
                if sid is None or not emp.all_site_ids or emp.belongs_to_site(sid):
                    emails.add(emp.email.strip().lower())
        elif gr.subject_type == "department":
            eq = Employee.query.filter_by(department=gr.subject_value, is_active=True)
            if sid is not None:
                eq = eq.filter(emp_in_site(sid, include_unassigned=True))
            for emp in eq:
                if emp.email:
                    emails.add(emp.email.strip().lower())

    return sorted(list(emails))


def user_switchable_sites(emp):
    """Active Site objects accessible to emp for top-bar site switching."""
    if emp is None:
        return []
    if emp.is_superadmin:
        return Site.query.filter_by(is_active=True).order_by(Site.name).all()
    allowed_ids = set(emp.all_site_ids)
    grant_sites = (
        AppGrant.query
        .filter_by(subject_type="employee", subject_value=emp.employee_id)
        .filter(AppGrant.permission != "deny_use")
        .filter(AppGrant.site_id.isnot(None))
        .all()
    )
    allowed_ids.update(gr.site_id for gr in grant_sites if gr.site_id)
    node_sites = (
        ApprovalNode.query
        .filter(ApprovalNode.members.any(Employee.employee_id == emp.employee_id))
        .filter(ApprovalNode.site_id.isnot(None))
        .all()
    )
    allowed_ids.update(n.site_id for n in node_sites if n.site_id)
    if not allowed_ids:
        return []
    return Site.query.filter(Site.is_active.is_(True), Site.id.in_(allowed_ids)).order_by(Site.name).all()


def site_enabled_modules(site_id):
    """Built-in modules with per-employee site access toggles currently enabled for site_id."""
    return [
        app for app in APPS.values()
        if app.site_configurable and app.show_in_employee_site_modules and is_app_enabled_for_site(app.code, site_id)
    ]


def _use_grants_for_site(app_code, site_id=None):
    """Fetch 'use' and 'deny_use' AppGrants applicable to (app_code, site_id)."""
    q = AppGrant.query.filter(
        AppGrant.app_code == app_code,
        AppGrant.permission.in_(("use", "deny_use")),
    )
    if site_id is not None:
        q = q.filter((AppGrant.site_id == site_id) | (AppGrant.site_id.is_(None)))
    return q.all()


def _apply_emp_use_delta(emp, app_code, site_id, allow, direct_grant, deny_grant, group_grants, global_direct):
    """Reconcile direct/deny AppGrants for one employee's 'use' access on site_id."""
    if emp.is_superadmin or emp.is_site_admin:
        return
    inherited = any(gr.matches(emp, site_id=site_id) for gr in group_grants) or global_direct
    if allow:
        if deny_grant is not None:
            db.session.delete(deny_grant)
        if not inherited and direct_grant is None:
            db.session.add(AppGrant(
                app_code=app_code, permission="use", subject_type="employee",
                subject_value=emp.employee_id, site_id=site_id,
            ))
    else:
        if direct_grant is not None:
            db.session.delete(direct_grant)
        if inherited and deny_grant is None:
            db.session.add(AppGrant(
                app_code=app_code, permission="deny_use", subject_type="employee",
                subject_value=emp.employee_id, site_id=site_id,
            ))
        elif not inherited and deny_grant is not None:
            db.session.delete(deny_grant)


def use_access_state(emp, app_code, site_id=None, grants=None):
    """Return {'allowed', 'direct', 'group', 'denied'} for emp's 'use' access on (app_code, site_id)."""
    rows = grants if grants is not None else _use_grants_for_site(app_code, site_id)
    if emp is None:
        group = any(gr.permission == "use" and gr.subject_type == "all" for gr in rows)
        return {"allowed": group, "direct": False, "group": group, "denied": False}
    if emp.is_superadmin or (emp.is_site_admin and (site_id is None or emp.belongs_to_site(site_id))):
        return {"allowed": True, "direct": False, "group": True, "denied": False}
    direct = any(
        gr.permission == "use" and gr.subject_type == "employee" and gr.subject_value == emp.employee_id
        and (site_id is None or gr.site_id == site_id or gr.site_id is None)
        for gr in rows
    )
    group = any(
        gr.permission == "use" and gr.subject_type != "employee" and gr.matches(emp, site_id=site_id)
        for gr in rows
    )
    denied = any(
        gr.permission == "deny_use" and gr.subject_type == "employee" and gr.subject_value == emp.employee_id
        and (site_id is None or gr.site_id == site_id or gr.site_id is None)
        for gr in rows
    )
    return {"allowed": (direct or group) and not denied, "direct": direct, "group": group, "denied": denied}


def set_employee_use_access(emp, app_code, site_id, allow):
    """Update a single employee's 'use' access for (app_code, site_id)."""
    rows = _use_grants_for_site(app_code, site_id)
    direct = next(
        (gr for gr in rows if gr.permission == "use" and gr.subject_type == "employee"
         and gr.subject_value == emp.employee_id and gr.site_id == site_id),
        None,
    )
    deny = next(
        (gr for gr in rows if gr.permission == "deny_use" and gr.subject_type == "employee"
         and gr.subject_value == emp.employee_id and gr.site_id == site_id),
        None,
    )
    global_direct = any(
        gr.permission == "use" and gr.subject_type == "employee"
        and gr.subject_value == emp.employee_id and gr.site_id is None
        for gr in rows
    ) if site_id is not None else False
    group_grants = [gr for gr in rows if gr.permission == "use" and gr.subject_type != "employee"]
    _apply_emp_use_delta(emp, app_code, site_id, allow, direct, deny, group_grants, global_direct)


def sync_module_employee_access(app_code, site_id, employees, allowed_emp_ids):
    """Bulk-reconcile 'use' access across employees for (app_code, site_id) in one query."""
    rows = _use_grants_for_site(app_code, site_id)
    direct_map = {
        gr.subject_value: gr for gr in rows
        if gr.permission == "use" and gr.subject_type == "employee" and gr.site_id == site_id
    }
    deny_map = {
        gr.subject_value: gr for gr in rows
        if gr.permission == "deny_use" and gr.subject_type == "employee" and gr.site_id == site_id
    }
    global_direct_ids = {
        gr.subject_value for gr in rows
        if gr.permission == "use" and gr.subject_type == "employee" and gr.site_id is None
    } if site_id is not None else set()
    group_grants = [gr for gr in rows if gr.permission == "use" and gr.subject_type != "employee"]
    for emp in employees:
        _apply_emp_use_delta(
            emp, app_code, site_id, emp.employee_id in allowed_emp_ids,
            direct_map.get(emp.employee_id), deny_map.get(emp.employee_id),
            group_grants, emp.employee_id in global_direct_ids,
        )
