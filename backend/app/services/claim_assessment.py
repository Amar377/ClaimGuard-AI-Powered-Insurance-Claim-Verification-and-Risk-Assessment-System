import re
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models.entities import Claim, ClaimDocument, InsurancePolicy


_NEXT_LABEL = (
    r'(?:claimant\s+name|insured\s+name|policy\s+(?:number|no\.?)|'
    r'incident\s+date|date\s+of\s+incident|loss\s+date|'
    r'claim(?:ed)?\s+amount|amount\s+claimed|total\s+claim|'
    r'vehicle\s+(?:make|model|registration(?:\s+(?:number|no\.?))?)|'
    r'registration\s+(?:number|no\.?)|incident\s+(?:time|location)|'
    r'time\s+of\s+incident|location)'
)

_PERIL_TERMS = {
    'collision': ('collision', 'collided', 'crash', 'impact', 'skidded'),
    'fire': ('fire', 'burned', 'burnt'),
    'theft': ('theft', 'stolen'),
    'flood': ('flood', 'flooding'),
    'third_party_liability': ('third party', 'third-party', 'third-party damage'),
}

_RISK_POINTS = {'low': 10, 'medium': 25, 'high': 50}


def _normalized(value: str | None) -> str:
    return re.sub(r'\s+', ' ', value or '').strip().casefold()


def _policy_key(value: str | None) -> str:
    return re.sub(r'\s+', '', value or '').upper()


def _registration_key(value: str | None) -> str:
    return re.sub(r'[^A-Za-z0-9]', '', value or '').upper()


def _parse_date(value: str | None) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        for date_format in ('%d-%m-%Y', '%d/%m/%Y', '%m/%d/%Y'):
            try:
                return datetime.strptime(value, date_format).date()
            except ValueError:
                continue
    return None


def _document_values(
    documents: list[tuple[str, str]],
    label_pattern: str,
    normalizer,
) -> dict:
    boundary = rf'(?=\s+{_NEXT_LABEL}\s*[:#-]|$)'
    pattern = re.compile(
        label_pattern + rf'\s*[:#-]\s*(.{{1,100}}?){boundary}',
        re.IGNORECASE | re.DOTALL,
    )
    found: dict[str, dict] = {}
    for filename, text in documents:
        for match in pattern.finditer(text or ''):
            value = re.sub(r'\s+', ' ', match.group(1)).strip(' ,.;')
            key = normalizer(value)
            if key:
                found.setdefault(key, {'value': value, 'sources': []})['sources'].append(filename)
    return {
        'value': next(iter(found.values()))['value'] if len(found) == 1 else None,
        'conflicting_values': [item['value'] for item in found.values()] if len(found) > 1 else [],
        'sources': sorted({source for item in found.values() for source in item['sources']}),
    }


def _vehicle_evidence(documents: list[tuple[str, str]]) -> dict:
    return {
        'registration': _document_values(
            documents,
            r'(?:vehicle\s+)?registration\s+(?:number|no\.?)',
            _registration_key,
        ),
        'make': _document_values(
            documents,
            r'vehicle\s+make',
            _normalized,
        ),
    }


def _check(code: str, label: str, status: str, detail: str, evidence=None) -> dict:
    result = {'code': code, 'label': label, 'status': status, 'detail': detail}
    if evidence is not None:
        result['evidence'] = evidence
    return result


