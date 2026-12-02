"""Constrain AI provider configuration to one supported singleton row.

Revision ID: 20261202_08
Revises: 20261202_07
"""

import sqlalchemy as sa
from alembic import op


revision = '20261202_08'
down_revision = '20261202_07'
branch_labels = None
depends_on = None

TABLE = 'ai_provider_configuration'
SINGLETON_CHECK = 'ck_ai_provider_configuration_singleton'
SUPPORTED_MODEL_CHECK = 'ck_ai_provider_configuration_supported_model'


def upgrade():
    checks = {
        constraint['name']
        for constraint in sa.inspect(op.get_bind()).get_check_constraints(TABLE)
    }
    if SINGLETON_CHECK not in checks:
        op.create_check_constraint(SINGLETON_CHECK, TABLE, 'id = 1')
    if SUPPORTED_MODEL_CHECK not in checks:
        op.create_check_constraint(
            SUPPORTED_MODEL_CHECK,
            TABLE,
            "(provider = 'groq' AND model = 'openai/gpt-oss-120b') OR "
            "(provider = 'gemini' AND model = 'gemini-3.5-flash-lite') OR "
            "(provider = 'openrouter' AND model = 'openai/gpt-oss-120b')",
        )


def downgrade():
    # Constraints may predate this revision in databases initialized by old metadata.
    # Leaving them in place preserves the singleton/provider integrity guarantees.
    pass
