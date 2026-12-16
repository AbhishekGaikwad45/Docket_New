"""add vehicle requisition module table and Jaigarh grants

Revision ID: 6f7a8b9c0d1e
Revises: 5e6f7a8b9c0d
Create Date: 2026-12-15 11:20:00.000000
"""
from alembic import op
import sqlalchemy as sa


revision = '6f7a8b9c0d1e'
down_revision = '5e6f7a8b9c0d'
branch_labels = None
depends_on = None


def upgrade():
    conn = op.get_bind()
    insp = sa.inspect(conn)
    if not insp.has_table('vr_requests'):
        op.create_table(
            'vr_requests',
            sa.Column('id', sa.Integer(), primary_key=True),
            sa.Column('site_id', sa.Integer(), sa.ForeignKey('sites.id', ondelete='SET NULL'), nullable=True),
            sa.Column('req_no', sa.String(30), nullable=True, unique=True),
            sa.Column('applicant_id', sa.String(50), sa.ForeignKey('employees.employee_id'), nullable=False),
            sa.Column('request_type', sa.String(20), nullable=False, server_default='Official'),
            sa.Column('required_on', sa.Date(), nullable=False),
            sa.Column('department', sa.String(150), nullable=True),
            sa.Column('requestor_name', sa.String(150), nullable=True),
            sa.Column('employee_code', sa.String(50), nullable=True),
            sa.Column('designation', sa.String(150), nullable=True),
            sa.Column('contact_no', sa.String(50), nullable=True),
            sa.Column('purpose', sa.Text(), nullable=False),
            sa.Column('travel_date', sa.Date(), nullable=False),
            sa.Column('reporting_time', sa.Time(), nullable=False),
            sa.Column('pickup_location', sa.String(255), nullable=False),
            sa.Column('destination', sa.String(255), nullable=False),
            sa.Column('return_required', sa.Boolean(), nullable=False, server_default=sa.text('0')),
            sa.Column('return_at', sa.DateTime(), nullable=True),
            sa.Column('passenger_count', sa.Integer(), nullable=False, server_default='1'),
            sa.Column('passenger_names', sa.Text(), nullable=True),
            sa.Column('is_emergency', sa.Boolean(), nullable=False, server_default=sa.text('0')),
            sa.Column('emergency_reason', sa.String(255), nullable=True),
            sa.Column('cost_account', sa.String(40), nullable=False, server_default='Company Account'),
            sa.Column('cost_center', sa.String(100), nullable=True),
            sa.Column('personal_trip_kind', sa.String(30), nullable=True),
            sa.Column('personal_charge', sa.Integer(), nullable=True),
            sa.Column('declaration_accepted', sa.Boolean(), nullable=False, server_default=sa.text('0')),
            sa.Column('declaration_signed_name', sa.String(150), nullable=True),
            sa.Column('declaration_signed_date', sa.Date(), nullable=True),
            sa.Column('status', sa.String(20), nullable=False, server_default='pending'),
            sa.Column('submitted_at', sa.DateTime(), nullable=True),
            sa.Column('decided_at', sa.DateTime(), nullable=True),
            sa.Column('cancelled_at', sa.DateTime(), nullable=True),
            sa.Column('cancel_reason', sa.Text(), nullable=True),
            sa.Column('vehicle_source', sa.String(20), nullable=True),
            sa.Column('vehicle_id', sa.Integer(), sa.ForeignKey('gh_vehicles.id', ondelete='SET NULL'), nullable=True),
            sa.Column('vehicle_no', sa.String(50), nullable=True),
            sa.Column('driver_name', sa.String(150), nullable=True),
            sa.Column('driver_phone', sa.String(50), nullable=True),
            sa.Column('vendor_name', sa.String(150), nullable=True),
            sa.Column('vendor_email', sa.String(150), nullable=True),
            sa.Column('duty_slip_no', sa.String(80), nullable=True),
            sa.Column('vehicle_reporting_time', sa.Time(), nullable=True),
            sa.Column('allocation_start', sa.DateTime(), nullable=True),
            sa.Column('allocation_end', sa.DateTime(), nullable=True),
            sa.Column('desk_remarks', sa.Text(), nullable=True),
            sa.Column('arranged_by_id', sa.String(50), sa.ForeignKey('employees.employee_id'), nullable=True),
            sa.Column('arranged_at', sa.DateTime(), nullable=True),
            sa.Column('arrangement_version', sa.Integer(), nullable=False, server_default='0'),
            sa.Column('arrangement_approved_by_id', sa.String(50), sa.ForeignKey('employees.employee_id'), nullable=True),
            sa.Column('arrangement_approved_at', sa.DateTime(), nullable=True),
            sa.Column('completed_at', sa.DateTime(), nullable=True),
            sa.Column('created_at', sa.DateTime(), nullable=False),
            sa.Column('updated_at', sa.DateTime(), nullable=False),
        )
        op.create_index('ix_vr_requests_site_id', 'vr_requests', ['site_id'])
        op.create_index('ix_vr_requests_applicant_id', 'vr_requests', ['applicant_id'])
        op.create_index('ix_vr_requests_travel_date', 'vr_requests', ['travel_date'])
        op.create_index('ix_vr_requests_status', 'vr_requests', ['status'])
        op.create_index('ix_vr_requests_vehicle_id', 'vr_requests', ['vehicle_id'])

    # Seed default 'use -> all' and carry over guest_house desk/adminhead grants for JSW Jaigarh Port (5110)
    if insp.has_table('sites') and insp.has_table('app_grants'):
        jgd = conn.execute(sa.text("SELECT id FROM sites WHERE code = '5110'")).fetchone()
        if jgd:
            jgd_id = jgd[0]
            existing = conn.execute(
                sa.text("SELECT COUNT(*) FROM app_grants WHERE app_code = 'vehicle_req' AND site_id = :sid"),
                {"sid": jgd_id},
            ).scalar()
            if not existing:
                conn.execute(sa.text(
                    "INSERT INTO app_grants (site_id, app_code, permission, subject_type, subject_value) "
                    "VALUES (:sid, 'vehicle_req', 'use', 'all', '')"
                ), {"sid": jgd_id})
                # Mirror existing guest_house desk & adminhead grants onto vehicle_req for smooth rollout
                gh_grants = conn.execute(sa.text(
                    "SELECT permission, subject_type, subject_value FROM app_grants "
                    "WHERE app_code = 'guest_house' AND site_id = :sid AND permission IN ('desk', 'adminhead', 'reports')"
                ), {"sid": jgd_id}).fetchall()
                for perm, stype, sval in gh_grants:
                    conn.execute(sa.text(
                        "INSERT INTO app_grants (site_id, app_code, permission, subject_type, subject_value) "
                        "SELECT :sid, 'vehicle_req', :perm, :stype, :sval "
                        "WHERE NOT EXISTS (SELECT 1 FROM app_grants WHERE site_id = :sid AND app_code = 'vehicle_req' "
                        "AND permission = :perm AND subject_type = :stype AND subject_value = :sval)"
                    ), {"sid": jgd_id, "perm": perm, "stype": stype, "sval": sval})


def downgrade():
    conn = op.get_bind()
    insp = sa.inspect(conn)
    if insp.has_table('vr_requests'):
        op.drop_table('vr_requests')
    if insp.has_table('app_grants'):
        conn.execute(sa.text("DELETE FROM app_grants WHERE app_code = 'vehicle_req'"))
