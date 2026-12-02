from app.services.claim_workflow import chunk_text, estimate_tokens, safe_json
from app.services.claim_workflow import _document_conflicts, _merge_extractions, estimate_cost
from app.services.claim_workflow import budget_spent
from app.models.entities import ClaimDocument, ModelRun
from app.core.config import settings
from app.core.config import Settings
from app.schemas.claim import ExtractedClaim, FieldEvidence
from pydantic import ValidationError
import pytest
def test_chunking():
    parts=chunk_text('a'*25000,10000); assert len(parts)>=3 and ''.join(parts)=='a'*25000
def test_estimate_tokens(): assert estimate_tokens('a'*400)==100
def test_safe_json(): assert safe_json('```json\n{"ok": true}\n```')=={'ok':True}
def test_safe_json_normalizes_provider_preamble_to_object():
    assert safe_json('Here is the result:\n{"ok": true, "note": "a } brace"}') == {'ok': True, 'note': 'a } brace'}
def test_safe_json_rejects_non_object_json():
    import pytest
    with pytest.raises(ValueError, match='one JSON object'):
        safe_json('[{"ok": true}]')

def test_field_evidence_normalizes_null_or_non_string_quote():
    assert FieldEvidence(quote=None).quote == ''
    assert FieldEvidence(quote=123).quote == '123'

def _compare_document_field(field, values, quotes=None, filenames=None, page_numbers=None):
    documents = []
    extractions = []
    for index, value in enumerate(values):
        filename = filenames[index] if filenames else f'document-{index + 1}.txt'
        quote = quotes[index] if quotes else ('' if value is None else str(value))
        page_number = page_numbers[index] if page_numbers else None
        source_text = f'[PAGE {page_number}]\n{quote}' if page_number else quote
        document = ClaimDocument(
            id=index + 1,
            filename=filename,
            content_type='application/pdf' if filename.endswith('.pdf') else 'text/plain',
            storage_path=f'{index + 1}/document',
            size_bytes=1,
            extracted_text=source_text,
        )
        documents.append(document)
        if value is None:
            extractions.append(ExtractedClaim())
            continue
        extractions.append(ExtractedClaim(
            **{field: value},
            evidence={field: quote},
            field_evidence={
                field: FieldEvidence(
                    quote=quote,
                    document_id=document.id,
                    filename=document.filename,
                    page_number=page_number,
                    verified=True,
                ),
            },
        ))
    return _document_conflicts(extractions, documents)


def test_matching_and_different_claimant_names_use_verified_document_evidence():
    matching, conflicts = _compare_document_field(
        'claimant_name',
        ['Alice Smith', 'ALICE SMITH'],
        ['Claimant Name: Alice Smith', 'Insured Name: ALICE SMITH'],
    )
    assert matching['claimant_name']['status'] == 'consistent'
    assert conflicts == []

    comparison, conflicts = _compare_document_field(
        'claimant_name',
        ['Alice Smith', 'Bob Jones'],
        ['Claimant Name: Alice Smith', 'Insured Name: Bob Jones'],
        ['policy.pdf', 'incident-report.pdf'],
        [2, 1],
    )
    assert comparison['claimant_name']['status'] == 'conflict'
    assert comparison['claimant_name']['candidates'] == [
        {
            'value': 'Alice Smith', 'document_id': 1, 'filename': 'policy.pdf',
            'quote': 'Claimant Name: Alice Smith', 'page_number': 2, 'verified': True,
        },
        {
            'value': 'Bob Jones', 'document_id': 2, 'filename': 'incident-report.pdf',
            'quote': 'Insured Name: Bob Jones', 'page_number': 1, 'verified': True,
        },
    ]
    assert len(conflicts) == 1
    assert 'document 1' in conflicts[0] and 'document 2' in conflicts[0]


def test_policy_numbers_are_normalized_before_conflict_comparison():
    matching, conflicts = _compare_document_field(
        'policy_number',
        ['POL 100', 'POL-100'],
        ['Policy Number: POL 100', 'Policy Number: POL-100'],
    )
    assert matching['policy_number']['status'] == 'consistent'
    assert conflicts == []

    conflicting, conflicts = _compare_document_field(
        'policy_number',
        ['POL-100', 'POL-200'],
        ['Policy Number: POL-100', 'Policy Number: POL-200'],
    )
    assert conflicting['policy_number']['status'] == 'conflict'
    assert len(conflicts) == 1


def test_equivalent_and_conflicting_incident_dates_are_distinguished():
    matching, conflicts = _compare_document_field(
        'incident_date',
        ['2026-02-13', '13/02/2026'],
        ['Incident Date: 2026-02-13', 'Date of Incident: 13/02/2026'],
    )
    assert matching['incident_date']['status'] == 'consistent'
    assert conflicts == []

    conflicting, conflicts = _compare_document_field(
        'incident_date',
        ['2026-02-13', '2026-02-14'],
        ['Incident Date: 2026-02-13', 'Date of Incident: 2026-02-14'],
    )
    assert conflicting['incident_date']['status'] == 'conflict'
    assert len(conflicts) == 1


