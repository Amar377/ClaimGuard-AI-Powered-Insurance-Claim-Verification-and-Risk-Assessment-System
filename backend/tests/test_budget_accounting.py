from datetime import datetime, timezone
import json

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.auth import require_admin
from app.core.config import settings
from app.db.session import Base, get_db
from app.main import app
from app.models.entities import (
    AuditEvent,
    ModelRun,
    ModelRunCostReconciliation,
)
from app.services.ai_budget import (
    budget_liabilities,
    budget_metrics,
    budget_spent,
    current_budget_period,
)
from app.services.claim_workflow import estimate_cost, reserve_model_run
from app.services.llm_gateway import LLMGateway


DECEMBER_START = datetime(2026, 12, 1, tzinfo=timezone.utc)


def _session():
    engine = create_engine(
        'sqlite://',
        connect_args={'check_same_thread': False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    return engine, sessionmaker(bind=engine, autoflush=False, autocommit=False)()


def test_december_period_is_idempotent_and_excludes_unresolved_november(monkeypatch):
    engine, db = _session()
    monkeypatch.setattr(settings, 'ai_monthly_budget_usd', 5.0)
    original = ModelRun(
        id='nov-openai-run',
        provider='openai',
        model='gpt-4o-mini',
        stage='extraction',
        input_tokens=0,
        output_tokens=0,
        usage_status='unavailable',
        estimated_cost_usd=0.0,
        cost_status='unavailable',
        latency_ms=0,
        success=False,
        error='RateLimitError',
        created_at=datetime(2026, 11, 30, 11, 16, tzinfo=timezone.utc),
    )
    old_event = AuditEvent(
        id='existing-audit-event',
        actor='system',
        event_type='historical_event',
        stage='test',
        status='success',
        details={'preserve': True},
    )
    db.add_all([original, old_event])
    db.commit()
    original_values = (
        original.provider, original.model, original.usage_status,
        original.estimated_cost_usd, original.cost_status, original.error,
        original.created_at,
    )

    try:
        first = current_budget_period(db, DECEMBER_START)
        second = current_budget_period(db, datetime(2026, 12, 15, tzinfo=timezone.utc))
        assert first.id == second.id == '2026-12'
        assert first.starts_at.replace(tzinfo=timezone.utc) == DECEMBER_START
        assert first.budget_usd == 5.0
        assert db.query(AuditEvent).filter_by(event_type='ai_budget_period_started').count() == 1
        assert budget_spent(db, DECEMBER_START) == 0

        metrics = budget_metrics(db, DECEMBER_START)
        assert metrics['period'] == '2026-12'
        assert metrics['monthly_budget_usd'] == 5.0
        assert metrics['current_month_spend_usd'] == 0
        assert metrics['remaining_budget_usd'] == 5.0
        assert metrics['unresolved_historical_liabilities'] == 1
        assert metrics['current_month_unknown_cost_attempts'] == 0

        liability = budget_liabilities(db, DECEMBER_START)['historical'][0]
        assert liability['id'] == 'nov-openai-run'
        assert liability['estimated_cost_usd'] is None
        assert liability['cost_status'] == 'unavailable'
        assert liability['usage_status'] == 'unavailable'
        db.refresh(original)
        assert (
            original.provider, original.model, original.usage_status,
            original.estimated_cost_usd, original.cost_status, original.error,
            original.created_at,
        ) == original_values
        db.refresh(old_event)
        assert old_event.details == {'preserve': True}
        assert old_event.event_type == 'historical_event'
    finally:
        db.close()
        engine.dispose()


def test_unknown_current_month_attempt_blocks_and_hides_remaining_budget(monkeypatch):
    engine, db = _session()
    monkeypatch.setattr(settings, 'ai_monthly_budget_usd', 5.0)
    try:
        period = current_budget_period(db, DECEMBER_START)
        db.add(ModelRun(
            id='dec-unknown-run',
            provider='groq',
            model='active-model',
            stage='extraction',
            input_tokens=0,
            output_tokens=0,
            usage_status='unavailable',
            estimated_cost_usd=None,
            cost_status='unavailable',
            success=False,
            error='ProviderError',
            created_at=datetime(2026, 12, 1, 0, 1, tzinfo=timezone.utc),
            budget_period_id=period.id,
        ))
        db.commit()

        with pytest.raises(ValueError, match='current-month billable model attempts have unknown costs'):
            budget_spent(db, DECEMBER_START)
        metrics = budget_metrics(db, DECEMBER_START)
        assert metrics['current_month_unknown_cost_attempts'] == 1
        assert metrics['current_month_spend_usd'] is None
        assert metrics['remaining_budget_usd'] is None
        run = budget_liabilities(db, DECEMBER_START)['current_month_unknown'][0]
        assert run['estimated_cost_usd'] is None
        assert run['cost_status'] == 'unavailable'
    finally:
        db.close()
        engine.dispose()


def test_configured_month_spend_blocks_reservation_over_budget(monkeypatch):
    engine, db = _session()
    monkeypatch.setattr(settings, 'ai_monthly_budget_usd', 0.01)
    monkeypatch.setattr(settings, 'ai_cost_rates_json', json.dumps({
        'groq': {'model': 'active-model', 'input_per_million_usd': 1_000_000, 'output_per_million_usd': 0},
    }))
    try:
        period = current_budget_period(db, DECEMBER_START)
        period.budget_usd = 0.01
        db.add(ModelRun(
            id='dec-budget-run',
            provider='groq',
            model='active-model',
            stage='extraction',
            input_tokens=1,
            output_tokens=0,
            usage_status='provider_reported',
            estimated_cost_usd=0.01,
            cost_status='configured_estimate',
            success=True,
            error='',
            created_at=datetime(2026, 12, 1, 0, 1, tzinfo=timezone.utc),
            budget_period_id=period.id,
        ))
        db.commit()
        with pytest.raises(ValueError, match='Monthly AI budget would be exceeded'):
            reserve_model_run(db, 1, 'extraction', 'groq', 'active-model', 1, 0)
        assert db.query(ModelRun).count() == 1
    finally:
        db.close()
        engine.dispose()


def test_active_provider_order_excludes_openai(monkeypatch):
    monkeypatch.setattr(settings, 'groq_api_key', 'test-groq')
    monkeypatch.setattr(settings, 'gemini_api_key', 'test-gemini')
    monkeypatch.setattr(settings, 'openrouter_api_key', 'test-openrouter')
    monkeypatch.setattr(settings, 'groq_model', 'groq-model')
    monkeypatch.setattr(settings, 'gemini_model', 'gemini-model')
    monkeypatch.setattr(settings, 'openrouter_model', 'router-model')
    assert LLMGateway().available() == [
        ('groq', 'groq-model'),
        ('gemini', 'gemini-model'),
        ('openrouter', 'router-model'),
    ]


def test_active_provider_rates_require_exact_provider_and_model_match(monkeypatch):
    models = {'groq': 'groq-model', 'gemini': 'gemini-model', 'openrouter': 'router-model'}
    rates = {
        provider: {'model': model, 'input_per_million_usd': 2, 'output_per_million_usd': 3}
        for provider, model in models.items()
    }
    monkeypatch.setattr(settings, 'ai_cost_rates_json', json.dumps(rates))
    for provider, model in models.items():
        assert estimate_cost(provider, 1_000_000, 1_000_000, model) == 5
        assert estimate_cost(provider, 1_000_000, 1_000_000, 'wrong-model') is None


def test_unknown_cost_api_values_are_null_and_liabilities_are_separate(monkeypatch):
    engine, db = _session()
    monkeypatch.setattr(settings, 'ai_monthly_budget_usd', 5.0)
    db.add(ModelRun(
        id='nov-api-liability',
        provider='openai',
        model='gpt-4o-mini',
        stage='extraction',
        input_tokens=0,
        output_tokens=0,
        usage_status='unavailable',
        estimated_cost_usd=0.0,
        cost_status='unavailable',
        success=False,
        error='RateLimitError',
        created_at=datetime(2026, 11, 30, 11, 16, tzinfo=timezone.utc),
    ))
    db.commit()

    def override_get_db():
        yield db

    app.dependency_overrides[get_db] = override_get_db
    try:
        client = TestClient(app)
        run = client.get('/api/model-runs').json()[0]
        assert run['estimated_cost_usd'] is None
        metrics = client.get('/api/metrics').json()
        assert metrics['cost_estimate_available'] is False
        assert metrics['estimated_cost_usd'] is None
        assert metrics['usage_totals_available'] is False
        assert metrics['input_tokens'] is None
        assert metrics['current_month_budget_usd'] == 5.0
        assert metrics['current_month_spend_usd'] == 0
        assert metrics['unresolved_historical_liabilities'] == 1
        assert metrics['current_month_unknown_cost_attempts'] == 0
        liabilities = client.get('/api/budget/liabilities').json()
        assert liabilities['historical'][0]['estimated_cost_usd'] is None
    finally:
        app.dependency_overrides.clear()
        db.close()
        engine.dispose()


def test_reconciliation_is_separate_and_does_not_rewrite_original_run(monkeypatch):
    engine, db = _session()
    original = ModelRun(
        id='nov-openai-reconcile',
        provider='openai',
        model='gpt-4o-mini',
        stage='extraction',
        input_tokens=0,
        output_tokens=0,
        usage_status='unavailable',
        estimated_cost_usd=0.0,
        cost_status='unavailable',
        success=False,
        error='RateLimitError',
        created_at=datetime(2026, 11, 30, 11, 16, tzinfo=timezone.utc),
    )
    db.add(original)
    db.commit()
    original_values = (original.usage_status, original.estimated_cost_usd, original.cost_status, original.error)

    def override_get_db():
        yield db

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[require_admin] = lambda: {'sub': 'budget-admin', 'role': 'admin'}
    try:
        client = TestClient(app)
        response = client.post('/api/model-runs/nov-openai-reconcile/reconciliation', json={
            'model_run_id': 'nov-openai-reconcile',
            'resolution': 'verified_cost',
            'resolved_cost_usd': 0.0025,
            'evidence_reference': 'provider invoice line 2026-11-30',
        })
        assert response.status_code == 201, response.text
        db.refresh(original)
        assert (original.usage_status, original.estimated_cost_usd, original.cost_status, original.error) == original_values
        reconciliation = db.query(ModelRunCostReconciliation).one()
        assert reconciliation.model_run_id == original.id
        assert reconciliation.resolved_cost_usd == 0.0025
        assert db.query(AuditEvent).filter_by(event_type='model_run_cost_reconciled').count() == 1
        assert db.query(ModelRunCostReconciliation).count() == 1
        assert budget_liabilities(db, DECEMBER_START)['historical'] == []
    finally:
        app.dependency_overrides.clear()
        db.close()
        engine.dispose()
