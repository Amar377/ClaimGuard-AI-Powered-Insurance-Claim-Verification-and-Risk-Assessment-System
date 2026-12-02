"""add persistent uploaded-document classification metadata

Revision ID: 20261202_10
Revises: 20261202_09
"""

import sqlalchemy as sa
from alembic import op


revision = '20261202_10'
down_revision = '20261202_09'
branch_labels = None
depends_on = None

DOCUMENT_TYPES = (
    "'claim_form', 'insurance_policy', 'incident_report', 'fire_brigade_report', "
    "'police_report', 'damage_assessment', 'repair_estimate', 'purchase_invoice', "
    "'medical_report', 'identity_document', 'photograph_or_image', 'other', 'unknown'"
)
CLASSIFICATION_STATUSES = "'classified', 'uncertain', 'failed', 'unavailable', 'unclassified'"


def upgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    columns = {column['name'] for column in inspector.get_columns('claim_documents')}
    checks = {
        constraint['name']
        for constraint in inspector.get_check_constraints('claim_documents')
    }

    with op.batch_alter_table('claim_documents') as batch_op:
        if 'document_type' not in columns:
            batch_op.add_column(sa.Column(
                'document_type',
                sa.String(length=40),
                nullable=False,
                server_default=sa.text("'unknown'"),
            ))
        if 'classification_confidence' not in columns:
            batch_op.add_column(sa.Column('classification_confidence', sa.Float(), nullable=True))
        if 'classification_reason' not in columns:
            batch_op.add_column(sa.Column(
                'classification_reason',
                sa.Text(),
                nullable=False,
                server_default=sa.text("''"),
            ))
        if 'classification_status' not in columns:
            batch_op.add_column(sa.Column(
                'classification_status',
                sa.String(length=30),
                nullable=False,
                server_default=sa.text("'unclassified'"),
            ))
        if 'ck_claim_documents_document_type' not in checks:
            batch_op.create_check_constraint(
                'ck_claim_documents_document_type',
                f'document_type IN ({DOCUMENT_TYPES})',
            )
        if 'ck_claim_documents_classification_status' not in checks:
            batch_op.create_check_constraint(
                'ck_claim_documents_classification_status',
                f'classification_status IN ({CLASSIFICATION_STATUSES})',
            )
        if 'ck_claim_documents_classification_confidence' not in checks:
            batch_op.create_check_constraint(
                'ck_claim_documents_classification_confidence',
                'classification_confidence IS NULL OR '
                '(classification_confidence >= 0 AND classification_confidence <= 1)',
            )


def downgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    columns = {column['name'] for column in inspector.get_columns('claim_documents')}
    checks = {
        constraint['name']
        for constraint in inspector.get_check_constraints('claim_documents')
    }

    with op.batch_alter_table('claim_documents') as batch_op:
        for name in (
            'ck_claim_documents_classification_confidence',
            'ck_claim_documents_classification_status',
            'ck_claim_documents_document_type',
        ):
            if name in checks:
                batch_op.drop_constraint(name, type_='check')
        for name in (
            'classification_status',
            'classification_reason',
            'classification_confidence',
            'document_type',
        ):
            if name in columns:
                batch_op.drop_column(name)
