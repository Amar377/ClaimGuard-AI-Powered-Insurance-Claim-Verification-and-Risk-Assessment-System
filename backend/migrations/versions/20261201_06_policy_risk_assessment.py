"""Add policy validation and explainable risk assessment storage."""
from datetime import date

from alembic import op
import sqlalchemy as sa


revision = '20261201_06'
down_revision = '20261201_05'
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    claim_columns = {column['name'] for column in inspector.get_columns('claims')}
    for name in ('policy_validation', 'fraud_assessment', 'final_recommendation'):
        if name not in claim_columns:
            op.add_column('claims', sa.Column(name, sa.JSON(), nullable=True))

    tables = set(sa.inspect(bind).get_table_names())
    if 'insurance_policies' not in tables:
        op.create_table(
            'insurance_policies',
            sa.Column('policy_number', sa.String(length=80), primary_key=True),
            sa.Column('policy_number_key', sa.String(length=80), nullable=False),
            sa.Column('holder_name', sa.String(length=160), nullable=False),
            sa.Column('vehicle_registration', sa.String(length=40), nullable=False),
            sa.Column('vehicle_make', sa.String(length=80), nullable=False),
            sa.Column('coverage_type', sa.String(length=80), nullable=False),
            sa.Column('effective_date', sa.Date(), nullable=False),
            sa.Column('expiry_date', sa.Date(), nullable=False),
            sa.Column('covered_perils', sa.JSON(), nullable=False),
            sa.Column('exclusions', sa.JSON(), nullable=False),
            sa.Column('deductible_inr', sa.Float(), nullable=False),
            sa.Column('coverage_limit_inr', sa.Float(), nullable=False),
            sa.Column('is_demo', sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column('source_label', sa.String(length=120), nullable=False, server_default='synthetic demo only'),
            sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.CheckConstraint('deductible_inr >= 0', name='ck_insurance_policies_nonnegative_deductible'),
            sa.CheckConstraint('coverage_limit_inr > 0', name='ck_insurance_policies_positive_coverage_limit'),
            sa.CheckConstraint('effective_date <= expiry_date', name='ck_insurance_policies_valid_date_range'),
        )
    indexes = {item['name'] for item in sa.inspect(bind).get_indexes('insurance_policies')}
    if 'ix_insurance_policies_policy_number_key' not in indexes:
        op.create_index(
            'ix_insurance_policies_policy_number_key',
            'insurance_policies',
            ['policy_number_key'],
            unique=True,
        )

    policies = sa.table(
        'insurance_policies',
        sa.column('policy_number', sa.String()),
        sa.column('policy_number_key', sa.String()),
        sa.column('holder_name', sa.String()),
        sa.column('vehicle_registration', sa.String()),
        sa.column('vehicle_make', sa.String()),
        sa.column('coverage_type', sa.String()),
        sa.column('effective_date', sa.Date()),
        sa.column('expiry_date', sa.Date()),
        sa.column('covered_perils', sa.JSON()),
        sa.column('exclusions', sa.JSON()),
        sa.column('deductible_inr', sa.Float()),
        sa.column('coverage_limit_inr', sa.Float()),
        sa.column('is_demo', sa.Boolean()),
        sa.column('source_label', sa.String()),
    )
    demo_rows = (
        {
            'policy_number': 'DEMO-CAR-2026-001',
            'policy_number_key': 'DEMO-CAR-2026-001',
            'holder_name': 'Demo Customer One',
            'vehicle_registration': 'DEMO-VEH-001',
            'vehicle_make': 'Example Motors',
            'coverage_type': 'motor_comprehensive',
            'effective_date': date(2026, 1, 1),
            'expiry_date': date(2026, 12, 31),
            'covered_perils': ['collision', 'fire', 'theft', 'flood'],
            'exclusions': ['intentional damage', 'racing', 'unlicensed driving'],
            'deductible_inr': 5000.0,
            'coverage_limit_inr': 500000.0,
            'is_demo': True,
            'source_label': 'synthetic demo only; not authoritative coverage',
        },
        {
            'policy_number': 'DEMO-CAR-2026-002',
            'policy_number_key': 'DEMO-CAR-2026-002',
            'holder_name': 'Demo Customer Two',
            'vehicle_registration': 'DEMO-VEH-002',
            'vehicle_make': 'Sample Automotive',
            'coverage_type': 'motor_third_party',
            'effective_date': date(2026, 3, 1),
            'expiry_date': date(2027, 2, 28),
            'covered_perils': ['third_party_liability', 'fire'],
            'exclusions': ['racing', 'commercial use without endorsement'],
            'deductible_inr': 2500.0,
            'coverage_limit_inr': 200000.0,
            'is_demo': True,
            'source_label': 'synthetic demo only; not authoritative coverage',
        },
        {
            'policy_number': 'DEMO-CAR-2026-003',
            'policy_number_key': 'DEMO-CAR-2026-003',
            'holder_name': 'Demo Customer Three',
            'vehicle_registration': 'DEMO-VEH-003',
            'vehicle_make': 'Test Mobility',
            'coverage_type': 'motor_comprehensive',
            'effective_date': date(2024, 1, 1),
            'expiry_date': date(2025, 12, 31),
            'covered_perils': ['collision', 'fire', 'theft'],
            'exclusions': ['intentional damage', 'racing'],
            'deductible_inr': 10000.0,
            'coverage_limit_inr': 750000.0,
            'is_demo': True,
            'source_label': 'synthetic demo only; not authoritative coverage',
        },
    )
    for row in demo_rows:
        exists = bind.execute(
            sa.select(policies.c.policy_number).where(policies.c.policy_number == row['policy_number'])
        ).scalar_one_or_none()
        if exists is None:
            bind.execute(sa.insert(policies).values(**row))


def downgrade():
    # Keep additive assessment data and demo policy rows for safe rollback.
    pass
