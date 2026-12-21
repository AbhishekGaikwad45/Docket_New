"""add vr_user_ratings table for tracking user cancellation ratings

Revision ID: c4d5e6f7a8b9
Revises: b3c4d5e6f7a8
Create Date: 2026-12-21 13:00:00.000000
"""
from alembic import op
import sqlalchemy as sa


revision = 'c4d5e6f7a8b9'
down_revision = 'b3c4d5e6f7a8'
branch_labels = None
depends_on = None


def upgrade():
    conn = op.get_bind()
    insp = sa.inspect(conn)
    if not insp.has_table('vr_user_ratings'):
        op.create_table(
            'vr_user_ratings',
            sa.Column('id', sa.Integer(), primary_key=True),
            sa.Column('site_id', sa.Integer(), sa.ForeignKey('sites.id', ondelete='SET NULL'), nullable=True),
            sa.Column('employee_id', sa.String(length=50), sa.ForeignKey('employees.employee_id', ondelete='CASCADE'), nullable=False),
            sa.Column('rating_score', sa.Integer(), nullable=False, server_default='5'),
            sa.Column('rating_label', sa.String(length=20), nullable=False, server_default='Good'),
            sa.Column('cancel_count', sa.Integer(), nullable=False, server_default='0'),
            sa.Column('last_cancelled_at', sa.DateTime(), nullable=True),
            sa.Column('updated_at', sa.DateTime(), nullable=False, server_default=sa.func.current_timestamp()),
            sa.UniqueConstraint('site_id', 'employee_id', name='uq_vr_user_rating_site_emp'),
        )
        op.create_index('ix_vr_user_ratings_site_id', 'vr_user_ratings', ['site_id'])
        op.create_index('ix_vr_user_ratings_employee_id', 'vr_user_ratings', ['employee_id'])


def downgrade():
    conn = op.get_bind()
    insp = sa.inspect(conn)
    if insp.has_table('vr_user_ratings'):
        op.drop_table('vr_user_ratings')
