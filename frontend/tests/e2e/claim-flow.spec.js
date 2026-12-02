import { test, expect } from '@playwright/test';

test('creates a claim from documents, uploads them, and starts analysis automatically', async ({ page }) => {
  let claim = null;
  let documents = [];
  let delayNextClaimsGet = false;
  const submissionOrder = [];
  const auditEvents = Array.from({ length: 7 }, (_, index) => ({
    id: `audit-${index + 1}`,
    claim_id: '41',
    event_type: index === 0 ? 'claim_analysis_completed' : 'document_uploaded',
    stage: index === 0 ? 'orchestration' : 'preprocessing',
    actor: 'browser-test-reviewer',
    status: 'success',
    created_at: new Date(Date.now() - index * 60000).toISOString(),
  }));
  const modelRun = {
    id: 'browser-run-1', claim_id: '41', provider: 'groq',
    analysis_session_id: 'browser-session-1',
    model: 'openai/gpt-oss-120b', stage: 'extraction',
    input_tokens: 120, output_tokens: 35, usage_status: 'provider_reported',
    estimated_cost_usd: 0.000123, cost_usd: 0.000123,
    cost_source: 'estimate', cost_label: 'Estimated API cost',
    cost_status: 'configured_estimate', latency_ms: 80, success: true,
    execution_status: 'success', error: '',
    created_at: new Date().toISOString(),
  };
  const failedModelRun = {
    id: 'browser-run-2', claim_id: '41', provider: 'gemini',
    analysis_session_id: 'browser-session-1',
    model: 'gemini-3.5-flash-lite', stage: 'verification',
    input_tokens: 90, output_tokens: 0, usage_status: 'estimated',
    estimated_cost_usd: 0.00001, cost_usd: 0.00001,
    cost_source: 'estimate', cost_label: 'Estimated API cost',
    cost_status: 'configured_estimate', latency_ms: 40, success: false,
    execution_status: 'failed', error: 'ProviderTimeout',
    created_at: new Date().toISOString(),
  };
  const secondSessionRun = {
    id: 'browser-run-3', claim_id: '41', provider: 'openrouter',
    analysis_session_id: 'browser-session-2',
    model: 'openai/gpt-oss-120b', stage: 'extraction',
    input_tokens: 110, output_tokens: 30, usage_status: 'provider_reported',
    estimated_cost_usd: 0.0002, cost_usd: 0.0002,
    cost_source: 'estimate', cost_label: 'Estimated API cost',
    cost_status: 'configured_estimate', latency_ms: 70, success: true,
    execution_status: 'success', error: '',
    created_at: new Date(Date.now() + 1000).toISOString(),
  };
  const claimUsage = {
    claim_id: '41',
    executions: [modelRun, failedModelRun, secondSessionRun],
    stages: {
      extraction: { execution_count: 2, cost_complete: true, total_cost_usd: 0.000323, known_cost_subtotal_usd: 0.000323, unknown_cost_attempts: 0 },
      verification: { execution_count: 1, cost_complete: true, total_cost_usd: 0.00001, known_cost_subtotal_usd: 0.00001, unknown_cost_attempts: 0 },
    },
    analysis_total: { execution_count: 3, cost_complete: true, total_cost_usd: 0.000333, known_cost_subtotal_usd: 0.000333, unknown_cost_attempts: 0 },
    analysis_sessions: [
      {
        analysis_session_id: 'browser-session-1',
        started_at: modelRun.created_at,
        executions: [modelRun, failedModelRun],
        stages: {
          extraction: { execution_count: 1, cost_complete: true, total_cost_usd: 0.000123, known_cost_subtotal_usd: 0.000123, unknown_cost_attempts: 0 },
          verification: { execution_count: 1, cost_complete: true, total_cost_usd: 0.00001, known_cost_subtotal_usd: 0.00001, unknown_cost_attempts: 0 },
        },
        analysis_total: { execution_count: 2, cost_complete: true, total_cost_usd: 0.000133, known_cost_subtotal_usd: 0.000133, unknown_cost_attempts: 0 },
      },
      {
        analysis_session_id: 'browser-session-2',
        started_at: secondSessionRun.created_at,
        executions: [secondSessionRun],
        stages: {
          extraction: { execution_count: 1, cost_complete: true, total_cost_usd: 0.0002, known_cost_subtotal_usd: 0.0002, unknown_cost_attempts: 0 },
          verification: { execution_count: 0, cost_complete: true, total_cost_usd: 0, known_cost_subtotal_usd: 0, unknown_cost_attempts: 0 },
        },
        analysis_total: { execution_count: 1, cost_complete: true, total_cost_usd: 0.0002, known_cost_subtotal_usd: 0.0002, unknown_cost_attempts: 0 },
      },
    ],
  };
  const pageErrors = [];
  page.on('pageerror', (error) => pageErrors.push(error.message));

  await page.route('**/api/**', async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    const path = url.pathname;
    const method = request.method();
    const fulfill = (body, status = 200) => route.fulfill({ status, contentType: 'application/json', body: JSON.stringify(body) });

    if (path === '/api/auth/status') return fulfill({ enabled: false, mode: 'local-development-only' });
    if (path === '/api/claims' && method === 'POST') {
      const body = await request.postDataJSON();
      submissionOrder.push('create');
      claim = { id: 41, ...body, status: 'draft', decision: 'pending', extracted_data: {}, verification: {}, issues: [] };
      return fulfill(claim, 201);
    }
    if (path === '/api/claims' && method === 'GET') {
      if (delayNextClaimsGet) {
        delayNextClaimsGet = false;
        await new Promise((resolve) => setTimeout(resolve, 300));
      }
      return fulfill(claim ? [claim] : []);
    }
    if (path === '/api/metrics') return fulfill({
      claims_total: claim ? 1 : 0, claims_processed: claim ? 1 : 0, pending_claims: claim ? 1 : 0,
      needs_information_claims: 0, processing_claims: 0, under_review_claims: 0,
      verified_claims: claim?.status === 'verified' ? 1 : 0,
      approved_claims: 0, rejected_claims: 0, model_runs: 0, input_tokens: 0, output_tokens: 0,
      providers_used: [], cost_estimate_available: true, estimated_cost_usd: 0,
      budget_period: '2026-12', current_month_budget_usd: 10,
      current_month_spend_usd: 1.25, current_month_spend_complete: true,
      remaining_budget_usd: 8.75, unresolved_historical_liabilities: 0,
      current_month_unknown_cost_attempts: 0,
      monthly_claim_trends: [{ month: '2026-12', claims: claim ? 1 : 0 }],
      fraud_risk_distribution: { low: 0, medium: 0, high: 0, unassessed: claim ? 1 : 0 },
      provider_usage: [
        { provider: 'groq', run_count: 3, success_count: 3, cost_available: true, known_cost_usd: 0.003, estimated_cost_usd: 0.003, unknown_cost_attempts: 0 },
        { provider: 'gemini', run_count: 1, success_count: 1, cost_available: false, known_cost_usd: 0, estimated_cost_usd: null, unknown_cost_attempts: 1 },
      ],
    });
    if (path === '/api/models') return fulfill({ configured_providers: [] });
    if (path === '/api/activity') return fulfill(claim ? auditEvents : []);
    if (path === '/api/model-runs') return fulfill([modelRun, failedModelRun, secondSessionRun]);
    if (path === '/api/budget/liabilities') return fulfill({ historical: [], current_month_unknown: [], reconciliations: [] });
    if (path === '/api/policies') return fulfill([{
      policy_number: 'DEMO-CAR-2026-001', holder_name: 'Synthetic Demo Customer',
      vehicle_registration: 'DEMO-VEH-001', vehicle_make: 'Example Motors',
      coverage_type: 'motor_comprehensive', effective_date: '2026-01-01', expiry_date: '2026-12-31',
      covered_perils: ['collision'], exclusions: ['racing'], deductible_inr: 5000,
      coverage_limit_inr: 500000, is_demo: true, source_label: 'synthetic demo only',
    }]);
    if (path === '/api/claims/41/documents' && method === 'GET') return fulfill(documents);
    if (path === '/api/claims/41/ai-usage' && method === 'GET') return fulfill(claimUsage);
    if (path === '/api/claims/41/documents/batch' && method === 'POST') {
      submissionOrder.push('upload');
      documents = [{ id: 82, filename: 'browser-e2e.txt', size_bytes: 300, characters_extracted: 200, extraction_status: 'extracted', extraction_error: '', sha256: 'test-hash' }];
      claim.status = 'uploaded';
      return fulfill({ documents }, 201);
    }
    if (path === '/api/claims/41/audit') return fulfill(auditEvents);
    if (path === '/api/claims/41' && method === 'GET') return fulfill(claim);
    if (path === '/api/claims/41/analyze' && method === 'POST') {
      submissionOrder.push('analyze');
      claim = {
        ...claim,
        claimant_name: 'ClaimGuard Browser Test',
        policy_number: 'BROWSER-E2E-POLICY',
        incident_date: '2026-03-12',
        claim_amount: 4200,
        incident_description: 'A water leak damaged the hallway ceiling.',
        status: 'verified',
        extracted_data: {
          claimant_name: 'ClaimGuard Browser Test',
          policy_number: 'BROWSER-E2E-POLICY',
          incident_date: '2026-03-12',
          claim_amount: 4200,
          incident_description: 'A water leak damaged the hallway ceiling.',
          evidence: {},
        },
        verification: { agrees: true, notes: 'UI test response', verification_provider: 'mocked-test-provider', prompt_version: 'test' },
        issues: [],
        policy_validation: {
          status: 'unavailable', message: 'No matching policy record is available. Human review is required.',
          authoritative: false,
          checks: [{ code: 'policy_record', label: 'Policy record', status: 'unknown', detail: 'No matching policy record is available.' }],
          coverage: null,
        },
        fraud_assessment: {
          score: 0, level: 'low', indicators: [],
          disclaimer: 'Risk indicators prioritize review and are not proof of fraud.',
        },
        final_recommendation: {
          outcome: 'human_review', reasons: ['Policy information is unavailable.'],
          automatic_decision_taken: false,
        },
      };
      return fulfill(claim);
    }
    return fulfill({ detail: `Unhandled test API route: ${method} ${path}` }, 404);
  });

  await page.goto('/');
  await expect(page.getByRole('heading', { name: 'Home', exact: true })).toBeVisible();
  await expect(page.getByRole('heading', { name: 'Smarter Claims. Safer Decisions.' })).toBeVisible();
  await expect(page.getByRole('heading', { name: 'Monthly claim trend' })).toBeVisible();
  await expect(page.getByRole('heading', { name: 'Demo policy library' })).toBeVisible();
  await expect(page.getByRole('button', { name: /Evaluation lab/i })).toHaveCount(0);
  await expect(page.getByText('No activity has been recorded.')).toBeVisible();
  await expect(page.locator('.demo-policy')).toContainText('SYNTHETIC');
  await expect(page.locator('.provider-overview')).toContainText('groq');
  await expect(page.locator('.provider-cost').nth(1)).toContainText('Unavailable · 1 unresolved attempt(s)');
  await page.getByRole('button', { name: 'Start Reviewing Claims' }).click();
  await expect(page.getByRole('heading', { name: 'Claims workspace' })).toBeVisible();
  await expect(page.getByLabel('Claimant name', { exact: true })).toHaveCount(0);
  await expect(page.getByLabel('Policy number', { exact: true })).toHaveCount(0);
  await expect(page.getByLabel('Incident date', { exact: true })).toHaveCount(0);
  await expect(page.getByLabel('Claim amount (INR)', { exact: true })).toHaveCount(0);
  await expect(page.getByLabel('Incident description', { exact: true })).toHaveCount(0);

  await page.getByLabel('Select claim documents').setInputFiles({
    name: 'unsupported.exe', mimeType: 'application/octet-stream', buffer: Buffer.from('not a document'),
  });
  await expect(page.getByRole('status')).toContainText('Unsupported file type');

  const dropEvidence = () => page.locator('.dropzone').evaluate((element) => {
    const content = 'Claimant Name: ClaimGuard Browser Test\nPolicy Number: BROWSER-E2E-POLICY\nIncident Date: 2026-03-12\nClaimed Amount: INR 4200.00\nIncident Description: A water leak damaged the hallway ceiling.\n';
    const dataTransfer = new DataTransfer();
    dataTransfer.items.add(new File([content], 'browser-e2e.txt', { type: 'text/plain' }));
    element.dispatchEvent(new DragEvent('dragover', { bubbles: true, dataTransfer }));
    element.dispatchEvent(new DragEvent('drop', { bubbles: true, dataTransfer }));
  });
  await dropEvidence();
  await expect(page.getByText('Selected documents (1/10)')).toBeVisible();
  await expect(page.locator('.text-preview')).toContainText('BROWSER-E2E-POLICY');
  await expect(page.locator('.staged-file')).toContainText('browser-e2e.txt');
  await expect(page.locator('.staged-file')).toContainText('KB');
  await page.getByRole('button', { name: 'Remove browser-e2e.txt' }).click();
  await expect(page.getByText('Selected documents (1/10)')).toHaveCount(0);
  await dropEvidence();
  await page.getByRole('button', { name: 'Submit and Analyze Claim' }).click();
  await expect(page.getByRole('heading', { name: 'Claim #41' })).toBeVisible();
  await expect(page.getByRole('status')).toContainText('Analysis finished');
  expect(submissionOrder.slice(0, 3)).toEqual(['create', 'upload', 'analyze']);

  delayNextClaimsGet = true;
  const refreshResponse = page.waitForResponse((response) => (
    new URL(response.url()).pathname === '/api/claims' && response.request().method() === 'GET'
  ));
  await page.getByRole('button', { name: 'Refresh' }).click();
  await page.getByRole('button', { name: 'New claim' }).click();
  await expect(page.getByRole('heading', { name: 'New claim intake' })).toBeVisible();
  await expect(page.getByLabel('Claimant name', { exact: true })).toHaveCount(0);
  await expect(page.getByLabel('Select claim documents')).toBeVisible();
  await refreshResponse;
  await expect(page.getByRole('heading', { name: 'New claim intake' })).toBeVisible();
  await page.locator('.claim-row').click();
  await expect(page.getByRole('heading', { name: 'Claim #41' })).toBeVisible();

  await dropEvidence();
  await expect(page.getByText('Ready to upload (1)')).toBeVisible();
  await expect(page.locator('.text-preview')).toContainText('BROWSER-E2E-POLICY');
  await page.getByRole('button', { name: 'Remove browser-e2e.txt' }).click();
  await expect(page.getByText('Ready to upload (1)')).toHaveCount(0);
  await dropEvidence();
  await expect(page.getByText('Ready to upload (1)')).toBeVisible();
  await page.getByRole('button', { name: 'Upload 1 file(s)' }).click();
  await expect(page.locator('.document-list')).toContainText('browser-e2e.txt');
  await expect(page.locator('.document-list')).toContainText('extracted');

  await page.getByRole('button', { name: 'Analyze claim' }).click();
  await expect(page.getByRole('status')).toContainText('Analysis completed');
  await expect(page.locator('.verify')).toContainText('Independent verification agrees');
  await expect(page.locator('.claim-ai-usage')).toContainText('Claim analysis total');
  await expect(page.locator('.claim-ai-usage')).toContainText('$0.000333');
  await expect(page.locator('.claim-ai-usage')).toContainText('browser-session-1');
  await expect(page.locator('.claim-ai-usage')).toContainText('browser-session-2');
  await expect(page.locator('.claim-ai-usage')).toContainText('$0.000133');
  await expect(page.locator('.claim-ai-usage')).toContainText('Estimated API cost: $0.000123');
  await expect(page.locator('.claim-ai-usage')).toContainText('Estimated API cost: $0.00001');
  await expect(page.locator('.claim-ai-usage')).toContainText('Failed');
  await expect(page.locator('.claim-ai-usage')).toContainText('Provider-reported token usage');
  await expect(page.locator('.detail-panel')).toContainText('ClaimGuard Browser Test');
  await expect(page.locator('.policy-checks')).toBeVisible();
  await expect(page.locator('.risk-badge')).toContainText('Low');
  await expect(page.locator('.recommendation-card')).toContainText('Human review required');
  await page.context().grantPermissions(['clipboard-read', 'clipboard-write']);
  await page.getByRole('button', { name: 'Copy JSON' }).click();
  await expect(page.locator('.copy-status')).toContainText('Copied JSON');
  const copiedJson = await page.evaluate(() => navigator.clipboard.readText());
  expect(JSON.parse(copiedJson)).toEqual(claim.extracted_data);
  const claimActivity = page.locator('.claim-activity');
  await expect(claimActivity.locator('.activity-row')).toHaveCount(5);
  await claimActivity.getByRole('button', { name: /View all activity/ }).click();
  await expect(claimActivity.locator('.activity-row')).toHaveCount(7);
  await claimActivity.getByRole('button', { name: 'Show less' }).click();
  await expect(claimActivity.locator('.activity-row')).toHaveCount(5);
  await page.getByRole('button', { name: 'AI monitoring' }).click();
  await expect(page.getByRole('heading', { name: 'AI budget and provider executions' })).toBeVisible();
  await expect(page.locator('.budget-overview')).toContainText('$10.00');
  await expect(page.locator('.budget-overview')).toContainText('$1.25');
  await expect(page.locator('.budget-overview')).toContainText('$8.75');
  await expect(page.locator('.run-list')).toContainText('Provider-reported token usage');
  await expect(page.locator('.run-list')).toContainText('Succeeded');
  await page.getByRole('button', { name: 'Home' }).click();
  await expect(page.locator('.home-activity .activity-row')).toHaveCount(5);
  await page.locator('.home-activity').getByRole('button', { name: /View all activity/ }).click();
  await expect(page.locator('.home-activity .activity-row')).toHaveCount(7);
  await page.getByRole('button', { name: 'Claims workspace' }).click();
  await expect(page.getByRole('heading', { name: 'Claims workspace' })).toBeVisible();
  expect(pageErrors).toEqual([]);
});

