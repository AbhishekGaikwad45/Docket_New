"""add site_id and per-site uniqueness to gh_visit_purposes

Revision ID: 4d5e6f7a8b9c
Revises: 3c4d5e6f7a8b
Create Date: 2026-12-14 10:35:00.000000
"""
from alembic import op
import sqlalchemy as sa


revision = '4d5e6f7a8b9c'
down_revision = '3c4d5e6f7a8b'
branch_labels = None
depends_on = None


def upgrade():
    conn = op.get_bind()
    insp = sa.inspect(conn)
    if not insp.has_table('gh_visit_purposes'):
        return
    cols = {col['name'] for col in insp.get_columns('gh_visit_purposes')}
    uqs = [uc['name'] for uc in insp.get_unique_constraints('gh_visit_purposes') if uc.get('name')]
    if 'site_id' not in cols or 'uq_gh_visit_purposes_name' in uqs:
        with op.batch_alter_table('gh_visit_purposes', recreate='always') as batch:
            for uc_name in uqs:
                if uc_name != 'uq_gh_visit_purposes_site_name':
                    batch.drop_constraint(uc_name, type_='unique')
            if 'site_id' not in cols:
                batch.add_column(sa.Column('site_id', sa.Integer(), nullable=True))
            if 'uq_gh_visit_purposes_site_name' not in uqs:
                batch.create_unique_constraint('uq_gh_visit_purposes_site_name', ['site_id', 'name'])
        try:
            op.create_index('ix_gh_visit_purposes_site_id', 'gh_visit_purposes', ['site_id'])
        except Exception:
            pass

    row = conn.execute(sa.text("SELECT id FROM sites WHERE code = '5110'")).fetchone()
    if not row:
        row = conn.execute(sa.text("SELECT id FROM sites ORDER BY id LIMIT 1")).fetchone()
    if row:
        conn.execute(sa.text("UPDATE gh_visit_purposes SET site_id = :sid WHERE site_id IS NULL"), {'sid': row[0]})


def downgrade():
    conn = op.get_bind()
    insp = sa.inspect(conn)
    if not insp.has_table('gh_visit_purposes'):
        return
    cols = {col['name'] for col in insp.get_columns('gh_visit_purposes')}
    if 'site_id' in cols:
        with op.batch_alter_table('gh_visit_purposes', recreate='always') as batch:
            try:
                batch.drop_constraint('uq_gh_visit_purposes_site_name', type_='unique')
            except Exception:
                pass
            batch.drop_column('site_id')
