from typing import Literal

from pydantic import BaseModel, Field


DocumentType = Literal[
    'claim_form',
    'insurance_policy',
    'incident_report',
    'fire_brigade_report',
    'police_report',
    'damage_assessment',
    'repair_estimate',
    'purchase_invoice',
    'medical_report',
    'identity_document',
    'photograph_or_image',
    'other',
    'unknown',
]


class DocumentClassification(BaseModel):
    document_type: DocumentType
    confidence: float = Field(ge=0, le=1)
    reason: str = Field(min_length=1, max_length=300)