test('does not start analysis when uploaded documents lack readable claim evidence', async ({ page }) => {
  let claim = null;
  let analyzeCalls = 0;
  let documents = [];
  const usage = {
    analysis_total: { execution_count: 0, cost_complete: true, total_cost_usd: 0, known_cost_subtotal_usd: 0, unknown_cost_attempts: 0 },
    stages: {
      extraction: { execution_count: 0, cost_complete: true, total_cost_usd: 0, known_cost_subtotal_usd: 0, unknown_cost_attempts: 0 },
      verification: { execution_count: 0, cost_complete: true, total_cost_usd: 0, known_cost_subtotal_usd: 0, unknown_cost_attempts: 0 },
    },
    analysis_sessions: [],
  };
  await page.route('**/api/**', async (route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname;
    const method = request.method();
    const fulfill = (body, status = 200) => route.fulfill({ status, contentType: 'application/json', body: JSON.stringify(body) });

    if (path === '/api/auth/status') return fulfill({ enabled: false, mode: 'local-development-only' });
    if (path === '/api/claims' && method === 'POST') {
      claim = { id: 42, status: 'draft', decision: 'pending', extracted_data: {}, verification: {}, issues: [] };
      return fulfill(claim, 201);
    }
    if (path === '/api/claims' && method === 'GET') return fulfill(claim ? [claim] : []);
    if (path === '/api/metrics') return fulfill({
      claims_total: claim ? 1 : 0, claims_processed: 0, pending_claims: claim ? 1 : 0,
      needs_information_claims: 0, processing_claims: 0, under_review_claims: 0,
      verified_claims: 0, approved_claims: 0, rejected_claims: 0, model_runs: 0,
      input_tokens: 0, output_tokens: 0, providers_used: [], cost_estimate_available: true,
      estimated_cost_usd: 0, budget_period: '2026-12', current_month_budget_usd: 10,
      current_month_spend_usd: 0, current_month_spend_complete: true, remaining_budget_usd: 10,
      unresolved_historical_liabilities: 0, current_month_unknown_cost_attempts: 0,
      monthly_claim_trends: [], fraud_risk_distribution: { low: 0, medium: 0, high: 0, unassessed: 0 },
      provider_usage: [],
    });
    if (path === '/api/models') return fulfill({ configured_providers: [] });
    if (path === '/api/activity') return fulfill([]);
    if (path === '/api/model-runs') return fulfill([]);
    if (path === '/api/budget/liabilities') return fulfill({ historical: [], current_month_unknown: [], reconciliations: [] });
    if (path === '/api/policies') return fulfill([]);
    if (path === '/api/claims/42/documents/batch' && method === 'POST') {
      documents = [{
        id: 83, filename: 'unrelated.txt', size_bytes: 90, characters_extracted: 68,
        extraction_status: 'unrelated',
        extraction_error: 'Document does not contain sufficient insurance claim evidence.',
      }];
      claim.status = 'uploaded';
      return fulfill({ documents }, 201);
    }
    if (path === '/api/claims/42/documents') return fulfill(documents);
    if (path === '/api/claims/42/ai-usage') return fulfill(usage);
    if (path === '/api/claims/42/audit') return fulfill([]);
    if (path === '/api/claims/42' && method === 'GET') return fulfill(claim);
    if (path === '/api/claims/42/analyze' && method === 'POST') {
      analyzeCalls += 1;
      return fulfill({ detail: 'Analysis should not have started.' }, 500);
    }
    return fulfill({ detail: `Unhandled test API route: ${method} ${path}` }, 404);
  });

  await page.goto('/');
  await page.getByRole('button', { name: 'Start Reviewing Claims' }).click();
  await page.getByLabel('Select claim documents').setInputFiles({
    name: 'unrelated.txt', mimeType: 'text/plain', buffer: Buffer.from('A random unrelated note with no claim details.'),
  });
  await page.getByRole('button', { name: 'Submit and Analyze Claim' }).click();
  await expect(page.getByRole('heading', { name: 'Claim #42' })).toBeVisible();
  await expect(page.getByRole('status')).toContainText('analysis was not started');
  await expect(page.getByRole('status')).toContainText('sufficient insurance claim evidence');
  await expect(page.locator('.document-list')).toContainText('unrelated.txt');
  expect(analyzeCalls).toBe(0);
});

