/**
 * ReZoom AI — Authenticated Career Studio Workspace Controller
 */

import { api, setAuthToken } from './api.js';
import { renderJDMatcherView, renderOptimizerView, renderSparklineSVG } from './ai_views.js';
import { ResumeBuilderController, createEmptyResumeData } from './builder.js';
import { ICONS } from './icons.js';
import {
  escapeHtml,
  initAmbientLighting,
  initMagneticButtons,
  openModal,
  runStagedTask,
  showToast,
} from './interactions.js';
import { RESUME_TEMPLATES, renderTemplateThumbnail } from './templates.js';

const NAV_ITEMS = [
  { id: 'overview', label: 'Overview', icon: ICONS.overview },
  { id: 'resumes', label: 'My Resumes', icon: ICONS.resumes },
  { id: 'builder', label: 'Resume Builder', icon: ICONS.builder },
  { id: 'optimizer', label: 'AI Optimizer', icon: ICONS.optimizer },
  { id: 'matcher', label: 'JD Matcher', icon: ICONS.matcher },
  { id: 'templates', label: 'Resume Templates', icon: ICONS.templates },
  { id: 'settings', label: 'Settings', icon: ICONS.settings },
];

const TAB_ALIAS = {
  maker: 'builder',
  match: 'matcher',
  score: 'matcher',
  ats: 'matcher',
  analytics: 'overview',
};

const state = {
  user: null,
  resumes: [],
  activeResumeId: null,
  currentView: 'overview',
  resumeFilter: 'all',
  resumeSearch: '',
  resumeSort: 'updated',
  builderCtrl: null,
  pendingAnalysisId: null,
  pendingMatcherSubTab: 'workspace',
  pendingMatcherFile: null,
};

/* ==========================================================================
   INITIALIZATION & AUTHENTICATION
   ========================================================================== */
document.addEventListener('DOMContentLoaded', async () => {
  initTopChrome();
  bindAuthForms();

  window.addEventListener('rezoom:unauthorized', () => {
    setAuthToken('');
    state.user = null;
    showAuthGate('signin');
  });

  const params = new URLSearchParams(window.location.search);
  const resetToken = params.get('reset_token');
  if (resetToken) {
    showAuthGate('forgot');
    document.getElementById('rp-token').value = resetToken;
    return;
  }

  try {
    const me = await api.me();
    await enterWorkspace(me.user);
  } catch {
    const requestedAuth = params.get('auth') || 'signin';
    showAuthGate(requestedAuth);
  }
});

function showAuthGate(tab = 'signin') {
  document.getElementById('workspace-shell').classList.add('hidden');
  document.getElementById('auth-gate').classList.remove('hidden');
  switchAuthTab(tab);
  initMagneticButtons();
  initAmbientLighting();
}

function switchAuthTab(tab) {
  document.getElementById('auth-error-box').classList.add('hidden');
  document.querySelectorAll('[data-auth-tab]').forEach((btn) => {
    const active = btn.dataset.authTab === tab;
    btn.className = `btn ${active ? 'btn-ink' : 'btn-outline'} btn-sm w-full`;
  });
  document.getElementById('form-signin').classList.toggle('hidden', tab !== 'signin');
  document.getElementById('form-register').classList.toggle('hidden', tab !== 'register');
  document.getElementById('form-forgot').classList.toggle('hidden', tab !== 'forgot');
}

function showAuthError(msg) {
  const box = document.getElementById('auth-error-box');
  document.getElementById('auth-error-text').textContent = msg;
  box.classList.remove('hidden');
}

function bindAuthForms() {
  document.querySelectorAll('[data-auth-tab]').forEach((btn) => {
    btn.addEventListener('click', () => switchAuthTab(btn.dataset.authTab));
  });

  document.getElementById('form-signin').addEventListener('submit', async (e) => {
    e.preventDefault();
    try {
      const res = await api.login({
        email: document.getElementById('si-email').value.trim(),
        password: document.getElementById('si-password').value,
      });
      setAuthToken(res.token);
      await enterWorkspace(res.user);
    } catch (err) {
      showAuthError(err.message);
    }
  });

  document.getElementById('form-register').addEventListener('submit', async (e) => {
    e.preventDefault();
    try {
      const res = await api.register({
        name: document.getElementById('reg-name').value.trim(),
        email: document.getElementById('reg-email').value.trim(),
        password: document.getElementById('reg-password').value,
      });
      setAuthToken(res.token);
      await enterWorkspace(res.user);
    } catch (err) {
      showAuthError(err.message);
    }
  });

  document.getElementById('form-forgot-request').addEventListener('submit', async (e) => {
    e.preventDefault();
    const box = document.getElementById('fp-status-box');
    box.classList.remove('hidden');
    try {
      const res = await api.forgotPassword(document.getElementById('fp-email').value.trim());
      box.innerHTML = `<p class="text-xs text-secondary">${escapeHtml(res.message)}</p>${
        res.local_reset_token
          ? `<p class="text-xs mt-2">Local Reset Token: <code style="user-select:all;">${escapeHtml(res.local_reset_token)}</code></p>`
          : ''
      }`;
      if (res.local_reset_token) document.getElementById('rp-token').value = res.local_reset_token;
    } catch (err) {
      box.innerHTML = `<p class="text-xs text-accent">${escapeHtml(err.message)}</p>`;
    }
  });

  document.getElementById('form-reset-confirm').addEventListener('submit', async (e) => {
    e.preventDefault();
    try {
      const res = await api.resetPassword({
        token: document.getElementById('rp-token').value.trim(),
        new_password: document.getElementById('rp-password').value,
      });
      showToast(res.message || 'Password updated.');
      switchAuthTab('signin');
    } catch (err) {
      showAuthError(err.message);
    }
  });

  document.getElementById('btn-guest-session').addEventListener('click', async () => {
    try {
      const res = await api.guest();
      setAuthToken(res.token);
      await enterWorkspace(res.user);
    } catch (err) {
      showAuthError(err.message);
    }
  });
}

async function enterWorkspace(user) {
  state.user = user;
  applyUserPreferences(user);

  document.getElementById('auth-gate').classList.add('hidden');
  document.getElementById('workspace-shell').classList.remove('hidden');

  updateSidebarUserUI();
  renderSidebarNav();
  await refreshResumes();
  await refreshNotifications();
  refreshHealthStatus();

  const params = new URLSearchParams(window.location.search);
  const rawTab = (params.get('tab') || 'overview').toLowerCase();
  const mappedTab = TAB_ALIAS[rawTab] || rawTab;
  const tplParam = params.get('template');

  if (tplParam && RESUME_TEMPLATES.some((t) => t.id === tplParam)) {
    await startResumeWithTemplate(tplParam);
    return;
  }

  const validTab = NAV_ITEMS.some((i) => i.id === mappedTab) ? mappedTab : 'overview';
  navigateTo(validTab);
}

