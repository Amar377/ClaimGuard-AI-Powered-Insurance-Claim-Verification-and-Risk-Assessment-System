"""Associate model runs with a claim analysis session.

Revision ID: 20261202_09
Revises: 20261202_08
"""

import sqlalchemy as sa
from alembic import op


revision = '20261202_09'
down_revision = '20261202_08'
branch_labels = None
depends_on = None

TABLE = 'model_runs'
COLUMN = 'analysis_session_id'
INDEX = 'ix_model_runs_analysis_session_id'


def upgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if TABLE not in inspector.get_table_names():
        raise RuntimeError(f'Required table {TABLE} does not exist.')

    columns = {column['name'] for column in inspector.get_columns(TABLE)}
    if COLUMN not in columns:
        op.add_column(TABLE, sa.Column(COLUMN, sa.String(length=36), nullable=True))

    indexes = {index['name'] for index in sa.inspect(bind).get_indexes(TABLE)}
    if INDEX not in indexes:
        op.create_index(INDEX, TABLE, [COLUMN], unique=False)


def downgrade():
    # Keep analysis identifiers on historical model runs during application rollback.
    pass
