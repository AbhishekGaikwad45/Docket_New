"""add is_site_admin and provision per-site admin accounts

Revision ID: 5e6f7a8b9c0d
Revises: 4d5e6f7a8b9c
Create Date: 2026-12-14 13:15:00.000000
"""
from datetime import datetime
import re
from alembic import op
import sqlalchemy as sa
from werkzeug.security import generate_password_hash


revision = '5e6f7a8b9c0d'
down_revision = '4d5e6f7a8b9c'
branch_labels = None
depends_on = None


def _site_admin_id(name, code):
    raw = re.sub(r"^jsw\s+", "", (name or "").strip(), flags=re.I)
    raw = re.sub(r"\s+port$", "", raw, flags=re.I).strip()
    slug = re.sub(r"[^a-z0-9]+", "_", raw.lower()).strip("_") or str(code or "site").lower()
    return f"admin_{slug}"


def upgrade():
    conn = op.get_bind()
    insp = sa.inspect(conn)
    if not insp.has_table('employees'):
        return
    cols = {c['name'] for c in insp.get_columns('employees')}
    if 'is_site_admin' not in cols:
        op.add_column('employees', sa.Column('is_site_admin', sa.Boolean(), nullable=False, server_default=sa.text('0')))

    if not insp.has_table('sites'):
        return
    pw_hash = generate_password_hash('admin123')
    now = datetime.now()
    # Ensure master global admin exists with admin123 if missing password
    master = conn.execute(sa.text("SELECT employee_id, password_hash FROM employees WHERE employee_id = 'admin'")).fetchone()
    if master is None:
        conn.execute(sa.text(
            "INSERT INTO employees (employee_id, name, status, source, is_superadmin, is_site_admin, manager_locked, password_hash, created_at, updated_at) "
            "VALUES ('admin', 'Administrator', 'Active', 'manual', 1, 0, 0, :pw, :now, :now)"
        ), {"pw": pw_hash, "now": now})
    elif not master[1]:
        conn.execute(sa.text("UPDATE employees SET password_hash = :pw, is_superadmin = 1 WHERE employee_id = 'admin'"), {"pw": pw_hash})

    sites = conn.execute(sa.text("SELECT id, code, name FROM sites")).fetchall()
    has_emp_sites = insp.has_table('employee_sites')
    for sid, scode, sname in sites:
        aid = _site_admin_id(sname, scode)
        row = conn.execute(sa.text("SELECT employee_id, password_hash FROM employees WHERE employee_id = :aid"), {"aid": aid}).fetchone()
        if row is None:
            conn.execute(sa.text(
                "INSERT INTO employees (employee_id, name, designation, site_id, status, source, is_superadmin, is_site_admin, manager_locked, password_hash, created_at, updated_at) "
                "VALUES (:aid, :name, 'Site Administrator', :sid, 'Active', 'manual', 0, 1, 0, :pw, :now, :now)"
            ), {"aid": aid, "name": f"{sname} Admin", "sid": sid, "pw": pw_hash, "now": now})
        else:
            conn.execute(sa.text(
                "UPDATE employees SET is_site_admin = 1, site_id = COALESCE(site_id, :sid), password_hash = COALESCE(NULLIF(password_hash, ''), :pw) WHERE employee_id = :aid"
            ), {"aid": aid, "sid": sid, "pw": pw_hash})
        if has_emp_sites:
            conn.execute(sa.text(
                "INSERT INTO employee_sites (employee_id, site_id) "
                "SELECT :aid, :sid WHERE NOT EXISTS (SELECT 1 FROM employee_sites WHERE employee_id = :aid AND site_id = :sid)"
            ), {"aid": aid, "sid": sid})


def downgrade():
    conn = op.get_bind()
    insp = sa.inspect(conn)
    if insp.has_table('employees'):
        cols = {c['name'] for c in insp.get_columns('employees')}
        if 'is_site_admin' in cols:
            with op.batch_alter_table('employees') as batch:
                batch.drop_column('is_site_admin')
