/**
 * ReZoom AI — Reusable IntersectionObserver Scroll-Reveal System
 * Failsafe: only activates when JS executes (adds html.has-reveal-js).
 * Respects prefers-reduced-motion and animates each element once.
 */

export function initScrollReveals() {
  const reduced = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;
  const nodes = Array.from(document.querySelectorAll('[data-reveal]'));
  if (!nodes.length) return;

  if (reduced || typeof IntersectionObserver === 'undefined') {
    nodes.forEach((el) => el.classList.add('is-revealed'));
    return;
  }

  document.documentElement.classList.add('has-reveal-js');

  const isMobile = window.innerWidth <= 820;
  const observer = new IntersectionObserver(
    (entries) => {
      entries.forEach((entry) => {
        if (!entry.isIntersecting) return;
        const el = entry.target;
        const delayIdx = Number(el.dataset.revealDelay || 0);
        const stepMs = isMobile ? 45 : 75;
        if (delayIdx > 0) {
          el.style.transitionDelay = `${delayIdx * stepMs}ms`;
        }
        el.classList.add('is-revealed');
        observer.unobserve(el);
      });
    },
    {
      threshold: 0.12,
      rootMargin: '0px 0px -36px 0px',
    }
  );

  nodes.forEach((el) => observer.observe(el));

  // Failsafe: if a fast scroll or browser quirk leaves elements in view unrevealed, sweep on scroll settle
  let safetyTimer;
  window.addEventListener(
    'scroll',
    () => {
      clearTimeout(safetyTimer);
      safetyTimer = setTimeout(() => {
        const vh = window.innerHeight || 800;
        nodes.forEach((el) => {
          if (el.classList.contains('is-revealed')) return;
          const rect = el.getBoundingClientRect();
          if (rect.top < vh * 0.96) {
            el.classList.add('is-revealed');
            observer.unobserve(el);
          }
        });
      }, 180);
    },
    { passive: true }
  );
}
