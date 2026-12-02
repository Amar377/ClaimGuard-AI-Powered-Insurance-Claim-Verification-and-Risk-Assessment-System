import { test, expect } from '@playwright/test';

const requiredFields = [
  'claimant_name',
  'policy_number',
  'incident_date',
  'claim_amount',
  'incident_description',
];

const evidence = {
  field: 'claimant_name',
  value: 'Asha Reviewer',
  document_id: 61,
  filename: 'claim-form.pdf',
  quote: 'Claimant Name: Asha Reviewer',
  page_number: 2,
  verified_by: ['document_provenance', 'independent_verification'],
};

const claims = [
  {
    id: 51,
    claimant_name: 'Asha Reviewer',
    policy_number: 'POL-51',
    incident_date: '2026-04-15',
    claim_amount: 25000,
    incident_description: 'Water damage to the kitchen.',
    status: 'verified',
    decision: 'pending',
    extracted_data: { claimant_name: 'Asha Reviewer' },
    verification: { agrees: true, notes: 'All required fields reviewed.' },
    issues: [],
    final_recommendation: {
      status: 'likely_eligible',
      outcome: 'likely_eligible',
      explanation: 'Evidence was verified and authoritative policy checks passed.',
      supporting_evidence: [evidence],
      unresolved_issues: [],
      verification_status: {
        status: 'verified',
        agrees: true,
        verified_fields: requiredFields,
        unverified_fields: [],
        contradictions: [],
        missing_evidence: [],
      },
      document_classifications: [{
        document_id: 61,
        filename: 'claim-form.pdf',
        document_type: 'claim_form',
        confidence: 0.96,
        reason: 'Contains claimant and loss details.',
        status: 'classified',
      }],
      policy_checks: [],
      risk_assessment: { level: 'low', score: 0, indicators: [], disclaimer: 'No risk indicators prove fraud.' },
      review_required: false,
      automatic_decision_taken: false,
    },
  },
  {
    id: 52,
    claimant_name: 'Bala Reviewer',
    policy_number: 'POL-52',
    incident_date: '2026-05-10',
    claim_amount: 42000,
    incident_description: 'Vehicle damage.',
    status: 'verified',
    decision: 'pending',
    extracted_data: {},
    verification: { overall_status: 'verified', agrees: true },
    issues: [],
    final_recommendation: {
      status: 'likely_ineligible',
      outcome: 'likely_ineligible',
      explanation: 'A verified policy condition may not cover this loss.',
      supporting_evidence: [],
      unresolved_issues: [],
      verification_status: { status: 'verified', agrees: true },
      document_classifications: [],
      review_required: true,
      automatic_decision_taken: false,
    },
  },
  {
    id: 53,
    claimant_name: 'Chitra Reviewer',
    policy_number: 'POL-53',
    incident_date: '2026-06-02',
    claim_amount: 18000,
    incident_description: 'A damaged roof.',
    status: 'under_review',
    decision: 'pending',
    extracted_data: {},
    verification: {},
    issues: ['Conflict: Claim amounts disagree between estimate and claim form.'],
    issue_history: [{
      issue_id: 'issue-53-1',
      issue: 'Conflict: Claim amounts disagree between estimate and claim form.',
      status: 'unresolved',
      created_at: '2026-12-01T10:00:00Z',
      resolved_at: null,
      resolved_by: null,
      resolution_note: null,
      resolution_basis: null,
    }],
    final_recommendation: {
      status: 'needs_human_review',
      outcome: 'needs_human_review',
      explanation: 'Conflicting amounts and incomplete independent verification need review.',
      supporting_evidence: [{
        field: 'claim_amount',
        value: 18000,
        verified: false,
        verification_status: 'unverified',
        document_id: null,
        filename: null,
        quote: null,
      }],
      unresolved_issues: [
        'Conflict: Claim amounts disagree between estimate and claim form.',
        'Independent verification is unavailable.',
      ],
      verification_status: null,
      document_classifications: [{
        document_id: 63,
        filename: 'scan.pdf',
        document_type: 'unknown',
        confidence: 0.41,
        reason: 'Insufficient text to identify the document.',
        status: 'uncertain',
      }],
      review_required: true,
      automatic_decision_taken: false,
    },
  },
  {
    id: 54,
    claimant_name: 'Dev Reviewer',
    policy_number: 'POL-54',
    incident_date: '2026-07-11',
    claim_amount: 9900,
    incident_description: 'Minor water damage.',
    status: 'under_review',
    decision: 'pending',
    extracted_data: {},
    verification: {},
    issues: [],
    final_recommendation: {
      outcome: 'recommend_rejection',
      reasons: ['Legacy recommendation reason.'],
      automatic_decision_taken: false,
    },
  },
];

const documentsByClaim = {
  51: [{
    id: 61,
    filename: 'claim-form.pdf',
    size_bytes: 42000,
    characters_extracted: 1200,
    extraction_status: 'extracted',
    document_type: 'claim_form',
    classification_status: 'classified',
    classification_confidence: 0.96,
    classification_reason: 'Contains claimant and loss details.',
  }],
  52: [],
  53: [{
    id: 63,
    filename: 'scan.pdf',
    size_bytes: 9000,
    characters_extracted: 42,
    extraction_status: 'extracted',
    document_type: 'unknown',
    classification_status: 'uncertain',
    classification_confidence: 0.41,
    classification_reason: 'Insufficient text to identify the document.',
  }],
  54: [],
};