function applyUserPreferences(user) {
  const prefs = user?.preferences || {};
  document.body.classList.toggle('theme-dark', prefs.theme === 'dark');
  document.body.classList.toggle('reduced-motion', Boolean(prefs.reduced_motion));
}

function updateSidebarUserUI() {
  const u = state.user;
  if (!u) return;
  document.getElementById('sidebar-user-name').textContent = u.name;
  document.getElementById('sidebar-user-email').textContent = u.is_guest ? 'Guest Session' : u.email;
  const av = document.getElementById('sidebar-avatar');
  const mobAv = document.getElementById('btn-mobile-account');
  const inner = u.avatar_url
    ? `<img src="${escapeHtml(u.avatar_url)}" alt="${escapeHtml(u.name)}">`
    : escapeHtml((u.name || 'R').trim().charAt(0).toUpperCase());
  av.innerHTML = inner;
  if (mobAv) mobAv.innerHTML = inner;
}

/* ==========================================================================
   CHROME: SIDEBAR, TOPBAR, HEALTH, NOTIFICATIONS, SHORTCUTS
   ========================================================================== */
function initTopChrome() {
  document.getElementById('btn-collapse-sidebar').innerHTML = ICONS.sidebar;
  document.getElementById('bell-icon-host').innerHTML = ICONS.bell;

  const sidebar = document.getElementById('ws-sidebar');
  if (localStorage.getItem('rezoom_sidebar_collapsed') === '1') {
    sidebar.classList.add('collapsed');
  }

  document.getElementById('btn-collapse-sidebar').addEventListener('click', () => {
    sidebar.classList.toggle('collapsed');
    localStorage.setItem('rezoom_sidebar_collapsed', sidebar.classList.contains('collapsed') ? '1' : '0');
  });

  document.getElementById('btn-mobile-sidebar').addEventListener('click', () => {
    sidebar.classList.toggle('mobile-open');
  });

  document.getElementById('btn-signout').addEventListener('click', async () => {
    try {
      await api.logout();
    } catch {
      // ignore
    }
    setAuthToken('');
    state.user = null;
    showAuthGate('signin');
  });

  document.getElementById('btn-mobile-account')?.addEventListener('click', () => navigateTo('settings'));

  const moreBackdrop = document.getElementById('mobile-more-backdrop');
  document.getElementById('btn-close-more')?.addEventListener('click', () => moreBackdrop.classList.add('hidden'));
  moreBackdrop?.addEventListener('click', (e) => {
    if (e.target === moreBackdrop) moreBackdrop.classList.add('hidden');
  });

  // Hide fixed mobile bottom tab bar when virtual keyboard is open on phone inputs
  document.addEventListener('focusin', (e) => {
    if (window.innerWidth <= 820 && ['INPUT', 'TEXTAREA', 'SELECT'].includes(e.target?.tagName)) {
      document.body.classList.add('kb-open');
    }
  });
  document.addEventListener('focusout', () => {
    setTimeout(() => {
      if (!['INPUT', 'TEXTAREA', 'SELECT'].includes(document.activeElement?.tagName)) {
        document.body.classList.remove('kb-open');
      }
    }, 120);
  });

  const bellBtn = document.getElementById('btn-notif-bell');
  const dropdown = document.getElementById('notif-dropdown');
  bellBtn.addEventListener('click', (e) => {
    e.stopPropagation();
    dropdown.classList.toggle('hidden');
  });
  document.addEventListener('click', (e) => {
    if (!dropdown.contains(e.target) && !bellBtn.contains(e.target)) {
      dropdown.classList.add('hidden');
    }
  });

  document.getElementById('btn-mark-all-read').addEventListener('click', async () => {
    await api.markAllNotificationsRead();
    refreshNotifications();
  });

  document.getElementById('health-status-pill').addEventListener('click', () => navigateTo('settings'));

  const searchInp = document.getElementById('global-search-input');
  searchInp.addEventListener('input', (e) => {
    state.resumeSearch = e.target.value;
    if (state.currentView !== 'resumes' && e.target.value.trim()) {
      navigateTo('resumes');
    } else if (state.currentView === 'resumes') {
      renderMyResumesView();
    }
  });

  document.getElementById('btn-shortcuts-help').addEventListener('click', openShortcutsModal);

  document.addEventListener('keydown', (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {
      e.preventDefault();
      searchInp.focus();
    } else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 's' && state.currentView === 'builder') {
      e.preventDefault();
      state.builderCtrl?.persistNow({ snapshotLabel: 'Manual save' });
      showToast('Resume saved.');
    } else if (e.key === '?' && !['INPUT', 'TEXTAREA', 'SELECT'].includes(document.activeElement?.tagName)) {
      openShortcutsModal();
    }
  });
}

function openShortcutsModal() {
  openModal({
    title: 'Keyboard Shortcuts',
    bodyHtml: `
      <div class="flex" style="flex-direction:column;gap:10px;">
        <div class="flex justify-between text-sm"><span>Quick Search Resumes</span><span class="badge">Ctrl + K</span></div>
        <div class="flex justify-between text-sm"><span>Save Resume Checkpoint (Builder)</span><span class="badge">Ctrl + S</span></div>
        <div class="flex justify-between text-sm"><span>Close Active Modal</span><span class="badge">Esc</span></div>
        <div class="flex justify-between text-sm"><span>Open Shortcuts Guide</span><span class="badge">?</span></div>
      </div>
    `,
    confirmLabel: 'Done',
    showCancel: false,
  });
}

