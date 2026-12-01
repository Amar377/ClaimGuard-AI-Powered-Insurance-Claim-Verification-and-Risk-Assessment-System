import hashlib
import io
import logging
import mimetypes
import uuid
import zipfile
from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter, Depends, File, Header, HTTPException, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy import desc, func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.auth import current_user, require_admin
from app.db.session import get_db
from app.models.entities import (
    AuditEvent,
    Claim,
    ClaimDocument,
    InsurancePolicy,
    ModelRun,
    ModelRunCostReconciliation,
)
from app.schemas.budget import ModelRunCostReconciliationRequest
from app.schemas.claim import ClaimCreate, ClaimOut, ClaimUpdate, ReviewDecision
from app.services.audit import audit
from app.services.ai_budget import budget_liabilities, budget_metrics
from app.services.claim_workflow import BudgetAnalysisBusy, analyze_claim

router = APIRouter(dependencies=[Depends(current_user)])
logger = logging.getLogger(__name__)
ALLOWED_EXTENSIONS = {'.pdf', '.txt', '.docx', '.png', '.jpg', '.jpeg'}


def actor(user: dict = Depends(current_user), x_actor: str | None = Header(default=None)) -> str:
    # This is a development identity label, not authentication. Production auth remains a deployment requirement.
    return str(user['sub'] if settings.auth_enabled else (x_actor or 'claims-operator')).strip()[:120]


def get_claim(db: Session, claim_id: int) -> Claim:
    claim = db.get(Claim, claim_id)
    if claim is None:
        raise HTTPException(status_code=404, detail='Claim not found')
    return claim


def _valid_file(ext: str, data: bytes) -> bool:
    if ext == '.pdf':
        return data.startswith(b'%PDF-')
    if ext == '.png':
        return data.startswith(b'\x89PNG\r\n\x1a\n')
    if ext in {'.jpg', '.jpeg'}:
        return data.startswith(b'\xff\xd8\xff')
    if ext == '.docx':
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                members = archive.infolist()
                expanded_size = sum(member.file_size for member in members)
                return expanded_size <= 50 * 1024 * 1024 and 'word/document.xml' in archive.namelist()
        except (zipfile.BadZipFile, OSError):
            return False
    if ext == '.txt':
        return b'\x00' not in data and bool(data)
    return False


def _ocr_image(image_data: bytes) -> str:
    from PIL import Image, ImageOps
    import pytesseract
    with Image.open(io.BytesIO(image_data)) as source:
        if source.width * source.height > 40_000_000:
            raise ValueError('Image exceeds the 40 megapixel OCR limit.')
        image = ImageOps.exif_transpose(source).convert('L')
    longest_side = max(image.size)
    if longest_side < 1500:
        scale = min(3, 1500 / longest_side)
        image = image.resize((round(image.width * scale), round(image.height * scale)), Image.Resampling.LANCZOS)
    image = ImageOps.autocontrast(image)
    extracted = pytesseract.image_to_string(image)
    if sum(character.isalnum() for character in extracted) < 6:
        thresholded = image.point(lambda pixel: 0 if pixel < 170 else 255)
        retry = pytesseract.image_to_string(thresholded, config='--psm 6')
        if sum(character.isalnum() for character in retry) > sum(character.isalnum() for character in extracted):
            return retry
    return extracted


