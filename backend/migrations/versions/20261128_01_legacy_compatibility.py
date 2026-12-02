"""Create the legacy core schema and add compatibility fields.

Later workflow schema is left to its own ordered revisions.
"""

import sqlalchemy as sa
from alembic import op

from app.db.compatibility import upgrade_legacy_schema


revision = '20261128_01'
down_revision = None
branch_labels = None
depends_on = None


def _create_legacy_tables(bind):
    tables = set(sa.inspect(bind).get_table_names())
    if 'claims' not in tables:
        op.create_table(
            'claims',
            sa.Column('id', sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column('claimant_name', sa.String(length=160), nullable=True),
            sa.Column('policy_number', sa.String(length=80), nullable=True),
            sa.Column('claim_type', sa.String(length=50), nullable=False, server_default='General'),
            sa.Column('incident_date', sa.String(length=30), nullable=True),
            sa.Column('claimed_amount', sa.Float(), nullable=True),
            sa.Column('description', sa.Text(), nullable=False, server_default=''),
            sa.Column('status', sa.String(length=40), nullable=False, server_default='draft'),
            sa.Column('created_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        )

    tables = set(sa.inspect(bind).get_table_names())
    if 'claim_documents' not in tables:
        op.create_table(
            'claim_documents',
            sa.Column('id', sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column(
                'claim_id',
                sa.Integer(),
                sa.ForeignKey('claims.id', ondelete='CASCADE'),
                nullable=False,
            ),
            sa.Column('original_filename', sa.String(length=255), nullable=False),
            sa.Column('content_type', sa.String(length=120), nullable=False),
            sa.Column('stored_filename', sa.String(length=255), nullable=False),
            sa.Column('size_bytes', sa.Integer(), nullable=False, server_default='0'),
            sa.Column('uploaded_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        )

    tables = set(sa.inspect(bind).get_table_names())
    if 'audit_events' not in tables:
        op.create_table(
            'audit_events',
            sa.Column('id', sa.String(length=36), primary_key=True),
            sa.Column('claim_id', sa.String(length=36), nullable=True),
            sa.Column('actor', sa.String(length=120), nullable=False, server_default='system'),
            sa.Column('event_type', sa.String(length=100), nullable=False),
            sa.Column('stage', sa.String(length=100), nullable=False, server_default=''),
            sa.Column('status', sa.String(length=40), nullable=False, server_default='success'),
            sa.Column(
                'details',
                sa.JSON(),
                nullable=False,
                server_default=sa.text("'{}'"),
            ),
            sa.Column('created_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        )

    tables = set(sa.inspect(bind).get_table_names())
    if 'model_runs' not in tables:
        op.create_table(
            'model_runs',
            sa.Column('id', sa.String(length=36), primary_key=True),
            sa.Column('claim_id', sa.String(length=36), nullable=True),
            sa.Column('provider', sa.String(length=40), nullable=False),
            sa.Column('model', sa.String(length=120), nullable=False),
            sa.Column('stage', sa.String(length=80), nullable=False),
            sa.Column('input_tokens', sa.Integer(), nullable=False, server_default='0'),
            sa.Column('output_tokens', sa.Integer(), nullable=False, server_default='0'),
            sa.Column('estimated_cost_usd', sa.Float(), nullable=False, server_default='0'),
            sa.Column('latency_ms', sa.Integer(), nullable=False, server_default='0'),
            sa.Column('success', sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column('error', sa.Text(), nullable=False, server_default=''),
            sa.Column('created_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        )

    for table, index_name, column_name in (
        ('claims', 'ix_claims_claimant_name', 'claimant_name'),
        ('claims', 'ix_claims_policy_number', 'policy_number'),
        ('claims', 'ix_claims_status', 'status'),
        ('claim_documents', 'ix_claim_documents_claim_id', 'claim_id'),
        ('audit_events', 'ix_audit_events_claim_id', 'claim_id'),
        ('audit_events', 'ix_audit_events_event_type', 'event_type'),
        ('model_runs', 'ix_model_runs_claim_id', 'claim_id'),
    ):
        inspector = sa.inspect(bind)
        if table not in inspector.get_table_names():
            continue
        columns = {column['name'] for column in inspector.get_columns(table)}
        indexes = {index['name'] for index in inspector.get_indexes(table)}
        if column_name in columns and index_name not in indexes:
            op.create_index(index_name, table, [column_name])


def _create_compatibility_indexes(bind):
    table = 'claim_documents'
    inspector = sa.inspect(bind)
    if table not in inspector.get_table_names():
        return
    columns = {column['name'] for column in inspector.get_columns(table)}
    indexes = {index['name'] for index in inspector.get_indexes(table)}
    if 'sha256' in columns and 'ix_claim_documents_sha256' not in indexes:
        op.create_index('ix_claim_documents_sha256', table, ['sha256'])


def upgrade():
    bind = op.get_bind()
    _create_legacy_tables(bind)
    upgrade_legacy_schema(bind)
    _create_compatibility_indexes(bind)


def downgrade():
    # Existing claim and audit data must remain available during application rollback.
    pass
