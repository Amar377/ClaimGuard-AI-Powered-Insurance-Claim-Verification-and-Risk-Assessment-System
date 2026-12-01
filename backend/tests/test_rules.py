from app.services.claim_workflow import chunk_text, estimate_tokens, safe_json
from app.services.claim_workflow import _document_conflicts, _merge_extractions, estimate_cost
from app.services.claim_workflow import budget_spent
from app.models.entities import ModelRun
from app.core.config import settings
from app.core.config import Settings
from app.schemas.claim import ExtractedClaim
from pydantic import ValidationError
import pytest
def test_chunking():
    parts=chunk_text('a'*25000,10000); assert len(parts)>=3 and ''.join(parts)=='a'*25000
def test_estimate_tokens(): assert estimate_tokens('a'*400)==100
def test_safe_json(): assert safe_json('```json\n{"ok": true}\n```')=={'ok':True}

def test_cross_document_conflict_detection_is_limited_to_labeled_fields():
    docs=[('one.txt','Incident Date: 2026-01-01\nClaim Amount: INR 1,200.00'),('two.txt','Date of Incident: 2026-01-03\nClaim Amount: INR 1,500.00')]
    conflicts=_document_conflicts(docs)
    assert len(conflicts)==2
    assert any('incident_date' in x for x in conflicts)
    assert any('claim_amount' in x for x in conflicts)
    assert _document_conflicts([('one.txt','There were 2026-01-01 and 1200 in this unrelated narrative')])==[]

def test_cross_document_conflict_detection_compares_labeled_names_and_policy_numbers():
    docs=[('one.txt','Claimant Name: Alice Smith\nPolicy Number: POL 100'),
          ('two.txt','Insured Name: Bob Jones\nPolicy No: POL 200')]
    conflicts=_document_conflicts(docs)
    assert len(conflicts)==2
    assert any('for claimant_name:' in item for item in conflicts)
    assert any('for policy_number:' in item for item in conflicts)
    assert _document_conflicts([('one.txt','Alice Smith and POL-100'),('two.txt','Bob Jones and POL-200')])==[]

@pytest.mark.parametrize('suffix', [
    ' Vehicle Make: Maruti Suzuki',
    ' Incident Date: 21-11-2026',
    '\nDate of Incident: 21-11-2026',
    '\n\n\nDate of Incident: 21-11-2026',
    ' Claim Amount: INR 62,500',
    '\nVehicle Registration Number: PB 10 CD 7821',
])
def test_policy_number_conflict_capture_stops_before_adjacent_field_labels(suffix):
    docs=[
        ('one.txt',f'Policy Number: CAR-2026-782145{suffix}'),
        ('two.txt','Policy No: CAR-2026-782145'),
    ]
    assert not any('for policy_number:' in item for item in _document_conflicts(docs))

def test_policy_number_conflict_detection_still_reports_different_values():
    docs=[
        ('one.txt','Policy Number: CAR-2026-782145 Vehicle Make: Maruti Suzuki'),
        ('two.txt','Policy Number: CAR-2026-782146 Incident Date: 21-11-2026'),
    ]
    conflicts=_document_conflicts(docs)
    assert len(conflicts)==1
    assert 'for policy_number:' in conflicts[0]
    assert 'car-2026-782145' in conflicts[0]
    assert 'car-2026-782146' in conflicts[0]

def test_missing_policy_number_remains_a_missing_required_field():
    extraction, conflicts = _merge_extractions([ExtractedClaim(policy_number=None)])
    assert not conflicts
    assert extraction.policy_number is None
    assert 'policy_number' in extraction.missing_fields