def _extract_document(data: bytes, ext: str) -> tuple[str, str, str]:
    try:
        if ext == '.txt':
            return data.decode('utf-8-sig'), 'extracted', ''
        if ext == '.docx':
            from docx import Document
            document = Document(io.BytesIO(data))
            paragraphs = [p.text for p in document.paragraphs]
            table_cells = [cell.text for table in document.tables for row in table.rows for cell in row.cells]
            value = '\n'.join(paragraphs + table_cells)
            return value, ('extracted' if value.strip() else 'empty'), ''
        if ext in {'.png', '.jpg', '.jpeg'}:
            try:
                value = _ocr_image(data)
                return value, ('extracted' if value.strip() else 'empty'), ''
            except (ImportError, ModuleNotFoundError, OSError):
                return '', 'ocr_unavailable', 'Image was saved, but OCR dependencies or the Tesseract executable are unavailable.'
        if ext == '.pdf':
            from pypdf import PdfReader
            reader = PdfReader(io.BytesIO(data))
            if len(reader.pages) > 200:
                return '', 'failed', 'PDF exceeds the 200 page processing limit.'
            value = '\n'.join(page.extract_text() or '' for page in reader.pages).strip()
            if value:
                return value, 'extracted', ''
            try:
                import fitz
                import pytesseract
                from PIL import Image
                pages = []
                pdf = fitz.open(stream=data, filetype='pdf')
                for page in pdf:
                    pix = page.get_pixmap(matrix=fitz.Matrix(2, 2), alpha=False)
                    pages.append(pytesseract.image_to_string(Image.open(io.BytesIO(pix.tobytes('png')))))
                value = '\n'.join(pages).strip()
                return value, ('extracted' if value else 'empty'), ''
            except (ImportError, ModuleNotFoundError, OSError):
                return '', 'ocr_unavailable', 'PDF contains no extractable text; OCR dependencies or Tesseract are unavailable.'
    except Exception as exc:
        logger.warning('Document text extraction failed (%s)', type(exc).__name__)
        return '', 'failed', f'Text extraction failed ({type(exc).__name__}). The original file was retained.'
    return '', 'unsupported', 'This file type is not supported.'


def _read_upload(file: UploadFile) -> tuple[bytes, str, str]:
    name = Path(file.filename or 'document').name
    ext = Path(name).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(status_code=415, detail='Supported file types are PDF, TXT, DOCX, PNG, JPG and JPEG.')
    limit = settings.max_upload_mb * 1024 * 1024
    chunks = []
    size = 0
    while True:
        chunk = file.file.read(min(1024 * 1024, limit + 1 - size))
        if not chunk:
            break
        size += len(chunk)
        if size > limit:
            raise HTTPException(status_code=413, detail=f'File exceeds the {settings.max_upload_mb} MB limit.')
        chunks.append(chunk)
    data = b''.join(chunks)
    if not _valid_file(ext, data):
        raise HTTPException(status_code=415, detail='File extension and content do not match a supported document type.')
    return data, name, ext


def _save_upload(claim: Claim, file: UploadFile, db: Session, who: str, commit: bool = True) -> dict:
    data, filename, ext = _read_upload(file)
    digest = hashlib.sha256(data).hexdigest()
    duplicate = db.query(ClaimDocument.id).filter_by(claim_id=claim.id, sha256=digest).first()
    if duplicate:
        raise HTTPException(status_code=409, detail='This document is already attached to this claim.')

    root = Path(settings.upload_dir).resolve()
    folder = (root / str(claim.id)).resolve()
    if not folder.is_relative_to(root):
        raise HTTPException(status_code=400, detail='Upload storage path is invalid.')
    folder.mkdir(parents=True, exist_ok=True)
    stored_name = f'{uuid.uuid4()}{ext}'
    destination = folder / stored_name
    relative_path = f'{claim.id}/{stored_name}'
    extracted, extraction_status, extraction_error = _extract_document(data, ext)
    destination.write_bytes(data)
    try:
        if claim.status in {'approved', 'rejected'}:
            raise HTTPException(status_code=409, detail='Finalized claims cannot accept new documents.')
        if claim.status in {'draft', 'needs_information'}:
            claim.status = 'uploaded'
        doc = ClaimDocument(
            claim_id=claim.id,
            filename=filename[:255],
            content_type=mimetypes.guess_type(filename)[0] or file.content_type or 'application/octet-stream',
            storage_path=relative_path,
            size_bytes=len(data),
            extracted_text=extracted,
            sha256=digest,
            extraction_status=extraction_status,
            extraction_error=extraction_error,
        )
        db.add(doc)
        db.flush()
        audit(db, 'document_uploaded', 'preprocessing', 'success', claim.id, who, {
            'document_id': doc.id, 'filename': doc.filename, 'sha256': digest,
            'extraction_status': extraction_status, 'characters_extracted': len(extracted),
        }, commit=False)
        if commit:
            db.commit()
            db.refresh(doc)
    except Exception:
        if commit:
            db.rollback()
        destination.unlink(missing_ok=True)
        raise
    return {
        'id': doc.id, 'filename': doc.filename, 'size_bytes': doc.size_bytes,
        'content_type': doc.content_type, 'characters_extracted': len(extracted),
        'extraction_status': extraction_status, 'extraction_error': extraction_error,
        'sha256': digest, '_stored_path': str(destination),
    }


