"""add open_mode to other_apps_items

Revision ID: 3c4d5e6f7a8b
Revises: 2b3c4d5e6f7a
Create Date: 2026-12-14 10:15:00.000000
"""
from alembic import op
import sqlalchemy as sa


revision = '3c4d5e6f7a8b'
down_revision = '2b3c4d5e6f7a'
branch_labels = None
depends_on = None


def upgrade():
    conn = op.get_bind()
    cols = {col["name"] for col in sa.inspect(conn).get_columns("other_apps_items")}
    if "open_mode" not in cols:
        with op.batch_alter_table("other_apps_items") as batch:
            batch.add_column(sa.Column("open_mode", sa.String(length=20), nullable=False, server_default="iframe"))


def downgrade():
    conn = op.get_bind()
    cols = {col["name"] for col in sa.inspect(conn).get_columns("other_apps_items")}
    if "open_mode" in cols:
        with op.batch_alter_table("other_apps_items") as batch:
            batch.drop_column("open_mode")
