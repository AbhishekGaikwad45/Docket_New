"""End-to-end tests for Vehicle Requisition: Jaigarh scope, shared org chart, shared masters,
cross-module person & vehicle conflict guards, Admin Head email confirmation, and Ticket download.
"""
from datetime import datetime, timedelta

import pytest

from app import create_app
from core.db import db
from core.demo import seed
from core.models import AppGrant, Employee, Site
from modules.guest_house.models import Location, Room, Vehicle
from modules.vehicle_req.models import VehicleRequest


@pytest.fixture()
def app(tmp_path):
    app = create_app({
        "SQLALCHEMY_DATABASE_URI": f"sqlite:///{tmp_path / 'vr_test.db'}",
        "CSRF_ENABLED": False,
        "TESTING": True,
        "SERVER_NAME": "localhost",
    })
    with app.app_context():
        db.create_all()
        seed()
        jgd = Site.query.filter_by(code="5110").one()
        dhr = Site.query.filter_by(code="5130").one()
        db.session.add(Location(site_id=jgd.id, point_name="SS1 Gate", city="Jaigarh", location_type="Domestic"))
        db.session.add(Location(site_id=jgd.id, point_name="Ratnagiri Railway Station", city="Ratnagiri", location_type="Outstation"))
        db.session.add(Employee(
            employee_id="DHR100", name="Dharamtar Emp", designation="Officer", department="Marine Operations",
            email="dhr100@example.com", site_id=dhr.id, source="manual", status="Active",
        ))
        db.session.commit()
        yield app


def as_user(client, emp_id):
    with client.session_transaction() as s:
        s.clear()
        s["emp_id"] = emp_id
    return client


def _vr_payload(days_ahead=3, **extra):
    d = (datetime.now() + timedelta(days=days_ahead)).date()
    data = {
        "request_type": "Official",
        "required_on": d.strftime("%Y-%m-%d"),
        "contact_no": "9876543210",
        "purpose": "Port inspection duty",
        "travel_date": d.strftime("%Y-%m-%d"),
        "reporting_time": "09:00",
        "pickup_location": "SS1 Gate (Jaigarh)",
        "destination": "Ratnagiri Railway Station (Ratnagiri)",
        "return_required": "0",
        "passenger_count": "2",
        "passenger_names": "Vikas More, Sneha Joshi",
        "cost_center": "CC-5110",
    }
    data.update(extra)
    return data


def test_jaigarh_and_dharamtar_visibility_and_shared_masters(app):
    # Another port (e.g. JNPA 5120) does not see Vehicle Requisition and cannot open it
    with app.app_context():
        jnpa = Site(code="5120", name="JSW JNPA", is_active=True)
        db.session.add(jnpa)
        db.session.flush()
        db.session.add(Employee(
            employee_id="JNPA100", name="JNPA Emp", designation="Officer", department="Marine Operations",
            email="jnpa100@example.com", site_id=jnpa.id, source="manual", status="Active",
        ))
        db.session.commit()

    c_jnpa = as_user(app.test_client(), "JNPA100")
    assert "Vehicle Requisition" not in c_jnpa.get("/").get_data(as_text=True)
    assert c_jnpa.get("/apps/vehicle_req/new", follow_redirects=False).status_code == 302

    # Dharamtar (5130) user sees Vehicle Requisition and can open the form
    c_dhr = as_user(app.test_client(), "DHR100")
    assert "Vehicle Requisition" in c_dhr.get("/").get_data(as_text=True)
    dhr_html = c_dhr.get("/apps/vehicle_req/new").get_data(as_text=True)
    assert "JSW Dharamtar" in dhr_html

    # Jaigarh (5110) user sees Vehicle Requisition and shared Location master options
    c_jgd = as_user(app.test_client(), "1007")
    assert "Vehicle Requisition" in c_jgd.get("/").get_data(as_text=True)
    form_html = c_jgd.get("/apps/vehicle_req/new").get_data(as_text=True)
    assert "SS1 Gate (Jaigarh)" in form_html
    assert "Ratnagiri Railway Station (Ratnagiri)" in form_html