function renderSidebarNav() {
  const nav = document.getElementById('ws-nav');
  nav.innerHTML = NAV_ITEMS.map(
    (item) => `
      <button type="button" class="ws-nav-item ${item.id === state.currentView ? 'active' : ''}" data-nav="${item.id}" title="${item.label}">
        ${item.icon}
        <span class="nav-label">${item.label}</span>
      </button>
    `
  ).join('');

  nav.querySelectorAll('[data-nav]').forEach((btn) => {
    btn.addEventListener('click', () => {
      document.getElementById('ws-sidebar').classList.remove('mobile-open');
      navigateTo(btn.dataset.nav);
    });
  });

  // Mobile fixed bottom navigation (Overview, Resumes, Builder, JD Matcher, More)
  const mobNav = document.getElementById('mobile-bottom-nav');
  const moreMenu = document.getElementById('mobile-more-items');
  const moreBackdrop = document.getElementById('mobile-more-backdrop');
  if (mobNav) {
    const primaryMob = [
      { id: 'overview', label: 'Overview', icon: ICONS.overview },
      { id: 'resumes', label: 'Resumes', icon: ICONS.resumes },
      { id: 'builder', label: 'Builder', icon: ICONS.builder },
      { id: 'matcher', label: 'JD Matcher', icon: ICONS.matcher },
    ];
    const moreIds = new Set(['optimizer', 'templates', 'settings']);
    mobNav.innerHTML = `
      ${primaryMob
        .map(
          (m) => `<button type="button" class="mobile-tab-btn ${state.currentView === m.id ? 'active' : ''}" data-mob-nav="${m.id}">${m.icon}<span>${m.label}</span></button>`
        )
        .join('')}
      <button type="button" class="mobile-tab-btn ${moreIds.has(state.currentView) ? 'active' : ''}" id="mob-more-trigger">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="5" cy="12" r="1.5"/><circle cx="12" cy="12" r="1.5"/><circle cx="19" cy="12" r="1.5"/></svg>
        <span>More</span>
      </button>
    `;

    mobNav.querySelectorAll('[data-mob-nav]').forEach((btn) => {
      btn.addEventListener('click', () => navigateTo(btn.dataset.mobNav));
    });

    mobNav.querySelector('#mob-more-trigger')?.addEventListener('click', () => {
      moreBackdrop?.classList.remove('hidden');
    });
  }

  if (moreMenu && moreBackdrop) {
    moreMenu.innerHTML = `
      <button type="button" class="btn btn-outline w-full" style="justify-content:flex-start;" data-more-nav="optimizer">${ICONS.optimizer} <span>AI Optimizer</span></button>
      <button type="button" class="btn btn-outline w-full" style="justify-content:flex-start;" data-more-nav="templates">${ICONS.templates} <span>Resume Templates</span></button>
      <button type="button" class="btn btn-outline w-full" style="justify-content:flex-start;" data-more-nav="settings">${ICONS.settings} <span>Settings &amp; Diagnostics</span></button>
      <button type="button" class="btn btn-danger-outline w-full mt-2" id="mob-more-signout">Sign Out</button>
    `;
    moreMenu.querySelectorAll('[data-more-nav]').forEach((btn) => {
      btn.addEventListener('click', () => {
        moreBackdrop.classList.add('hidden');
        navigateTo(btn.dataset.moreNav);
      });
    });
    moreMenu.querySelector('#mob-more-signout')?.addEventListener('click', async () => {
      moreBackdrop.classList.add('hidden');
      try {
        await api.logout();
      } catch {
        // ignore
      }
      setAuthToken('');
      state.user = null;
      showAuthGate('signin');
    });
  }
}

async function refreshHealthStatus() {
  const label = document.getElementById('health-label');
  const dot = document.getElementById('health-dot');
  try {
    const [h, ai] = await Promise.all([api.health(), api.aiHealth().catch((e) => e.details || { available: false })]);
    if (h.status === 'healthy' && ai.available) {
      label.textContent = `AI Ready · ${h.ai_model}`;
      dot.style.background = '#FF5A1F';
    } else if (h.status === 'healthy') {
      label.textContent = 'Server Ready · AI Check';
      dot.style.background = '#0A0A0A';
    } else {
      label.textContent = 'Degraded';
    }
  } catch {
    label.textContent = 'Backend Offline';
  }
}

async function refreshNotifications() {
  try {
    const res = await api.notifications();
    const badge = document.getElementById('notif-unread-badge');
    const list = document.getElementById('notif-list');
    if (res.unread_count > 0) {
      badge.textContent = String(res.unread_count);
      badge.classList.remove('hidden');
    } else {
      badge.classList.add('hidden');
    }
    const items = res.notifications || [];
    list.innerHTML = items.length
      ? items
          .map(
            (n) => `
          <div class="entry-card" style="opacity:${n.read_at ? '0.68' : '1'};cursor:pointer;" data-notif-id="${n.id}">
            <div class="flex justify-between items-center gap-2">
              <strong class="text-xs">${escapeHtml(n.title)}</strong>
              ${n.read_at ? '' : '<span class="eyebrow-dot"></span>'}
            </div>
            <p class="text-xs text-secondary mt-2">${escapeHtml(n.message)}</p>
            <span class="text-xs text-muted">${new Date(n.created_at).toLocaleString()}</span>
          </div>
        `
          )
          .join('')
      : '<p class="text-xs text-muted" style="padding:12px;">No notifications yet.</p>';

    list.querySelectorAll('[data-notif-id]').forEach((el) => {
      el.addEventListener('click', async () => {
        await api.markNotificationRead(el.dataset.notifId);
        refreshNotifications();
      });
    });
  } catch {
    // non-fatal
  }
}

async function refreshResumes() {
  const res = await api.listResumes({ status: 'all' });
  state.resumes = res.resumes || [];
  if (state.activeResumeId && !state.resumes.some((r) => r.id === state.activeResumeId)) {
    state.activeResumeId = null;
  }
  if (!state.activeResumeId && state.resumes.length) {
    state.activeResumeId = state.resumes[0].id;
  }
}

function getActiveResume() {
  return state.resumes.find((r) => r.id === state.activeResumeId) || state.resumes[0] || null;
}

/* ==========================================================================
   VIEW NAVIGATION
   ========================================================================== */
async function navigateTo(viewId) {
  state.currentView = viewId;
  const navMeta = NAV_ITEMS.find((i) => i.id === viewId);
  document.getElementById('topbar-view-title').textContent = navMeta ? navMeta.label : 'Workspace';

  document.querySelectorAll('[data-nav]').forEach((btn) => {
    btn.classList.toggle('active', btn.dataset.nav === viewId);
  });
  const moreIds = new Set(['optimizer', 'templates', 'settings']);
  document.querySelectorAll('[data-mob-nav]').forEach((btn) => {
    btn.classList.toggle('active', btn.dataset.mobNav === viewId);
  });
  document.getElementById('mob-more-trigger')?.classList.toggle('active', moreIds.has(viewId));
  document.querySelectorAll('.ws-view').forEach((v) => v.classList.remove('active'));
  const targetView = document.getElementById(`view-${viewId}`);
  if (targetView) targetView.classList.add('active');

  switch (viewId) {
    case 'overview':
      await renderOverviewView();
      break;
    case 'resumes':
      renderMyResumesView();
      break;
    case 'builder':
      await renderBuilderView();
      break;
    case 'optimizer':
      renderOptimizerView(targetView, {
        resumes: state.resumes.filter((r) => r.status === 'active'),
        activeResumeId: state.activeResumeId,
        onResumeUpdated: async (rid) => {
          await refreshResumes();
          await refreshNotifications();
          state.activeResumeId = rid;
          navigateTo('builder');
        },
      });
      break;
    case 'matcher': {
      const initAid = state.pendingAnalysisId;
      const initSub = state.pendingMatcherSubTab;
      const initFile = state.pendingMatcherFile;
      state.pendingAnalysisId = null;
      state.pendingMatcherSubTab = 'workspace';
      state.pendingMatcherFile = null;
      renderJDMatcherView(targetView, {
        resumes: state.resumes.filter((r) => r.status === 'active'),
        activeResumeId: state.activeResumeId,
        initialAnalysisId: initAid,
        initialSubTab: initSub,
        pendingParsedFile: initFile,
        onAnalysisComplete: async () => {
          await refreshResumes();
          await refreshNotifications();
        },
        onConsentChanged: (updatedUser) => {
          if (updatedUser) state.user = updatedUser;
        },
      });
      break;
    }
    case 'templates':
      renderTemplatesGalleryView();
      break;
    case 'settings':
      await renderSettingsView();
      break;
  }

  initMagneticButtons(targetView);
  initAmbientLighting(targetView);
}

