"""Add missing server-side timestamp defaults from the legacy schema."""
from alembic import op
import sqlalchemy as sa

revision = '20261128_02'
down_revision = '20261128_01'
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())
    targets = {
        'claims': ('created_at', 'updated_at'),
        'claim_documents': ('uploaded_at',),
    }
    for table, names in targets.items():
        if table not in tables:
            continue
        defaults = {column['name']: column.get('default') for column in inspector.get_columns(table)}
        for name in names:
            if name in defaults and defaults[name] is None:
                op.alter_column(table, name, server_default=sa.text('CURRENT_TIMESTAMP'))


def downgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())
    targets = {
        'claims': ('created_at', 'updated_at'),
        'claim_documents': ('uploaded_at',),
    }
    for table, names in targets.items():
        if table not in tables:
            continue
        for name in names:
            if name in {column['name'] for column in inspector.get_columns(table)}:
                op.alter_column(table, name, server_default=None)
