/**
 * ReZoom AI — Landing Page Interactive Behaviour
 */

import { initAmbientLighting, initMagneticButtons, escapeHtml, openModal } from './interactions.js';
import { initOpeningIntro } from './intro.js';
import { initScrollReveals } from './reveal.js';
import { RESUME_TEMPLATES, renderResumeHTML, renderTemplateThumbnail } from './templates.js';

const HERO_SAMPLE_RESUME = {
  name: 'Elena Rostova',
  headline: 'Senior Product Engineer · Platform Systems',
  email: 'elena.rostova@studio.dev',
  phone: '+1 (415) 555-0142',
  location: 'Zurich, CH',
  linkedin: 'linkedin.com/in/elena-rostova',
  summary:
    'Product-focused software engineer specializing in design systems, reliable web services, and document workflows.',
  experience: [
    {
      company: 'Helvetia Cloud AG',
      role: 'Senior Frontend Architect',
      start: '2022',
      end: 'Present',
      description:
        'Led unified design system across 4 customer-facing web applications.\nImproved document export reliability and reduced support tickets.',
    },
    {
      company: 'Nordic Insights',
      role: 'Software Engineer',
      start: '2020',
      end: '2022',
      description:
        'Built backend services and reporting views for real-time customer dashboards.',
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
    { type: 'Tools', skills: 'Cloud Services, API Design, CI/CD' },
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
    (tpl, idx) => `
      <article class="template-showcase-card" data-reveal="scale" data-reveal-delay="${idx % 3}">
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

function initLegalModals() {
  const docs = {
    privacy: {
      title: 'Privacy & Data Use',
      body: `<p class="text-sm text-secondary mb-3">ReZoom AI stores account details and the resumes you choose to save so the workspace can provide its features. Do not upload information you are not comfortable processing through this service.</p>
             <p class="text-sm text-secondary mb-3">Resume text submitted for AI features is sent to the configured AI provider (Groq) to generate the requested result. The application is hosted on Vercel and uses Supabase PostgreSQL for account and resume data. These providers process data under their own terms and policies.</p>
             <p class="text-sm text-secondary mb-3">You can export available account data or request account deletion from Settings. Deletion removes application records, subject to operational backups or retention obligations outside the application's direct control.</p>
             <p class="text-sm text-secondary">This beta does not sell resume data. Avoid uploading government IDs, financial details, or information that is not needed for a resume. Contact the project through the GitHub feedback link for privacy questions.</p>`,
    },
    terms: {
      title: 'Terms of Service',
      body: `<p class="text-sm text-secondary mb-3">ReZoom AI provides resume editing, AI writing assistance, estimated job compatibility scoring, and document export tools.</p>
             <p class="text-sm text-secondary">You remain responsible for reviewing and verifying the accuracy of all resume statements, dates, metrics, and qualifications before applying.</p>`,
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
  initScrollReveals();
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
