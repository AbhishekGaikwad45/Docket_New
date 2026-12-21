"""add vr_rates and vr_round_trip_destinations tables

Revision ID: b3c4d5e6f7a8
Revises: a2b3c4d5e6f7
Create Date: 2026-12-21 12:02:00.000000
"""
from alembic import op
import sqlalchemy as sa


revision = 'b3c4d5e6f7a8'
down_revision = 'a2b3c4d5e6f7'
branch_labels = None
depends_on = None


def upgrade():
    conn = op.get_bind()
    insp = sa.inspect(conn)
    if not insp.has_table('vr_rates'):
        op.create_table(
            'vr_rates',
            sa.Column('id', sa.Integer(), primary_key=True),
            sa.Column('site_id', sa.Integer(), sa.ForeignKey('sites.id', ondelete='SET NULL'), nullable=True),
            sa.Column('trip_type', sa.String(length=40), nullable=False),
            sa.Column('amount', sa.Integer(), nullable=False, server_default='0'),
            sa.Column('remarks', sa.String(length=255), nullable=True),
            sa.Column('is_active', sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.UniqueConstraint('site_id', 'trip_type', name='uq_vr_rates_site_trip'),
        )
        op.create_index('ix_vr_rates_site_id', 'vr_rates', ['site_id'])
    if not insp.has_table('vr_round_trip_destinations'):
        op.create_table(
            'vr_round_trip_destinations',
            sa.Column('id', sa.Integer(), primary_key=True),
            sa.Column('site_id', sa.Integer(), sa.ForeignKey('sites.id', ondelete='SET NULL'), nullable=True),
            sa.Column('name', sa.String(length=150), nullable=False),
            sa.Column('ticket_required', sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column('remarks', sa.String(length=255), nullable=True),
            sa.Column('is_active', sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.UniqueConstraint('site_id', 'name', name='uq_vr_rt_dest_site_name'),
        )
        op.create_index('ix_vr_round_trip_destinations_site_id', 'vr_round_trip_destinations', ['site_id'])


def downgrade():
    conn = op.get_bind()
    insp = sa.inspect(conn)
    if insp.has_table('vr_round_trip_destinations'):
        op.drop_table('vr_round_trip_destinations')
    if insp.has_table('vr_rates'):
        op.drop_table('vr_rates')