@router.get('/claims', response_model=list[ClaimOut])
def list_claims(db: Session = Depends(get_db), q: str | None = None, status: str | None = None):
    query = db.query(Claim)
    if q:
        needle = f'%{q.strip()}%'
        query = query.filter((Claim.claimant_name.ilike(needle)) | (Claim.policy_number.ilike(needle)))
    if status:
        query = query.filter(Claim.status == status)
    return query.order_by(desc(Claim.created_at)).limit(500).all()


@router.post('/claims', response_model=ClaimOut, status_code=201)
def create_claim(body: ClaimCreate, db: Session = Depends(get_db), who: str = Depends(actor)):
    data = body.model_dump()
    missing = [name for name, value in (
        ('claimant_name', data['claimant_name']), ('policy_number', data['policy_number']),
        ('incident_date', data['incident_date']), ('claim_amount', data['claim_amount']),
        ('incident_description', data['incident_description']),
    ) if value is None or (isinstance(value, str) and not value.strip())]
    claim = Claim(**data, status='draft', issues=[f'Missing required field: {name}' for name in missing])
    db.add(claim)
    try:
        db.flush()
        audit(db, 'claim_created', 'database', 'success', claim.id, who, {'missing_fields': missing}, commit=False)
        db.commit()
        db.refresh(claim)
        return claim
    except Exception:
        db.rollback()
        raise


@router.get('/claims/{claim_id}', response_model=ClaimOut)
def detail(claim_id: int, db: Session = Depends(get_db)):
    return get_claim(db, claim_id)


@router.patch('/claims/{claim_id}', response_model=ClaimOut)
def update(claim_id: int, body: ClaimUpdate, db: Session = Depends(get_db), who: str = Depends(actor)):
    claim = get_claim(db, claim_id)
    if claim.status in {'approved', 'rejected'}:
        raise HTTPException(status_code=409, detail='Finalized claims cannot be edited.')
    changes = body.model_dump(exclude_unset=True)
    for key, value in changes.items():
        setattr(claim, key, value)
    try:
        audit(db, 'claim_updated', 'database', 'success', claim.id, who, {'fields': sorted(changes)}, commit=False)
        db.commit()
        db.refresh(claim)
        return claim
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail='Claim update conflicts with stored data.') from exc


@router.delete('/claims/{claim_id}')
def delete(claim_id: int, db: Session = Depends(get_db), who: str = Depends(actor), _admin: dict = Depends(require_admin)):
    claim = get_claim(db, claim_id)
    if claim.status in {'approved', 'rejected'}:
        raise HTTPException(status_code=409, detail='Finalized claims cannot be deleted.')
    docs = list(claim.documents)
    try:
        audit(db, 'claim_deleted', 'database', 'success', claim.id, who, {'document_count': len(docs)}, commit=False)
        db.delete(claim)
        db.commit()
    except Exception:
        db.rollback()
        raise
    root = Path(settings.upload_dir).resolve()
    for doc in docs:
        path = (root / doc.storage_path).resolve()
        if path.is_relative_to(root):
            path.unlink(missing_ok=True)
    return {'deleted': True, 'claim_id': claim_id}


@router.get('/claims/{claim_id}/documents')
def list_documents(claim_id: int, db: Session = Depends(get_db)):
    claim = get_claim(db, claim_id)
    return [{
        'id': d.id, 'filename': d.filename, 'content_type': d.content_type,
        'size_bytes': d.size_bytes, 'sha256': d.sha256, 'created_at': d.created_at,
        'extraction_status': d.extraction_status, 'extraction_error': d.extraction_error,
        'characters_extracted': len(d.extracted_text or ''),
    } for d in claim.documents]


@router.get('/claims/{claim_id}/documents/{document_id}/file')
def get_document_file(claim_id: int, document_id: int, db: Session = Depends(get_db)):
    get_claim(db, claim_id)
    doc = db.query(ClaimDocument).filter_by(id=document_id, claim_id=claim_id).first()
    if doc is None:
        raise HTTPException(status_code=404, detail='Document not found')
    root = Path(settings.upload_dir).resolve()
    stored = Path(doc.storage_path)
    path = stored.resolve() if stored.is_absolute() else (root / stored).resolve()
    if not path.is_relative_to(root):
        raise HTTPException(status_code=404, detail='Document not found')
    if not path.is_file():
        raise HTTPException(status_code=404, detail='Stored document is unavailable')
    return FileResponse(path, media_type=doc.content_type, filename=doc.filename)


