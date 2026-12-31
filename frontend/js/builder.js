/**
 * ReZoom AI — Split-Screen Resume Builder & Live Paper Preview
 */

import { api } from './api.js';
import { escapeHtml, openModal, runStagedTask, showToast } from './interactions.js';
import { RESUME_TEMPLATES, renderResumeHTML } from './templates.js';

const DEFAULT_SECTION_ORDER = [
  'summary',
  'experience',
  'education',
  'skills',
  'projects',
  'certifications',
  'achievements',
  'languages',
];

const SECTION_LABELS = {
  summary: 'Professional Summary',
  experience: 'Work Experience',
  education: 'Education',
  skills: 'Skills',
  projects: 'Projects',
  certifications: 'Certifications',
  achievements: 'Achievements',
  languages: 'Languages',
};

export function createEmptyResumeData() {
  return {
    name: '',
    headline: '',
    email: '',
    phone: '',
    location: '',
    linkedin: '',
    website: '',
    summary: '',
    education: [{ university: '', degree: '', city: '', country: '', grades: '', start: '', end: '' }],
    experience: [{ company: '', role: '', location: '', start: '', end: '', description: '' }],
    projects: [{ name: '', tech: '', link: '', description: '' }],
    tech_skills: [{ type: 'Core Skills', skills: '' }],
    soft_skills: [],
    certifications: [],
    achievements: [],
    languages: [],
    custom_sections: [],
    section_order: [...DEFAULT_SECTION_ORDER],
  };
}

function deepClone(obj) {
  return JSON.parse(JSON.stringify(obj));
}

function hasMeaningfulResumeContent(data) {
  const filled = (value) => typeof value === 'string' && value.trim().length > 0;
  const hasEntry = (items, fields) =>
    Array.isArray(items) && items.some((item) => fields.some((field) => filled(item?.[field])));

  if (['name', 'headline', 'email', 'phone', 'location', 'linkedin', 'website', 'summary'].some((key) => filled(data?.[key]))) {
    return true;
  }

  if (hasEntry(data?.experience, ['company', 'role', 'location', 'start', 'end', 'description'])) return true;
  if (hasEntry(data?.education, ['university', 'degree', 'city', 'country', 'grades', 'start', 'end'])) return true;
  if (hasEntry(data?.projects, ['name', 'tech', 'link', 'description'])) return true;
  if (hasEntry(data?.tech_skills, ['skills'])) return true;
  if (Array.isArray(data?.soft_skills) && data.soft_skills.some(filled)) return true;
  if (hasEntry(data?.certifications, ['name', 'issuer', 'date', 'credential_id'])) return true;
  if (hasEntry(data?.achievements, ['title', 'description', 'date'])) return true;
  if (hasEntry(data?.languages, ['name', 'proficiency'])) return true;
  if (Array.isArray(data?.custom_sections) && data.custom_sections.some((section) =>
    filled(section?.title) || hasEntry(section?.items, ['title', 'subtitle', 'date', 'description'])
  )) return true;

  return false;
}

function triggerBlobDownload(url, filename) {
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  setTimeout(() => URL.revokeObjectURL(url), 10000);
}

export class ResumeBuilderController {
  constructor(rootEl, { onResumesChanged, onNavigate }) {
    this.rootEl = rootEl;
    this.onResumesChanged = onResumesChanged;
    this.onNavigate = onNavigate;
    this.activeResume = null;
    this.data = createEmptyResumeData();
    this.template = 'classic';
    this.title = 'Untitled Resume';
    this.zoom = 0.78;
    this.currentPage = 1;
    this.totalPages = 1;
    this.openSections = new Set(['personal', 'summary', 'experience']);
    this.undoStack = [];
    this.redoStack = [];
    this.autosaveTimer = null;
    this.saveState = 'Saved';
    this.mobileMode = 'edit';
    this.previewResizeObserver = null;
  }

  async loadResume(resumeObj) {
    if (resumeObj) {
      this.activeResume = resumeObj;
      this.title = resumeObj.title || 'Untitled Resume';
      this.template = resumeObj.template || 'classic';
      this.data = { ...createEmptyResumeData(), ...deepClone(resumeObj.data || {}) };
      if (!Array.isArray(this.data.section_order) || !this.data.section_order.length) {
        this.data.section_order = [...DEFAULT_SECTION_ORDER];
      }
      this.undoStack = [];
      this.redoStack = [];
      this.saveState = 'Saved';
      this.render();
    }
  }

  pushUndoSnapshot() {
    this.undoStack.push(JSON.stringify({ data: this.data, title: this.title, template: this.template }));
    if (this.undoStack.length > 40) this.undoStack.shift();
    this.redoStack = [];
  }

  undo() {
    if (!this.undoStack.length) return;
    this.redoStack.push(JSON.stringify({ data: this.data, title: this.title, template: this.template }));
    const prev = JSON.parse(this.undoStack.pop());
    this.data = prev.data;
    this.title = prev.title;
    this.template = prev.template;
    this.scheduleAutosave();
    this.render();
  }

  redo() {
    if (!this.redoStack.length) return;
    this.undoStack.push(JSON.stringify({ data: this.data, title: this.title, template: this.template }));
    const next = JSON.parse(this.redoStack.pop());
    this.data = next.data;
    this.title = next.title;
    this.template = next.template;
    this.scheduleAutosave();
    this.render();
  }

  scheduleAutosave() {
    this.saveState = 'Saving...';
    this.updateSaveIndicator();
    if (this.autosaveTimer) clearTimeout(this.autosaveTimer);
    this.autosaveTimer = setTimeout(() => this.persistNow(), 900);
  }

  async persistNow({ snapshotLabel = null } = {}) {
    if (!this.activeResume) {
      try {
        const res = await api.createResume({
          title: this.title || 'Untitled Resume',
          template: this.template,
          data: this.data,
        });
        this.activeResume = res.resume;
        this.saveState = `Autosaved · ${new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}`;
        this.updateSaveIndicator();
        this.onResumesChanged?.();
      } catch (err) {
        this.saveState = 'Save failed';
        this.updateSaveIndicator();
      }
      return;
    }

    try {
      const res = await api.updateResume(this.activeResume.id, {
        title: this.title,
        template: this.template,
        data: this.data,
        create_snapshot: Boolean(snapshotLabel),
        snapshot_label: snapshotLabel,
      });
      this.activeResume = res.resume;
      this.saveState = `Autosaved · ${new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}`;
      this.updateSaveIndicator();
      this.onResumesChanged?.();
    } catch (err) {
      this.saveState = 'Save failed';
      this.updateSaveIndicator();
      showToast(err.message || 'Autosave failed', 'error');
    }
  }

