"""add vehicle gatepass module tables (vgp_types, vgp_requests, vgp_documents)

Revision ID: 9e8d7c6b5a4f
Revises: d5e6f7a8b9c0
Create Date: 2026-12-17 14:20:00.000000
"""
from alembic import op
import sqlalchemy as sa


revision = '9e8d7c6b5a4f'
down_revision = 'd5e6f7a8b9c0'
branch_labels = None
depends_on = None


def upgrade():
    conn = op.get_bind()
    insp = sa.inspect(conn)

    if not insp.has_table('vgp_types'):
        op.create_table(
            'vgp_types',
            sa.Column('id', sa.Integer(), primary_key=True),
            sa.Column('site_id', sa.Integer(), sa.ForeignKey('sites.id', ondelete='CASCADE'), nullable=False),
            sa.Column('name', sa.String(length=150), nullable=False),
            sa.Column('code', sa.String(length=50), nullable=True),
            sa.Column('description', sa.String(length=255), nullable=True),
            sa.Column('sticker_color', sa.String(length=20), nullable=False, server_default='#ffff00'),
            sa.Column('sticker_text_color', sa.String(length=20), nullable=False, server_default='#000000'),
            sa.Column('default_validity_days', sa.Integer(), nullable=False, server_default='365'),
            sa.Column('required_docs_json', sa.Text(), nullable=False, server_default='[]'),
            sa.Column('is_active', sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column('created_at', sa.DateTime(), nullable=False, server_default=sa.text('CURRENT_TIMESTAMP')),
            sa.UniqueConstraint('site_id', 'name', name='uq_vgp_types_site_name'),
        )
        op.create_index('ix_vgp_types_site_id', 'vgp_types', ['site_id'])

    if not insp.has_table('vgp_requests'):
        op.create_table(
            'vgp_requests',
            sa.Column('id', sa.Integer(), primary_key=True),
            sa.Column('site_id', sa.Integer(), sa.ForeignKey('sites.id', ondelete='SET NULL'), nullable=True),
            sa.Column('req_no', sa.String(length=30), nullable=True, unique=True),
            sa.Column('applicant_id', sa.String(length=50), sa.ForeignKey('employees.employee_id'), nullable=False),
            sa.Column('gatepass_type_id', sa.Integer(), sa.ForeignKey('vgp_types.id', ondelete='SET NULL'), nullable=True),
            sa.Column('gatepass_type_name', sa.String(length=150), nullable=False),
            sa.Column('vehicle_no', sa.String(length=50), nullable=False),
            sa.Column('contact_name', sa.String(length=150), nullable=False),
            sa.Column('contact_email', sa.String(length=150), nullable=True),
            sa.Column('contact_phone', sa.String(length=50), nullable=False),
            sa.Column('status', sa.String(length=20), nullable=False, server_default='pending'),
            sa.Column('valid_till', sa.Date(), nullable=True),
            sa.Column('rejection_comment', sa.Text(), nullable=True),
            sa.Column('decided_by_id', sa.String(length=50), sa.ForeignKey('employees.employee_id'), nullable=True),
            sa.Column('decided_at', sa.DateTime(), nullable=True),
            sa.Column('submitted_at', sa.DateTime(), nullable=True),
            sa.Column('created_at', sa.DateTime(), nullable=False, server_default=sa.text('CURRENT_TIMESTAMP')),
            sa.Column('updated_at', sa.DateTime(), nullable=False, server_default=sa.text('CURRENT_TIMESTAMP')),
        )
        op.create_index('ix_vgp_requests_site_id', 'vgp_requests', ['site_id'])
        op.create_index('ix_vgp_requests_req_no', 'vgp_requests', ['req_no'], unique=True)
        op.create_index('ix_vgp_requests_applicant_id', 'vgp_requests', ['applicant_id'])
        op.create_index('ix_vgp_requests_gatepass_type_id', 'vgp_requests', ['gatepass_type_id'])
        op.create_index('ix_vgp_requests_vehicle_no', 'vgp_requests', ['vehicle_no'])
        op.create_index('ix_vgp_requests_status', 'vgp_requests', ['status'])

    if not insp.has_table('vgp_documents'):
        op.create_table(
            'vgp_documents',
            sa.Column('id', sa.Integer(), primary_key=True),
            sa.Column('request_id', sa.Integer(), sa.ForeignKey('vgp_requests.id', ondelete='CASCADE'), nullable=False),
            sa.Column('doc_key', sa.String(length=50), nullable=False),
            sa.Column('doc_label', sa.String(length=150), nullable=False),
            sa.Column('expiry_date', sa.Date(), nullable=True),
            sa.Column('comment', sa.Text(), nullable=True),
            sa.Column('file_name', sa.String(length=255), nullable=False),
            sa.Column('stored_path', sa.String(length=500), nullable=False),
            sa.Column('content_type', sa.String(length=120), nullable=True),
            sa.Column('uploaded_at', sa.DateTime(), nullable=False, server_default=sa.text('CURRENT_TIMESTAMP')),
        )
        op.create_index('ix_vgp_documents_request_id', 'vgp_documents', ['request_id'])

    # Enable module & default 'use -> all' grant for active sites if app_grants/app_settings exist
    if insp.has_table('sites') and insp.has_table('app_grants'):
        sites = conn.execute(sa.text("SELECT id FROM sites WHERE code IN ('5110', '5130')")).fetchall()
        for (sid,) in sites:
            exists_grant = conn.execute(sa.text(
                "SELECT 1 FROM app_grants WHERE site_id = :sid AND app_code = 'vehicle_gatepass' "
                "AND permission = 'use' AND subject_type = 'all' AND subject_value = ''"
            ), {"sid": sid}).fetchone()
            if not exists_grant:
                conn.execute(sa.text(
                    "INSERT INTO app_grants (site_id, app_code, permission, subject_type, subject_value) "
                    "VALUES (:sid, 'vehicle_gatepass', 'use', 'all', '')"
                ), {"sid": sid})
            if insp.has_table('app_settings'):
                k = f"enabled__site_{sid}"
                exists_setting = conn.execute(sa.text(
                    "SELECT 1 FROM app_settings WHERE app_code = 'vehicle_gatepass' AND key = :k"
                ), {"k": k}).fetchone()
                if not exists_setting:
                    conn.execute(sa.text(
                        "INSERT INTO app_settings (app_code, key, value) VALUES ('vehicle_gatepass', :k, 'true')"
                    ), {"k": k})


def downgrade():
    conn = op.get_bind()
    insp = sa.inspect(conn)
    if insp.has_table('vgp_documents'):
        op.drop_table('vgp_documents')
    if insp.has_table('vgp_requests'):
        op.drop_table('vgp_requests')
    if insp.has_table('vgp_types'):
        op.drop_table('vgp_types')
    if insp.has_table('app_grants'):
        conn.execute(sa.text("DELETE FROM app_grants WHERE app_code = 'vehicle_gatepass'"))
    if insp.has_table('app_settings'):
        conn.execute(sa.text("DELETE FROM app_settings WHERE app_code = 'vehicle_gatepass'"))
