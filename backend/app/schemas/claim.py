from pydantic import BaseModel, Field, ConfigDict, field_validator
from datetime import date
from typing import Any, Literal
class ClaimCreate(BaseModel):
    model_config=ConfigDict(extra='forbid')
    claimant_name: str | None = Field(default=None, min_length=2, max_length=160)
    policy_number: str | None = Field(default=None, min_length=3, max_length=80)
    incident_date: str | None = None
    claim_amount: float | None = Field(default=None, gt=0, le=100000000)
    incident_description: str = Field(default='', max_length=10000)
    @field_validator('incident_date')
    @classmethod
    def validate_incident_date(cls, value):
        if value is not None:
            try: date.fromisoformat(value)
            except ValueError as exc: raise ValueError('incident_date must use YYYY-MM-DD format') from exc
        return value
class ClaimUpdate(BaseModel):
    model_config=ConfigDict(extra='forbid')
    claimant_name: str | None = Field(default=None, min_length=2, max_length=160)
    policy_number: str | None = Field(default=None, min_length=3, max_length=80)
    incident_date: str | None = None
    claim_amount: float | None = Field(default=None, gt=0, le=100000000)
    incident_description: str | None = Field(default=None, max_length=10000)
    @field_validator('incident_date')
    @classmethod
    def validate_incident_date(cls, value):
        if value is not None:
            try: date.fromisoformat(value)
            except ValueError as exc: raise ValueError('incident_date must use YYYY-MM-DD format') from exc
        return value
class ClaimOut(BaseModel):
    model_config=ConfigDict(from_attributes=True)
    id: int; claimant_name: str|None; policy_number: str|None; incident_date: str|None; claim_amount: float|None
    incident_description: str; status: str; decision: str; extracted_data: dict; verification: dict; issues: list
    issue_history: list[dict[str, Any]] = Field(default_factory=list)
    policy_validation: dict | None = None
    fraud_assessment: dict | None = None
    final_recommendation: dict | None = None

class IssueResolutionRequest(BaseModel):
    model_config=ConfigDict(extra='forbid')
    issue: str = Field(min_length=1, max_length=4000)
    resolution_note: str = Field(min_length=3, max_length=4000)
    resolution_basis: str | None = Field(default=None, max_length=4000)

    @field_validator('issue', 'resolution_note', 'resolution_basis')
    @classmethod
    def trim_issue_resolution_text(cls, value):
        return value.strip() if value is not None else value
class FieldEvidence(BaseModel):
    quote: str = ''
    document_id: int | None = None
    filename: str | None = None
    page_number: int | None = Field(default=None, ge=1)
    verified: bool = False

    @field_validator('quote', mode='before')
    @classmethod
    def normalize_quote(cls, value):
        # Providers sometimes emit null or numeric placeholders for unavailable quotes.
        # Preserve the field shape; downstream provenance checks will reject empty evidence.
        if value is None:
            return ''
        if isinstance(value, str):
            return value
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return str(value)
        return ''
class ExtractedClaim(BaseModel):
    claimant_name: str | None = None
    policy_number: str | None = None
    incident_date: str | None = None
    claim_amount: float | None = Field(default=None, ge=0)
    incident_description: str | None = None
    missing_fields: list[str] = Field(default_factory=list)
    evidence: dict[str,str] = Field(default_factory=dict)
    field_evidence: dict[str, FieldEvidence] = Field(default_factory=dict)
    unverified_evidence_fields: list[str] = Field(default_factory=list)
    confidence: float = Field(default=0.0, ge=0, le=1)
    unsupported_fields: list[str] = Field(default_factory=list)
class VerifyResult(BaseModel):
    agrees: bool = False
    verified_fields: list[str] = Field(default_factory=list)
    unverified_fields: list[str] = Field(default_factory=list)
    contradictions: list[dict[str,Any]] = Field(default_factory=list)
    conflicts: list[dict[str,Any]] = Field(default_factory=list)
    missing_evidence: list[str] = Field(default_factory=list)
    source_references: list[dict[str,Any]] = Field(default_factory=list)
    overall_status: Literal['verified', 'needs_review', 'insufficient_evidence'] = 'needs_review'
    notes: str = ''

class ReviewDecision(BaseModel):
    model_config=ConfigDict(extra='forbid')
    action: str
    confirm: bool = False
    policy_basis: str | None = Field(default=None, max_length=2000)
    notes: str | None = Field(default=None, max_length=4000)

class EvaluationRecord(BaseModel):
    model_config=ConfigDict(extra='forbid')
    status: str
    input: str = Field(default='', max_length=10000)
    expected: str = Field(default='', max_length=5000)
    actual: str = Field(default='', max_length=5000)
    evidence: str = Field(default='', max_length=10000)