test('AI settings supports provider, model, connection test, save and error states', async ({ page }) => {
  let savedConfiguration = null;
  let rejectGeminiConnection = false;
  await page.route('**/api/**', async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    const path = url.pathname;
    const fulfill = (body, status = 200) => route.fulfill({
      status,
      contentType: 'application/json',
      body: JSON.stringify(body),
    });
    if (path === '/api/auth/status') return fulfill({ enabled: false, mode: 'local-development-only' });
    if (path === '/api/ai/providers' && request.method() === 'GET') {
      return fulfill({
        providers: [
          { provider: 'groq', configured: true, models: ['openai/gpt-oss-120b'], connected: null },
          { provider: 'gemini', configured: true, models: ['gemini-3.5-flash-lite'], connected: null },
          { provider: 'openrouter', configured: false, models: ['openai/gpt-oss-120b'], connected: null },
        ],
        selected: savedConfiguration || {
          provider: 'groq',
          model: 'openai/gpt-oss-120b',
          routing_mode: 'automatic',
        },
      });
    }
    if (path === '/api/ai/test-connection' && request.method() === 'POST') {
      const body = await request.postDataJSON();
      if (body.provider === 'openrouter') {
        return fulfill({ detail: 'OpenRouter is not configured in the backend environment.' }, 422);
      }
      if (body.provider === 'gemini' && rejectGeminiConnection) {
        return fulfill({ detail: 'Gemini authentication failed (HTTP 401): invalid API credentials.' }, 401);
      }
      return fulfill({
        success: true,
        status: 'connected',
        provider: body.provider,
        model: body.model,
        message: 'Connection successful.',
      });
    }
    if (path === '/api/ai/configuration' && request.method() === 'PUT') {
      savedConfiguration = await request.postDataJSON();
      return fulfill(savedConfiguration);
    }
    if (path === '/api/claims') return fulfill([]);
    if (path === '/api/metrics') return fulfill({ claims_total: 0 });
    if (path === '/api/models') return fulfill({ configured_providers: [] });
    if (path === '/api/activity') return fulfill([]);
    if (path === '/api/model-runs') return fulfill([]);
    if (path === '/api/budget/liabilities') return fulfill({ historical: [], current_month_unknown: [], reconciliations: [] });
    if (path === '/api/policies') return fulfill([]);
    return fulfill({ detail: `Unhandled test API route: ${request.method()} ${path}` }, 404);
  });

  await page.goto('/');
  await page.getByRole('button', { name: 'Settings' }).click();
  await expect(page.getByRole('heading', { name: 'AI configuration', exact: true })).toBeVisible();
  await expect(page.getByRole('heading', { name: 'Settings → AI Configuration' })).toBeVisible();

  await page.getByLabel('AI provider').selectOption('gemini');
  await expect(page.getByLabel('Model')).toContainText('gemini-3.5-flash-lite');
  await page.getByLabel('AI routing mode').selectOption('manual');
  await page.getByLabel('AI provider').selectOption('openrouter');
  await page.getByRole('button', { name: 'Test Connection' }).click();
  await expect(page.getByRole('status')).toContainText('not configured');
  await page.getByLabel('AI provider').selectOption('gemini');
  await page.getByRole('button', { name: 'Test Connection' }).click();
  await expect(page.getByRole('status')).toContainText('Connection successful');
  await expect(page.locator('.ai-status')).toContainText('Connected');

  rejectGeminiConnection = true;
  await page.getByRole('button', { name: 'Test Connection' }).click();
  await expect(page.locator('.ai-status')).toContainText('invalid API credentials');
  await expect(page.getByRole('status')).toContainText('invalid API credentials');

  await page.getByRole('button', { name: 'Save Configuration' }).click();
  await expect(page.getByRole('status')).toContainText('AI configuration saved');
  await expect(savedConfiguration).toBeTruthy();
});


test('shows an API error without horizontal overflow on a narrow screen', async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 812 });
  await page.route('**/api/**', async (route) => {
    const url = new URL(route.request().url());
    if (url.pathname === '/api/auth/status') {
      return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ enabled: false }) });
    }
    if (url.pathname === '/api/claims' && route.request().method() === 'GET') {
      return route.fulfill({ status: 503, contentType: 'application/json', body: JSON.stringify({ detail: 'Database unavailable' }) });
    }
    const body = url.pathname === '/api/metrics'
      ? { claims_total: 0, pending_claims: 0, processing_claims: 0, under_review_claims: 0, verified_claims: 0, approved_claims: 0, rejected_claims: 0 }
      : url.pathname === '/api/models' ? { configured_providers: [] } : [];
    return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(body) });
  });

  await page.goto('/');
  await expect(page.getByRole('heading', { name: 'Home', exact: true })).toBeVisible();
  await expect(page.getByRole('status')).toContainText('Database unavailable');
  const dimensions = await page.evaluate(() => ({ viewport: document.documentElement.clientWidth, content: document.documentElement.scrollWidth }));
  expect(dimensions.content).toBeLessThanOrEqual(dimensions.viewport);
});