async function mockClaimApi(page) {
  const decisions = [];
  const resolutions = [];
  const claimState = structuredClone(claims);
  await page.route('**/api/**', async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    const path = url.pathname;
    const method = request.method();
    const fulfill = (body, status = 200) => route.fulfill({
      status,
      contentType: 'application/json',
      body: JSON.stringify(body),
    });

    if (path === '/api/auth/status') return fulfill({ enabled: false, mode: 'local-development-only' });
    if (path === '/api/claims' && method === 'GET') return fulfill(claimState);
    if (path === '/api/metrics') return fulfill({});
    if (path === '/api/models') return fulfill({ configured_providers: [] });
    if (path === '/api/activity' || path === '/api/model-runs') return fulfill([]);
    if (path === '/api/budget/liabilities') return fulfill({ historical: [], current_month_unknown: [], reconciliations: [] });
    if (path === '/api/policies') return fulfill([]);

    const claimMatch = path.match(/^\/api\/claims\/(\d+)(?:\/(.*))?$/);
    if (claimMatch) {
      const claimId = Number(claimMatch[1]);
      const childPath = claimMatch[2] || '';
      const claim = claimState.find((item) => item.id === claimId);
      if (childPath === 'documents' && method === 'GET') return fulfill(documentsByClaim[claimId] || []);
      if (childPath === 'audit' && method === 'GET') return fulfill([]);
      if (childPath === 'ai-usage' && method === 'GET') return fulfill({
        analysis_total: { execution_count: 0, cost_complete: true, total_cost_usd: 0, known_cost_subtotal_usd: 0, unknown_cost_attempts: 0 },
        stages: {
          extraction: { execution_count: 0, cost_complete: true, total_cost_usd: 0, known_cost_subtotal_usd: 0, unknown_cost_attempts: 0 },
          verification: { execution_count: 0, cost_complete: true, total_cost_usd: 0, known_cost_subtotal_usd: 0, unknown_cost_attempts: 0 },
        },
        analysis_sessions: [],
      });
      if (childPath === 'decision' && method === 'POST') {
        decisions.push(await request.postDataJSON());
        return fulfill({ claim_id: claimId, status: 'verified', decision: 'approve', saved: true });
      }
      if (childPath === 'issues/resolve' && method === 'POST') {
        const body = request.postDataJSON();
        claim.issues = (claim.issues || []).filter((issue) => issue !== body.issue);
        claim.issue_history = (claim.issue_history || []).map((item) => item.issue === body.issue
          ? {
            ...item,
            status: 'resolved',
            resolved_at: '2026-12-02T12:00:00Z',
            resolved_by: 'Test Reviewer',
            resolution_note: body.resolution_note,
            resolution_basis: body.resolution_basis || null,
          }
          : item);
        claim.final_recommendation.unresolved_issues = ['Independent verification is unavailable.'];
        claim.final_recommendation.review_required = true;
        claim.status = 'under_review';
        resolutions.push(body);
        return fulfill(claim);
      }
      if (!childPath && method === 'GET') return fulfill(claim || { detail: 'Claim not found' }, claim ? 200 : 404);
    }

    return fulfill({ detail: `Unhandled mock API route: ${method} ${path}` }, 404);
  });
  return { decisions, resolutions };
}

async function openClaim(page, claimant) {
  await page.locator('.claim-list').getByText(claimant, { exact: true }).click();
  await expect(page.locator('.detail-panel')).toContainText(claimant);
  return page.locator('.recommendation-card');
}

test('renders all recommendation outcomes and keeps decisions reviewer-led', async ({ page }) => {
  const { decisions } = await mockClaimApi(page);
  await page.goto('/');
  await page.getByRole('button', { name: 'Claims workspace' }).click();

  let card = await openClaim(page, 'Asha Reviewer');
  await expect(card.locator('.recommendation-outcome')).toHaveText('Likely eligible');
  await expect(card).toContainText('Evidence was verified and authoritative policy checks passed.');
  await expect(card).toContainText('Human review required: No');
  await expect(card).toContainText('Automatic decision taken: No');
  await expect(card).toContainText('Actual reviewer decision');
  await expect(card).toContainText('Pending reviewer decision');

  card = await openClaim(page, 'Bala Reviewer');
  await expect(card.locator('.recommendation-outcome')).toHaveText('Likely ineligible');
  await expect(card).toContainText('Human review required: Yes');

  card = await openClaim(page, 'Chitra Reviewer');
  await expect(card.locator('.recommendation-outcome')).toHaveText('Human review required');
  await expect(card.locator('.unresolved-section')).toContainText('Conflict: Claim amounts disagree between estimate and claim form.');

  await expect(page.getByRole('button', { name: 'Approve' })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Reject' })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Approve' })).toBeDisabled();
  await expect(page.getByRole('button', { name: 'Reject' })).toBeDisabled();
  expect(decisions).toEqual([]);
});

