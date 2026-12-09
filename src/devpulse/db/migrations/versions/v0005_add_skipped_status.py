"""add the skipped post status

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-09
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

BEFORE = (
    "status in ('received', 'analysing', 'needs_review', 'ready', 'approved', "
    "'scheduled', 'publishing', 'published', 'failed')"
)
AFTER = (
    "status in ('received', 'analysing', 'needs_review', 'ready', 'approved', "
    "'scheduled', 'publishing', 'published', 'failed', 'skipped')"
)


def upgrade() -> None:
    op.drop_constraint("ck_posts_status", "posts", type_="check")
    op.create_check_constraint("ck_posts_status", "posts", AFTER)


def downgrade() -> None:
    op.execute("UPDATE posts SET status = 'needs_review' WHERE status = 'skipped'")
    op.drop_constraint("ck_posts_status", "posts", type_="check")
    op.create_check_constraint("ck_posts_status", "posts", BEFORE)
