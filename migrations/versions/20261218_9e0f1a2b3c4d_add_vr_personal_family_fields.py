"""add personal_for and family member contact fields to vr_requests

Revision ID: 9e0f1a2b3c4d
Revises: 8b9c0d1e2f4a
Create Date: 2026-12-18 14:45:00.000000
"""
from alembic import op
import sqlalchemy as sa


revision = '9e0f1a2b3c4d'
down_revision = '8b9c0d1e2f4a'
branch_labels = None
depends_on = None


def upgrade():
    conn = op.get_bind()
    insp = sa.inspect(conn)
    if not insp.has_table('vr_requests'):
        return
    cols = {c['name'] for c in insp.get_columns('vr_requests')}
    with op.batch_alter_table('vr_requests') as batch:
        if 'personal_for' not in cols:
            batch.add_column(sa.Column('personal_for', sa.String(length=20), nullable=True))
        if 'family_member_name' not in cols:
            batch.add_column(sa.Column('family_member_name', sa.String(length=150), nullable=True))
        if 'family_contact_no' not in cols:
            batch.add_column(sa.Column('family_contact_no', sa.String(length=50), nullable=True))


def downgrade():
    conn = op.get_bind()
    insp = sa.inspect(conn)
    if not insp.has_table('vr_requests'):
        return
    cols = {c['name'] for c in insp.get_columns('vr_requests')}
    with op.batch_alter_table('vr_requests') as batch:
        for col in ('family_contact_no', 'family_member_name', 'personal_for'):
            if col in cols:
                batch.drop_column(col)
