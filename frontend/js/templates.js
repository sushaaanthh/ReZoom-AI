/**
 * ReZoom AI — Live Paper Resume Preview Renderer
 * Supports 6 ATS-conscious templates: classic, modern, minimal, executive, technical, creative
 */

import { escapeHtml } from './interactions.js';

export const RESUME_TEMPLATES = [
  {
    id: 'classic',
    name: 'Classic',
    tag: 'Traditional',
    description: 'Single-column serif hierarchy tailored for academic, finance, and enterprise ATS systems.',
  },
  {
    id: 'modern',
    name: 'Modern',
    tag: 'Two-Column',
    description: 'Asymmetric Swiss grid separating metadata from career achievements with crisp orange rules.',
  },
  {
    id: 'minimal',
    name: 'Minimal',
    tag: 'Editorial',
    description: 'Generous whitespace, hairline dividers, and pure monochrome typography.',
  },
  {
    id: 'executive',
    name: 'Executive',
    tag: 'Leadership',
    description: 'Bold condensed header rule and structured leadership impact layout.',
  },
  {
    id: 'technical',
    name: 'Technical',
    tag: 'Dense Grid',
    description: 'Compact engineering layout prioritizing stack, architecture experience, and projects.',
  },
  {
    id: 'creative',
    name: 'Creative',
    tag: 'Studio',
    description: 'High-contrast deep black sidebar with bright orange name block for design & product roles.',
  },
];

function renderBullets(text) {
  const lines = String(text || '')
    .split(/\r?\n/)
    .map((l) => l.replace(/^[•\-*]\s*/, '').trim())
    .filter(Boolean);
  if (!lines.length) return '';
  if (lines.length === 1) return `<p style="margin-top:3px;">${escapeHtml(lines[0])}</p>`;
  return `<ul class="paper-bullet-list">${lines.map((l) => `<li>${escapeHtml(l)}</li>`).join('')}</ul>`;
}

