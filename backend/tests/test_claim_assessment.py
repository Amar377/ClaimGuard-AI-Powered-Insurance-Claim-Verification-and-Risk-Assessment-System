from datetime import date, datetime, timedelta, timezone

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.session import Base
from app.models.entities import Claim, ClaimDocument, InsurancePolicy
from app.services.claim_assessment import (
    assess_fraud_risk,
    build_recommendation,
    validate_policy,
)


def _session():
    engine = create_engine(
        'sqlite://',
        connect_args={'check_same_thread': False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    return engine, sessionmaker(bind=engine, autoflush=False, autocommit=False)()


def _policy(
    policy_number='POL-TEST-01',
    is_demo=False,
    effective_date=date(2026, 1, 1),
    expiry_date=date(2026, 12, 31),
    coverage_limit=100000.0,
):
    return InsurancePolicy(
        policy_number=policy_number,
        policy_number_key=policy_number.replace(' ', '').upper(),
        holder_name='Demo Customer One',
        vehicle_registration='PB10CD7821',
        vehicle_make='Maruti Suzuki',
        coverage_type='motor_comprehensive',
        effective_date=effective_date,
        expiry_date=expiry_date,
        covered_perils=['collision'],
        exclusions=['racing', 'intentional damage'],
        deductible_inr=5000.0,
        coverage_limit_inr=coverage_limit,
        is_demo=is_demo,
        source_label='synthetic demo only' if is_demo else 'reviewed policy record',
    )


def _claim(policy_number='POL-TEST-01', claim_amount=25000.0):
    claim = Claim(
        claimant_name='Demo Customer One',
        policy_number=policy_number,
        incident_date='2026-06-10',
        claim_amount=claim_amount,
        claim_type='Motor',
        incident_description='The vehicle collided with a roadside barrier.',
        status='verified',
        decision='pending',
        issues=[],
        extracted_data={},
        verification={},
    )
    claim.documents = [
        ClaimDocument(
            filename='claim.txt',
            content_type='text/plain',
            storage_path='1/claim.txt',
            size_bytes=1,
            extracted_text=(
                f'Claimant Name: {claim.claimant_name} Policy Number: {claim.policy_number} '
                'Vehicle Make: Maruti Suzuki Vehicle Registration Number: '
                f'PB 10 CD 7821 Incident Date: {claim.incident_date} '
                f'Claim Amount: {claim.claim_amount} '
                f'Incident Description: {claim.incident_description}'
            ),
            extraction_status='extracted',
            extraction_error='',
            document_type='claim_form',
            classification_confidence=0.95,
            classification_reason='Claim details are present.',
            classification_status='classified',
        )
    ]
    return claim


def _assess(
    db,
    claim,
    *,
    cross_document_analysis=None,
    verification_overrides=None,
    policy_overrides=None,
    risk_overrides=None,
    analysis_issues=None,
    resolved_issues=None,
):
    evidence = {}
    source_references = []
    values = {
        'claimant_name': claim.claimant_name,
        'policy_number': claim.policy_number,
        'incident_date': claim.incident_date,
        'claim_amount': claim.claim_amount,
        'incident_description': claim.incident_description,
    }
    labels = {
        'claimant_name': 'Claimant Name',
        'policy_number': 'Policy Number',
        'incident_date': 'Incident Date',
        'claim_amount': 'Claim Amount',
        'incident_description': 'Incident Description',
    }
    verified_fields = []
    for field, value in values.items():
        if value in (None, ''):
            continue
        quote = f'{labels[field]}: {value}'
        evidence[field] = {
            'quote': quote,
            'document_id': claim.documents[0].id,
            'filename': claim.documents[0].filename,
            'page_number': None,
            'verified': True,
        }
        source_references.append({
            'field': field,
            'value': value,
            'document_id': claim.documents[0].id,
            'filename': claim.documents[0].filename,
            'quote': quote,
            'page_number': None,
        })
        verified_fields.append(field)
    extracted = {
        **values,
        'field_evidence': evidence,
        'cross_document_analysis': cross_document_analysis or {},
        'cross_document_conflicts': [],
        'unsupported_fields': [],
    }
    verification = {
        'agrees': len(verified_fields) == len(values),
        'overall_status': 'verified' if len(verified_fields) == len(values) else 'needs_review',
        'verified_fields': verified_fields,
        'unverified_fields': [field for field in values if field not in verified_fields],
        'contradictions': [],
        'conflicts': [],
        'missing_evidence': [],
        'source_references': source_references,
    }
    verification.update(verification_overrides or {})
    document_texts = [(doc.filename, doc.extracted_text) for doc in claim.documents]
    policy = validate_policy(db, claim, extracted, document_texts)
    policy.update(policy_overrides or {})
    risk = assess_fraud_risk(db, claim, extracted, document_texts, policy, [])
    risk.update(risk_overrides or {})
    return policy, risk, build_recommendation(
        policy,
        risk,
        analysis_issues or [],
        extracted_data=extracted,
        verification=verification,
        documents=claim.documents,
        resolved_issues=resolved_issues,
    )


def test_missing_policy_is_unavailable_and_requires_human_review():
    engine, db = _session()
    try:
        claim = _claim(policy_number='NOT-IN-REGISTRY')
        db.add(claim)
        db.flush()
        policy, _, recommendation = _assess(db, claim)
        assert policy['status'] == 'unavailable'
        assert policy['policy_found'] is False
        assert recommendation['outcome'] == 'needs_human_review'
        assert recommendation['automatic_decision_taken'] is False
        assert recommendation['review_required'] is True
    finally:
        db.close()
        engine.dispose()


def test_demo_policy_is_never_treated_as_authoritative_or_eligible():
    engine, db = _session()
    try:
        claim = _claim(policy_number='DEMO-CAR-2026-001')
        claim.documents[0].extracted_text = claim.documents[0].extracted_text.replace(
            'POL-TEST-01', 'DEMO-CAR-2026-001'
        )
        db.add(_policy('DEMO-CAR-2026-001', is_demo=True))
        db.add(claim)
        db.flush()
        policy, _, recommendation = _assess(db, claim)
        assert policy['status'] == 'demo_only'
        assert policy['authoritative'] is False
        assert recommendation['outcome'] == 'needs_human_review'
    finally:
        db.close()
        engine.dispose()


def test_expired_authoritative_policy_recommends_rejection_but_does_not_decide():
    engine, db = _session()
    try:
        claim = _claim()
        db.add(_policy(expiry_date=date(2026, 5, 31)))
        db.add(claim)
        db.flush()
        policy, _, recommendation = _assess(
            db,
            claim,
            analysis_issues=[
                'Policy checks identified a possible disqualifier; reviewer decision required.'
            ],
        )
        assert policy['status'] == 'invalid'
        assert next(check for check in policy['checks'] if check['code'] == 'policy_validity')['status'] == 'fail'
        assert recommendation['outcome'] == 'likely_ineligible'
        assert recommendation['automatic_decision_taken'] is False
        assert recommendation['review_required'] is True
        assert recommendation['unresolved_issues'] == [
            'Policy checks identified a possible disqualifier; reviewer decision required.'
        ]
        assert claim.decision == 'pending'
    finally:
        db.close()
        engine.dispose()


def test_claim_amount_above_coverage_limit_is_flagged():
    engine, db = _session()
    try:
        claim = _claim(claim_amount=125000.0)
        db.add(_policy(coverage_limit=100000.0))
        db.add(claim)
        db.flush()
        policy, _, recommendation = _assess(db, claim)
        limit_check = next(check for check in policy['checks'] if check['code'] == 'coverage_limit')
        assert limit_check['status'] == 'fail'
        assert policy['coverage']['deductible_inr'] == 5000.0
        assert recommendation['outcome'] == 'likely_ineligible'
        assert recommendation['review_required'] is True
        assert claim.decision == 'pending'
    finally:
        db.close()
        engine.dispose()


def test_amount_at_ninety_percent_of_authoritative_limit_is_a_review_signal():
    engine, db = _session()
    try:
        claim = _claim(claim_amount=90000.0)
        db.add(_policy(coverage_limit=100000.0))
        db.add(claim)
        db.flush()
        policy, risk, recommendation = _assess(db, claim)
        near_limit = next(item for item in risk['indicators'] if item['code'] == 'near_coverage_limit')
        assert near_limit['severity'] == 'low'
        assert near_limit['evidence']['threshold_percent'] == 90
        assert recommendation['outcome'] == 'likely_eligible'
        assert recommendation['review_required'] is False
        assert recommendation['automatic_decision_taken'] is False
        assert claim.decision == 'pending'
    finally:
        db.close()
        engine.dispose()


def test_confirmed_authoritative_policy_exclusion_supports_likely_ineligibility():
    engine, db = _session()
    try:
        claim = _claim()
        db.add(_policy())
        db.add(claim)
        db.flush()
        policy, _, recommendation = _assess(
            db,
            claim,
            policy_overrides={
                'status': 'invalid',
                'checks': [
                    {'code': 'exclusions', 'label': 'Exclusions', 'status': 'fail',
                     'detail': 'The verified incident is excluded by the policy.'},
                ],
            },
        )
        assert policy['authoritative'] is True
        assert recommendation['status'] == 'likely_ineligible'
        assert 'verified incident is excluded' in recommendation['explanation']
        assert recommendation['automatic_decision_taken'] is False
        assert claim.decision == 'pending'
    finally:
        db.close()
        engine.dispose()


def test_unresolved_amount_conflict_requires_human_review():
    engine, db = _session()
    try:
        claim = _claim()
        db.add(_policy())
        db.add(claim)
        db.flush()
        _, _, recommendation = _assess(
            db,
            claim,
            cross_document_analysis={'claim_amount': {'status': 'conflict'}},
        )
        assert recommendation['status'] == 'needs_human_review'
        assert any('claim_amount' in issue for issue in recommendation['unresolved_issues'])
    finally:
        db.close()
        engine.dispose()


def test_explicitly_resolved_cross_document_conflict_no_longer_blocks_recommendation():
    engine, db = _session()
    try:
        claim = _claim()
        db.add(_policy())
        db.add(claim)
        db.flush()
        issue = 'Unresolved cross-document conflict: claim_amount.'
        _, _, recommendation = _assess(
            db,
            claim,
            cross_document_analysis={'claim_amount': {'status': 'conflict'}},
            resolved_issues=[issue],
        )

        assert recommendation['outcome'] == 'likely_eligible'
        assert not any('claim_amount' in item for item in recommendation['unresolved_issues'])
    finally:
        db.close()
        engine.dispose()


def test_missing_claimant_or_policy_evidence_requires_human_review():
    for missing_field in ('claimant_name', 'policy_number'):
        engine, db = _session()
        try:
            claim = _claim()
            setattr(claim, missing_field, None)
            db.add(_policy())
            db.add(claim)
            db.flush()
            _, _, recommendation = _assess(db, claim)
            assert recommendation['status'] == 'needs_human_review'
            assert any(missing_field in issue for issue in recommendation['unresolved_issues'])
        finally:
            db.close()
            engine.dispose()


def test_independent_verification_unavailable_requires_human_review():
    engine, db = _session()
    try:
        claim = _claim()
        db.add(_policy())
        db.add(claim)
        db.flush()
        _, _, recommendation = _assess(
            db,
            claim,
            verification_overrides={
                'agrees': False,
                'overall_status': 'unavailable',
                'verified_fields': [],
                'unverified_fields': [
                    'claimant_name', 'policy_number', 'incident_date',
                    'claim_amount', 'incident_description',
                ],
                'source_references': [],
            },
        )
        assert recommendation['status'] == 'needs_human_review'
        assert recommendation['verification_status']['status'] == 'unavailable'
    finally:
        db.close()
        engine.dispose()


def test_verification_without_verified_source_references_is_incomplete():
    engine, db = _session()
    try:
        claim = _claim()
        db.add(_policy())
        db.add(claim)
        db.flush()
        _, _, recommendation = _assess(
            db,
            claim,
            verification_overrides={'source_references': []},
        )
        assert recommendation['verification_status']['status'] == 'verified'
        assert recommendation['status'] == 'needs_human_review'
        assert any(
            'independent verification' in issue.lower()
            for issue in recommendation['unresolved_issues']
        )
    finally:
        db.close()
        engine.dispose()


def test_high_risk_indicators_are_explained_without_claiming_fraud():
    engine, db = _session()
    try:
        claim = _claim()
        db.add(_policy())
        db.add(claim)
        db.flush()
        indicator = {
            'code': 'duplicate_claim',
            'severity': 'high',
            'title': 'Possible duplicate claim',
            'explanation': 'A matching claim requires review; this is not proof of fraud.',
        }
        _, _, recommendation = _assess(
            db,
            claim,
            risk_overrides={'level': 'high', 'indicators': [indicator]},
        )
        assert recommendation['status'] == 'needs_human_review'
        assert recommendation['risk_assessment']['indicators'] == [indicator]
        assert 'not proof of fraud' in recommendation['risk_assessment']['disclaimer']
        assert any('not proof of fraud' in issue for issue in recommendation['unresolved_issues'])
    finally:
        db.close()
        engine.dispose()


def test_supporting_evidence_retains_verified_document_provenance():
    engine, db = _session()
    try:
        claim = _claim()
        db.add(_policy())
        db.add(claim)
        db.flush()
        _, _, recommendation = _assess(db, claim)
        evidence = recommendation['supporting_evidence']
        assert {item['field'] for item in evidence} == {
            'claimant_name', 'policy_number', 'incident_date',
            'claim_amount', 'incident_description',
        }
        assert all(item['document_id'] == claim.documents[0].id for item in evidence)
        assert all(item['filename'] == 'claim.txt' and item['quote'] for item in evidence)
        assert all('page_number' in item for item in evidence)
        assert all(
            {'document_id', 'filename', 'quote', 'page_number'} <= set(check['source_evidence'][0])
            for check in recommendation['policy_checks']
            if check.get('source_evidence')
        )
    finally:
        db.close()
        engine.dispose()


def test_same_policyholder_claim_within_thirty_days_is_reviewed():
    engine, db = _session()
    try:
        observed_at = datetime(2026, 12, 1, 10, 0, tzinfo=timezone.utc)
        previous = Claim(
            claimant_name='Demo Customer One',
            policy_number='OTHER-POLICY',
            incident_date='2026-06-09',
            created_at=observed_at - timedelta(days=29),
            issues=[],
        )
        claim = _claim()
        claim.created_at = observed_at
        db.add(_policy())
        db.add_all([previous, claim])
        db.flush()
        _, risk, recommendation = _assess(db, claim)
        repeat = next(item for item in risk['indicators'] if item['code'] == 'repeat_claim_pattern')
        assert repeat['severity'] == 'medium'
        assert repeat['evidence']['other_claim_ids'] == [previous.id]
        assert repeat['evidence']['window_days'] == 30
        assert recommendation['outcome'] == 'needs_human_review'
        assert claim.decision == 'pending'
    finally:
        db.close()
        engine.dispose()


def test_exact_duplicate_claim_is_explainable_and_routes_to_review():
    engine, db = _session()
    try:
        observed_at = datetime(2026, 12, 1, 10, 0, tzinfo=timezone.utc)
        previous = Claim(
            policy_number='POL-TEST-01',
            incident_date='2026-06-10',
            created_at=observed_at,
            issues=[],
        )
        claim = _claim()
        claim.created_at = observed_at
        db.add(_policy())
        db.add_all([previous, claim])
        db.flush()
        _, risk, recommendation = _assess(db, claim)
        duplicate = next(item for item in risk['indicators'] if item['code'] == 'duplicate_claim')
        assert duplicate['severity'] == 'high'
        assert duplicate['evidence']['other_claim_ids'] == [previous.id]
        assert 'not proof of fraud' in duplicate['explanation']
        assert recommendation['outcome'] == 'needs_human_review'
    finally:
        db.close()
        engine.dispose()


def test_vehicle_mismatch_requires_review_and_is_not_silently_passed():
    engine, db = _session()
    try:
        claim = _claim()
        claim.documents[0].extracted_text = claim.documents[0].extracted_text.replace(
            'PB 10 CD 7821', 'PB 10 CD 9999'
        )
        db.add(_policy())
        db.add(claim)
        db.flush()
        policy, _, recommendation = _assess(db, claim)
        vehicle_check = next(check for check in policy['checks'] if check['code'] == 'vehicle_registration')
        assert vehicle_check['status'] == 'fail'
        assert policy['status'] == 'invalid'
        assert recommendation['outcome'] == 'needs_human_review'
    finally:
        db.close()
        engine.dispose()