@router.post('/claims/{claim_id}/documents', status_code=201)
def upload(claim_id: int, file: UploadFile = File(...), db: Session = Depends(get_db), who: str = Depends(actor)):
    claim = get_claim(db, claim_id)
    if claim.status in {'approved', 'rejected'}:
        raise HTTPException(status_code=409, detail='Finalized claims cannot accept new documents.')
    try:
        result = _save_upload(claim, file, db, who)
    except IntegrityError as exc:
        raise HTTPException(status_code=409, detail='This document is already attached to this claim.') from exc
    result.pop('_stored_path', None)
    return result


@router.post('/claims/{claim_id}/documents/batch', status_code=201)
def upload_batch(claim_id: int, files: list[UploadFile] = File(...), db: Session = Depends(get_db), who: str = Depends(actor)):
    if not files or len(files) > 10:
        raise HTTPException(status_code=422, detail='Upload between 1 and 10 documents per request.')
    claim = get_claim(db, claim_id)
    if claim.status in {'approved', 'rejected'}:
        raise HTTPException(status_code=409, detail='Finalized claims cannot accept new documents.')
    results = []
    written_paths = []
    try:
        for file in files:
            result = _save_upload(claim, file, db, who, commit=False)
            written_paths.append(Path(result.pop('_stored_path')))
            results.append(result)
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        for path in written_paths:
            path.unlink(missing_ok=True)
        raise HTTPException(status_code=409, detail='A document in this batch is already attached to this claim.') from exc
    except Exception:
        db.rollback()
        for path in written_paths:
            path.unlink(missing_ok=True)
        raise
    return {'documents': results}


@router.post('/claims/{claim_id}/analyze', response_model=ClaimOut)
async def analyze(claim_id: int, db: Session = Depends(get_db), who: str = Depends(actor)):
    claim = get_claim(db, claim_id)
    if claim.status in {'approved', 'rejected'}:
        raise HTTPException(status_code=409, detail='Finalized claims cannot be analyzed again.')
    if claim.status == 'processing':
        raise HTTPException(status_code=409, detail='Claim analysis is already in progress.')
    if not claim.documents:
        audit(db, 'analysis_blocked', 'orchestration', 'blocked', claim.id, who, {'reason': 'no_supporting_documents'})
        raise HTTPException(status_code=422, detail='Attach at least one supporting document before analysis.')
    if not any((document.extracted_text or '').strip() for document in claim.documents):
        audit(db, 'analysis_blocked', 'preprocessing', 'blocked', claim.id, who, {'reason': 'no_extracted_document_text'})
        raise HTTPException(status_code=422, detail='No document text is available for analysis. Review document extraction errors first.')
    previous_status = claim.status
    transitioned = db.query(Claim).filter(
        Claim.id == claim_id,
        Claim.status == previous_status,
    ).update({Claim.status: 'processing'}, synchronize_session=False)
    if transitioned != 1:
        db.rollback()
        raise HTTPException(status_code=409, detail='Claim status changed; reload it before starting analysis.')
    claim.status = 'processing'
    audit(db, 'claim_analysis_started', 'orchestration', 'started', claim.id, who, {'previous_status': previous_status}, commit=False)
    db.commit()
    try:
        return await analyze_claim(db, claim, who)
    except BudgetAnalysisBusy as exc:
        db.rollback()
        claim = get_claim(db, claim_id)
        if claim.status == 'processing':
            claim.status = previous_status
            db.commit()
        audit(db, 'analysis_blocked', 'budget', 'blocked', claim.id, who, {'reason': 'another_budgeted_analysis_running'})
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        db.rollback()
        claim = get_claim(db, claim_id)
        claim.status = previous_status
        db.commit()
        audit(db, 'analysis_blocked', 'orchestration', 'blocked', claim.id, who, {'reason': str(exc)[:300]})
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        db.rollback()
        logger.error('Claim analysis failed for claim_id=%s (%s)', claim.id, type(exc).__name__)
        claim = get_claim(db, claim_id)
        claim.status = previous_status
        db.commit()
        audit(db, 'analysis_failed', 'orchestration', 'error', claim.id, who, {'error_type': type(exc).__name__})
        raise HTTPException(status_code=502, detail='Claim analysis failed safely. Check provider configuration and backend logs.') from exc