  updateSaveIndicator() {
    const el = this.rootEl.querySelector('#builder-save-status');
    if (el) el.textContent = this.saveState;
  }

  updateLivePreviewOnly() {
    const host = this.rootEl.querySelector('#builder-paper-host');
    const vp = this.rootEl.querySelector('#builder-preview-viewport');
    if (!host) return;
    host.innerHTML = renderResumeHTML(this.data, this.template);
    const sheet = host.querySelector('.paper-sheet');
    if (sheet) {
      const approxPages = Math.max(1, Math.ceil(sheet.scrollHeight / 1123));
      this.totalPages = approxPages;
      if (this.currentPage > this.totalPages) this.currentPage = this.totalPages;
    }
    this.applyPreviewScale(vp, host, sheet);
    const pageLabel = this.rootEl.querySelector('#builder-page-label');
    if (pageLabel) pageLabel.textContent = `Page ${this.currentPage} of ${this.totalPages}`;
  }

  applyPreviewScale(vp, host, sheet) {
    if (!host) return;
    const isNarrow = window.innerWidth <= 900;
    const availW = vp ? Math.max(240, vp.clientWidth - (isNarrow ? 24 : 56)) : 700;
    const effectiveScale = isNarrow ? Math.min(this.zoom, availW / 794) : this.zoom;
    host.style.transform = `scale(${effectiveScale.toFixed(4)})`;
    host.style.transformOrigin = isNarrow ? 'top left' : 'top center';
    if (isNarrow && sheet) {
      host.style.width = '794px';
      host.style.marginBottom = `${Math.round(sheet.scrollHeight * (effectiveScale - 1))}px`;
      host.style.marginRight = `${Math.round(794 * (effectiveScale - 1))}px`;
    } else {
      host.style.width = '';
      host.style.marginBottom = '';
      host.style.marginRight = '';
    }
  }

  async openAIAssistModal(sectionType, currentText, applyFn) {
    if (!currentText?.trim()) {
      showToast('Enter some content first so the AI assistant can refine it without fabricating.', 'error');
      return;
    }
    const { backdrop } = openModal({
      title: `AI Writing Assistant · ${sectionType}`,
      bodyHtml: `
        <p class="text-sm text-secondary mb-3">Choose a transformation. Your original text is preserved until you explicitly accept.</p>
        <div class="flex gap-2 mb-4" style="flex-wrap:wrap;">
          <button type="button" class="btn btn-outline btn-sm" data-ai-act="rewrite">Rewrite</button>
          <button type="button" class="btn btn-outline btn-sm" data-ai-act="shorten">Shorten</button>
          <button type="button" class="btn btn-outline btn-sm" data-ai-act="expand">Expand</button>
          <button type="button" class="btn btn-outline btn-sm" data-ai-act="professional">More Professional</button>
          <button type="button" class="btn btn-outline btn-sm" data-ai-act="tone" data-tone="executive">Executive Tone</button>
          <button type="button" class="btn btn-outline btn-sm" data-ai-act="suggest">Suggest Angles</button>
        </div>
        <div id="ai-assist-stage"></div>
        <div id="ai-assist-diff" class="hidden">
          <div class="field mb-3">
            <label>Original (Preserved)</label>
            <textarea class="textarea" rows="3" readonly style="background:var(--bg-studio);">${escapeHtml(currentText)}</textarea>
          </div>
          <div class="field mb-2">
            <label class="text-accent">Suggested Revision (Editable before accepting)</label>
            <textarea id="ai-assist-output" class="textarea" rows="4"></textarea>
          </div>
          <p id="ai-assist-notes" class="text-xs text-muted"></p>
        </div>
      `,
      confirmLabel: 'Accept Change',
      onConfirm: () => {
        const out = backdrop.querySelector('#ai-assist-output')?.value;
        if (!out || !out.trim()) {
          showToast('Run an AI action first or close the modal.', 'error');
          return false;
        }
        this.pushUndoSnapshot();
        applyFn(out.trim());
        this.scheduleAutosave();
        this.render();
        showToast('Applied AI revision.');
        return true;
      },
    });

    const stageEl = backdrop.querySelector('#ai-assist-stage');
    const diffEl = backdrop.querySelector('#ai-assist-diff');
    const outputEl = backdrop.querySelector('#ai-assist-output');
    const notesEl = backdrop.querySelector('#ai-assist-notes');

    backdrop.querySelectorAll('[data-ai-act]').forEach((btn) => {
      btn.addEventListener('click', () => {
        const action = btn.dataset.aiAct;
        const tone = btn.dataset.tone || 'executive';
        const run = () =>
          runStagedTask(stageEl, {
            title: 'AI Writing Assistant',
            stages: ['Reviewing your original phrasing', 'Refining clarity without inventing facts', 'Preparing comparison'],
            onRetry: run,
            taskFn: (signal) =>
              api.aiAssist(
                {
                  action,
                  text: currentText,
                  section_type: sectionType,
                  tone,
                  resume_id: this.activeResume?.id,
                },
                signal
              ),
          }).then((res) => {
            if (!res) return;
            diffEl.classList.remove('hidden');
            outputEl.value = res.suggested_text || (res.alternatives || []).join('\n\n');
            notesEl.textContent = res.notes || '';
          });
        run();
      });
    });
  }