/* ==========================================================================
   1. SIMPLIFIED OVERVIEW (Clean Product Home Focused on Resume Analysis)
   ========================================================================== */
async function renderOverviewView() {
  const root = document.getElementById('view-overview');
  root.innerHTML = `<div class="panel" style="padding:24px;"><div class="skeleton" style="height:28px;width:45%;"></div><div class="skeleton mt-3" style="height:120px;"></div></div>`;

  let feed;
  try {
    feed = await api.analytics();
  } catch (err) {
    root.innerHTML = `<div class="panel" style="padding:24px;"><p class="text-accent">${escapeHtml(err.message)}</p></div>`;
    return;
  }

  const recentAnalyses = feed.recent_analyses || [];
  const recs = feed.recent_recommendations || [];
  const recentActivity = feed.recent_activity || [];
  const firstName = (state.user?.name || 'there').split(' ')[0];

  root.innerHTML = `
    <div class="panel ambient-zone mb-6" style="padding:28px;">
      <div class="flex items-center justify-between gap-4" style="flex-wrap:wrap;">
        <div>
          <span class="eyebrow"><span class="eyebrow-dot"></span> CAREER STUDIO HOME</span>
          <h2 class="font-display mt-2" style="font-size:2.6rem;">Welcome back, ${escapeHtml(firstName)}</h2>
          <p class="text-sm text-secondary mt-2" style="max-width:620px;">
            Upload a resume → Add a job description → Understand your compatibility → Improve your chances.
          </p>
        </div>
        <div class="flex gap-2" style="flex-wrap:wrap;">
          <button type="button" class="btn btn-primary magnetic" id="ov-open-matcher">Open JD Matcher</button>
          <label class="btn btn-outline" style="cursor:pointer;">
            Upload Resume (PDF)
            <input type="file" id="ov-upload-pdf" accept=".pdf" class="sr-only">
          </label>
        </div>
      </div>
      <div id="ov-stage-host"></div>
    </div>

    ${
      recentAnalyses.length === 0
        ? `
      <div class="panel-subtle" style="padding:44px 28px;text-align:center;">
        <span class="badge badge-accent mb-3">Ready to Begin</span>
        <h3 class="font-display" style="font-size:2rem;">Run Your First Resume Analysis</h3>
        <p class="text-sm text-secondary mt-2" style="max-width:520px;margin:8px auto 20px;">
          You haven't analysed a resume yet. Upload a PDF above or open JD Matcher to evaluate your ATS structure, job description match percentage, and missing skills.
        </p>
        <div class="flex gap-2" style="justify-content:center;flex-wrap:wrap;">
          <button type="button" class="btn btn-primary magnetic" id="ov-empty-start">Start First Analysis</button>
          <button type="button" class="btn btn-outline" id="ov-empty-builder">Draft in Resume Builder</button>
        </div>
      </div>
    `
        : `
      <div class="grid-2 mb-4">
        <div class="panel" style="padding:20px;">
          <div class="flex items-center justify-between mb-3">
            <h3 class="font-display" style="font-size:1.5rem;">Recent ATS &amp; Job Match Scores</h3>
            <button type="button" class="btn btn-ghost btn-sm" id="ov-view-matcher-all">Open JD Matcher</button>
          </div>
          <div class="grid-2 mb-3">
            <div class="panel-subtle" style="padding:14px;">
              <div class="text-xs text-muted">LATEST ATS SCORE</div>
              <div class="font-display tabular" style="font-size:2.2rem;">${recentAnalyses[0].ats_score}%</div>
              <div class="text-xs text-muted">${escapeHtml(recentAnalyses[0].resume_label)}</div>
            </div>
            <div class="panel-subtle" style="padding:14px;">
              <div class="text-xs text-muted">LATEST JD MATCH</div>
              <div class="font-display tabular text-accent" style="font-size:2.2rem;">${recentAnalyses[0].jd_match_score != null ? `${recentAnalyses[0].jd_match_score}%` : '—'}</div>
              <div class="text-xs text-muted">${escapeHtml(recentAnalyses[0].job_title)}</div>
            </div>
          </div>
          ${
            recentAnalyses.length >= 2
              ? renderSparklineSVG(
                  [...recentAnalyses]
                    .reverse()
                    .map((a) => ({ score: a.jd_match_score ?? a.ats_score, label: a.job_title }))
                )
              : '<p class="text-xs text-muted">Run one more analysis to display your score progression line.</p>'
          }
        </div>

        <div class="panel" style="padding:20px;">
          <h3 class="font-display mb-3" style="font-size:1.5rem;">Recent Individual Analyses</h3>
          <div style="display:flex;flex-direction:column;gap:8px;">
            ${recentAnalyses
              .slice(0, 4)
              .map(
                (a) => `
              <div class="entry-card flex justify-between items-center gap-2" style="margin-bottom:0;flex-wrap:wrap;">
                <div style="min-width:0;flex:1 1 180px;">
                  <strong class="text-sm" style="display:block;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${escapeHtml(a.job_title)}</strong>
                  <span class="text-xs text-muted">${escapeHtml(a.resume_label)} · ${new Date(a.created_at).toLocaleDateString()}</span>
                </div>
                <div class="flex items-center gap-2" style="flex-wrap:wrap;">
                  <span class="badge tabular">ATS ${a.ats_score}%</span>
                  ${a.jd_match_score != null ? `<span class="badge badge-accent tabular">${a.jd_match_score}%</span>` : ''}
                  <button type="button" class="btn btn-outline btn-sm" data-open-analysis-id="${a.id}">Inspect</button>
                </div>
              </div>
            `
              )
              .join('')}
          </div>
        </div>
      </div>

      <div class="grid-2">
        <div class="panel" style="padding:20px;">
          <h3 class="font-display mb-3" style="font-size:1.5rem;">Latest Recommendations</h3>
          ${
            recs.length
              ? `<ul style="padding-left:18px;display:flex;flex-direction:column;gap:8px;" class="text-sm text-secondary">${recs
                  .map((r) => `<li>${escapeHtml(r)}</li>`)
                  .join('')}</ul>`
              : '<p class="text-sm text-muted">No recommendations recorded from your latest scan.</p>'
          }
        </div>

        <div class="panel" style="padding:20px;">
          <h3 class="font-display mb-3" style="font-size:1.5rem;">Recent Analysis Activity</h3>
          ${
            recentActivity.length
              ? `<div style="display:flex;flex-direction:column;gap:8px;">${recentActivity
                  .slice(0, 5)
                  .map(
                    (ev) => `
                    <div class="flex justify-between items-center text-xs" style="padding:6px 0;border-bottom:1px solid var(--border);">
                      <span><strong>${escapeHtml(ev.event_type.replace(/_/g, ' '))}</strong>${ev.metadata?.role_focus ? ` · ${escapeHtml(ev.metadata.role_focus)}` : ''}${ev.score != null ? ` (${ev.score}%)` : ''}</span>
                      <span class="text-muted">${new Date(ev.created_at).toLocaleDateString()}</span>
                    </div>
                  `
                  )
                  .join('')}</div>`
              : '<p class="text-sm text-muted">No analysis activity yet.</p>'
          }
        </div>
      </div>
    `
    }
  `;

  root.querySelector('#ov-open-matcher')?.addEventListener('click', () => navigateTo('matcher'));
  root.querySelector('#ov-view-matcher-all')?.addEventListener('click', () => navigateTo('matcher'));
  root.querySelector('#ov-empty-start')?.addEventListener('click', () => navigateTo('matcher'));
  root.querySelector('#ov-empty-builder')?.addEventListener('click', () => navigateTo('builder'));

  root.querySelectorAll('[data-open-analysis-id]').forEach((btn) => {
    btn.addEventListener('click', () => {
      state.pendingAnalysisId = btn.dataset.openAnalysisId;
      navigateTo('matcher');
    });
  });

  root.querySelector('#ov-upload-pdf')?.addEventListener('change', (e) => {
    const file = e.target.files?.[0];
    if (file) {
      importPdfToMatcher(file, root.querySelector('#ov-stage-host')).catch(() => {});
    }
  });
}

