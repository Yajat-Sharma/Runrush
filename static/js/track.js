/* The duel track, the week bars and the run thumbnails.
   Read-only: everything here comes from APIs the app already had. */
(function () {
  'use strict';

  const reduceMotion = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;

  function esc(v) {
    return String(v == null ? '' : v).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
  }

  function num(v) {
    const n = Number(v) || 0;
    return String(Math.round(n * 10) / 10);
  }

  // Two lanes of a running track. you/rival are laps completed, 0-100.
  function trackSvg(you, rival, label) {
    const W = 314, H = 212, SW = 18, GAP = 24;
    const lane = function (i, cls, pct) {
      if (pct !== undefined && pct <= 0) return '';
      const o = SW / 2 + 2 + i * GAP, w = W - 2 * o, h = H - 2 * o;
      const dash = pct === undefined ? '' : ` pathLength="100" stroke-dasharray="${Math.min(99.9, pct).toFixed(1)} 100" stroke-linecap="round"`;
      return `<rect class="${cls}" x="${o}" y="${o}" width="${w}" height="${h}" rx="${h / 2}" fill="none" stroke-width="${SW}"${dash}/>`;
    };
    return `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(label)}">` +
      lane(0, 'tk-lane') + lane(1, 'tk-lane') + lane(0, 'tk-you', you) + lane(1, 'tk-rival', rival) + '</svg>';
  }

  function parseDay(iso) {
    const p = String(iso || '').slice(0, 10).split('-').map(Number);
    return p[0] ? new Date(p[0], p[1] - 1, p[2]) : null;
  }

  function dayName(iso) {
    const d = parseDay(iso);
    if (!d) return '';
    const days = Math.round((d - new Date(new Date().setHours(0, 0, 0, 0))) / 864e5);
    if (days === 0) return 'Today';
    if (days === 1) return 'Tomorrow';
    if (days > 1 && days < 7) return d.toLocaleDateString('en-GB', { weekday: 'long' });
    return d.toLocaleDateString('en-GB', { day: 'numeric', month: 'short' });
  }

  // The leader has run as much of the lap as the duel has run of its time,
  // and the gap behind is to scale. The lap closes when the duel ends.
  function laps(c) {
    const my = Number(c.my_score) || 0, opp = Number(c.opponent_score) || 0, top = Math.max(my, opp);
    if (!top) return [0, 0];
    const start = parseDay(c.start_date), end = parseDay(c.end_date);
    let lead = 70;
    if (start && end) {
      const total = end.getTime() + 864e5 - start.getTime();
      lead = Math.max(24, Math.min(96, ((Date.now() - start.getTime()) / total) * 100));
    }
    return [my / top * lead, opp / top * lead];
  }

  function ordinal(n) {
    const s = ['th', 'st', 'nd', 'rd'], v = n % 100;
    return n + (s[(v - 20) % 10] || s[v] || s[0]);
  }

  function duelView(c) {
    const group = c.challenge_mode === 'GROUP';
    const opp = (c.opponent && (c.opponent.display_name || c.opponent.username)) || 'Your friend';
    const unit = c.score_unit || 'km';
    const unitFor = n => (unit === 'days' && Number(n) === 1 ? 'day' : unit);
    const scheduled = c.display_status === 'SCHEDULED';
    const lap = scheduled ? [0, 0] : laps(c);
    let big, small;
    if (scheduled) { big = dayName(c.start_date); small = 'you start'; }
    else if (group) { big = c.my_rank ? ordinal(c.my_rank) : '-'; small = `of ${c.total_participants || ''} runners`; }
    else if (c.is_tied || c.leader === 'tied') { big = 'Level'; small = `with ${opp}`; }
    else {
      big = `${num(c.score_diff)} ${unitFor(c.score_diff)}`;
      small = c.leader === 'you' ? `ahead of ${opp}` : `behind ${opp}`;
    }
    return { opp, unit, unitFor, lap, big, small, scheduled,
      label: `You ${num(c.my_score)} ${unit}, ${opp} ${num(c.opponent_score)} ${unit}` };
  }

  function trackHtml(view) {
    const long = view.big.length > 8 ? ' is-long' : '';
    return `<div class="tk-track">${trackSvg(view.lap[0], view.lap[1], view.label)}
      <div class="tk-track-mid"><strong class="tk-track-big${long}">${esc(view.big)}</strong><span>${esc(view.small)}</span></div></div>`;
  }

  function keyHtml(c, view) {
    return `<div class="tk-key">
      <div><span class="tk-dot you"></span>You<b>${num(c.my_score)} ${esc(view.unitFor(c.my_score))}</b></div>
      <div><span class="tk-dot rival"></span><span class="tk-key-name">${esc(view.opp)}</span><b>${num(c.opponent_score)} ${esc(view.unitFor(c.opponent_score))}</b></div>
      <div class="end">Ends<b>${esc(dayName(c.end_date))}</b></div>
    </div>`;
  }

  async function loadDuel() {
    const body = document.getElementById('duelCardBody');
    if (!body) return;
    try {
      const res = await fetch('/api/challenges/ongoing');
      if (!res.ok) throw new Error('HTTP ' + res.status);
      const list = (await res.json()).challenges || [];
      const live = list.filter(c => c.display_status !== 'SCHEDULED');
      const c = (live.length ? live : list).slice().sort((a, b) =>
        (a.challenge_mode === 'GROUP') - (b.challenge_mode === 'GROUP') || String(a.end_date).localeCompare(String(b.end_date)))[0];
      if (!c) {
        body.innerHTML = `<div class="tk-track is-empty">${trackSvg(0, 0, 'An empty running track')}
          <div class="tk-track-mid"><strong class="tk-track-big is-long">Race a friend</strong><span>Who runs further this week?</span></div></div>
          <button type="button" class="tk-btn tk-btn-quiet tk-wide" id="duelStartBtn">Start a duel</button>`;
        document.getElementById('duelStartBtn').addEventListener('click', () => openDuels('discover'));
        return;
      }
      const view = duelView(c);
      const more = list.length > 1 ? `<span class="tk-more">${list.length - 1} more</span>` : '';
      body.innerHTML = `<button type="button" class="tk-duel-open" aria-label="Open your duel with ${esc(view.opp)}">${trackHtml(view)}</button>${keyHtml(c, view)}` +
        (more ? `<button type="button" class="tk-btn tk-btn-quiet tk-wide" id="duelAllBtn">See all ${list.length} duels</button>` : '');
      body.querySelector('.tk-duel-open').addEventListener('click', () => {
        if (typeof window.openChallengeProgress === 'function') window.openChallengeProgress(c.id);
      });
      const all = document.getElementById('duelAllBtn');
      if (all) all.addEventListener('click', () => openDuels('ongoing'));
      run(body);
    } catch (e) {
      console.error('Duel card failed', e);
      body.innerHTML = '<p class="tk-note">Your duel couldn\'t load. Check your connection and open Today again.</p>';
    }
  }

  function openDuels(pane) {
    const nav = document.querySelector('.tab-nav-item[data-tab="challenges"]');
    if (typeof window.switchTab === 'function') window.switchTab('challenges', nav);
    else if (typeof switchTab === 'function') switchTab('challenges', nav);
    if (typeof window.switchChallengeTab === 'function') window.switchChallengeTab(pane);
  }

  // The runners set off once, when the card appears
  function run(root) {
    if (reduceMotion) return;
    root.querySelectorAll('.tk-you, .tk-rival').forEach(el => {
      const to = el.getAttribute('stroke-dasharray');
      el.animate([{ strokeDasharray: '0.1 100' }, { strokeDasharray: to }], { duration: 900, easing: 'cubic-bezier(.2,.7,.2,1)' });
    });
  }

  async function loadWeek() {
    const el = document.getElementById('weekBars');
    if (!el) return;
    try {
      const res = await fetch('/api/progress-data?range=week');
      if (!res.ok) throw new Error('HTTP ' + res.status);
      const d = await res.json();
      const top = Math.max.apply(null, d.data.concat([0.1]));
      const today = (new Date().getDay() + 6) % 7;
      el.innerHTML = d.labels.map((name, i) => {
        const km = Number(d.data[i]) || 0;
        return `<div class="tk-bar${km ? ' on' : ''}${i === today ? ' today' : ''}" title="${esc(name)}: ${num(km)} km">
          <i style="height:${km ? Math.max(10, Math.round(km / top * 46)) : 6}px"></i><span>${esc(name)}</span></div>`;
      }).join('');
      el.setAttribute('aria-label', 'Kilometres this week: ' + d.labels.map((n, i) => `${n} ${num(d.data[i])}`).join(', '));
    } catch (e) {
      console.error('Week bars failed', e);
    }
  }

  // ── Run thumbnails: the real shape of the route, drawn when the box scrolls into view
  function routePath(points) {
    const step = Math.max(1, Math.floor(points.length / 60));
    const pts = points.filter((_, i) => i % step === 0 || i === points.length - 1);
    const lats = pts.map(p => p.lat), lngs = pts.map(p => p.lng);
    const minLat = Math.min.apply(null, lats), maxLat = Math.max.apply(null, lats);
    const minLng = Math.min.apply(null, lngs), maxLng = Math.max.apply(null, lngs);
    const squash = Math.cos((minLat + maxLat) / 2 * Math.PI / 180) || 1;
    const w = (maxLng - minLng) * squash, h = maxLat - minLat;
    const k = 36 / Math.max(w, h, 1e-6);
    return 'M' + pts.map(p => `${(22 + ((p.lng - minLng) * squash - w / 2) * k).toFixed(1)} ${(22 - (p.lat - minLat - h / 2) * k).toFixed(1)}`).join('L');
  }

  async function drawThumb(el) {
    try {
      const res = await fetch(`/api/run/${encodeURIComponent(el.dataset.routeRun)}/route`);
      if (!res.ok) return;
      const points = (await res.json()).route || [];
      if (points.length < 2) return;
      el.innerHTML = `<svg viewBox="0 0 44 44" fill="none" stroke="currentColor" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"><path d="${routePath(points)}"/></svg>`;
      el.classList.add('has-route');
    } catch (e) { /* the plain icon stays */ }
  }

  let watcher = null;
  function watchThumbs(root) {
    const els = (root || document).querySelectorAll('[data-route-run]');
    if (!('IntersectionObserver' in window)) { els.forEach(drawThumb); return; }
    watcher = watcher || new IntersectionObserver(entries => {
      entries.forEach(e => {
        if (!e.isIntersecting) return;
        watcher.unobserve(e.target);
        drawThumb(e.target);
      });
    }, { rootMargin: '200px' });
    els.forEach(el => watcher.observe(el));
  }

  function loadHome() { loadDuel(); loadWeek(); }

  // Short confirmation at the top of the screen, same look as the server's flash messages
  function showToast(message, kind) {
    let stack = document.getElementById('tkToasts');
    if (!stack) {
      stack = document.createElement('div');
      stack.id = 'tkToasts';
      stack.className = 'rr-toast-stack tk-toasts';
      stack.setAttribute('role', 'status');
      stack.setAttribute('aria-live', 'polite');
      document.body.appendChild(stack);
    }
    const el = document.createElement('div');
    el.className = 'rr-flash ' + (kind || 'success');
    const text = document.createElement('span');
    text.className = 'rr-flash-msg';
    // Older callers start messages with an emoji; the new look has none
    text.textContent = String(message).replace(/^[^\p{L}\p{N}]+/u, '');
    el.appendChild(text);
    stack.appendChild(el);
    setTimeout(() => { el.classList.add('leaving'); setTimeout(() => el.remove(), 250); }, kind === 'danger' ? 6000 : 3000);
  }
  window.showToast = showToast;
  window.showSuccessToast = showToast;

  window.RR_TRACK = { trackSvg, duelView, trackHtml, keyHtml, loadHome, watchThumbs, run };

  document.addEventListener('DOMContentLoaded', () => { loadHome(); watchThumbs(); });
})();
