"""add has_ticket to vr_requests for yes/no ticket selection

Revision ID: a2b3c4d5e6f7
Revises: f1e2d3c4b5a6
Create Date: 2026-12-19 16:48:00.000000
"""
from alembic import op
import sqlalchemy as sa


revision = 'a2b3c4d5e6f7'
down_revision = 'f1e2d3c4b5a6'
branch_labels = None
depends_on = None


def upgrade():
    conn = op.get_bind()
    insp = sa.inspect(conn)
    if insp.has_table('vr_requests'):
        cols = {c['name'] for c in insp.get_columns('vr_requests')}
        if 'has_ticket' not in cols:
            with op.batch_alter_table('vr_requests') as batch:
                batch.add_column(sa.Column('has_ticket', sa.Boolean(), nullable=True))


def downgrade():
    conn = op.get_bind()
    insp = sa.inspect(conn)
    if insp.has_table('vr_requests'):
        cols = {c['name'] for c in insp.get_columns('vr_requests')}
        if 'has_ticket' in cols:
            with op.batch_alter_table('vr_requests') as batch:
                batch.drop_column('has_ticket')
