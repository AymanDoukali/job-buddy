"""add cv_drafts.engine

Revision ID: 0009
Revises: 0008
Create Date: 2026-11-04 22:10:00.000000

Purely additive: existing drafts become engine "legacy".
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0009'
down_revision: Union[str, Sequence[str], None] = '0008'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    with op.batch_alter_table('cv_drafts', schema=None) as batch_op:
        batch_op.add_column(
            sa.Column('engine', sa.String(length=16), server_default='legacy', nullable=False)
        )


def downgrade() -> None:
    """Downgrade schema."""
    with op.batch_alter_table('cv_drafts', schema=None) as batch_op:
        batch_op.drop_column('engine')
