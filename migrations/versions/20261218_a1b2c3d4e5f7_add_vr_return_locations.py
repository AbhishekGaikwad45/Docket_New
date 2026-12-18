"""add return_pickup_location and return_destination to vr_requests

Revision ID: a1b2c3d4e5f7
Revises: 9e0f1a2b3c4d
Create Date: 2026-12-18 15:05:00.000000
"""
from alembic import op
import sqlalchemy as sa


revision = 'a1b2c3d4e5f7'
down_revision = '9e0f1a2b3c4d'
branch_labels = None
depends_on = None


def upgrade():
    conn = op.get_bind()
    insp = sa.inspect(conn)
    if not insp.has_table('vr_requests'):
        return
    cols = {c['name'] for c in insp.get_columns('vr_requests')}
    with op.batch_alter_table('vr_requests') as batch:
        if 'return_pickup_location' not in cols:
            batch.add_column(sa.Column('return_pickup_location', sa.String(length=255), nullable=True))
        if 'return_destination' not in cols:
            batch.add_column(sa.Column('return_destination', sa.String(length=255), nullable=True))


def downgrade():
    conn = op.get_bind()
    insp = sa.inspect(conn)
    if not insp.has_table('vr_requests'):
        return
    cols = {c['name'] for c in insp.get_columns('vr_requests')}
    with op.batch_alter_table('vr_requests') as batch:
        for col in ('return_destination', 'return_pickup_location'):
            if col in cols:
                batch.drop_column(col)
