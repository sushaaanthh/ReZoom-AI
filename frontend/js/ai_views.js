/**
 * ReZoom AI — AI Optimizer, ATS Analyzer, Job Description Matcher, and Analytics Views
 */

import { api } from './api.js';
import { escapeHtml, runStagedTask, showToast } from './interactions.js';

function resumeSelectOptions(resumes, selectedId) {
  if (!resumes.length) return '<option value="">No saved resumes (upload PDF below)</option>';
  return resumes
    .map((r) => `<option value="${r.id}" ${r.id === selectedId ? 'selected' : ''}>${escapeHtml(r.title)} (${r.completion_pct}% complete)</option>`)
    .join('');
}

async function resolveResumeSource(resumes, selectId, fileInput, stageHost) {
  const file = fileInput?.files?.[0];
  if (file) {
    const fd = new FormData();
    fd.append('file', file);
    const parsed = await runStagedTask(stageHost, {
      title: 'Reading Uploaded PDF',
      stages: ['Reading your document', 'Extracting experience and education', 'Organizing resume sections'],
      taskFn: (signal) => api.parsePDF(fd, signal),
    });
    if (!parsed) return null;
    return { resumeData: parsed.data, resumeId: null, filename: file.name };
  }
  const picked = resumes.find((r) => r.id === selectId) || resumes[0];
  if (!picked) {
    throw new Error('Select a saved resume or upload a PDF document first.');
  }
  return { resumeData: picked.data, resumeId: picked.id, filename: picked.title };
}

/* ==========================================================================
   1. AI RESUME OPTIMIZER (Accept / Reject Individual Suggestions)
   ========================================================================== */
