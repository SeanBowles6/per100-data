// Shared helpers for every page: data loading, formatting, the fatigue colour ramp.
window.P100 = (() => {
  const ET = 'America/New_York';
  // Per100 palette as a sequential ramp: 0 (rested) -> 100 (b2b + 3-in-4 + 3 time zones).
  const RAMP = [[0, '#f4e6dc'], [25, '#ecc8af'], [50, '#e7ad99'], [75, '#ce796b'], [100, '#9c4a3e']];

  function hex(h) { return [1, 3, 5].map(i => parseInt(h.slice(i, i + 2), 16)); }
  function colour(index) {
    const v = Math.max(0, Math.min(100, index ?? 0));
    for (let i = 1; i < RAMP.length; i++) {
      const [x1, c1] = RAMP[i];
      if (v <= x1) {
        const [x0, c0] = RAMP[i - 1], t = (v - x0) / (x1 - x0), a = hex(c0), b = hex(c1);
        return `rgb(${a.map((u, k) => Math.round(u + (b[k] - u) * t)).join(',')})`;
      }
    }
    return RAMP[RAMP.length - 1][1];
  }

  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

  async function json(name) {
    const r = await fetch(`data/${name}`, { cache: 'no-cache' });
    if (!r.ok) throw new Error(`${name}: HTTP ${r.status}`);
    return r.json();
  }

  const tip = iso => new Date(iso).toLocaleTimeString('en-US', { timeZone: ET, hour: 'numeric', minute: '2-digit' }) + ' ET';
  const etStamp = naive => {  // '2026-12-04T15:30:00' (already Eastern, no zone)
    if (!naive) return null;
    const [d, t] = naive.split('T'); const [h, m] = t.split(':').map(Number);
    const ampm = h >= 12 ? 'p.m.' : 'a.m.', h12 = ((h + 11) % 12) + 1;
    return `${h12}:${String(m).padStart(2, '0')} ${ampm} ET`;
  };
  const day = (iso, opts = { weekday: 'long', month: 'long', day: 'numeric' }) =>
    new Date(iso + 'T12:00:00Z').toLocaleDateString('en-US', { ...opts, timeZone: 'UTC' });
  const ago = iso => {
    const mins = Math.round((Date.now() - new Date(iso)) / 60000);
    if (mins < 60) return `${mins} min ago`;
    const h = Math.round(mins / 60); return h < 48 ? `${h} h ago` : `${Math.round(h / 24)} days ago`;
  };
  const n = (v, d = 0) => v == null ? '–' : Number(v).toLocaleString('en-US', { maximumFractionDigits: d, minimumFractionDigits: d });
  const signed = (v, d = 1) => v == null ? '–' : (v > 0 ? '+' : v < 0 ? '−' : '') + n(Math.abs(v), d);

  async function freshness(el) {
    try {
      const m = await json('meta.json');
      el.innerHTML = `Updated <strong>${esc(ago(m.generated_at_utc))}</strong> · games through ${esc(day(m.games_through, { month: 'short', day: 'numeric' }))}`;
      el.title = `Generated ${m.generated_at_utc} (${m.run} run)`;
      return m;
    } catch (e) { el.textContent = 'Data unavailable'; return null; }
  }

  function rampLegend(el) {
    el.innerHTML = `<div class="ramp">${Array.from({ length: 20 }, (_, i) => `<i style="background:${colour(i * 100 / 19)}"></i>`).join('')}</div>
      <div class="ramp-l"><span style="left:0">0 rested</span><span style="left:68%">68 back-to-back</span><span>100</span></div>`;
  }

  return { colour, esc, json, tip, etStamp, day, ago, n, signed, freshness, rampLegend };
})();