  async openVersionHistoryModal() {
    if (!this.activeResume) {
      showToast('Save your resume first to view version history.', 'error');
      return;
    }
    const { backdrop } = openModal({
      title: 'Resume Version History',
      bodyHtml: `
        <div class="flex gap-2 mb-4">
          <input id="ver-label-input" class="input" type="text" placeholder="Checkpoint label (e.g., Tailored for Backend Role)">
          <button type="button" class="btn btn-primary btn-sm" id="ver-save-btn">Save Snapshot</button>
        </div>
        <div id="ver-list-host"><p class="text-sm text-muted">Loading versions...</p></div>
      `,
      confirmLabel: 'Close',
      showCancel: false,
    });

    const loadList = async () => {
      const host = backdrop.querySelector('#ver-list-host');
      try {
        const res = await api.listVersions(this.activeResume.id);
        const versions = res.versions || [];
        if (!versions.length) {
          host.innerHTML = '<p class="text-sm text-muted">No saved versions yet.</p>';
          return;
        }
        host.innerHTML = versions
          .map(
            (v) => `
              <div class="entry-card flex items-center justify-between gap-2">
                <div>
                  <div class="flex items-center gap-2">
                    <span class="badge badge-ink">v${v.version_number}</span>
                    <strong class="text-sm">${escapeHtml(v.label)}</strong>
                    <span class="badge">${escapeHtml(v.template)}</span>
                  </div>
                  <div class="text-xs text-muted mt-2">${new Date(v.created_at).toLocaleString()}</div>
                </div>
                <button type="button" class="btn btn-outline btn-sm" data-restore-vid="${v.id}">Restore</button>
              </div>
            `
          )
          .join('');
        host.querySelectorAll('[data-restore-vid]').forEach((btn) => {
          btn.addEventListener('click', async () => {
            btn.disabled = true;
            try {
              const restored = await api.restoreVersion(this.activeResume.id, btn.dataset.restoreVid);
              await this.loadResume(restored.resume);
              showToast('Version restored.');
              loadList();
            } catch (err) {
              showToast(err.message, 'error');
              btn.disabled = false;
            }
          });
        });
      } catch (err) {
        host.innerHTML = `<p class="text-sm text-accent">${escapeHtml(err.message)}</p>`;
      }
    };

    backdrop.querySelector('#ver-save-btn').addEventListener('click', async () => {
      const label = backdrop.querySelector('#ver-label-input').value.trim() || 'Manual checkpoint';
      await this.persistNow({ snapshotLabel: label });
      backdrop.querySelector('#ver-label-input').value = '';
      loadList();
    });

    loadList();
  }

  moveSectionOrder(key, dir) {
    const order = [...this.data.section_order];
    const idx = order.indexOf(key);
    const target = idx + dir;
    if (idx < 0 || target < 0 || target >= order.length) return;
    this.pushUndoSnapshot();
    [order[idx], order[target]] = [order[target], order[idx]];
    this.data.section_order = order;
    this.scheduleAutosave();
    this.render();
  }

  moveItem(arrKey, idx, dir) {
    const arr = this.data[arrKey];
    if (!Array.isArray(arr)) return;
    const target = idx + dir;
    if (target < 0 || target >= arr.length) return;
    this.pushUndoSnapshot();
    [arr[idx], arr[target]] = [arr[target], arr[idx]];
    this.scheduleAutosave();
    this.render();
  }

  render() {
    // Ensure custom sections exist in section_order
    (this.data.custom_sections || []).forEach((c) => {
      const k = `custom:${c.id}`;
      if (!this.data.section_order.includes(k)) this.data.section_order.push(k);
    });

    const d = this.data;

    this.rootEl.innerHTML = `
      <div class="builder-toolbar">
        <div class="flex items-center gap-3" style="flex-wrap:wrap;">
          <input id="builder-title-input" class="input" style="width:230px;font-weight:600;" type="text" value="${escapeHtml(this.title)}" aria-label="Resume title">
          <span class="badge" id="builder-save-status">${escapeHtml(this.saveState)}</span>
        </div>

        <div class="flex items-center gap-2" style="flex-wrap:wrap;">
          <label class="btn btn-outline btn-sm" style="cursor:pointer;">
            Import PDF
            <input type="file" id="builder-pdf-import" accept=".pdf" class="sr-only">
          </label>
          <button type="button" class="btn btn-outline btn-sm" id="builder-undo" ${this.undoStack.length ? '' : 'disabled'} title="Undo (Ctrl+Z)">Undo</button>
          <button type="button" class="btn btn-outline btn-sm" id="builder-redo" ${this.redoStack.length ? '' : 'disabled'} title="Redo (Ctrl+Shift+Z)">Redo</button>
          <button type="button" class="btn btn-outline btn-sm" id="builder-versions">Versions</button>
          <button type="button" class="btn btn-outline btn-sm" id="builder-duplicate">Duplicate</button>
          <button type="button" class="btn btn-primary btn-sm" id="builder-print" title="Download resume as PDF" aria-label="Download PDF">
            <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 3v12m0 0 4-4m-4 4-4-4"/><path d="M5 17v3h14v-3"/></svg>
            PDF
          </button>
        </div>
      </div>

      <div id="builder-stage-host"></div>

      <div class="mobile-builder-switch">
        <button type="button" class="btn ${this.mobileMode === 'edit' ? 'btn-ink' : 'btn-outline'} btn-sm w-full" data-mob-mode="edit">Edit Sections</button>
        <button type="button" class="btn ${this.mobileMode === 'preview' ? 'btn-ink' : 'btn-outline'} btn-sm w-full" data-mob-mode="preview">Live Preview</button>
      </div>

      <div class="builder-split" data-mobile-view="${this.mobileMode}">
        <div class="builder-editor-pane" id="builder-editor-pane">
          ${this.renderPersonalSection(d)}
          ${this.data.section_order.map((key) => this.renderDynamicSection(key, d)).join('')}

          <div class="panel-subtle mt-4" style="padding:14px;">
            <div class="flex items-center justify-between gap-2" style="flex-wrap:wrap;">
              <div>
                <strong class="text-sm">Custom Section</strong>
                <p class="text-xs text-muted">Add Awards, Publications, Volunteering, or Speaking.</p>
              </div>
              <button type="button" class="btn btn-outline btn-sm" id="btn-add-custom-section">+ Add Custom Section</button>
            </div>
          </div>
        </div>

        <div class="builder-preview-pane">
          <div class="preview-controls-bar">
            <div class="flex items-center gap-2">
              <label for="builder-template-select" class="text-xs text-muted" style="font-weight:600;">TEMPLATE</label>
              <select id="builder-template-select" class="select" style="width:auto;padding:5px 10px;font-size:0.82rem;">
                ${RESUME_TEMPLATES.map((t) => `<option value="${t.id}" ${t.id === this.template ? 'selected' : ''}>${t.name}</option>`).join('')}
              </select>
            </div>
            <div class="flex items-center gap-2">
              <button type="button" class="btn btn-ghost btn-sm" id="page-prev" aria-label="Previous page">‹</button>
              <span class="text-xs tabular text-muted" id="builder-page-label">Page ${this.currentPage} of ${this.totalPages}</span>
              <button type="button" class="btn btn-ghost btn-sm" id="page-next" aria-label="Next page">›</button>
            </div>
            <div class="flex items-center gap-2">
              <button type="button" class="btn btn-outline btn-sm" id="zoom-out" aria-label="Zoom out">−</button>
              <span class="text-xs tabular" id="zoom-label">${Math.round(this.zoom * 100)}%</span>
              <button type="button" class="btn btn-outline btn-sm" id="zoom-in" aria-label="Zoom in">+</button>
            </div>
          </div>
          <div class="preview-viewport" id="builder-preview-viewport">
            <div class="preview-scale-wrap printable-resume-root" id="builder-paper-host" style="transform:scale(${this.zoom});"></div>
          </div>
        </div>
      </div>
    `;

    this.bindEvents();
    this.updateLivePreviewOnly();

    // Recalculate the scaled paper whenever the preview pane changes size
    // (phone rotation, responsive breakpoint changes, or desktop resizing).
    this.previewResizeObserver?.disconnect();
    this.previewResizeObserver = null;
    const previewViewport = this.rootEl.querySelector('#builder-preview-viewport');
    if (previewViewport && typeof ResizeObserver !== 'undefined') {
      this.previewResizeObserver = new ResizeObserver(() => {
        const host = this.rootEl.querySelector('#builder-paper-host');
        const sheet = host?.querySelector('.paper-sheet');
        this.applyPreviewScale(previewViewport, host, sheet);
      });
      this.previewResizeObserver.observe(previewViewport);
    }
  }