def validate_policy(
    db: Session,
    claim: Claim,
    extracted_data: dict,
    document_texts: list[tuple[str, str]],
) -> dict:
    policy_number = extracted_data.get('policy_number') or claim.policy_number
    policy = None
    if _policy_key(policy_number):
        policy = db.query(InsurancePolicy).filter_by(
            policy_number_key=_policy_key(policy_number)
        ).first()

    if policy is None:
        reason = (
            'Policy number is missing; policy terms cannot be checked.'
            if not _policy_key(policy_number)
            else 'No matching policy record is available; policy terms cannot be checked.'
        )
        return {
            'status': 'unavailable',
            'policy_found': False,
            'authoritative': False,
            'source_label': None,
            'policy_number': policy_number,
            'message': f'{reason} Human review is required.',
            'checks': [
                _check('policy_record', 'Policy record', 'unknown', reason),
                _check('policy_validity', 'Validity dates', 'unknown', 'No policy dates are available.'),
                _check('claimant_match', 'Claimant match', 'unknown', 'No policyholder record is available.'),
                _check('vehicle_match', 'Vehicle match', 'unknown', 'No insured vehicle record is available.'),
                _check('coverage', 'Coverage and exclusions', 'unknown', 'Coverage terms are unavailable.'),
                _check('coverage_limit', 'Coverage limit and deductible', 'unknown', 'No financial terms are available.'),
            ],
            'coverage': None,
        }

    incident_date = _parse_date(extracted_data.get('incident_date') or claim.incident_date)
    checks = [
        _check(
            'policy_record',
            'Policy record',
            'pass',
            'A policy record matched the submitted policy number.',
        )
    ]
    if incident_date is None:
        checks.append(_check(
            'policy_validity', 'Validity dates', 'unknown',
            'A valid incident date is required to compare policy dates.',
        ))
    elif policy.effective_date <= incident_date <= policy.expiry_date:
        checks.append(_check(
            'policy_validity', 'Validity dates', 'pass',
            f'Incident date falls within {policy.effective_date.isoformat()} and {policy.expiry_date.isoformat()}.',
        ))
    else:
        checks.append(_check(
            'policy_validity', 'Validity dates', 'fail',
            f'Incident date is outside the policy period {policy.effective_date.isoformat()} to {policy.expiry_date.isoformat()}.',
        ))

    claimant = claim.claimant_name or extracted_data.get('claimant_name')
    if not claimant:
        checks.append(_check('claimant_match', 'Claimant match', 'unknown', 'Claimant name is unavailable.'))
    elif _normalized(claimant) == _normalized(policy.holder_name):
        checks.append(_check('claimant_match', 'Claimant match', 'pass', 'Claimant matches the listed policyholder.'))
    else:
        checks.append(_check(
            'claimant_match', 'Claimant match', 'fail',
            'Claimant does not match the listed policyholder.',
            {'claimant': claimant, 'policyholder': policy.holder_name},
        ))

    vehicle = _vehicle_evidence(document_texts)
    vehicle_checks = []
    for key, label, expected, normalizer in (
        ('registration', 'Vehicle registration match', policy.vehicle_registration, _registration_key),
        ('make', 'Vehicle make match', policy.vehicle_make, _normalized),
    ):
        observed = vehicle[key]
        if observed['conflicting_values']:
            vehicle_checks.append(_check(
                f'vehicle_{key}', label, 'review',
                'Documents contain multiple values for this vehicle field.',
                {'values': observed['conflicting_values'], 'sources': observed['sources']},
            ))
        elif not observed['value'] or not expected:
            vehicle_checks.append(_check(
                f'vehicle_{key}', label, 'unknown',
                'Vehicle details are incomplete; a match cannot be confirmed.',
            ))
        elif normalizer(observed['value']) == normalizer(expected):
            vehicle_checks.append(_check(
                f'vehicle_{key}', label, 'pass',
                'Documented vehicle detail matches the policy record.',
                {'document_value': observed['value'], 'policy_value': expected, 'sources': observed['sources']},
            ))
        else:
            vehicle_checks.append(_check(
                f'vehicle_{key}', label, 'fail',
                'Documented vehicle detail does not match the policy record.',
                {'document_value': observed['value'], 'policy_value': expected, 'sources': observed['sources']},
            ))
    checks.extend(vehicle_checks)

    context = ' '.join(
        [claim.incident_description or '', extracted_data.get('incident_description') or '']
        + [text for _, text in document_texts]
    ).casefold()
    detected_perils = [
        peril for peril, terms in _PERIL_TERMS.items()
        if any(term in context for term in terms)
    ]
    covered_perils = {_normalized(peril).replace(' ', '_') for peril in (policy.covered_perils or [])}
    if not detected_perils:
        checks.append(_check(
            'coverage', 'Coverage type and exclusions', 'unknown',
            f'Policy coverage type is {policy.coverage_type}; the incident peril could not be determined from evidence.',
            {'coverage_type': policy.coverage_type, 'covered_perils': policy.covered_perils or []},
        ))
    else:
        uncovered = [peril for peril in detected_perils if peril not in covered_perils]
        coverage_status = 'fail' if uncovered else 'pass'
        checks.append(_check(
            'coverage', 'Coverage type and exclusions', coverage_status,
            'Detected incident peril(s) are not listed as covered.'
            if uncovered else 'Detected incident peril(s) are listed as covered.',
            {
                'coverage_type': policy.coverage_type,
                'detected_perils': detected_perils,
                'covered_perils': policy.covered_perils or [],
                'uncovered_perils': uncovered,
            },
        ))

    exclusions = [
        exclusion for exclusion in (policy.exclusions or [])
        if exclusion and re.search(r'\b' + re.escape(exclusion.casefold()) + r'\b', context)
    ]
    checks.append(_check(
        'exclusions',
        'Exclusions',
        'review' if exclusions else 'pass',
        'Document text mentions an exclusion term; a reviewer must determine applicability.'
        if exclusions else 'No listed exclusion term was detected in the supplied text.',
        {'mentioned_terms': exclusions},
    ))

    amount = extracted_data.get('claim_amount', claim.claim_amount)
    if amount is None:
        checks.append(_check(
            'coverage_limit', 'Coverage limit and deductible', 'unknown',
            'Claim amount is unavailable; limit and deductible cannot be compared.',
        ))
        net_after_deductible = None
    else:
        amount = float(amount)
        limit_status = 'pass' if amount <= policy.coverage_limit_inr else 'fail'
        checks.append(_check(
            'coverage_limit', 'Coverage limit and deductible', limit_status,
            'Claim amount is within the listed limit.'
            if limit_status == 'pass' else 'Claim amount exceeds the listed coverage limit.',
            {
                'claim_amount_inr': amount,
                'deductible_inr': policy.deductible_inr,
                'coverage_limit_inr': policy.coverage_limit_inr,
            },
        ))
        net_after_deductible = round(max(0.0, amount - policy.deductible_inr), 2)

    statuses = {check['status'] for check in checks}
    if policy.is_demo:
        status = 'demo_only'
    elif 'fail' in statuses:
        status = 'invalid'
    elif 'unknown' in statuses or 'review' in statuses:
        status = 'needs_review'
    else:
        status = 'valid'
    return {
        'status': status,
        'policy_found': True,
        'authoritative': not policy.is_demo,
        'source_label': policy.source_label,
        'policy_number': policy.policy_number,
        'message': (
            'Synthetic demo policy only; its terms are illustrative and human review is required.'
            if policy.is_demo else
            'Policy checks contain unresolved or review-only results; human review is required.'
            if status == 'needs_review' else
            'One or more policy checks failed; this is a recommendation input, not a final decision.'
            if status == 'invalid' else
            'All available policy checks passed.'
        ),
        'checks': checks,
        'coverage': {
            'coverage_type': policy.coverage_type,
            'covered_perils': policy.covered_perils or [],
            'exclusions': policy.exclusions or [],
            'deductible_inr': policy.deductible_inr,
            'coverage_limit_inr': policy.coverage_limit_inr,
            'claim_amount_inr': amount,
            'illustrative_amount_after_deductible_inr': net_after_deductible,
            'calculation_is_authoritative': not policy.is_demo,
        },
        'vehicle_evidence': vehicle,
    }


