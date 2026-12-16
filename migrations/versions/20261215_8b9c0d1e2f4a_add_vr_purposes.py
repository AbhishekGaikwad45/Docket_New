"""add vr_purposes master table for vehicle requisition

Revision ID: 8b9c0d1e2f4a
Revises: 9d8e7f6a5b4c
Create Date: 2026-12-15 12:30:00.000000
"""
from alembic import op
import sqlalchemy as sa


revision = '8b9c0d1e2f4a'
down_revision = '9d8e7f6a5b4c'
branch_labels = None
depends_on = None


DEFAULT_PURPOSES = (
    ("Official Duty / Site Visit", "Routine port / plant operational travel"),
    ("Airport / Railway Station Pickup & Drop", "Transit pickup or drop"),
    ("Client / Vendor / Govt Meeting", "External business or statutory meeting"),
    ("Port / Jetty Operation", "Jetty or berth movement"),
    ("Medical / Emergency", "Medical or urgent requirement"),
    ("Personal Travel", "Personal pickup / drop under employee tariff"),
)


def upgrade():
    conn = op.get_bind()
    insp = sa.inspect(conn)
    if not insp.has_table('vr_purposes'):
        op.create_table(
            'vr_purposes',
            sa.Column('id', sa.Integer(), primary_key=True),
            sa.Column('site_id', sa.Integer(), sa.ForeignKey('sites.id', ondelete='SET NULL'), nullable=True),
            sa.Column('name', sa.String(150), nullable=False),
            sa.Column('description', sa.String(255), nullable=True),
            sa.Column('is_active', sa.Boolean(), nullable=False, server_default=sa.text('1')),
            sa.UniqueConstraint('site_id', 'name', name='uq_vr_purposes_site_name'),
        )
        op.create_index('ix_vr_purposes_site_id', 'vr_purposes', ['site_id'])

    if insp.has_table('sites'):
        sites = conn.execute(sa.text("SELECT id, code FROM sites WHERE code IN ('5110', '5130')")).fetchall()
        for sid, _ in sites:
            cnt = conn.execute(sa.text("SELECT COUNT(*) FROM vr_purposes WHERE site_id = :sid"), {"sid": sid}).scalar()
            if not cnt:
                for pname, pdesc in DEFAULT_PURPOSES:
                    conn.execute(sa.text(
                        "INSERT INTO vr_purposes (site_id, name, description, is_active) VALUES (:sid, :n, :d, 1)"
                    ), {"sid": sid, "n": pname, "d": pdesc})


def downgrade():
    conn = op.get_bind()
    insp = sa.inspect(conn)
    if insp.has_table('vr_purposes'):
        op.drop_table('vr_purposes')