export function renderOptimizerView(root, { resumes, activeResumeId, onResumeUpdated }) {
  root.innerHTML = `
    <div class="mb-4">
      <span class="section-index">AI OPTIMIZER</span>
      <h2 class="font-display" style="font-size:2.4rem;">Truthful Bullet &amp; Summary Optimization</h2>
      <p class="text-secondary text-sm">Review actionable suggestions line by line. Your resume is only updated when you accept suggestions.</p>
    </div>

    <div class="panel" style="padding:22px;">
      <div class="grid-2">
        <div class="field">
          <label for="opt-resume-select">Select Saved Resume</label>
          <select id="opt-resume-select" class="select">${resumeSelectOptions(resumes, activeResumeId)}</select>
        </div>
        <div class="field">
          <label for="opt-pdf-file">Or Upload a PDF Resume</label>
          <input id="opt-pdf-file" type="file" accept=".pdf" class="input">
        </div>
      </div>
      <div class="field mt-3">
        <label for="opt-jd">Target Job Description (Optional — improves relevance ordering)</label>
        <textarea id="opt-jd" class="textarea" rows="4" placeholder="Paste target role requirements..."></textarea>
      </div>
      <div class="flex gap-2 mt-4">
        <button type="button" id="btn-run-opt-suggestions" class="btn btn-primary magnetic">Generate Optimization Suggestions</button>
      </div>
      <div id="opt-stage-host"></div>
    </div>

    <div id="opt-results-host" class="mt-6"></div>
  `;

  let latestSource = null;
  let latestSuggestions = null;
  const decisions = new Map(); // key -> 'accepted' | 'rejected'

  const runOptimization = async () => {
    const stageHost = root.querySelector('#opt-stage-host');
    const resultsHost = root.querySelector('#opt-results-host');
    const selectId = root.querySelector('#opt-resume-select').value;
    const fileInput = root.querySelector('#opt-pdf-file');
    const jd = root.querySelector('#opt-jd').value;

    try {
      latestSource = await resolveResumeSource(resumes, selectId, fileInput, stageHost);
      if (!latestSource) return;

      const res = await runStagedTask(stageHost, {
        title: 'AI Resume Optimization',
        stages: ['Reviewing your content', 'Identifying improvement opportunities', 'Refining summary & bullet phrasing'],
        onRetry: runOptimization,
        taskFn: (signal) =>
          api.getOptimizationSuggestions(
            {
              resume_data: latestSource.resumeData,
              job_description: jd,
              resume_id: latestSource.resumeId,
            },
            signal
          ),
      });
      if (!res?.suggestions) return;
      latestSuggestions = res.suggestions;
      decisions.clear();
      renderSuggestions();
    } catch (err) {
      showToast(err.message, 'error');
    }
  };

  const renderSuggestions = () => {
    const host = root.querySelector('#opt-results-host');
    const s = latestSuggestions;
    if (!s) return;

    const hasSummaryChange = s.summary_suggestion?.suggested && s.summary_suggestion.suggested !== s.summary_suggestion.original;

    host.innerHTML = `
      <div class="flex items-center justify-between mb-3" style="flex-wrap:wrap;gap:10px;">
        <h3 class="font-display" style="font-size:1.7rem;">Review Suggestions</h3>
        <div class="flex gap-2">
          <button type="button" class="btn btn-outline btn-sm" id="opt-accept-all">Accept All</button>
          <button type="button" class="btn btn-primary btn-sm" id="opt-apply-btn">
            ${latestSource.resumeId ? 'Apply Accepted to Resume' : 'Save as New Resume'}
          </button>
        </div>
      </div>

      ${
        hasSummaryChange
          ? `
        <div class="panel mb-4" style="padding:18px;">
          <div class="flex items-center justify-between mb-2">
            <span class="badge badge-accent">Professional Summary</span>
            <div class="flex gap-2">
              <button type="button" class="btn ${decisions.get('summary') === 'accepted' ? 'btn-ink' : 'btn-outline'} btn-sm" data-decide="summary:accepted">Accept</button>
              <button type="button" class="btn ${decisions.get('summary') === 'rejected' ? 'btn-danger-outline' : 'btn-outline'} btn-sm" data-decide="summary:rejected">Reject</button>
            </div>
          </div>
          <div class="compare-grid">
            <div class="compare-col"><span class="text-xs text-muted">ORIGINAL</span><p class="text-sm mt-2">${escapeHtml(s.summary_suggestion.original || '(empty)')}</p></div>
            <div class="compare-col"><span class="text-xs text-accent">SUGGESTED</span><p class="text-sm mt-2">${escapeHtml(s.summary_suggestion.suggested)}</p></div>
          </div>
          <p class="text-xs text-muted mt-2">${escapeHtml(s.summary_suggestion.reason || '')}</p>
        </div>
      `
          : ''
      }

      <div class="flex" style="flex-direction:column;gap:12px;">
        ${(s.bullet_suggestions || [])
          .map((b, idx) => {
            const key = `bullet:${idx}`;
            const state = decisions.get(key);
            return `
              <div class="panel" style="padding:18px;">
                <div class="flex items-center justify-between mb-2" style="flex-wrap:wrap;gap:8px;">
                  <div class="flex items-center gap-2">
                    <span class="badge">${escapeHtml(b.category || 'clarity')}</span>
                    <strong class="text-sm">${escapeHtml(b.company || `Experience ${b.experience_index + 1}`)}</strong>
                  </div>
                  <div class="flex gap-2">
                    <button type="button" class="btn ${state === 'accepted' ? 'btn-ink' : 'btn-outline'} btn-sm" data-decide="${key}:accepted">Accept</button>
                    <button type="button" class="btn ${state === 'rejected' ? 'btn-danger-outline' : 'btn-outline'} btn-sm" data-decide="${key}:rejected">Reject</button>
                  </div>
                </div>
                <div class="compare-grid">
                  <div class="compare-col"><span class="text-xs text-muted">ORIGINAL</span><p class="text-sm mt-2">${escapeHtml(b.original)}</p></div>
                  <div class="compare-col"><span class="text-xs text-accent">SUGGESTED</span><p class="text-sm mt-2">${escapeHtml(b.suggested)}</p></div>
                </div>
                <p class="text-xs text-muted mt-2">${escapeHtml(b.reason || '')}</p>
              </div>
            `;
          })
          .join('')}
      </div>

      ${
        (s.vague_statements || []).length
          ? `
        <div class="panel mt-4" style="padding:18px;">
          <h4 class="text-sm mb-2">Vague Statements Flagged</h4>
          ${s.vague_statements
            .map(
              (v) => `<div class="entry-card"><strong>${escapeHtml(v.location)}</strong>: "${escapeHtml(v.excerpt)}"<div class="text-xs text-secondary mt-2">${escapeHtml(v.advice)}</div></div>`
            )
            .join('')}
        </div>
      `
          : ''
      }
    `;

    host.querySelectorAll('[data-decide]').forEach((btn) => {
      btn.addEventListener('click', () => {
        const parts = btn.dataset.decide.split(':');
        const choice = parts.pop();
        const key = parts.join(':');
        decisions.set(key, choice);
        renderSuggestions();
      });
    });

    host.querySelector('#opt-accept-all')?.addEventListener('click', () => {
      if (hasSummaryChange) decisions.set('summary', 'accepted');
      (s.bullet_suggestions || []).forEach((_, idx) => decisions.set(`bullet:${idx}`, 'accepted'));
      renderSuggestions();
    });

    host.querySelector('#opt-apply-btn')?.addEventListener('click', async () => {
      const updated = JSON.parse(JSON.stringify(latestSource.resumeData));
      let appliedCount = 0;

      if (decisions.get('summary') === 'accepted' && s.summary_suggestion?.suggested) {
        updated.summary = s.summary_suggestion.suggested;
        appliedCount++;
      }

      (s.bullet_suggestions || []).forEach((b, idx) => {
        if (decisions.get(`bullet:${idx}`) !== 'accepted') return;
        const exp = updated.experience?.[b.experience_index];
        if (exp) {
          if (b.original && exp.description?.includes(b.original)) {
            exp.description = exp.description.replace(b.original, b.suggested);
          } else {
            exp.description = exp.description ? `${exp.description}\n${b.suggested}` : b.suggested;
          }
          appliedCount++;
        }
      });

      if (!appliedCount) {
        showToast('Accept at least one suggestion before applying.', 'error');
        return;
      }

      try {
        if (latestSource.resumeId) {
          await api.updateResume(latestSource.resumeId, {
            data: updated,
            create_snapshot: true,
            snapshot_label: `AI Optimization (${appliedCount} edits)`,
          });
          showToast(`Applied ${appliedCount} accepted suggestion(s) and saved a version snapshot.`);
          onResumeUpdated?.(latestSource.resumeId);
        } else {
          const created = await api.createResume({
            title: `${latestSource.filename.replace(/\.pdf$/i, '')} (Optimized)`,
            data: updated,
          });
          showToast('Saved optimized resume to your workspace.');
          onResumeUpdated?.(created.resume.id);
        }
      } catch (err) {
        showToast(err.message, 'error');
      }
    });
  };

  root.querySelector('#btn-run-opt-suggestions')?.addEventListener('click', runOptimization);
}

