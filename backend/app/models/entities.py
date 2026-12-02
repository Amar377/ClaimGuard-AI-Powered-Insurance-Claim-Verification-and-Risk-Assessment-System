from sqlalchemy import String, Text, DateTime, Date, Float, Integer, ForeignKey, Boolean, JSON, Index, CheckConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.sql import func
from app.db.session import Base
import uuid

def uid(): return str(uuid.uuid4())
class Claim(Base):
    __tablename__='claims'
    # Existing installations use a SERIAL integer key; keep it to preserve all records.
    id: Mapped[int]=mapped_column(Integer, primary_key=True, autoincrement=True)
    claimant_name: Mapped[str|None]=mapped_column(String(160), nullable=True, index=True)
    policy_number: Mapped[str|None]=mapped_column(String(80), nullable=True, index=True)
    claim_type: Mapped[str]=mapped_column(String(50), default='General')
    incident_date: Mapped[str|None]=mapped_column(String(30), nullable=True)
    claim_amount: Mapped[float|None]=mapped_column("claimed_amount", Float, nullable=True)
    incident_description: Mapped[str]=mapped_column('description', Text, default='')
    status: Mapped[str]=mapped_column(String(40), default='draft', index=True)
    decision: Mapped[str]=mapped_column(String(40), default='pending')
    extracted_data: Mapped[dict]=mapped_column(JSON, default=dict)
    verification: Mapped[dict]=mapped_column(JSON, default=dict)
    issues: Mapped[list]=mapped_column(JSON, default=list)
    issue_history: Mapped[list]=mapped_column(
        JSON, nullable=False, default=list, server_default='[]'
    )
    policy_validation: Mapped[dict|None]=mapped_column(JSON, nullable=True)
    fraud_assessment: Mapped[dict|None]=mapped_column(JSON, nullable=True)
    final_recommendation: Mapped[dict|None]=mapped_column(JSON, nullable=True)
    created_at: Mapped[object]=mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[object]=mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())
    documents: Mapped[list['ClaimDocument']]=relationship(back_populates='claim', cascade='all, delete-orphan')
class ClaimDocument(Base):
    __tablename__='claim_documents'
    __table_args__ = (
        Index('uq_claim_documents_claim_sha256', 'claim_id', 'sha256', unique=True),
        CheckConstraint(
            "document_type IN ('claim_form', 'insurance_policy', 'incident_report', "
            "'fire_brigade_report', 'police_report', 'damage_assessment', 'repair_estimate', "
            "'purchase_invoice', 'medical_report', 'identity_document', 'photograph_or_image', "
            "'other', 'unknown')",
            name='ck_claim_documents_document_type',
        ),
        CheckConstraint(
            "classification_status IN ('classified', 'uncertain', 'failed', 'unavailable', 'unclassified')",
            name='ck_claim_documents_classification_status',
        ),
        CheckConstraint(
            'classification_confidence IS NULL OR '
            '(classification_confidence >= 0 AND classification_confidence <= 1)',
            name='ck_claim_documents_classification_confidence',
        ),
    )
    id: Mapped[int]=mapped_column(Integer, primary_key=True, autoincrement=True)
    claim_id: Mapped[int]=mapped_column(ForeignKey('claims.id', ondelete='CASCADE'), index=True)
    filename: Mapped[str]=mapped_column('original_filename', String(255))
    content_type: Mapped[str]=mapped_column(String(120))
    storage_path: Mapped[str]=mapped_column('stored_filename', String(255))
    size_bytes: Mapped[int]=mapped_column(Integer, default=0)
    extracted_text: Mapped[str]=mapped_column(Text, default='')
    sha256: Mapped[str|None]=mapped_column(String(64), nullable=True, index=True)
    extraction_status: Mapped[str]=mapped_column(String(40), default='pending')
    extraction_error: Mapped[str]=mapped_column(Text, default='')
    document_type: Mapped[str]=mapped_column(
        String(40), nullable=False, default='unknown', server_default='unknown'
    )
    classification_confidence: Mapped[float|None]=mapped_column(Float, nullable=True)
    classification_reason: Mapped[str]=mapped_column(
        Text, nullable=False, default='', server_default=''
    )
    classification_status: Mapped[str]=mapped_column(
        String(30), nullable=False, default='unclassified', server_default='unclassified'
    )
    created_at: Mapped[object]=mapped_column('uploaded_at', DateTime(timezone=True), server_default=func.now())
    claim: Mapped['Claim']=relationship(back_populates='documents')

class InsurancePolicy(Base):
    __tablename__='insurance_policies'
    __table_args__ = (
        Index('ix_insurance_policies_policy_number_key', 'policy_number_key', unique=True),
        CheckConstraint('deductible_inr >= 0', name='ck_insurance_policies_nonnegative_deductible'),
        CheckConstraint('coverage_limit_inr > 0', name='ck_insurance_policies_positive_coverage_limit'),
        CheckConstraint('effective_date <= expiry_date', name='ck_insurance_policies_valid_date_range'),
    )
    policy_number: Mapped[str]=mapped_column(String(80), primary_key=True)
    policy_number_key: Mapped[str]=mapped_column(String(80), nullable=False)
    holder_name: Mapped[str]=mapped_column(String(160), nullable=False)
    vehicle_registration: Mapped[str]=mapped_column(String(40), nullable=False)
    vehicle_make: Mapped[str]=mapped_column(String(80), nullable=False)
    coverage_type: Mapped[str]=mapped_column(String(80), nullable=False)
    effective_date: Mapped[object]=mapped_column(Date, nullable=False)
    expiry_date: Mapped[object]=mapped_column(Date, nullable=False)
    covered_perils: Mapped[list]=mapped_column(JSON, nullable=False)
    exclusions: Mapped[list]=mapped_column(JSON, nullable=False)
    deductible_inr: Mapped[float]=mapped_column(Float, nullable=False)
    coverage_limit_inr: Mapped[float]=mapped_column(Float, nullable=False)
    is_demo: Mapped[bool]=mapped_column(Boolean, nullable=False, default=True)
    source_label: Mapped[str]=mapped_column(String(120), nullable=False, default='synthetic demo only')
    created_at: Mapped[object]=mapped_column(DateTime(timezone=True), server_default=func.now())

