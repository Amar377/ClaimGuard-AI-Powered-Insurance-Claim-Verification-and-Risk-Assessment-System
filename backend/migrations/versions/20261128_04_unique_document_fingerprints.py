"""Prevent the same document from being attached twice to a claim."""
from alembic import op
import sqlalchemy as sa

revision = '20261128_04'
down_revision = '20261128_03'
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    indexes = {item['name'] for item in sa.inspect(bind).get_indexes('claim_documents')}
    name = 'uq_claim_documents_claim_sha256'
    if name in indexes:
        return

    duplicate = bind.execute(sa.text(
        'SELECT claim_id, sha256 FROM claim_documents '
        'WHERE sha256 IS NOT NULL GROUP BY claim_id, sha256 HAVING COUNT(*) > 1 LIMIT 1'
    )).first()
    if duplicate:
        raise RuntimeError(
            'Cannot add the duplicate-document guard: existing claim_documents contain repeated '
            'claim_id/sha256 values. No records were changed; review those rows before retrying.'
        )

    op.create_index(name, 'claim_documents', ['claim_id', 'sha256'], unique=True)


def downgrade():
    indexes = {item['name'] for item in sa.inspect(op.get_bind()).get_indexes('claim_documents')}
    if 'uq_claim_documents_claim_sha256' in indexes:
        op.drop_index('uq_claim_documents_claim_sha256', table_name='claim_documents')
