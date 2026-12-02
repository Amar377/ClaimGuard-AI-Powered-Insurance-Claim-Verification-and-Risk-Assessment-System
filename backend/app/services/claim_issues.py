import re
import uuid
from datetime import datetime, timezone


_FACTUAL_CONFLICT_TERMS = re.compile(
    r'\b(conflict(?:ing|s)?|contradict(?:ion|ory|ions)?|disagree(?:ment|s|d)?|'
    r'mismatch(?:es)?|discrepanc(?:y|ies))\b',
    re.IGNORECASE,
)


def is_factual_conflict(issue: str) -> bool:
    return bool(_FACTUAL_CONFLICT_TERMS.search(issue))


def resolved_issue_texts(claim) -> list[str]:
    return [
        item['issue']
        for item in (claim.issue_history or [])
        if isinstance(item, dict)
        and isinstance(item.get('issue'), str)
        and item.get('status') == 'resolved'
    ]


def _new_issue_record(issue: str) -> dict:
    return {
        'issue_id': str(uuid.uuid4()),
        'issue': issue,
        'status': 'unresolved',
        'created_at': datetime.now(timezone.utc).isoformat(),
        'resolved_at': None,
        'resolved_by': None,
        'resolution_note': None,
        'resolution_basis': None,
    }


def synchronize_issue_history(
    claim,
    detected_issues: list[str],
    *,
    preserve_legacy_issues: bool,
) -> list[str]:
    history = [
        dict(item)
        for item in (claim.issue_history or [])
        if isinstance(item, dict) and isinstance(item.get('issue'), str)
    ]
    recorded_issues = {item['issue'] for item in history}

    if preserve_legacy_issues:
        legacy_issues = claim.issues or []
    else:
        legacy_issues = [
            issue for issue in (claim.issues or [])
            if isinstance(issue, str) and not issue.startswith('Missing required field: ')
        ]
    for issue in legacy_issues:
        if isinstance(issue, str) and issue and issue not in recorded_issues:
            history.append(_new_issue_record(issue))
            recorded_issues.add(issue)

    for issue in detected_issues:
        if isinstance(issue, str) and issue and issue not in recorded_issues:
            history.append(_new_issue_record(issue))
            recorded_issues.add(issue)

    unresolved = list(dict.fromkeys(
        item['issue'] for item in history
        if item.get('status', 'unresolved') == 'unresolved'
    ))
    claim.issue_history = history
    claim.issues = unresolved
    return unresolved


def resolve_claim_issue(
    claim,
    issue: str,
    resolution_note: str,
    resolution_basis: str | None,
    actor: str,
) -> dict:
    if issue not in (claim.issues or []):
        raise ValueError('The requested issue is not unresolved for this claim.')
    if is_factual_conflict(issue) and not (resolution_basis or '').strip():
        raise ValueError('A resolution basis is required for factual conflicts.')

    history = [
        dict(item)
        for item in (claim.issue_history or [])
        if isinstance(item, dict) and isinstance(item.get('issue'), str)
    ]
    record = next((
        item for item in history
        if item['issue'] == issue and item.get('status', 'unresolved') == 'unresolved'
    ), None)
    if record is None:
        record = _new_issue_record(issue)
        history.append(record)

    record.update({
        'status': 'resolved',
        'resolved_at': datetime.now(timezone.utc).isoformat(),
        'resolved_by': actor,
        'resolution_note': resolution_note.strip(),
        'resolution_basis': resolution_basis.strip() if resolution_basis else None,
    })
    claim.issue_history = history
    claim.issues = [item for item in claim.issues or [] if item != issue]
    return record
