"""add trip arrangement/driver rating columns and vr_driver_ratings table

Revision ID: d5e6f7a8b9c0
Revises: c4d5e6f7a8b9
Create Date: 2026-12-21 13:20:00.000000
"""
from alembic import op
import sqlalchemy as sa


revision = 'd5e6f7a8b9c0'
down_revision = 'c4d5e6f7a8b9'
branch_labels = None
depends_on = None


def upgrade():
    conn = op.get_bind()
    insp = sa.inspect(conn)
    if insp.has_table('vr_requests'):
        cols = {c['name'] for c in insp.get_columns('vr_requests')}
        to_add = [
            sa.Column('admin_rating', sa.Integer(), nullable=True),
            sa.Column('driver_rating', sa.Integer(), nullable=True),
            sa.Column('feedback_remarks', sa.String(length=500), nullable=True),
            sa.Column('rated_at', sa.DateTime(), nullable=True),
        ]
        missing = [c for c in to_add if c.name not in cols]
        if missing:
            with op.batch_alter_table('vr_requests') as batch:
                for col in missing:
                    batch.add_column(col)

    if not insp.has_table('vr_driver_ratings'):
        op.create_table(
            'vr_driver_ratings',
            sa.Column('id', sa.Integer(), primary_key=True),
            sa.Column('site_id', sa.Integer(), sa.ForeignKey('sites.id', ondelete='SET NULL'), nullable=True),
            sa.Column('driver_key', sa.String(length=200), nullable=False),
            sa.Column('vehicle_source', sa.String(length=20), nullable=False, server_default='company'),
            sa.Column('driver_name', sa.String(length=150), nullable=False),
            sa.Column('driver_phone', sa.String(length=50), nullable=True),
            sa.Column('vendor_name', sa.String(length=150), nullable=True),
            sa.Column('vehicle_no', sa.String(length=50), nullable=True),
            sa.Column('total_ratings', sa.Integer(), nullable=False, server_default='0'),
            sa.Column('rating_sum', sa.Integer(), nullable=False, server_default='0'),
            sa.Column('avg_rating', sa.Float(), nullable=False, server_default='0'),
            sa.Column('last_rated_at', sa.DateTime(), nullable=True),
            sa.Column('updated_at', sa.DateTime(), nullable=False, server_default=sa.func.current_timestamp()),
            sa.UniqueConstraint('site_id', 'driver_key', name='uq_vr_driver_rating_site_key'),
        )
        op.create_index('ix_vr_driver_ratings_site_id', 'vr_driver_ratings', ['site_id'])


def downgrade():
    conn = op.get_bind()
    insp = sa.inspect(conn)
    if insp.has_table('vr_driver_ratings'):
        op.drop_table('vr_driver_ratings')
    if insp.has_table('vr_requests'):
        cols = {c['name'] for c in insp.get_columns('vr_requests')}
        with op.batch_alter_table('vr_requests') as batch:
            for name in ('rated_at', 'feedback_remarks', 'driver_rating', 'admin_rating'):
                if name in cols:
                    batch.drop_column(name)