def test_official_and_personal_keep_guest_house_org_chart_and_emails_and_ticket(app, monkeypatch):
    sent_emails = []

    def fake_send_mail(recipients, subject, plain_body="", html_body=None, sender=None, cc=None, attachments=None):
        rec_emails = [(x.email if hasattr(x, "email") else str(x)).lower() for x in (recipients or [])]
        sent_emails.append({"recipients": rec_emails, "subject": subject, "plain": plain_body or "", "html": html_body or ""})
        return True

    import core.approvals as core_approvals
    import core.notify as core_notify
    import modules.vehicle_req.views as vr_views
    monkeypatch.setattr(core_approvals, "send_mail", fake_send_mail)
    monkeypatch.setattr(core_notify, "send_mail", fake_send_mail)
    monkeypatch.setattr(vr_views, "send_mail", fake_send_mail)

    # 1. Official Request follows same Guest Requisition Org Chart (1006 -> 1005 -> 1003)
    c = app.test_client()
    r = as_user(c, "1007").post("/apps/vehicle_req/new", data=_vr_payload(), follow_redirects=False)
    assert r.status_code == 302
    vr = VehicleRequest.query.order_by(VehicleRequest.id.desc()).first()
    assert vr is not None and vr.req_no.startswith("VR-")
    assert vr.status == "pending"

    # Approver candidate (1006) can open the request view; unrelated employee (1009) gets 403
    assert as_user(c, "1006").get(f"/apps/vehicle_req/requests/{vr.id}").status_code == 200
    assert as_user(c, "1009").get(f"/apps/vehicle_req/requests/{vr.id}").status_code == 403

    for emp_id in ("1006", "1005", "1003"):
        res = as_user(c, emp_id).post(f"/apps/vehicle_req/requests/{vr.id}/decide", data={"action": "approve"})
        assert res.status_code == 302

    vr = db.session.get(VehicleRequest, vr.id)
    assert vr.status == "approved"
    desk_mails = [m for m in sent_emails if "waiting for allocation in Admin Desk" in m["subject"]]
    assert desk_mails
    assert "Waiting for allocation in Admin Desk" in desk_mails[0]["plain"]
    assert "Port inspection duty" in desk_mails[0]["plain"]
    assert "http://" not in desk_mails[0]["plain"] and "/arrange" not in desk_mails[0]["plain"]

    # 2. Desk allocates vehicle from shared Vehicle Master -> Admin Head confirms -> emails Employee, Admin, Security & Vendor
    v1 = Vehicle.query.filter_by(reg_no="MH08AB1234").one()
    sent_emails.clear()
    res_arr = as_user(c, "1004").post(f"/apps/vehicle_req/requests/{vr.id}/arrange", data={
        "vehicle_source": "company",
        "vehicle_id": str(v1.id),
        "vendor_name": "Company Fleet",
        "vendor_email": "vendor.fleet@example.com",
        "duty_slip_no": "DS-2026-001",
        "vehicle_reporting_time": "08:45",
        "cost_center": "CC-5110-OPS",
    })
    assert res_arr.status_code == 302
    vr = db.session.get(VehicleRequest, vr.id)
    assert vr.status == "arranged_pending"
    assert any("Vehicle Allocation Approval" in m["subject"] for m in sent_emails)

    sent_emails.clear()
    res_conf = as_user(c, "1003").post(f"/apps/vehicle_req/requests/{vr.id}/arrangement-decide", data={"action": "approve"})
    assert res_conf.status_code == 302
    vr = db.session.get(VehicleRequest, vr.id)
    assert vr.status == "arranged"

    conf_emails = [m for m in sent_emails if "Vehicle Confirmed" in m["subject"]]
    all_conf_to = {em for m in conf_emails for em in m["recipients"]}
    assert "vikas@example.com" in all_conf_to          # Employee
    assert "neha@example.com" in all_conf_to           # Admin desk (1004)
    assert "rohan@example.com" in all_conf_to          # Admin (1003)
    assert "kavita@example.com" in all_conf_to         # Security team (1002)
    assert "vendor.fleet@example.com" in all_conf_to   # Vehicle vendor

    # 3. Download Ticket contains request details, duty slip, vehicle, and approval timeline
    t_resp = as_user(c, "1007").get(f"/apps/vehicle_req/requests/{vr.id}/ticket?download=1")
    assert t_resp.status_code == 200
    assert "attachment;" in t_resp.headers["Content-Disposition"]
    t_html = t_resp.get_data(as_text=True)
    assert vr.req_no in t_html
    assert "MH08AB1234" in t_html
    assert "DS-2026-001" in t_html
    assert "Rohan Desai" in t_html  # Admin Head from shared Guest Requisition org chart

    # 4. Personal request ALSO keeps the org chart hierarchy (never skipped) & enforces declaration
    bad_pers = as_user(c, "1007").post("/apps/vehicle_req/new", data=_vr_payload(
        days_ahead=6, request_type="Personal", return_required="1",
        return_at=(datetime.now() + timedelta(days=6)).strftime("%Y-%m-%dT18:00"),
    ))
    assert bad_pers.status_code == 200
    assert "Personal Use Tariff Declaration" in bad_pers.get_data(as_text=True)

    ok_pers = as_user(c, "1007").post("/apps/vehicle_req/new", data=_vr_payload(
        days_ahead=6, request_type="Personal", return_required="1",
        return_at=(datetime.now() + timedelta(days=6)).strftime("%Y-%m-%dT18:00"),
        personal_trip_kind="Round Trip", declaration_accepted="1",
    ), follow_redirects=False)
    assert ok_pers.status_code == 302
    vr_pers = VehicleRequest.query.order_by(VehicleRequest.id.desc()).first()
    assert vr_pers.personal_charge == 1400
    assert vr_pers.cost_account == "Employee Account"
    assert vr_pers.status == "pending"  # waits on org chart hierarchy, NOT skipped!