@router.post('/claims/{claim_id}/decision')
def decision(claim_id: int, body: ReviewDecision, db: Session = Depends(get_db), who: str = Depends(actor), reviewer: dict = Depends(current_user)):
    action = body.action

    def reject(reason: str, detail: str, status_code: int):
        audit(db, 'reviewer_decision_attempt', 'authorization', 'rejected', claim_id, who, {
            'action': action,
            'reason': reason,
            'actor_role': reviewer.get('role', 'unknown'),
        })
        raise HTTPException(status_code=status_code, detail=detail)

    if not settings.auth_enabled and who == 'claims-operator':
        reject('named_reviewer_required', 'A named reviewer identity is required in local development.', 403)
    if reviewer.get('role') not in {'reviewer', 'admin'}:
        reject('insufficient_role', 'Reviewer role required for this action.', 403)
    claim = get_claim(db, claim_id)
    if action not in ('approve', 'reject', 'request_information'):
        reject('invalid_action', 'Invalid action', 422)
    if claim.status in ('approved', 'rejected'):
        reject('decision_already_final', 'A final claim decision cannot be changed through this endpoint.', 409)
    if action in ('approve', 'reject'):
        if claim.issues or claim.status != 'verified':
            reject('unresolved_issues_or_unverified', 'Decision blocked: unresolved issues or claim is not in review.', 409)
        if body.confirm is not True:
            reject('missing_confirmation', 'Explicit reviewer confirmation is required.', 400)
        if action == 'reject' and not (body.policy_basis or '').strip():
            reject('missing_policy_basis', 'A reviewer must provide a policy-supported reason before rejection.', 422)
    if action == 'request_information' and not (body.notes or '').strip():
        reject('missing_information_request_notes', 'Describe the missing information requested from the claimant.', 422)
    claim.status = {'approve': 'approved', 'reject': 'rejected', 'request_information': 'needs_information'}[action]
    claim.decision = action
    try:
        audit(db, 'reviewer_decision', 'authorization', 'success', claim.id, who, {
            'action': action, 'confirmed': body.confirm,
            'policy_basis_provided': bool(body.policy_basis), 'notes': body.notes,
        }, commit=False)
        db.commit()
        db.refresh(claim)
    except Exception:
        db.rollback()
        raise
    return {'claim_id': claim.id, 'status': claim.status, 'decision': claim.decision, 'saved': True}


@router.get('/claims/{claim_id}/audit')
def claim_audit(claim_id: int, db: Session = Depends(get_db)):
    get_claim(db, claim_id)
    return db.query(AuditEvent).filter_by(claim_id=str(claim_id)).order_by(desc(AuditEvent.created_at)).limit(500).all()


@router.get('/policies')
def list_policies(db: Session = Depends(get_db)):
    policies = db.query(InsurancePolicy).order_by(InsurancePolicy.policy_number).all()
    return [{
        'policy_number': policy.policy_number,
        'holder_name': policy.holder_name,
        'vehicle_registration': policy.vehicle_registration,
        'vehicle_make': policy.vehicle_make,
        'coverage_type': policy.coverage_type,
        'effective_date': policy.effective_date,
        'expiry_date': policy.expiry_date,
        'covered_perils': policy.covered_perils,
        'exclusions': policy.exclusions,
        'deductible_inr': policy.deductible_inr,
        'coverage_limit_inr': policy.coverage_limit_inr,
        'is_demo': policy.is_demo,
        'source_label': policy.source_label,
    } for policy in policies]


