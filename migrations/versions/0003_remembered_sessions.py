"""Revocable, device-specific password sessions."""
from alembic import op
import sqlalchemy as sa

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("remembered_sessions", sa.Column("id", sa.String, primary_key=True),
                    sa.Column("expires", sa.Float, nullable=False))


def downgrade():
    op.drop_table("remembered_sessions")
