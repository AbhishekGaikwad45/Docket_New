from core.registry import AppDef, is_app_enabled_for_site

from .views import CODE, approval_record, badge, bp, on_approval, user_requests


APP = AppDef(
    code=CODE,
    name="Vehicle Requisition",
    icon="vehicle_req",
    description="Employee Pick-Up & Drop vehicle requisitions (Official & Personal) with Duty Slip / Ticket download.",
    blueprint=bp,
    home_endpoint="vehicle_req.index",
    is_visible=lambda emp, sid: is_app_enabled_for_site(CODE, sid),
    chart_fallback_app="guest_house",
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
