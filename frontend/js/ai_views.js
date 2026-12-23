/**
 * ReZoom AI — AI Optimizer & Unified JD Matcher (Merged ATS + Job Matching + Consented Platform Insights)
 */

import { api } from './api.js';
import { escapeHtml, runStagedTask, showToast } from './interactions.js';

function resumeSelectOptions(resumes, selectedId) {
  if (!resumes.length) return '<option value="">No saved resumes (upload PDF below)</option>';
  return resumes
    .map((r) => `<option value="${r.id}" ${r.id === selectedId ? 'selected' : ''}>${escapeHtml(r.title)}</option>`)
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
    throw new Error('Select an existing resume or upload a PDF document first.');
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
  const decisions = new Map();

  const runOptimization = async () => {
    const stageHost = root.querySelector('#opt-stage-host');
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
   2. UNIFIED JD MATCHER (Merged ATS Analysis + Job Matching + Platform Insights)
   ========================================================================== */
export function renderJDMatcherView(
  root,
  {
    resumes,
    activeResumeId,
    initialAnalysisId = null,
    initialSubTab = 'workspace',
    pendingParsedFile = null,
    onAnalysisComplete,
    onConsentChanged,
  }
) {
  let subTab = initialSubTab === 'platform' ? 'platform' : 'workspace';
  let savedAnalyses = [];
  let selectedAnalysisId = initialAnalysisId;

  root.innerHTML = `
    <div class="flex items-center justify-between mb-4" style="flex-wrap:wrap;gap:12px;">
      <div>
        <span class="section-index">CENTRAL ANALYSIS WORKSPACE</span>
        <h2 class="font-display" style="font-size:2.4rem;">JD Matcher &amp; ATS Diagnostics</h2>
        <p class="text-secondary text-sm">Upload a resume → Add a job description → Understand your compatibility → Improve your chances.</p>
      </div>
      <div class="flex gap-2" role="tablist" aria-label="JD Matcher views">
        <button type="button" class="btn ${subTab === 'workspace' ? 'btn-ink' : 'btn-outline'} btn-sm" data-jm-subtab="workspace">My Resume Analysis</button>
        <button type="button" class="btn ${subTab === 'platform' ? 'btn-ink' : 'btn-outline'} btn-sm" data-jm-subtab="platform">Platform Insights</button>
      </div>
    </div>

    <div id="jm-workspace-panel" class="${subTab === 'workspace' ? '' : 'hidden'}">
      <div class="panel-subtle mb-4" style="padding:12px 16px;border-left:3px solid var(--accent);">
        <p class="text-xs text-secondary">
          <strong>Estimate Notice:</strong> ATS compatibility and job match scores are algorithmic estimates based on keyword coverage, section structure, and experience heuristics—not guarantees of passing an employer's screening system.
        </p>
      </div>

      <div class="panel" style="padding:22px;">
        <div class="grid-2">
          <div class="field">
            <label for="jm-resume-select">Select Existing Resume</label>
            <select id="jm-resume-select" class="select">${resumeSelectOptions(resumes, activeResumeId)}</select>
          </div>
          <div class="field">
            <label for="jm-pdf-file">Or Upload Resume (PDF)</label>
            <input id="jm-pdf-file" type="file" accept=".pdf" class="input">
            <span id="jm-pending-file-note" class="text-xs text-accent ${pendingParsedFile ? '' : 'hidden'}">
              ${pendingParsedFile ? `Ready from upload: ${escapeHtml(pendingParsedFile.filename)}` : ''}
            </span>
          </div>
        </div>

        <div class="field mt-3">
          <label for="jm-job-title">Target Job Title or Role</label>
          <input id="jm-job-title" class="input" type="text" placeholder="e.g. Backend Software Engineer, Product Manager">
        </div>

        <div class="field mt-3">
          <label for="jm-jd">Target Job Description (Recommended for full JD match; leave blank for standalone ATS audit)</label>
          <textarea id="jm-jd" class="textarea" rows="5" placeholder="Paste the full job posting here to analyze keyword coverage, missing skills, and role alignment..."></textarea>
        </div>

        <div class="flex items-center justify-between mt-4" style="flex-wrap:wrap;gap:10px;">
          <button type="button" id="btn-run-jm" class="btn btn-primary magnetic">Analyze Resume &amp; Match Job</button>
          <span class="text-xs text-muted">Individual analysis history is saved privately to your account.</span>
        </div>
        <div id="jm-stage-host"></div>
      </div>

      <div id="jm-history-host" class="mt-6"></div>
      <div id="jm-results-host" class="mt-6"></div>
    </div>

    <div id="jm-platform-panel" class="${subTab === 'platform' ? '' : 'hidden'}"></div>
  `;

  let stagedPendingUpload = pendingParsedFile;

  root.querySelector('#jm-pdf-file')?.addEventListener('change', () => {
    stagedPendingUpload = null;
    root.querySelector('#jm-pending-file-note')?.classList.add('hidden');
  });

  const switchSubTab = async (next) => {
    subTab = next;
    root.querySelectorAll('[data-jm-subtab]').forEach((b) => {
      b.className = `btn ${b.dataset.jmSubtab === next ? 'btn-ink' : 'btn-outline'} btn-sm`;
    });
    root.querySelector('#jm-workspace-panel').classList.toggle('hidden', next !== 'workspace');
    root.querySelector('#jm-platform-panel').classList.toggle('hidden', next !== 'platform');
    if (next === 'platform') {
      await loadPlatformInsights();
    }
  };

  root.querySelectorAll('[data-jm-subtab]').forEach((btn) => {
    btn.addEventListener('click', () => switchSubTab(btn.dataset.jmSubtab));
  });

  const loadAnalysisHistory = async () => {
    const historyHost = root.querySelector('#jm-history-host');
    try {
      const res = await api.listAnalyses();
      savedAnalyses = res.analyses || [];
      if (!savedAnalyses.length) {
        historyHost.innerHTML = '';
        return;
      }

      historyHost.innerHTML = `
        <div class="panel" style="padding:18px 20px;">
          <div class="flex items-center justify-between mb-3" style="flex-wrap:wrap;gap:8px;">
            <div>
              <h3 class="font-display" style="font-size:1.45rem;">Your Previous Analyses</h3>
              <p class="text-xs text-muted">Select any past run to revisit its full compatibility breakdown.</p>
            </div>
            <span class="badge tabular">${savedAnalyses.length} saved</span>
          </div>
          <div style="display:grid;grid-template-columns:repeat(auto-fill,minmax(min(260px,100%),1fr));gap:10px;">
            ${savedAnalyses
              .slice(0, 8)
              .map((a) => {
                const isSelected = a.id === selectedAnalysisId;
                return `
                  <div class="entry-card" style="margin-bottom:0;border-color:${isSelected ? 'var(--accent)' : 'var(--border)'};background:${isSelected ? 'var(--accent-soft)' : 'var(--bg-studio)'};">
                    <div class="flex items-center justify-between gap-2">
                      <strong class="text-sm" style="white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${escapeHtml(a.job_title || a.resume_label)}</strong>
                      <button type="button" class="btn btn-ghost btn-sm" style="padding:2px 6px;" data-del-analysis="${a.id}" title="Delete analysis">×</button>
                    </div>
                    <div class="text-xs text-muted mt-1">${escapeHtml(a.resume_label)} · ${new Date(a.created_at).toLocaleDateString()}</div>
                    <div class="flex items-center justify-between mt-3">
                      <div class="flex gap-2">
                        <span class="badge tabular">ATS ${a.ats_score}%</span>
                        ${a.jd_match_score != null ? `<span class="badge badge-accent tabular">Match ${a.jd_match_score}%</span>` : ''}
                      </div>
                      <button type="button" class="btn btn-outline btn-sm" data-open-analysis="${a.id}">View</button>
                    </div>
                  </div>
                `;
              })
              .join('')}
          </div>
        </div>
      `;

      historyHost.querySelectorAll('[data-open-analysis]').forEach((btn) => {
        btn.addEventListener('click', () => {
          const run = savedAnalyses.find((a) => a.id === btn.dataset.openAnalysis);
          if (!run) return;
          selectedAnalysisId = run.id;
          renderAnalysisResults(run.result);
          loadAnalysisHistory();
        });
      });

      historyHost.querySelectorAll('[data-del-analysis]').forEach((btn) => {
        btn.addEventListener('click', async () => {
          await api.deleteAnalysis(btn.dataset.delAnalysis);
          if (selectedAnalysisId === btn.dataset.delAnalysis) {
            selectedAnalysisId = null;
            root.querySelector('#jm-results-host').innerHTML = '';
          }
          await loadAnalysisHistory();
          onAnalysisComplete?.();
          showToast('Analysis deleted from history.');
        });
      });

      if (selectedAnalysisId) {
        const match = savedAnalyses.find((a) => a.id === selectedAnalysisId);
        if (match?.result) renderAnalysisResults(match.result);
      } else if (!root.querySelector('#jm-results-host').innerHTML && savedAnalyses[0]?.result) {
        selectedAnalysisId = savedAnalyses[0].id;
        renderAnalysisResults(savedAnalyses[0].result);
        // highlight first card
        historyHost.querySelectorAll('[data-open-analysis]').forEach((b) => {
          if (b.dataset.openAnalysis === selectedAnalysisId) {
            b.closest('.entry-card').style.borderColor = 'var(--accent)';
          }
        });
      }
    } catch {
      // ignore non-fatal history load error
    }
  };

  const renderAnalysisResults = (res) => {
    const host = root.querySelector('#jm-results-host');
    if (!host || !res) return;

    const atsScore = res.ats_score ?? res.score ?? 0;
    const jdMatch = res.jd_match_score;
    const b = res.breakdown || {};
    const expRel = res.experience_relevance || {};
    const eduRel = res.education_relevance || {};
    const requiredSkills = res.required_skills || [];
    const foundSkills = res.relevant_skills || [...(res.matched_skills || []), ...(res.matched_keywords || [])];
    const missingSkills = res.missing_skills || [];
    const missingConcepts = res.missing_concepts || [];
    const strengths = res.strengths || [];
    const weakSections = res.weak_sections || [];
    const formattingIssues = res.formatting_issues || [];
    const missingInfo = res.missing_information || [];
    const keywordOps = res.keyword_optimization_opportunities || [];
    const recommendations = res.recommendations || [];

    const totalSkillsCount = requiredSkills.length;
    const foundRatio = totalSkillsCount > 0 ? Math.round((foundSkills.length / totalSkillsCount) * 100) : 0;

    host.innerHTML = `
      <div class="mb-3 flex items-center justify-between" style="flex-wrap:wrap;gap:8px;">
        <div>
          <span class="section-index">ANALYSIS REPORT</span>
          <h3 class="font-display" style="font-size:1.8rem;">${escapeHtml(res.job_title || res.role_focus || 'Resume Compatibility Report')}</h3>
        </div>
        <span class="badge">${res.mode === 'jd_match' ? 'ATS + Job Description Match' : 'Standalone ATS Audit'}</span>
      </div>

      <!-- 1. OVERALL COMPATIBILITY -->
      <div class="kpi-grid">
        <div class="kpi-card">
          <div class="kpi-label">ATS COMPATIBILITY</div>
          <div class="kpi-value tabular">${atsScore}%</div>
          <div class="kpi-sub">Structure, formatting &amp; depth</div>
        </div>
        <div class="kpi-card">
          <div class="kpi-label">JD MATCH SCORE</div>
          <div class="kpi-value tabular text-accent">${jdMatch != null ? `${jdMatch}%` : 'N/A'}</div>
          <div class="kpi-sub">${jdMatch != null ? 'Weighted role alignment' : 'Add JD to compute match'}</div>
        </div>
        <div class="kpi-card">
          <div class="kpi-label">KEYWORD COVERAGE</div>
          <div class="kpi-value tabular">${res.keyword_coverage_pct != null ? `${res.keyword_coverage_pct}%` : 'N/A'}</div>
          <div class="kpi-sub">${totalSkillsCount ? `${foundSkills.length} of ${totalSkillsCount} required terms` : 'No JD terms extracted'}</div>
        </div>
        <div class="kpi-card">
          <div class="kpi-label">EXPERIENCE &amp; EDUCATION</div>
          <div class="kpi-value tabular">${expRel.score_pct ?? b.experience ?? '—'}%</div>
          <div class="kpi-sub">Edu alignment: ${eduRel.score_pct ?? b.education ?? '—'}%</div>
        </div>
      </div>

      <!-- 2. VISUAL ANALYTICS -->
      <div class="grid-2 mb-4">
        <div class="panel" style="padding:20px;">
          <h4 class="font-display mb-3" style="font-size:1.4rem;">ATS &amp; Compatibility Breakdown</h4>
          ${renderScoreBar('Formatting & Structure', b.formatting ?? 0)}
          ${renderScoreBar('Keyword Coverage', b.keywords ?? 0, b.keywords == null)}
          ${renderScoreBar('Experience Relevance', expRel.score_pct ?? b.experience ?? 0)}
          ${renderScoreBar('Education Relevance', eduRel.score_pct ?? b.education ?? 0)}
          ${renderScoreBar('Content Depth', b.content_depth ?? 0)}
        </div>

        <div class="panel" style="padding:20px;">
          <h4 class="font-display mb-3" style="font-size:1.4rem;">Skills Comparison &amp; Strength Balance</h4>
          <div class="mb-4">
            <div class="flex justify-between text-xs mb-1">
              <span><strong>Required vs. Found Skills</strong></span>
              <span class="tabular text-muted">${totalSkillsCount ? `${foundSkills.length}/${totalSkillsCount} matched (${foundRatio}%)` : 'Provide a JD to compare'}</span>
            </div>
            <div style="height:12px;background:var(--bg-subtle);border:1px solid var(--border);border-radius:2px;overflow:hidden;display:flex;">
              <div style="width:${foundRatio}%;background:#0A0A0A;" title="Matched skills"></div>
              <div style="width:${totalSkillsCount ? 100 - foundRatio : 0}%;background:#FF5A1F;" title="Missing skills"></div>
            </div>
            <div class="flex justify-between text-xs text-muted mt-1">
              <span>■ Found in resume (${foundSkills.length})</span>
              <span class="text-accent">■ Missing (${missingSkills.length + missingConcepts.length})</span>
            </div>
          </div>

          <div class="grid-2">
            <div class="panel-subtle" style="padding:12px;">
              <div class="text-xs text-muted">STRENGTHS IDENTIFIED</div>
              <div class="font-display tabular" style="font-size:1.9rem;">${strengths.length}</div>
              <div class="text-xs text-secondary mt-1">${strengths[0] ? escapeHtml(strengths[0]) : 'Run full scan to inspect'}</div>
            </div>
            <div class="panel-subtle" style="padding:12px;">
              <div class="text-xs text-muted">AREAS TO IMPROVE</div>
              <div class="font-display tabular text-accent" style="font-size:1.9rem;">${weakSections.length + formattingIssues.length}</div>
              <div class="text-xs text-secondary mt-1">${weakSections[0] ? escapeHtml(weakSections[0].section) : 'No major weak sections'}</div>
            </div>
          </div>
        </div>
      </div>

      <!-- 3. JOB DESCRIPTION COMPARISON -->
      <details class="panel mb-4 mobile-accordion" style="padding:20px;" open>
        <summary class="flex items-center justify-between mb-3">
          <h4 class="font-display" style="font-size:1.45rem;">Job Description Comparison</h4>
          <span class="text-xs text-muted">Toggle</span>
        </summary>
        <div class="grid-3">
          <div>
            <div class="text-xs text-muted mb-2" style="font-weight:600;">SKILLS REQUIRED BY JOB</div>
            <div class="flex gap-2" style="flex-wrap:wrap;">
              ${
                requiredSkills.length
                  ? requiredSkills.map((s) => `<span class="badge">${escapeHtml(s)}</span>`).join('')
                  : '<span class="text-xs text-muted">Paste a job description to extract required skills.</span>'
              }
            </div>
          </div>
          <div>
            <div class="text-xs text-muted mb-2" style="font-weight:600;">SKILLS FOUND IN RESUME</div>
            <div class="flex gap-2" style="flex-wrap:wrap;">
              ${
                foundSkills.length
                  ? foundSkills.map((s) => `<span class="badge badge-ink">${escapeHtml(s)}</span>`).join('')
                  : '<span class="text-xs text-muted">No JD-matched skills yet.</span>'
              }
            </div>
          </div>
          <div>
            <div class="text-xs text-accent mb-2" style="font-weight:600;">MISSING / UNDEMONSTRATED SKILLS</div>
            <div class="flex gap-2" style="flex-wrap:wrap;">
              ${
                missingSkills.length || missingConcepts.length
                  ? [...missingSkills, ...missingConcepts].map((s) => `<span class="badge badge-accent">${escapeHtml(s)}</span>`).join('')
                  : '<span class="text-xs text-muted">No missing skills flagged.</span>'
              }
            </div>
          </div>
        </div>

        <div class="grid-2 mt-4" style="border-top:1px solid var(--border);padding-top:14px;">
          <div>
            <div class="text-xs text-muted mb-1" style="font-weight:600;">EXPERIENCE RELEVANCE</div>
            <p class="text-sm text-secondary mb-2">${escapeHtml(expRel.summary || '')}</p>
            ${
              (res.relevant_experience || []).length
                ? res.relevant_experience
                    .map((re) => `<div class="text-xs mb-1"><strong>${escapeHtml(re.company)}:</strong> ${re.matched_terms.map(escapeHtml).join(', ')}</div>`)
                    .join('')
                : '<p class="text-xs text-muted">No direct experience term matches highlighted.</p>'
            }
          </div>
          <div>
            <div class="text-xs text-muted mb-1" style="font-weight:600;">EDUCATION RELEVANCE</div>
            <p class="text-sm text-secondary mb-1">${escapeHtml(eduRel.summary || '')}</p>
            ${
              (eduRel.degrees || []).length
                ? `<div class="text-xs text-muted">${eduRel.degrees.map(escapeHtml).join(' · ')}</div>`
                : ''
            }
          </div>
        </div>
      </details>

      <!-- 4. RESUME QUALITY ANALYSIS -->
      <div class="grid-2">
        <details class="panel mobile-accordion" style="padding:20px;" open>
          <summary class="flex items-center justify-between mb-3">
            <h4 class="font-display" style="font-size:1.45rem;">Resume Quality &amp; Weak Sections</h4>
            <span class="text-xs text-muted">Toggle</span>
          </summary>
          <div class="mb-3">
            <div class="text-xs text-muted mb-1" style="font-weight:600;">FORMATTING &amp; MISSING INFORMATION</div>
            ${
              formattingIssues.length || missingInfo.length
                ? `<ul style="padding-left:18px;" class="text-sm text-secondary">${[...formattingIssues, ...missingInfo]
                    .map((i) => `<li style="margin-bottom:4px;">${escapeHtml(i)}</li>`)
                    .join('')}</ul>`
                : '<p class="text-sm text-muted">No formatting issues or missing critical headers detected.</p>'
            }
          </div>
          <div>
            <div class="text-xs text-muted mb-1" style="font-weight:600;">WEAK RESUME SECTIONS</div>
            ${
              weakSections.length
                ? weakSections
                    .map((w) => `<div class="entry-card"><strong>${escapeHtml(w.section)}</strong> <span class="badge">${escapeHtml(w.severity || 'note')}</span><div class="text-xs text-secondary mt-1">${escapeHtml(w.issue)}</div></div>`)
                    .join('')
                : '<p class="text-sm text-muted">All core sections have adequate detail.</p>'
            }
          </div>
        </details>

        <div class="panel" style="padding:20px;">
          <h4 class="font-display mb-3" style="font-size:1.45rem;">Strengths &amp; Improvement Recommendations</h4>
          ${
            strengths.length
              ? `<div class="mb-3"><div class="text-xs text-muted mb-1" style="font-weight:600;">STRENGTHS</div><ul style="padding-left:18px;" class="text-sm">${strengths
                  .map((s) => `<li style="margin-bottom:4px;">${escapeHtml(s)}</li>`)
                  .join('')}</ul></div>`
              : ''
          }
          ${
            keywordOps.length
              ? `<div class="mb-3"><div class="text-xs text-accent mb-1" style="font-weight:600;">KEYWORD OPTIMISATION OPPORTUNITIES</div><ul style="padding-left:18px;" class="text-sm text-secondary">${keywordOps
                  .map((k) => `<li style="margin-bottom:4px;">${escapeHtml(k)}</li>`)
                  .join('')}</ul></div>`
              : ''
          }
          <div>
            <div class="text-xs text-muted mb-1" style="font-weight:600;">SUGGESTED IMPROVEMENTS (NO FABRICATION)</div>
            <ul style="padding-left:18px;" class="text-sm text-secondary">
              ${(recommendations.length ? recommendations : ['Structure and keyword alignment look solid. Continue keeping metrics accurate.'])
                .map((r) => `<li style="margin-bottom:5px;">${escapeHtml(r)}</li>`)
                .join('')}
            </ul>
          </div>
        </div>
      </div>
    `;
  };

  const runAnalysis = async () => {
    const stageHost = root.querySelector('#jm-stage-host');
    const selectId = root.querySelector('#jm-resume-select').value;
    const fileInput = root.querySelector('#jm-pdf-file');
    const jobTitle = root.querySelector('#jm-job-title').value.trim();
    const jd = root.querySelector('#jm-jd').value;

    try {
      let src;
      if (stagedPendingUpload && !fileInput?.files?.[0]) {
        src = {
          resumeData: stagedPendingUpload.data,
          resumeId: stagedPendingUpload.resumeId || null,
          filename: stagedPendingUpload.filename,
        };
      } else {
        src = await resolveResumeSource(resumes, selectId, fileInput, stageHost);
      }
      if (!src) return;

      const res = await runStagedTask(stageHost, {
        title: 'Analyzing Resume & Job Match',
        stages: [
          'Auditing resume structure & ATS readability',
          'Extracting job requirements & skill signals',
          'Computing compatibility & improvement plan',
        ],
        onRetry: runAnalysis,
        taskFn: (signal) =>
          api.analyzeMatch(
            {
              resume_data: src.resumeData,
              job_title: jobTitle,
              job_description: jd,
              filename: src.filename,
              resume_id: src.resumeId,
            },
            signal
          ),
      });
      if (!res) return;
      selectedAnalysisId = res.analysis_id || null;
      renderAnalysisResults(res);
      await loadAnalysisHistory();
      onAnalysisComplete?.();
    } catch (err) {
      showToast(err.message, 'error');
    }
  };

  const loadPlatformInsights = async () => {
    const host = root.querySelector('#jm-platform-panel');
    host.innerHTML = `<div class="panel" style="padding:24px;"><div class="skeleton" style="height:24px;width:45%;"></div><div class="skeleton mt-3" style="height:160px;"></div></div>`;

    let p;
    try {
      p = await api.platformInsights();
    } catch (err) {
      host.innerHTML = `<div class="panel" style="padding:24px;"><p class="text-accent">${escapeHtml(err.message)}</p></div>`;
      return;
    }

    const consented = Boolean(p.current_user_consented);
    const count = p.consented_analyses_count || 0;

    host.innerHTML = `
      <div class="panel mb-4" style="padding:20px;border-left:3px solid var(--accent);">
        <div class="flex items-center justify-between gap-4" style="flex-wrap:wrap;">
          <div style="max-width:680px;">
            <span class="badge badge-accent mb-2">Anonymised &amp; Consented Platform Benchmarks</span>
            <h3 class="font-display" style="font-size:1.6rem;">Aggregated Resume Compatibility Insights</h3>
            <p class="text-xs text-secondary mt-1">
              Derived strictly from anonymised, consented analysis summaries (scores, missing skill tags, and weak section types). No user names, emails, or resume contents are ever shared or exposed.
            </p>
          </div>
          <label class="flex items-center gap-2 text-sm panel-subtle" style="padding:10px 14px;cursor:pointer;">
            <input type="checkbox" id="pi-consent-toggle" ${consented ? 'checked' : ''}>
            <span>Include my analyses anonymously</span>
          </label>
        </div>
      </div>

      ${
        count === 0
          ? `
        <div class="panel-subtle" style="padding:40px;text-align:center;">
          <h4 class="font-display" style="font-size:1.6rem;">No Consented Platform Data Yet</h4>
          <p class="text-sm text-muted mt-2" style="max-width:520px;margin:8px auto 0;">
            No users have opted in to share anonymised analysis benchmarks yet, or no analyses have been run under consent. Opt in above and run an analysis in JD Matcher to contribute real anonymised benchmarks.
          </p>
        </div>
      `
          : `
        <div class="kpi-grid">
          <div class="kpi-card">
            <div class="kpi-label">ANONYMISED ANALYSES</div>
            <div class="kpi-value tabular">${count}</div>
            <div class="kpi-sub">Consented records aggregated</div>
          </div>
          <div class="kpi-card">
            <div class="kpi-label">AVG ATS COMPATIBILITY</div>
            <div class="kpi-value tabular">${p.average_ats_score != null ? `${p.average_ats_score}%` : '—'}</div>
            <div class="kpi-sub">Across consented uploads</div>
          </div>
          <div class="kpi-card">
            <div class="kpi-label">AVG JD MATCH SCORE</div>
            <div class="kpi-value tabular text-accent">${p.average_jd_match_score != null ? `${p.average_jd_match_score}%` : '—'}</div>
            <div class="kpi-sub">Across consented JD matches</div>
          </div>
          <div class="kpi-card">
            <div class="kpi-label">PRIVACY ISOLATION</div>
            <div class="kpi-value tabular" style="font-size:1.7rem;">100%</div>
            <div class="kpi-sub">Zero PII or resume text exposed</div>
          </div>
        </div>

        <div class="grid-2 mb-4">
          <div class="panel" style="padding:20px;">
            <h4 class="font-display mb-3" style="font-size:1.45rem;">Score Distribution</h4>
            ${renderDistributionBars(p.score_distribution || [])}
          </div>
          <div class="panel" style="padding:20px;">
            <h4 class="font-display mb-3" style="font-size:1.45rem;">Compatibility Trend</h4>
            ${
              (p.compatibility_trend || []).length >= 2
                ? renderSparklineSVG(p.compatibility_trend.map((t) => ({ score: t.avg_score, label: t.date })))
                : '<div class="panel-subtle" style="padding:28px;text-align:center;"><p class="text-sm text-muted">Insufficient multi-day data to compute a platform compatibility trend yet.</p></div>'
            }
          </div>
        </div>

        <div class="grid-3">
          <div class="panel" style="padding:18px;">
            <h4 class="font-display mb-3" style="font-size:1.35rem;">Most Frequently Missing Skills</h4>
            ${renderRankedCountList(p.most_frequently_missing_skills, 'skill', 'No missing skills logged yet.')}
          </div>
          <div class="panel" style="padding:18px;">
            <h4 class="font-display mb-3" style="font-size:1.35rem;">Skill Demand Across JDs</h4>
            ${renderRankedCountList(p.skill_demand, 'skill', 'No JD skill demand logged yet.')}
          </div>
          <div class="panel" style="padding:18px;">
            <h4 class="font-display mb-3" style="font-size:1.35rem;">Commonly Identified Weaknesses</h4>
            ${renderRankedCountList(p.most_common_weaknesses, 'issue', 'No recurring weaknesses logged yet.')}
          </div>
        </div>
      `
      }
    `;

    host.querySelector('#pi-consent-toggle')?.addEventListener('change', async (e) => {
      try {
        const res = await api.updatePreferences({
          preferences: { share_anonymized_analytics: e.target.checked },
        });
        onConsentChanged?.(res.user);
        showToast(e.target.checked ? 'Opted in to anonymised platform benchmarks.' : 'Opted out of platform benchmarks.');
        await loadPlatformInsights();
      } catch (err) {
        showToast(err.message, 'error');
      }
    });
  };

  root.querySelector('#btn-run-jm')?.addEventListener('click', runAnalysis);
  loadAnalysisHistory();
  if (subTab === 'platform') loadPlatformInsights();
}

function renderScoreBar(label, value, isNA = false) {
  const pct = isNA ? 0 : Math.max(0, Math.min(100, Number(value) || 0));
  return `
    <div class="mb-3">
      <div class="flex justify-between text-xs mb-1">
        <span>${escapeHtml(label)}</span>
        <span class="tabular text-muted">${isNA ? 'N/A' : `${pct}%`}</span>
      </div>
      <div style="height:7px;background:var(--bg-subtle);border-radius:2px;overflow:hidden;">
        <div style="height:100%;width:${pct}%;background:${pct >= 70 ? '#0A0A0A' : '#FF5A1F'};transition:width 0.35s ease;"></div>
      </div>
    </div>
  `;
}

function renderDistributionBars(dist) {
  const maxCount = Math.max(1, ...dist.map((d) => d.count));
  return `
    <div style="display:flex;align-items:flex-end;gap:14px;height:150px;padding-top:16px;border-bottom:1px solid var(--border);">
      ${dist
        .map((d) => {
          const h = d.count === 0 ? 4 : Math.max(14, Math.round((d.count / maxCount) * 105));
          return `
            <div style="flex:1;display:flex;flex-direction:column;align-items:center;gap:6px;">
              <span class="text-xs tabular text-muted">${d.count}</span>
              <div style="width:100%;max-width:44px;height:${h}px;background:${d.band.startsWith('80') ? '#0A0A0A' : '#FF5A1F'};border-radius:2px 2px 0 0;"></div>
              <span class="text-xs text-muted">${escapeHtml(d.band)}</span>
            </div>
          `;
        })
        .join('')}
    </div>
  `;
}

function renderRankedCountList(items, key, emptyMsg) {
  if (!items || !items.length) return `<p class="text-xs text-muted">${escapeHtml(emptyMsg)}</p>`;
  return `<div style="display:flex;flex-direction:column;gap:8px;">${items
    .map(
      (item) => `<div class="entry-card flex justify-between items-center gap-2" style="margin-bottom:0;"><span class="text-xs">${escapeHtml(item[key])}</span><span class="badge tabular">${item.count}×</span></div>`
    )
    .join('')}</div>`;
}

export function renderSparklineSVG(points) {
  const w = 520;
  const h = 155;
  const pad = 22;
  const coords = points.map((p, i) => {
    const x = points.length === 1 ? w / 2 : pad + (i / (points.length - 1)) * (w - pad * 2);
    const y = h - pad - (Math.max(0, Math.min(100, p.score)) / 100) * (h - pad * 2);
    return { x, y, score: p.score, label: p.label };
  });
  const polyline = coords.map((c) => `${c.x.toFixed(1)},${c.y.toFixed(1)}`).join(' ');
  return `
    <svg viewBox="0 0 ${w} ${h}" style="width:100%;height:auto;display:block;" role="img" aria-label="Compatibility score progression chart">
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
