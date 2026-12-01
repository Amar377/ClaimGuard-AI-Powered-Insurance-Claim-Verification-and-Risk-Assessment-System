"""Persist monthly AI budgets without rewriting historical model runs."""
from datetime import datetime, timezone
import uuid

from alembic import op
import sqlalchemy as sa

from app.core.config import settings


revision = '20261201_05'
down_revision = '20261128_04'
branch_labels = None
depends_on = None


def upgrade():
    if settings.ai_monthly_budget_usd <= 0:
        raise RuntimeError('AI_MONTHLY_BUDGET_USD must be positive to create an enforced budget period.')

    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())

    if 'ai_budget_periods' not in tables:
        op.create_table(
            'ai_budget_periods',
            sa.Column('id', sa.String(length=7), primary_key=True),
            sa.Column('starts_at', sa.DateTime(timezone=True), nullable=False),
            sa.Column('ends_at', sa.DateTime(timezone=True), nullable=False),
            sa.Column('budget_usd', sa.Float(), nullable=False),
            sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        )

    if 'model_runs' in tables:
        run_columns = {column['name']: column for column in sa.inspect(bind).get_columns('model_runs')}
        if 'budget_period_id' not in run_columns:
            op.add_column('model_runs', sa.Column('budget_period_id', sa.String(length=7), nullable=True))
        if 'estimated_cost_usd' in run_columns and not run_columns['estimated_cost_usd']['nullable']:
            op.alter_column(
                'model_runs',
                'estimated_cost_usd',
                existing_type=run_columns['estimated_cost_usd']['type'],
                nullable=True,
            )
        foreign_keys = {item.get('name') for item in sa.inspect(bind).get_foreign_keys('model_runs')}
        if 'fk_model_runs_budget_period_id_ai_budget_periods' not in foreign_keys:
            op.create_foreign_key(
                'fk_model_runs_budget_period_id_ai_budget_periods',
                'model_runs',
                'ai_budget_periods',
                ['budget_period_id'],
                ['id'],
            )
        indexes = {item['name'] for item in sa.inspect(bind).get_indexes('model_runs')}
        if 'ix_model_runs_budget_period_id' not in indexes:
            op.create_index('ix_model_runs_budget_period_id', 'model_runs', ['budget_period_id'])

    tables = set(sa.inspect(bind).get_table_names())
    if 'model_run_cost_reconciliations' not in tables:
        op.create_table(
            'model_run_cost_reconciliations',
            sa.Column('id', sa.String(length=36), primary_key=True),
            sa.Column('model_run_id', sa.String(length=36), nullable=False, unique=True),
            sa.Column('resolution', sa.String(length=30), nullable=False),
            sa.Column('resolved_cost_usd', sa.Float(), nullable=False),
            sa.Column('evidence_reference', sa.Text(), nullable=False),
            sa.Column('actor', sa.String(length=120), nullable=False),
            sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.CheckConstraint(
                "(resolution = 'verified_cost' AND resolved_cost_usd > 0) OR "
                "(resolution = 'verified_no_charge' AND resolved_cost_usd = 0)",
                name='ck_model_run_reconciliation_resolution_cost',
            ),
            sa.ForeignKeyConstraint(
                ['model_run_id'],
                ['model_runs.id'],
                name='fk_model_run_reconciliations_run_id',
                ondelete='RESTRICT',
            ),
        )

    period_table = sa.table(
        'ai_budget_periods',
        sa.column('id', sa.String()),
        sa.column('starts_at', sa.DateTime(timezone=True)),
        sa.column('ends_at', sa.DateTime(timezone=True)),
        sa.column('budget_usd', sa.Float()),
    )
    period_id = '2026-12'
    existing_period = bind.execute(
        sa.select(period_table.c.id).where(period_table.c.id == period_id)
    ).scalar_one_or_none()
    if existing_period is None:
        starts_at = datetime(2026, 12, 1, tzinfo=timezone.utc)
        ends_at = datetime(2027, 1, 1, tzinfo=timezone.utc)
        bind.execute(sa.insert(period_table).values(
            id=period_id,
            starts_at=starts_at,
            ends_at=ends_at,
            budget_usd=settings.ai_monthly_budget_usd,
        ))

        audit_table = sa.table(
            'audit_events',
            sa.column('id', sa.String()),
            sa.column('claim_id', sa.String()),
            sa.column('actor', sa.String()),
            sa.column('event_type', sa.String()),
            sa.column('stage', sa.String()),
            sa.column('status', sa.String()),
            sa.column('details', sa.JSON()),
            sa.column('created_at', sa.DateTime(timezone=True)),
        )
        bind.execute(sa.insert(audit_table).values(
            id=str(uuid.uuid4()),
            claim_id=None,
            actor='system',
            event_type='ai_budget_period_started',
            stage='budget_accounting',
            status='success',
            details={'period': period_id, 'budget_usd': settings.ai_monthly_budget_usd, 'timezone': 'UTC'},
            created_at=sa.func.now(),
        ))


def downgrade():
    # Historical accounting data must not be dropped by a downgrade.
    pass