function renderSectionContent(key, data) {
  switch (key) {
    case 'summary':
      if (!data.summary?.trim()) return '';
      return `<section><div class="doc-section-title">Professional Summary</div><p>${escapeHtml(data.summary)}</p></section>`;

    case 'experience': {
      const items = (data.experience || []).filter((e) => e.company || e.role || e.description);
      if (!items.length) return '';
      return `<section><div class="doc-section-title">Work Experience</div>${items
        .map((exp) => {
          const title = [exp.role, exp.company].filter(Boolean).map(escapeHtml).join(' — ');
          const dates = [exp.start, exp.end].filter(Boolean).map(escapeHtml).join(' – ');
          return `
            <div style="margin-bottom:9px;">
              <div class="paper-row-between">
                <strong>${title || 'Role'}</strong>
                <span class="paper-muted" style="font-size:0.88em;white-space:nowrap;">${dates}${exp.location ? ` · ${escapeHtml(exp.location)}` : ''}</span>
              </div>
              ${renderBullets(exp.description)}
            </div>
          `;
        })
        .join('')}</section>`;
    }

    case 'education': {
      const items = (data.education || []).filter((e) => e.university || e.degree);
      if (!items.length) return '';
      return `<section><div class="doc-section-title">Education</div>${items
        .map((edu) => {
          const dates = [edu.start, edu.end].filter(Boolean).map(escapeHtml).join(' – ');
          const loc = [edu.city, edu.country].filter(Boolean).map(escapeHtml).join(', ');
          return `
            <div style="margin-bottom:7px;">
              <div class="paper-row-between">
                <strong>${escapeHtml(edu.university || '')}</strong>
                <span class="paper-muted" style="font-size:0.88em;">${dates}</span>
              </div>
              <div class="paper-row-between">
                <span><em>${escapeHtml(edu.degree || '')}</em>${edu.grades ? ` · Grades: ${escapeHtml(edu.grades)}` : ''}</span>
                <span class="paper-muted" style="font-size:0.88em;">${loc}</span>
              </div>
            </div>
          `;
        })
        .join('')}</section>`;
    }

    case 'projects': {
      const items = (data.projects || []).filter((p) => p.name || p.description);
      if (!items.length) return '';
      return `<section><div class="doc-section-title">Projects</div>${items
        .map(
          (proj) => `
            <div style="margin-bottom:7px;">
              <div class="paper-row-between">
                <strong>${escapeHtml(proj.name || '')}${proj.tech ? ` <span class="paper-muted" style="font-weight:400;">(${escapeHtml(proj.tech)})</span>` : ''}</strong>
                ${proj.link ? `<span class="paper-muted" style="font-size:0.85em;">${escapeHtml(proj.link)}</span>` : ''}
              </div>
              ${renderBullets(proj.description)}
            </div>
          `
        )
        .join('')}</section>`;
    }

    case 'skills': {
      const tech = (data.tech_skills || []).filter((s) => s.skills || s.type);
      const soft = (data.soft_skills || []).filter(Boolean);
      if (!tech.length && !soft.length) return '';
      return `<section><div class="doc-section-title">Skills</div>
        ${tech.map((t) => `<div style="margin-bottom:3px;"><strong>${escapeHtml(t.type || 'Skills')}:</strong> ${escapeHtml(t.skills || '')}</div>`).join('')}
        ${soft.length ? `<div style="margin-top:3px;"><strong>Soft Skills:</strong> ${soft.map(escapeHtml).join(', ')}</div>` : ''}
      </section>`;
    }

    case 'certifications': {
      const items = (data.certifications || []).filter((c) => c.name);
      if (!items.length) return '';
      return `<section><div class="doc-section-title">Certifications</div>${items
        .map(
          (c) => `<div class="paper-row-between" style="margin-bottom:3px;">
            <span><strong>${escapeHtml(c.name)}</strong>${c.issuer ? ` — ${escapeHtml(c.issuer)}` : ''}${c.credential_id ? ` (${escapeHtml(c.credential_id)})` : ''}</span>
            <span class="paper-muted" style="font-size:0.88em;">${escapeHtml(c.date || '')}</span>
          </div>`
        )
        .join('')}</section>`;
    }

    case 'achievements': {
      const items = (data.achievements || []).filter((a) => a.title);
      if (!items.length) return '';
      return `<section><div class="doc-section-title">Achievements</div>${items
        .map(
          (a) => `<div style="margin-bottom:4px;">
            <div class="paper-row-between"><strong>${escapeHtml(a.title)}</strong><span class="paper-muted" style="font-size:0.88em;">${escapeHtml(a.date || '')}</span></div>
            ${a.description ? `<div>${escapeHtml(a.description)}</div>` : ''}
          </div>`
        )
        .join('')}</section>`;
    }

    case 'languages': {
      const items = (data.languages || []).filter((l) => l.name);
      if (!items.length) return '';
      return `<section><div class="doc-section-title">Languages</div><p>${items
        .map((l) => `${escapeHtml(l.name)}${l.proficiency ? ` (${escapeHtml(l.proficiency)})` : ''}`)
        .join(' · ')}</p></section>`;
    }

    default: {
      if (key.startsWith('custom:')) {
        const cid = key.slice(7);
        const custom = (data.custom_sections || []).find((c) => c.id === cid);
        if (!custom || !custom.title || !(custom.items || []).some((i) => i.title || i.description)) return '';
        return `<section><div class="doc-section-title">${escapeHtml(custom.title)}</div>${custom.items
          .filter((i) => i.title || i.description)
          .map(
            (i) => `<div style="margin-bottom:6px;">
              <div class="paper-row-between">
                <span><strong>${escapeHtml(i.title || '')}</strong>${i.subtitle ? ` — <em>${escapeHtml(i.subtitle)}</em>` : ''}</span>
                <span class="paper-muted" style="font-size:0.88em;">${escapeHtml(i.date || '')}</span>
              </div>
              ${renderBullets(i.description)}
            </div>`
          )
          .join('')}</section>`;
      }
      return '';
    }
  }
}

