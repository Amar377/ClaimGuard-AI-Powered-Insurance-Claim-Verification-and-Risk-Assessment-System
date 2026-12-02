"""Persist AI provider selection without duplicating legacy metadata-created tables.

Revision ID: 20261202_07
Revises: 20261201_06
"""

import sqlalchemy as sa
from alembic import op


revision = '20261202_07'
down_revision = '20261201_06'
branch_labels = None
depends_on = None

TABLE = 'ai_provider_configuration'
PROVIDER_CHECK = 'ck_ai_provider_configuration_provider'
ROUTING_CHECK = 'ck_ai_provider_configuration_routing'


def _check_names(bind):
    return {
        constraint['name']
        for constraint in sa.inspect(bind).get_check_constraints(TABLE)
    }


def upgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if TABLE not in inspector.get_table_names():
        op.create_table(
            TABLE,
            sa.Column('id', sa.Integer(), primary_key=True, nullable=False),
            sa.Column('provider', sa.String(length=40), nullable=False),
            sa.Column('model', sa.String(length=120), nullable=False),
            sa.Column('routing_mode', sa.String(length=20), nullable=False),
            sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now()),
            sa.Column('updated_by', sa.String(length=120), nullable=False),
            sa.CheckConstraint(
                "provider IN ('groq', 'gemini', 'openrouter')",
                name=PROVIDER_CHECK,
            ),
            sa.CheckConstraint(
                "routing_mode IN ('manual', 'automatic')",
                name=ROUTING_CHECK,
            ),
        )
    else:
        columns = {
            column['name']
            for column in sa.inspect(bind).get_columns(TABLE)
        }
        required = {'id', 'provider', 'model', 'routing_mode', 'updated_at', 'updated_by'}
        missing = sorted(required - columns)
        if missing:
            raise RuntimeError(
                f'{TABLE} exists but is missing required columns: {", ".join(missing)}'
            )

        checks = _check_names(bind)
        if PROVIDER_CHECK not in checks:
            op.create_check_constraint(
                PROVIDER_CHECK,
                TABLE,
                "provider IN ('groq', 'gemini', 'openrouter')",
            )
        if ROUTING_CHECK not in checks:
            op.create_check_constraint(
                ROUTING_CHECK,
                TABLE,
                "routing_mode IN ('manual', 'automatic')",
            )

    configuration = sa.table(
        TABLE,
        sa.column('id', sa.Integer()),
        sa.column('provider', sa.String()),
        sa.column('model', sa.String()),
        sa.column('routing_mode', sa.String()),
        sa.column('updated_at', sa.DateTime(timezone=True)),
        sa.column('updated_by', sa.String()),
    )
    existing = bind.execute(
        sa.select(configuration.c.id).where(configuration.c.id == 1)
    ).scalar_one_or_none()
    if existing is None:
        bind.execute(sa.insert(configuration).values(
            id=1,
            provider='groq',
            model='openai/gpt-oss-120b',
            routing_mode='automatic',
            updated_by='system',
        ))


def downgrade():
    # Keep persisted provider settings intact so a rollback cannot erase user configuration.
    pass