  renderPersonalSection(d) {
    const open = this.openSections.has('personal');
    return `
      <div class="editor-section ${open ? 'open' : ''}" data-section-id="personal">
        <div class="editor-section-header" data-toggle-sec="personal">
          <strong class="text-sm">Personal Information</strong>
          <span class="text-xs text-muted">${open ? 'Hide' : 'Edit'}</span>
        </div>
        <div class="editor-section-body">
          <div class="grid-2">
            <div class="field"><label>Full Name</label><input class="input" data-bind="name" value="${escapeHtml(d.name)}"></div>
            <div class="field"><label>Headline / Target Role</label><input class="input" data-bind="headline" value="${escapeHtml(d.headline)}"></div>
            <div class="field"><label>Email</label><input class="input" type="email" data-bind="email" value="${escapeHtml(d.email)}"></div>
            <div class="field"><label>Phone</label><input class="input" data-bind="phone" value="${escapeHtml(d.phone)}"></div>
            <div class="field"><label>Location</label><input class="input" data-bind="location" value="${escapeHtml(d.location)}"></div>
            <div class="field"><label>LinkedIn</label><input class="input" data-bind="linkedin" value="${escapeHtml(d.linkedin)}"></div>
          </div>
          <div class="field mt-2"><label>Portfolio / Website</label><input class="input" data-bind="website" value="${escapeHtml(d.website)}"></div>
        </div>
      </div>
    `;
  }