def test_cross_module_person_and_vehicle_conflicts(app):
    """Person booking in Guest House blocks Vehicle Req; occupied vehicle blocks in both directions."""
    from tests.test_guest_house import arrange_form, decide, dt, latest, submit

    c = app.test_client()
    # 1. Person Conflict: 1007 submits Guest Requisition needing vehicle on days +4..+6
    submit(as_user(c, "1007"), guests=1, start=4, end=6, need_guest_house="1", need_hotel="0", need_vehicle="1")
    gr = latest()

    # Same employee 1007 tries to submit Vehicle Requisition on overlapping day +5 -> blocked!
    res_block = as_user(c, "1007").post("/apps/vehicle_req/new", data=_vr_payload(days_ahead=5))
    assert res_block.status_code == 200
    assert gr.req_no in res_block.get_data(as_text=True)

    # 2. Approve and allocate MH08AB1234 in Guest Requisition for days +4..+6
    for appr in ("1006", "1005", "1003"):
        decide(as_user(c, appr), gr.id)
    room_101 = Room.query.filter_by(room_no="101").one()
    v1 = Vehicle.query.filter_by(reg_no="MH08AB1234").one()
    v2 = Vehicle.query.filter_by(reg_no="MH08CD5678").one()
    arr_data = arrange_form(gr, [room_101], trips=[{
        "t_type": "Pickup", "t_pickup": "SS1", "t_drop": "GH",
        "t_start": dt(4, 8), "t_end": dt(6, 12), "t_source": "company", "t_vehicle": str(v1.id),
    }])
    assert as_user(c, "1004").post(f"/apps/guest_house/requests/{gr.id}/arrange", data=arr_data).status_code == 302

    # Different employee 1009 submits Vehicle Requisition on overlapping day +4
    assert as_user(c, "1009").post("/apps/vehicle_req/new", data=_vr_payload(days_ahead=4)).status_code == 302
    vr = VehicleRequest.query.order_by(VehicleRequest.id.desc()).first()
    for appr in ("1008", "1003"):
        as_user(c, appr).post(f"/apps/vehicle_req/requests/{vr.id}/decide", data={"action": "approve"})

    # Desk tries to allocate v1 (MH08AB1234, occupied in Guest Requisition) to VR -> blocked!
    res_v_clash = as_user(c, "1004").post(f"/apps/vehicle_req/requests/{vr.id}/arrange", data={
        "vehicle_source": "company",
        "vehicle_id": str(v1.id),
        "duty_slip_no": "DS-CLASH",
    })
    assert res_v_clash.status_code == 200
    assert gr.req_no in res_v_clash.get_data(as_text=True)

    # Allocate free vehicle v2 (MH08CD5678) to VR -> succeeds!
    d4 = (datetime.now() + timedelta(days=4)).date()
    assert as_user(c, "1004").post(f"/apps/vehicle_req/requests/{vr.id}/arrange", data={
        "vehicle_source": "company",
        "vehicle_id": str(v2.id),
        "duty_slip_no": "DS-OK",
        "allocation_start": f"{d4:%Y-%m-%d}T09:00",
        "allocation_end": f"{d4:%Y-%m-%d}T13:00",
    }).status_code == 302

    # Reverse check: Guest Requisition Desk tries to allocate v2 (occupied in VR) for same slot -> blocked!
    submit(as_user(c, "1005"), guests=1, start=4, end=5, need_guest_house="1", need_hotel="0", need_vehicle="1")
    gr2 = latest()
    decide(as_user(c, "1003"), gr2.id)
    room_102 = Room.query.filter_by(room_no="102").one()
    arr2 = arrange_form(gr2, [room_102], trips=[{
        "t_type": "Pickup", "t_pickup": "SS1", "t_drop": "GH",
        "t_start": f"{d4:%Y-%m-%d}T10:00", "t_end": f"{d4:%Y-%m-%d}T12:00",
        "t_source": "company", "t_vehicle": str(v2.id),
    }])
    res_gh_clash = as_user(c, "1004").post(f"/apps/guest_house/requests/{gr2.id}/arrange", data=arr2)
    assert res_gh_clash.status_code == 200
    assert vr.req_no in res_gh_clash.get_data(as_text=True)


