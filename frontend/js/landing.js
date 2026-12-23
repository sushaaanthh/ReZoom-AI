/**
 * ReZoom AI — Landing Page Interactive Behaviour
 */

import { initAmbientLighting, initMagneticButtons, escapeHtml, openModal } from './interactions.js';
import { initOpeningIntro } from './intro.js';
import { RESUME_TEMPLATES, renderResumeHTML, renderTemplateThumbnail } from './templates.js';

const HERO_SAMPLE_RESUME = {
  name: 'Elena Rostova',
  headline: 'Senior Product Engineer · Platform Systems',
  email: 'elena.rostova@studio.dev',
  phone: '+1 (415) 555-0142',
  location: 'Zurich, CH',
  linkedin: 'linkedin.com/in/elena-rostova',
  summary:
    'Product-focused software engineer specializing in design systems, Python API reliability, and document rendering pipelines.',
  experience: [
    {
      company: 'Helvetia Cloud AG',
      role: 'Senior Frontend Architect',
      start: '2022',
      end: 'Present',
      description:
        'Led unified Swiss design system across 4 customer-facing web applications.\nReduced PDF export failures by isolating LaTeX worker directories.',
    },
    {
      company: 'Nordic Telemetry',
      role: 'Software Engineer',
      start: '2020',
      end: '2022',
      description:
        'Built Flask REST services and PostgreSQL reporting views for real-time diagnostics.',
    },
  ],
  education: [
    {
      university: 'ETH Zurich',
      degree: 'B.Sc. Computer Science',
      city: 'Zurich',
      country: 'Switzerland',
      start: '2016',
      end: '2020',
    },
  ],
  tech_skills: [
    { type: 'Languages', skills: 'TypeScript, Python, SQL, HTML/CSS' },
    { type: 'Platforms', skills: 'Flask, Vite, Docker, LaTeX' },
  ],
  soft_skills: ['System Design', 'Technical Writing'],
};

let activeHeroTpl = 'classic';

function renderHeroPreview(templateId) {
  activeHeroTpl = templateId;
  const host = document.getElementById('hero-paper-content');
  const paperBox = document.getElementById('hero-live-paper');
  if (!host || !paperBox) return;

  const availW = Math.max(220, paperBox.clientWidth - (window.innerWidth <= 820 ? 28 : 60));
  const scale = Math.min(0.56, availW / 794);
  host.innerHTML = `<div style="position:relative;width:${Math.round(794 * scale)}px;height:${Math.round(1123 * scale * 0.68)}px;overflow:hidden;margin:0 auto;">
    <div style="transform:scale(${scale.toFixed(4)});transform-origin:top left;width:794px;">${renderResumeHTML(HERO_SAMPLE_RESUME, templateId)}</div>
  </div>`;
}

function renderTemplateGallery() {
  const grid = document.getElementById('landing-template-grid');
  if (!grid) return;
  grid.innerHTML = RESUME_TEMPLATES.map(
    (tpl) => `
      <article class="template-showcase-card">
        <div class="template-thumb">${renderTemplateThumbnail(tpl.id)}</div>
        <div class="template-card-body">
          <div>
            <div class="flex items-center gap-2">
              <strong style="font-size:1rem;">${escapeHtml(tpl.name)}</strong>
              <span class="badge">${escapeHtml(tpl.tag)}</span>
            </div>
            <p class="text-xs text-muted mt-2">${escapeHtml(tpl.description)}</p>
          </div>
          <a href="dashboard.html?tab=builder&template=${encodeURIComponent(tpl.id)}" class="btn btn-outline btn-sm">Use</a>
        </div>
      </article>
    `
  ).join('');
}

