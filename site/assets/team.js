// Team page: season tiles, a game-by-game fatigue strip, a travel map and a games table.
{
  const { colour, esc, json, day, n, signed } = P100;
  const sel = document.getElementById('team');
  const strip = document.getElementById('strip');
  let data = null, map = null, layer = null;

  const dark = () => document.documentElement.dataset.theme === 'dark' ||
    (!document.documentElement.dataset.theme && matchMedia('(prefers-color-scheme: dark)').matches);

  function tiles(d) {
    const s = d.summary, finals = d.games.filter(g => g.status === 'final');
    const w = finals.filter(g => g.result === 'W').length;
    const items = [
      [`${w}-${finals.length - w}`, 'record'],
      [`${s.b2b_played} / ${s.b2b_left}`, 'back-to-backs played / left'],
      [d.record_on_b2b, 'record on back-to-backs'],
      [n(s.miles_so_far), 'miles travelled'],
      [n(s.miles_left), 'miles still to travel'],
      [`${n(s.avg_fatigue_index_so_far)} → ${n(s.avg_fatigue_index_left)}`, 'avg index so far → rest of season'],
    ];
    document.getElementById('tiles').innerHTML = items.map(([v, l]) => `<div class="tile"><b>${esc(v)}</b><span>${esc(l)}</span></div>`).join('');
  }

  function drawStrip() {
    if (!data) return;
    const g = data.games, W = strip.clientWidth, H = strip.clientHeight;
    const m = { l: 34, r: 8, t: 14, b: 26 }, iw = W - m.l - m.r, ih = H - m.t - m.b;
    const bw = iw / g.length, gap = bw > 6 ? 1.5 : 0.5;
    const y = v => m.t + ih - (v / 100) * ih;
    const firstUp = g.findIndex(x => x.status === 'upcoming');
    let s = '';
    for (const v of [0, 50, 100]) s += `<line x1="${m.l}" x2="${W - m.r}" y1="${y(v)}" y2="${y(v)}" stroke="var(--rule)"/><text x="${m.l - 6}" y="${y(v) + 4}" text-anchor="end">${v}</text>`;
    s += `<line x1="${m.l}" x2="${W - m.r}" y1="${y(68)}" y2="${y(68)}" stroke="var(--ink2)" stroke-dasharray="3 3" opacity=".5"/>`;
    s += `<text x="${W - m.r}" y="${y(68) - 5}" text-anchor="end">68 = back-to-back</text>`;
    g.forEach((x, i) => {
      const h = Math.max(ih * x.fatigue_index / 100, 1.5), up = x.status === 'upcoming';
      s += `<rect x="${m.l + i * bw + gap / 2}" y="${m.t + ih - h}" width="${Math.max(bw - gap, 1)}" height="${h}" rx="${bw > 6 ? 2 : 0}"
        fill="${colour(x.fatigue_index)}" opacity="${up ? 0.4 : 1}"/>`;
    });
    // month labels at each month's first game
    let last = '';
    const minGap = W < 520 ? 70 : 40; let lastX = -99;
    g.forEach((x, i) => {
      const mo = day(x.date, { month: 'short' });
      const px = m.l + i * bw;
      if (mo !== last && px - lastX >= minGap) { s += `<text x="${px}" y="${H - 6}">${mo}</text>`; lastX = px; }
      last = mo;
    });
    if (firstUp > 0) {
      const px = m.l + firstUp * bw;
      s += `<line x1="${px}" x2="${px}" y1="${m.t - 4}" y2="${m.t + ih}" stroke="var(--ink)" stroke-width="1.5"/>`;
      s += `<text x="${px + 4}" y="${m.t + 6}">today</text>`;
    }
    strip.innerHTML = `<svg role="img" aria-label="Fatigue index for each of ${g.length} games">${s}</svg><div class="tip" hidden></div>`;
    const tipEl = strip.querySelector('.tip');
    const svg = strip.querySelector('svg');
    const show = ev => {
      const r = svg.getBoundingClientRect(), px = (ev.touches ? ev.touches[0].clientX : ev.clientX) - r.left;
      const i = Math.floor((px - m.l) / bw);
      if (i < 0 || i >= g.length) { tipEl.hidden = true; return; }
      const x = g[i];
      const res = x.status === 'final' ? `${x.result} ${x.pts}-${x.opp_pts}` : 'upcoming';
      const why = [x.b2b && 'back-to-back', x.three_in_four && '3rd in 4 nights',
        x.tz_change_h && `${Math.abs(x.tz_change_h)} time zone${Math.abs(x.tz_change_h) === 1 ? '' : 's'}`,
        x.altitude_change_ft >= 1000 && `+${n(x.altitude_change_ft)} ft`].filter(Boolean).join(', ') || 'rested';
      tipEl.innerHTML = `<b>${esc(day(x.date, { month: 'short', day: 'numeric' }))} ${x.home ? 'vs' : '@'} ${esc(x.opp)}</b> · ${esc(res)}<br>
        Index ${n(x.fatigue_index)} (${signed(x.fatigue_points, 1)} pts)<br>${esc(why)}${x.travel_miles ? ` · ${n(x.travel_miles)} mi` : ''}`;
      tipEl.hidden = false;
      const left = Math.min(Math.max(px - 120, 0), W - 240);
      tipEl.style.left = `${left}px`; tipEl.style.top = `${Math.max(y(x.fatigue_index) - 86, 0)}px`;
    };
    svg.addEventListener('pointermove', show);
    svg.addEventListener('pointerdown', show);
    svg.addEventListener('pointerleave', () => { tipEl.hidden = true; });
  }

  function drawMap() {
    if (!window.L) { document.getElementById('map').textContent = 'Map library unavailable.'; return; }
    if (!map) {
      map = L.map('map', { scrollWheelZoom: false, attributionControl: true });
      L.tileLayer(`https://{s}.basemaps.cartocdn.com/${dark() ? 'dark_all' : 'light_all'}/{z}/{x}/{y}{r}.png`, {
        maxZoom: 8, subdomains: 'abcd',
        attribution: '© <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> © <a href="https://carto.com/attributions">CARTO</a>',
      }).addTo(map);
    }
    if (layer) layer.remove();
    layer = L.layerGroup().addTo(map);
    const g = data.games.filter(x => x.lat != null);
    const pts = x => [x.lat, x.lon];
    const done = g.filter(x => x.status === 'final'), next = g.filter(x => x.status === 'upcoming');
    const accent = getComputedStyle(document.documentElement).getPropertyValue('--accent').trim() || '#ce796b';
    if (done.length) L.polyline(done.map(pts), { color: accent, weight: 2.5, opacity: 0.9 }).addTo(layer);
    if (next.length) L.polyline([done.at(-1), ...next].filter(Boolean).map(pts), { color: '#8a807b', weight: 1.5, dashArray: '4 6', opacity: 0.8 }).addTo(layer);
    const seen = new Map();
    for (const x of g) {
      const k = `${x.lat},${x.lon}`;
      if (!seen.has(k)) seen.set(k, { x, games: [] });
      seen.get(k).games.push(x);
    }
    for (const { x, games } of seen.values()) {
      const home = games.some(v => v.at_home);
      L.circleMarker(pts(x), { radius: home ? 7 : 4.5, color: '#fff', weight: 1.5, fillColor: home ? '#9c4a3e' : accent, fillOpacity: 1 })
        .bindTooltip(`${esc(x.city ?? '')}: ${games.length} game${games.length === 1 ? '' : 's'}`).addTo(layer);
    }
    map.fitBounds(L.latLngBounds(g.map(pts)).pad(0.12));
  }

  function table() {
    const g = data.games, firstUp = g.findIndex(x => x.status === 'upcoming');
    const cut = firstUp < 0 ? g.length : firstUp;
    const rows = [...g.slice(Math.max(cut - 5, 0), cut), ...g.slice(cut, cut + 7)];
    document.getElementById('games').innerHTML = `<thead><tr><th>Date</th><th>Opp</th><th>Result</th><th class="n">Rest</th><th class="n">Miles</th><th class="n">Index</th></tr></thead><tbody>${
      rows.map(x => `<tr${x.status === 'upcoming' ? ' style="color:var(--ink2)"' : ''}>
        <td>${esc(day(x.date, { month: 'short', day: 'numeric' }))}</td>
        <td>${x.home ? 'vs' : '@'} ${esc(x.opp)}</td>
        <td>${x.status === 'final' ? `${esc(x.result)} ${x.pts}-${x.opp_pts}` : 'upcoming'}</td>
        <td class="n">${x.b2b ? 'b2b' : x.days_rest ?? '–'}</td>
        <td class="n">${n(x.travel_miles)}</td>
        <td class="n"><span class="swatch" style="background:${colour(x.fatigue_index)}"></span>${n(x.fatigue_index)}</td></tr>`).join('')}</tbody>`;
  }

  async function load(code) {
    try {
      data = await json(`teams/${code}.json`);
    } catch (e) {
      document.getElementById('title').textContent = 'Team data unavailable';
      return;
    }
    const s = data.summary;
    document.title = `${data.name} Fatigue · Per100`;
    document.getElementById('title').textContent = `${data.name}: ${s.b2b_played} back-to-back${s.b2b_played === 1 ? '' : 's'} played, ${s.b2b_left} to come`;
    document.getElementById('lede').textContent =
      `${data.season} season. ${n(s.miles_so_far)} miles so far and ${n(s.miles_left)} to go. Record on back-to-backs: ${data.record_on_b2b}.`;
    tiles(data); drawStrip(); drawMap(); table();
  }

  json('teams.json').then(idx => {
    sel.innerHTML = idx.teams.map(t => `<option value="${esc(t.team)}">${esc(t.name)}</option>`).join('');
    const pick = () => {
      const code = (location.hash.slice(1) || 'ATL').toUpperCase();
      sel.value = idx.teams.some(t => t.team === code) ? code : idx.teams[0].team;
      load(sel.value);
    };
    sel.addEventListener('change', () => { location.hash = sel.value; });
    addEventListener('hashchange', pick);
    pick();
  });
  const ro = new ResizeObserver(() => drawStrip());
  ro.observe(strip);
}
