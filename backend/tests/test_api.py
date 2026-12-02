from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from sqlalchemy.exc import IntegrityError
from concurrent.futures import ThreadPoolExecutor
from datetime import date
import pytest
from io import BytesIO
from fastapi.testclient import TestClient
from app.core.config import settings
from app.core.auth import hash_password
import json
import httpx

from app.db.session import Base, get_db
from app.main import app
from app.models.entities import AIProviderConfiguration, AuditEvent, Claim, ClaimDocument, InsurancePolicy, ModelRun


def test_ai_provider_configuration_api(monkeypatch):
    engine = create_engine('sqlite://', connect_args={'check_same_thread': False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    def override_get_db():
        with Session() as session:
            yield session

    monkeypatch.setattr(settings, 'groq_api_key', 'test-groq-key')
    monkeypatch.setattr(settings, 'gemini_api_key', '')
    monkeypatch.setattr(settings, 'openrouter_api_key', '')
    app.dependency_overrides[get_db] = override_get_db
    try:
        client = TestClient(app)
        listed = client.get('/api/ai/providers')
        assert listed.status_code == 200
        payload = listed.json()
        assert 'test-groq-key' not in listed.text
        assert payload['supported_providers'] == ['groq', 'gemini', 'openrouter']
        groq = next(item for item in payload['providers'] if item['provider'] == 'groq')
        assert groq['configured'] is True
        assert groq['models'] == ['openai/gpt-oss-120b']

        saved = client.put('/api/ai/configuration', json={
            'provider': 'groq',
            'model': 'openai/gpt-oss-120b',
            'routing_mode': 'manual',
        })
        assert saved.status_code == 200, saved.text
        assert 'test-groq-key' not in saved.text
        assert saved.json()['routing_mode'] == 'manual'

        unsupported = client.put('/api/ai/configuration', json={
            'provider': 'gemini',
            'model': 'invented/model',
            'routing_mode': 'automatic',
        })
        assert unsupported.status_code == 422
        mismatched = client.put('/api/ai/configuration', json={
            'provider': 'groq',
            'model': 'gemini-3.5-flash-lite',
            'routing_mode': 'automatic',
        })
        assert mismatched.status_code == 422
        unsupported_provider = client.put('/api/ai/configuration', json={
            'provider': 'unknown',
            'model': 'some-model',
            'routing_mode': 'automatic',
        })
        assert unsupported_provider.status_code == 422
    finally:
        app.dependency_overrides.clear()
        Base.metadata.drop_all(engine)
        engine.dispose()


def test_concurrent_ai_configuration_updates_keep_singleton_row(tmp_path, monkeypatch):
    database_path = tmp_path / 'ai-config-concurrent.db'
    engine = create_engine(
        f'sqlite:///{database_path}',
        connect_args={'check_same_thread': False, 'timeout': 15},
    )
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    def override_get_db():
        with Session() as session:
            yield session

    monkeypatch.setattr(settings, 'groq_api_key', 'test-groq-key')
    monkeypatch.setattr(settings, 'gemini_api_key', 'test-gemini-key')
    monkeypatch.setattr(settings, 'openrouter_api_key', 'test-openrouter-key')
    app.dependency_overrides[get_db] = override_get_db
    requests = [
        {'provider': 'groq', 'model': 'openai/gpt-oss-120b', 'routing_mode': 'automatic'},
        {'provider': 'gemini', 'model': 'gemini-3.5-flash-lite', 'routing_mode': 'manual'},
        {'provider': 'openrouter', 'model': 'openai/gpt-oss-120b', 'routing_mode': 'automatic'},
        {'provider': 'groq', 'model': 'openai/gpt-oss-120b', 'routing_mode': 'manual'},
    ]
    try:
        with TestClient(app) as client:
            with ThreadPoolExecutor(max_workers=len(requests)) as executor:
                responses = list(executor.map(
                    lambda body: client.put('/api/ai/configuration', json=body),
                    requests,
                ))
        assert [response.status_code for response in responses] == [200] * len(requests)
        with Session() as db:
            assert db.query(AIProviderConfiguration).count() == 1
            config = db.get(AIProviderConfiguration, 1)
            assert {
                'provider': config.provider,
                'model': config.model,
                'routing_mode': config.routing_mode,
            } in requests
    finally:
        app.dependency_overrides.clear()
        Base.metadata.drop_all(engine)
        engine.dispose()


@pytest.mark.parametrize(('row_id', 'provider', 'model'), [
    (2, 'groq', 'openai/gpt-oss-120b'),
    (1, 'groq', 'gemini-3.5-flash-lite'),
])
def test_ai_configuration_database_rejects_non_singleton_and_unsupported_models(row_id, provider, model):
    engine = create_engine('sqlite://', connect_args={'check_same_thread': False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    try:
        with Session() as db:
            db.add(AIProviderConfiguration(
                id=row_id,
                provider=provider,
                model=model,
                routing_mode='manual',
                updated_by='test',
            ))
            with pytest.raises(IntegrityError):
                db.commit()
            db.rollback()
    finally:
        Base.metadata.drop_all(engine)
        engine.dispose()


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


def _connection_test_client(monkeypatch, key):
    engine = create_engine('sqlite://', connect_args={'check_same_thread': False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    def override_get_db():
        with Session() as session:
            yield session

    monkeypatch.setattr(settings, 'auth_enabled', False)
    monkeypatch.setattr(settings, 'groq_api_key', key)
    monkeypatch.setattr(settings, 'ai_monthly_budget_usd', 5.0)
    monkeypatch.setattr(settings, 'ai_cost_rates_json', json.dumps({
        'groq': {
            'model': 'openai/gpt-oss-120b',
            'input_per_million_usd': 0.15,
            'output_per_million_usd': 0.60,
        },
    }))

    app.dependency_overrides[get_db] = override_get_db
    return engine, Session, TestClient(app)


@pytest.mark.parametrize(('provider_status', 'expected_category'), [
    (401, 'invalid_credentials'),
    (403, 'permission_denied'),
    (404, 'model_unavailable'),
    (429, 'rate_limited'),
])
def test_ai_connection_provider_errors_are_specific_and_not_exposed(
    monkeypatch, provider_status, expected_category,
):
    api_key = 'random-sequence-not-a-valid-key'
    engine, Session, client = _connection_test_client(monkeypatch, api_key)
    requests = []

    def respond(request):
        requests.append(request)
        return httpx.Response(provider_status, json={'error': {'message': 'upstream error'}})

    transport = httpx.MockTransport(respond)
    original_async_client = httpx.AsyncClient

    def mock_async_client(*args, **kwargs):
        kwargs['transport'] = transport
        return original_async_client(*args, **kwargs)

    monkeypatch.setattr(httpx, 'AsyncClient', mock_async_client)
    try:
        result = client.post('/api/ai/test-connection', json={
            'provider': 'groq',
            'model': 'openai/gpt-oss-120b',
        })
        assert result.status_code == provider_status
        assert str(provider_status) in result.json()['detail']
        assert api_key not in result.text
        assert len(requests) == 1
        assert requests[0].headers['Authorization'] == f'Bearer {api_key}'
        with Session() as db:
            run = db.query(ModelRun).filter_by(stage='provider_connection_test').one()
            assert run.success is False
            assert run.provider == 'groq'
            assert run.cost_status == 'configured_estimate'
            assert run.error == expected_category
            audit_event = db.query(AuditEvent).filter_by(event_type='ai_provider_connection_test').one()
            assert api_key not in json.dumps(audit_event.details)
    finally:
        app.dependency_overrides.clear()
        Base.metadata.drop_all(engine)
        engine.dispose()


def test_ai_connection_succeeds_only_after_real_provider_response_validation(monkeypatch):
    api_key = 'test-valid-provider-key'
    engine, Session, client = _connection_test_client(monkeypatch, api_key)
    requests = []

    def respond(request):
        requests.append(request)
        payload = json.loads(request.content)
        assert payload['model'] == 'openai/gpt-oss-120b'
        assert payload['response_format'] == {'type': 'json_object'}
        assert payload['reasoning_format'] == 'hidden'
        assert 'include_reasoning' not in payload
        assert payload['max_completion_tokens'] == 32
        return httpx.Response(200, json={
            'choices': [{'message': {'content': '{"status":"ok"}'}}],
            'usage': {'prompt_tokens': 19, 'completion_tokens': 5},
        })

    transport = httpx.MockTransport(respond)
    original_async_client = httpx.AsyncClient

    def mock_async_client(*args, **kwargs):
        kwargs['transport'] = transport
        return original_async_client(*args, **kwargs)

    monkeypatch.setattr(httpx, 'AsyncClient', mock_async_client)
    try:
        result = client.post('/api/ai/test-connection', json={
            'provider': 'groq',
            'model': 'openai/gpt-oss-120b',
        })
        assert result.status_code == 200, result.text
        assert result.json()['success'] is True
        assert len(requests) == 1
        assert requests[0].headers['Authorization'] == f'Bearer {api_key}'
        with Session() as db:
            run = db.query(ModelRun).filter_by(stage='provider_connection_test').one()
            assert run.success is True
            assert (run.input_tokens, run.output_tokens) == (19, 5)
            assert run.usage_status == 'provider_reported'
            assert api_key not in json.dumps(db.query(AuditEvent).all(), default=str)
    finally:
        app.dependency_overrides.clear()
        Base.metadata.drop_all(engine)
        engine.dispose()


def test_ai_connection_rejects_unsupported_model_without_provider_request(monkeypatch):
    api_key = 'test-provider-key'
    engine, Session, client = _connection_test_client(monkeypatch, api_key)
    requests = []
    transport = httpx.MockTransport(lambda request: requests.append(request))
    original_async_client = httpx.AsyncClient

    def mock_async_client(*args, **kwargs):
        kwargs['transport'] = transport
        return original_async_client(*args, **kwargs)

    monkeypatch.setattr(httpx, 'AsyncClient', mock_async_client)
    try:
        result = client.post('/api/ai/test-connection', json={
            'provider': 'groq',
            'model': 'arbitrary-model-string',
        })
        assert result.status_code == 422
        assert 'Unsupported model' in result.json()['detail']
        assert requests == []
        with Session() as db:
            assert db.query(ModelRun).filter_by(stage='provider_connection_test').count() == 0
    finally:
        app.dependency_overrides.clear()
        Base.metadata.drop_all(engine)
        engine.dispose()


def test_ai_connection_rejects_provider_response_without_expected_status(monkeypatch):
    engine, Session, client = _connection_test_client(monkeypatch, 'provider-test-key')
    transport = httpx.MockTransport(lambda request: httpx.Response(200, json={
        'choices': [{'message': {'content': '{"status":"failed"}'}}],
        'usage': {'prompt_tokens': 10, 'completion_tokens': 4},
    }))
    original_async_client = httpx.AsyncClient

    def mock_async_client(*args, **kwargs):
        kwargs['transport'] = transport
        return original_async_client(*args, **kwargs)

    monkeypatch.setattr(httpx, 'AsyncClient', mock_async_client)
    try:
        result = client.post('/api/ai/test-connection', json={
            'provider': 'groq',
            'model': 'openai/gpt-oss-120b',
        })
        assert result.status_code == 502
        assert 'expected connection-test response' in result.json()['detail']
        with Session() as db:
            run = db.query(ModelRun).filter_by(stage='provider_connection_test').one()
            assert run.success is False
            assert run.error == 'invalid_provider_response'
    finally:
        app.dependency_overrides.clear()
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


def test_analysis_sessions_are_unique_and_usage_endpoint_can_filter_each_session(monkeypatch):
    engine = create_engine('sqlite://', connect_args={'check_same_thread': False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    monkeypatch.setattr(settings, 'auth_enabled', False)

    def override_get_db():
        with Session() as session:
            yield session

    async def record_analysis_runs(db, claim, who, analysis_session_id):
        db.add_all([
            ModelRun(
                claim_id=str(claim.id),
                analysis_session_id=analysis_session_id,
                provider='groq',
                model='test-model',
                stage='extraction',
                input_tokens=100,
                output_tokens=20,
                usage_status='provider_reported',
                estimated_cost_usd=0.01,
                cost_status='configured_estimate',
                success=True,
                error='',
            ),
            ModelRun(
                claim_id=str(claim.id),
                analysis_session_id=analysis_session_id,
                provider='gemini',
                model='verification-model',
                stage='verification',
                input_tokens=80,
                output_tokens=10,
                usage_status='provider_reported',
                estimated_cost_usd=0.02,
                cost_status='configured_estimate',
                success=True,
                error='',
            ),
        ])
        claim.status = 'under_review'
        db.commit()
        db.refresh(claim)
        return claim

    app.dependency_overrides[get_db] = override_get_db
    monkeypatch.setattr('app.api.routes.analyze_claim', record_analysis_runs)
    try:
        client = TestClient(app)
        created = client.post('/api/claims', json={'claimant_name': 'Session test'})
        assert created.status_code == 201, created.text
        claim_id = created.json()['id']
        with Session() as db:
            db.add(ClaimDocument(
                claim_id=claim_id,
                filename='evidence.txt',
                content_type='text/plain',
                storage_path='claim/evidence.txt',
                size_bytes=1,
                extracted_text='Claimant Name: Session test',
                extraction_status='extracted',
            ))
            db.commit()

        first = client.post(f'/api/claims/{claim_id}/analyze')
        second = client.post(f'/api/claims/{claim_id}/analyze')
        assert first.status_code == 200, first.text
        assert second.status_code == 200, second.text

        usage = client.get(f'/api/claims/{claim_id}/ai-usage').json()
        sessions = usage['analysis_sessions']
        assert len(sessions) == 2
        session_ids = {session['analysis_session_id'] for session in sessions}
        assert len(session_ids) == 2
        assert None not in session_ids
        assert usage['analysis_total']['execution_count'] == 4
        assert usage['analysis_total']['total_cost_usd'] == pytest.approx(0.06)
        assert {
            run['analysis_session_id'] for run in usage['executions']
        } == session_ids
        for session in sessions:
            assert session['analysis_total']['execution_count'] == 2
            assert session['analysis_total']['total_cost_usd'] == pytest.approx(0.03)
            assert session['stages']['extraction']['total_cost_usd'] == pytest.approx(0.01)
            assert session['stages']['verification']['total_cost_usd'] == pytest.approx(0.02)

        for session_id in session_ids:
            filtered_response = client.get(
                f'/api/claims/{claim_id}/ai-usage',
                params={'analysis_session_id': session_id},
            )
            assert filtered_response.status_code == 200
            filtered = filtered_response.json()
            assert filtered['analysis_session_id'] == session_id
            assert len(filtered['executions']) == 2
            assert {run['analysis_session_id'] for run in filtered['executions']} == {session_id}
            assert filtered['selected_session_total']['total_cost_usd'] == pytest.approx(0.03)
            assert filtered['analysis_total']['execution_count'] == 4
            assert filtered['analysis_total']['total_cost_usd'] == pytest.approx(0.06)

        with Session() as db:
            runs = db.query(ModelRun).filter_by(claim_id=str(claim_id)).all()
            assert len(runs) == 4
            assert {run.analysis_session_id for run in runs} == session_ids
            started = db.query(AuditEvent).filter_by(
                claim_id=str(claim_id), event_type='claim_analysis_started'
            ).all()
            assert {event.details['analysis_session_id'] for event in started} == session_ids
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

    async def leave_classification_unavailable(db, document, actor):
        return document

    monkeypatch.setattr(settings, 'upload_dir', str(tmp_path))
    monkeypatch.setattr('app.api.routes.classify_document', leave_classification_unavailable)
    app.dependency_overrides[get_db] = override_get_db
    try:
        client = TestClient(app)
        claim = client.post('/api/claims', json={'claimant_name': 'Test User'}).json()
        claim_id = claim['id']
        bad = client.post(f'/api/claims/{claim_id}/documents', files={'file': ('fraud.pdf', b'not a pdf', 'application/pdf')})
        assert bad.status_code == 415
        empty = client.post(f'/api/claims/{claim_id}/documents', files={'file': ('empty.txt', b'', 'text/plain')})
        assert empty.status_code == 422
        blank = client.post(f'/api/claims/{claim_id}/documents', files={'file': ('blank.txt', b' \n\t', 'text/plain')})
        assert blank.status_code == 201
        assert blank.json()['extraction_status'] == 'empty'
        assert 'no readable text' in blank.json()['extraction_error']
        content = b'Incident date: 2026-01-14. Amount: 1200.'
        uploaded = client.post(f'/api/claims/{claim_id}/documents', files={'file': ('evidence.txt', content, 'text/plain')})
        assert uploaded.status_code == 201, uploaded.text
        document = uploaded.json()
        assert client.get(f'/api/claims/{claim_id}').json()['status'] == 'uploaded'
        assert document['extraction_status'] == 'extracted'
        assert document['characters_extracted'] == len(content.decode())
        duplicate = client.post(f'/api/claims/{claim_id}/documents', files={'file': ('copy.txt', content, 'text/plain')})
        assert duplicate.status_code == 409
        corrupt = client.post(
            f'/api/claims/{claim_id}/documents',
            files={'file': ('corrupt.pdf', b'%PDF-1.4 this is not a valid PDF', 'application/pdf')},
        )
        assert corrupt.status_code == 201
        assert corrupt.json()['extraction_status'] == 'failed'
        assert 'Text extraction failed' in corrupt.json()['extraction_error']
        listed = client.get(f'/api/claims/{claim_id}/documents')
        assert listed.status_code == 200 and len(listed.json()) == 3
        download = client.get(f'/api/claims/{claim_id}/documents/{document["id"]}/file')
        assert download.status_code == 200 and download.content == content

        batch = client.post(f'/api/claims/{claim_id}/documents/batch', files=[
            ('files', ('valid.txt', b'valid first file', 'text/plain')),
            ('files', ('invalid.pdf', b'not a pdf', 'application/pdf')),
        ])
        assert batch.status_code == 415
        assert len(client.get(f'/api/claims/{claim_id}/documents').json()) == 3

        unrelated_claim = client.post('/api/claims', json={}).json()
        unrelated = client.post(
            f"/api/claims/{unrelated_claim['id']}/documents",
            files={'file': ('agenda.txt', b'Quarterly team meeting agenda and budget notes.', 'text/plain')},
        )
        assert unrelated.status_code == 201
        assert unrelated.json()['extraction_status'] == 'unrelated'
        assert 'Human review is required' in unrelated.json()['extraction_error']
        blocked_analysis = client.post(f"/api/claims/{unrelated_claim['id']}/analyze")
        assert blocked_analysis.status_code == 422
        assert 'No recognizable insurance claim evidence' in blocked_analysis.json()['detail']
        assert client.get(f"/api/claims/{unrelated_claim['id']}").json()['decision'] == 'pending'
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
            claim.verification = {'overall_status': 'verified', 'agrees': True}
            db.commit()

        open_issue = client.post(f'/api/claims/{claim_id}/decision', json={'action': 'approve', 'confirm': True}, headers={'Authorization': f'Bearer {reviewer_token}'})
        assert open_issue.status_code == 409
        operator_resolution = client.post(
            f'/api/claims/{claim_id}/issues/resolve',
            json={
                'issue': 'Conflict: incident date needs review.',
                'resolution_note': 'Reviewed the source documents.',
                'resolution_basis': 'The signed incident report is authoritative.',
            },
            headers={'Authorization': f'Bearer {operator_token}'},
        )
        assert operator_resolution.status_code == 403
        missing_note = client.post(
            f'/api/claims/{claim_id}/issues/resolve',
            json={'issue': 'Conflict: incident date needs review.', 'resolution_basis': 'Report is signed.'},
            headers={'Authorization': f'Bearer {reviewer_token}'},
        )
        assert missing_note.status_code == 422
        missing_basis = client.post(
            f'/api/claims/{claim_id}/issues/resolve',
            json={
                'issue': 'Conflict: incident date needs review.',
                'resolution_note': 'Reviewed the source documents.',
            },
            headers={'Authorization': f'Bearer {reviewer_token}'},
        )
        assert missing_basis.status_code == 422

        monkeypatch.setattr(
            'app.api.routes.build_recommendation',
            lambda *args, **kwargs: {
                'outcome': 'likely_ineligible',
                'status': 'likely_ineligible',
                'explanation': 'A reviewer must decide.',
                'supporting_evidence': [],
                'unresolved_issues': [],
                'policy_checks': [],
                'verification_status': {'status': 'verified', 'agrees': True},
                'document_classifications': [],
                'risk_assessment': {'level': 'low', 'indicators': []},
                'automatic_decision_taken': False,
                'review_required': True,
            },
        )
        resolved = client.post(
            f'/api/claims/{claim_id}/issues/resolve',
            json={
                'issue': 'Conflict: incident date needs review.',
                'resolution_note': 'Reviewed the source documents.',
                'resolution_basis': 'The signed incident report is authoritative.',
            },
            headers={'Authorization': f'Bearer {reviewer_token}'},
        )
        assert resolved.status_code == 200, resolved.text
        assert resolved.json()['issues'] == []
        assert resolved.json()['status'] == 'verified'
        history = resolved.json()['issue_history']
        assert len(history) == 1
        assert history[0]['issue'] == 'Conflict: incident date needs review.'
        assert history[0]['status'] == 'resolved'
        assert history[0]['resolved_by'] == 'reviewer'
        assert history[0]['resolved_at']
        assert history[0]['resolution_note'] == 'Reviewed the source documents.'
        assert history[0]['resolution_basis'] == 'The signed incident report is authoritative.'
        with Session() as db:
            event = db.query(AuditEvent).filter_by(
                claim_id=str(claim_id), event_type='reviewer_issue_resolved'
            ).one()
            assert event.actor == 'reviewer'
            assert event.details['issue'] == 'Conflict: incident date needs review.'
            assert event.details['resolution_basis'] == 'The signed incident report is authoritative.'

        unconfirmed = client.post(f'/api/claims/{claim_id}/decision', json={'action': 'approve', 'confirm': False}, headers={'Authorization': f'Bearer {reviewer_token}'})
        assert unconfirmed.status_code == 400
        no_basis = client.post(f'/api/claims/{claim_id}/decision', json={'action': 'reject', 'confirm': True}, headers={'Authorization': f'Bearer {reviewer_token}'})
        assert no_basis.status_code == 422
        final_rejection = client.post(f'/api/claims/{claim_id}/decision', json={
            'action': 'reject',
            'confirm': True,
            'policy_basis': 'The reviewed policy excludes the reported incident.',
        }, headers={'Authorization': f'Bearer {reviewer_token}'})
        assert final_rejection.status_code == 200, final_rejection.text
        assert final_rejection.json()['decision'] == 'reject'
        with Session() as db:
            claim = db.get(Claim, claim_id)
            assert claim.status == 'rejected' and claim.decision == 'reject'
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
