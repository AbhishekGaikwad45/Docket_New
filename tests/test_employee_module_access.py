"""Tests for per-employee access to site-enabled modules (guest_house, vehicle_req)."""
import pytest

from app import create_app
from core.access import user_switchable_sites
from core.db import db
from tests.demo_seed import seed
from core.models import AppGrant, Employee, Site, site_admin_id_for


@pytest.fixture()
def app(tmp_path):
    app = create_app({
        "SQLALCHEMY_DATABASE_URI": f"sqlite:///{tmp_path / 'emp_mod_access.db'}",
        "CSRF_ENABLED": False,
        "TESTING": True,
        "SERVER_NAME": "localhost",
    })
    with app.app_context():
        db.create_all()
        seed()
        yield app


def as_user(client, emp_id, site_id=None):
    with client.session_transaction() as s:
        s.clear()
        s["emp_id"] = emp_id
        if site_id is not None:
            s["active_site_id"] = site_id
    return client


def test_employee_edit_module_access_with_everyone_default(app):
    """Admin can untick/retick site-enabled modules on Employee Edit without locking out peers."""
    site_jgd = Site.query.filter_by(code="5110").one()
    site_dhr = Site.query.filter_by(code="5130").one()
    c = app.test_client()

    # Employee 1007 belongs to Jaigarh (5110) where both guest_house and vehicle_req are enabled
    edit_html = as_user(c, "admin", site_jgd.id).get("/admin/employees/1007").get_data(as_text=True)
    assert "Site Modules Access" in edit_html
    assert "Guest Requisition Form" in edit_html
    assert "Vehicle Requisition" in edit_html

    # Initially 1007 sees both modules on Home and can open Vehicle Requisition
    home_before = as_user(c, "1007", site_jgd.id).get("/").get_data(as_text=True)
    assert "Guest Requisition Form" in home_before
    assert "Vehicle Requisition" in home_before
    assert as_user(c, "1007", site_jgd.id).get("/apps/vehicle_req/new").status_code == 200

    # Untick Vehicle Requisition for 1007 via Employee Edit
    res = as_user(c, "admin", site_jgd.id).post("/admin/employees/1007", data={
        "name": "Rahul Joshi",
        "designation": "Officer",
        "department": "Marine Operations",
        "email": "rahul@example.com",
        "site_id": str(site_jgd.id),
        "has_site_ids": "1",
        "site_ids": [str(site_jgd.id)],
        "status": "Active",
        "has_site_modules_section": "1",
        "module_access_site_id": str(site_jgd.id),
        "site_module_codes": ["guest_house"],
    })
    assert res.status_code == 302

    # 1007 no longer sees Vehicle Requisition and gets 403, while Guest House stays available
    home_after = as_user(c, "1007", site_jgd.id).get("/").get_data(as_text=True)
    assert "Guest Requisition Form" in home_after
    assert "Vehicle Requisition" not in home_after
    assert as_user(c, "1007", site_jgd.id).get("/apps/vehicle_req/new").status_code == 403
    assert as_user(c, "1007", site_jgd.id).get("/apps/guest_house/requests/new").status_code == 200

    # Peer 1009 at the same site still has Vehicle Requisition access
    peer_home = as_user(c, "1009", site_jgd.id).get("/").get_data(as_text=True)
    assert "Vehicle Requisition" in peer_home
    assert as_user(c, "1009", site_jgd.id).get("/apps/vehicle_req/new").status_code == 200

    # Denying 1007 on 5110 must NOT leak Dharamtar (5130) into switchable sites
    emp_1007 = db.session.get(Employee, "1007")
    assert [s.id for s in user_switchable_sites(emp_1007)] == [site_jgd.id]
    assert not AppGrant.query.filter_by(
        app_code="vehicle_req", permission="deny_use", subject_value="1007", site_id=site_dhr.id
    ).first()

    # Re-ticking Vehicle Requisition restores 1007's access
    res2 = as_user(c, "admin", site_jgd.id).post("/admin/employees/1007", data={
        "name": "Rahul Joshi",
        "designation": "Officer",
        "department": "Marine Operations",
        "email": "rahul@example.com",
        "site_id": str(site_jgd.id),
        "has_site_ids": "1",
        "site_ids": [str(site_jgd.id)],
        "status": "Active",
        "has_site_modules_section": "1",
        "module_access_site_id": str(site_jgd.id),
        "site_module_codes": ["guest_house", "vehicle_req"],
    })
    assert res2.status_code == 302
    assert "Vehicle Requisition" in as_user(c, "1007", site_jgd.id).get("/").get_data(as_text=True)
    assert as_user(c, "1007", site_jgd.id).get("/apps/vehicle_req/new").status_code == 200


