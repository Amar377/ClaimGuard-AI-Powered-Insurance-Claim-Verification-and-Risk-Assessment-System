import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  Activity, AlertTriangle, BrainCircuit, CheckCircle2, ChevronRight, Copy,
  Clock3, Download, FileText, Plus, RefreshCw,
  Search, Settings2, ShieldCheck, Upload,
} from 'lucide-react';
import api, { setAuthToken } from './lib/api';

const money = (n) => n == null ? '—' : new Intl.NumberFormat('en-IN', { style: 'currency', currency: 'INR', maximumFractionDigits: 0 }).format(n);
const usd = (n) => n == null ? 'Unavailable' : new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD', minimumFractionDigits: 2, maximumFractionDigits: 9 }).format(Number(n));
const when = (value) => value ? new Date(value).toLocaleString() : '—';
const statusClass = (status) => `pill ${status || 'draft'}`;
const riskLabel = (level) => ({ low: 'Low', medium: 'Medium', high: 'High' }[level] || 'Unassessed');

function ClaimsTrend({ data = [] }) {
  const maximum = Math.max(1, ...data.map((item) => item.claims || 0));
  return <div className="trend-chart">
    {data.length ? <svg viewBox="0 0 600 170" role="img" aria-label="Monthly claim trend">
      <line x1="20" y1="135" x2="585" y2="135" className="chart-axis" />
      {data.map((item, index) => {
        const height = Math.max(2, (item.claims / maximum) * 102);
        const x = 25 + index * 46;
        return <g key={item.month}>
          <title>{item.month}: {item.claims} claims</title>
          <rect x={x} y={135 - height} width="26" height={height} rx="7" className="trend-bar" />
          <text x={x + 13} y="155" textAnchor="middle">{item.month.slice(5)}</text>
        </g>;
      })}
    </svg> : <div className="empty compact">Monthly claim data is unavailable.</div>}
  </div>;
}

function RiskDistribution({ data = {} }) {
  const categories = [
    ['high', 'High', 'risk-high'],
    ['medium', 'Medium', 'risk-medium'],
    ['low', 'Low', 'risk-low'],
    ['unassessed', 'Unassessed', 'risk-unassessed'],
  ];
  const maximum = Math.max(1, ...categories.map(([key]) => data[key] || 0));
  return <div className="distribution-chart">
    {categories.map(([key, label, style]) => {
      const count = data[key] || 0;
      return <div className="distribution-row" key={key} title={`${label}: ${count} claims`}>
        <span>{label}</span><div className="distribution-track"><i className={style} style={{ width: `${(count / maximum) * 100}%` }} /></div><b>{count}</b>
      </div>;
    })}
  </div>;
}

function ProviderUsageChart({ providers = [] }) {
  const maximum = Math.max(1, ...providers.map((item) => item.run_count || 0));
  const costMaximum = Math.max(0, ...providers
    .filter((item) => item.cost_available && item.estimated_cost_usd != null)
    .map((item) => Number(item.estimated_cost_usd) || 0));
  if (!providers.length) return <div className="empty compact">No provider usage recorded yet.</div>;
  return <div className="provider-analytics">
    {providers.map((item) => <div className="provider-usage" key={item.provider}>
      <div className="provider-usage-head"><b>{item.provider}</b><span>{item.run_count} runs · {item.success_count} successful</span></div>
      <div className="provider-track" title={`${item.run_count} runs`}><i style={{ width: `${(item.run_count / maximum) * 100}%` }} /></div>
      <div className="provider-cost">
        <span>Known cost</span>
        {item.cost_available && item.estimated_cost_usd != null
          ? <><div className="provider-track cost" title={`Known cost ${usd(item.estimated_cost_usd)}`}><i style={{ width: `${costMaximum ? (item.estimated_cost_usd / costMaximum) * 100 : 0}%` }} /></div><b>{usd(item.estimated_cost_usd)}</b></>
          : <b className="cost-unavailable">Unavailable · {item.unknown_cost_attempts} unresolved attempt(s)</b>}
      </div>
    </div>)}
  </div>;
}

function ModelRunRow({ run }) {
  const usage = run.usage_status === 'provider_reported'
    ? `Provider-reported token usage · ${run.input_tokens} input / ${run.output_tokens} output`
    : run.usage_status === 'estimated'
      ? `Estimated token usage · ${run.input_tokens} input / ${run.output_tokens} output`
      : run.usage_status === 'unavailable'
        ? 'Token usage unavailable'
        : `Token usage source unknown · ${run.input_tokens} input / ${run.output_tokens} output`;
  const executionStatus = run.execution_status || (run.success ? 'success' : 'failed');
  const statusLabel = { success: 'Succeeded', failed: 'Failed', pending: 'Pending / interrupted' }[executionStatus] || executionStatus;
  return <div className="run-row">
    <div>
      <b>{run.provider} · {run.model}</b>
      <small>Claim {run.claim_id || '—'} · {run.stage} · {when(run.created_at)}</small>
      <small>Analysis session · {run.analysis_session_id || 'historical, session not recorded'}</small>
      <small>{usage}</small>
      <small>{run.cost_usd != null ? `${run.cost_label || 'Estimated API cost'}: ${usd(run.cost_usd)}` : `${run.cost_label || 'Cost unavailable'}${run.cost_status ? ` (${run.cost_status})` : ''}`}</small>
      {run.error && <small className="error-text">{run.error}</small>}
    </div>
    <span>{run.latency_ms} ms</span>
    <span className={executionStatus === 'success' ? 'run-ok' : 'run-error'}>{statusLabel}</span>
  </div>;
}

function ClaimAIUsage({ usage, loading }) {
  if (loading && !usage) return <div className="empty compact">Loading recorded AI executions…</div>;
  if (!usage) return <div className="empty compact">Claim AI usage history is unavailable.</div>;
  const costText = (summary) => {
    if (!summary) return 'Unavailable';
    if (summary.execution_count === 0) return 'No recorded calls';
    if (summary.cost_complete) return usd(summary.total_cost_usd);
    return `Unavailable · ${summary.unknown_cost_attempts} unknown-cost attempt(s); known subtotal ${usd(summary.known_cost_subtotal_usd)}`;
  };
  return <div className="claim-ai-usage">
    <p>Includes all recorded calls for this claim, including retries and failed attempts. Costs come from backend accounting; configured rates are estimates.</p>
    <div className="budget-cards claim-ai-summary">
      <div><small>Claim analysis total</small><b>{costText(usage.analysis_total)}</b></div>
      <div><small>Extraction cost</small><b>{costText(usage.stages.extraction)}</b></div>
      <div><small>Independent verification cost</small><b>{costText(usage.stages.verification)}</b></div>
    </div>
    {usage.analysis_sessions?.length
      ? usage.analysis_sessions.map((session) => <section className="claim-analysis-session" key={session.analysis_session_id || 'legacy'}>
        <div className="claim-session-heading">
          <b>{session.analysis_session_id ? `Analysis session ${session.analysis_session_id}` : 'Historical runs · session ID not recorded'}</b>
          <small>{when(session.started_at)} · {session.analysis_total.execution_count} execution(s)</small>
        </div>
        <div className="budget-cards claim-ai-summary">
          <div><small>Session total</small><b>{costText(session.analysis_total)}</b></div>
          <div><small>Extraction</small><b>{costText(session.stages.extraction)}</b></div>
          <div><small>Independent verification</small><b>{costText(session.stages.verification)}</b></div>
        </div>
        <div className="run-list claim-run-list">
          {session.executions.map((run) => <ModelRunRow key={run.id} run={run} />)}
          {!session.executions.length && <div className="empty compact">No model executions were recorded in this session.</div>}
        </div>
      </section>)
      : <div className="empty compact">No model executions recorded for this claim yet.</div>}
  </div>;
}

function WorkflowTimeline({ claim }) {
  const hasExtraction = Boolean(claim.extracted_data && Object.keys(claim.extracted_data).length);
  const hasVerification = Boolean(claim.verification && Object.keys(claim.verification).length);
  const policyStatus = claim.policy_validation?.status;
  const humanFinished = ['approved', 'rejected'].includes(claim.status);
  const stages = [
    ['Extraction', hasExtraction ? 'complete' : 'pending'],
    ['Independent verification', !hasVerification ? 'pending' : claim.verification.agrees ? 'complete' : 'review'],
    ['Policy validation', !policyStatus ? 'pending' : ['valid', 'invalid'].includes(policyStatus) ? 'complete' : 'review'],
    ['Risk assessment', claim.fraud_assessment ? 'complete' : 'pending'],
    ['Human review', humanFinished ? 'complete' : ['under_review', 'needs_information'].includes(claim.status) ? 'review' : 'pending'],
  ];
  return <ol className="workflow-timeline" aria-label="Claim processing timeline">
    {stages.map(([label, status], index) => <li className={`workflow-step ${status}`} key={label}>
      <span className="workflow-node">{status === 'complete' ? <CheckCircle2 size={15} /> : status === 'review' ? <AlertTriangle size={15} /> : <Clock3 size={15} />}</span>
      <div><b>{label}</b><small>{status === 'complete' ? 'Completed' : status === 'review' ? 'Reviewer attention' : 'Pending'}</small></div>
      {index < stages.length - 1 && <span className="workflow-connector" aria-hidden="true" />}
    </li>)}
  </ol>;
}