def test_vehicle_req_pages_and_admin_config_render(app):
    """Dashboard, my-requests, approvals, desk, reports, and shared org chart admin config render cleanly."""
    c = app.test_client()
    as_user(c, "1007").post("/apps/vehicle_req/new", data=_vr_payload())
    for path in (
        "/apps/vehicle_req/dashboard",
        "/apps/vehicle_req/my-requests",
        "/apps/vehicle_req/approvals",
    ):
        assert as_user(c, "1007").get(path).status_code == 200
    for path in (
        "/apps/vehicle_req/desk",
        "/apps/vehicle_req/masters",
        "/apps/vehicle_req/masters/vehicles",
        "/apps/vehicle_req/masters/locations",
        "/apps/vehicle_req/reports",
        "/apps/vehicle_req/reports?format=csv",
        "/admin/apps/vehicle_req?tab=approvals",
    ):
        assert as_user(c, "1003").get(path).status_code in (200, 302)
    cfg_html = as_user(c, "1003").get("/admin/apps/vehicle_req?tab=approvals").get_data(as_text=True)
    assert "Guest Requisition Form" in cfg_html

    # Adding a Pickup/Drop location, Vehicle, or Purpose type in vehicle_req/masters updates masters cleanly
    assert as_user(c, "1004").post("/apps/vehicle_req/masters/locations", data={
        "point_name": "Jaigarh Jetty", "city": "Jaigarh", "state": "Maharashtra", "location_type": "Domestic",
    }).status_code == 302
    assert as_user(c, "1004").post("/apps/vehicle_req/masters/vehicles", data={
        "reg_no": "MH08ZZ9999", "model": "Bolero", "vehicle_type": "SUV", "seats": "7", "ownership": "Company",
    }).status_code == 302
    assert as_user(c, "1004").post("/apps/vehicle_req/masters/purposes", data={
        "name": "Safety Audit Travel", "description": "Plant audit movement",
    }).status_code == 302
    new_html = as_user(c, "1007").get("/apps/vehicle_req/new").get_data(as_text=True)
    assert "Jaigarh Jetty" in new_html
    assert "Safety Audit Travel" in new_html
    assert "MH08ZZ9999" in as_user(c, "1004").get("/apps/guest_house/masters/vehicles").get_data(as_text=True)