/* ==========================================================================
   2. ATS ANALYZER & 3. JOB DESCRIPTION MATCHER + SKILL GAP ANALYSIS
   ========================================================================== */
export function renderAnalyzerView(root, { mode = 'ats', resumes, activeResumeId, onAnalysisComplete }) {
  const isMatcher = mode === 'matcher';
  root.innerHTML = `
    <div class="mb-4">
      <span class="section-index">${isMatcher ? 'JOB DESCRIPTION MATCHER & SKILL GAP' : 'ATS COMPATIBILITY ANALYZER'}</span>
      <h2 class="font-display" style="font-size:2.4rem;">${isMatcher ? 'Match Resume Against Job Posting' : 'ATS Structure & Compatibility Audit'}</h2>
      <p class="text-secondary text-sm">${
        isMatcher
          ? 'Compare your resume with a target job description to uncover matching strengths, skill gaps, and non-fabricating improvements.'
          : 'Evaluate formatting health, section completeness, weak sections, and optional job keyword alignment.'
      }</p>
    </div>

    <div class="panel-subtle mb-4" style="padding:12px 16px;border-left:3px solid var(--accent);">
      <p class="text-xs text-secondary">
        <strong>Estimate Notice:</strong> ATS scores are algorithmic estimates based on keyword, structure, and experience heuristics—not guarantees of passing an employer's screening system.
      </p>
    </div>

    <div class="panel" style="padding:22px;">
      <div class="grid-2">
        <div class="field">
          <label for="an-resume-select">Select Saved Resume</label>
          <select id="an-resume-select" class="select">${resumeSelectOptions(resumes, activeResumeId)}</select>
        </div>
        <div class="field">
          <label for="an-pdf-file">Or Upload a PDF Resume</label>
          <input id="an-pdf-file" type="file" accept=".pdf" class="input">
        </div>
      </div>
      <div class="field mt-3">
        <label for="an-jd">${isMatcher ? 'Target Job Description (Required)' : 'Target Job Description (Optional)'}</label>
        <textarea id="an-jd" class="textarea" rows="5" placeholder="Paste the full job posting here..."></textarea>
      </div>
      <button type="button" id="btn-run-analyze" class="btn btn-primary mt-4 magnetic">
        ${isMatcher ? 'Compare & Run Skill Gap Analysis' : 'Run ATS Compatibility Audit'}
      </button>
      <div id="an-stage-host"></div>
    </div>

    <div id="an-results-host" class="mt-6"></div>
  `;

  const runAnalysis = async () => {
    const stageHost = root.querySelector('#an-stage-host');
    const resultsHost = root.querySelector('#an-results-host');
    const selectId = root.querySelector('#an-resume-select').value;
    const fileInput = root.querySelector('#an-pdf-file');
    const jd = root.querySelector('#an-jd').value;

    if (isMatcher && jd.trim().length < 15) {
      showToast('Paste a job description (at least 15 characters) to run Job Description Matching.', 'error');
      return;
    }

    try {
      const src = await resolveResumeSource(resumes, selectId, fileInput, stageHost);
      if (!src) return;

      const res = await runStagedTask(stageHost, {
        title: isMatcher ? 'Job Description Matching' : 'ATS Analysis',
        stages: ['Analysing keywords & aliases', 'Checking resume structure & weak sections', 'Comparing job requirements'],
        onRetry: runAnalysis,
        taskFn: (signal) =>
          api.analyzeMatch(
            {
              resume_data: src.resumeData,
              job_description: jd,
              filename: src.filename,
              resume_id: src.resumeId,
              mode: isMatcher ? 'jd_match' : 'ats_audit',
            },
            signal
          ),
      });
      if (!res) return;

      onAnalysisComplete?.();
      resultsHost.innerHTML = renderAnalysisResultsHTML(res);
    } catch (err) {
      showToast(err.message, 'error');
    }
  };

  root.querySelector('#btn-run-analyze')?.addEventListener('click', runAnalysis);
}

