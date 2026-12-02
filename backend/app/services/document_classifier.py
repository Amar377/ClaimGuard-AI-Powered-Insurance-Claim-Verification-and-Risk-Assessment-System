import json

from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.entities import ClaimDocument
from app.schemas.document import DocumentClassification
from app.services.audit import audit
from app.services.claim_workflow import (
    gateway,
    record_failed_run,
    record_run,
    reserve_model_run,
    safe_json,
)
from app.services.llm_gateway import ProviderError
from app.services.prompts import DOCUMENT_CLASSIFICATION_PROMPT_VERSION, DOCUMENT_CLASSIFICATION_SYSTEM

CLASSIFICATION_CONFIDENCE_THRESHOLD = 0.75
CLASSIFICATION_TEXT_LIMIT = 16000


def _persist_classification(
    db: Session,
    document: ClaimDocument,
    actor: str,
    document_type: str,
    confidence: float | None,
    reason: str,
    status: str,
    *,
    audit_status: str,
) -> ClaimDocument:
    document.document_type = document_type
    document.classification_confidence = confidence
    document.classification_reason = reason[:300]
    document.classification_status = status
    db.add(document)
    audit(
        db,
        'document_classified',
        'classification',
        audit_status,
        document.claim_id,
        actor,
        {
            'document_id': document.id,
            'document_type': document_type,
            'confidence': confidence,
            'classification_status': status,
            'prompt_version': DOCUMENT_CLASSIFICATION_PROMPT_VERSION,
        },
        commit=False,
    )
    db.commit()
    db.refresh(document)
    return document


async def classify_document(
    db: Session,
    document: ClaimDocument,
    actor: str,
) -> ClaimDocument:
    text = document.extracted_text or ''
    if not text.strip():
        if (document.content_type or '').startswith('image/'):
            return _persist_classification(
                db,
                document,
                actor,
                'photograph_or_image',
                1.0,
                'Validated image file; no readable OCR text was available.',
                'classified',
                audit_status='success',
            )
        return _persist_classification(
            db,
            document,
            actor,
            'unknown',
            None,
            'No readable extracted text was available for classification.',
            'unavailable',
            audit_status='unavailable',
        )

    text_truncated = len(text) > CLASSIFICATION_TEXT_LIMIT
    classification_text = text[:CLASSIFICATION_TEXT_LIMIT] if text_truncated else text
    user = json.dumps({
        'filename_hint_only': document.filename,
        'content_type': document.content_type,
        'size_bytes': document.size_bytes,
        'text_truncated': text_truncated,
        'extracted_text': classification_text,
    }, ensure_ascii=False)
    try:
        result, _ = await gateway.generate(
            DOCUMENT_CLASSIFICATION_SYSTEM,
            user,
            task='classification',
            on_attempt=lambda provider, model, input_tokens, output_tokens: reserve_model_run(
                db,
                document.claim_id,
                'classification',
                provider,
                model,
                input_tokens,
                output_tokens,
            ),
            on_failure=lambda attempt_id, provider, model, error, latency_ms: record_failed_run(
                db,
                document.claim_id,
                'classification',
                provider,
                model,
                error,
                attempt_id=attempt_id,
                latency_ms=latency_ms,
            ),
            db=db,
        )
    except ProviderError as exc:
        unavailable = str(exc).startswith((
            'No supported AI provider',
            'No configured provider',
            'Selected provider ',
            'Selected model ',
        ))
        return _persist_classification(
            db,
            document,
            actor,
            'unknown',
            None,
            str(exc),
            'unavailable' if unavailable else 'failed',
            audit_status='unavailable' if unavailable else 'error',
        )
    except ValueError as exc:
        return _persist_classification(
            db,
            document,
            actor,
            'unknown',
            None,
            str(exc),
            'unavailable',
            audit_status='unavailable',
        )

    try:
        classification = DocumentClassification.model_validate(safe_json(result.text))
    except (json.JSONDecodeError, ValidationError):
        record_run(
            db,
            document.claim_id,
            'classification',
            result,
            success=False,
            error='invalid_structured_output',
        )
        return _persist_classification(
            db,
            document,
            actor,
            'unknown',
            None,
            'Classification provider returned invalid structured output.',
            'failed',
            audit_status='error',
        )

    record_run(db, document.claim_id, 'classification', result)
    if classification.document_type == 'unknown' or classification.confidence < CLASSIFICATION_CONFIDENCE_THRESHOLD or text_truncated:
        reason = classification.reason
        if text_truncated:
            reason = f'{reason} Classification text was truncated; type remains unknown.'
        elif classification.document_type != 'unknown':
            reason = f'{reason} Confidence was below the classification threshold.'
        return _persist_classification(
            db,
            document,
            actor,
            'unknown',
            classification.confidence,
            reason,
            'uncertain',
            audit_status='success',
        )

    return _persist_classification(
        db,
        document,
        actor,
        classification.document_type,
        classification.confidence,
        classification.reason,
        'classified',
        audit_status='success',
    )
