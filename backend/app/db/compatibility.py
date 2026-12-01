"""Additive, repeatable schema compatibility updates for pre-existing ClaimGuard DBs."""
from sqlalchemy import inspect, text
from app.db.session import engine


def upgrade_legacy_schema(bind=None) -> None:
    """Preserve old rows and columns while adding fields required by the current workflow."""
    bind = bind or engine
    inspector = inspect(bind)
    tables = set(inspector.get_table_names())
    if 'claims' not in tables:
        return
    claim_columns = {column['name'] for column in inspector.get_columns('claims')}
    if 'claimed_amount' not in claim_columns and 'claim_amount' not in claim_columns:
        raise RuntimeError('claims table has neither claimed_amount nor claim_amount; refusing unsafe startup.')

    # These workflow fields did not exist in the original schema. Add nullable/defaulted
    # columns so existing rows remain valid and no data is rewritten or dropped.
    if bind.dialect.name == 'postgresql':
        def apply(connection):
            for name, ddl in (
                ('decision', "VARCHAR(40) NOT NULL DEFAULT 'pending'"),
                ('extracted_data', "JSON NOT NULL DEFAULT '{}'"),
                ('verification', "JSON NOT NULL DEFAULT '{}'"),
                ('issues', "JSON NOT NULL DEFAULT '[]'"),
            ):
                if name not in claim_columns:
                    connection.execute(text(f'ALTER TABLE claims ADD COLUMN {name} {ddl}'))
            # Draft claims must represent unknown date/amount as NULL; this only relaxes
            # constraints and leaves every existing value intact.
            for name in ('claimed_amount', 'claim_amount', 'incident_date', 'claimant_name', 'policy_number'):
                if name in claim_columns:
                    connection.execute(text(f'ALTER TABLE claims ALTER COLUMN {name} DROP NOT NULL'))

            doc_columns = {column['name'] for column in inspect(connection).get_columns('claim_documents')} if 'claim_documents' in tables else set()
            for name, ddl in (
                ('extracted_text', "TEXT NOT NULL DEFAULT ''"),
                ('sha256', 'VARCHAR(64)'),
                ('extraction_status', "VARCHAR(40) NOT NULL DEFAULT 'pending'"),
                ('extraction_error', "TEXT NOT NULL DEFAULT ''"),
            ):
                if doc_columns and name not in doc_columns:
                    connection.execute(text(f'ALTER TABLE claim_documents ADD COLUMN {name} {ddl}'))

            if 'model_runs' in tables:
                run_columns = {column['name'] for column in inspect(connection).get_columns('model_runs')}
                if 'cost_status' not in run_columns:
                    connection.execute(text("ALTER TABLE model_runs ADD COLUMN cost_status VARCHAR(40) NOT NULL DEFAULT 'estimate_unverified'"))
                if 'usage_status' not in run_columns:
                    connection.execute(text("ALTER TABLE model_runs ADD COLUMN usage_status VARCHAR(40) NOT NULL DEFAULT 'unknown'"))
        if bind is engine:
            with engine.begin() as connection:
                apply(connection)
        else:
            apply(bind)

