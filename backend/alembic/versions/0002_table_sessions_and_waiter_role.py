"""table sessions (staff opens a table) + waiter role

Revision ID: 0002
Revises: 0001
"""
from alembic import op
import sqlalchemy as sa

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_constraint("ck_staff_role", "staff_users", type_="check")
    op.create_check_constraint("ck_staff_role", "staff_users", "role IN ('admin','kitchen','waiter')")

    op.create_table(
        "table_sessions",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("table_id", sa.Integer(), sa.ForeignKey("tables.id"), nullable=False),
        sa.Column("status", sa.String(10), nullable=False),
        sa.Column("opened_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("opened_by_staff_id", sa.Integer(), nullable=True),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("closed_by_staff_id", sa.Integer(), nullable=True),
        sa.Column("close_reason", sa.String(20), nullable=True),
    )
    op.create_index("ix_table_sessions_table_id", "table_sessions", ["table_id"])
    op.create_index("ix_table_sessions_status", "table_sessions", ["status"])
    op.create_index("uq_one_open_session_per_table", "table_sessions", ["table_id"], unique=True,
                    postgresql_where=sa.text("status = 'open'"))

    op.add_column("orders", sa.Column("table_session_id", sa.Integer(), nullable=True))
    op.create_foreign_key("fk_orders_table_session", "orders", "table_sessions", ["table_session_id"], ["id"])
    op.create_index("ix_orders_table_session_id", "orders", ["table_session_id"])


def downgrade() -> None:
    op.drop_index("ix_orders_table_session_id", "orders")
    op.drop_constraint("fk_orders_table_session", "orders", type_="foreignkey")
    op.drop_column("orders", "table_session_id")
    op.drop_table("table_sessions")
    op.execute("UPDATE staff_users SET role='kitchen' WHERE role='waiter'")
    op.drop_constraint("ck_staff_role", "staff_users", type_="check")
    op.create_check_constraint("ck_staff_role", "staff_users", "role IN ('admin','kitchen')")
