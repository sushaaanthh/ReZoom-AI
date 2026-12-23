/**
 * ReZoom AI — Geometric Folded-Paper Brand Identity
 * Variations: horizontal primary, compact symbol, monochrome dark/light, orange-black-white
 */

export function brandSymbolSVG({ variant = 'brand', size = 26 } = {}) {
  const palettes = {
    brand: { sheet: '#FF5A1F', fold: '#0A0A0A', lines: '#FFFFFF' },
    'brand-darkbg': { sheet: '#FF5A1F', fold: '#FFFFFF', lines: '#0A0A0A' },
    'mono-dark': { sheet: '#0A0A0A', fold: 'rgba(10,10,10,0.35)', lines: '#FFFFFF' },
    'mono-light': { sheet: '#FFFFFF', fold: 'rgba(255,255,255,0.45)', lines: '#0A0A0A' },
  };
  const p = palettes[variant] || palettes.brand;
  return `
    <svg width="${size}" height="${size}" viewBox="0 0 32 32" fill="none" aria-hidden="true" style="display:block;flex-shrink:0;">
      <path d="M5 3H20L27 10V29H5V3Z" fill="${p.sheet}"/>
      <path d="M20 3V10H27L20 3Z" fill="${p.fold}"/>
      <rect x="9" y="14" width="11" height="2.2" fill="${p.lines}"/>
      <rect x="9" y="18.6" width="14" height="2.2" fill="${p.lines}"/>
      <rect x="9" y="23.2" width="8.5" height="2.2" fill="${p.lines}"/>
    </svg>
  `.trim();
}

export function brandWordmarkHTML({ variant = 'brand', size = 26, compact = false } = {}) {
  return `
    ${brandSymbolSVG({ variant, size })}
    ${compact ? '' : '<span class="brand-text">REZOOM AI</span>'}
  `.trim();
}