class AuditEvent(Base):
    __tablename__='audit_events'
    id: Mapped[str]=mapped_column(String(36), primary_key=True, default=uid)
    claim_id: Mapped[str|None]=mapped_column(String(36), nullable=True, index=True)
    actor: Mapped[str]=mapped_column(String(120), default='system')
    event_type: Mapped[str]=mapped_column(String(100), index=True)
    stage: Mapped[str]=mapped_column(String(100), default='')
    status: Mapped[str]=mapped_column(String(40), default='success')
    details: Mapped[dict]=mapped_column(JSON, default=dict)
    created_at: Mapped[object]=mapped_column(DateTime(timezone=True), server_default=func.now())
class AIProviderConfiguration(Base):
    __tablename__ = 'ai_provider_configuration'
    __table_args__ = (
        CheckConstraint('id = 1', name='ck_ai_provider_configuration_singleton'),
        CheckConstraint(
            "(provider = 'groq' AND model = 'openai/gpt-oss-120b') OR "
            "(provider = 'gemini' AND model = 'gemini-3.5-flash-lite') OR "
            "(provider = 'openrouter' AND model = 'openai/gpt-oss-120b')",
            name='ck_ai_provider_configuration_supported_model',
        ),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    provider: Mapped[str] = mapped_column(String(40), nullable=False, default='groq')
    model: Mapped[str] = mapped_column(String(120), nullable=False, default='openai/gpt-oss-120b')
    routing_mode: Mapped[str] = mapped_column(String(20), nullable=False, default='automatic')
    updated_at: Mapped[object] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())
    updated_by: Mapped[str] = mapped_column(String(120), nullable=False, default='system')


class ModelRun(Base):
    __tablename__='model_runs'
    id: Mapped[str]=mapped_column(String(36), primary_key=True, default=uid)
    claim_id: Mapped[str|None]=mapped_column(String(36), nullable=True, index=True)
    analysis_session_id: Mapped[str|None]=mapped_column(String(36), nullable=True, index=True)
    provider: Mapped[str]=mapped_column(String(40))
    model: Mapped[str]=mapped_column(String(120))
    stage: Mapped[str]=mapped_column(String(80))
    input_tokens: Mapped[int]=mapped_column(Integer, default=0)
    output_tokens: Mapped[int]=mapped_column(Integer, default=0)
    usage_status: Mapped[str]=mapped_column(String(40), default='unknown')
    estimated_cost_usd: Mapped[float|None]=mapped_column(Float, nullable=True, default=None)
    cost_status: Mapped[str]=mapped_column(String(40), default='estimate_unverified')
    latency_ms: Mapped[int]=mapped_column(Integer, default=0)
    success: Mapped[bool]=mapped_column(Boolean, default=True)
    error: Mapped[str]=mapped_column(Text, default='')
    created_at: Mapped[object]=mapped_column(DateTime(timezone=True), server_default=func.now())
    budget_period_id: Mapped[str|None]=mapped_column(ForeignKey('ai_budget_periods.id'), nullable=True, index=True)

class AIBudgetPeriod(Base):
    __tablename__='ai_budget_periods'
    id: Mapped[str]=mapped_column(String(7), primary_key=True)
    starts_at: Mapped[object]=mapped_column(DateTime(timezone=True), nullable=False)
    ends_at: Mapped[object]=mapped_column(DateTime(timezone=True), nullable=False)
    budget_usd: Mapped[float]=mapped_column(Float, nullable=False)
    created_at: Mapped[object]=mapped_column(DateTime(timezone=True), server_default=func.now())

class ModelRunCostReconciliation(Base):
    __tablename__='model_run_cost_reconciliations'
    __table_args__ = (
        CheckConstraint(
            "(resolution = 'verified_cost' AND resolved_cost_usd > 0) OR "
            "(resolution = 'verified_no_charge' AND resolved_cost_usd = 0)",
            name='ck_model_run_reconciliation_resolution_cost',
        ),
    )
    id: Mapped[str]=mapped_column(String(36), primary_key=True, default=uid)
    model_run_id: Mapped[str]=mapped_column(ForeignKey('model_runs.id', ondelete='RESTRICT'), unique=True, nullable=False)
    resolution: Mapped[str]=mapped_column(String(30), nullable=False)
    resolved_cost_usd: Mapped[float]=mapped_column(Float, nullable=False)
    evidence_reference: Mapped[str]=mapped_column(Text, nullable=False)
    actor: Mapped[str]=mapped_column(String(120), nullable=False)
    created_at: Mapped[object]=mapped_column(DateTime(timezone=True), server_default=func.now())