function renderAnalysisResultsHTML(res) {
  const b = res.breakdown || {};
  return `
    <div class="kpi-grid">
      <div class="kpi-card">
        <div class="kpi-label">ESTIMATED SCORE</div>
        <div class="kpi-value tabular text-accent">${res.score}%</div>
        <div class="kpi-sub">Heuristic estimate, not a guarantee</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">FORMATTING</div>
        <div class="kpi-value tabular">${b.formatting ?? '—'}%</div>
        <div class="kpi-sub">Section &amp; contact completeness</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">KEYWORD COVERAGE</div>
        <div class="kpi-value tabular">${res.keyword_coverage_pct != null ? `${res.keyword_coverage_pct}%` : 'N/A'}</div>
        <div class="kpi-sub">${res.mode === 'jd_match' ? 'Matched vs extracted JD terms' : 'Add a JD to score keywords'}</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">EXPERIENCE ALIGNMENT</div>
        <div class="kpi-value tabular">${b.experience ?? '—'}%</div>
        <div class="kpi-sub">Estimated tenure vs requirement</div>
      </div>
    </div>

    <div class="grid-2">
      <div class="panel" style="padding:20px;">
        <h3 class="font-display mb-3" style="font-size:1.45rem;">Matched Skills &amp; Keywords</h3>
        <div class="flex gap-2" style="flex-wrap:wrap;">
          ${
            [...(res.matched_skills || []), ...(res.matched_keywords || [])].length
              ? [...(res.matched_skills || []), ...(res.matched_keywords || [])]
                  .map((k) => `<span class="badge badge-ink">${escapeHtml(k)}</span>`)
                  .join('')
              : '<span class="text-sm text-muted">No matched JD terms recorded in this scan.</span>'
          }
        </div>

        <h3 class="font-display mt-6 mb-3" style="font-size:1.45rem;">Skill Gap &amp; Missing Keywords</h3>
        <div class="flex gap-2" style="flex-wrap:wrap;">
          ${
            (res.missing_keywords || []).length
              ? res.missing_keywords.map((k) => `<span class="badge badge-accent">${escapeHtml(k)}</span>`).join('')
              : '<span class="text-sm text-muted">No missing keywords detected.</span>'
          }
        </div>
      </div>

      <div class="panel" style="padding:20px;">
        <h3 class="font-display mb-3" style="font-size:1.45rem;">Weak Sections &amp; Formatting Issues</h3>
        ${
          (res.rule_violations || []).length || (res.weak_sections || []).length
            ? `
            <ul style="padding-left:18px;display:flex;flex-direction:column;gap:8px;" class="text-sm">
              ${(res.rule_violations || []).map((v) => `<li><strong>Alert:</strong> ${escapeHtml(v)}</li>`).join('')}
              ${(res.weak_sections || []).map((w) => `<li><strong>${escapeHtml(w.section)}:</strong> ${escapeHtml(w.issue)}</li>`).join('')}
            </ul>`
            : '<p class="text-sm text-muted">No critical structural issues detected.</p>'
        }

        ${
          (res.relevant_experience || []).length
            ? `
          <h3 class="font-display mt-6 mb-2" style="font-size:1.45rem;">Relevant Experience Signals</h3>
          ${res.relevant_experience
            .map((re) => `<div class="text-sm mb-2"><strong>${escapeHtml(re.company)}:</strong> ${re.matched_terms.map(escapeHtml).join(', ')}</div>`)
            .join('')}
        `
            : ''
        }
      </div>
    </div>

    <div class="panel mt-4" style="padding:20px;">
      <h3 class="font-display mb-2" style="font-size:1.45rem;">Actionable Recommendations (No Fabrication)</h3>
      <ul style="padding-left:18px;display:flex;flex-direction:column;gap:6px;" class="text-sm text-secondary">
        ${(res.recommendations || ['Resume structure is solid. Keep quantifying real outcomes where possible.']).map((r) => `<li>${escapeHtml(r)}</li>`).join('')}
      </ul>
      <p class="text-xs text-muted mt-3">${escapeHtml(res.disclaimer || '')}</p>
    </div>
  `;
}