@router.get('/metrics')
def metrics(db: Session = Depends(get_db)):
    statuses = dict(db.query(Claim.status, func.count(Claim.id)).group_by(Claim.status).all())
    total_runs = db.query(ModelRun).count()
    budget = budget_metrics(db)
    cost_estimate_available = (
        budget['unresolved_historical_liabilities'] == 0
        and budget['current_month_unknown_cost_attempts'] == 0
    )
    known_cost_total = db.query(
        func.coalesce(func.sum(ModelRun.estimated_cost_usd), 0)
    ).filter(
        ModelRun.cost_status == 'configured_estimate',
        ModelRun.estimated_cost_usd.is_not(None),
    ).scalar() or 0
    reconciled_cost_total = db.query(
        func.coalesce(func.sum(ModelRunCostReconciliation.resolved_cost_usd), 0)
    ).scalar() or 0
    usage_totals_available = db.query(ModelRun.id).filter(
        ~ModelRun.usage_status.in_(['provider_reported', 'estimated'])
    ).count() == 0
    input_token_total = db.query(func.coalesce(func.sum(ModelRun.input_tokens), 0)).scalar() or 0
    output_token_total = db.query(func.coalesce(func.sum(ModelRun.output_tokens), 0)).scalar() or 0
    now = datetime.now(timezone.utc)
    month_index = now.year * 12 + now.month - 1
    month_keys = []
    for offset in range(11, -1, -1):
        year, month = divmod(month_index - offset, 12)
        month_keys.append(f'{year:04d}-{month + 1:02d}')
    claim_dates = db.query(Claim.created_at).filter(Claim.created_at.is_not(None)).all()
    monthly_claim_counts = {month: 0 for month in month_keys}
    for (created_at,) in claim_dates:
        if created_at.tzinfo is None:
            created_at = created_at.replace(tzinfo=timezone.utc)
        month = created_at.astimezone(timezone.utc).strftime('%Y-%m')
        if month in monthly_claim_counts:
            monthly_claim_counts[month] += 1

    risk_distribution = {'low': 0, 'medium': 0, 'high': 0, 'unassessed': 0}
    claim_assessments = db.query(Claim.fraud_assessment).all()
    for (assessment,) in claim_assessments:
        level = assessment.get('level') if isinstance(assessment, dict) else None
        risk_distribution[level if level in {'low', 'medium', 'high'} else 'unassessed'] += 1

    reconciliations = {
        row.model_run_id: row.resolved_cost_usd
        for row in db.query(ModelRunCostReconciliation.model_run_id, ModelRunCostReconciliation.resolved_cost_usd)
    }
    provider_usage = {}
    for run in db.query(ModelRun).all():
        bucket = provider_usage.setdefault(run.provider, {
            'provider': run.provider,
            'run_count': 0,
            'success_count': 0,
            'known_cost_usd': 0.0,
            'cost_available': True,
            'unknown_cost_attempts': 0,
        })
        bucket['run_count'] += 1
        bucket['success_count'] += int(bool(run.success))
        if run.id in reconciliations:
            bucket['known_cost_usd'] += reconciliations[run.id]
        elif run.cost_status == 'configured_estimate' and run.estimated_cost_usd is not None:
            bucket['known_cost_usd'] += run.estimated_cost_usd
        else:
            bucket['cost_available'] = False
            bucket['unknown_cost_attempts'] += 1
    provider_usage = [
        {
            **bucket,
            'known_cost_usd': round(bucket['known_cost_usd'], 6),
            'estimated_cost_usd': round(bucket['known_cost_usd'], 6) if bucket['cost_available'] else None,
        }
        for _, bucket in sorted(provider_usage.items())
    ]
    return {
        'claims_total': sum(statuses.values()), 'claims_by_status': statuses,
        'claims_processed': sum(statuses.get(status, 0) for status in (
            'processing', 'needs_information', 'under_review', 'verified', 'approved', 'rejected'
        )),
        'pending_claims': statuses.get('draft', 0) + statuses.get('uploaded', 0) + statuses.get('needs_information', 0),
        'needs_information_claims': statuses.get('needs_information', 0), 'processing_claims': statuses.get('processing', 0),
        'under_review_claims': statuses.get('under_review', 0), 'verified_claims': statuses.get('verified', 0),
        'approved_claims': statuses.get('approved', 0), 'rejected_claims': statuses.get('rejected', 0),
        'monthly_claim_trends': [
            {'month': month, 'claims': monthly_claim_counts[month]} for month in month_keys
        ],
        'fraud_risk_distribution': risk_distribution,
        'provider_usage': provider_usage,
        'model_runs': total_runs,
        'estimated_cost_usd': round(known_cost_total + reconciled_cost_total, 6) if cost_estimate_available else None,
        'cost_estimate_available': cost_estimate_available,
        'input_tokens': input_token_total if usage_totals_available else None,
        'output_tokens': output_token_total if usage_totals_available else None,
        'usage_totals_available': usage_totals_available,
        'providers_used': sorted(x[0] for x in db.query(ModelRun.provider).distinct().all()),
        **{
            'budget_period': budget['period'],
            'current_month_budget_usd': budget['monthly_budget_usd'],
            'current_month_spend_usd': budget['current_month_spend_usd'],
            'current_month_spend_complete': budget['current_month_spend_complete'],
            'remaining_budget_usd': budget['remaining_budget_usd'],
            'unresolved_historical_liabilities': budget['unresolved_historical_liabilities'],
            'current_month_unknown_cost_attempts': budget['current_month_unknown_cost_attempts'],
        },
    }


