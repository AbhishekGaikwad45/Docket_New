"""add optional transit_details and return_transit_details to vr_requests

Revision ID: c3d4e5f6a7b8
Revises: b2c3d4e5f6a7
Create Date: 2026-12-18 16:18:00.000000
"""
from alembic import op
import sqlalchemy as sa


revision = 'c3d4e5f6a7b8'
down_revision = 'b2c3d4e5f6a7'
branch_labels = None
depends_on = None


def upgrade():
    conn = op.get_bind()
    insp = sa.inspect(conn)
    if not insp.has_table('vr_requests'):
        return
    cols = {c['name'] for c in insp.get_columns('vr_requests')}
    with op.batch_alter_table('vr_requests') as batch:
        if 'transit_details' not in cols:
            batch.add_column(sa.Column('transit_details', sa.String(length=255), nullable=True))
        if 'return_transit_details' not in cols:
            batch.add_column(sa.Column('return_transit_details', sa.String(length=255), nullable=True))


def downgrade():
    conn = op.get_bind()
    insp = sa.inspect(conn)
    if not insp.has_table('vr_requests'):
        return
    cols = {c['name'] for c in insp.get_columns('vr_requests')}
    with op.batch_alter_table('vr_requests') as batch:
        for col in ('return_transit_details', 'transit_details'):
            if col in cols:
                batch.drop_column(col)
