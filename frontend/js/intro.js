/**
 * ReZoom AI — 3-Stage Intro Animation & White-Screen Bridge
 * Stage 1: Existing 5-scene resume transformation (~4.9s)
 * Stage 2: Smooth dark -> pure #FFFFFF transition (~600ms) + white bridge (~200ms)
 * Stage 3: Landing page reveals beneath the white bridge as the overlay dissolves
 */

import { brandSymbolSVG } from './logo.js';

const SESSION_KEY = 'rezoom_intro_seen';

function showLandingImmediately() {
  document.body.classList.remove('intro-pending');
  document.body.classList.add('intro-revealed');
}

export function initOpeningIntro() {
  if (sessionStorage.getItem(SESSION_KEY) === '1') {
    showLandingImmediately();
    return;
  }
  if (window.matchMedia?.('(prefers-reduced-motion: reduce)').matches) {
    sessionStorage.setItem(SESSION_KEY, '1');
    showLandingImmediately();
    return;
  }

  const overlay = document.createElement('div');
  overlay.className = 'rz-intro-overlay';
  overlay.setAttribute('role', 'dialog');
  overlay.setAttribute('aria-label', 'ReZoom AI introduction animation');
  overlay.dataset.scene = '1';

  overlay.innerHTML = `
    <button type="button" class="rz-intro-skip" id="rz-intro-skip-btn">Skip Intro</button>

    <div class="rz-intro-stage">
      <div class="rz-intro-trail" aria-hidden="true"></div>

      <div class="rz-paper-actor">
        <div class="rz-paper-card">
          <svg class="rz-crease-layer" viewBox="0 0 250 332" fill="none" preserveAspectRatio="none">
            <path d="M0 78 L96 112 L250 64" stroke="#0A0A0A" stroke-opacity="0.12" stroke-width="1"/>
            <path d="M35 0 L122 148 L195 332" stroke="#0A0A0A" stroke-opacity="0.10" stroke-width="1"/>
            <path d="M0 220 L145 190 L250 245" stroke="#0A0A0A" stroke-opacity="0.12" stroke-width="1"/>
          </svg>

          <!-- Scene 1: Disorganized imperfect resume -->
          <div class="rz-messy-content">
            <div class="rz-warn-mark" aria-hidden="true">✕</div>
            <div class="rz-messy-bar" style="width:58%;transform:rotate(-2deg);"></div>
            <div class="rz-messy-bar" style="width:82%;transform:rotate(1.5deg);margin-bottom:24px;"></div>
            <div class="rz-messy-bar" style="width:40%;background:rgba(10,10,10,0.4);"></div>
            <div class="rz-messy-bar" style="width:92%;transform:rotate(-1deg);"></div>
            <div class="rz-messy-bar" style="width:74%;transform:rotate(1.2deg);margin-bottom:24px;"></div>
            <div class="rz-messy-bar" style="width:45%;background:rgba(10,10,10,0.35);"></div>
            <div class="rz-messy-bar" style="width:88%;transform:rotate(-1.5deg);"></div>
            <div class="rz-messy-bar" style="width:63%;transform:rotate(0.8deg);"></div>
          </div>

          <!-- Scene 3: Clean structured resume -->
          <div class="rz-clean-content">
            <div class="rz-clean-el" style="border-bottom:2px solid #0A0A0A;padding-bottom:8px;">
              <div style="height:12px;width:62%;background:#0A0A0A;"></div>
              <div style="height:6px;width:44%;background:#FF5A1F;margin-top:5px;"></div>
            </div>
            <div class="rz-clean-el">
              <div style="height:5px;width:30%;background:#0A0A0A;margin-bottom:5px;"></div>
              <div style="height:4px;width:96%;background:rgba(10,10,10,0.22);margin-bottom:4px;"></div>
              <div style="height:4px;width:82%;background:rgba(10,10,10,0.22);"></div>
            </div>
            <div class="rz-clean-el">
              <div style="height:5px;width:36%;background:#0A0A0A;margin-bottom:5px;"></div>
              <div style="height:4px;width:92%;background:rgba(10,10,10,0.22);margin-bottom:4px;"></div>
              <div style="height:4px;width:88%;background:rgba(10,10,10,0.22);margin-bottom:4px;"></div>
              <div style="height:4px;width:70%;background:rgba(10,10,10,0.22);"></div>
            </div>
            <div class="rz-clean-el">
              <div style="height:5px;width:32%;background:#0A0A0A;margin-bottom:5px;"></div>
              <div style="height:4px;width:78%;background:rgba(10,10,10,0.22);"></div>
            </div>
            <div class="rz-clean-el" style="display:flex;gap:5px;flex-wrap:wrap;margin-top:2px;">
              <span style="height:10px;width:42px;background:#0A0A0A;"></span>
              <span style="height:10px;width:54px;background:rgba(10,10,10,0.16);"></span>
              <span style="height:10px;width:38px;background:rgba(10,10,10,0.16);"></span>
              <span style="height:10px;width:48px;background:#FF5A1F;"></span>
            </div>
          </div>
        </div>

        <div class="rz-success-tick" aria-hidden="true">
          <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.8">
            <polyline points="20 6 9 17 4 12"/>
          </svg>
        </div>
      </div>

      <!-- Scene 5: Brand Reveal -->
      <div class="rz-brand-reveal">
        ${brandSymbolSVG({ variant: 'brand-darkbg', size: 54 })}
        <div class="rz-brand-word">REZOOM AI</div>
        <div class="rz-brand-sub">RESUME. ANALYSE. OPTIMISE.</div>
      </div>
    </div>

    <div class="rz-intro-caption" id="rz-intro-caption">UNSTRUCTURED DRAFT</div>
  `;

  document.body.appendChild(overlay);

  const caption = overlay.querySelector('#rz-intro-caption');
  const timers = [];
  let transitioning = false;

  const schedule = (ms, fn) => {
    const id = setTimeout(fn, ms);
    timers.push(id);
    return id;
  };

  const runWhiteBridgeAndReveal = (fastSkip = false) => {
    if (transitioning) return;
    transitioning = true;
    timers.forEach((t) => clearTimeout(t));
    sessionStorage.setItem(SESSION_KEY, '1');
    document.removeEventListener('keydown', onEsc);

    // Stage 2: Smooth dark-to-white transition. The final intro wordmark
    // travels into the matching hero title so the brand reveal becomes one
    // continuous element instead of fading out and appearing again.
    const toWhiteMs = fastSkip ? 220 : 620;
    const bridgeHoldMs = fastSkip ? 80 : 190;
    const introWord = overlay.querySelector('.rz-brand-word');
    const landingWord = document.querySelector('.hero-headline-main');
    let morphClone = null;
    const morphDuration = fastSkip ? 0 : 1350;

    if (introWord && landingWord && !fastSkip) {
      const from = introWord.getBoundingClientRect();
      const to = landingWord.getBoundingClientRect();
      const fromStyle = getComputedStyle(introWord);
      const toStyle = getComputedStyle(landingWord);
      morphClone = introWord.cloneNode(true);
      morphClone.setAttribute('aria-hidden', 'true');
      Object.assign(morphClone.style, {
        position: 'fixed',
        left: `${from.left}px`,
        top: `${from.top}px`,
        width: `${from.width}px`,
        height: `${from.height}px`,
        margin: '0',
        zIndex: '10002',
        pointerEvents: 'none',
        whiteSpace: 'nowrap',
        fontFamily: toStyle.fontFamily,
        fontSize: fromStyle.fontSize,
        fontWeight: toStyle.fontWeight,
        letterSpacing: toStyle.letterSpacing,
        lineHeight: toStyle.lineHeight,
        color: toStyle.color,
        textAlign: 'left',
        transformOrigin: 'top left',
      });
      overlay.appendChild(morphClone);
      landingWord.style.visibility = 'hidden';
      introWord.style.visibility = 'hidden';

      const scaleX = to.width / Math.max(from.width, 1);
      const scaleY = to.height / Math.max(from.height, 1);
      const dx = to.left - from.left;
      const dy = to.top - from.top;
      morphClone.animate([
        { transform: 'translate(0, 0) scale(1)', filter: 'blur(0px)', opacity: 1 },
        { transform: `translate(${dx}px, ${dy}px) scale(${scaleX}, ${scaleY})`, filter: 'blur(0px)', opacity: 1 },
      ], {
        duration: morphDuration,
        easing: 'cubic-bezier(0.22, 1, 0.36, 1)',
        fill: 'forwards',
      });
    }

    overlay.classList.add('rz-intro-white');

    setTimeout(() => {
      // Reveal the actual hero wordmark precisely as the travelling wordmark
      // arrives, then dissolve the remaining intro overlay.
      if (landingWord) {
        landingWord.style.visibility = '';
        if (morphClone) {
          // The wordmark has already arrived: reveal it in place without replaying
          // the hero's usual blur, fade, or upward entrance animation.
          landingWord.style.opacity = '1';
          landingWord.style.transform = 'none';
          landingWord.style.filter = 'none';
          landingWord.style.transition = 'none';
        }
      }
      morphClone?.remove();
      showLandingImmediately();
      requestAnimationFrame(() => {
        overlay.classList.add('rz-intro-reveal');
        setTimeout(() => overlay.remove(), 840);
      });
    }, Math.max(toWhiteMs + bridgeHoldMs, morphDuration + 100));
  };

  const onEsc = (e) => {
    if (e.key === 'Escape') runWhiteBridgeAndReveal(true);
  };
  document.addEventListener('keydown', onEsc);
  overlay.querySelector('#rz-intro-skip-btn').addEventListener('click', () => runWhiteBridgeAndReveal(true));

  // Stage 1: Existing 5-scene timeline preserved
  schedule(950, () => {
    overlay.dataset.scene = '2';
    caption.textContent = 'RESTRUCTURING HIERARCHY';
  });
  schedule(2150, () => {
    overlay.dataset.scene = '3';
    caption.textContent = 'PRECISION FORMATTING APPLIED';
  });
  schedule(3400, () => {
    overlay.dataset.scene = '4';
    caption.textContent = 'ATS-READY PRESENTATION';
  });
  schedule(4050, () => {
    overlay.dataset.scene = '5';
    caption.textContent = '';
  });
  schedule(4950, () => runWhiteBridgeAndReveal(false));

  // Hard safety unlock
  schedule(7600, () => {
    if (!transitioning) runWhiteBridgeAndReveal(true);
  });
}