async function importPdfToMatcher(file, stageHost) {
  const fd = new FormData();
  fd.append('file', file);
  const res = await runStagedTask(stageHost, {
    title: 'Importing Resume PDF',
    stages: ['Reading your document', 'Extracting experience and education', 'Preparing JD Matcher'],
    taskFn: (signal) => api.parsePDF(fd, signal),
  });
  if (!res?.data) return;
  const created = await api.createResume({
    title: res.data.name ? `${res.data.name} Resume` : file.name.replace(/\.pdf$/i, ''),
    template: state.user?.preferences?.default_template || 'classic',
    data: res.data,
  });
  await refreshResumes();
  await refreshNotifications();
  state.activeResumeId = created.resume.id;
  state.pendingMatcherFile = {
    data: res.data,
    resumeId: created.resume.id,
    filename: created.resume.title,
  };
  showToast('Resume uploaded and saved. Add a job description to analyze compatibility.');
  navigateTo('matcher');
}

async function createBlankAndOpen(templateOverride = null) {
  try {
    const tpl = templateOverride || state.user?.preferences?.default_template || 'classic';
    const res = await api.createResume({
      title: `Resume ${state.resumes.length + 1}`,
      template: tpl,
      data: createEmptyResumeData(),
    });
    await refreshResumes();
    state.activeResumeId = res.resume.id;
    navigateTo('builder');
  } catch (err) {
    showToast(err.message, 'error');
  }
}

async function startResumeWithTemplate(templateId) {
  const active = getActiveResume();
  if (active) {
    await api.updateResume(active.id, { template: templateId });
    await refreshResumes();
    state.activeResumeId = active.id;
    navigateTo('builder');
  } else {
    await createBlankAndOpen(templateId);
  }
}

async function importPdfIntoNewResume(file, stageHost) {
  const fd = new FormData();
  fd.append('file', file);
  const res = await runStagedTask(stageHost, {
    title: 'Importing Resume PDF',
    stages: ['Reading your document', 'Extracting experience and education', 'Organizing resume sections'],
    taskFn: (signal) => api.parsePDF(fd, signal),
  });
  if (!res?.data) return;
  const created = await api.createResume({
    title: res.data.name ? `${res.data.name} Resume` : file.name.replace(/\.pdf$/i, ''),
    template: state.user?.preferences?.default_template || 'classic',
    data: res.data,
  });
  await refreshResumes();
  await refreshNotifications();
  state.activeResumeId = created.resume.id;
  showToast('PDF imported into a new resume.');
  navigateTo('builder');
}

/* ==========================================================================
   2. MY RESUMES VIEW
   ========================================================================== */
