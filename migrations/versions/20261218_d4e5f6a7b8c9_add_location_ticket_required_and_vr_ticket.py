"""add ticket_required to gh_locations and ticket_file to vr_requests

Revision ID: d4e5f6a7b8c9
Revises: c3d4e5f6a7b8
Create Date: 2026-12-18 16:45:00.000000
"""
from alembic import op
import sqlalchemy as sa


revision = 'd4e5f6a7b8c9'
down_revision = 'c3d4e5f6a7b8'
branch_labels = None
depends_on = None


def upgrade():
    conn = op.get_bind()
    insp = sa.inspect(conn)
    if insp.has_table('gh_locations'):
        cols = {c['name'] for c in insp.get_columns('gh_locations')}
        if 'ticket_required' not in cols:
            with op.batch_alter_table('gh_locations') as batch:
                batch.add_column(sa.Column('ticket_required', sa.Boolean(), nullable=False, server_default=sa.text('0')))
    if insp.has_table('vr_requests'):
        cols = {c['name'] for c in insp.get_columns('vr_requests')}
        if 'ticket_file' not in cols:
            with op.batch_alter_table('vr_requests') as batch:
                batch.add_column(sa.Column('ticket_file', sa.String(length=255), nullable=True))


def downgrade():
    conn = op.get_bind()
    insp = sa.inspect(conn)
    if insp.has_table('vr_requests'):
        cols = {c['name'] for c in insp.get_columns('vr_requests')}
        if 'ticket_file' in cols:
            with op.batch_alter_table('vr_requests') as batch:
                batch.drop_column('ticket_file')
    if insp.has_table('gh_locations'):
        cols = {c['name'] for c in insp.get_columns('gh_locations')}
        if 'ticket_required' in cols:
            with op.batch_alter_table('gh_locations') as batch:
                batch.drop_column('ticket_required')
