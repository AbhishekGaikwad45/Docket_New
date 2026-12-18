"""add ticket_missing_reason to vr_requests when ticket is not available

Revision ID: f1e2d3c4b5a6
Revises: d4e5f6a7b8c9
Create Date: 2026-12-18 16:50:00.000000
"""
from alembic import op
import sqlalchemy as sa


revision = 'f1e2d3c4b5a6'
down_revision = 'd4e5f6a7b8c9'
branch_labels = None
depends_on = None


def upgrade():
    conn = op.get_bind()
    insp = sa.inspect(conn)
    if insp.has_table('vr_requests'):
        cols = {c['name'] for c in insp.get_columns('vr_requests')}
        if 'ticket_missing_reason' not in cols:
            with op.batch_alter_table('vr_requests') as batch:
                batch.add_column(sa.Column('ticket_missing_reason', sa.String(length=255), nullable=True))


def downgrade():
    conn = op.get_bind()
    insp = sa.inspect(conn)
    if insp.has_table('vr_requests'):
        cols = {c['name'] for c in insp.get_columns('vr_requests')}
        if 'ticket_missing_reason' in cols:
            with op.batch_alter_table('vr_requests') as batch:
                batch.drop_column('ticket_missing_reason')