/* ==========================================================================
   4. REAL ANALYTICS VIEW (Derived strictly from SQLite user activity)
   ========================================================================== */
export async function renderAnalyticsView(root) {
  root.innerHTML = `<div class="panel" style="padding:24px;"><div class="skeleton" style="height:24px;width:40%;"></div><div class="skeleton mt-3" style="height:180px;"></div></div>`;

  let data;
  try {
    data = await api.analytics();
  } catch (err) {
    root.innerHTML = `<div class="panel" style="padding:24px;"><p class="text-accent">${escapeHtml(err.message)}</p></div>`;
    return;
  }

  const s = data.summary;
  const atsHist = data.ats_history || [];
  const jdHist = data.jd_match_history || [];
  const weaknesses = data.frequent_weaknesses || [];
  const completionList = data.resume_completion || [];

  root.innerHTML = `
    <div class="mb-4">
      <span class="section-index">WORKSPACE ANALYTICS</span>
      <h2 class="font-display" style="font-size:2.4rem;">Resume Activity &amp; Score History</h2>
      <p class="text-secondary text-sm">All charts and figures below reflect your actual saved resumes, optimizations, and ATS scans.</p>
    </div>

    <div class="kpi-grid">
      <div class="kpi-card">
        <div class="kpi-label">RESUMES CREATED</div>
        <div class="kpi-value tabular">${s.total_resumes}</div>
        <div class="kpi-sub">${s.active_resumes} active</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">OPTIMIZATION RUNS</div>
        <div class="kpi-value tabular">${s.optimizations_count}</div>
        <div class="kpi-sub">${s.exports_count} document exports</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">AVERAGE ATS SCORE</div>
        <div class="kpi-value tabular text-accent">${s.average_ats_score != null ? `${s.average_ats_score}%` : '—'}</div>
        <div class="kpi-sub">${s.analyses_count} scan(s) completed</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">AVG COMPLETION</div>
        <div class="kpi-value tabular">${s.average_completion_pct}%</div>
        <div class="kpi-sub">Across stored resumes</div>
      </div>
    </div>

    <div class="grid-2">
      <div class="panel" style="padding:20px;">
        <h3 class="font-display mb-3" style="font-size:1.5rem;">ATS Score History</h3>
        ${
          atsHist.length >= 2
            ? renderSparklineSVG(atsHist)
            : `<div class="panel-subtle" style="padding:28px;text-align:center;">
                 <p class="text-sm text-muted">Insufficient trend data (${atsHist.length} scan recorded). Run at least 2 ATS or Job Match scans to visualize score progression over time.</p>
               </div>`
        }
      </div>

      <div class="panel" style="padding:20px;">
        <h3 class="font-display mb-3" style="font-size:1.5rem;">Resume Completion Breakdown</h3>
        ${
          completionList.length
            ? completionList
                .map(
                  (r) => `
                <div class="mb-3">
                  <div class="flex justify-between text-sm mb-1">
                    <strong>${escapeHtml(r.title)}</strong>
                    <span class="tabular text-muted">${r.completion_pct}%${r.last_ats_score != null ? ` · ATS ${r.last_ats_score}%` : ''}</span>
                  </div>
                  <div style="height:6px;background:var(--bg-subtle);border-radius:2px;overflow:hidden;">
                    <div style="height:100%;width:${r.completion_pct}%;background:var(--accent);"></div>
                  </div>
                </div>
              `
                )
                .join('')
            : '<p class="text-sm text-muted">No resumes created yet.</p>'
        }
      </div>
    </div>

    <div class="grid-2 mt-4">
      <div class="panel" style="padding:20px;">
        <h3 class="font-display mb-3" style="font-size:1.5rem;">Job Description Match History</h3>
        ${
          jdHist.length
            ? `<div style="display:flex;flex-direction:column;gap:8px;">${jdHist
                .slice(0, 8)
                .map(
                  (m) => `
                  <div class="entry-card flex justify-between items-center">
                    <div>
                      <strong class="text-sm">${escapeHtml(m.role)}</strong>
                      <div class="text-xs text-muted">${new Date(m.date).toLocaleDateString()} · Coverage ${m.coverage_pct ?? '—'}%</div>
                    </div>
                    <span class="badge badge-accent tabular">${m.score}%</span>
                  </div>
                `
                )
                .join('')}</div>`
            : '<p class="text-sm text-muted">No Job Description matches run yet.</p>'
        }
      </div>

      <div class="panel" style="padding:20px;">
        <h3 class="font-display mb-3" style="font-size:1.5rem;">Most Frequent Weaknesses Identified</h3>
        ${
          weaknesses.length
            ? weaknesses
                .map(
                  (w) => `<div class="entry-card flex justify-between items-center gap-2"><span class="text-sm">${escapeHtml(w.issue)}</span><span class="badge tabular">${w.count}×</span></div>`
                )
                .join('')
            : '<p class="text-sm text-muted">No recurring weaknesses recorded yet.</p>'
        }
      </div>
    </div>
  `;
}

