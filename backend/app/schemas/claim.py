from pydantic import BaseModel, Field, ConfigDict, field_validator
from datetime import date
from typing import Any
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
    policy_validation: dict | None = None
    fraud_assessment: dict | None = None
    final_recommendation: dict | None = None
class ExtractedClaim(BaseModel):
    claimant_name: str | None = None
    policy_number: str | None = None
    incident_date: str | None = None
    claim_amount: float | None = Field(default=None, ge=0)
    incident_description: str | None = None
    missing_fields: list[str] = Field(default_factory=list)
    evidence: dict[str,str] = Field(default_factory=dict)
    confidence: float = Field(default=0.0, ge=0, le=1)
    unsupported_fields: list[str] = Field(default_factory=list)
class VerifyResult(BaseModel):
    agrees: bool
    conflicts: list[dict[str,Any]] = Field(default_factory=list)
    missing_evidence: list[str] = Field(default_factory=list)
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