  renderDynamicSection(key, d) {
    const open = this.openSections.has(key);
    let title = SECTION_LABELS[key] || '';
    if (key.startsWith('custom:')) {
      const custom = (d.custom_sections || []).find((c) => `custom:${c.id}` === key);
      if (!custom) return '';
      title = custom.title || 'Custom Section';
    }

    let bodyHtml = '';
    if (key === 'summary') {
      bodyHtml = `
        <div class="flex items-center justify-between mb-2">
          <span class="text-xs text-muted">2–4 concise sentences summarizing domain experience</span>
          <button type="button" class="btn btn-outline btn-sm" id="ai-assist-summary">AI Assist</button>
        </div>
        <textarea class="textarea" rows="4" data-bind="summary" placeholder="Write a focused professional summary...">${escapeHtml(d.summary)}</textarea>
      `;
    } else if (key === 'experience') {
      bodyHtml = `
        ${(d.experience || [])
          .map(
            (exp, i) => `
          <div class="entry-card">
            <div class="flex items-center justify-between mb-2">
              <strong class="text-xs text-muted">ROLE ${i + 1}</strong>
              <div class="flex gap-2">
                <button type="button" class="btn btn-ghost btn-sm" data-ai-exp="${i}">AI Assist</button>
                <button type="button" class="btn btn-ghost btn-sm" data-item-move="experience:${i}:-1">↑</button>
                <button type="button" class="btn btn-ghost btn-sm" data-item-move="experience:${i}:1">↓</button>
                <button type="button" class="btn btn-ghost btn-sm" data-item-del="experience:${i}">Remove</button>
              </div>
            </div>
            <div class="grid-2">
              <div class="field"><label>Role / Title</label><input class="input" data-arr="experience:${i}:role" value="${escapeHtml(exp.role)}"></div>
              <div class="field"><label>Company</label><input class="input" data-arr="experience:${i}:company" value="${escapeHtml(exp.company)}"></div>
              <div class="field"><label>Start Date</label><input class="input" data-arr="experience:${i}:start" value="${escapeHtml(exp.start)}" placeholder="Jan 2023"></div>
              <div class="field"><label>End Date</label><input class="input" data-arr="experience:${i}:end" value="${escapeHtml(exp.end)}" placeholder="Present"></div>
            </div>
            <div class="field mt-2"><label>Location (Optional)</label><input class="input" data-arr="experience:${i}:location" value="${escapeHtml(exp.location)}"></div>
            <div class="field mt-2"><label>Accomplishments &amp; Bullets (one per line)</label><textarea class="textarea" rows="3" data-arr="experience:${i}:description">${escapeHtml(exp.description)}</textarea></div>
          </div>
        `
          )
          .join('')}
        <button type="button" class="btn btn-outline btn-sm" data-add-item="experience">+ Add Experience</button>
      `;
    } else if (key === 'education') {
      bodyHtml = `
        ${(d.education || [])
          .map(
            (edu, i) => `
          <div class="entry-card">
            <div class="flex items-center justify-between mb-2">
              <strong class="text-xs text-muted">EDUCATION ${i + 1}</strong>
              <div class="flex gap-2">
                <button type="button" class="btn btn-ghost btn-sm" data-item-move="education:${i}:-1">↑</button>
                <button type="button" class="btn btn-ghost btn-sm" data-item-move="education:${i}:1">↓</button>
                <button type="button" class="btn btn-ghost btn-sm" data-item-del="education:${i}">Remove</button>
              </div>
            </div>
            <div class="grid-2">
              <div class="field"><label>Institution</label><input class="input" data-arr="education:${i}:university" value="${escapeHtml(edu.university)}"></div>
              <div class="field"><label>Degree / Program</label><input class="input" data-arr="education:${i}:degree" value="${escapeHtml(edu.degree)}"></div>
              <div class="field"><label>City</label><input class="input" data-arr="education:${i}:city" value="${escapeHtml(edu.city)}"></div>
              <div class="field"><label>Country</label><input class="input" data-arr="education:${i}:country" value="${escapeHtml(edu.country)}"></div>
              <div class="field"><label>Grades / GPA</label><input class="input" data-arr="education:${i}:grades" value="${escapeHtml(edu.grades)}"></div>
              <div class="flex gap-2">
                <div class="field w-full"><label>Start</label><input class="input" data-arr="education:${i}:start" value="${escapeHtml(edu.start)}"></div>
                <div class="field w-full"><label>End</label><input class="input" data-arr="education:${i}:end" value="${escapeHtml(edu.end)}"></div>
              </div>
            </div>
          </div>
        `
          )
          .join('')}
        <button type="button" class="btn btn-outline btn-sm" data-add-item="education">+ Add Education</button>
      `;
    } else if (key === 'skills') {
      bodyHtml = `
        ${(d.tech_skills || [])
          .map(
            (sk, i) => `
          <div class="entry-card">
            <div class="flex items-center justify-between mb-2">
              <strong class="text-xs text-muted">SKILL GROUP ${i + 1}</strong>
              <button type="button" class="btn btn-ghost btn-sm" data-item-del="tech_skills:${i}">Remove</button>
            </div>
            <div class="grid-2">
              <div class="field"><label>Category</label><input class="input" data-arr="tech_skills:${i}:type" value="${escapeHtml(sk.type)}"></div>
              <div class="field"><label>Skills (comma separated)</label><input class="input" data-arr="tech_skills:${i}:skills" value="${escapeHtml(sk.skills)}"></div>
            </div>
          </div>
        `
          )
          .join('')}
        <button type="button" class="btn btn-outline btn-sm mb-3" data-add-item="tech_skills">+ Add Skill Category</button>
        <div class="field">
          <label>Soft Skills (comma separated)</label>
          <input class="input" id="builder-soft-skills" value="${escapeHtml((d.soft_skills || []).join(', '))}" placeholder="Leadership, Technical Writing, Cross-team Collaboration">
        </div>
      `;
    } else if (key === 'projects') {
      bodyHtml = `
        ${(d.projects || [])
          .map(
            (proj, i) => `
          <div class="entry-card">
            <div class="flex items-center justify-between mb-2">
              <strong class="text-xs text-muted">PROJECT ${i + 1}</strong>
              <div class="flex gap-2">
                <button type="button" class="btn btn-ghost btn-sm" data-ai-proj="${i}">AI Assist</button>
                <button type="button" class="btn btn-ghost btn-sm" data-item-del="projects:${i}">Remove</button>
              </div>
            </div>
            <div class="grid-2">
              <div class="field"><label>Project Name</label><input class="input" data-arr="projects:${i}:name" value="${escapeHtml(proj.name)}"></div>
              <div class="field"><label>Tech Stack</label><input class="input" data-arr="projects:${i}:tech" value="${escapeHtml(proj.tech)}"></div>
            </div>
            <div class="field mt-2"><label>Link (Optional)</label><input class="input" data-arr="projects:${i}:link" value="${escapeHtml(proj.link)}"></div>
            <div class="field mt-2"><label>Description</label><textarea class="textarea" rows="2" data-arr="projects:${i}:description">${escapeHtml(proj.description)}</textarea></div>
          </div>
        `
          )
          .join('')}
        <button type="button" class="btn btn-outline btn-sm" data-add-item="projects">+ Add Project</button>
      `;
    } else if (key === 'certifications') {
      bodyHtml = `
        ${(d.certifications || [])
          .map(
            (c, i) => `
          <div class="entry-card">
            <div class="flex items-center justify-between mb-2"><strong class="text-xs text-muted">CERTIFICATION ${i + 1}</strong><button type="button" class="btn btn-ghost btn-sm" data-item-del="certifications:${i}">Remove</button></div>
            <div class="grid-2">
              <div class="field"><label>Name</label><input class="input" data-arr="certifications:${i}:name" value="${escapeHtml(c.name)}"></div>
              <div class="field"><label>Issuer</label><input class="input" data-arr="certifications:${i}:issuer" value="${escapeHtml(c.issuer)}"></div>
              <div class="field"><label>Date</label><input class="input" data-arr="certifications:${i}:date" value="${escapeHtml(c.date)}"></div>
              <div class="field"><label>Credential ID</label><input class="input" data-arr="certifications:${i}:credential_id" value="${escapeHtml(c.credential_id)}"></div>
            </div>
          </div>
        `
          )
          .join('')}
        <button type="button" class="btn btn-outline btn-sm" data-add-item="certifications">+ Add Certification</button>
      `;
    } else if (key === 'achievements') {
      bodyHtml = `
        ${(d.achievements || [])
          .map(
            (a, i) => `
          <div class="entry-card">
            <div class="flex items-center justify-between mb-2"><strong class="text-xs text-muted">ACHIEVEMENT ${i + 1}</strong><button type="button" class="btn btn-ghost btn-sm" data-item-del="achievements:${i}">Remove</button></div>
            <div class="grid-2">
              <div class="field"><label>Title</label><input class="input" data-arr="achievements:${i}:title" value="${escapeHtml(a.title)}"></div>
              <div class="field"><label>Date</label><input class="input" data-arr="achievements:${i}:date" value="${escapeHtml(a.date)}"></div>
            </div>
            <div class="field mt-2"><label>Context / Outcome</label><input class="input" data-arr="achievements:${i}:description" value="${escapeHtml(a.description)}"></div>
          </div>
        `
          )
          .join('')}
        <button type="button" class="btn btn-outline btn-sm" data-add-item="achievements">+ Add Achievement</button>
      `;
    } else if (key === 'languages') {
      bodyHtml = `
        ${(d.languages || [])
          .map(
            (l, i) => `
          <div class="entry-card">
            <div class="flex items-center justify-between mb-2"><strong class="text-xs text-muted">LANGUAGE ${i + 1}</strong><button type="button" class="btn btn-ghost btn-sm" data-item-del="languages:${i}">Remove</button></div>
            <div class="grid-2">
              <div class="field"><label>Language</label><input class="input" data-arr="languages:${i}:name" value="${escapeHtml(l.name)}"></div>
              <div class="field"><label>Proficiency</label><input class="input" data-arr="languages:${i}:proficiency" value="${escapeHtml(l.proficiency)}" placeholder="Native / Fluent / B2"></div>
            </div>
          </div>
        `
          )
          .join('')}
        <button type="button" class="btn btn-outline btn-sm" data-add-item="languages">+ Add Language</button>
      `;
    } else if (key.startsWith('custom:')) {
      const custom = (d.custom_sections || []).find((c) => `custom:${c.id}` === key);
      bodyHtml = `
        <div class="flex items-center justify-between gap-2 mb-3">
          <div class="field w-full"><label>Section Heading</label><input class="input" data-custom-title="${escapeHtml(custom.id)}" value="${escapeHtml(custom.title)}"></div>
          <button type="button" class="btn btn-danger-outline btn-sm" style="margin-top:20px;" data-del-custom="${escapeHtml(custom.id)}">Delete Section</button>
        </div>
        ${(custom.items || [])
          .map(
            (item, idx) => `
          <div class="entry-card">
            <div class="flex items-center justify-between mb-2"><strong class="text-xs text-muted">ITEM ${idx + 1}</strong><button type="button" class="btn btn-ghost btn-sm" data-del-custom-item="${escapeHtml(custom.id)}:${idx}">Remove</button></div>
            <div class="grid-2">
              <div class="field"><label>Title</label><input class="input" data-custom-field="${escapeHtml(custom.id)}:${idx}:title" value="${escapeHtml(item.title)}"></div>
              <div class="field"><label>Subtitle</label><input class="input" data-custom-field="${escapeHtml(custom.id)}:${idx}:subtitle" value="${escapeHtml(item.subtitle)}"></div>
            </div>
            <div class="field mt-2"><label>Date</label><input class="input" data-custom-field="${escapeHtml(custom.id)}:${idx}:date" value="${escapeHtml(item.date)}"></div>
            <div class="field mt-2"><label>Description</label><textarea class="textarea" rows="2" data-custom-field="${escapeHtml(custom.id)}:${idx}:description">${escapeHtml(item.description)}</textarea></div>
          </div>
        `
          )
          .join('')}
        <button type="button" class="btn btn-outline btn-sm" data-add-custom-item="${escapeHtml(custom.id)}">+ Add Entry</button>
      `;
    }

    return `
      <div class="editor-section ${open ? 'open' : ''}" data-section-id="${escapeHtml(key)}">
        <div class="editor-section-header" data-toggle-sec="${escapeHtml(key)}">
          <strong class="text-sm">${escapeHtml(title)}</strong>
          <div class="flex items-center gap-2" onclick="event.stopPropagation()">
            <button type="button" class="btn btn-ghost btn-sm" data-sec-move="${escapeHtml(key)}:-1" title="Move section up">↑</button>
            <button type="button" class="btn btn-ghost btn-sm" data-sec-move="${escapeHtml(key)}:1" title="Move section down">↓</button>
          </div>
        </div>
        <div class="editor-section-body">${bodyHtml}</div>
      </div>
    `;
  }

