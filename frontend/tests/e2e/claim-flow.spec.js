import { test, expect } from '@playwright/test';

test('creates a claim, stages a dropped file, uploads it, and shows analysis', async ({ page }) => {
  let claim = null;
  let documents = [];
  let delayNextClaimsGet = false;
  const auditEvents = Array.from({ length: 7 }, (_, index) => ({
    id: `audit-${index + 1}`,
    claim_id: '41',
    event_type: index === 0 ? 'claim_analysis_completed' : 'document_uploaded',
    stage: index === 0 ? 'orchestration' : 'preprocessing',
    actor: 'browser-test-reviewer',
    status: 'success',
    created_at: new Date(Date.now() - index * 60000).toISOString(),
  }));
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
      monthly_claim_trends: [{ month: '2026-12', claims: claim ? 1 : 0 }],
      fraud_risk_distribution: { low: 0, medium: 0, high: 0, unassessed: claim ? 1 : 0 },
      provider_usage: [
        { provider: 'groq', run_count: 3, success_count: 3, cost_available: true, known_cost_usd: 0.003, estimated_cost_usd: 0.003, unknown_cost_attempts: 0 },
        { provider: 'gemini', run_count: 1, success_count: 1, cost_available: false, known_cost_usd: 0, estimated_cost_usd: null, unknown_cost_attempts: 1 },
      ],
    });
    if (path === '/api/models') return fulfill({ configured_providers: [] });
    if (path === '/api/activity') return fulfill(claim ? auditEvents : []);
    if (path === '/api/model-runs') return fulfill([]);
    if (path === '/api/budget/liabilities') return fulfill({ historical: [], current_month_unknown: [], reconciliations: [] });
    if (path === '/api/policies') return fulfill([{
      policy_number: 'DEMO-CAR-2026-001', holder_name: 'Synthetic Demo Customer',
      vehicle_registration: 'DEMO-VEH-001', vehicle_make: 'Example Motors',
      coverage_type: 'motor_comprehensive', effective_date: '2026-01-01', expiry_date: '2026-12-31',
      covered_perils: ['collision'], exclusions: ['racing'], deductible_inr: 5000,
      coverage_limit_inr: 500000, is_demo: true, source_label: 'synthetic demo only',
    }]);
    if (path === '/api/claims/41/documents' && method === 'GET') return fulfill(documents);
    if (path === '/api/claims/41/documents/batch' && method === 'POST') {
      documents = [{ id: 82, filename: 'browser-e2e.txt', size_bytes: 300, characters_extracted: 200, extraction_status: 'extracted', extraction_error: '', sha256: 'test-hash' }];
      claim.status = 'uploaded';
      return fulfill({ documents }, 201);
    }
    if (path === '/api/claims/41/audit') return fulfill(auditEvents);
    if (path === '/api/claims/41' && method === 'GET') return fulfill(claim);
    if (path === '/api/claims/41/analyze' && method === 'POST') {
      claim = {
        ...claim,
        status: 'verified',
        extracted_data: { claimant_name: claim.claimant_name, policy_number: claim.policy_number, incident_date: claim.incident_date, claim_amount: claim.claim_amount, incident_description: claim.incident_description, evidence: {} },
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
  await page.getByLabel('Claimant name').fill('ClaimGuard Browser Test');
  await page.getByLabel('Policy number').fill('BROWSER-E2E-POLICY');
  await page.getByLabel('Incident date').fill('2026-03-12');
  await page.getByLabel('Claim amount (INR)').fill('4200');
  await page.getByLabel('Incident description').fill('A water leak damaged the hallway ceiling.');
  await page.getByRole('button', { name: 'Create claim' }).click();
  await expect(page.getByRole('heading', { name: 'Claim #41' })).toBeVisible();

  delayNextClaimsGet = true;
  const refreshResponse = page.waitForResponse((response) => (
    new URL(response.url()).pathname === '/api/claims' && response.request().method() === 'GET'
  ));
  await page.getByRole('button', { name: 'Refresh' }).click();
  await page.getByRole('button', { name: 'New claim' }).click();
  await expect(page.getByRole('heading', { name: 'New claim intake' })).toBeVisible();
  await page.getByLabel('Claimant name').fill('New claim form is usable');
  await refreshResponse;
  await expect(page.getByRole('heading', { name: 'New claim intake' })).toBeVisible();
  await expect(page.getByLabel('Claimant name')).toHaveValue('New claim form is usable');
  await page.locator('.claim-row').click();
  await expect(page.getByRole('heading', { name: 'Claim #41' })).toBeVisible();

  const dropEvidence = () => page.locator('.dropzone').evaluate((element) => {
    const content = 'Policy Number: BROWSER-E2E-POLICY\nIncident Date: 2026-03-12\nClaimed Amount: INR 4200.00\n';
    const dataTransfer = new DataTransfer();
    dataTransfer.items.add(new File([content], 'browser-e2e.txt', { type: 'text/plain' }));
    element.dispatchEvent(new DragEvent('dragover', { bubbles: true, dataTransfer }));
    element.dispatchEvent(new DragEvent('drop', { bubbles: true, dataTransfer }));
  });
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
  await expect(page.locator('.detail-panel')).toContainText('ClaimGuard Browser Test');
  await expect(page.locator('.policy-checks')).toBeVisible();
  await expect(page.locator('.risk-badge')).toContainText('Low');
  await expect(page.locator('.recommendation-card')).toContainText('human review');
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
  await page.getByRole('button', { name: 'Home' }).click();
  await expect(page.locator('.home-activity .activity-row')).toHaveCount(5);
  await page.locator('.home-activity').getByRole('button', { name: /View all activity/ }).click();
  await expect(page.locator('.home-activity .activity-row')).toHaveCount(7);
  await page.getByRole('button', { name: 'Claims workspace' }).click();
  await expect(page.getByRole('heading', { name: 'Claims workspace' })).toBeVisible();
  expect(pageErrors).toEqual([]);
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