@router.get('/activity')
def recent_activity(db: Session = Depends(get_db), limit: int = 20):
    return db.query(AuditEvent).order_by(desc(AuditEvent.created_at)).limit(max(1, min(limit, 100))).all()


@router.get('/model-runs')
def model_runs(db: Session = Depends(get_db), limit: int = 100):
    runs = db.query(ModelRun).order_by(desc(ModelRun.created_at)).limit(max(1, min(limit, 500))).all()
    return [{
        'id': run.id,
        'claim_id': run.claim_id,
        'provider': run.provider,
        'model': run.model,
        'stage': run.stage,
        'input_tokens': run.input_tokens,
        'output_tokens': run.output_tokens,
        'usage_status': run.usage_status,
        'estimated_cost_usd': (
            run.estimated_cost_usd
            if run.cost_status == 'configured_estimate' and run.estimated_cost_usd is not None
            else None
        ),
        'cost_status': run.cost_status,
        'latency_ms': run.latency_ms,
        'success': run.success,
        'error': run.error,
        'created_at': run.created_at,
        'budget_period_id': run.budget_period_id,
    } for run in runs]


@router.get('/budget/liabilities')
def get_budget_liabilities(db: Session = Depends(get_db)):
    return budget_liabilities(db)


@router.post('/model-runs/{run_id}/reconciliation', status_code=201)
def reconcile_model_run_cost(
    run_id: str,
    body: ModelRunCostReconciliationRequest,
    db: Session = Depends(get_db),
    admin: dict = Depends(require_admin),
):
    if run_id != body.model_run_id:
        raise HTTPException(status_code=400, detail='Path and body model-run IDs must match.')
    run = db.get(ModelRun, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail='Model run not found.')
    if run.cost_status == 'configured_estimate' and run.estimated_cost_usd is not None:
        raise HTTPException(status_code=409, detail='This model run already has a configured cost estimate.')
    if db.query(ModelRunCostReconciliation.id).filter_by(model_run_id=run_id).first():
        raise HTTPException(status_code=409, detail='This model run has already been reconciled.')

    reconciliation = ModelRunCostReconciliation(
        model_run_id=run_id,
        resolution=body.resolution,
        resolved_cost_usd=body.resolved_cost_usd,
        evidence_reference=body.evidence_reference.strip(),
        actor=str(admin['sub'])[:120],
    )
    try:
        db.add(reconciliation)
        db.flush()
        audit(db, 'model_run_cost_reconciled', 'budget_accounting', 'success', run.claim_id, str(admin['sub']), {
            'model_run_id': run_id,
            'reconciliation_id': reconciliation.id,
            'resolution': body.resolution,
            'resolved_cost_usd': body.resolved_cost_usd,
        }, commit=False)
        db.commit()
        db.refresh(reconciliation)
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail='This model run has already been reconciled.') from exc
    except Exception:
        db.rollback()
        raise
    return {
        'id': reconciliation.id,
        'model_run_id': reconciliation.model_run_id,
        'resolution': reconciliation.resolution,
        'resolved_cost_usd': reconciliation.resolved_cost_usd,
        'evidence_reference': reconciliation.evidence_reference,
        'actor': reconciliation.actor,
        'created_at': reconciliation.created_at,
    }


@router.get('/models')
def models():
    from app.services.llm_gateway import LLMGateway
    return {'configured_providers': [{'provider': provider, 'model': model} for provider, model in LLMGateway().available()]}