export function renderResumeHTML(data, templateId = 'classic') {
  const tpl = RESUME_TEMPLATES.some((t) => t.id === templateId) ? templateId : 'classic';
  const name = escapeHtml(data.name || 'Your Name');
  const headline = escapeHtml(data.headline || '');
  const contactParts = [data.email, data.phone, data.location, data.linkedin, data.website]
    .filter((v) => v && String(v).trim())
    .map(escapeHtml);

  const order = Array.isArray(data.section_order) && data.section_order.length
    ? [...data.section_order]
    : ['summary', 'experience', 'education', 'skills', 'projects', 'certifications', 'achievements', 'languages'];

  // Ensure any custom sections are included in render order
  (data.custom_sections || []).forEach((c) => {
    const key = `custom:${c.id}`;
    if (!order.includes(key)) order.push(key);
  });

  if (tpl === 'modern') {
    const leftKeys = new Set(['education', 'skills', 'languages']);
    const leftHtml = order.filter((k) => leftKeys.has(k)).map((k) => renderSectionContent(k, data)).join('');
    const rightHtml = order.filter((k) => !leftKeys.has(k)).map((k) => renderSectionContent(k, data)).join('');
    return `
      <div class="paper-sheet tpl-modern">
        <div class="doc-sidebar">
          <div class="doc-name">${name}</div>
          ${headline ? `<div class="doc-headline">${headline}</div>` : ''}
          <div class="doc-section-title">Contact</div>
          <div style="font-size:8.8pt;display:flex;flex-direction:column;gap:3px;">
            ${contactParts.map((c) => `<div>${c}</div>`).join('')}
          </div>
          ${leftHtml}
        </div>
        <div class="doc-main">${rightHtml}</div>
      </div>
    `;
  }

  if (tpl === 'creative') {
    const leftKeys = new Set(['skills', 'languages']);
    const leftHtml = order.filter((k) => leftKeys.has(k)).map((k) => renderSectionContent(k, data)).join('');
    const rightHtml = order.filter((k) => !leftKeys.has(k)).map((k) => renderSectionContent(k, data)).join('');
    return `
      <div class="paper-sheet tpl-creative">
        <div class="doc-sidebar">
          <div class="doc-name-box">
            <div class="doc-name">${name}</div>
            ${headline ? `<div class="doc-headline">${headline}</div>` : ''}
          </div>
          <div class="doc-left-title">Contact</div>
          <div style="font-size:8.8pt;display:flex;flex-direction:column;gap:4px;">
            ${contactParts.map((c) => `<div>${c}</div>`).join('')}
          </div>
          ${leftHtml.replace(/doc-section-title/g, 'doc-left-title')}
        </div>
        <div class="doc-main">${rightHtml}</div>
      </div>
    `;
  }

  if (tpl === 'technical') {
    return `
      <div class="paper-sheet tpl-technical">
        <div class="doc-header">
          <div>
            <div class="doc-name">${name}</div>
            ${headline ? `<div class="doc-headline">${headline}</div>` : ''}
          </div>
          <div class="doc-contact">${contactParts.join('<br>')}</div>
        </div>
        ${order.map((k) => renderSectionContent(k, data)).join('')}
      </div>
    `;
  }

  return `
    <div class="paper-sheet tpl-${tpl}">
      <div class="doc-header">
        <div class="doc-name">${name}</div>
        ${headline ? `<div class="doc-headline">${headline}</div>` : ''}
        <div class="doc-contact">${contactParts.join('  |  ')}</div>
      </div>
      ${order.map((k) => renderSectionContent(k, data)).join('')}
    </div>
  `;
}

export function renderTemplateThumbnail(templateId) {
  const sample = {
    name: 'Elena Rostova',
    headline: 'Senior Product Engineer',
    email: 'elena@studio.dev',
    phone: '+1 415 555 0142',
    location: 'Zurich, CH',
    summary: 'Systems-minded product engineer building accessible web platforms and developer workflows.',
    experience: [
      {
        company: 'Helvetia Cloud',
        role: 'Lead Frontend Architect',
        start: '2022',
        end: 'Present',
        description: 'Architected modular design system across 4 web applications.\nReduced document export latency by 38%.',
      },
    ],
    education: [{ university: 'ETH Zurich', degree: 'B.Sc. Computer Science', start: '2016', end: '2020' }],
    tech_skills: [{ type: 'Core', skills: 'TypeScript, Python, Flask, PostgreSQL' }],
    soft_skills: ['System Architecture', 'Technical Writing'],
  };
  return `
    <div class="tpl-thumb-frame">
      <div class="tpl-thumb-scaler">${renderResumeHTML(sample, templateId)}</div>
    </div>
  `;
}