def assess_fraud_risk(
    db: Session,
    claim: Claim,
    extracted_data: dict,
    document_texts: list[tuple[str, str]],
    policy_validation: dict,
    issues: list[str] | None = None,
) -> dict:
    indicators = []

    def add_indicator(code: str, severity: str, title: str, explanation: str, evidence=None):
        indicator = {
            'code': code,
            'severity': severity,
            'title': title,
            'explanation': explanation,
        }
        if evidence is not None:
            indicator['evidence'] = evidence
        indicators.append(indicator)

    policy_number = claim.policy_number or extracted_data.get('policy_number')
    incident_date = claim.incident_date or extracted_data.get('incident_date')
    policy_key = _policy_key(policy_number)
    if policy_key and incident_date:
        duplicates = db.query(Claim.id).filter(
            Claim.id != claim.id,
            Claim.incident_date == incident_date,
            func.lower(func.replace(func.trim(Claim.policy_number), ' ', '')) == policy_key.casefold(),
        ).all()
        if duplicates:
            add_indicator(
                'duplicate_claim',
                'high',
                'Possible duplicate claim',
                'Another claim has the same normalized policy number and incident date. This is a review signal, not proof of fraud.',
                {'other_claim_ids': [row[0] for row in duplicates], 'incident_date': incident_date},
            )

    conflicts = extracted_data.get('cross_document_conflicts') or []
    if conflicts:
        has_date_or_amount_conflict = any(
            'incident_date' in item or 'claim_amount' in item for item in conflicts
        )
        add_indicator(
            'document_discrepancy',
            'high' if has_date_or_amount_conflict else 'medium',
            'Date, amount, or other field discrepancy',
            'Documents contain inconsistent labeled field values; a reviewer should compare the source evidence.',
            conflicts,
        )
    entered_mismatches = [
        issue for issue in (issues if issues is not None else claim.issues or [])
        if issue.startswith('Entered record conflicts with document extraction for ')
    ]
    if entered_mismatches:
        add_indicator(
            'entered_document_mismatch',
            'medium',
            'Entered details differ from extracted evidence',
            'One or more entered claim fields differ from the document extraction.',
            entered_mismatches,
        )

    document_problems = [
        f'{doc.filename}: {doc.extraction_error or doc.extraction_status}'
        for doc in claim.documents
        if doc.extraction_status in {'failed', 'ocr_unavailable', 'empty', 'unsupported'}
    ]
    document_problems.extend(
        f'Unsupported field: {field}'
        for field in (extracted_data.get('unsupported_fields') or [])
    )
    if document_problems:
        add_indicator(
            'document_discrepancy',
            'medium',
            'Document extraction needs review',
            'Some documents or extracted fields need reviewer attention.',
            document_problems,
        )

    reference = claim.created_at or datetime.now(timezone.utc)
    if reference.tzinfo is None:
        reference = reference.replace(tzinfo=timezone.utc)
    start = reference - timedelta(days=30)
    similar_recent_claims = db.query(Claim.id, Claim.policy_number, Claim.claimant_name).filter(
        Claim.id != claim.id,
        Claim.created_at >= start,
        Claim.created_at <= reference,
    ).all()
    claimant_key = _normalized(claim.claimant_name or extracted_data.get('claimant_name'))
    repeated = [
        row.id for row in similar_recent_claims
        if (policy_key and _policy_key(row.policy_number) == policy_key)
        or (claimant_key and _normalized(row.claimant_name) == claimant_key)
    ]
    if repeated:
        add_indicator(
            'repeat_claim_pattern',
            'medium',
            'Multiple recent claims',
            'The same policyholder or policy appears in multiple claims created within 30 days. This pattern requires review and is not proof of fraud.',
            {'other_claim_ids': repeated, 'window_days': 30},
        )

    policy_limit = (policy_validation.get('coverage') or {}).get('coverage_limit_inr')
    amount = extracted_data.get('claim_amount', claim.claim_amount)
    if (
        policy_validation.get('authoritative')
        and policy_limit
        and amount is not None
        and float(amount) >= float(policy_limit) * 0.9
    ):
        add_indicator(
            'near_coverage_limit',
            'low',
            'Claim amount is near the policy limit',
            'The amount is at least 90% of the listed coverage limit; this is a triage signal only.',
            {'claim_amount_inr': float(amount), 'coverage_limit_inr': float(policy_limit), 'threshold_percent': 90},
        )

    digests = {doc.sha256 for doc in claim.documents if doc.sha256}
    if digests:
        reused = db.query(ClaimDocument.claim_id, ClaimDocument.filename).filter(
            ClaimDocument.sha256.in_(digests),
            ClaimDocument.claim_id != claim.id,
        ).all()
        if reused:
            add_indicator(
                'reused_document',
                'medium',
                'Document fingerprint appears on another claim',
                'A supporting document has the same file fingerprint as a document attached to another claim. This can have benign explanations and requires review.',
                {'other_claim_ids': sorted({row.claim_id for row in reused})},
            )

    score = min(100, sum(_RISK_POINTS[item['severity']] for item in indicators))
    level = 'high' if score >= 50 else 'medium' if score >= 20 else 'low'
    return {
        'score': score,
        'level': level,
        'indicators': indicators,
        'disclaimer': 'Risk indicators prioritize review. They are not proof of fraud and must not determine a claim outcome by themselves.',
    }


