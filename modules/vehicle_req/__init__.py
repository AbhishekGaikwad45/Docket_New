from core.registry import AppDef, is_app_enabled_for_site

from .views import (
    CODE,
    _on_remote_approval_decision,
    _on_settings_save,
    _seed_demo,
    approval_record,
    badge,
    bp,
    on_approval,
    user_requests,
)

VEHICLE_REQ_ICON_SVG = (
    '<svg viewBox="0 0 120 120" aria-hidden="true">'
    '<rect x="14" y="54" width="92" height="34" rx="8" fill="#0284c7"/>'
    '<path d="M28 54l12-22h36l16 22z" fill="#38bdf8"/>'
    '<path d="M35 51l9-14h16v14zm29-14h12l10 14H64z" fill="#e0f2fe"/>'
    '<rect x="16" y="64" width="12" height="8" rx="2" fill="#fde047"/>'
    '<rect x="92" y="64" width="12" height="8" rx="2" fill="#f97316"/>'
    '<circle cx="36" cy="88" r="13" fill="#1e293b"/>'
    '<circle cx="36" cy="88" r="6" fill="#cbd5e1"/>'
    '<circle cx="84" cy="88" r="13" fill="#1e293b"/>'
    '<circle cx="84" cy="88" r="6" fill="#cbd5e1"/>'
    '</svg>'
)

APP = AppDef(
    code=CODE,
    name="Vehicle Requisition",
    icon="vehicle_req",
    icon_svg=VEHICLE_REQ_ICON_SVG,
    description="Employee Pick-Up & Drop vehicle requisitions (Official & Personal) with Duty Slip / Ticket download.",
    blueprint=bp,
    home_endpoint="vehicle_req.index",
    is_visible=lambda emp, sid: is_app_enabled_for_site(CODE, sid),
    open_endpoints=("vehicle_req.arrangement_email_action", "vehicle_req.trip_feedback"),
    chart_fallback_app="guest_house",
    default_enabled_site_codes=("5110", "5130"),
    on_remote_approval_decision=_on_remote_approval_decision,
    on_settings_save=_on_settings_save,
    seed_demo=_seed_demo,
    permissions={
        "desk": "Admin team - allocate vehicles, driver & duty slip; mark completed",
        "adminhead": "Admin Head - approve vehicle allocation before confirmation",
        "security": "Security team - receives confirmation email on every approved vehicle booking",
    },
    settings={
        "request_prefix": {"label": "Request number prefix", "type": "text", "default": "VR"},
        "min_notice_hours": {"label": "Minimum advance notice (hours)", "type": "int", "default": 24,
                             "help": "Standard advance notice required before travel (Emergency override available)."},
        "allow_backdated": {"label": "Allow past travel dates", "type": "bool", "default": False,
                            "help": "Allow submitting backdated requests for regularisation."},
        "notify_desk_on_submit": {"label": "Notify Admin team when submitted", "type": "bool", "default": False,
                                  "help": "Gives the desk early heads-up before approval completes."},
        "allow_official": {"label": "Show Official request type in form", "type": "checkbox", "default": True,
                           "help": "Display Official option under Request Type for this site."},
        "allow_personal": {"label": "Show Personal request type in form", "type": "checkbox", "default": True,
                           "help": "Display Personal option under Request Type for this site."},
        "personal_require_approval": {
            "label": "Require org-chart approval for Personal requests",
            "type": "checkbox",
            "default": False,
            "help": "When unchecked, Personal requests go directly to Admin Desk. Check this to route Personal requests through the site approval org chart.",
        },
        "cancel_cutoff_hours": {
            "label": "Cancellation cutoff before travel (hours)",
            "type": "int",
            "default": 4,
            "help": "Requestor cannot cancel a requisition within this many hours before travel date/time (0 = allow until travel time).",
        },
        "cancel_notify_desk": {
            "label": "Cancellation email: send to Admin Desk",
            "type": "checkbox",
            "default": True,
            "help": "Send email alert to Admin Desk users when a requisition is cancelled.",
        },
        "cancel_notify_approvers": {
            "label": "Cancellation email: send to Approvers / Admin Head",
            "type": "checkbox",
            "default": True,
            "help": "Send email alert to approvers and Admin Head when a requisition is cancelled.",
        },
        "cancel_notify_security": {
            "label": "Cancellation email: send to Security",
            "type": "checkbox",
            "default": False,
            "help": "Send email alert to Security team users when a requisition is cancelled.",
        },
        "cancel_notify_vendor": {
            "label": "Cancellation email: send to Vendor (when hired vehicle allocated)",
            "type": "checkbox",
            "default": False,
            "help": "Send email alert to the hired vendor email when an arranged requisition is cancelled.",
        },
        "cancel_extra_emails": {
            "label": "Cancellation email: additional recipients (Reception, etc.)",
            "type": "text",
            "default": "",
            "help": "Comma-separated email addresses (e.g. reception@company.com, transport@company.com) to notify on cancellation.",
        },
    },
    conditions={
        "needs_vehicle": "Vehicle requested",
        "is_official": "Official Duty request",
        "is_personal": "Personal Use request",
    },
    approval_record=approval_record,
    on_approval=on_approval,
    badge=badge,
    user_requests=user_requests,
)