function initLiveSandbox() {
  const nameEl = document.getElementById('lp-name');
  const headEl = document.getElementById('lp-headline');
  const sumEl = document.getElementById('lp-summary');
  const skillsEl = document.getElementById('lp-skills');
  const sheet = document.getElementById('lp-live-sheet');
  if (!nameEl || !sheet) return;

  const update = () => {
    sheet.innerHTML = `
      <div class="doc-header" style="margin-bottom:14px;">
        <div class="doc-name" style="font-size:17pt;">${escapeHtml(nameEl.value || 'Your Name')}</div>
        <div class="doc-headline">${escapeHtml(headEl.value || '')}</div>
        <div class="doc-contact">aarav@example.com  /  github.com/aarav  /  Bengaluru</div>
      </div>
      <section>
        <div class="doc-section-title">Summary</div>
        <p>${escapeHtml(sumEl.value || '')}</p>
      </section>
      <section>
        <div class="doc-section-title">Technical Skills</div>
        <p><strong>Core Stack:</strong> ${escapeHtml(skillsEl.value || '')}</p>
      </section>
    `;
  };

  [nameEl, headEl, sumEl, skillsEl].forEach((el) => el.addEventListener('input', update));
  update();
}

function initLegalModals() {
  const docs = {
    privacy: {
      title: 'Privacy & Data Isolation Policy',
      body: `<p class="text-sm text-secondary mb-3">ReZoom AI isolates every user's resumes, version snapshots, analytics events, and notifications by user ID.</p>
             <p class="text-sm text-secondary mb-3">Uploaded PDFs are processed in memory for text extraction and are not permanently stored on disk. AI keys remain strictly on the backend server.</p>
             <p class="text-sm text-secondary">You may export all stored account data as JSON or permanently delete your account and associated records from Settings at any time.</p>`,
    },
    terms: {
      title: 'Terms of Service',
      body: `<p class="text-sm text-secondary mb-3">ReZoom AI provides resume authoring, AI phrasing assistance, heuristic ATS scoring, and document export tools.</p>
             <p class="text-sm text-secondary">Users remain responsible for verifying the accuracy of all resume statements, dates, metrics, and qualifications prior to submitting applications.</p>`,
    },
    'ai-policy': {
      title: 'Zero-Fabrication AI Policy',
      body: `<p class="text-sm text-secondary mb-3">ReZoom AI prompts and validation rules prohibit inventing employers, job titles, degrees, certifications, tools, or unverified numeric metrics.</p>
             <p class="text-sm text-secondary">Suggestions appear side-by-side for explicit acceptance or rejection and never overwrite your resume content automatically without consent.</p>`,
    },
  };

  document.querySelectorAll('[data-legal]').forEach((btn) => {
    btn.addEventListener('click', () => {
      const item = docs[btn.dataset.legal];
      if (!item) return;
      openModal({
        title: item.title,
        bodyHtml: item.body,
        confirmLabel: 'Close',
        showCancel: false,
      });
    });
  });
}

document.addEventListener('DOMContentLoaded', () => {
  initOpeningIntro();
  renderHeroPreview('classic');
  window.addEventListener('resize', () => renderHeroPreview(activeHeroTpl));
  renderTemplateGallery();
  initLiveSandbox();
  initLegalModals();
  initMagneticButtons();
  initAmbientLighting();

  document.querySelectorAll('[data-hero-tpl]').forEach((btn) => {
    btn.addEventListener('click', () => {
      document.querySelectorAll('[data-hero-tpl]').forEach((b) => b.classList.remove('active'));
      btn.classList.add('active');
      renderHeroPreview(btn.dataset.heroTpl);
    });
  });

  document.querySelectorAll('.faq-trigger').forEach((btn) => {
    btn.addEventListener('click', () => {
      const item = btn.closest('.faq-item');
      item?.classList.toggle('open');
    });
  });

  const menuBtn = document.getElementById('mobile-menu-toggle');
  const drawer = document.getElementById('mobile-nav-drawer');
  if (menuBtn && drawer) {
    menuBtn.addEventListener('click', () => {
      const open = drawer.classList.toggle('hidden');
      menuBtn.setAttribute('aria-expanded', String(!open));
    });
    drawer.querySelectorAll('a').forEach((a) =>
      a.addEventListener('click', () => {
        drawer.classList.add('hidden');
        menuBtn.setAttribute('aria-expanded', 'false');
      })
    );
  }
});
