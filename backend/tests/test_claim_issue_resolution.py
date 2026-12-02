import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace

from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import Column, Integer, JSON, MetaData, Table, create_engine, insert, text

from app.services.claim_issues import (
    is_factual_conflict,
    resolve_claim_issue,
    synchronize_issue_history,
)


def test_reanalysis_preserves_unresolved_issue_history():
    issue = 'Cross-document conflict for incident_date.'
    claim = SimpleNamespace(
        issues=[issue],
        issue_history=[],
        final_recommendation={'outcome': 'needs_human_review'},
        extracted_data={'incident_date': None},
        verification={'overall_status': 'needs_review'},
    )

    assert synchronize_issue_history(claim, [], preserve_legacy_issues=True) == [issue]
    original_id = claim.issue_history[0]['issue_id']

    assert synchronize_issue_history(claim, [], preserve_legacy_issues=True) == [issue]
    assert claim.issue_history[0]['issue_id'] == original_id
    assert claim.issue_history[0]['status'] == 'unresolved'


def test_resolved_cross_document_issue_does_not_reappear_as_unresolved():
    issue = 'Cross-document conflict for incident_date: 2026-04-15 (report.pdf, document 1).'
    claim = SimpleNamespace(
        issues=[],
        issue_history=[{
            'issue_id': 'issue-1',
            'issue': issue,
            'status': 'resolved',
        }],
        final_recommendation={'outcome': 'likely_eligible'},
        extracted_data={},
        verification={},
    )

    assert synchronize_issue_history(claim, [issue], preserve_legacy_issues=True) == []
    assert claim.issue_history[0]['status'] == 'resolved'
    new_conflict = 'Cross-document conflict for incident_date: 2026-04-16 (report.pdf, document 1).'
    assert synchronize_issue_history(claim, [new_conflict], preserve_legacy_issues=True) == [new_conflict]


def test_resolution_preserves_original_issue_and_does_not_reopen_it_on_rerun():
    issue = 'Conflict: incident date differs across documents.'
    claim = SimpleNamespace(
        issues=[],
        issue_history=[],
        final_recommendation=None,
        extracted_data={},
        verification={},
    )
    synchronize_issue_history(claim, [issue], preserve_legacy_issues=False)

    try:
        resolve_claim_issue(claim, issue, 'Reviewed the incident report.', None, 'reviewer-1')
    except ValueError as exc:
        assert 'resolution basis' in str(exc)
    else:
        raise AssertionError('A factual conflict must require a resolution basis.')

    record = resolve_claim_issue(
        claim,
        issue,
        'Reviewed the incident report.',
        'The incident report is the signed contemporaneous record.',
        'reviewer-1',
    )
    assert claim.issues == []
    assert record['issue'] == issue
    assert record['status'] == 'resolved'
    assert record['resolved_by'] == 'reviewer-1'
    assert record['resolved_at']
    assert record['resolution_note'] == 'Reviewed the incident report.'
    assert record['resolution_basis'] == 'The incident report is the signed contemporaneous record.'

    assert synchronize_issue_history(claim, [issue], preserve_legacy_issues=True) == []
    assert claim.issue_history[0]['status'] == 'resolved'
    assert is_factual_conflict('Conflicting claim amounts across documents.')


def test_issue_history_migration_is_additive_and_keeps_legacy_issues():
    migration_path = (
        Path(__file__).parents[1]
        / 'migrations'
        / 'versions'
        / '20261202_11_claim_issue_resolution_history.py'
    )
    spec = importlib.util.spec_from_file_location('claim_issue_history_migration', migration_path)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)

    engine = create_engine('sqlite://')
    metadata = MetaData()
    claims = Table(
        'claims',
        metadata,
        Column('id', Integer, primary_key=True),
        Column('issues', JSON, nullable=False),
    )
    metadata.create_all(engine)

    with engine.begin() as connection:
        connection.execute(insert(claims).values(
            id=1,
            issues=['Legacy issue that must remain visible.'],
        ))
        with Operations.context(MigrationContext.configure(connection)):
            migration.upgrade()
        row = connection.execute(text(
            'SELECT issues, issue_history FROM claims WHERE id = 1'
        )).one()

    assert json.loads(row.issues) == ['Legacy issue that must remain visible.']
    assert json.loads(row.issue_history) == []
    engine.dispose()