def test_extraction_merge_normalizes_equivalent_dates_and_description_wording():
    merged, conflicts = _merge_extractions([
        ExtractedClaim(incident_date='2026-02-13'),
        ExtractedClaim(incident_date='13/02/2026'),
        ExtractedClaim(incident_description='A pipe burst and damaged the kitchen floor.'),
        ExtractedClaim(incident_description='Water from a broken pipe damaged kitchen flooring.'),
    ])
    assert merged.incident_date == '2026-02-13'
    assert merged.incident_description == 'A pipe burst and damaged the kitchen floor.'
    assert conflicts == []


def test_matching_and_conflicting_claim_amounts_are_compared_numerically():
    matching, conflicts = _compare_document_field(
        'claim_amount',
        [1200.0, 1200],
        ['Claim Amount: INR 1,200.00', 'Claim Amount: Rs. 1200'],
    )
    assert matching['claim_amount']['status'] == 'consistent'
    assert conflicts == []

    conflicting, conflicts = _compare_document_field(
        'claim_amount',
        [1200.0, 1500.0],
        ['Claim Amount: INR 1,200.00', 'Claim Amount: INR 1,500.00'],
    )
    assert conflicting['claim_amount']['status'] == 'conflict'
    assert len(conflicts) == 1


def test_description_wording_is_not_a_conflict_but_opposing_facts_are():
    matching, conflicts = _compare_document_field(
        'incident_description',
        [
            'A pipe burst and damaged the kitchen floor.',
            'Water from a broken pipe damaged kitchen flooring.',
        ],
        [
            'Incident Description: A pipe burst and damaged the kitchen floor.',
            'Incident Description: Water from a broken pipe damaged kitchen flooring.',
        ],
    )
    assert matching['incident_description']['status'] == 'consistent'
    assert conflicts == []

    conflicting, conflicts = _compare_document_field(
        'incident_description',
        [
            'The vehicle was parked when another car struck it.',
            'The vehicle was moving when it struck another car.',
        ],
        [
            'Incident Description: The vehicle was parked when another car struck it.',
            'Incident Description: The vehicle was moving when it struck another car.',
        ],
    )
    assert conflicting['incident_description']['status'] == 'conflict'
    assert len(conflicts) == 1

    fire_conflict, conflicts = _compare_document_field(
        'incident_description',
        ['A fire damaged the kitchen.', 'No fire occurred; the damage came from a leak.'],
        [
            'Incident Description: A fire damaged the kitchen.',
            'Incident Description: No fire occurred; the damage came from a leak.',
        ],
    )
    assert fire_conflict['incident_description']['status'] == 'conflict'
    assert len(conflicts) == 1


def test_missing_values_are_not_conflicts_and_conflicts_are_not_missing():
    missing, conflicts = _compare_document_field('claimant_name', [None, None])
    assert missing['claimant_name']['status'] == 'missing'
    assert missing['claimant_name']['candidates'] == []
    assert conflicts == []

    one_value, conflicts = _compare_document_field(
        'claimant_name',
        ['Alice Smith', None],
        ['Claimant Name: Alice Smith', ''],
    )
    assert one_value['claimant_name']['status'] == 'consistent'
    assert conflicts == []

    conflicting, conflicts = _compare_document_field(
        'claimant_name',
        ['Alice Smith', 'Bob Jones'],
        ['Claimant Name: Alice Smith', 'Claimant Name: Bob Jones'],
    )
    assert conflicting['claimant_name']['status'] == 'conflict'
    assert len(conflicting['claimant_name']['candidates']) == 2
    assert conflicts


def test_unverified_field_sources_do_not_become_cross_document_candidates():
    documents = [
        ClaimDocument(
            id=1, filename='one.txt', content_type='text/plain', storage_path='1/one.txt',
            size_bytes=1, extracted_text='Claimant Name: Alice Smith',
        ),
        ClaimDocument(
            id=2, filename='two.txt', content_type='text/plain', storage_path='2/two.txt',
            size_bytes=1, extracted_text='Claimant Name: Bob Jones',
        ),
    ]
    extractions = [
        ExtractedClaim(
            claimant_name=value,
            evidence={'claimant_name': f'Claimant Name: {value}'},
            field_evidence={
                'claimant_name': FieldEvidence(
                    quote=f'Claimant Name: {value}',
                    document_id=document.id,
                    filename=document.filename,
                    verified=False,
                ),
            },
        )
        for value, document in zip(('Alice Smith', 'Bob Jones'), documents)
    ]
    comparison, conflicts = _document_conflicts(extractions, documents)
    assert comparison['claimant_name']['status'] == 'missing'
    assert comparison['claimant_name']['candidates'] == []
    assert conflicts == []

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