def test_org_chart_admin_head_receives_email_without_explicit_grant(app, monkeypatch):
    """Admin Head resolved from org chart node (no explicit adminhead AppGrant) gets allocation email and can approve."""
    from core.models import ApprovalNode

    sent_emails = []

    def fake_send_mail(recipients, subject, plain_body="", html_body=None, sender=None, cc=None, attachments=None):
        rec_emails = [(x.email if hasattr(x, "email") else str(x)).lower() for x in (recipients or [])]
        sent_emails.append({"recipients": rec_emails, "subject": subject})
        return True

    import core.approvals as core_approvals
    import core.notify as core_notify
    import modules.vehicle_req.views as vr_views
    monkeypatch.setattr(core_approvals, "send_mail", fake_send_mail)
    monkeypatch.setattr(core_notify, "send_mail", fake_send_mail)
    monkeypatch.setattr(vr_views, "send_mail", fake_send_mail)

    with app.app_context():
        # Remove explicit adminhead grants on vehicle_req so only the org chart Admin Head node identifies 1003
        AppGrant.query.filter_by(app_code="vehicle_req", permission="adminhead").delete()
        AppGrant.query.filter_by(app_code="vehicle_req", permission="admin").delete()
        db.session.commit()
        assert any(n for n in ApprovalNode.query.filter_by(app_code="guest_house").all() if "admin head" in n.label.lower())

    c = app.test_client()
    assert as_user(c, "1007").post("/apps/vehicle_req/new", data=_vr_payload(days_ahead=7)).status_code == 302
    vr = VehicleRequest.query.order_by(VehicleRequest.id.desc()).first()
    for emp_id in ("1006", "1005", "1003"):
        as_user(c, emp_id).post(f"/apps/vehicle_req/requests/{vr.id}/decide", data={"action": "approve"})

    v1 = Vehicle.query.filter_by(reg_no="MH08AB1234").one()
    sent_emails.clear()
    res = as_user(c, "1004").post(f"/apps/vehicle_req/requests/{vr.id}/arrange", data={
        "vehicle_source": "company",
        "vehicle_id": str(v1.id),
        "duty_slip_no": "DS-ORG-AH",
    })
    assert res.status_code == 302
    ah_mails = [m for m in sent_emails if "Vehicle Allocation Approval" in m["subject"]]
    assert ah_mails and "rohan@example.com" in ah_mails[0]["recipients"]
    assert as_user(c, "1003").post(
        f"/apps/vehicle_req/requests/{vr.id}/arrangement-decide", data={"action": "approve"}
    ).status_code == 302
    assert db.session.get(VehicleRequest, vr.id).status == "arranged"