test('shows source citations, unverified evidence, verification fallbacks and classifications', async ({ page }) => {
  await mockClaimApi(page);
  await page.goto('/');
  await page.getByRole('button', { name: 'Claims workspace' }).click();

  let card = await openClaim(page, 'Asha Reviewer');
  const verified = card.locator('.recommendation-evidence');
  await expect(verified).toContainText('Asha Reviewer');
  await expect(verified).toContainText('claim-form.pdf');
  await expect(verified).toContainText('Document ID');
  await expect(verified).toContainText('#61');
  await expect(verified).toContainText('Claimant Name: Asha Reviewer');
  await expect(verified).toContainText('Page');
  await expect(verified).toContainText('2');
  await expect(verified).toContainText('Verified by document provenance and independent verification');
  await expect(card.locator('.recommendation-section[aria-labelledby="recommendation-classification-title"]'))
    .toContainText('classification is a descriptive aid');

  card = await openClaim(page, 'Chitra Reviewer');
  await expect(card.locator('.recommendation-evidence')).toContainText('Unverified');
  await expect(card.locator('.recommendation-evidence')).toContainText('source reference unavailable');
  await expect(card.locator('.recommendation-section[aria-labelledby="recommendation-verification-title"]'))
    .toContainText('Independent verification details were not recorded.');
  await expect(card.locator('.classification-list')).toContainText('scan.pdf');
  await expect(card.locator('.classification-list')).toContainText('uncertain');
  await expect(card.locator('.classification-list')).toContainText('41%');
  await expect(card.locator('.classification-list')).toContainText('Insufficient text to identify the document.');

  const listedDocument = page.locator('.document-list');
  await expect(listedDocument).toContainText('Document #63');
  await expect(listedDocument).toContainText('unknown');
  await expect(listedDocument).toContainText('Classification confidence: 41%');
  await expect(page.locator('.document-classification-disclaimer')).toContainText('Document type is descriptive only');
});

test('legacy recommendation objects render with safe fallbacks', async ({ page }) => {
  await mockClaimApi(page);
  await page.goto('/');
  await page.getByRole('button', { name: 'Claims workspace' }).click();
  const card = await openClaim(page, 'Dev Reviewer');

  await expect(card.locator('.recommendation-outcome')).toHaveText('Legacy recommendation: potential ineligibility');
  await expect(card).toContainText('Legacy recommendation reason.');
  await expect(card).toContainText('No source-linked supporting evidence was recorded.');
  await expect(card).toContainText('Independent verification details were not recorded.');
  await expect(card).toContainText('Human review required: Not recorded');
  await expect(card).toContainText('Automatic decision taken: No');
});

test('resolves an issue with an auditable note and basis before final decisions', async ({ page }) => {
  const { resolutions, decisions } = await mockClaimApi(page);
  await page.goto('/');
  await page.getByRole('button', { name: 'Claims workspace' }).click();
  await openClaim(page, 'Chitra Reviewer');

  const issuePanel = page.locator('.issue-resolution-panel');
  await expect(issuePanel.locator('.unresolved-issue-list')).toContainText(
    'Conflict: Claim amounts disagree between estimate and claim form.',
  );
  await issuePanel.getByLabel('Resolution note (required)').fill('Reviewed both source documents.');
  await issuePanel.getByLabel('Factual resolution basis (required)')
    .fill('The signed estimate supersedes the earlier unsigned form.');
  page.once('dialog', (dialog) => dialog.accept('Test Reviewer'));
  await issuePanel.getByRole('button', { name: 'Record resolution' }).click();

  await expect(issuePanel.locator('.unresolved-issue-list')).toContainText('No unresolved issues.');
  await expect(issuePanel.locator('.resolved-issue-list')).toContainText('Reviewed both source documents.');
  await expect(issuePanel.locator('.resolved-issue-list')).toContainText('The signed estimate supersedes the earlier unsigned form.');
  await expect(issuePanel.locator('.resolved-issue-list')).toContainText('Resolved by Test Reviewer');
  await expect(issuePanel.locator('.resolved-issue-list time')).toHaveAttribute('datetime', '2026-12-02T12:00:00Z');
  await expect(page.locator('.unresolved-section')).toContainText('Independent verification is unavailable.');
  await expect(page.getByRole('button', { name: 'Approve' })).toBeDisabled();
  await expect(page.getByRole('button', { name: 'Reject' })).toBeDisabled();
  expect(resolutions).toHaveLength(1);
  expect(resolutions[0].resolution_basis).toContain('signed estimate');
  expect(decisions).toEqual([]);
});

test('allows reviewer-led decisions when all review conditions are satisfied', async ({ page }) => {
  const { decisions } = await mockClaimApi(page);
  await page.goto('/');
  await page.getByRole('button', { name: 'Claims workspace' }).click();
  await openClaim(page, 'Bala Reviewer');

  await expect(page.getByRole('button', { name: 'Approve' })).toBeEnabled();
  await expect(page.getByRole('button', { name: 'Reject' })).toBeEnabled();
  expect(decisions).toEqual([]);
});
