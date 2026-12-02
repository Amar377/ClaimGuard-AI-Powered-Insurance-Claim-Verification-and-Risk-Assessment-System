import asyncio
import importlib.util
import json
from pathlib import Path

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.main import app
from app.core.config import settings
from app.db.session import Base, get_db
from app.models.entities import AuditEvent, Claim, ClaimDocument, ModelRun
from app.services import document_classifier
from app.services.llm_gateway import LLMResult, ProviderError

MODEL = 'openai/gpt-oss-120b'


def _session():
    engine = create_engine(
        'sqlite://',
        connect_args={'check_same_thread': False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    return engine, sessionmaker(bind=engine, autoflush=False, autocommit=False)()


def _configure_classification(monkeypatch):
    monkeypatch.setattr(settings, 'ai_monthly_budget_usd', 5)
    monkeypatch.setattr(settings, 'ai_max_retries', 0)
    monkeypatch.setattr(settings, 'ai_max_output_tokens', 64)
    monkeypatch.setattr(settings, 'ai_provider', 'groq')
    monkeypatch.setattr(settings, 'ai_routing_mode', 'automatic')
    monkeypatch.setattr(settings, 'groq_api_key', 'test-classifier-key')
    monkeypatch.setattr(settings, 'groq_model', MODEL)
    monkeypatch.setattr(settings, 'gemini_api_key', '')
    monkeypatch.setattr(settings, 'openrouter_api_key', '')
    monkeypatch.setattr(settings, 'ai_cost_rates_json', json.dumps({
        'groq': {
            'model': MODEL,
            'input_per_million_usd': 1,
            'output_per_million_usd': 1,
        },
    }))


def _classification_call(document_type, confidence=0.93):
    async def fake_generate(system, user, task='extract', on_attempt=None, **kwargs):
        assert task == 'classification'
        assert 'filename alone as proof' in system
        payload = json.loads(user)
        assert payload['extracted_text']
        attempt_id = on_attempt('groq', MODEL, 120, 32)
        result = LLMResult(
            'groq',
            MODEL,
            json.dumps({
                'document_type': document_type,
                'confidence': confidence,
                'reason': f'Content supports {document_type}.',
            }),
            120,
            32,
            5,
        )
        result.attempt_id = attempt_id
        return result, 'groq selected for classification'

    return fake_generate


@pytest.mark.parametrize(
    ('document_type', 'filename', 'content_type', 'content'),
    [
        ('insurance_policy', 'file.txt', 'text/plain', 'Policy schedule and insurance coverage terms.'),
        ('claim_form', 'file.txt', 'text/plain', 'Insurance claim form with claimant and loss details.'),
        ('incident_report', 'file.txt', 'text/plain', 'Incident report describing an accident and its date.'),
        ('fire_brigade_report', 'file.txt', 'text/plain', 'Fire brigade report with response and station details.'),
        ('police_report', 'file.txt', 'text/plain', 'Police report with incident number and officer statement.'),
        ('damage_assessment', 'file.txt', 'text/plain', 'Damage assessment listing damaged parts and condition.'),
        ('repair_estimate', 'file.txt', 'text/plain', 'Repair estimate with labor, parts and total cost.'),
        ('purchase_invoice', 'file.txt', 'text/plain', 'Purchase invoice with seller, items and invoice total.'),
        ('medical_report', 'file.txt', 'text/plain', 'Medical examination report and treatment notes.'),
        ('identity_document', 'file.txt', 'text/plain', 'Government identity document with name and identifier.'),
        ('other', 'file.txt', 'text/plain', 'Readable travel itinerary unrelated to an insurance claim.'),
    ],
)
def test_document_categories_are_persisted_with_accounted_classification(
    monkeypatch, document_type, filename, content_type, content,
):
    engine, db = _session()
    _configure_classification(monkeypatch)
    claim = Claim(status='uploaded', issues=[], extracted_data={}, verification={}, decision='pending')
    db.add(claim)
    db.flush()
    document = ClaimDocument(
        claim_id=claim.id,
        filename=filename,
        content_type=content_type,
        storage_path=f'{claim.id}/{filename}',
        size_bytes=len(content),
        extracted_text=content,
        extraction_status='extracted',
    )
    db.add(document)
    db.commit()
    db.refresh(document)
    monkeypatch.setattr(document_classifier.gateway, 'generate', _classification_call(document_type))

    try:
        classified = asyncio.run(document_classifier.classify_document(db, document, 'test-user'))
        run = db.query(ModelRun).filter_by(stage='classification').one()
        event = db.query(AuditEvent).filter_by(
            claim_id=str(claim.id), event_type='document_classified'
        ).one()
        assert classified.document_type == document_type
        assert classified.classification_status == 'classified'
        assert classified.classification_confidence == pytest.approx(0.93)
        assert classified.classification_reason == f'Content supports {document_type}.'
        assert run.success is True
        assert run.cost_status == 'configured_estimate'
        assert run.estimated_cost_usd is not None
        assert event.details['document_id'] == document.id
        assert event.details['document_type'] == document_type
    finally:
        db.close()
        engine.dispose()


def test_unknown_or_low_confidence_classification_is_not_authoritative(monkeypatch):
    engine, db = _session()
    _configure_classification(monkeypatch)
    claim = Claim(status='uploaded', issues=[], extracted_data={}, verification={}, decision='pending')
    db.add(claim)
    db.flush()
    document = ClaimDocument(
        claim_id=claim.id,
        filename='possibly-a-policy.txt',
        content_type='text/plain',
        storage_path='1/possibly-a-policy.txt',
        size_bytes=20,
        extracted_text='Unclear notes with no identifiable document structure.',
        extraction_status='extracted',
    )
    db.add(document)
    db.commit()
    db.refresh(document)
    monkeypatch.setattr(document_classifier.gateway, 'generate', _classification_call('insurance_policy', 0.42))

    try:
        result = asyncio.run(document_classifier.classify_document(db, document, 'test-user'))
        assert result.document_type == 'unknown'
        assert result.classification_confidence == pytest.approx(0.42)
        assert result.classification_status == 'uncertain'
        assert 'below the classification threshold' in result.classification_reason
    finally:
        db.close()
        engine.dispose()


def test_model_unknown_classification_is_not_authoritative(monkeypatch):
    engine, db = _session()
    _configure_classification(monkeypatch)
    claim = Claim(status='uploaded', issues=[], extracted_data={}, verification={}, decision='pending')
    db.add(claim)
    db.flush()
    document = ClaimDocument(
        claim_id=claim.id,
        filename='unrelated.txt',
        content_type='text/plain',
        storage_path='1/unrelated.txt',
        size_bytes=20,
        extracted_text='Readable but unidentifiable document content.',
        extraction_status='extracted',
    )
    db.add(document)
    db.commit()
    db.refresh(document)
    monkeypatch.setattr(document_classifier.gateway, 'generate', _classification_call('unknown'))

    try:
        result = asyncio.run(document_classifier.classify_document(db, document, 'test-user'))
        assert result.document_type == 'unknown'
        assert result.classification_status == 'uncertain'
        assert result.classification_confidence == pytest.approx(0.93)
    finally:
        db.close()
        engine.dispose()


def test_misleading_filename_does_not_override_document_contents(monkeypatch):
    engine, db = _session()
    _configure_classification(monkeypatch)
    claim = Claim(status='uploaded', issues=[], extracted_data={}, verification={}, decision='pending')
    db.add(claim)
    db.flush()
    document = ClaimDocument(
        claim_id=claim.id,
        filename='claim-form.txt',
        content_type='text/plain',
        storage_path='1/claim-form.txt',
        size_bytes=44,
        extracted_text='Purchase invoice: seller, itemized goods, and amount due.',
        extraction_status='extracted',
    )
    db.add(document)
    db.commit()
    db.refresh(document)
    generated_input = {}
    fake_generate = _classification_call('purchase_invoice')
    original_generate = fake_generate

    async def capture_input(system, user, **kwargs):
        generated_input.update(json.loads(user))
        return await original_generate(system, user, **kwargs)

    monkeypatch.setattr(document_classifier.gateway, 'generate', capture_input)
    try:
        result = asyncio.run(document_classifier.classify_document(db, document, 'test-user'))
        assert result.document_type == 'purchase_invoice'
        assert generated_input['filename_hint_only'] == 'claim-form.txt'
        assert 'Purchase invoice' in generated_input['extracted_text']
    finally:
        db.close()
        engine.dispose()


def test_image_metadata_classifies_image_when_ocr_text_is_unavailable(monkeypatch):
    engine, db = _session()
    claim = Claim(status='uploaded', issues=[], extracted_data={}, verification={}, decision='pending')
    db.add(claim)
    db.flush()
    document = ClaimDocument(
        claim_id=claim.id,
        filename='scan.jpg',
        content_type='image/jpeg',
        storage_path='1/scan.jpg',
        size_bytes=10,
        extracted_text='',
        extraction_status='ocr_unavailable',
    )
    db.add(document)
    db.commit()
    db.refresh(document)
    monkeypatch.setattr(
        document_classifier.gateway,
        'generate',
        lambda *args, **kwargs: pytest.fail('A binary image with no OCR text should not be sent as text.'),
    )

    try:
        result = asyncio.run(document_classifier.classify_document(db, document, 'test-user'))
        assert result.document_type == 'photograph_or_image'
        assert result.classification_confidence == 1
        assert result.classification_status == 'classified'
    finally:
        db.close()
        engine.dispose()


def test_existing_documents_without_classification_use_legacy_defaults():
    engine, db = _session()
    claim = Claim(status='uploaded', issues=[], extracted_data={}, verification={}, decision='pending')
    db.add(claim)
    db.flush()
    document = ClaimDocument(
        claim_id=claim.id,
        filename='legacy.txt',
        content_type='text/plain',
        storage_path='1/legacy.txt',
        size_bytes=1,
        extracted_text='Legacy evidence.',
        extraction_status='extracted',
    )
    db.add(document)
    db.commit()
    db.refresh(document)
    try:
        assert document.document_type == 'unknown'
        assert document.classification_confidence is None
        assert document.classification_reason == ''
        assert document.classification_status == 'unclassified'
    finally:
        db.close()
        engine.dispose()


def test_upload_remains_saved_and_audited_when_classifier_provider_fails(tmp_path, monkeypatch):
    engine = create_engine(
        'sqlite://',
        connect_args={'check_same_thread': False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    def override_get_db():
        with session_factory() as session:
            yield session

    _configure_classification(monkeypatch)
    monkeypatch.setattr(settings, 'upload_dir', str(tmp_path))
    app.dependency_overrides[get_db] = override_get_db

    async def fail_classification(system, user, task, on_attempt, on_failure, db, **kwargs):
        attempt_id = on_attempt('groq', MODEL, 120, 64)
        on_failure(attempt_id, 'groq', MODEL, 'network_error', 10)
        raise ProviderError('All configured providers failed. groq/mock: network_error.')

    monkeypatch.setattr(document_classifier.gateway, 'generate', fail_classification)
    try:
        client = TestClient(app)
        claim = client.post('/api/claims', json={}).json()
        content = b'Insurance claim form. Incident report describes accident damage.'
        response = client.post(
            f"/api/claims/{claim['id']}/documents",
            files={'file': ('claim.txt', content, 'text/plain')},
        )
        assert response.status_code == 201, response.text
        document = response.json()
        assert document['document_type'] == 'unknown'
        assert document['classification_status'] == 'failed'
        assert 'All configured providers failed' in document['classification_reason']
        assert document['extraction_status'] == 'extracted'

        stored = client.get(
            f"/api/claims/{claim['id']}/documents/{document['id']}/file"
        )
        assert stored.status_code == 200
        assert stored.content == content
        listed = client.get(f"/api/claims/{claim['id']}/documents").json()
        assert listed[0]['classification_status'] == 'failed'
        with session_factory() as db:
            run = db.query(ModelRun).filter_by(stage='classification').one()
            assert run.success is False
            assert run.error == 'network_error'
            event = db.query(AuditEvent).filter_by(
                claim_id=str(claim['id']), event_type='document_classified'
            ).one()
            assert event.status == 'error'
    finally:
        app.dependency_overrides.clear()
        Base.metadata.drop_all(engine)
        engine.dispose()


def test_batch_upload_classifies_each_saved_document(tmp_path, monkeypatch):
    engine = create_engine(
        'sqlite://',
        connect_args={'check_same_thread': False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    def override_get_db():
        with session_factory() as session:
            yield session

    _configure_classification(monkeypatch)
    monkeypatch.setattr(settings, 'upload_dir', str(tmp_path))

    async def classify_by_text(system, user, **kwargs):
        contents = json.loads(user)['extracted_text'].lower()
        category = 'insurance_policy' if 'policy schedule' in contents else 'repair_estimate'
        return await _classification_call(category)(system, user, **kwargs)

    monkeypatch.setattr(document_classifier.gateway, 'generate', classify_by_text)
    app.dependency_overrides[get_db] = override_get_db
    try:
        client = TestClient(app)
        claim = client.post('/api/claims', json={}).json()
        response = client.post(
            f"/api/claims/{claim['id']}/documents/batch",
            files=[
                ('files', ('document-a.txt', b'Policy schedule and coverage terms.', 'text/plain')),
                ('files', ('document-b.txt', b'Repair estimate with labor and parts.', 'text/plain')),
            ],
        )
        assert response.status_code == 201, response.text
        documents = response.json()['documents']
        assert [document['document_type'] for document in documents] == [
            'insurance_policy',
            'repair_estimate',
        ]
        assert all(document['classification_status'] == 'classified' for document in documents)
        with session_factory() as db:
            assert db.query(ModelRun).filter_by(stage='classification').count() == 2
    finally:
        app.dependency_overrides.clear()
        Base.metadata.drop_all(engine)
        engine.dispose()


def test_additive_migration_keeps_legacy_documents_readable():
    migration_path = Path(__file__).parents[1] / 'migrations' / 'versions' / '20261202_10_document_classification.py'
    spec = importlib.util.spec_from_file_location('document_classification_migration', migration_path)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    engine = create_engine('sqlite://')
    with engine.begin() as connection:
        connection.execute(text(
            'CREATE TABLE claim_documents ('
            'id INTEGER PRIMARY KEY, claim_id INTEGER NOT NULL, '
            'original_filename VARCHAR(255) NOT NULL, content_type VARCHAR(120) NOT NULL, '
            'stored_filename VARCHAR(255) NOT NULL, size_bytes INTEGER NOT NULL, '
            'extracted_text TEXT NOT NULL DEFAULT \'\', sha256 VARCHAR(64), '
            'extraction_status VARCHAR(40) NOT NULL DEFAULT \'pending\', '
            'extraction_error TEXT NOT NULL DEFAULT \'\', uploaded_at DATETIME)'
        ))
        connection.execute(text(
            "INSERT INTO claim_documents (id, claim_id, original_filename, content_type, stored_filename, "
            "size_bytes, extracted_text, extraction_status) "
            "VALUES (7, 3, 'old.pdf', 'application/pdf', '3/old.pdf', 12, 'Existing text', 'extracted')"
        ))
        context = MigrationContext.configure(connection)
        with Operations.context(context):
            migration.upgrade()
        row = connection.execute(text(
            'SELECT id, original_filename, extracted_text, document_type, classification_status '
            'FROM claim_documents WHERE id = 7'
        )).one()
        assert tuple(row) == (7, 'old.pdf', 'Existing text', 'unknown', 'unclassified')
    engine.dispose()
