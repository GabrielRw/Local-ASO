"""Favorite keywords: listed first in the rankings, whatever their rank."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0030"
down_revision: str | None = "0029"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("tracking_targets") as batch:
        batch.add_column(
            sa.Column("favorite", sa.Boolean(), nullable=False, server_default=sa.false())
        )


def downgrade() -> None:
    with op.batch_alter_table("tracking_targets") as batch:
        batch.drop_column("favorite")
