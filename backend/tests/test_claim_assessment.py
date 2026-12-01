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
                'Claimant Name: Demo Customer One Policy Number: POL-TEST-01 '
                'Vehicle Make: Maruti Suzuki Vehicle Registration Number: '
                'PB 10 CD 7821 Incident Date: 10-06-2026'
            ),
            extraction_status='extracted',
            extraction_error='',
        )
    ]
    return claim


def _assess(db, claim):
    extracted = {
        'policy_number': claim.policy_number,
        'claimant_name': claim.claimant_name,
        'incident_date': claim.incident_date,
        'claim_amount': claim.claim_amount,
        'incident_description': claim.incident_description,
        'cross_document_conflicts': [],
        'unsupported_fields': [],
    }
    document_texts = [(doc.filename, doc.extracted_text) for doc in claim.documents]
    policy = validate_policy(db, claim, extracted, document_texts)
    risk = assess_fraud_risk(db, claim, extracted, document_texts, policy, [])
    return policy, risk, build_recommendation(policy, risk, [])


def test_missing_policy_is_unavailable_and_requires_human_review():
    engine, db = _session()
    try:
        claim = _claim(policy_number='NOT-IN-REGISTRY')
        db.add(claim)
        db.flush()
        policy, _, recommendation = _assess(db, claim)
        assert policy['status'] == 'unavailable'
        assert policy['policy_found'] is False
        assert recommendation['outcome'] == 'human_review'
        assert recommendation['automatic_decision_taken'] is False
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
        assert recommendation['outcome'] == 'human_review'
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
        policy, _, recommendation = _assess(db, claim)
        assert policy['status'] == 'invalid'
        assert next(check for check in policy['checks'] if check['code'] == 'policy_validity')['status'] == 'fail'
        assert recommendation['outcome'] == 'recommend_rejection'
        assert recommendation['automatic_decision_taken'] is False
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
        assert recommendation['outcome'] == 'recommend_rejection'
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
        assert recommendation['outcome'] == 'eligible_for_approval'
        assert recommendation['automatic_decision_taken'] is False
        assert claim.decision == 'pending'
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
        assert recommendation['outcome'] == 'human_review'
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
        assert recommendation['outcome'] == 'human_review'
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
        assert recommendation['outcome'] == 'recommend_rejection'
    finally:
        db.close()
        engine.dispose()
