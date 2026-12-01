from datetime import datetime, timezone
import math

from sqlalchemy import func, or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.entities import (
    AIBudgetPeriod,
    AuditEvent,
    ModelRun,
    ModelRunCostReconciliation,
)


def _period_bounds(now: datetime | None = None) -> tuple[str, datetime, datetime]:
    moment = now or datetime.now(timezone.utc)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    moment = moment.astimezone(timezone.utc)
    start = datetime(moment.year, moment.month, 1, tzinfo=timezone.utc)
    if moment.month == 12:
        end = datetime(moment.year + 1, 1, 1, tzinfo=timezone.utc)
    else:
        end = datetime(moment.year, moment.month + 1, 1, tzinfo=timezone.utc)
    return start.strftime('%Y-%m'), start, end


def current_budget_period(db: Session, now: datetime | None = None, *, lock: bool = False) -> AIBudgetPeriod:
    period_id, starts_at, ends_at = _period_bounds(now)
    query = db.query(AIBudgetPeriod).filter(AIBudgetPeriod.id == period_id)
    if lock:
        query = query.with_for_update()
    period = query.first()
    if period is not None:
        return period

    budget = float(settings.ai_monthly_budget_usd)
    if not math.isfinite(budget) or budget < 0:
        raise ValueError('AI_MONTHLY_BUDGET_USD must be positive; budget enforcement cannot be disabled.')

    period = AIBudgetPeriod(
        id=period_id,
        starts_at=starts_at,
        ends_at=ends_at,
        budget_usd=budget,
    )
    db.add(period)
    db.add(AuditEvent(
        actor='system',
        event_type='ai_budget_period_started',
        stage='budget_accounting',
        status='success',
        details={'period': period_id, 'budget_usd': budget, 'timezone': 'UTC'},
    ))
    try:
        db.commit()
        db.refresh(period)
        return period
    except IntegrityError:
        db.rollback()
        period = db.query(AIBudgetPeriod).filter(AIBudgetPeriod.id == period_id).first()
        if period is None:
            raise
        return period


def _unknown_cost_query(db: Session):
    reconciled_run_ids = db.query(ModelRunCostReconciliation.model_run_id)
    return db.query(ModelRun).filter(
        ModelRun.provider != 'ollama',
        or_(
            ModelRun.cost_status != 'configured_estimate',
            ModelRun.estimated_cost_usd.is_(None),
        ),
        ~ModelRun.id.in_(reconciled_run_ids),
    )


def current_month_unknown_runs(
    db: Session,
    period: AIBudgetPeriod,
    *,
    limit: int | None = None,
) -> list[ModelRun]:
    query = _unknown_cost_query(db).filter(
        ModelRun.created_at >= period.starts_at,
        ModelRun.created_at < period.ends_at,
    ).order_by(ModelRun.created_at, ModelRun.id)
    if limit is not None:
        query = query.limit(limit)
    return query.all()


def unresolved_historical_runs(
    db: Session,
    period: AIBudgetPeriod,
    *,
    limit: int | None = None,
) -> list[ModelRun]:
    query = _unknown_cost_query(db).filter(
        ModelRun.created_at < period.starts_at,
    ).order_by(ModelRun.created_at, ModelRun.id)
    if limit is not None:
        query = query.limit(limit)
    return query.all()


def period_spend(db: Session, period: AIBudgetPeriod) -> float:
    configured_estimates = db.query(
        func.coalesce(func.sum(ModelRun.estimated_cost_usd), 0)
    ).filter(
        ModelRun.budget_period_id == period.id,
        ModelRun.cost_status == 'configured_estimate',
        ModelRun.estimated_cost_usd.is_not(None),
    ).scalar() or 0
    reconciled_costs = db.query(
        func.coalesce(func.sum(ModelRunCostReconciliation.resolved_cost_usd), 0)
    ).join(
        ModelRun, ModelRun.id == ModelRunCostReconciliation.model_run_id
    ).filter(
        ModelRun.budget_period_id == period.id,
    ).scalar() or 0
    return float(configured_estimates) + float(reconciled_costs)


def budget_spent(db: Session, now: datetime | None = None) -> float:
    period = current_budget_period(db, now)
    unknown_attempts = current_month_unknown_runs(db, period)
    if unknown_attempts:
        unknown_models = ', '.join(sorted({f'{run.provider}/{run.model}' for run in unknown_attempts}))
        raise ValueError(
            f'Monthly AI budget cannot be enforced because {len(unknown_attempts)} current-month '
            f'billable model attempts have unknown costs ({unknown_models}); reconcile them before sending '
            'any provider request.'
        )
    return period_spend(db, period)


def budget_metrics(db: Session, now: datetime | None = None) -> dict:
    period = current_budget_period(db, now)
    spend = period_spend(db, period)
    unknown_current = current_month_unknown_runs(db, period)
    historical = unresolved_historical_runs(db, period)
    return {
        'period': period.id,
        'period_starts_at': period.starts_at,
        'period_ends_at': period.ends_at,
        'monthly_budget_usd': period.budget_usd,
        'current_month_spend_usd': spend if not unknown_current else None,
        'current_month_spend_complete': not unknown_current,
        'remaining_budget_usd': max(0.0, period.budget_usd - spend) if not unknown_current else None,
        'unresolved_historical_liabilities': len(historical),
        'current_month_unknown_cost_attempts': len(unknown_current),
    }


def serialize_model_run_cost(run: ModelRun) -> dict:
    return {
        'id': run.id,
        'provider': run.provider,
        'model': run.model,
        'stage': run.stage,
        'created_at': run.created_at,
        'usage_status': run.usage_status,
        'cost_status': run.cost_status,
        'estimated_cost_usd': (
            run.estimated_cost_usd
            if run.cost_status == 'configured_estimate' and run.estimated_cost_usd is not None
            else None
        ),
        'error': run.error,
        'success': run.success,
    }


def budget_liabilities(db: Session, now: datetime | None = None) -> dict:
    period = current_budget_period(db, now)
    historical = unresolved_historical_runs(db, period, limit=500)
    current = current_month_unknown_runs(db, period, limit=500)
    reconciliations = db.query(ModelRunCostReconciliation).order_by(
        ModelRunCostReconciliation.created_at.desc()
    ).limit(500).all()
    return {
        'historical': [serialize_model_run_cost(run) for run in historical],
        'current_month_unknown': [serialize_model_run_cost(run) for run in current],
        'reconciliations': [{
            'id': item.id,
            'model_run_id': item.model_run_id,
            'resolution': item.resolution,
            'resolved_cost_usd': item.resolved_cost_usd,
            'evidence_reference': item.evidence_reference,
            'actor': item.actor,
            'created_at': item.created_at,
        } for item in reconciliations],
    }