function renderMyResumesView() {
  const root = document.getElementById('view-resumes');
  const q = state.resumeSearch.trim().toLowerCase();

  let list = [...state.resumes];
  if (state.resumeFilter !== 'all') {
    list = list.filter((r) => r.status === state.resumeFilter);
  }
  if (q) {
    list = list.filter(
      (r) =>
        r.title.toLowerCase().includes(q) ||
        (r.data?.name || '').toLowerCase().includes(q) ||
        (r.data?.headline || '').toLowerCase().includes(q)
    );
  }
  if (state.resumeSort === 'title') list.sort((a, b) => a.title.localeCompare(b.title));
  else if (state.resumeSort === 'ats') list.sort((a, b) => (b.last_ats_score ?? -1) - (a.last_ats_score ?? -1));

  root.innerHTML = `
    <div class="flex items-center justify-between mb-4" style="flex-wrap:wrap;gap:12px;">
      <div>
        <span class="section-index">DOCUMENT REPOSITORY</span>
        <h2 class="font-display" style="font-size:2.4rem;">My Resumes</h2>
      </div>
      <div class="flex gap-2" style="flex-wrap:wrap;">
        <label class="btn btn-outline btn-sm" style="cursor:pointer;">
          Import PDF
          <input type="file" id="resumes-import-pdf" accept=".pdf" class="sr-only">
        </label>
        <button type="button" class="btn btn-primary btn-sm magnetic" id="resumes-new-btn">+ New Resume</button>
      </div>
    </div>

    <div id="resumes-stage-host"></div>

    <div class="panel mb-4" style="padding:14px 16px;">
      <div class="flex items-center justify-between gap-3" style="flex-wrap:wrap;">
        <div class="flex gap-2">
          <button type="button" class="btn ${state.resumeFilter === 'all' ? 'btn-ink' : 'btn-outline'} btn-sm" data-r-filter="all">All</button>
          <button type="button" class="btn ${state.resumeFilter === 'active' ? 'btn-ink' : 'btn-outline'} btn-sm" data-r-filter="active">Active</button>
          <button type="button" class="btn ${state.resumeFilter === 'archived' ? 'btn-ink' : 'btn-outline'} btn-sm" data-r-filter="archived">Archived</button>
        </div>
        <div class="flex items-center gap-2" style="flex-wrap:wrap;width:100%;">
          <input id="resumes-search-inp" class="input" style="width:200px;padding:7px 10px;" type="search" placeholder="Filter by title or role..." value="${escapeHtml(state.resumeSearch)}">
          <select id="resumes-sort-sel" class="select" style="width:auto;padding:7px 10px;">
            <option value="updated" ${state.resumeSort === 'updated' ? 'selected' : ''}>Last Edited</option>
            <option value="title" ${state.resumeSort === 'title' ? 'selected' : ''}>Title A–Z</option>
            <option value="ats" ${state.resumeSort === 'ats' ? 'selected' : ''}>Highest Match Score</option>
          </select>
        </div>
      </div>
    </div>

    ${
      list.length
        ? `<div class="grid-2">${list
            .map(
              (r) => `
            <article class="panel" style="padding:20px;display:flex;flex-direction:column;justify-content:space-between;gap:14px;">
              <div>
                <div class="flex items-center justify-between gap-2">
                  <strong style="font-size:1.05rem;">${escapeHtml(r.title)}</strong>
                  <div class="flex gap-2">
                    <span class="badge">${escapeHtml(r.template)}</span>
                    ${r.status === 'archived' ? '<span class="badge badge-accent">Archived</span>' : ''}
                  </div>
                </div>
                <p class="text-xs text-muted mt-2">
                  Last edited ${new Date(r.updated_at).toLocaleString()}
                  ${r.last_ats_score != null ? ` · Latest Score ${r.last_ats_score}%` : ''}
                </p>
              </div>
              <div class="flex gap-2 mobile-stack-actions" style="flex-wrap:wrap;">
                <button type="button" class="btn btn-primary btn-sm" data-r-open="${r.id}">Open Builder</button>
                <button type="button" class="btn btn-outline btn-sm" data-r-match="${r.id}">Analyze</button>
                <button type="button" class="btn btn-outline btn-sm" data-r-rename="${r.id}">Rename</button>
                <button type="button" class="btn btn-outline btn-sm" data-r-dup="${r.id}">Duplicate</button>
                <button type="button" class="btn btn-outline btn-sm" data-r-archive="${r.id}:${r.status}">${r.status === 'archived' ? 'Restore' : 'Archive'}</button>
                <button type="button" class="btn btn-danger-outline btn-sm" data-r-del="${r.id}">Delete</button>
              </div>
            </article>
          `
            )
            .join('')}</div>`
        : `<div class="panel-subtle" style="padding:36px;text-align:center;">
             <p class="text-sm text-muted">No matching resumes found.</p>
           </div>`
    }
  `;

  root.querySelector('#resumes-new-btn').addEventListener('click', () => createBlankAndOpen());
  root.querySelector('#resumes-import-pdf').addEventListener('change', (e) => {
    const file = e.target.files?.[0];
    if (file) importPdfIntoNewResume(file, root.querySelector('#resumes-stage-host')).catch(() => {});
  });

  root.querySelectorAll('[data-r-filter]').forEach((btn) => {
    btn.addEventListener('click', () => {
      state.resumeFilter = btn.dataset.rFilter;
      renderMyResumesView();
    });
  });

  root.querySelector('#resumes-search-inp').addEventListener('input', (e) => {
    state.resumeSearch = e.target.value;
    renderMyResumesView();
  });

  root.querySelector('#resumes-sort-sel').addEventListener('change', (e) => {
    state.resumeSort = e.target.value;
    renderMyResumesView();
  });

  root.querySelectorAll('[data-r-open]').forEach((btn) => {
    btn.addEventListener('click', () => {
      state.activeResumeId = btn.dataset.rOpen;
      navigateTo('builder');
    });
  });

  root.querySelectorAll('[data-r-match]').forEach((btn) => {
    btn.addEventListener('click', () => {
      state.activeResumeId = btn.dataset.rMatch;
      navigateTo('matcher');
    });
  });

  root.querySelectorAll('[data-r-rename]').forEach((btn) => {
    btn.addEventListener('click', () => {
      const target = state.resumes.find((r) => r.id === btn.dataset.rRename);
      if (!target) return;
      openModal({
        title: 'Rename Resume',
        bodyHtml: `<div class="field"><label>Resume Title</label><input id="rename-inp" class="input" value="${escapeHtml(target.title)}"></div>`,
        confirmLabel: 'Save Title',
        onConfirm: async (modal) => {
          const val = modal.querySelector('#rename-inp').value.trim();
          if (!val) return false;
          await api.updateResume(target.id, { title: val });
          await refreshResumes();
          renderMyResumesView();
          showToast('Resume renamed.');
          return true;
        },
      });
    });
  });

  root.querySelectorAll('[data-r-dup]').forEach((btn) => {
    btn.addEventListener('click', async () => {
      await api.duplicateResume(btn.dataset.rDup);
      await refreshResumes();
      renderMyResumesView();
      showToast('Resume duplicated.');
    });
  });

  root.querySelectorAll('[data-r-archive]').forEach((btn) => {
    btn.addEventListener('click', async () => {
      const [id, status] = btn.dataset.rArchive.split(':');
      const next = status === 'archived' ? 'active' : 'archived';
      await api.updateResume(id, { status: next });
      await refreshResumes();
      renderMyResumesView();
      showToast(next === 'archived' ? 'Resume archived.' : 'Resume restored.');
    });
  });

  root.querySelectorAll('[data-r-del]').forEach((btn) => {
    btn.addEventListener('click', () => {
      const target = state.resumes.find((r) => r.id === btn.dataset.rDel);
      openModal({
        title: 'Delete Resume Permanently',
        bodyHtml: `<p class="text-sm text-secondary">Are you sure you want to permanently delete <strong>${escapeHtml(target?.title || 'this resume')}</strong> and its version history? This cannot be undone.</p>`,
        confirmLabel: 'Delete Resume',
        danger: true,
        onConfirm: async () => {
          await api.deleteResume(btn.dataset.rDel);
          await refreshResumes();
          renderMyResumesView();
          showToast('Resume deleted.');
          return true;
        },
      });
    });
  });
}