def build_recommendation(
    policy_validation: dict,
    fraud_assessment: dict,
    analysis_issues: list[str] | None = None,
) -> dict:
    policy_status = policy_validation.get('status')
    unresolved_policy_checks = any(
        check.get('status') in {'unknown', 'review'}
        for check in policy_validation.get('checks', [])
    )
    if analysis_issues:
        outcome = 'human_review'
        reasons = ['Claim analysis has unresolved extraction, evidence, or consistency issues.']
    elif policy_status == 'demo_only':
        outcome = 'human_review'
        reasons = ['Policy data is synthetic demo data and is not authoritative.']
    elif policy_status == 'invalid':
        if unresolved_policy_checks:
            outcome = 'human_review'
            reasons = ['A policy check failed and other policy evidence remains unresolved; human review is required.']
        else:
            outcome = 'recommend_rejection'
            reasons = ['One or more authoritative policy checks failed; a reviewer must verify the evidence before any decision.']
    elif policy_status != 'valid':
        outcome = 'human_review'
        reasons = ['Policy information is unavailable or incomplete; human review is required.']
    elif fraud_assessment.get('level') != 'low':
        outcome = 'human_review'
        reasons = ['Explainable risk indicators require human review; they are not findings of fraud.']
    else:
        outcome = 'eligible_for_approval'
        reasons = ['Available authoritative policy checks passed and no elevated risk indicators were detected. A reviewer still makes the decision.']
    return {
        'outcome': outcome,
        'reasons': reasons,
        'automatic_decision_taken': False,
        'review_required': outcome != 'eligible_for_approval',
    }
