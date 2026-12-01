"""Track whether token usage came from the provider or an estimate."""
from alembic import op
import sqlalchemy as sa

revision = '20261128_03'
down_revision = '20261128_02'
branch_labels = None
depends_on = None


def upgrade():
    columns = {column['name'] for column in sa.inspect(op.get_bind()).get_columns('model_runs')}
    if 'usage_status' not in columns:
        op.add_column('model_runs', sa.Column('usage_status', sa.String(length=40), nullable=False, server_default='unknown'))


def downgrade():
    columns = {column['name'] for column in sa.inspect(op.get_bind()).get_columns('model_runs')}
    if 'usage_status' in columns:
        op.drop_column('model_runs', 'usage_status')
