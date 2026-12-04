// Tonight's board: one strip per game, both teams' fatigue, injuries and minutes this week.
{
  const { colour, esc, json, tip, etStamp, day, n, signed, freshness, rampLegend } = P100;
  const board = document.getElementById('board');
  rampLegend(document.getElementById('legend'));
  freshness(document.getElementById('fresh'));

  const tzText = h => h ? `${Math.abs(h)} zone${Math.abs(h) === 1 ? '' : 's'} ${h > 0 ? 'east' : 'west'}` : null;

  function chips(t) {
    const c = [];
    if (t.b2b) c.push(['Back-to-back', true]);
    else if (t.days_rest != null) c.push([`${t.days_rest} day${t.days_rest === 1 ? '' : 's'} rest`, false]);
    if (t.three_in_four) c.push(['3rd in 4 nights', true]);
    if (t.travel_miles > 0) c.push([`${n(t.travel_miles)} mi`, false]);
    if (tzText(t.tz_change_h)) c.push([tzText(t.tz_change_h), Math.abs(t.tz_change_h) >= 2]);
    if (t.altitude_change_ft >= 1000) c.push([`+${n(t.altitude_change_ft)} ft`, t.altitude_change_ft >= 3000]);
    if (t.road_streak >= 3) c.push([`road game ${t.road_streak}`, false]);
    return c.map(([label, hot]) => `<span class="chip${hot ? ' hot' : ''}">${esc(label)}</span>`).join('');
  }

  function side(t) {
    const pts = t.fatigue_points ? `${signed(t.fatigue_points, 1)} pts` : 'rested';
    return `<div class="side">
      <div class="tri"><a href="team.html#${esc(t.team)}">${esc(t.team)}</a><small>${esc(t.name ?? '')}</small></div>
      <div class="meter" role="img" aria-label="Fatigue index ${n(t.fatigue_index)} of 100"><i style="width:${Math.max(t.fatigue_index, 1.5)}%;background:${colour(t.fatigue_index)}"></i></div>
      <div class="score">${n(t.fatigue_index)}<small>${esc(pts)}</small></div>
      <div class="chips">${chips(t)}</div>
    </div>`;
  }

  function list(items, row) {
    return items.length ? `<ul>${items.map(row).join('')}</ul>` : '<p style="margin:0;font-size:14px">None listed</p>';
  }

  function details(g) {
    const inj = t => list(t.injuries, i => `<li><span>${esc(i.player)}</span><span>${esc(i.status)}</span></li>`);
    const wl = t => list(t.workload, w => `<li><span>${esc(w.player)}</span><span>${n(w.min_last_7d)} min <small>(usual ${n(w.usual_week_min)})</small></span></li>`);
    const injCount = g.away.injuries.length + g.home.injuries.length;
    return `<details class="more"><summary>Injury report (${injCount}) and minutes this week</summary><div class="cols">
      <div><h4>${esc(g.away.team)} injuries</h4>${inj(g.away)}</div>
      <div><h4>${esc(g.home.team)} injuries</h4>${inj(g.home)}</div>
      <div><h4>${esc(g.away.team)} minutes, last 7 days</h4>${wl(g.away)}</div>
      <div><h4>${esc(g.home.team)} minutes, last 7 days</h4>${wl(g.home)}</div>
    </div></details>`;
  }

  function edge(g) {
    const e = g.rest_edge_points;
    if (Math.abs(e) < 0.25) return 'Even on rest.';
    const team = e > 0 ? g.home.team : g.away.team;
    return `<strong>${esc(team)}</strong> has the rest edge: about <strong>${n(Math.abs(e), 1)} points</strong> of expected margin.`;
  }

  function game(g) {
    const where = g.neutral_site ? `${esc(g.arena)}, ${esc(g.city)} (neutral site)` : `${esc(g.arena)}, ${esc(g.city)}`;
    return `<article class="game">
      <header><strong>${esc(g.away.team)} at ${esc(g.home.team)} · ${esc(tip(g.tipoff_utc))}</strong><span>${where}</span></header>
      ${side(g.away)}${side(g.home)}
      <div class="edge">${edge(g)}</div>
      ${details(g)}
    </article>`;
  }

  json('tonight.json').then(b => {
    document.getElementById('title').textContent = `Fatigue board · ${day(b.date)}`;
    const rep = etStamp(b.injury_report_et);
    if (rep) document.getElementById('lede').textContent =
      `How much each team's schedule is expected to cost it tonight, in points of final margin. Injury report as of ${rep}.`;
    // most lopsided games first: that is where fatigue matters
    const games = [...b.games].sort((x, y) => Math.abs(y.rest_edge_points) - Math.abs(x.rest_edge_points) || x.tipoff_utc.localeCompare(y.tipoff_utc));
    board.innerHTML = games.length ? games.map(game).join('')
      : `<div class="empty">No NBA games on ${esc(day(b.date))}. Team pages show every team's season and upcoming schedule.</div>`;
  }).catch(e => { board.innerHTML = `<div class="empty">Could not load tonight's games (${esc(e.message)}).</div>`; });
}
