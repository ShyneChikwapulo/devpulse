"""create linkedin deliveries

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-15
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

STATUSES = "status in ('pending', 'sending', 'sent', 'uncertain', 'failed')"


def upgrade() -> None:
    op.create_table(
        "linkedin_deliveries",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("owner_id", sa.Text(), nullable=False),
        sa.Column("post_id", sa.BigInteger(), nullable=False),
        sa.Column("publication_id", sa.BigInteger(), nullable=False),
        sa.Column("status", sa.Text(), server_default="pending", nullable=False),
        sa.Column("attempts", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("create_started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("post_urn", sa.Text(), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.ForeignKeyConstraint(["post_id"], ["posts.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["publication_id"], ["publications.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("owner_id", "post_id", name="uq_linkedin_deliveries_post"),
        sa.CheckConstraint(STATUSES, name="ck_linkedin_deliveries_status"),
        sa.CheckConstraint("attempts >= 0", name="ck_linkedin_deliveries_attempts"),
    )
    op.create_index(
        "ix_linkedin_deliveries_owner_status", "linkedin_deliveries", ["owner_id", "status"]
    )


def downgrade() -> None:
    op.drop_index("ix_linkedin_deliveries_owner_status", table_name="linkedin_deliveries")
    op.drop_table("linkedin_deliveries")
