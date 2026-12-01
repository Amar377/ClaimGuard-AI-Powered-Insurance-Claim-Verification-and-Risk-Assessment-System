from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class ModelRunCostReconciliationRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')

    model_run_id: str = Field(min_length=1, max_length=36)
    resolution: Literal['verified_cost', 'verified_no_charge']
    resolved_cost_usd: float = Field(ge=0, allow_inf_nan=False)
    evidence_reference: str = Field(min_length=1, max_length=2000)

    @field_validator('evidence_reference')
    @classmethod
    def validate_evidence_reference(cls, value):
        value = value.strip()
        if not value:
            raise ValueError('evidence_reference must not be blank.')
        return value

    @model_validator(mode='after')
    def validate_resolution_cost(self):
        if self.resolution == 'verified_cost' and self.resolved_cost_usd <= 0:
            raise ValueError('verified_cost requires a positive resolved cost.')
        if self.resolution == 'verified_no_charge' and self.resolved_cost_usd != 0:
            raise ValueError('verified_no_charge requires a zero resolved cost.')
        return self
