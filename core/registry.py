"""Apps are code: each package in modules/ exposes APP = AppDef(...) and is mounted at /apps/<code>."""
import importlib
import json
import pkgutil
from dataclasses import dataclass, field
from typing import Callable, Optional

from core.db import db

# Every app gets these. Apps add their own (e.g. guest house adds "desk").
CORE_PERMISSIONS = {
    "use": "Use the app (raise requests)",
    "masters": "Manage masters",
    "reports": "View dashboard & reports",
    "admin": "Application admin (everything in this app, incl. its configuration)",
}

# Settings every app has, before its own.
CORE_SETTINGS = {
    "enabled": {"label": "App is live", "type": "bool", "default": True,
                "help": "When off, only admins can open it."},
}


@dataclass
class AppDef:
    code: str
    name: str
    blueprint: object
    icon: str = "app"  # an icon name from core/templates/_icons.html (or inline icon_svg below)
    icon_svg: str = ""  # optional self-contained SVG markup so modules do not edit core/_icons.html
    description: str = ""
    home_endpoint: str = ""
    permissions: dict = field(default_factory=dict)
    # key -> {"label", "type": bool|int|text|choice, "default", "help", "choices", ...}
    settings: dict = field(default_factory=dict)
    # flags an approval step can be conditioned on; the record's approval_context() supplies them
    conditions: dict = field(default_factory=dict)
    # ref_id -> record exposing approval_title, approval_url, applicant, approval_context()
    approval_record: Optional[Callable] = None
    # (ref_id, outcome, actor, remarks) -> None ; outcome is approved / rejected / returned
    on_approval: Optional[Callable] = None
    # employee -> int, the red count on the home tile
    badge: Optional[Callable] = None
    # employee -> records they raised (approval_title, status, status_label, approval_endpoint/args, updated_at)
    user_requests: Optional[Callable] = None
    # (emp, site_id) -> bool ; optional hook to restrict visibility per site/user
    is_visible: Optional[Callable] = None
    # optional app_code whose approval org chart is reused when this app has no custom chart nodes
    chart_fallback_app: Optional[str] = None

    # --- Module decoupling hooks (core never names specific modules) ---
    open_endpoints: tuple = ()
    site_switch_endpoints: tuple = ()
    site_switch_perms: tuple = ("desk", "admin")
    strict_site_enablement: bool = True
    site_configurable: bool = True
    site_default_enabled: bool = False
    default_enabled_site_codes: tuple = ()
    default_use_all_on_site_enable: bool = True
    require_explicit_perm_for_visible: bool = True
    show_home_tile: bool = True
    show_in_employee_site_modules: bool = True
    badge_includes_updates: bool = True
    show_emp_access_tab: bool = True
    default_admin_tab: str = "access"
    approvals_tab_label: str = "Approval org chart"
    strict_email_grants: bool = False
    center_settings_form: bool = False
    home_extra_context: Optional[Callable] = None
    home_tiles_template: Optional[str] = None
    on_admin_config: Optional[Callable] = None
    admin_tabs: Optional[list] = None  # optional override: [(tab_key, label), ...]
    extra_admin_tabs: dict = field(default_factory=dict)  # tab_key -> {"template": ..., "context": fn, "post": fn}
    custom_access_template: Optional[str] = None
    custom_access_context: Optional[Callable] = None
    on_access_post: Optional[Callable] = None
    custom_approvals_template: Optional[str] = None
    custom_approvals_context: Optional[Callable] = None
    on_approvals_post: Optional[Callable] = None
    on_settings_save: Optional[Callable] = None
    employee_edit_template: Optional[str] = None
    employee_edit_context: Optional[Callable] = None
    on_employee_edit_save: Optional[Callable] = None
    on_remote_approval_decision: Optional[Callable] = None
    approval_cc_people: Optional[Callable] = None
    seed_demo: Optional[Callable] = None

    @property
    def all_permissions(self):
        perms = {"use": CORE_PERMISSIONS["use"], **self.permissions}
        perms.update({k: v for k, v in CORE_PERMISSIONS.items() if k != "use"})
        return perms

    @property
    def all_settings(self):
        return {**CORE_SETTINGS, **self.settings}


APPS: dict[str, AppDef] = {}


def discover(flask_app):
    import modules
    from core import security
    for info in pkgutil.iter_modules(modules.__path__):
        mod = importlib.import_module(f"modules.{info.name}")
        appdef = getattr(mod, "APP", None)
        if appdef is None:
            continue
        APPS[appdef.code] = appdef
        flask_app.register_blueprint(appdef.blueprint, url_prefix=f"/apps/{appdef.code}")
        for ep in getattr(appdef, "open_endpoints", ()) or ():
            security.OPEN_ENDPOINTS.add(ep)


def get_setting(app_code, key, site_id=None):
    from flask import g, has_request_context
    from core.models import AppSetting
    sid = site_id if site_id is not None else (getattr(g, "site_id", None) if has_request_context() else None)
    if sid:
        site_row = db.session.get(AppSetting, (app_code, f"{key}__site_{sid}"))
        if site_row is not None:
            return site_row.data
    row = db.session.get(AppSetting, (app_code, key))
    if row is not None:
        return row.data
    return APPS[app_code].all_settings[key]["default"]


def is_app_enabled_for_site(app_code, site_id=None):
    """Return whether app_code is enabled for site_id (configurable per site via AppSetting)."""
    from flask import g, has_request_context
    from core.models import AppSetting, Site
    appdef = APPS.get(app_code)
    sid = site_id if site_id is not None else (getattr(g, "site_id", None) if has_request_context() else None)
    if sid:
        site_row = db.session.get(AppSetting, (app_code, f"enabled__site_{sid}"))
        if site_row is not None:
            return bool(site_row.data)
        if appdef and appdef.default_enabled_site_codes:
            site = db.session.get(Site, sid)
            return bool(site and site.code in appdef.default_enabled_site_codes)
    elif appdef and appdef.default_enabled_site_codes:
        return False
    return bool(get_setting(app_code, "enabled", site_id=sid))


def set_setting(app_code, key, value, site_id=None):
    from core.models import AppSetting
    db_key = f"{key}__site_{site_id}" if site_id else key
    row = db.session.get(AppSetting, (app_code, db_key)) or AppSetting(app_code=app_code, key=db_key)
    row.value = json.dumps(value)
    db.session.add(row)
