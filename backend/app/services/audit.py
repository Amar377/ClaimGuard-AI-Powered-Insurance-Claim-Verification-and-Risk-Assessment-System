from sqlalchemy.orm import Session
from app.models.entities import AuditEvent
def audit(db: Session, event_type: str, stage: str, status: str='success', claim_id: str|None=None, actor: str='claims-operator', details: dict|None=None, commit: bool=True):
    # The legacy audit table stores claim references as VARCHAR even though claims use integer IDs.
    db.add(AuditEvent(claim_id=str(claim_id) if claim_id is not None else None, actor=actor[:120], event_type=event_type[:100], stage=stage[:100], status=status[:40], details=details or {}))
    if commit:
        db.commit()