function PolicyAssessmentCard({ assessment }) {
  if (!assessment) return <section className="assessment-card"><div className="section-title">Policy validation</div><p className="muted">Not assessed yet. Run claim analysis to validate available policy information.</p></section>;
  const coverage = assessment.coverage;
  return <section className="assessment-card">
    <div className="assessment-heading"><div><div className="section-title">Policy validation</div><p>{assessment.message}</p></div><span className={`assessment-pill ${assessment.status}`}>{assessment.status.replaceAll('_', ' ')}</span></div>
    {assessment.source_label && <div className="source-note">{assessment.source_label}</div>}
    <div className="policy-checks">{(assessment.checks || []).map((check) => <div className="policy-check" key={check.code}>
      <span className={`check-mark ${check.status}`}>{check.status === 'pass' ? '✓' : check.status === 'fail' ? '!' : '?'}</span>
      <div><b>{check.label}</b><small>{check.detail}</small></div>
    </div>)}</div>
    {coverage && <div className="coverage-breakdown">
      <div><small>Coverage type</small><b>{coverage.coverage_type || 'Unavailable'}</b></div>
      <div><small>Deductible</small><b>{money(coverage.deductible_inr)}</b></div>
      <div><small>Coverage limit</small><b>{money(coverage.coverage_limit_inr)}</b></div>
      <div><small>After deductible (illustrative)</small><b>{money(coverage.illustrative_amount_after_deductible_inr)}</b></div>
    </div>}
    {!assessment.authoritative && <p className="assessment-disclaimer">Policy terms are unavailable or synthetic. This result is not authoritative; human review is required.</p>}
  </section>;
}

function FraudRiskCard({ assessment }) {
  if (!assessment) return <section className="assessment-card"><div className="section-title">Fraud risk signals</div><p className="muted">Not assessed yet.</p></section>;
  const level = assessment.level || 'unassessed';
  return <section className="assessment-card">
    <div className="assessment-heading"><div><div className="section-title">Fraud risk signals</div><p>Explainable review indicators—not a finding of fraud.</p></div><span className={`risk-badge ${level}`}>{riskLabel(level)}</span></div>
    <div className={`risk-meter ${level}`} role="meter" aria-label={`Review risk ${riskLabel(level)}`} aria-valuemin="0" aria-valuemax="100" aria-valuenow={assessment.score || 0}>
      <i style={{ width: `${Math.min(100, Math.max(0, assessment.score || 0))}%` }} />
    </div>
    <div className="risk-meter-labels"><span>Low</span><b>{assessment.score ?? '—'} / 100</b><span>High</span></div>
    {assessment.indicators?.length ? <div className="risk-indicators">{assessment.indicators.map((item) => <article className={`risk-indicator ${item.severity}`} key={item.code}>
      <div><b>{item.title}</b><span>{riskLabel(item.severity)} signal</span></div><p>{item.explanation}</p>
      {item.evidence && <small>{typeof item.evidence === 'string' ? item.evidence : JSON.stringify(item.evidence)}</small>}
    </article>)}</div> : <p className="muted">No configured risk indicators were detected. This does not guarantee that fraud is absent.</p>}
    <p className="assessment-disclaimer">{assessment.disclaimer}</p>
  </section>;
}

const recommendationOutcomeLabels = {
  likely_eligible: 'Likely eligible',
  likely_ineligible: 'Likely ineligible',
  needs_human_review: 'Human review required',
  human_review: 'Human review required',
  eligible_for_approval: 'Legacy recommendation: potential eligibility',
  recommend_rejection: 'Legacy recommendation: potential ineligibility',
};

function readableValue(value, fallback = 'Not recorded') {
  if (value == null || value === '') return fallback;
  if (typeof value === 'string' || typeof value === 'number' || typeof value === 'boolean') return String(value);
  if (Array.isArray(value)) return value.map((item) => readableValue(item, '')).filter(Boolean).join(', ') || fallback;
  return fallback;
}

function readableIssue(issue) {
  if (typeof issue === 'string') return issue;
  if (!issue || typeof issue !== 'object') return readableValue(issue, 'Issue details unavailable');
  const label = issue.field || issue.code || issue.label;
  const detail = issue.reason || issue.detail || issue.message || issue.explanation;
  return [label, detail].filter((value) => typeof value === 'string' && value.trim()).join(': ')
    || 'Issue details unavailable';
}

function evidenceVerificationLabel(item) {
  const verifiedBy = Array.isArray(item.verified_by) ? item.verified_by : [];
  const hasKnownVerifier = verifiedBy.some((source) => (
    source === 'document_provenance' || source === 'independent_verification'
  ));
  if (!item.filename || !item.quote) return 'Unverified · source reference unavailable';
  if (item.verified === false || item.verification_status === 'unverified') return 'Unverified evidence';
  if (verifiedBy.includes('document_provenance') && verifiedBy.includes('independent_verification')) {
    return 'Verified by document provenance and independent verification';
  }
  if (item.verified === true) return 'Verified source evidence';
  if (verifiedBy.includes('independent_verification')) return 'Independently verified reference';
  if (verifiedBy.includes('document_provenance')) return 'Document source verified · independent reference not recorded';
  if (item.verified === true) return 'Verified source evidence';
  if (!hasKnownVerifier && item.verified !== true) return 'Unverified · verification source not recognized';
  return 'Verification status not recorded';
}