def test_superadmin_site_module_checkboxes_and_per_site_purposes(app):
    """Super admin can enable/disable guest_house & vehicle_req per site via /admin/sites, and purposes stay separate per site."""
    c = app.test_client()
    with app.app_context():
        jnpa = Site(code="5120", name="JSW JNPA", is_active=True)
        dhr = Site.query.filter_by(code="5130").one()
        jgd = Site.query.filter_by(code="5110").one()
        db.session.add(jnpa)
        db.session.flush()
        db.session.add(Employee(
            employee_id="JNPA200", name="JNPA User", designation="Officer", department="Marine Operations",
            email="jnpa200@example.com", site_id=jnpa.id, source="manual", status="Active",
        ))
        db.session.commit()
        jnpa_id, dhr_id, jgd_id = jnpa.id, dhr.id, jgd.id

    # Initially JNPA sees Guest Requisition (default enabled) but NOT Vehicle Requisition
    jnpa_home = as_user(app.test_client(), "JNPA200").get("/").get_data(as_text=True)
    assert "Guest Requisition Form" in jnpa_home
    assert "Vehicle Requisition" not in jnpa_home

    # Super Admin enables BOTH Guest Requisition & Vehicle Requisition for JNPA via checkbox, and disables Vehicle Req for Dharamtar
    c_admin = as_user(app.test_client(), "admin")
    assert c_admin.post("/admin/sites", data={
        "action": "save_modules", "site_id": str(jnpa_id), "enabled_apps": ["guest_house", "vehicle_req"],
    }).status_code == 302
    assert c_admin.post("/admin/sites", data={
        "action": "save_modules", "site_id": str(dhr_id), "enabled_apps": ["guest_house"],
    }).status_code == 302

    # JNPA user now sees BOTH modules and can open Vehicle Requisition!
    jnpa_home_after = as_user(app.test_client(), "JNPA200").get("/").get_data(as_text=True)
    assert "Guest Requisition Form" in jnpa_home_after
    assert "Vehicle Requisition" in jnpa_home_after
    assert as_user(app.test_client(), "JNPA200").get("/apps/vehicle_req/new").status_code == 200

    # Dharamtar user now has Vehicle Requisition hidden & blocked
    dhr_home = as_user(app.test_client(), "DHR100").get("/").get_data(as_text=True)
    assert "Vehicle Requisition" not in dhr_home
    assert as_user(app.test_client(), "DHR100").get("/apps/vehicle_req/new", follow_redirects=False).status_code == 302

    # Per-site Purpose of Travel (vehicle_req) and Purpose of Visit (guest_house) are completely independent per site
    assert c_admin.post(f"/switch-site/{jnpa_id}").status_code == 302
    assert c_admin.post("/apps/vehicle_req/masters/purposes", data={"name": "JNPA Berth Inspection", "description": "JNPA only"}).status_code == 302
    assert c_admin.post("/apps/guest_house/masters/visit-purposes", data={"name": "JNPA Customs Audit", "description": "JNPA only"}).status_code == 302

    jnpa_vr = as_user(app.test_client(), "JNPA200").get("/apps/vehicle_req/new").get_data(as_text=True)
    jnpa_gh = as_user(app.test_client(), "JNPA200").get("/apps/guest_house/requests/new").get_data(as_text=True)
    assert "JNPA Berth Inspection" in jnpa_vr
    assert "JNPA Customs Audit" in jnpa_gh

    jgd_vr = as_user(app.test_client(), "1007").get("/apps/vehicle_req/new").get_data(as_text=True)
    jgd_gh = as_user(app.test_client(), "1007").get("/apps/guest_house/requests/new").get_data(as_text=True)
    assert "JNPA Berth Inspection" not in jgd_vr
    assert "JNPA Customs Audit" not in jgd_gh

    # Also disabling Guest Requisition for JNPA hides & blocks Guest Requisition for JNPA
    assert c_admin.post("/admin/sites", data={
        "action": "save_modules", "site_id": str(jnpa_id), "enabled_apps": ["vehicle_req"],
    }).status_code == 302
    jnpa_home_gh_off = as_user(app.test_client(), "JNPA200").get("/").get_data(as_text=True)
    assert "Guest Requisition Form" not in jnpa_home_gh_off
    assert as_user(app.test_client(), "JNPA200").get("/apps/guest_house/requests/new", follow_redirects=False).status_code == 302


