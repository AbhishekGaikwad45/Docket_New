"""grant vehicle_req permissions for JSW Dharamtar (5130)

Revision ID: 7a8b9c0d1e2f
Revises: 6f7a8b9c0d1e
Create Date: 2026-12-15 11:25:00.000000
"""
from alembic import op
import sqlalchemy as sa


revision = '9d8e7f6a5b4c'
down_revision = '6f7a8b9c0d1e'
branch_labels = None
depends_on = None


def upgrade():
    conn = op.get_bind()
    insp = sa.inspect(conn)
    if not (insp.has_table('sites') and insp.has_table('app_grants')):
        return

    # Ensure unique constraint on app_grants includes site_id so multiple sites can hold identical grants
    ucs = insp.get_unique_constraints('app_grants')
    needs_uc_fix = any('site_id' not in (uc.get('column_names') or []) for uc in ucs) or not ucs
    if needs_uc_fix:
        conn.execute(sa.text("PRAGMA foreign_keys=OFF"))
        conn.execute(sa.text("DROP TABLE IF EXISTS _alembic_tmp_app_grants"))
        with op.batch_alter_table('app_grants', recreate='always') as batch:
            for uc in ucs:
                if uc.get('name') and 'site_id' not in (uc.get('column_names') or []):
                    batch.drop_constraint(uc['name'], type_='unique')
            batch.create_unique_constraint(
                'uq_app_grants_app_code_site',
                ['app_code', 'permission', 'subject_type', 'subject_value', 'site_id'],
            )
        conn.execute(sa.text("PRAGMA foreign_keys=ON"))

    dhr = conn.execute(sa.text("SELECT id FROM sites WHERE code = '5130'")).fetchone()
    if not dhr:
        return
    dhr_id = dhr[0]
    conn.execute(sa.text(
        "INSERT INTO app_grants (site_id, app_code, permission, subject_type, subject_value) "
        "SELECT :sid, 'vehicle_req', 'use', 'all', '' "
        "WHERE NOT EXISTS (SELECT 1 FROM app_grants WHERE site_id = :sid AND app_code = 'vehicle_req' "
        "AND permission = 'use' AND subject_type = 'all' AND subject_value = '')"
    ), {"sid": dhr_id})
    gh_grants = conn.execute(sa.text(
        "SELECT permission, subject_type, subject_value FROM app_grants "
        "WHERE app_code = 'guest_house' AND site_id = :sid AND permission IN ('desk', 'adminhead', 'reports')"
    ), {"sid": dhr_id}).fetchall()
    for perm, stype, sval in gh_grants:
        conn.execute(sa.text(
            "INSERT INTO app_grants (site_id, app_code, permission, subject_type, subject_value) "
            "SELECT :sid, 'vehicle_req', :perm, :stype, :sval "
            "WHERE NOT EXISTS (SELECT 1 FROM app_grants WHERE site_id = :sid AND app_code = 'vehicle_req' "
            "AND permission = :perm AND subject_type = :stype AND subject_value = :sval)"
        ), {"sid": dhr_id, "perm": perm, "stype": stype, "sval": sval})


def downgrade():
    conn = op.get_bind()
    insp = sa.inspect(conn)
    if insp.has_table('sites') and insp.has_table('app_grants'):
        dhr = conn.execute(sa.text("SELECT id FROM sites WHERE code = '5130'")).fetchone()
        if dhr:
            conn.execute(sa.text("DELETE FROM app_grants WHERE app_code = 'vehicle_req' AND site_id = :sid"), {"sid": dhr[0]})