/* ==========================================================================
   3. RESUME BUILDER VIEW
   ========================================================================== */
async function renderBuilderView() {
  const root = document.getElementById('view-builder');
  if (!state.builderCtrl) {
    state.builderCtrl = new ResumeBuilderController(root, {
      onResumesChanged: async () => {
        await refreshResumes();
        await refreshNotifications();
        if (state.builderCtrl?.activeResume) {
          state.activeResumeId = state.builderCtrl.activeResume.id;
        }
      },
      onNavigate: (tab) => navigateTo(tab),
    });
  }

  let active = getActiveResume();
  if (!active) {
    const created = await api.createResume({
      title: 'Primary Resume',
      template: state.user?.preferences?.default_template || 'classic',
      data: createEmptyResumeData(),
    });
    await refreshResumes();
    active = created.resume;
    state.activeResumeId = active.id;
  }

  await state.builderCtrl.loadResume(active);
}

/* ==========================================================================
   4. RESUME TEMPLATES GALLERY
   ========================================================================== */
function renderTemplatesGalleryView() {
  const root = document.getElementById('view-templates');
  const active = getActiveResume();

  root.innerHTML = `
    <div class="mb-4">
      <span class="section-index">TEMPLATE GALLERY</span>
      <h2 class="font-display" style="font-size:2.4rem;">ATS-Conscious Resume Templates</h2>
      <p class="text-secondary text-sm">Switch templates without losing any content. Each template exports cleanly to LaTeX PDF and DOCX.</p>
    </div>

    <div class="template-grid">
      ${RESUME_TEMPLATES.map(
        (tpl) => `
        <article class="template-showcase-card">
          <div class="template-thumb">${renderTemplateThumbnail(tpl.id)}</div>
          <div class="template-card-body" style="flex-direction:column;align-items:stretch;">
            <div class="flex items-center justify-between">
              <strong>${escapeHtml(tpl.name)}</strong>
              <span class="badge ${active?.template === tpl.id ? 'badge-accent' : ''}">${active?.template === tpl.id ? 'Active' : escapeHtml(tpl.tag)}</span>
            </div>
            <p class="text-xs text-muted">${escapeHtml(tpl.description)}</p>
            <div class="flex gap-2 mt-2">
              ${
                active
                  ? `<button type="button" class="btn btn-primary btn-sm w-full" data-tpl-apply="${tpl.id}">Apply to Active</button>`
                  : ''
              }
              <button type="button" class="btn btn-outline btn-sm w-full" data-tpl-new="${tpl.id}">Start New</button>
            </div>
          </div>
        </article>
      `
      ).join('')}
    </div>
  `;

  root.querySelectorAll('[data-tpl-apply]').forEach((btn) => {
    btn.addEventListener('click', async () => {
      await startResumeWithTemplate(btn.dataset.tplApply);
      showToast(`Applied ${btn.dataset.tplApply} template.`);
    });
  });

  root.querySelectorAll('[data-tpl-new]').forEach((btn) => {
    btn.addEventListener('click', () => createBlankAndOpen(btn.dataset.tplNew));
  });
}

/* ==========================================================================
   5. SETTINGS VIEW
   ========================================================================== */
