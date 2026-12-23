/**
 * ReZoom AI — Premium Micro-Interactions, Contextual Loaders, Modals & Toasts
 */

export function prefersReducedMotion() {
  return (
    window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ||
    document.body.classList.contains('reduced-motion')
  );
}

export function initMagneticButtons(root = document) {
  if (prefersReducedMotion()) return;
  if (window.matchMedia?.('(pointer: coarse)').matches) return;

  const elements = root.querySelectorAll('.magnetic');
  elements.forEach((el) => {
    if (el.dataset.magneticBound) return;
    el.dataset.magneticBound = '1';

    el.addEventListener('mousemove', (e) => {
      if (prefersReducedMotion()) return;
      const rect = el.getBoundingClientRect();
      const relX = (e.clientX - rect.left) / rect.width - 0.5;
      const relY = (e.clientY - rect.top) / rect.height - 0.5;
      const tx = Math.max(-5, Math.min(5, relX * 10));
      const ty = Math.max(-4, Math.min(4, relY * 8));
      el.style.transform = `translate3d(${tx.toFixed(1)}px, ${ty.toFixed(1)}px, 0)`;
    });

    el.addEventListener('mouseleave', () => {
      el.style.transform = '';
    });
  });
}

export function initAmbientLighting(root = document) {
  if (prefersReducedMotion()) return;
  const zones = root.querySelectorAll('.ambient-zone');
  zones.forEach((zone) => {
    if (zone.dataset.ambientBound) return;
    zone.dataset.ambientBound = '1';
    let rafId = null;

    zone.addEventListener('mousemove', (e) => {
      if (prefersReducedMotion() || rafId) return;
      const { clientX, clientY } = e;
      rafId = requestAnimationFrame(() => {
        const rect = zone.getBoundingClientRect();
        const x = ((clientX - rect.left) / rect.width) * 100;
        const y = ((clientY - rect.top) / rect.height) * 100;
        zone.style.setProperty('--mx', `${x.toFixed(1)}%`);
        zone.style.setProperty('--my', `${y.toFixed(1)}%`);
        rafId = null;
      });
    });
  });
}

export function showToast(message, type = 'info') {
  let stack = document.getElementById('toast-stack');
  if (!stack) {
    stack = document.createElement('div');
    stack.id = 'toast-stack';
    stack.className = 'toast-stack';
    stack.setAttribute('aria-live', 'polite');
    document.body.appendChild(stack);
  }
  const el = document.createElement('div');
  el.className = 'toast';
  el.innerHTML = `<span>${escapeHtml(message)}</span><button type="button" class="btn btn-ghost btn-sm" style="color:inherit;padding:2px 6px;" aria-label="Dismiss notification">×</button>`;
  el.querySelector('button').addEventListener('click', () => el.remove());
  stack.appendChild(el);
  setTimeout(() => {
    if (el.isConnected) el.remove();
  }, type === 'error' ? 6000 : 4000);
}

