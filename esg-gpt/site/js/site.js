{
// World Bank series behind the page's charts, as fetched on 2026-12-09.
const YEARS_10_22 = [2010,2011,2012,2013,2014,2015,2016,2017,2018,2019,2020,2021,2022];
const GHG_PRT = [6.58,6.42,6.3,6.18,6.19,6.65,6.56,7.07,6.7,6.28,5.7,5.5,5.49];
const GHG_ESP = [7.92,7.89,7.78,7.17,7.16,7.41,7.24,7.52,7.32,6.88,5.99,6.38,6.42];
const YEARS_00_21 = Array.from({length:22}, (_, i) => 2000 + i);
const RENEW_PRT = [20.1,20.8,18.3,22.1,19.9,18.1,22.3,23.1,23.2,24.9,27.8,27.2,25.5,30.2,30.5,27.2,29,24.4,27.5,28.2,31.3,32.3];

const css = v => getComputedStyle(document.documentElement).getPropertyValue(v).trim();

function line(xs, ys, W, H, m, lo, hi) {
  const x = i => m.l + (W - m.l - m.r) * i / (xs.length - 1);
  const y = v => m.t + (H - m.t - m.b) * (1 - (v - lo) / (hi - lo));
  return { x, y, d: ys.map((v, i) => (i ? 'L' : 'M') + x(i).toFixed(1) + ' ' + y(v).toFixed(1)).join('') };
}

const charts = {
  // Card thumbnails: one series, no axes, the last value labelled.
  lookup(svg, W, H) {
    const m = {l: 16, r: 64, t: 22, b: 22};
    const p = line(YEARS_10_22, GHG_PRT, W, H, m, 4.5, 7.5);
    const n = GHG_PRT.length - 1;
    svg.innerHTML =
      `<path d="${p.d}" fill="none" stroke="${css('--e')}" stroke-width="3"/>` +
      `<circle cx="${p.x(n)}" cy="${p.y(GHG_PRT[n])}" r="5" fill="${css('--e')}"/>` +
      `<text x="${p.x(n) + 10}" y="${p.y(GHG_PRT[n]) + 5}" font-size="14" fill="${css('--ink')}">5.49 t</text>` +
      `<text x="16" y="${H - 6}" font-size="12" fill="${css('--muted')}">Portugal, t CO₂e per person, 2010–2022</text>`;
  },
  compare(svg, W, H) {
    const m = {l: 16, r: 64, t: 22, b: 22};
    const a = line(YEARS_10_22, GHG_ESP, W, H, m, 4.5, 8.5);
    const b = line(YEARS_10_22, GHG_PRT, W, H, m, 4.5, 8.5);
    const n = GHG_PRT.length - 1;
    svg.innerHTML =
      `<path d="${a.d}" fill="none" stroke="${css('--muted')}" stroke-width="2"/>` +
      `<path d="${b.d}" fill="none" stroke="${css('--blue')}" stroke-width="3"/>` +
      `<text x="${a.x(n) + 8}" y="${a.y(GHG_ESP[n]) + 4}" font-size="13" fill="${css('--muted')}">Spain</text>` +
      `<text x="${b.x(n) + 8}" y="${b.y(GHG_PRT[n]) + 4}" font-size="13" fill="${css('--blue')}">Portugal</text>` +
      `<text x="16" y="${H - 6}" font-size="12" fill="${css('--muted')}">t CO₂e per person, 2010–2022</text>`;
  },
  // The snapshot chart: axis, gridlines, the two values the answer cites.
  snapshot(svg, W, H) {
    const m = {l: 44, r: 20, t: 24, b: 34};
    const lo = 15, hi = 35;
    const p = line(YEARS_00_21, RENEW_PRT, W, H, m, lo, hi);
    const ticks = [15, 20, 25, 30, 35];
    const step = W < 520 ? 10 : 5;
    let g = ticks.map(t => `<line x1="${m.l}" x2="${W - m.r}" y1="${p.y(t)}" y2="${p.y(t)}" stroke="${css('--line')}" stroke-width="1"/>` +
      `<text x="${m.l - 8}" y="${p.y(t) + 4}" text-anchor="end">${t}%</text>`).join('');
    g += YEARS_00_21.filter(yr => yr % step === 0).map(yr =>
      `<text x="${p.x(yr - 2000)}" y="${H - 10}" text-anchor="middle">${yr}</text>`).join('');
    const last = RENEW_PRT.length - 1;
    const area = p.d + `L${p.x(last)} ${p.y(lo)}L${p.x(0)} ${p.y(lo)}Z`;
    svg.innerHTML = g +
      `<path d="${area}" fill="${css('--e')}" opacity=".12"/>` +
      `<path d="${p.d}" fill="none" stroke="${css('--e')}" stroke-width="3"/>` +
      `<circle cx="${p.x(0)}" cy="${p.y(20.1)}" r="5" fill="${css('--e')}"/>` +
      `<circle cx="${p.x(last)}" cy="${p.y(32.3)}" r="5" fill="${css('--e')}"/>` +
      `<text x="${p.x(0) + 4}" y="${p.y(20.1) + 34}" fill="${css('--ink')}">20.1% in 2000</text>` +
      `<text x="${p.x(last) - 8}" y="${p.y(32.3) - 12}" text-anchor="end" fill="${css('--ink')}">32.3% in 2021</text>`;
  },
};

document.querySelectorAll('svg[data-chart]').forEach(svg => {
  const draw = () => {
    const box = svg.getBoundingClientRect();
    if (box.width && box.height) charts[svg.dataset.chart](svg, box.width, box.height);
  };
  const ro = new ResizeObserver(draw);
  ro.observe(svg);
});

// Every "Ask" control opens the Ártemis widget, with its question when it has one.
// The widget listens for this event; until it has loaded, go to the access strip.
document.addEventListener('click', e => {
  const el = e.target.closest('[data-ask]');
  if (!el) return;
  e.preventDefault();
  const question = el.dataset.ask || '';
  if (window.Artemis) window.Artemis.open(question);
  else document.getElementById('access')?.scrollIntoView();
});
}
