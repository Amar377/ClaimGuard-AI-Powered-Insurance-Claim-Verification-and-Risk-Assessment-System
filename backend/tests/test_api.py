from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from sqlalchemy.exc import IntegrityError
from datetime import date
import pytest
from io import BytesIO
from fastapi.testclient import TestClient
from app.core.config import settings
from app.core.auth import hash_password
import json

from app.db.session import Base, get_db
from app.main import app
from app.models.entities import AuditEvent, Claim, ClaimDocument, InsurancePolicy


def test_document_fingerprint_is_unique_per_claim():
    engine = create_engine('sqlite://', connect_args={'check_same_thread': False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    try:
        with Session() as db:
            claim = Claim(status='draft', issues=[])
            db.add(claim)
            db.flush()
            shared = {
                'claim_id': claim.id,
                'filename': 'proof.txt',
                'content_type': 'text/plain',
                'storage_path': f'{claim.id}/proof.txt',
                'size_bytes': 4,
                'extracted_text': 'proof',
                'sha256': 'a' * 64,
                'extraction_status': 'extracted',
                'extraction_error': '',
            }
            db.add(ClaimDocument(**shared))
            db.commit()

            db.add(ClaimDocument(**{**shared, 'storage_path': f'{claim.id}/duplicate.txt'}))
            with pytest.raises(IntegrityError):
                db.commit()
            db.rollback()
            assert db.query(ClaimDocument).filter_by(claim_id=claim.id).count() == 1
    finally:
        Base.metadata.drop_all(engine)
        engine.dispose()


def test_claim_crud_and_metrics_without_external_database():
    engine = create_engine('sqlite://', connect_args={'check_same_thread': False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    def override_get_db():
        with Session() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db
    try:
        client = TestClient(app)
        created = client.post('/api/claims', json={'claimant_name': 'Test User', 'policy_number': 'POL-TEST-01', 'claim_amount': 1250})
        assert created.status_code == 201, created.text
        claim = created.json()
        assert claim['claim_amount'] == 1250
        claim_id = claim['id']
        assert client.get(f'/api/claims/{claim_id}').status_code == 200
        updated = client.patch(f'/api/claims/{claim_id}', json={'claim_amount': 1500})
        assert updated.status_code == 200
        assert updated.json()['claim_amount'] == 1500
        assert client.get('/api/claims').json()[0]['id'] == claim_id
        metrics = client.get('/api/metrics').json()
        assert metrics['claims_total'] == 1
    finally:
        app.dependency_overrides.clear()
        Base.metadata.drop_all(engine)
        engine.dispose()


def test_policy_registry_and_assessment_results_are_returned_by_api():
    engine = create_engine('sqlite://', connect_args={'check_same_thread': False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    def override_get_db():
        with Session() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db
    try:
        with Session() as db:
            claim = Claim(
                status='under_review',
                decision='pending',
                issues=['Policy information unavailable; human review required.'],
                extracted_data={},
                verification={},
                policy_validation={'status': 'unavailable', 'policy_found': False},
                fraud_assessment={'score': 0, 'level': 'low', 'indicators': []},
                final_recommendation={
                    'outcome': 'human_review',
                    'automatic_decision_taken': False,
                },
            )
            policy = InsurancePolicy(
                policy_number='DEMO-CAR-2026-001',
                policy_number_key='DEMO-CAR-2026-001',
                holder_name='Demo Customer One',
                vehicle_registration='DEMO-VEH-001',
                vehicle_make='Example Motors',
                coverage_type='motor_comprehensive',
                effective_date=date(2026, 1, 1),
                expiry_date=date(2026, 12, 31),
                covered_perils=['collision'],
                exclusions=['racing'],
                deductible_inr=5000,
                coverage_limit_inr=500000,
                is_demo=True,
                source_label='synthetic demo only',
            )
            db.add_all([claim, policy])
            db.commit()
            claim_id = claim.id

        client = TestClient(app)
        claim_response = client.get(f'/api/claims/{claim_id}')
        assert claim_response.status_code == 200
        claim_data = claim_response.json()
        assert claim_data['policy_validation']['status'] == 'unavailable'
        assert claim_data['fraud_assessment']['level'] == 'low'
        assert claim_data['final_recommendation']['outcome'] == 'human_review'
        assert claim_data['decision'] == 'pending'

        policy_response = client.get('/api/policies')
        assert policy_response.status_code == 200
        assert policy_response.json()[0]['is_demo'] is True
        assert 'synthetic demo only' in policy_response.json()[0]['source_label']

        metrics = client.get('/api/metrics').json()
        assert metrics['fraud_risk_distribution']['low'] == 1
        assert len(metrics['monthly_claim_trends']) == 12
        assert isinstance(metrics['provider_usage'], list)
    finally:
        app.dependency_overrides.clear()
        Base.metadata.drop_all(engine)
        engine.dispose()


def test_incomplete_claim_is_not_filled_with_fake_values_and_dates_are_validated(monkeypatch):
    engine = create_engine('sqlite://', connect_args={'check_same_thread': False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    def override_get_db():
        with Session() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db
    try:
        client = TestClient(app)
        bad_date = client.post('/api/claims', json={'incident_date': '2026-19-45'})
        assert bad_date.status_code == 422
        zero_amount = client.post('/api/claims', json={'claim_amount': 0})
        assert zero_amount.status_code == 422
        oversized_description = client.post('/api/claims', json={'incident_description': 'x' * 10001})
        assert oversized_description.status_code == 422
        created = client.post('/api/claims', json={})
        assert created.status_code == 201, created.text
        claim = created.json()
        assert claim['claimant_name'] is None
        assert claim['policy_number'] is None
        assert claim['claim_amount'] is None
        assert claim['status'] == 'draft'
        assert len(claim['issues']) == 5
        async def no_provider_call(*args, **kwargs):
            raise AssertionError('Analysis must stop before AI calls when no supporting document exists.')
        monkeypatch.setattr('app.api.routes.analyze_claim', no_provider_call)
        blocked = client.post(f"/api/claims/{claim['id']}/analyze")
        assert blocked.status_code == 422
        assert client.get(f"/api/claims/{claim['id']}").json()['status'] == 'draft'
        history = client.get(f"/api/claims/{claim['id']}/audit")
        assert history.status_code == 200
        assert history.json()[0]['claim_id'] == str(claim['id'])
        assert any(event['event_type'] == 'analysis_blocked' for event in history.json())
    finally:
        app.dependency_overrides.clear()
        Base.metadata.drop_all(engine)
        engine.dispose()


def test_upload_validates_content_tracks_extraction_and_serves_file(tmp_path, monkeypatch):
    engine = create_engine('sqlite://', connect_args={'check_same_thread': False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    def override_get_db():
        with Session() as session:
            yield session

    monkeypatch.setattr(settings, 'upload_dir', str(tmp_path))
    app.dependency_overrides[get_db] = override_get_db
    try:
        client = TestClient(app)
        claim = client.post('/api/claims', json={'claimant_name': 'Test User'}).json()
        claim_id = claim['id']
        bad = client.post(f'/api/claims/{claim_id}/documents', files={'file': ('fraud.pdf', b'not a pdf', 'application/pdf')})
        assert bad.status_code == 415
        content = b'Incident date: 2026-01-14. Amount: 1200.'
        uploaded = client.post(f'/api/claims/{claim_id}/documents', files={'file': ('evidence.txt', content, 'text/plain')})
        assert uploaded.status_code == 201, uploaded.text
        document = uploaded.json()
        assert client.get(f'/api/claims/{claim_id}').json()['status'] == 'uploaded'
        assert document['extraction_status'] == 'extracted'
        assert document['characters_extracted'] == len(content.decode())
        duplicate = client.post(f'/api/claims/{claim_id}/documents', files={'file': ('copy.txt', content, 'text/plain')})
        assert duplicate.status_code == 409
        listed = client.get(f'/api/claims/{claim_id}/documents')
        assert listed.status_code == 200 and len(listed.json()) == 1
        download = client.get(f'/api/claims/{claim_id}/documents/{document["id"]}/file')
        assert download.status_code == 200 and download.content == content

        batch = client.post(f'/api/claims/{claim_id}/documents/batch', files=[
            ('files', ('valid.txt', b'valid first file', 'text/plain')),
            ('files', ('invalid.pdf', b'not a pdf', 'application/pdf')),
        ])
        assert batch.status_code == 415
        assert len(client.get(f'/api/claims/{claim_id}/documents').json()) == 1
    finally:
        app.dependency_overrides.clear()
        Base.metadata.drop_all(engine)
        engine.dispose()


def test_configured_authentication_and_reviewer_roles(monkeypatch):
    engine = create_engine('sqlite://', connect_args={'check_same_thread': False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    def override_get_db():
        with Session() as session:
            yield session

    monkeypatch.setattr(settings, 'auth_enabled', True)
    monkeypatch.setattr(settings, 'auth_token_secret', 'unit-test-signing-secret-with-more-than-32-characters')
    monkeypatch.setattr(settings, 'auth_users_json', json.dumps({
        'operator': {'password_hash': hash_password('operator-password-long'), 'role': 'operator'},
        'reviewer': {'password_hash': hash_password('reviewer-password-long'), 'role': 'reviewer'},
    }))
    app.dependency_overrides[get_db] = override_get_db
    try:
        client = TestClient(app)
        assert client.get('/api/claims').status_code == 401
        operator_login = client.post('/api/auth/login', json={'username': 'operator', 'password': 'operator-password-long'})
        assert operator_login.status_code == 200
        operator_token = operator_login.json()['access_token']
        assert client.get('/api/claims', headers={'Authorization': f'Bearer {operator_token}'}).status_code == 200
        denied = client.post('/api/claims/1/decision', json={'action': 'approve', 'confirm': True}, headers={'Authorization': f'Bearer {operator_token}'})
        assert denied.status_code == 403
        reviewer_login = client.post('/api/auth/login', json={'username': 'reviewer', 'password': 'reviewer-password-long'})
        assert reviewer_login.status_code == 200
        reviewer_token = reviewer_login.json()['access_token']
        reviewer_missing_claim = client.post('/api/claims/1/decision', json={'action': 'approve', 'confirm': True}, headers={'Authorization': f'Bearer {reviewer_token}'})
        assert reviewer_missing_claim.status_code == 404

        created = client.post('/api/claims', json={
            'claimant_name': 'Test User', 'policy_number': 'POL-TEST-01',
            'incident_date': '2026-03-12', 'claim_amount': 2500,
            'incident_description': 'Test incident',
        }, headers={'Authorization': f'Bearer {operator_token}'})
        assert created.status_code == 201
        claim_id = created.json()['id']
        with Session() as db:
            claim = db.get(Claim, claim_id)
            claim.status = 'verified'
            claim.issues = ['Conflict: incident date needs review.']
            db.commit()

        open_issue = client.post(f'/api/claims/{claim_id}/decision', json={'action': 'approve', 'confirm': True}, headers={'Authorization': f'Bearer {reviewer_token}'})
        assert open_issue.status_code == 409
        with Session() as db:
            claim = db.get(Claim, claim_id)
            assert claim.status == 'verified' and claim.decision == 'pending'
            claim.issues = []
            db.commit()

        unconfirmed = client.post(f'/api/claims/{claim_id}/decision', json={'action': 'approve', 'confirm': False}, headers={'Authorization': f'Bearer {reviewer_token}'})
        assert unconfirmed.status_code == 400
        no_basis = client.post(f'/api/claims/{claim_id}/decision', json={'action': 'reject', 'confirm': True}, headers={'Authorization': f'Bearer {reviewer_token}'})
        assert no_basis.status_code == 422
        with Session() as db:
            claim = db.get(Claim, claim_id)
            assert claim.status == 'verified' and claim.decision == 'pending'
            attempts = db.query(AuditEvent).filter_by(event_type='reviewer_decision_attempt').all()
            reasons = {event.details['reason'] for event in attempts}
            assert {'insufficient_role', 'unresolved_issues_or_unverified', 'missing_confirmation', 'missing_policy_basis'} <= reasons
            assert all(event.status == 'rejected' for event in attempts)
    finally:
        app.dependency_overrides.clear()
        Base.metadata.drop_all(engine)
        engine.dispose()


def test_evaluation_records_require_evidence_and_invalid_output_fails_safely():
    engine = create_engine('sqlite://', connect_args={'check_same_thread': False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    def override_get_db():
        with Session() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db
    try:
        client = TestClient(app)
        incomplete = client.post('/api/evaluation/1/record', json={'status': 'PASS'})
        assert incomplete.status_code == 422
        unknown = client.post('/api/evaluation/999/record', json={'status': 'NOT_RUN'})
        assert unknown.status_code == 404
        simulated = client.post('/api/evaluation/4/simulate-invalid-output')
        assert simulated.status_code == 200
        assert simulated.json()['status'] == 'controlled_failure'
        assert simulated.json()['provider_call_made'] is False
    finally:
        app.dependency_overrides.clear()
        Base.metadata.drop_all(engine)
        engine.dispose()


def test_api_rate_limit_returns_429_and_exempts_health(monkeypatch):
    from app.main import _api_request_times, _rate_limit_client_key
    from app.core.config import settings

    monkeypatch.setattr(settings, 'api_rate_limit_per_minute', 1)
    _api_request_times.clear()
    client = TestClient(app)
    assert client.get('/api/auth/status').status_code == 200
    limited = client.get('/api/auth/status')
    assert limited.status_code == 429
    assert limited.headers['retry-after'] == '60'
    assert client.get('/api/health').status_code == 200
    assert _rate_limit_client_key('172.20.0.4', '203.0.113.8', '172.20.0.0/16') == '203.0.113.8'
    assert _rate_limit_client_key('192.0.2.4', '203.0.113.8', '172.20.0.0/16') == '192.0.2.4'
    assert _rate_limit_client_key('192.0.2.4', '203.0.113.8', '') == '192.0.2.4'
    _api_request_times.clear()


def test_analysis_rejects_claim_already_processing(monkeypatch):
    engine = create_engine('sqlite://', connect_args={'check_same_thread': False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    monkeypatch.setattr(settings, 'auth_enabled', False)

    def override_get_db():
        with Session() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db
    try:
        client = TestClient(app)
        created = client.post('/api/claims', json={
            'claimant_name': 'Test User', 'policy_number': 'POL-PROCESS-01',
            'incident_date': '2026-04-04', 'claim_amount': 1000,
            'incident_description': 'Already processing test.',
        })
        assert created.status_code == 201
        claim_id = created.json()['id']
        with Session() as db:
            claim = db.get(Claim, claim_id)
            claim.status = 'processing'
            db.commit()

        def fail_if_called(*args, **kwargs):
            raise AssertionError('A processing claim must not start a second analysis.')

        monkeypatch.setattr('app.api.routes.analyze_claim', fail_if_called)
        response = client.post(f'/api/claims/{claim_id}/analyze')
        assert response.status_code == 409
        with Session() as db:
            claim = db.get(Claim, claim_id)
            assert claim.status == 'processing'
            assert claim.decision == 'pending'
    finally:
        app.dependency_overrides.clear()
        Base.metadata.drop_all(engine)
        engine.dispose()


def test_budget_lock_conflict_restores_claim_status_and_records_audit(tmp_path, monkeypatch):
    engine = create_engine('sqlite://', connect_args={'check_same_thread': False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    monkeypatch.setattr(settings, 'auth_enabled', False)
    monkeypatch.setattr(settings, 'upload_dir', str(tmp_path))

    def override_get_db():
        with Session() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db
    try:
        client = TestClient(app)
        created = client.post('/api/claims', json={'claimant_name': 'Test User'})
        assert created.status_code == 201
        claim_id = created.json()['id']
        upload = client.post(f'/api/claims/{claim_id}/documents', files={'file': ('evidence.txt', b'Claim evidence', 'text/plain')})
        assert upload.status_code == 201

        async def fail_with_budget_lock(*args, **kwargs):
            from app.services.claim_workflow import BudgetAnalysisBusy
            raise BudgetAnalysisBusy('Another budgeted AI analysis is running. Retry after it finishes.')

        monkeypatch.setattr('app.api.routes.analyze_claim', fail_with_budget_lock)
        blocked = client.post(f'/api/claims/{claim_id}/analyze')
        assert blocked.status_code == 409
        with Session() as db:
            claim = db.get(Claim, claim_id)
            assert claim.status == 'uploaded'
            assert claim.decision == 'pending'
            event = db.query(AuditEvent).filter_by(
                claim_id=str(claim_id), event_type='analysis_blocked', stage='budget'
            ).one()
            assert event.status == 'blocked'
    finally:
        app.dependency_overrides.clear()
        Base.metadata.drop_all(engine)
        engine.dispose()
