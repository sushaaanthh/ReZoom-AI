import test from 'node:test';
import assert from 'node:assert/strict';
import { RESUME_TEMPLATES, renderResumeHTML } from '../js/templates.js';
import { ResumeBuilderController } from '../js/builder.js';

const sampleResume = {
  name: 'Jordan Example',
  headline: 'Software Engineer',
  email: 'jordan@example.com',
  summary: 'Builds reliable web applications.',
  experience: [{
    company: 'Example Co',
    role: 'Developer',
    start: 'Jan 2024',
    end: 'Present',
    description: 'Built a responsive application used by internal teams.',
  }],
  education: [{ university: 'Example University', degree: 'BSc Computer Science' }],
  tech_skills: [{ type: 'Languages', skills: 'JavaScript, Python' }],
  soft_skills: [],
  projects: [],
  certifications: [],
  achievements: [],
  languages: [],
  custom_sections: [],
  section_order: ['summary', 'experience', 'education', 'skills'],
};

test('all six resume templates render a paper sheet and preserve resume content', () => {
  assert.equal(RESUME_TEMPLATES.length, 6);
  for (const template of RESUME_TEMPLATES) {
    const html = renderResumeHTML(sampleResume, template.id);
    assert.match(html, /class="paper-sheet tpl-/);
    assert.ok(html.includes('Jordan Example'), `${template.id} should render the candidate name`);
    assert.ok(html.includes('Example Co'), `${template.id} should render experience`);
    assert.ok(html.includes('Builds reliable web applications.'), `${template.id} should render summary`);
  }
});

test('unknown template ids safely fall back to classic', () => {
  const html = renderResumeHTML(sampleResume, 'not-a-template');
  assert.match(html, /class="paper-sheet tpl-classic"/);
});

test('resume text is HTML-escaped in template output', () => {
  const unsafe = { ...sampleResume, name: '<img src=x onerror=alert(1)>' };
  const html = renderResumeHTML(unsafe, 'classic');
  assert.ok(!html.includes('<img src=x'));
  assert.ok(html.includes('&lt;img'));
});

test('resume preview scales to narrow mobile viewports without changing paper width', () => {
  const previousWindow = globalThis.window;
  globalThis.window = { innerWidth: 390 };
  try {
    const controller = new ResumeBuilderController({ querySelector: () => null }, {});
    controller.zoom = 0.78;
    const host = { style: {} };
    const viewport = { clientWidth: 360 };
    const sheet = { scrollHeight: 1123 };

    controller.applyPreviewScale(viewport, host, sheet);

    assert.equal(host.style.width, '794px');
    assert.match(host.style.transform, /^scale\(0\./);
    assert.equal(host.style.transformOrigin, 'top left');
    assert.ok(Number.parseFloat(host.style.marginBottom) < 0);
  } finally {
    if (previousWindow === undefined) delete globalThis.window;
    else globalThis.window = previousWindow;
  }
});
