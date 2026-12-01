"""Bring legacy ClaimGuard databases to the current additive schema.

Existing values and columns are preserved. New workflow/document metadata columns
receive defaults, while selected required-field constraints are relaxed for drafts.
"""
from alembic import op

from app.db.session import Base
from app.db.compatibility import upgrade_legacy_schema
from app.models import entities  # noqa: F401

revision = '20261128_01'
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    Base.metadata.create_all(bind=bind)
    # The compatibility routine inspects column names and only applies additive DDL
    # or DROP NOT NULL operations; it never updates or deletes claim rows.
    upgrade_legacy_schema(bind)


def downgrade():
    # Intentionally non-destructive: dropping workflow data could destroy user records.
    pass