def test_costs_are_unavailable_without_verified_rates(monkeypatch):
    monkeypatch.setattr(settings,'ai_cost_rates_json','{}')
    assert estimate_cost('openai',1000,1000) is None
    monkeypatch.setattr(settings,'ai_cost_rates_json','{"openai":{"input_per_million_usd":1,"output_per_million_usd":2}}')
    assert estimate_cost('openai',1_000_000,1_000_000,'gpt-4o-mini') is None
    monkeypatch.setattr(settings,'ai_cost_rates_json','{"openai":{"model":"gpt-4o-mini","input_per_million_usd":1,"output_per_million_usd":2}}')
    assert estimate_cost('openai',1_000_000,1_000_000,'different-model') is None
    assert estimate_cost('openai',1_000_000,1_000_000,'gpt-4o-mini')==3
    monkeypatch.setattr(settings,'ai_cost_rates_json','{"openai":{"input_per_million_usd":NaN,"output_per_million_usd":2}}')
    assert estimate_cost('openai',1_000_000,1_000_000) is None
    monkeypatch.setattr(settings,'ai_cost_rates_json','{"openai":{"input_per_million_usd":Infinity,"output_per_million_usd":2}}')
    assert estimate_cost('openai',1_000_000,1_000_000) is None
    monkeypatch.setattr(settings,'ai_cost_rates_json','{"openrouter":{"model":"mock/model","input_per_million_usd":2,"output_per_million_usd":3}}')
    assert estimate_cost('openrouter',1_000_000,1_000_000,'mock/model')==5
    assert estimate_cost('openrouter',1_000_000,1_000_000,'different/model') is None

def test_settings_accept_openrouter_rates_and_legacy_openai_rates():
    settings_model = Settings(
        database_url='sqlite://',
        ai_cost_rates_json=(
            '{"openrouter":{"model":"mock/model","input_per_million_usd":2,"output_per_million_usd":3},'
            '"openai":{"model":"legacy-model","input_per_million_usd":1,"output_per_million_usd":1}}'
        ),
    )
    assert settings_model.ai_cost_rates_json

def test_settings_reject_provider_rates_without_model_id():
    with pytest.raises(ValidationError, match='exact model ID'):
        Settings(
            database_url='sqlite://',
            ai_cost_rates_json='{"openrouter":{"input_per_million_usd":0.03,"output_per_million_usd":0.17}}',
        )

@pytest.mark.parametrize('field,value', [
    ('ai_monthly_budget_usd', 0),
    ('ai_monthly_budget_usd', float('nan')),
    ('ai_monthly_budget_usd', float('inf')),
    ('ai_cost_rates_json', '{"openai":{"input_per_million_usd":NaN,"output_per_million_usd":1}}'),
    ('ai_cost_rates_json', '{"openai":{"input_per_million_usd":Infinity,"output_per_million_usd":1}}'),
])
def test_settings_reject_nonfinite_budget_values(field, value):
    with pytest.raises(ValidationError):
        Settings(database_url='sqlite://', **{field: value})

def test_budget_fails_closed_when_successful_legacy_run_has_unknown_cost():
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool
    from app.db.session import Base
    engine=create_engine('sqlite://',connect_args={'check_same_thread':False},poolclass=StaticPool)
    Base.metadata.create_all(engine); db=sessionmaker(bind=engine)()
    db.add(ModelRun(provider='openai',model='legacy-model',stage='extraction',input_tokens=100,output_tokens=20,
                    estimated_cost_usd=0,cost_status='estimate_unverified',usage_status='unknown',latency_ms=10,success=True,error=''))
    db.commit()
    try:
        budget_spent(db)
        assert False, 'Unknown historical costs must block paid requests under a positive budget.'
    except ValueError as exc:
        assert 'unknown costs' in str(exc)
    db.close(); engine.dispose()

def test_budget_fails_closed_when_failed_billable_attempt_has_unknown_cost():
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool
    from app.db.session import Base
    from app.services.claim_workflow import record_failed_run
    engine=create_engine('sqlite://',connect_args={'check_same_thread':False},poolclass=StaticPool)
    Base.metadata.create_all(engine); db=sessionmaker(bind=engine)()
    try:
        record_failed_run(db, None, 'incomplete_injection_benchmark', 'groq', 'openai/gpt-oss-120b', 'BadRequestError')
        run=db.query(ModelRun).one()
        assert run.claim_id is None
        with pytest.raises(ValueError, match='billable model attempts have unknown costs'):
            budget_spent(db)
    finally:
        db.close(); engine.dispose()