  bindEvents() {
    const r = this.rootEl;

    r.querySelector('#builder-title-input')?.addEventListener('input', (e) => {
      this.title = e.target.value;
      this.scheduleAutosave();
    });

    r.querySelectorAll('[data-toggle-sec]').forEach((hdr) => {
      hdr.addEventListener('click', () => {
        const key = hdr.dataset.toggleSec;
        if (this.openSections.has(key)) this.openSections.delete(key);
        else this.openSections.add(key);
        hdr.closest('.editor-section')?.classList.toggle('open');
      });
    });

    r.querySelectorAll('[data-sec-move]').forEach((btn) => {
      btn.addEventListener('click', (e) => {
        e.stopPropagation();
        const [key, dir] = btn.dataset.secMove.split(':');
        // Handle custom:id:dir safely
        const parts = btn.dataset.secMove.split(':');
        const direction = parseInt(parts.pop(), 10);
        const secKey = parts.join(':');
        this.moveSectionOrder(secKey, direction);
      });
    });

    // Scalar fields
    r.querySelectorAll('[data-bind]').forEach((input) => {
      input.addEventListener('focus', () => this.pushUndoSnapshot(), { once: true });
      input.addEventListener('input', (e) => {
        this.data[e.target.dataset.bind] = e.target.value;
        this.updateLivePreviewOnly();
        this.scheduleAutosave();
      });
    });

    // Soft skills
    r.querySelector('#builder-soft-skills')?.addEventListener('input', (e) => {
      this.data.soft_skills = e.target.value
        .split(',')
        .map((s) => s.trim())
        .filter(Boolean);
      this.updateLivePreviewOnly();
      this.scheduleAutosave();
    });

    // Array fields
    r.querySelectorAll('[data-arr]').forEach((input) => {
      input.addEventListener('focus', () => this.pushUndoSnapshot(), { once: true });
      input.addEventListener('input', (e) => {
        const [arrKey, idxStr, field] = e.target.dataset.arr.split(':');
        const idx = parseInt(idxStr, 10);
        if (this.data[arrKey]?.[idx]) {
          this.data[arrKey][idx][field] = e.target.value;
          this.updateLivePreviewOnly();
          this.scheduleAutosave();
        }
      });
    });

    // Add item buttons
    const emptyTemplates = {
      experience: () => ({ company: '', role: '', location: '', start: '', end: '', description: '' }),
      education: () => ({ university: '', degree: '', city: '', country: '', grades: '', start: '', end: '' }),
      projects: () => ({ name: '', tech: '', link: '', description: '' }),
      tech_skills: () => ({ type: 'Category', skills: '' }),
      certifications: () => ({ name: '', issuer: '', date: '', credential_id: '' }),
      achievements: () => ({ title: '', description: '', date: '' }),
      languages: () => ({ name: '', proficiency: '' }),
    };

    r.querySelectorAll('[data-add-item]').forEach((btn) => {
      btn.addEventListener('click', () => {
        const key = btn.dataset.addItem;
        this.pushUndoSnapshot();
        this.data[key] = this.data[key] || [];
        this.data[key].push(emptyTemplates[key]());
        this.scheduleAutosave();
        this.render();
      });
    });

    r.querySelectorAll('[data-item-del]').forEach((btn) => {
      btn.addEventListener('click', () => {
        const [key, idxStr] = btn.dataset.itemDel.split(':');
        this.pushUndoSnapshot();
        this.data[key].splice(parseInt(idxStr, 10), 1);
        this.scheduleAutosave();
        this.render();
      });
    });

    r.querySelectorAll('[data-item-move]').forEach((btn) => {
      btn.addEventListener('click', () => {
        const [key, idxStr, dirStr] = btn.dataset.itemMove.split(':');
        this.moveItem(key, parseInt(idxStr, 10), parseInt(dirStr, 10));
      });
    });

    // Custom sections
    r.querySelector('#btn-add-custom-section')?.addEventListener('click', () => {
      this.pushUndoSnapshot();
      const cid = `c${Date.now().toString(36)}`;
      this.data.custom_sections = this.data.custom_sections || [];
      this.data.custom_sections.push({
        id: cid,
        title: 'Publications & Speaking',
        items: [{ title: '', subtitle: '', date: '', description: '' }],
      });
      this.data.section_order.push(`custom:${cid}`);
      this.openSections.add(`custom:${cid}`);
      this.scheduleAutosave();
      this.render();
    });

    r.querySelectorAll('[data-custom-title]').forEach((inp) => {
      inp.addEventListener('input', (e) => {
        const sec = this.data.custom_sections.find((c) => c.id === e.target.dataset.customTitle);
        if (sec) {
          sec.title = e.target.value;
          this.updateLivePreviewOnly();
          this.scheduleAutosave();
        }
      });
    });

    r.querySelectorAll('[data-del-custom]').forEach((btn) => {
      btn.addEventListener('click', () => {
        const cid = btn.dataset.delCustom;
        this.pushUndoSnapshot();
        this.data.custom_sections = this.data.custom_sections.filter((c) => c.id !== cid);
        this.data.section_order = this.data.section_order.filter((k) => k !== `custom:${cid}`);
        this.scheduleAutosave();
        this.render();
      });
    });

    r.querySelectorAll('[data-add-custom-item]').forEach((btn) => {
      btn.addEventListener('click', () => {
        const sec = this.data.custom_sections.find((c) => c.id === btn.dataset.addCustomItem);
        if (sec) {
          this.pushUndoSnapshot();
          sec.items.push({ title: '', subtitle: '', date: '', description: '' });
          this.scheduleAutosave();
          this.render();
        }
      });
    });

    r.querySelectorAll('[data-del-custom-item]').forEach((btn) => {
      btn.addEventListener('click', () => {
        const [cid, idxStr] = btn.dataset.delCustomItem.split(':');
        const sec = this.data.custom_sections.find((c) => c.id === cid);
        if (sec) {
          this.pushUndoSnapshot();
          sec.items.splice(parseInt(idxStr, 10), 1);
          this.scheduleAutosave();
          this.render();
        }
      });
    });

    r.querySelectorAll('[data-custom-field]').forEach((inp) => {
      inp.addEventListener('input', (e) => {
        const [cid, idxStr, field] = e.target.dataset.customField.split(':');
        const sec = this.data.custom_sections.find((c) => c.id === cid);
        const item = sec?.items?.[parseInt(idxStr, 10)];
        if (item) {
          item[field] = e.target.value;
          this.updateLivePreviewOnly();
          this.scheduleAutosave();
        }
      });
    });

    // AI Writing Assistant hooks
    r.querySelector('#ai-assist-summary')?.addEventListener('click', () => {
      this.openAIAssistModal('Professional Summary', this.data.summary, (text) => {
        this.data.summary = text;
      });
    });

    r.querySelectorAll('[data-ai-exp]').forEach((btn) => {
      btn.addEventListener('click', () => {
        const i = parseInt(btn.dataset.aiExp, 10);
        const exp = this.data.experience[i];
        this.openAIAssistModal(`Experience (${exp.company || 'Role'})`, exp.description, (text) => {
          this.data.experience[i].description = text;
        });
      });
    });

    r.querySelectorAll('[data-ai-proj]').forEach((btn) => {
      btn.addEventListener('click', () => {
        const i = parseInt(btn.dataset.aiProj, 10);
        const proj = this.data.projects[i];
        this.openAIAssistModal(`Project (${proj.name || 'Project'})`, proj.description, (text) => {
          this.data.projects[i].description = text;
        });
      });
    });

    // Toolbar controls
    r.querySelector('#builder-undo')?.addEventListener('click', () => this.undo());
    r.querySelector('#builder-redo')?.addEventListener('click', () => this.redo());
    r.querySelector('#builder-versions')?.addEventListener('click', () => this.openVersionHistoryModal());
    r.querySelector('#builder-print')?.addEventListener('click', () => {
      if (!hasMeaningfulResumeContent(this.data)) {
        showToast('Add some resume details before exporting a PDF.', 'error');
        return;
      }

      const sourceSheet = r.querySelector('#builder-paper-host .paper-sheet');
      if (!sourceSheet) {
        showToast('The resume preview is not ready. Please try again.', 'error');
        return;
      }

      // Copy the selected template's real styles into a standalone document.
      // Resolve stylesheet URLs against the app URL: outerHTML preserves
      // relative href values, which break inside an about:blank iframe.
      const styleAssets = [...document.querySelectorAll('link[rel="stylesheet"], style')]
        .map((node) => {
          if (node.tagName === 'LINK') {
            const link = document.createElement('link');
            link.rel = 'stylesheet';
            link.href = node.href;
            if (node.media) link.media = node.media;
            if (node.crossOrigin) link.crossOrigin = node.crossOrigin;
            return link.outerHTML;
          }
          return node.outerHTML;
        })
        .join('\n');

      const printFrame = document.createElement('iframe');
      printFrame.setAttribute('title', 'Resume PDF export');
      printFrame.style.cssText = 'position:fixed;left:0;top:0;width:1px;height:1px;border:0;opacity:0;pointer-events:none;';
      document.body.appendChild(printFrame);

      const printDoc = printFrame.contentDocument;
      if (!printDoc) {
        printFrame.remove();
        showToast('Could not prepare the PDF. Please try again.', 'error');
        return;
      }

      printDoc.open();
      printDoc.write(`<!doctype html>
        <html>
          <head>
            <meta charset="utf-8">
            <meta name="viewport" content="width=device-width, initial-scale=1">
            <base href="${document.baseURI}">
            ${styleAssets}
            <style>
              @page { size: A4 portrait; margin: 0; }
              html, body {
                margin: 0 !important;
                padding: 0 !important;
                width: 210mm !important;
                min-width: 0 !important;
                background: #fff !important;
                overflow: visible !important;
                -webkit-print-color-adjust: exact !important;
                print-color-adjust: exact !important;
              }
              body { display: block !important; }
              .paper-sheet {
                box-sizing: border-box !important;
                width: 210mm !important;
                min-height: 297mm !important;
                height: auto !important;
                margin: 0 !important;
                border: 0 !important;
                border-radius: 0 !important;
                box-shadow: none !important;
                overflow: visible !important;
                transform: none !important;
                break-after: auto !important;
                page-break-after: auto !important;
              }
            </style>
          </head>
          <body>${sourceSheet.outerHTML}</body>
        </html>`);
      printDoc.close();

      const waitForStylesheets = () => Promise.all(
        [...printDoc.querySelectorAll('link[rel="stylesheet"]')].map((link) => {
          if (link.sheet) return Promise.resolve();
          return new Promise((resolve) => {
            link.addEventListener('load', resolve, { once: true });
            link.addEventListener('error', resolve, { once: true });
          });
        })
      );

      const cleanup = () => {
        window.removeEventListener('afterprint', cleanup);
        setTimeout(() => printFrame.remove(), 1000);
      };
      window.addEventListener('afterprint', cleanup, { once: true });

      Promise.all([waitForStylesheets(), printDoc.fonts?.ready || Promise.resolve()])
        .then(() => {
          printFrame.contentWindow.focus();
          printFrame.contentWindow.print();
        })
        .catch(() => {
          printFrame.remove();
          showToast('Could not load the resume design for printing.', 'error');
        });
    });

    r.querySelector('#builder-duplicate')?.addEventListener('click', async () => {
      if (!this.activeResume) return;
      try {
        const res = await api.duplicateResume(this.activeResume.id);
        await this.loadResume(res.resume);
        this.onResumesChanged?.();
        showToast('Resume duplicated.');
      } catch (err) {
        showToast(err.message, 'error');
      }
    });

    // Template switcher
    r.querySelector('#builder-template-select')?.addEventListener('change', (e) => {
      this.pushUndoSnapshot();
      this.template = e.target.value;
      this.updateLivePreviewOnly();
      this.scheduleAutosave();
    });

    // Zoom & Pagination
    const updateZoom = () => {
      const wrap = r.querySelector('#builder-paper-host');
      const vp = r.querySelector('#builder-preview-viewport');
      const sheet = wrap?.querySelector('.paper-sheet');
      const lbl = r.querySelector('#zoom-label');
      this.applyPreviewScale(vp, wrap, sheet);
      if (lbl) lbl.textContent = `${Math.round(this.zoom * 100)}%`;
    };
    r.querySelector('#zoom-in')?.addEventListener('click', () => {
      this.zoom = Math.min(1.2, +(this.zoom + 0.08).toFixed(2));
      updateZoom();
    });
    r.querySelector('#zoom-out')?.addEventListener('click', () => {
      this.zoom = Math.max(0.4, +(this.zoom - 0.08).toFixed(2));
      updateZoom();
    });

    // Mobile view switch
    r.querySelectorAll('[data-mob-mode]').forEach((btn) => {
      btn.addEventListener('click', () => {
        this.mobileMode = btn.dataset.mobMode;
        this.render();
      });
    });

    const scrollPage = (delta) => {
      this.currentPage = Math.max(1, Math.min(this.totalPages, this.currentPage + delta));
      const vp = r.querySelector('#builder-preview-viewport');
      if (vp) vp.scrollTo({ top: (this.currentPage - 1) * 900, behavior: 'smooth' });
      const lbl = r.querySelector('#builder-page-label');
      if (lbl) lbl.textContent = `Page ${this.currentPage} of ${this.totalPages}`;
    };
    r.querySelector('#page-prev')?.addEventListener('click', () => scrollPage(-1));
    r.querySelector('#page-next')?.addEventListener('click', () => scrollPage(1));

    // PDF Import into builder
    r.querySelector('#builder-pdf-import')?.addEventListener('change', async (e) => {
      const file = e.target.files?.[0];
      if (!file) return;
      const stageHost = r.querySelector('#builder-stage-host');
      const formData = new FormData();
      formData.append('file', file);
      const run = () =>
        runStagedTask(stageHost, {
          title: 'Parsing Resume PDF',
          stages: ['Reading your document', 'Extracting experience and education', 'Organizing resume sections'],
          onRetry: run,
          taskFn: (signal) => api.parsePDF(formData, signal),
        }).then((res) => {
          if (!res?.data) return;
          this.pushUndoSnapshot();
          this.data = { ...createEmptyResumeData(), ...res.data };
          if (!this.title || this.title === 'Untitled Resume') {
            this.title = res.data.name ? `${res.data.name} Resume` : file.name.replace(/\.pdf$/i, '');
          }
          this.scheduleAutosave();
          this.render();
          showToast('Resume sections imported cleanly.');
        });
      run().catch(() => {});
    });


  }
}
