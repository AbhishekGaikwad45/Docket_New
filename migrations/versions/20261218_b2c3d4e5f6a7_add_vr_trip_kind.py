"""add trip_kind to vr_requests to distinguish Single Trip, Round Trip (same date), and Return (different date)

Revision ID: b2c3d4e5f6a7
Revises: a1b2c3d4e5f7
Create Date: 2026-12-18 15:10:00.000000
"""
from alembic import op
import sqlalchemy as sa


revision = 'b2c3d4e5f6a7'
down_revision = 'a1b2c3d4e5f7'
branch_labels = None
depends_on = None


def upgrade():
    conn = op.get_bind()
    insp = sa.inspect(conn)
    if not insp.has_table('vr_requests'):
        return
    cols = {c['name'] for c in insp.get_columns('vr_requests')}
    if 'trip_kind' not in cols:
        with op.batch_alter_table('vr_requests') as batch:
            batch.add_column(sa.Column('trip_kind', sa.String(length=20), nullable=False, server_default='Single Trip'))


def downgrade():
    conn = op.get_bind()
    insp = sa.inspect(conn)
    if not insp.has_table('vr_requests'):
        return
    cols = {c['name'] for c in insp.get_columns('vr_requests')}
    if 'trip_kind' in cols:
        with op.batch_alter_table('vr_requests') as batch:
            batch.drop_column('trip_kind')
