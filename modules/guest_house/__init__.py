from core.registry import AppDef, is_app_enabled_for_site

from .views import (
    CODE,
    _admin_access_context,
    _handle_access_post,
    _on_remote_approval_decision,
    _seed_demo,
    approval_record,
    badge,
    bp,
    get_applicant_hierarchy,
    on_approval,
    user_requests,
)

GUEST_HOUSE_ICON_SVG = (
    '<svg viewBox="0 0 120 120" aria-hidden="true">'
    '<rect x="24" y="52" width="66" height="52" rx="4" fill="#0ea5e9"/>'
    '<rect x="24" y="52" width="66" height="10" fill="#0284c7"/>'
    '<path d="M14 56 57 20l43 36z" fill="#f97316"/>'
    '<path d="M57 20l43 36H84z" fill="#ea580c"/>'
    '<rect x="33" y="68" width="14" height="13" rx="2" fill="#e0f2fe"/>'
    '<rect x="66" y="68" width="14" height="13" rx="2" fill="#e0f2fe"/>'
    '<rect x="49" y="78" width="16" height="26" rx="2" fill="#075985"/>'
    '<circle cx="61" cy="92" r="1.8" fill="#fde68a"/>'
    '<circle cx="94" cy="88" r="14" fill="#fbbf24"/>'
    '<circle cx="94" cy="88" r="5" fill="#fff"/>'
    '<path d="M94 93v14m0-5h5" stroke="#b45309" stroke-width="3.5" stroke-linecap="round"/>'
    '</svg>'
)

APP = AppDef(
    code=CODE,
    name="Guest Requisition Form",
    icon="guest_house",
    icon_svg=GUEST_HOUSE_ICON_SVG,
    description="Guest requisition: stay, hotel, vehicle, food and tickets for visitors.",
    blueprint=bp,
    home_endpoint="guest_house.index",
    is_visible=lambda emp, sid: is_app_enabled_for_site(CODE, sid),
    open_endpoints=("guest_house.arrangement_email_action",),
    site_switch_endpoints=("guest_house.desk", "guest_house.arrange", "guest_house.request_view"),
    site_default_enabled=True,
    custom_access_template="guest_house/_config_access.html",
    custom_access_context=_admin_access_context,
    on_access_post=_handle_access_post,
    on_remote_approval_decision=_on_remote_approval_decision,
    approval_cc_people=get_applicant_hierarchy,
    seed_demo=_seed_demo,
    permissions={
        "desk": "Admin desk - allocate rooms, hotels, vehicles, food & tickets; check guests in/out",
        "adminhead": "Admin Head - approve arrangements before confirmation",
        "hrhead": "HR Head - included in CC on confirmed guest arrangement emails",
        "reception": "Reception - receives notification on every confirmed arrangement",
    },
    settings={
        "request_prefix": {"label": "Request number prefix", "type": "text", "default": "GR"},
        "max_guests": {"label": "Max guests per request", "type": "int", "default": 25},
        "max_stay_days": {"label": "Max stay length (days)", "type": "int", "default": 30},
        "min_notice_hours": {"label": "Minimum notice before arrival (hours)", "type": "int", "default": 0,
                             "help": "0 = same-day requests allowed."},
        "allow_backdated": {"label": "Allow arrival dates in the past", "type": "bool", "default": False,
                            "help": "Useful for regularising unplanned stays."},
        "notify_desk_on_submit": {"label": "Tell the desk about new requests before approval", "type": "bool",
                                  "default": False, "help": "Gives the desk a heads-up to hold rooms or hotels."},
        "show_guest_house": {"label": "Show Guest house required? in form", "type": "checkbox", "default": True,
                             "help": "Display Guest house option in the Guest Requisition form."},
        "show_hotel": {"label": "Show Hotel stay required? in form", "type": "checkbox", "default": True,
                       "help": "Display Hotel stay option in the Guest Requisition form."},
        "show_vehicle": {"label": "Show Vehicle required? in form", "type": "checkbox", "default": True,
                         "help": "Display Vehicle option in the Guest Requisition form."},
        "show_food": {"label": "Show Food arrangement? in form", "type": "checkbox", "default": True,
                      "help": "Display Food arrangement option in the Guest Requisition form."},
        "show_ticket": {"label": "Show Travel ticket? in form", "type": "checkbox", "default": True,
                        "help": "Display Travel ticket option in the Guest Requisition form."},
    },
    conditions={
        "needs_guest_house": "Guest house requested",
        "needs_hotel": "Hotel requested",
        "needs_vehicle": "Vehicle requested",
        "needs_food": "Food arrangement requested",
        "needs_ticket": "Travel ticket requested",
        "not_company_paid": "Expenses not borne by Company",
        "large_group": "More than 4 guests",
    },
    approval_record=approval_record,
    on_approval=on_approval,
    badge=badge,
    user_requests=user_requests,
)