def test_app_config_employee_access_restrict_and_allow(app):
    """App Configuration Employee Access tab can restrict a module to ticked employees per site."""
    site_jgd = Site.query.filter_by(code="5110").one()
    site_dhr = Site.query.filter_by(code="5130").one()
    db.session.add(Employee(
        employee_id="DHR100", name="Dharamtar User", designation="Officer", department="Operations",
        email="dhr100@example.com", site_id=site_dhr.id, source="manual", status="Active",
    ))
    db.session.commit()
    jgd_admin = site_admin_id_for(site_jgd)
    c = app.test_client()

    # Site admin for Jaigarh can open Employee Access tab for guest_house & vehicle_req
    tab_html = as_user(c, jgd_admin, site_jgd.id).get("/admin/apps/guest_house?tab=emp_access").get_data(as_text=True)
    assert "Restrict to Selected Employees / Depts" in tab_html

    # Restrict guest_house on Jaigarh (5110) to selected employees only — must NOT break Dharamtar (5130)!
    res_restrict = as_user(c, jgd_admin, site_jgd.id).post("/admin/apps/guest_house?tab=emp_access", data={
        "action": "restrict_to_selected",
    })
    assert res_restrict.status_code == 302

    # Tick ONLY 1007 for guest_house on Jaigarh
    res_save = as_user(c, jgd_admin, site_jgd.id).post("/admin/apps/guest_house?tab=emp_access", data={
        "action": "save_emp_access",
        "emp_ids": ["1007"],
    })
    assert res_save.status_code == 302

    # 1007 has access; 1009 does not see Guest Requisition Form and gets 403
    assert "Guest Requisition Form" in as_user(c, "1007", site_jgd.id).get("/").get_data(as_text=True)
    assert as_user(c, "1007", site_jgd.id).get("/apps/guest_house/requests/new").status_code == 200

    assert "Guest Requisition Form" not in as_user(c, "1009", site_jgd.id).get("/").get_data(as_text=True)
    assert as_user(c, "1009", site_jgd.id).get("/apps/guest_house/requests/new").status_code == 403

    # Dharamtar employee DHR100 was NOT affected by Jaigarh restriction
    assert "Guest Requisition Form" in as_user(c, "DHR100", site_dhr.id).get("/").get_data(as_text=True)
    assert as_user(c, "DHR100", site_dhr.id).get("/apps/guest_house/requests/new").status_code == 200

    # Re-open to Everyone on Jaigarh restores 1009
    res_open = as_user(c, jgd_admin, site_jgd.id).post("/admin/apps/guest_house?tab=emp_access", data={
        "action": "allow_everyone",
    })
    assert res_open.status_code == 302
    assert "Guest Requisition Form" in as_user(c, "1009", site_jgd.id).get("/").get_data(as_text=True)
    assert as_user(c, "1009", site_jgd.id).get("/apps/guest_house/requests/new").status_code == 200


def test_disabled_site_modules_hidden_from_admin_applications(app):
    """Apps disabled for a site are hidden on /admin/apps and blocked on /admin/apps/<code> for that site."""
    site_jgd = Site.query.filter_by(code="5110").one()
    site_dhr = Site.query.filter_by(code="5130").one()
    jgd_admin = site_admin_id_for(site_jgd)
    dhr_admin = site_admin_id_for(site_dhr)
    c = app.test_client()

    # Initially Jaigarh has guest_house, vehicle_req, and other_apps enabled
    jgd_apps_before = as_user(c, jgd_admin, site_jgd.id).get("/admin/apps").get_data(as_text=True)
    assert "Guest Requisition Form" in jgd_apps_before
    assert "Vehicle Requisition" in jgd_apps_before
    assert "Other Applications" in jgd_apps_before

    # Super admin disables vehicle_req and other_apps for Jaigarh (5110), keeping guest_house only
    res = as_user(c, "admin", site_jgd.id).post("/admin/sites", data={
        "action": "save_modules",
        "site_id": str(site_jgd.id),
        "enabled_apps": ["guest_house"],
    })
    assert res.status_code == 302

    # On Jaigarh, /admin/apps hides Vehicle Requisition & Other Applications for both Site Admin and Super Admin
    for uid in (jgd_admin, "admin"):
        jgd_apps_after = as_user(c, uid, site_jgd.id).get("/admin/apps").get_data(as_text=True)
        assert "Guest Requisition Form" in jgd_apps_after
        assert "Vehicle Requisition" not in jgd_apps_after
        assert "Other Applications" not in jgd_apps_after
        assert as_user(c, uid, site_jgd.id).get("/admin/apps/vehicle_req", follow_redirects=False).status_code == 302
        assert as_user(c, uid, site_jgd.id).get("/admin/apps/other_apps", follow_redirects=False).status_code == 302

    # Dharamtar is unaffected: all 3 still appear on Dharamtar /admin/apps
    dhr_apps = as_user(c, dhr_admin, site_dhr.id).get("/admin/apps").get_data(as_text=True)
    assert "Guest Requisition Form" in dhr_apps
    assert "Vehicle Requisition" in dhr_apps
    assert "Other Applications" in dhr_apps