export function escapeHtml(str) {
  return String(str ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

export function openModal({ title, bodyHtml, confirmLabel = 'Confirm', cancelLabel = 'Cancel', danger = false, onConfirm = null, showCancel = true }) {
  const existing = document.getElementById('active-modal-backdrop');
  if (existing) existing.remove();

  const backdrop = document.createElement('div');
  backdrop.id = 'active-modal-backdrop';
  backdrop.className = 'modal-backdrop';
  backdrop.setAttribute('role', 'dialog');
  backdrop.setAttribute('aria-modal', 'true');
  backdrop.innerHTML = `
    <div class="modal-box">
      <div class="flex items-center justify-between mb-4" style="padding-bottom:12px;border-bottom:1px solid var(--border);">
        <h3 class="font-display" style="font-size:1.5rem;">${escapeHtml(title)}</h3>
        <button type="button" class="btn btn-ghost btn-sm" data-modal-close aria-label="Close modal">✕</button>
      </div>
      <div class="modal-body">${bodyHtml}</div>
      <div class="flex items-center justify-between gap-2 mt-6" style="justify-content:flex-end;">
        ${showCancel ? `<button type="button" class="btn btn-outline btn-sm" data-modal-close>${escapeHtml(cancelLabel)}</button>` : ''}
        ${confirmLabel ? `<button type="button" class="btn ${danger ? 'btn-danger-outline' : 'btn-primary'} btn-sm" data-modal-confirm>${escapeHtml(confirmLabel)}</button>` : ''}
      </div>
    </div>
  `;

  const close = () => {
    document.removeEventListener('keydown', onEsc);
    backdrop.remove();
  };
  const onEsc = (e) => {
    if (e.key === 'Escape') close();
  };
  document.addEventListener('keydown', onEsc);

  backdrop.addEventListener('click', (e) => {
    if (e.target === backdrop) close();
  });
  backdrop.querySelectorAll('[data-modal-close]').forEach((btn) => btn.addEventListener('click', close));

  const confirmBtn = backdrop.querySelector('[data-modal-confirm]');
  if (confirmBtn) {
    confirmBtn.addEventListener('click', async () => {
      if (!onConfirm) return close();
      confirmBtn.disabled = true;
      try {
        const result = await onConfirm(backdrop, close);
        if (result !== false) close();
      } finally {
        if (confirmBtn.isConnected) confirmBtn.disabled = false;
      }
    });
  }

  document.body.appendChild(backdrop);
  return { backdrop, close };
}

/**
 * Contextual Staged Loader: presents explicit processing stages (no fake % completion),
 * skeleton preview lines, safe cancellation via AbortController, and retry on failure.
 */
export function runStagedTask(container, { title, stages, taskFn, onRetry }) {
  const controller = new AbortController();
  let stageIdx = 0;
  const startedAt = Date.now();

  const renderLoading = () => {
    const elapsed = Math.floor((Date.now() - startedAt) / 1000);
    container.innerHTML = `
      <div class="staged-loader" role="status" aria-live="polite">
        <div class="flex items-center justify-between gap-2">
          <div class="flex items-center gap-2">
            <span class="eyebrow-dot"></span>
            <strong style="font-size:0.92rem;">${escapeHtml(title)}</strong>
          </div>
          <div class="flex items-center gap-2">
            <span class="text-xs text-muted tabular">${elapsed}s</span>
            <button type="button" class="btn btn-outline btn-sm" data-stage-cancel>Cancel</button>
          </div>
        </div>
        <div class="stage-steps">
          ${stages
            .map((label, i) => {
              const cls = i < stageIdx ? 'done' : i === stageIdx ? 'active' : '';
              return `<div class="stage-step ${cls}"><span class="stage-indicator"></span><span>${escapeHtml(label)}</span></div>`;
            })
            .join('')}
        </div>
        <div class="flex gap-2" style="flex-direction:column;">
          <div class="skeleton" style="height:10px;width:82%;"></div>
          <div class="skeleton" style="height:10px;width:64%;"></div>
        </div>
      </div>
    `;
    container.querySelector('[data-stage-cancel]')?.addEventListener('click', () => {
      controller.abort();
      clearInterval(timer);
      container.innerHTML = `
        <div class="staged-loader">
          <div class="flex items-center justify-between gap-2">
            <span class="text-sm">Operation cancelled.</span>
            ${onRetry ? '<button type="button" class="btn btn-outline btn-sm" data-stage-retry>Run Again</button>' : ''}
          </div>
        </div>
      `;
      container.querySelector('[data-stage-retry]')?.addEventListener('click', () => onRetry?.());
    });
  };

  renderLoading();
  const timer = setInterval(() => {
    if (stageIdx < stages.length - 1 && (Date.now() - startedAt) / 1000 > (stageIdx + 1) * 1.4) {
      stageIdx += 1;
    }
    if (!controller.signal.aborted) renderLoading();
  }, 600);

  return taskFn(controller.signal)
    .then((result) => {
      clearInterval(timer);
      if (!controller.signal.aborted) {
        container.innerHTML = '';
      }
      return result;
    })
    .catch((err) => {
      clearInterval(timer);
      if (controller.signal.aborted || err?.name === 'AbortError') {
        return null;
      }
      container.innerHTML = `
        <div class="staged-loader" role="alert">
          <div class="flex items-center justify-between gap-2 mb-2">
            <strong class="text-accent text-sm">${escapeHtml(title)} Failed</strong>
            ${onRetry ? '<button type="button" class="btn btn-primary btn-sm" data-stage-retry>Retry</button>' : ''}
          </div>
          <p class="text-sm text-secondary">${escapeHtml(err?.message || 'An unexpected error occurred.')}</p>
        </div>
      `;
      container.querySelector('[data-stage-retry]')?.addEventListener('click', () => onRetry?.());
      throw err;
    });
}
