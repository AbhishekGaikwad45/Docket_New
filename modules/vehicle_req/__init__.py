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
