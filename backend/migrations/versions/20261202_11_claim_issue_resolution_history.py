"""add persistent reviewer issue-resolution history

Revision ID: 20261202_11
Revises: 20261202_10
"""

import sqlalchemy as sa
from alembic import op


revision = '20261202_11'
down_revision = '20261202_10'
branch_labels = None
depends_on = None


def upgrade():
    columns = {
        column['name']
        for column in sa.inspect(op.get_bind()).get_columns('claims')
    }
    if 'issue_history' not in columns:
        op.add_column(
            'claims',
            sa.Column(
                'issue_history',
                sa.JSON(),
                nullable=False,
                server_default=sa.text("'[]'"),
            ),
        )


def downgrade():
    # Keep resolution history intact if an application rollback is required.
    pass
