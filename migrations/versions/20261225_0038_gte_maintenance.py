"""Add a cross-process GTE admission gate and durable in-flight records."""

from alembic import op
import sqlalchemy as sa

revision = "20261225_0038"
down_revision = "20261222_0037"
branch_labels = None
depends_on = None


def upgrade() -> None:
    gate = op.create_table(
        "gte_maintenance_gate",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.CheckConstraint("id = 1", name="ck_gte_maintenance_singleton"),
    )
    op.create_table(
        "gte_maintenance_requests",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.bulk_insert(gate, [{"id": 1, "enabled": False}])


def downgrade() -> None:
    op.drop_table("gte_maintenance_requests")
    op.drop_table("gte_maintenance_gate")
