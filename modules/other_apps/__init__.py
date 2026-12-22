from core.registry import AppDef

from .models import ensure_other_apps_ready, is_module_visible
from .views import (
    CODE,
    admin_access_context,
    admin_access_post,
    admin_apps_context,
    admin_apps_post,
    bp,
    employee_edit_context,
    home_extra_context,
    on_employee_edit_save,
)

OTHER_APPS_ICON_SVG = (
    '<svg viewBox="0 0 120 120" aria-hidden="true">'
    '<rect x="18" y="18" width="36" height="36" rx="9" fill="#0f56b8"/>'
    '<rect x="66" y="18" width="36" height="36" rx="9" fill="#14b8a6"/>'
    '<rect x="18" y="66" width="36" height="36" rx="9" fill="#f59e0b"/>'
    '<rect x="66" y="66" width="36" height="36" rx="9" fill="#ec4899"/>'
    '<path d="M77 84h14m-7-7v14" stroke="#fff" stroke-width="3.5" stroke-linecap="round"/>'
    '</svg>'
)

APP = AppDef(
    code=CODE,
    name="Other Applications",
    icon="other_apps",
    icon_svg=OTHER_APPS_ICON_SVG,
    description="Site-based external application launch deck with per-user access control.",
    blueprint=bp,
    home_endpoint="other_apps.index",
    is_visible=is_module_visible,
    strict_site_enablement=False,
    site_default_enabled=True,
    default_use_all_on_site_enable=False,
    require_explicit_perm_for_visible=False,
    show_home_tile=False,
    show_in_employee_site_modules=False,
    show_emp_access_tab=False,
    default_admin_tab="apps",
    home_extra_context=home_extra_context,
    home_tiles_template="other_apps/_home_tiles.html",
    on_admin_config=ensure_other_apps_ready,
    admin_tabs=[
        ("apps", "Applications"),
        ("emp_access", "Employee App Access"),
        ("settings", "Settings"),
    ],
    extra_admin_tabs={
        "apps": {"template": "other_apps/_config_apps.html", "context": admin_apps_context, "post": admin_apps_post},
        "emp_access": {"template": "other_apps/_config_emp_access.html", "context": admin_access_context, "post": admin_access_post},
        "access": {"template": "other_apps/_config_emp_access.html", "context": admin_access_context, "post": admin_access_post},
    },
    employee_edit_template="other_apps/_employee_edit.html",
    employee_edit_context=employee_edit_context,
    on_employee_edit_save=on_employee_edit_save,
)
