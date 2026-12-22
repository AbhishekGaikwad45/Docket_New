"""Generic bootstrap helper: `flask seed-demo`. Safe to run more than once for any configured sites."""
from core.db import db
from core.models import Employee, Site, ensure_site_admin_account
from core.registry import APPS


def seed():
    sites = Site.query.filter_by(is_active=True).order_by(Site.id).all()

    admin = db.session.get(Employee, "admin") or Employee(employee_id="admin", name="Administrator", source="manual")
    admin.is_superadmin, admin.status = True, "Active"
    if sites and not admin.site_id:
        admin.site_id = sites[0].id
    if not admin.password_hash:
        admin.set_password("admin123")
    db.session.add(admin)

    for site in sites:
        ensure_site_admin_account(site)
    db.session.flush()

    for appdef in APPS.values():
        if appdef.seed_demo:
            appdef.seed_demo()
    db.session.commit()