export function renderSparklineSVG(points) {
  const w = 520;
  const h = 170;
  const pad = 24;
  const coords = points.map((p, i) => {
    const x = points.length === 1 ? w / 2 : pad + (i / (points.length - 1)) * (w - pad * 2);
    const y = h - pad - (Math.max(0, Math.min(100, p.score)) / 100) * (h - pad * 2);
    return { x, y, score: p.score, label: p.label };
  });
  const polyline = coords.map((c) => `${c.x.toFixed(1)},${c.y.toFixed(1)}`).join(' ');
  return `
    <svg viewBox="0 0 ${w} ${h}" style="width:100%;height:auto;display:block;" role="img" aria-label="ATS score progression chart">
      <line x1="${pad}" y1="${h - pad}" x2="${w - pad}" y2="${h - pad}" stroke="currentColor" stroke-opacity="0.18"/>
      <line x1="${pad}" y1="${pad}" x2="${w - pad}" y2="${pad}" stroke="currentColor" stroke-opacity="0.08" stroke-dasharray="4 4"/>
      <polyline fill="none" stroke="#FF5A1F" stroke-width="2.5" points="${polyline}" />
      ${coords
        .map(
          (c) => `<g><circle cx="${c.x.toFixed(1)}" cy="${c.y.toFixed(1)}" r="4.5" fill="#0A0A0A" stroke="#FF5A1F" stroke-width="2"/><title>${escapeHtml(c.label)}: ${c.score}%</title></g>`
        )
        .join('')}
    </svg>
  `;
}