async function renderSettingsView() {
  const root = document.getElementById('view-settings');
  const u = state.user;
  const prefs = u.preferences || {};
  const np = u.notification_preferences || {};

  root.innerHTML = `
    <div class="mb-4">
      <span class="section-index">ACCOUNT &amp; WORKSPACE</span>
      <h2 class="font-display" style="font-size:2.4rem;">Settings</h2>
    </div>

    <div class="grid-2">
      <div class="panel" style="padding:22px;">
        <h3 class="font-display mb-3" style="font-size:1.5rem;">Profile Information</h3>
        <form id="set-profile-form" class="flex" style="flex-direction:column;gap:12px;">
          <div class="flex items-center gap-3">
            <div class="avatar-circle" style="width:52px;height:52px;font-size:1.3rem;" id="set-avatar-preview">
              ${u.avatar_url ? `<img src="${escapeHtml(u.avatar_url)}" alt="Avatar">` : escapeHtml((u.name || 'R').charAt(0).toUpperCase())}
            </div>
            <label class="btn btn-outline btn-sm" style="cursor:pointer;">
              Upload Picture
              <input type="file" id="set-avatar-file" accept="image/png,image/jpeg,image/webp" class="sr-only">
            </label>
          </div>
          <div class="field"><label>Full Name</label><input id="set-name" class="input" value="${escapeHtml(u.name)}" required></div>
          <div class="field"><label>Email</label><input id="set-email" class="input" type="email" value="${escapeHtml(u.email)}" required></div>
          ${
            u.is_guest
              ? `<div class="field"><label>Set Password (Required if upgrading guest email)</label><input id="set-upgrade-pw" class="input" type="password" placeholder="Min 8 characters"></div>`
              : ''
          }
          <button type="submit" class="btn btn-primary btn-sm" style="align-self:flex-start;">Save Profile</button>
        </form>

        <h3 class="font-display mt-6 mb-3" style="font-size:1.5rem;">Password Management</h3>
        <form id="set-pw-form" class="flex" style="flex-direction:column;gap:10px;">
          ${u.is_guest ? '' : '<div class="field"><label>Current Password</label><input id="set-cur-pw" class="input" type="password" required></div>'}
          <div class="field"><label>New Password (8+ characters)</label><input id="set-new-pw" class="input" type="password" required minlength="8"></div>
          <button type="submit" class="btn btn-outline btn-sm" style="align-self:flex-start;">Update Password</button>
        </form>
      </div>

      <div class="panel" style="padding:22px;">
        <h3 class="font-display mb-3" style="font-size:1.5rem;">Workspace, Privacy &amp; Notifications</h3>
        <div class="flex" style="flex-direction:column;gap:12px;">
          <div class="field">
            <label>Default Resume Template</label>
            <select id="pref-tpl" class="select">
              ${RESUME_TEMPLATES.map((t) => `<option value="${t.id}" ${prefs.default_template === t.id ? 'selected' : ''}>${t.name}</option>`).join('')}
            </select>
          </div>
          <div class="field">
            <label>Studio Appearance</label>
            <select id="pref-theme" class="select">
              <option value="light" ${prefs.theme !== 'dark' ? 'selected' : ''}>Light Career Studio (#FFFFFF)</option>
              <option value="dark" ${prefs.theme === 'dark' ? 'selected' : ''}>Dark Precision (#0A0A0A)</option>
            </select>
          </div>
          <label class="flex items-center gap-2 text-sm"><input type="checkbox" id="pref-reduced-motion" ${prefs.reduced_motion ? 'checked' : ''}> Reduce interface motion</label>
          <label class="flex items-center gap-2 text-sm">
            <input type="checkbox" id="pref-share-anon" ${prefs.share_anonymized_analytics ? 'checked' : ''}>
            <span>Share anonymised compatibility metrics for Platform Insights (opt-in, no PII)</span>
          </label>
          <hr style="border:none;border-top:1px solid var(--border);">
          <label class="flex items-center gap-2 text-sm"><input type="checkbox" id="np-gen" ${np.resume_generated !== false ? 'checked' : ''}> Notify when PDF / DOCX export completes</label>
          <label class="flex items-center gap-2 text-sm"><input type="checkbox" id="np-ai" ${np.ai_analysis_complete !== false ? 'checked' : ''}> Notify when AI analysis or optimization finishes</label>
          <label class="flex items-center gap-2 text-sm"><input type="checkbox" id="np-fail" ${np.operation_failures !== false ? 'checked' : ''}> Notify on operation failures</label>
          <button type="button" id="btn-save-prefs" class="btn btn-primary btn-sm" style="align-self:flex-start;">Save Preferences</button>
        </div>

        <h3 class="font-display mt-6 mb-2" style="font-size:1.5rem;">Backend &amp; AI Service Diagnostics</h3>
        <div id="set-diagnostics" class="panel-subtle" style="padding:12px;">Checking live backend and Groq status...</div>

        <h3 class="font-display mt-6 mb-2" style="font-size:1.5rem;">Privacy &amp; Data Control</h3>
        <div class="flex gap-2" style="flex-wrap:wrap;">
          <button type="button" id="btn-export-account" class="btn btn-outline btn-sm">Export All Data (JSON)</button>
          <button type="button" id="btn-delete-account" class="btn btn-danger-outline btn-sm">Delete Account</button>
        </div>
      </div>
    </div>
  `;

  let pendingAvatar = u.avatar_url || '';
  root.querySelector('#set-avatar-file').addEventListener('change', (e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    if (file.size > 450 * 1024) {
      showToast('Profile image must be under 450 KB.', 'error');
      return;
    }
    const reader = new FileReader();
    reader.onload = () => {
      pendingAvatar = String(reader.result || '');
      root.querySelector('#set-avatar-preview').innerHTML = `<img src="${escapeHtml(pendingAvatar)}" alt="Preview">`;
    };
    reader.readAsDataURL(file);
  });

  root.querySelector('#set-profile-form').addEventListener('submit', async (e) => {
    e.preventDefault();
    try {
      const res = await api.updateProfile({
        name: root.querySelector('#set-name').value.trim(),
        email: root.querySelector('#set-email').value.trim(),
        avatar_url: pendingAvatar,
        password: root.querySelector('#set-upgrade-pw')?.value || '',
      });
      state.user = res.user;
      updateSidebarUserUI();
      showToast('Profile updated.');
    } catch (err) {
      showToast(err.message, 'error');
    }
  });

  root.querySelector('#set-pw-form').addEventListener('submit', async (e) => {
    e.preventDefault();
    try {
      await api.changePassword({
        current_password: root.querySelector('#set-cur-pw')?.value || '',
        new_password: root.querySelector('#set-new-pw').value,
      });
      root.querySelector('#set-pw-form').reset();
      showToast('Password updated.');
    } catch (err) {
      showToast(err.message, 'error');
    }
  });

  root.querySelector('#btn-save-prefs').addEventListener('click', async () => {
    try {
      const res = await api.updatePreferences({
        preferences: {
          default_template: root.querySelector('#pref-tpl').value,
          theme: root.querySelector('#pref-theme').value,
          reduced_motion: root.querySelector('#pref-reduced-motion').checked,
          share_anonymized_analytics: root.querySelector('#pref-share-anon').checked,
        },
        notification_preferences: {
          resume_generated: root.querySelector('#np-gen').checked,
          ai_analysis_complete: root.querySelector('#np-ai').checked,
          operation_failures: root.querySelector('#np-fail').checked,
        },
      });
      state.user = res.user;
      applyUserPreferences(res.user);
      showToast('Preferences saved.');
    } catch (err) {
      showToast(err.message, 'error');
    }
  });

  try {
    const [h, ai] = await Promise.all([api.health(), api.aiHealth(true).catch((e) => e.details || { available: false, message: e.message })]);
    root.querySelector('#set-diagnostics').innerHTML = `
      <div class="text-xs flex" style="flex-direction:column;gap:4px;">
        <div><strong>Backend:</strong> ${escapeHtml(h.status)} · Database ${h.checks.database ? 'OK' : 'ERR'} · LaTeX ${h.checks.pdflatex ? 'Available' : 'Fallback Mode'}</div>
        <div><strong>AI Service:</strong> ${escapeHtml(ai.status || 'unknown')} · Model <code>${escapeHtml(ai.model || h.ai_model)}</code>${ai.latency_ms ? ` (${ai.latency_ms}ms)` : ''}</div>
        <div class="text-muted">${escapeHtml(ai.message || '')}</div>
      </div>
    `;
  } catch (err) {
    root.querySelector('#set-diagnostics').innerHTML = `<span class="text-xs text-accent">${escapeHtml(err.message)}</span>`;
  }

  root.querySelector('#btn-export-account').addEventListener('click', async () => {
    const dump = await api.exportAccountData();
    const blob = new Blob([JSON.stringify(dump, null, 2)], { type: 'application/json' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = 'rezoom_account_export.json';
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    URL.revokeObjectURL(url);
  });

  root.querySelector('#btn-delete-account').addEventListener('click', () => {
    openModal({
      title: 'Delete Account Permanently',
      bodyHtml: `
        <p class="text-sm text-secondary mb-3">This permanently deletes your profile, all resumes, version snapshots, analysis runs, and notifications.</p>
        <div class="field"><label>Type <strong>DELETE</strong> to confirm</label><input id="del-confirm-inp" class="input" placeholder="DELETE"></div>
      `,
      confirmLabel: 'Permanently Delete',
      danger: true,
      onConfirm: async (modal) => {
        if (modal.querySelector('#del-confirm-inp').value.trim() !== 'DELETE') {
          showToast('Type DELETE exactly to confirm.', 'error');
          return false;
        }
        await api.deleteAccount();
        setAuthToken('');
        state.user = null;
        showAuthGate('signin');
        showToast('Account deleted.');
        return true;
      },
    });
  });
}