function EvidenceItem({ item }) {
  const verifiedBy = Array.isArray(item.verified_by) ? item.verified_by : [];
  const hasKnownVerifier = verifiedBy.some((source) => (
    source === 'document_provenance' || source === 'independent_verification'
  ));
  const isUnverified = item.verified === false || item.verification_status === 'unverified'
    || !item.filename || !item.quote || (!hasKnownVerifier && item.verified !== true);
  const confidence = item.confidence == null ? null : Number(item.confidence);
  return <article className={`recommendation-evidence ${isUnverified ? 'unverified' : 'verified'}`}>
    <div className="recommendation-evidence-heading">
      <b>{readableValue(item.field, 'Claim field').replaceAll('_', ' ')}</b>
      <span className={`evidence-verification ${isUnverified ? 'unverified' : 'verified'}`}>
        {evidenceVerificationLabel(item)}
      </span>
    </div>
    <dl>
      <div><dt>Extracted value</dt><dd>{readableValue(item.value)}</dd></div>
      <div><dt>Source document</dt><dd>{item.filename || 'Source filename unavailable'}</dd></div>
      {item.document_id != null && <div><dt>Document ID</dt><dd>#{readableValue(item.document_id)}</dd></div>}
      {item.page_number != null && Number(item.page_number) > 0 && <div><dt>Page</dt><dd>{readableValue(item.page_number)}</dd></div>}
      {Number.isFinite(confidence) && <div><dt>Evidence confidence</dt><dd>{Math.round(confidence * 100)}%</dd></div>}
    </dl>
    {item.quote
      ? <blockquote>{item.quote}</blockquote>
      : <p className="source-unavailable">Evidence quote unavailable; no citation has been inferred.</p>}
  </article>;
}

function ReviewerDecisionSummary({ decision }) {
  const labels = {
    pending: 'Pending reviewer decision',
    approve: 'Approved by reviewer',
    reject: 'Rejected by reviewer',
    request_information: 'Information requested by reviewer',
  };
  const value = typeof decision === 'string' && decision.trim()
    ? labels[decision] || decision.replaceAll('_', ' ')
    : 'Not recorded';
  return <aside className="reviewer-decision-summary" aria-label="Actual reviewer decision">
    <small>Actual reviewer decision</small>
    <b>{value}</b>
  </aside>;
}

function ClaimIssueResolutionPanel({ claim, authEnabled, authRole, busy, onResolve }) {
  const [drafts, setDrafts] = useState({});
  const unresolvedIssues = Array.isArray(claim.issues)
    ? claim.issues.filter((issue) => typeof issue === 'string') : [];
  const resolvedIssues = Array.isArray(claim.issue_history)
    ? claim.issue_history.filter((item) => item?.status === 'resolved') : [];
  const canResolve = !authEnabled || ['reviewer', 'admin'].includes(authRole);

  function updateDraft(issue, key, value) {
    setDrafts((current) => ({
      ...current,
      [issue]: { ...(current[issue] || {}), [key]: value },
    }));
  }

  async function submitResolution(event, issue) {
    event.preventDefault();
    const draft = drafts[issue] || {};
    const resolved = await onResolve(issue, draft.note || '', draft.basis || '');
    if (resolved) {
      setDrafts((current) => {
        const next = { ...current };
        delete next[issue];
        return next;
      });
    }
  }

  return <section className="issue-resolution-panel" aria-labelledby="issue-resolution-title">
    <div className="issue-resolution-heading">
      <div>
        <h3 id="issue-resolution-title">Issue resolution</h3>
        <p>Issues remain open until an authorized reviewer records a resolution. Final decisions stay separate.</p>
      </div>
      {unresolvedIssues.length > 0 && <span className="issue-count">{unresolvedIssues.length} unresolved</span>}
    </div>
    <section className="issue-list unresolved-issue-list" aria-labelledby="unresolved-issue-title">
      <h4 id="unresolved-issue-title">Unresolved issues</h4>
      {unresolvedIssues.length ? unresolvedIssues.map((issue, index) => {
        const draft = drafts[issue] || {};
        const factualConflict = /\b(conflict(?:ing|s)?|contradict(?:ion|ory|ions)?|disagree(?:ment|s|d)?|mismatch(?:es)?|discrepanc(?:y|ies))\b/i.test(issue);
        const noteId = `resolution-note-${claim.id}-${index}`;
        const basisId = `resolution-basis-${claim.id}-${index}`;
        return <article className="issue-record" key={`${issue}-${index}`}>
          <b>{issue}</b>
          {canResolve ? <form onSubmit={(event) => submitResolution(event, issue)}>
            <label htmlFor={noteId}>Resolution note (required)</label>
            <textarea
              id={noteId}
              required
              minLength={3}
              maxLength={4000}
              value={draft.note || ''}
              onChange={(event) => updateDraft(issue, 'note', event.target.value)}
              placeholder="Explain what was reviewed and why this issue is resolved."
            />
            {factualConflict && <>
              <label htmlFor={basisId}>Factual resolution basis (required)</label>
              <textarea
                id={basisId}
                required
                minLength={3}
                maxLength={4000}
                value={draft.basis || ''}
                onChange={(event) => updateDraft(issue, 'basis', event.target.value)}
                placeholder="Record the evidence or rationale used to resolve the conflict."
              />
            </>}
            <button className="secondary resolve-issue-button" type="submit" disabled={busy}>
              Record resolution
            </button>
          </form> : <p className="issue-permission-note">A reviewer or administrator must resolve this issue.</p>}
        </article>;
      }) : <p className="issue-empty">No unresolved issues.</p>}
    </section>
    <section className="issue-list resolved-issue-list" aria-labelledby="resolved-issue-title">
      <h4 id="resolved-issue-title">Resolved issue history</h4>
      {resolvedIssues.length ? resolvedIssues.map((item) => <article className="issue-record resolved" key={item.issue_id || `${item.issue}-${item.resolved_at}`}>
        <b>{item.issue || 'Issue text unavailable'}</b>
        <p>{item.resolution_note || 'No resolution note recorded.'}</p>
        {item.resolution_basis && <p><strong>Basis:</strong> {item.resolution_basis}</p>}
        <small>Resolved by {item.resolved_by || 'reviewer unavailable'} · <time dateTime={item.resolved_at || undefined}>{when(item.resolved_at)}</time></small>
      </article>) : <p className="issue-empty">No resolved issues recorded.</p>}
    </section>
  </section>;
}

function RecommendationCard({ recommendation, reviewerDecision }) {
  if (!recommendation || typeof recommendation !== 'object') {
    return <section className="recommendation-card needs_human_review">
      <div className="recommendation-header">
        <small>Decision support · not an approval or rejection</small>
        <h3>Recommendation unavailable</h3>
        <p className="muted">No recommendation details were recorded for this claim.</p>
      </div>
      <ReviewerDecisionSummary decision={reviewerDecision} />
      <b className="recommendation-foot">A human reviewer makes the final claim decision.</b>
    </section>;
  }

  const rawOutcome = typeof recommendation.outcome === 'string'
    ? recommendation.outcome
    : typeof recommendation.status === 'string' ? recommendation.status : '';
  const outcome = rawOutcome || 'needs_human_review';
  const outcomeLabel = recommendationOutcomeLabels[outcome]
    || `Recommendation: ${outcome.replaceAll('_', ' ')}`;
  const reasons = Array.isArray(recommendation.reasons) ? recommendation.reasons : [];
  const explanation = typeof recommendation.explanation === 'string' && recommendation.explanation.trim()
    ? recommendation.explanation
    : reasons.map(readableIssue).filter(Boolean).join(' ');
  const evidence = Array.isArray(recommendation.supporting_evidence) ? recommendation.supporting_evidence : [];
  const unresolvedIssues = Array.isArray(recommendation.unresolved_issues) ? recommendation.unresolved_issues : null;
  const verification = recommendation.verification_status && typeof recommendation.verification_status === 'object'
    ? recommendation.verification_status : null;
  const verifiedFields = Array.isArray(verification?.verified_fields) ? verification.verified_fields : [];
  const unverifiedFields = Array.isArray(verification?.unverified_fields) ? verification.unverified_fields : [];
  const contradictions = Array.isArray(verification?.contradictions) ? verification.contradictions : [];
  const missingEvidence = Array.isArray(verification?.missing_evidence) ? verification.missing_evidence : [];
  const classifications = Array.isArray(recommendation.document_classifications)
    ? recommendation.document_classifications : [];
  const policyChecks = Array.isArray(recommendation.policy_checks) ? recommendation.policy_checks : [];
  const riskAssessment = recommendation.risk_assessment && typeof recommendation.risk_assessment === 'object'
    ? recommendation.risk_assessment : null;
  const riskIndicators = Array.isArray(riskAssessment?.indicators) ? riskAssessment.indicators : [];
  const automaticDecision = typeof recommendation.automatic_decision_taken === 'boolean'
    ? recommendation.automatic_decision_taken ? 'Yes · recorded by API' : 'No'
    : 'Not recorded';
  const reviewRequired = typeof recommendation.review_required === 'boolean'
    ? recommendation.review_required ? 'Yes' : 'No'
    : 'Not recorded';

  return <section className={`recommendation-card ${outcome}`} aria-labelledby="recommendation-title">
    <div className="recommendation-header">
      <small>Decision support · not an approval or rejection</small>
      <span className={`recommendation-outcome ${outcome}`}>{outcomeLabel}</span>
      <h3 id="recommendation-title">Final recommendation</h3>
      <p className="recommendation-explanation">
        {explanation || 'No explanation was recorded for this recommendation.'}
      </p>
      <div className="recommendation-metadata">
        <span>Human review required: <b>{reviewRequired}</b></span>
        <span>Automatic decision taken: <b>{automaticDecision}</b></span>
      </div>
    </div>

    <div className="recommendation-details">
      <section className="recommendation-section" aria-labelledby="recommendation-evidence-title">
        <h4 id="recommendation-evidence-title">Supporting evidence</h4>
        {evidence.length
          ? <div className="recommendation-evidence-list">{evidence.map((item, index) => (
            <EvidenceItem key={`${item?.field || 'evidence'}-${item?.document_id ?? 'source'}-${index}`} item={item || {}} />
          ))}</div>
          : <p className="recommendation-empty">No source-linked supporting evidence was recorded.</p>}
      </section>

      <section className="recommendation-section unresolved-section" aria-labelledby="recommendation-issues-title">
        <h4 id="recommendation-issues-title">Unresolved issues</h4>
        {unresolvedIssues?.length
          ? <ul>{unresolvedIssues.map((issue, index) => <li key={index}>{readableIssue(issue)}</li>)}</ul>
          : unresolvedIssues
            ? <p className="recommendation-empty">No unresolved issues recorded.</p>
            : <p className="recommendation-empty">Unresolved issue details were not recorded for this recommendation.</p>}
      </section>

      <section className="recommendation-section" aria-labelledby="recommendation-verification-title">
        <h4 id="recommendation-verification-title">Independent verification</h4>
        {verification ? <>
          <p><b>Status:</b> {readableValue(verification.status, 'Not recorded').replaceAll('_', ' ')}</p>
          <p><b>Agrees with extraction:</b> {verification.agrees == null ? 'Not recorded' : verification.agrees ? 'Yes' : 'No'}</p>
          <p><b>Verified fields:</b> {verifiedFields.length ? verifiedFields.map((field) => readableValue(field)).join(', ') : 'None recorded'}</p>
          <p><b>Unverified fields:</b> {unverifiedFields.length ? unverifiedFields.map((field) => readableValue(field)).join(', ') : 'None recorded'}</p>
          {!!contradictions.length && <div><b>Contradictions</b><ul>{contradictions.map((item, index) => <li key={index}>{readableIssue(item)}</li>)}</ul></div>}
          {!!missingEvidence.length && <div><b>Missing evidence</b><ul>{missingEvidence.map((item, index) => <li key={index}>{readableIssue(item)}</li>)}</ul></div>}
        </> : <p className="recommendation-empty">Independent verification details were not recorded.</p>}
      </section>

      <section className="recommendation-section" aria-labelledby="recommendation-classification-title">
        <h4 id="recommendation-classification-title">Document classifications</h4>
        {classifications.length
          ? <div className="classification-list">{classifications.map((item, index) => <article className="classification-item" key={`${item?.document_id ?? 'document'}-${index}`}>
            <b>{item?.filename || 'Filename unavailable'}</b>
            <span>{readableValue(item?.document_type, 'Type not recorded').replaceAll('_', ' ')} · {readableValue(item?.status, 'Status not recorded').replaceAll('_', ' ')}</span>
            {item?.confidence != null && Number.isFinite(Number(item.confidence)) && <small>Confidence: {Math.round(Number(item.confidence) * 100)}%</small>}
            {item?.reason && <small>{item.reason}</small>}
          </article>)}</div>
          : <p className="recommendation-empty">Classification details were not recorded.</p>}
        <p className="classification-disclaimer">Document classification is a descriptive aid; it does not prove authenticity or policy coverage.</p>
      </section>

      {!!policyChecks.length && <section className="recommendation-section" aria-labelledby="recommendation-policy-title">
        <h4 id="recommendation-policy-title">Policy checks used in this recommendation</h4>
        <div className="recommendation-policy-checks">{policyChecks.map((check, index) => <article className="recommendation-policy-check" key={check?.code || index}>
          <b>{check?.label || check?.code || 'Policy check'} · {readableValue(check?.status, 'Not recorded').replaceAll('_', ' ')}</b>
          {check?.detail && <p>{check.detail}</p>}
          {Array.isArray(check?.source_evidence) && check.source_evidence.map((item, evidenceIndex) => <div className="policy-source-evidence" key={`${item?.document_id ?? 'source'}-${evidenceIndex}`}>
            <small>{item?.filename || 'Source filename unavailable'}{item?.document_id != null ? ` · Document #${item.document_id}` : ''}{item?.page_number != null ? ` · Page ${item.page_number}` : ''}</small>
            {item?.quote && <blockquote>{item.quote}</blockquote>}
          </div>)}
        </article>)}</div>
      </section>}

      {riskAssessment && <section className="recommendation-section" aria-labelledby="recommendation-risk-title">
        <h4 id="recommendation-risk-title">Risk indicators</h4>
        <p><b>Risk level:</b> {readableValue(riskAssessment.level, 'Not recorded')}</p>
        {riskIndicators.length
          ? <ul>{riskIndicators.map((item, index) => <li key={`${item?.code || 'indicator'}-${index}`}>
            <b>{item?.title || 'Review indicator'}</b>{item?.explanation ? `: ${item.explanation}` : ''}
          </li>)}</ul>
          : <p className="recommendation-empty">No risk indicators were recorded.</p>}
        {riskAssessment.disclaimer && <p className="risk-disclaimer">{riskAssessment.disclaimer}</p>}
      </section>}
    </div>

    <div className="recommendation-separation">
      <b>Recommendation only</b>
      <span>This is not a claim approval or rejection. A human reviewer makes the final decision.</span>
      <ReviewerDecisionSummary decision={reviewerDecision} />
    </div>
  </section>;
}

function HomeWorkflow() {
  const stages = [
    ['Document extraction', 'Evidence captured'],
    ['Independent verification', 'Second-model check'],
    ['Policy validation', 'Terms compared'],
    ['Risk assessment', 'Signals explained'],
    ['Human review', 'Decision stays with reviewer'],
  ];
  return <ol className="home-workflow" aria-label="Claim review workflow">
    {stages.map(([title, detail], index) => <li className="home-workflow-step" key={title}>
      <span className="home-workflow-number">{String(index + 1).padStart(2, '0')}</span>
      <div><b>{title}</b><small>{detail}</small></div>
      {index < stages.length - 1 && <span className="home-workflow-connector" aria-hidden="true" />}
    </li>)}
  </ol>;
}

function JsonValue({ value }) {
  const tokenPattern = /"(?:\\.|[^"\\])*"(?=\s*:)|"(?:\\.|[^"\\])*"|\b(?:true|false|null)\b|-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?/g;
  const nodes = [];
  let cursor = 0;
  let index = 0;
  for (const match of value.matchAll(tokenPattern)) {
    const [token] = match;
    if (match.index > cursor) nodes.push(value.slice(cursor, match.index));
    const isKey = /^\s*:/.test(value.slice(match.index + token.length));
    const kind = isKey ? 'json-key' : token.startsWith('"') ? 'json-string' : /^(true|false|null)$/.test(token) ? 'json-literal' : 'json-number';
    nodes.push(<span className={kind} key={index}>{token}</span>);
    cursor = match.index + token.length;
    index += 1;
  }
  if (cursor < value.length) nodes.push(value.slice(cursor));
  return nodes;
}

function JsonViewer({ value }) {
  const [copyStatus, setCopyStatus] = useState('');
  const formatted = useMemo(() => JSON.stringify(value, null, 2), [value]);

  async function copyJson() {
    try {
      if (!navigator.clipboard?.writeText) throw new Error('Clipboard access is unavailable.');
      await navigator.clipboard.writeText(formatted);
      setCopyStatus('Copied JSON');
    } catch {
      setCopyStatus('Clipboard unavailable; select and copy the JSON manually.');
    }
  }

  return <section className="json-viewer" aria-label="Extracted JSON">
    <div className="json-toolbar"><div><b>Structured extraction</b><small>Validated model output · formatted JSON</small></div><button className="secondary copy-json" onClick={copyJson} aria-label="Copy JSON">{copyStatus === 'Copied JSON' ? <CheckCircle2 size={15} /> : <Copy size={15} />} {copyStatus === 'Copied JSON' ? 'Copied' : 'Copy JSON'}</button></div>
    {copyStatus && <span className={`copy-status ${copyStatus === 'Copied JSON' ? 'success' : 'error'}`} role="status">{copyStatus}</span>}
    <pre className="json"><code><JsonValue value={formatted} /></code></pre>
  </section>;
}

export default function App() {
  const [claims, setClaims] = useState([]);
  const [selected, setSelected] = useState(null);
  const [metrics, setMetrics] = useState(null);
  const [policies, setPolicies] = useState([]);
  const [models, setModels] = useState([]);
  const [documents, setDocuments] = useState([]);
  const [stagedFiles, setStagedFiles] = useState([]);
  const [auditEvents, setAuditEvents] = useState([]);
  const [modelRuns, setModelRuns] = useState([]);
  const [claimAIUsage, setClaimAIUsage] = useState(null);
  const [claimAIUsageLoading, setClaimAIUsageLoading] = useState(false);
  const [budgetLiabilities, setBudgetLiabilities] = useState({ historical: [], current_month_unknown: [], reconciliations: [] });
  const [activity, setActivity] = useState([]);
  const [tab, setTab] = useState('home');
  const [query, setQuery] = useState('');
  const [filterStatus, setFilterStatus] = useState('');
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(false);
  const [uploadProgress, setUploadProgress] = useState(0);
  const [submissionStage, setSubmissionStage] = useState('');
  const [message, setMessage] = useState('');
  const [authEnabled, setAuthEnabled] = useState(false);
  const [authChecked, setAuthChecked] = useState(false);
  const [accessToken, setAccessToken] = useState('');
  const [authRole, setAuthRole] = useState('');
  const [loginForm, setLoginForm] = useState({ username: '', password: '' });
  const [aiProviders, setAiProviders] = useState([]);
  const [aiSelection, setAiSelection] = useState({ provider: 'groq', model: 'openai/gpt-oss-120b', routing_mode: 'automatic' });
  const [aiConnectionStatus, setAiConnectionStatus] = useState('Not configured');
  const [aiTesting, setAiTesting] = useState(false);
  const [aiSaving, setAiSaving] = useState(false);
  const selectionVersion = useRef(0);
  const newClaimSubmissionInProgress = useRef(false);

  function selectClaim(claim) {
    selectionVersion.current += 1;
    setSelected(claim);
  }

  const load = useCallback(async () => {
    if (authEnabled && !accessToken) return;
    const selectionVersionAtStart = selectionVersion.current;
    setLoading(true);
    try {
      const params = {};
      if (query.trim()) params.q = query.trim();
      if (filterStatus) params.status = filterStatus;
      const [claimResult, metricResult, modelResult, activityResult, runResult, liabilityResult, policyResult] = await Promise.all([
        api.get('/claims', { params }), api.get('/metrics'), api.get('/models'),
        api.get('/activity'), api.get('/model-runs'), api.get('/budget/liabilities'),
        api.get('/policies'),
      ]);
      setClaims(claimResult.data);
      setMetrics(metricResult.data);
      setModels(modelResult.data.configured_providers || []);
      setActivity(activityResult.data);
      setModelRuns(runResult.data);
      setBudgetLiabilities(liabilityResult.data);
      setPolicies(policyResult.data);
      if (selected && selectionVersion.current === selectionVersionAtStart) {
        const fresh = claimResult.data.find((claim) => claim.id === selected.id);
        if (fresh) setSelected(fresh);
      }
    } catch (error) {
      setMessage(error.response?.data?.detail || 'Cannot reach the API. Start FastAPI and check its database connection.');
    } finally {
      setLoading(false);
    }
  }, [accessToken, authEnabled, filterStatus, query, selected]);

  useEffect(() => {
    let active = true;
    api.get('/auth/status').then(({ data }) => {
      if (!active) return;
      setAuthEnabled(data.enabled); setAuthChecked(true);
      if (!data.enabled) load();
    }).catch(() => {
      if (!active) return;
      setAuthEnabled(false); setAuthChecked(true); load();
    });
    const expired = () => { setAccessToken(''); setAuthRole(''); setMessage('Session expired. Sign in again.'); };
    window.addEventListener('claimguard:auth-expired', expired);
    return () => { active = false; window.removeEventListener('claimguard:auth-expired', expired); };
  }, []); // public auth status decides if local demo or sign-in is required
  useEffect(() => { if (authChecked && authEnabled && accessToken) load(); }, [authChecked, authEnabled, accessToken]);
  useEffect(() => {
    let active = true;
    if (!selected) { setDocuments([]); setAuditEvents([]); setClaimAIUsage(null); return undefined; }
    Promise.all([
      api.get(`/claims/${selected.id}/documents`),
      api.get(`/claims/${selected.id}/audit`),
    ]).then(([docs, events]) => {
      if (active) { setDocuments(docs.data); setAuditEvents(events.data); }
    }).catch((error) => {
      if (active) setMessage(error.response?.data?.detail || 'Could not load claim documents and history.');
    });
    return () => { active = false; };
  }, [selected?.id, selected?.updated_at]);
  useEffect(() => {
    let active = true;
    if (!selected) { setClaimAIUsage(null); setClaimAIUsageLoading(false); return undefined; }
    setClaimAIUsageLoading(true);
    api.get(`/claims/${selected.id}/ai-usage`).then(({ data }) => {
      if (active) setClaimAIUsage(data);
    }).catch((error) => {
      if (active) {
        setClaimAIUsage(null);
        setMessage(error.response?.data?.detail || 'Could not load claim AI usage history.');
      }
    }).finally(() => {
      if (active) setClaimAIUsageLoading(false);
    });
    return () => { active = false; };
  }, [selected?.id, selected?.updated_at]);

  async function submitNewClaim(event) {
    event.preventDefault();
    if (newClaimSubmissionInProgress.current) return;
    if (!stagedFiles.length) {
      setMessage('Select at least one claim form or supporting document.');
      return;
    }
    newClaimSubmissionInProgress.current = true;
    setBusy(true);
    setUploadProgress(0);
    setSubmissionStage('creating');
    const selectionVersionAtStart = selectionVersion.current;
    let createdClaimId = null;
    try {
      const { data: draft } = await api.post('/claims', {});
      createdClaimId = draft.id;
      const payload = new FormData();
      stagedFiles.forEach((file) => payload.append('files', file));
      setSubmissionStage('uploading');
      const { data: uploadResult } = await api.post(`/claims/${draft.id}/documents/batch`, payload, {
        onUploadProgress: (progress) => {
          if (progress.total) setUploadProgress(Math.round(progress.loaded * 100 / progress.total));
        },
      });
      const uploadedDocuments = uploadResult.documents || [];
      if (uploadedDocuments.length !== stagedFiles.length) {
        throw new Error('The server did not confirm every selected document upload.');
      }
      const documentsNeedingReview = uploadedDocuments.filter((document) => (
        document.extraction_status !== 'extracted' || Number(document.characters_extracted) === 0
      ));
      if (documentsNeedingReview.length) {
        const details = documentsNeedingReview.map((document) => (
          `${document.filename}: ${document.extraction_error || (document.extraction_status || 'unknown extraction status').replaceAll('_', ' ')}`
        )).join(' ');
        const { data: savedDraft } = await api.get(`/claims/${draft.id}`);
        if (selectionVersion.current === selectionVersionAtStart) selectClaim(savedDraft);
        setStagedFiles([]);
        setMessage(`Documents were uploaded, but analysis was not started. Review required: ${details}`);
        await load();
        return;
      }

      setStagedFiles([]);
      setSubmissionStage('analyzing');
      setMessage('Documents uploaded. Extracting claim details and running independent verification…');
      const { data: analyzedClaim } = await api.post(`/claims/${draft.id}/analyze`);
      if (selectionVersion.current === selectionVersionAtStart) selectClaim(analyzedClaim);
      setMessage(['under_review', 'needs_information'].includes(analyzedClaim.status)
        ? 'Analysis finished; human review or additional information is required.'
        : 'Analysis finished. Review the extracted details and verification.');
      await load();
    } catch (error) {
      let detail = error.response?.data?.detail || error.message || 'Could not submit and analyze claim.';
      if (createdClaimId && selectionVersion.current === selectionVersionAtStart) {
        try {
          const { data: savedDraft } = await api.get(`/claims/${createdClaimId}`);
          selectClaim(savedDraft);
          if (error.response?.status === 422) {
            detail = `${detail} The draft and uploaded documents are available for review.`;
          }
        } catch {
          detail = `${detail} Draft claim #${createdClaimId} was created; reload the claim register to continue.`;
        }
      }
      setMessage(detail);
      await load();
    } finally {
      newClaimSubmissionInProgress.current = false;
      setBusy(false);
      setUploadProgress(0);
      setSubmissionStage('');
    }
  }

  async function signIn(event) {
    event.preventDefault(); setBusy(true); setMessage('');
    try {
      const { data } = await api.post('/auth/login', loginForm);
      setAuthToken(data.access_token); setAccessToken(data.access_token); setAuthRole(data.role);
      setLoginForm({ username: '', password: '' }); setMessage(`Signed in as ${data.role}.`);
    } catch (error) { setMessage(error.response?.data?.detail || 'Sign in failed.'); }
    finally { setBusy(false); }
  }

  function stageFiles(incoming) {
    const files = Array.from(incoming || []);
    if (!files.length) return;
    if (stagedFiles.length + files.length > 10) { setMessage('Upload no more than 10 documents in one batch.'); return; }
    if (files.some((file) => file.size > 12 * 1024 * 1024)) {
      setMessage('Each file must be 12 MB or smaller.'); return;
    }
    const allowed = /\.(pdf|docx|txt|png|jpe?g)$/i;
    const invalid = files.find((file) => !allowed.test(file.name));
    if (invalid) { setMessage(`Unsupported file type: ${invalid.name}`); return; }
    setStagedFiles((current) => {
      const seen = new Set(current.map((file) => `${file.name}:${file.size}:${file.lastModified}`));
      return [...current, ...files.filter((file) => {
        const key = `${file.name}:${file.size}:${file.lastModified}`;
        if (seen.has(key)) return false;
        seen.add(key); return true;
      })];
    });
    setMessage(selected
      ? 'Files staged. Review the previews, remove any file you do not want, then upload.'
      : 'Files selected. Review the previews, then submit to upload and analyze the claim.');
  }

  async function uploadDocuments() {
    const files = stagedFiles;
    if (!files.length || !selected) return;
    const payload = new FormData(); files.forEach((file) => payload.append('files', file));
    setBusy(true); setUploadProgress(0);
    try {
      const response = await api.post(`/claims/${selected.id}/documents/batch`, payload, {
        onUploadProgress: (progress) => setUploadProgress(progress.total ? Math.round(progress.loaded * 100 / progress.total) : 0),
      });
      const failed = response.data.documents.filter((doc) => doc.extraction_status !== 'extracted');
      setMessage(failed.length
        ? `Uploaded ${files.length} file(s); ${failed.length} need attention. Upload and text extraction do not mean AI verification succeeded.`
        : `Uploaded and extracted ${files.length} document(s). AI verification has not run yet.`);
      setStagedFiles([]);
      await refreshSelected();
    } catch (error) { setMessage(error.response?.data?.detail || 'Upload failed.'); }
    finally { setBusy(false); setUploadProgress(0); }
  }

  async function refreshSelected() {
    const selectionVersionAtStart = selectionVersion.current;
    await load();
    if (selected) {
      const [docs, events, claim] = await Promise.all([
        api.get(`/claims/${selected.id}/documents`), api.get(`/claims/${selected.id}/audit`), api.get(`/claims/${selected.id}`),
      ]);
      if (selectionVersion.current === selectionVersionAtStart) {
        setDocuments(docs.data); setAuditEvents(events.data); setSelected(claim.data);
      }
    }
  }

  async function analyzeClaim() {
    if (!selected) return;
    const selectionVersionAtStart = selectionVersion.current;
    setBusy(true); setMessage('Extracting evidence and requesting independent verification…');
    try {
      const result = await api.post(`/claims/${selected.id}/analyze`);
      if (selectionVersion.current === selectionVersionAtStart) setSelected(result.data);
      setMessage('Analysis completed. Review issues and verification before taking action.');
      await load();
    } catch (error) { setMessage(error.response?.data?.detail || 'Analysis failed safely.'); }
    finally { setBusy(false); }
  }

  async function review(action) {
    if (!selected) return;
    const reviewer = authEnabled ? authRole : window.prompt('Reviewer name for this local demo (this is not authentication):');
    if (!reviewer?.trim()) return;
    const confirm = action === 'request_information' || window.confirm(`Confirm reviewer action: ${action}?`);
    if (!confirm) return;
    const policy_basis = action === 'reject' ? window.prompt('Policy-supported reason for rejection (required):') : undefined;
    if (action === 'reject' && !policy_basis?.trim()) return;
    const notes = action === 'request_information' ? window.prompt('What information is needed?') : undefined;
    setBusy(true);
    try {
      const result = await api.post(`/claims/${selected.id}/decision`, { action, confirm: action !== 'request_information', policy_basis, notes }, { headers: { 'X-Actor': reviewer.trim() } });
      setMessage(`Saved reviewer action: ${result.data.decision}.`);
      await refreshSelected();
    } catch (error) { setMessage(error.response?.data?.detail || 'Decision blocked by backend rules.'); }
    finally { setBusy(false); }
  }

  async function resolveIssue(issue, resolutionNote, resolutionBasis) {
    if (!selected) return false;
    const selectionVersionAtStart = selectionVersion.current;
    const reviewer = authEnabled
      ? authRole
      : window.prompt('Reviewer name for this local demo (this is not authentication):');
    if (!reviewer?.trim()) return false;
    setBusy(true);
    try {
      const { data } = await api.post(
        `/claims/${selected.id}/issues/resolve`,
        {
          issue,
          resolution_note: resolutionNote,
          resolution_basis: resolutionBasis || undefined,
        },
        { headers: { 'X-Actor': reviewer.trim() } },
      );
      if (selectionVersion.current === selectionVersionAtStart) setSelected(data);
      setMessage('Issue resolution recorded. Any remaining issues still block final approval or rejection.');
      await refreshSelected();
      return true;
    } catch (error) {
      setMessage(error.response?.data?.detail || 'Issue resolution was not recorded.');
      return false;
    } finally {
      setBusy(false);
    }
  }

  const recommendationUnresolvedIssues = Array.isArray(selected?.final_recommendation?.unresolved_issues)
    ? selected.final_recommendation.unresolved_issues : [];
  const recommendationOutcome = selected?.final_recommendation?.outcome
    || selected?.final_recommendation?.status;
  const finalDecisionBlocked = Boolean(selected && (
    selected.status !== 'verified'
    || (Array.isArray(selected.issues) && selected.issues.length > 0)
    || recommendationUnresolvedIssues.length > 0
    || recommendationOutcome === 'needs_human_review'
  ));

  async function loadAIConfiguration() {
    try {
      const { data } = await api.get('/ai/providers');
      setAiProviders(data.providers || []);
      setAiSelection(data.selected);
      const selectedProvider = (data.providers || []).find((item) => item.provider === data.selected.provider);
      setAiConnectionStatus(selectedProvider?.configured ? 'Configured · not verified' : 'Not configured');
    } catch (error) {
      setAiConnectionStatus('Configuration unavailable');
      setMessage(error.response?.data?.detail || 'Could not load AI configuration.');
    }
  }

  function connectionErrorMessage(error) {
    const status = error.response?.status;
    const detail = error.response?.data?.detail;
    if (typeof detail === 'string' && detail.trim()) return detail;
    if (status === 401) return 'Invalid provider credentials (HTTP 401).';
    if (status === 403) return 'Provider access or permission denied (HTTP 403).';
    if (status === 404) return 'Selected provider model or endpoint is unavailable (HTTP 404).';
    if (status === 429) return 'Provider rate limit or quota reached (HTTP 429).';
    if (status === 504) return 'Provider request timed out.';
    if (status === 502) return 'Could not reach the provider or received an invalid response.';
    if (error.code === 'ECONNABORTED') return 'Provider connection timed out.';
    return 'Provider connection test failed.';
  }

  async function testAIConnection() {
    setAiTesting(true);
    setAiConnectionStatus('Testing connection');
    try {
      const { data } = await api.post('/ai/test-connection', aiSelection);
      setAiConnectionStatus(data.success ? 'Connected' : 'Connection failed');
      setMessage(data.message || 'Provider connection successful.');
    } catch (error) {
      const message = connectionErrorMessage(error);
      setAiConnectionStatus(message);
      setMessage(message);
    } finally {
      setAiTesting(false);
    }
  }

  async function saveAIConfiguration(event) {
    event.preventDefault();
    setAiSaving(true);
    try {
      const { data } = await api.put('/ai/configuration', aiSelection);
      setAiSelection({ provider: data.provider, model: data.model, routing_mode: data.routing_mode });
      setMessage('AI configuration saved and applied to subsequent claim analysis.');
      await loadAIConfiguration();
    } catch (error) {
      setMessage(error.response?.data?.detail || 'Could not save AI configuration.');
    } finally {
      setAiSaving(false);
    }
  }

  const stats = useMemo(() => metrics || {}, [metrics]);
  const pendingReviewCount = stats.under_review_claims != null && stats.needs_information_claims != null
    ? stats.under_review_claims + stats.needs_information_claims
    : null;
  const riskDistribution = stats.fraud_risk_distribution;
  const flaggedClaimCount = riskDistribution?.high != null && riskDistribution?.medium != null
    ? riskDistribution.high + riskDistribution.medium
    : null;
  const metricUnavailable = metrics === null && !loading;
  const newClaim = () => { selectClaim(null); setStagedFiles([]); setSubmissionStage(''); setUploadProgress(0); setTab('claims'); };

  if (!authChecked) return <div className="auth-shell"><div className="auth-card"><ShieldCheck /><h1>ClaimGuard</h1><p>Connecting to the API…</p></div></div>;
  if (authEnabled && !accessToken) return <div className="auth-shell"><form className="auth-card" onSubmit={signIn}><div className="brandmark"><ShieldCheck /></div><h1>ClaimGuard</h1><p>Sign in with an account configured by the project administrator.</p>{message && <div className="toast">{message}</div>}<label>Username<input required autoComplete="username" value={loginForm.username} onChange={(event) => setLoginForm({ ...loginForm, username: event.target.value })} /></label><label>Password<input required type="password" autoComplete="current-password" value={loginForm.password} onChange={(event) => setLoginForm({ ...loginForm, password: event.target.value })} /></label><button className="primary" disabled={busy}>Sign in</button></form></div>;

  return <div className="app">
    <aside className="sidebar">
      <div className="brand"><div className="brandmark"><ShieldCheck /></div><div><b>CLAIMGUARD</b><small>AI CLAIM INTELLIGENCE</small></div></div>
      <div className="side-label">WORKSPACE</div>
      <button className={tab === 'home' ? 'nav active' : 'nav'} aria-current={tab === 'home' ? 'page' : undefined} onClick={() => setTab('home')}><ShieldCheck /> Home</button>
      <button className={tab === 'claims' ? 'nav active' : 'nav'} aria-label="Claims workspace" aria-current={tab === 'claims' ? 'page' : undefined} onClick={() => setTab('claims')}><FileText /> Claims <span>{stats.claims_total ?? claims.length}</span></button>
      <button className={tab === 'monitoring' ? 'nav active' : 'nav'} onClick={() => setTab('monitoring')}><Activity /> AI monitoring</button>
      <button className={tab === 'settings' ? 'nav active' : 'nav'} onClick={() => { setTab('settings'); loadAIConfiguration(); }}><Settings2 /> Settings</button>
      <div className="side-bottom"><div className="secure"><ShieldCheck size={16} /><span>Backend-controlled AI<br /><small>Provider credentials stay server-side</small></span></div><small>CA4 · Decision support only</small></div>
    </aside>

    <main className="main">
      <header className="topbar"><div><div className="eyebrow">CLAIMGUARD / CLAIM INTELLIGENCE</div><h1>{tab === 'home' ? 'Home' : tab === 'claims' ? 'Claims workspace' : tab === 'settings' ? 'AI configuration' : 'AI monitoring'}</h1></div><div className="head-actions">{authEnabled && <span className="role-label">{authRole}</span>}{['home', 'claims'].includes(tab) && <button className="primary" onClick={newClaim}><Plus size={16} /> New claim</button>}{authEnabled && <button className="secondary" onClick={() => { setAuthToken(null); setAccessToken(''); setAuthRole(''); }}>Sign out</button>}<button className="iconbtn" onClick={load} aria-label="Refresh dashboard"><RefreshCw size={17} /></button></div></header>
      {message && <div className="toast" role="status" aria-live="polite" onClick={() => setMessage('')}>{message}<span aria-hidden="true">×</span></div>}

      {tab === 'home' && <>
        <section className="hero-panel">
          <div className="hero-copy"><span className="hero-kicker">WELCOME TO CLAIMGUARD</span><h2>Smarter Claims.<br /><em>Safer Decisions.</em></h2><p>Bring document evidence, independent verification, policy checks and explainable risk signals together—so every claim is ready for thoughtful human review.</p><div className="hero-actions"><button className="primary" onClick={() => setTab('claims')}>Start Reviewing Claims <ChevronRight size={16} /></button><span><ShieldCheck size={15} /> Human-led decisions, evidence-first</span></div></div>
          <div className="hero-visual" aria-hidden="true"><div className="hero-orbit orbit-one" /><div className="hero-orbit orbit-two" /><div className="hero-glow" /><div className="hero-shield"><ShieldCheck size={76} strokeWidth={1.15} /></div><i className="hero-spark spark-one" /><i className="hero-spark spark-two" /><i className="hero-spark spark-three" /></div>
          <div className="hero-index"><b>01</b><span>REVIEW · VERIFY · DECIDE</span></div>
        </section>
        <section className="stats overview-stats" aria-label="Claim summary">
          <Stat title="Total claims" value={stats.claims_total ?? (metricUnavailable ? 'Unavailable' : '—')} icon={<FileText />} tone="orange" loading={metrics === null && loading} />
          <Stat title="Pending reviews" value={pendingReviewCount ?? (metricUnavailable ? 'Unavailable' : '—')} icon={<Clock3 />} tone="gold" loading={metrics === null && loading} />
          <Stat title="Verified claims" value={stats.verified_claims ?? (metricUnavailable ? 'Unavailable' : '—')} icon={<CheckCircle2 />} tone="sage" loading={metrics === null && loading} />
          <Stat title="Flagged claims" value={flaggedClaimCount ?? (metricUnavailable ? 'Unavailable' : '—')} detail="Medium/high signals · not proof of fraud" icon={<AlertTriangle />} tone="rose" loading={metrics === null && loading} />
        </section>
        <div className="analytics-grid">
          <section className="panel analytics-panel"><div className="panel-head"><div><h2>Monthly claim trend</h2><p>Created claims · trailing 12 months</p></div><span className="analytics-icon"><Activity size={17} /></span></div><ClaimsTrend data={stats.monthly_claim_trends || []} /></section>
          <section className="panel analytics-panel"><div className="panel-head"><div><h2>Fraud risk distribution</h2><p>Review indicators only · not proof of fraud</p></div><span className="analytics-icon violet"><ShieldCheck size={17} /></span></div><RiskDistribution data={stats.fraud_risk_distribution || {}} /></section>
        </div>
        <section className="panel provider-overview"><div className="panel-head"><div><h2>AI provider usage and cost</h2><p>Known cost is visualized only when every run has a resolved cost.</p></div><span className="analytics-icon"><BrainCircuit size={17} /></span></div><ProviderUsageChart providers={stats.provider_usage || []} /></section>
        <section className="panel home-workflow-panel"><div className="panel-head"><div><h2>From evidence to human decision</h2><p>A transparent, review-first process for every claim</p></div><span className="count">5 REVIEW STAGES</span></div><HomeWorkflow /></section>
        <section className="panel home-activity-panel">
          <div className="panel-head"><div><h2>Recent claim activity</h2><p>Latest audit events from the claims workspace</p></div><button className="text-link" onClick={() => setTab('claims')}>Open Claims <ChevronRight size={15} /></button></div>
          <div className="home-activity"><ActivityList events={activity.filter((event) => event.claim_id)} loading={metrics === null && loading} unavailable={metricUnavailable} /></div>
        </section>
        <section className="panel policy-library">
          <div className="panel-head"><div><h2>Demo policy library</h2><p>Synthetic records for demonstration only; never authoritative coverage</p></div><span className="count">{policies.length} SAMPLE POLICIES</span></div>
          <div className="demo-policy-grid">{policies.map((policy) => <article className="demo-policy" key={policy.policy_number}>
            <div><span className="demo-tag">SYNTHETIC</span><b>{policy.policy_number}</b></div><p>{policy.coverage_type.replaceAll('_', ' ')} · {policy.vehicle_make}</p><small>{policy.effective_date} — {policy.expiry_date}</small><div className="demo-policy-values"><span>Limit <b>{money(policy.coverage_limit_inr)}</b></span><span>Deductible <b>{money(policy.deductible_inr)}</b></span></div>
          </article>)}{!policies.length && <div className="empty compact">No sample policy records are available.</div>}</div>
        </section>
      </>}

      {tab === 'claims' && <>
        <section className="stats">
          <Stat title="Claims processed" value={stats.claims_processed ?? '—'} icon={<FileText />} />
          <Stat title="Needs information" value={stats.needs_information_claims ?? 0} icon={<Clock3 />} />
          <Stat title="Under review" value={stats.under_review_claims ?? 0} icon={<ShieldCheck />} />
          <Stat title="Approved" value={stats.approved_claims ?? 0} icon={<CheckCircle2 />} />
        </section>
        <section className="stats secondary-stats">
          <Stat title="Pending" value={stats.pending_claims ?? 0} icon={<Clock3 />} />
          <Stat title="Processing" value={stats.processing_claims ?? 0} icon={<Activity />} />
          <Stat title="Verified" value={stats.verified_claims ?? 0} icon={<ShieldCheck />} />
          <Stat title="Rejected" value={stats.rejected_claims ?? 0} icon={<AlertTriangle />} />
        </section>
        <div className="workspace">
          <section className="panel list-panel">
            <div className="panel-head"><div><h2>Claim register</h2><p>Search and filter persisted claims</p></div><span className="count">{claims.length} RECORDS</span></div>
            <div className="list-tools"><label><Search size={15} /><input value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Search claimant or policy" onKeyDown={(event) => event.key === 'Enter' && load()} /></label><select value={filterStatus} onChange={(event) => setFilterStatus(event.target.value)}><option value="">All statuses</option>{['draft', 'uploaded', 'processing', 'needs_information', 'under_review', 'verified', 'approved', 'rejected'].map((status) => <option key={status} value={status}>{status.replaceAll('_', ' ')}</option>)}</select><button className="secondary" onClick={load}>Search</button></div>
            <div className="claim-list">{loading && !claims.length ? <div className="claim-skeletons" aria-label="Loading claims"><i /><i /><i /></div> : claims.map((claim) => <button key={claim.id} className={`claim-row ${selected?.id === claim.id ? 'chosen' : ''}`} onClick={() => { selectClaim(claim); setStagedFiles([]); }}><div className="claim-icon"><FileText size={18} /></div><div className="claim-info"><b>{claim.claimant_name || 'Claimant not provided'}</b><small>{claim.policy_number || 'Policy not provided'} · #{claim.id}</small></div><div className="claim-right"><span className={statusClass(claim.status)}>{(claim.status || 'draft').replaceAll('_', ' ')}</span><b>{money(claim.claim_amount)}</b></div></button>)}{!loading && !claims.length && <div className="empty">No claims match this search. Create a claim or adjust the filters.</div>}</div>
          </section>

          <section className="panel detail-panel">
            <div className="panel-head"><div><h2>{selected ? `Claim #${selected.id}` : 'New claim intake'}</h2><p>{selected ? 'Claim information, evidence and review history' : 'Upload the claim form and supporting documents to begin analysis'}</p></div>{selected && <span className={statusClass(selected.status)}>{(selected.status || '').replaceAll('_', ' ')}</span>}</div>
            {!selected ? <form className="claim-form" onSubmit={submitNewClaim} aria-busy={busy}>
              <div
                className="dropzone"
                onDragOver={(event) => event.preventDefault()}
                onDrop={(event) => { event.preventDefault(); stageFiles(event.dataTransfer.files); }}
              >
                <Upload size={20} />
                <b>Upload a claim form and supporting documents</b>
                <small>PDF, DOCX, TXT, PNG, JPG or JPEG · up to 10 files · 12 MB each</small>
                <label className="secondary file-picker">
                  Browse files
                  <input
                    type="file"
                    aria-label="Select claim documents"
                    accept=".pdf,.docx,.txt,.png,.jpg,.jpeg"
                    multiple
                    disabled={busy}
                    onChange={(event) => { stageFiles(event.target.files); event.target.value = ''; }}
                  />
                </label>
              </div>
              {!!stagedFiles.length && <div className="staged-list">
                <div className="section-title">Selected documents ({stagedFiles.length}/10)</div>
                {stagedFiles.map((file, index) => <div className="staged-file" key={`${file.name}-${file.lastModified}-${index}`}>
                  <FilePreview file={file} />
                  <div><b>{file.name}</b><small>{Math.ceil(file.size / 1024)} KB</small></div>
                  <button
                    type="button"
                    className="iconbtn"
                    disabled={busy}
                    aria-label={`Remove ${file.name}`}
                    onClick={() => setStagedFiles((current) => current.filter((_, item) => item !== index))}
                  >×</button>
                </div>)}
              </div>}
              {busy && <div className="submission-progress" role="status" aria-live="polite">
                <b>{submissionStage === 'creating'
                  ? 'Creating claim draft…'
                  : submissionStage === 'uploading'
                    ? 'Uploading documents…'
                    : 'Analyzing claim and verifying extracted details…'}</b>
                {submissionStage === 'uploading' && <span>{uploadProgress}%</span>}
                {submissionStage === 'uploading' && <div className="progress"><span style={{ width: `${uploadProgress}%` }} /></div>}
              </div>}
              <button className="primary" type="submit" disabled={busy || !stagedFiles.length}>
                {busy ? 'Processing claim…' : 'Submit and Analyze Claim'}
              </button>
            </form> : <div className="detail-content">
              <div className="detail-grid"><Info label="Claimant" value={selected.claimant_name || 'Not provided'} /><Info label="Policy number" value={selected.policy_number || 'Not provided'} /><Info label="Incident date" value={selected.incident_date || 'Not provided'} /><Info label="Claim amount" value={money(selected.claim_amount)} /></div>
              <div className="description">{selected.incident_description || 'No incident description provided.'}</div>
              <ClaimIssueResolutionPanel
                claim={selected}
                authEnabled={authEnabled}
                authRole={authRole}
                busy={busy}
                onResolve={resolveIssue}
              />
              <div className="section-title">Claim processing timeline</div><WorkflowTimeline claim={selected} />
              <div className="section-title">Supporting documents</div>
              <div className="dropzone" onDragOver={(event) => event.preventDefault()} onDrop={(event) => { event.preventDefault(); stageFiles(event.dataTransfer.files); }}>
                <Upload size={19} /><b>Drop supporting documents here</b><small>PDF, DOCX, TXT, PNG, JPG or JPEG · up to 12 MB each</small>
                <label className="secondary upload">Browse files<input type="file" accept=".pdf,.docx,.txt,.png,.jpg,.jpeg" multiple disabled={busy} onChange={(event) => { stageFiles(event.target.files); event.target.value = ''; }} /></label>
              </div>
              {!!stagedFiles.length && <div className="staged-list"><div className="section-title">Ready to upload ({stagedFiles.length})</div>{stagedFiles.map((file, index) => <div className="staged-file" key={`${file.name}-${file.lastModified}-${index}`}><FilePreview file={file} /><div><b>{file.name}</b><small>{Math.ceil(file.size / 1024)} KB</small></div><button className="iconbtn" disabled={busy} aria-label={`Remove ${file.name}`} onClick={() => setStagedFiles((current) => current.filter((_, item) => item !== index))}>×</button></div>)}<button className="primary" onClick={uploadDocuments} disabled={busy}>{busy ? `Uploading ${uploadProgress}%` : `Upload ${stagedFiles.length} file(s)`}</button></div>}
              <div className="actions"><button className="primary" onClick={analyzeClaim} disabled={busy}><BrainCircuit size={16} /> Analyze claim</button></div>
              {uploadProgress > 0 && <div className="progress" aria-label={`Upload ${uploadProgress}%`}><span style={{ width: `${uploadProgress}%` }} /></div>}
              <p className="classification-disclaimer document-classification-disclaimer">Document type is descriptive only; it does not prove authenticity or policy coverage.</p>
              <div className="document-list">{documents.map((doc, index) => {
                const confidence = doc.classification_confidence == null ? null : Number(doc.classification_confidence);
                return <div className="document-row" key={doc.id ?? `${doc.filename || 'document'}-${index}`}>
                  <FileText size={16} />
                  <div>
                    <b>{doc.filename || 'Filename unavailable'}</b>
                    <small>{doc.id != null ? `Document #${doc.id} · ` : ''}{doc.size_bytes == null ? 'Size unavailable' : `${Math.ceil(doc.size_bytes / 1024)} KB`} · {doc.characters_extracted ?? 0} extracted characters · {readableValue(doc.extraction_status, 'extraction status unavailable').replaceAll('_', ' ')}</small>
                    <small>Type: {readableValue(doc.document_type, 'not recorded').replaceAll('_', ' ')} · Classification: {readableValue(doc.classification_status, 'not recorded').replaceAll('_', ' ')}</small>
                    {Number.isFinite(confidence) && <small>Classification confidence: {Math.round(confidence * 100)}%</small>}
                    {doc.classification_reason && <small>{doc.classification_reason}</small>}
                    {doc.extraction_error && <small className="error-text">{doc.extraction_error}</small>}
                  </div>
                  {doc.id != null && <button className="iconbtn" title={`Download ${doc.filename || 'document'}`} onClick={() => window.open(`${api.defaults.baseURL}/claims/${selected.id}/documents/${doc.id}/file`, '_blank', 'noopener')}><Download size={15} /></button>}
                </div>;
              })}{!documents.length && <div className="empty compact">No documents attached.</div>}</div>
              <div className="section-title">AI extraction and independent verification</div>
              {selected.extracted_data && Object.keys(selected.extracted_data).length > 0 ? <JsonViewer key={selected.id} value={selected.extracted_data} /> : <div className="empty compact">No analysis saved yet. Add evidence, then select Analyze claim.</div>}
              {selected.verification && Object.keys(selected.verification).length > 0 && <div className="verify"><b>{selected.verification.agrees ? 'Independent verification agrees' : 'Verification requires attention'}</b><p>{selected.verification.notes}</p><small>Provider: {selected.verification.verification_provider || 'unavailable'} · Prompt: {selected.verification.prompt_version || '—'}</small></div>}
              <div className="section-title">AI usage and cost history</div>
              <ClaimAIUsage usage={claimAIUsage} loading={claimAIUsageLoading} />
              <div className="assessment-grid"><PolicyAssessmentCard assessment={selected.policy_validation} /><FraudRiskCard assessment={selected.fraud_assessment} /></div>
              <RecommendationCard recommendation={selected.final_recommendation} reviewerDecision={selected.decision} />
              <div className="review-actions">
                <div className="section-title">Human review</div>
                <p>{authEnabled ? `Signed in as ${authRole}; backend role checks are enforced.` : 'Demo actor names are caller supplied and are not authentication. Consequential actions require a human and backend rules.'}</p>
                {finalDecisionBlocked && <p className="decision-blocked" aria-live="polite">Unresolved issues or incomplete verification still prevent final approval or rejection. Resolve issues explicitly and re-analyze if the underlying evidence changes.</p>}
                <button onClick={() => review('approve')} className="approve" disabled={busy || finalDecisionBlocked || (authEnabled && !['reviewer', 'admin'].includes(authRole))}><CheckCircle2 size={15} /> Approve</button>
                <button onClick={() => review('reject')} className="reject" disabled={busy || finalDecisionBlocked || (authEnabled && !['reviewer', 'admin'].includes(authRole))}>Reject</button>
                <button onClick={() => review('request_information')} className="secondary" disabled={busy || (authEnabled && !['reviewer', 'admin'].includes(authRole))}>Request information</button>
              </div>
              <section className="activity-panel claim-activity"><h3>Claim activity</h3><ActivityList events={auditEvents} /></section>
            </div>}
          </section>
        </div>
        <section className="panel mini activity-panel"><h3>Recent activity</h3><ActivityList events={activity} loading={loading && metrics === null} unavailable={metricUnavailable} /></section>
      </>}

      {tab === 'settings' && <section className="panel ai-settings-panel">
        <div className="panel-head"><div><h2>Settings → AI Configuration</h2><p>Credentials remain on the backend; this page only selects a configured provider and model.</p></div></div>
        <form className="ai-settings-form" onSubmit={saveAIConfiguration}>
          <div className="ai-settings-grid">
            <label>AI provider
              <select value={aiSelection.provider} onChange={(event) => {
                const provider = event.target.value;
                const info = aiProviders.find((item) => item.provider === provider);
                setAiSelection((current) => ({ ...current, provider, model: info?.models?.[0] || current.model }));
                setAiConnectionStatus(info?.configured ? 'Configured' : 'Not configured');
              }}>
                {aiProviders.map((item) => <option key={item.provider} value={item.provider}>{item.provider.charAt(0).toUpperCase() + item.provider.slice(1)}</option>)}
                {!aiProviders.length && <><option value="groq">Groq</option><option value="gemini">Gemini</option><option value="openrouter">OpenRouter</option></>}
              </select>
            </label>
            <label>Model
              <select value={aiSelection.model} onChange={(event) => setAiSelection((current) => ({ ...current, model: event.target.value }))}>
                {(aiProviders.find((item) => item.provider === aiSelection.provider)?.models || []).map((model) => <option key={model} value={model}>{model}</option>)}
              </select>
            </label>
            <label>AI routing mode
              <select value={aiSelection.routing_mode} onChange={(event) => setAiSelection((current) => ({ ...current, routing_mode: event.target.value }))}>
                <option value="manual">Manual provider selection</option>
                <option value="automatic">Automatic fallback</option>
              </select>
            </label>
          </div>
          <div className={`ai-status ${aiConnectionStatus.toLowerCase().replaceAll(' ', '-')}`}>
            <b>Connection status</b>
            <span>{aiConnectionStatus}</span>
          </div>
          <div className="ai-settings-actions">
            <button type="button" className="secondary" disabled={aiTesting || aiSaving} onClick={testAIConnection}>{aiTesting ? 'Testing connection…' : 'Test Connection'}</button>
            <button type="submit" className="primary" disabled={aiTesting || aiSaving || (authEnabled && !['admin'].includes(authRole))}>{aiSaving ? 'Saving…' : 'Save Configuration'}</button>
          </div>
          {authEnabled && authRole !== 'admin' && <p className="ai-admin-note">Administrator role required to change global AI configuration.</p>}
        </form>
      </section>}

      {tab === 'monitoring' && <section className="panel eval-panel">
        <div className="panel-head"><div><h2>AI budget and provider executions</h2><p>Monthly spend, unresolved liabilities, usage estimates and failures</p></div><span className="count">{modelRuns.length} RUNS</span></div>
        <section className="provider-analytics-panel"><div className="panel-head"><div><h2>Provider usage and cost</h2><p>Run volume and reported/configured cost; unresolved cost stays unavailable</p></div></div><ProviderUsageChart providers={stats.provider_usage || []} /></section>
        <div className="budget-overview">
          <h3>UTC accounting period · {stats.budget_period || 'Unavailable'}</h3>
          <div className="budget-cards">
            <div><small>Current monthly budget</small><b>{usd(stats.current_month_budget_usd)}</b></div>
            <div><small>Current-month spend</small><b>{usd(stats.current_month_spend_usd)}</b></div>
            <div><small>Remaining budget</small><b>{usd(stats.remaining_budget_usd)}</b></div>
            <div><small>Unresolved historical liabilities</small><b>{stats.unresolved_historical_liabilities ?? '—'}</b></div>
            <div><small>Current-month unknown-cost attempts</small><b>{stats.current_month_unknown_cost_attempts ?? '—'}</b></div>
          </div>
          {!stats.current_month_spend_complete && <p className="budget-warning">Current-month unknown costs make remaining budget unavailable and block further paid requests until reconciled.</p>}
        </div>
        <div className="monitor-summary"><b>Lifetime cost summary: {stats.cost_estimate_available ? usd(stats.estimated_cost_usd) : 'Unavailable while costs remain unresolved'}</b><small>{stats.usage_totals_available ? `${Number(stats.input_tokens).toLocaleString()} input tokens · ${Number(stats.output_tokens).toLocaleString()} output tokens` : 'Token totals unavailable for one or more runs'}</small></div>
        <div className="monitor-cards">{['groq', 'gemini', 'openrouter'].map((name) => <div className="provider-card" key={name}><b>{name}</b><span>{models.find((item) => item.provider === name)?.model || 'Not configured'}</span></div>)}</div>
        <div className="liability-sections">
          <section><h3>Unresolved historical liabilities · excluded from this month's spend</h3>
            {budgetLiabilities.historical.length ? budgetLiabilities.historical.map((run) => <div className="liability-row" key={run.id}><b>{run.provider} · {run.model}</b><small>{run.id} · {run.stage} · {when(run.created_at)}</small><small>Cost unavailable · {run.cost_status}; usage {run.usage_status}</small>{run.error && <small className="error-text">{run.error}</small>}</div>) : <p className="empty compact">No unresolved historical liabilities.</p>}
          </section>
          <section><h3>Current-month unknown-cost attempts</h3>
            {budgetLiabilities.current_month_unknown.length ? budgetLiabilities.current_month_unknown.map((run) => <div className="liability-row" key={run.id}><b>{run.provider} · {run.model}</b><small>{run.id} · {run.stage} · {when(run.created_at)}</small><small>Unknown cost · {run.cost_status}; usage {run.usage_status}</small>{run.error && <small className="error-text">{run.error}</small>}</div>) : <p className="empty compact">No current-month unknown-cost attempts.</p>}
          </section>
        </div>
        {budgetLiabilities.reconciliations.length > 0 && <section className="reconciliation-list">
          <h3>Audited cost reconciliations</h3>
          {budgetLiabilities.reconciliations.map((item) => <div className="liability-row" key={item.id}>
            <b>{item.resolution === 'verified_no_charge' ? 'Verified no charge' : `Verified cost ${usd(item.resolved_cost_usd)}`}</b>
            <small>Run {item.model_run_id} · {item.actor} · {when(item.created_at)}</small>
            <small>Evidence: {item.evidence_reference}</small>
          </div>)}
        </section>}
        <div className="run-list">{modelRuns.map((run) => <ModelRunRow key={run.id} run={run} />)}{!modelRuns.length && <div className="empty">No model execution records yet.</div>}</div>
      </section>}

      <footer>CLAIMGUARD · Decision support only · Human review required for consequential claim decisions</footer>
    </main>
  </div>;
}

function Stat({ title, value, icon, tone, detail, loading = false }) {
  return <div className={`stat ${tone ? `stat-${tone}` : ''}`} aria-busy={loading}>
    <span>{title}</span>
    {loading ? <i className="stat-skeleton" aria-label="Loading metric" /> : <b>{value}</b>}
    {detail && <small className="stat-detail">{detail}</small>}
    {icon}
  </div>;
}
function Info({ label, value }) { return <div><small>{label.toUpperCase()}</small><b>{value}</b></div>; }
function FilePreview({ file }) {
  const [url, setUrl] = useState('');
  const [text, setText] = useState('');
  useEffect(() => {
    const previewUrl = URL.createObjectURL(file);
    setUrl(previewUrl);
    if (/\.txt$/i.test(file.name)) file.text().then((value) => setText(value.slice(0, 240))).catch(() => setText('Preview unavailable'));
    return () => URL.revokeObjectURL(previewUrl);
  }, [file]);
  if (/\.(png|jpe?g)$/i.test(file.name)) return <img className="file-preview" src={url} alt={`Preview of ${file.name}`} />;
  if (/\.pdf$/i.test(file.name)) return <iframe className="file-preview" src={url} title={`Preview of ${file.name}`} />;
  if (/\.txt$/i.test(file.name)) return <pre className="file-preview text-preview">{text || 'Loading preview…'}</pre>;
  return <div className="file-preview generic-preview"><FileText size={18} /></div>;
}
function ActivityList({ events, loading = false, unavailable = false, limit = 5 }) {
  const [expanded, setExpanded] = useState(false);
  if (loading) return <div className="activity-empty" role="status">Loading recent activity…</div>;
  if (unavailable) return <div className="activity-empty">Activity is unavailable. Refresh to try again.</div>;
  if (!events?.length) return <div className="activity-empty">No activity has been recorded.</div>;
  const visibleEvents = expanded ? events : events.slice(0, limit);
  return <div className="activity-list-shell">
    <div className="activity-list">{visibleEvents.map((event) => <article className="activity-row" key={event.id}>
      <span className={`activity-dot ${event.status || ''}`} aria-hidden="true" />
      <div><b>{(event.event_type || 'activity').replaceAll('_', ' ')}</b><small>{event.stage || 'Claim workflow'} · {event.actor || 'System'}{event.claim_id ? ` · Claim #${event.claim_id}` : ''}</small></div>
      <time className="activity-time" dateTime={event.created_at || undefined} title={when(event.created_at)}>{when(event.created_at)}</time>
      <span className={`activity-status ${event.status || ''}`}>{event.status || 'recorded'}</span>
    </article>)}</div>
    {events.length > limit && <button className="activity-toggle" onClick={() => setExpanded((current) => !current)} aria-expanded={expanded}>
      {expanded ? 'Show less' : `View all activity (${events.length})`}
    </button>}
  </div>;
}
