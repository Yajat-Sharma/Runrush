/* RunRush first-run tour: highlights the real controls one at a time.
 * Started from the last "How RunRush Works" slide (data-action="startTour").
 * Each stop lists candidate targets for the phone and laptop layouts; the first
 * visible one is used, and a stop with none visible is skipped.
 * No inline styles in markup: positions are set through element.style (CSSOM). */
(function () {
  'use strict';

  var STOPS = [
    { targets: [{ sel: '.tk-start' }],
      title: 'Start a run', text: 'Record a run live with GPS. RunRush tracks your distance, pace and route as you go.' },
    { targets: [{ sel: '#quickActionsTrigger' }],
      title: 'Quick add', text: 'Type in a run, import one from Strava or a screenshot, or ask Rumi, your running coach.' },
    { targets: [{ sel: '.bottom-tab-nav [data-tab="runs"]' }, { sel: '.sidebar-menu [data-tab="runs"]' }],
      title: 'Your runs', text: 'Every run you log lives here. Tap one to see its details, splits and route.' },
    { targets: [{ sel: '.bottom-tab-nav [data-tab="challenges"]' }, { sel: '.sidebar-menu [data-tab="challenges"]' }],
      title: 'Duels', text: 'Challenge a friend and see who runs further this week.' },
    { targets: [{ sel: '.bottom-tab-nav [data-tab="analytics"]' }, { sel: '.sidebar-menu [data-tab="analytics"]' }],
      title: 'Progress', text: 'Your weekly distance, pace trends and personal bests, in charts.' },
    { targets: [
        { sel: '.sidebar-menu [data-tab="leaderboard"]', title: 'Leaderboard', text: 'See where you rank against other runners this week.' },
        { sel: '[data-bs-target="#appMenu"]', title: 'Menu', text: 'The leaderboard, settings and help all live in here.' }
      ] },
    { targets: [{ sel: '#notificationDropdown' }],
      title: 'Notifications', text: 'Cheers, new followers and duel invites show up here.' },
    { targets: [{ sel: '.nav-profile-btn' }],
      title: 'Your profile', text: 'Your stats and badges. In Settings you can make your profile private.' }
  ];

  var DONE_KEY = 'rr_tour_done';
  var reduceMotion = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  var state = null;

  function visible(el) {
    if (!el) return false;
    var r = el.getBoundingClientRect();
    if (r.width < 2 || r.height < 2) return false;
    var cs = getComputedStyle(el);
    return cs.visibility !== 'hidden' && cs.display !== 'none' && el.offsetParent !== null;
  }

  // The stops that exist on this layout, each resolved to one element and its words
  function resolveStops() {
    var out = [];
    STOPS.forEach(function (stop) {
      for (var i = 0; i < stop.targets.length; i++) {
        var t = stop.targets[i];
        var el = document.querySelector(t.sel);
        if (visible(el)) {
          out.push({ el: el, title: t.title || stop.title, text: t.text || stop.text });
          return;
        }
      }
    });
    return out;
  }

  function make(tag, cls, text) {
    var el = document.createElement(tag);
    if (cls) el.className = cls;
    if (text) el.textContent = text;
    return el;
  }

  function build() {
    var root = make('div', 'rr-tour');
    var ring = make('div', 'rr-tour-ring');
    var card = make('div', 'rr-tour-card');
    card.setAttribute('role', 'dialog');
    card.setAttribute('aria-modal', 'true');
    card.setAttribute('aria-labelledby', 'rrTourTitle');
    card.setAttribute('aria-describedby', 'rrTourText');
    var count = make('div', 'rr-tour-count');
    var title = make('h2', 'rr-tour-title'); title.id = 'rrTourTitle';
    var text = make('p', 'rr-tour-text'); text.id = 'rrTourText';
    var row = make('div', 'rr-tour-actions');
    var skip = make('button', 'rr-tour-skip', 'Skip tour'); skip.type = 'button';
    var back = make('button', 'rr-tour-back', 'Back'); back.type = 'button';
    var next = make('button', 'rr-tour-next', 'Next'); next.type = 'button';
    row.appendChild(skip); row.appendChild(back); row.appendChild(next);
    card.appendChild(count); card.appendChild(title); card.appendChild(text); card.appendChild(row);
    root.appendChild(ring); root.appendChild(card);
    document.body.appendChild(root);

    skip.addEventListener('click', finish);
    back.addEventListener('click', function () { go(state.index - 1); });
    next.addEventListener('click', function () { go(state.index + 1); });
    // Taps outside the card do nothing: the page underneath stays as it is
    root.addEventListener('click', function (e) { if (e.target === root) e.preventDefault(); });

    return { root: root, ring: ring, card: card, count: count, title: title, text: text, skip: skip, back: back, next: next };
  }

  function place() {
    if (!state) return;
    var ui = state.ui;
    var stop = state.stops[state.index];
    var vw = window.innerWidth, vh = window.innerHeight;
    var cardW = Math.min(320, vw - 24);
    ui.card.style.width = cardW + 'px';

    if (!stop) { // the closing card sits in the middle, no ring
      ui.ring.hidden = true;
      ui.card.style.left = Math.round((vw - cardW) / 2) + 'px';
      ui.card.style.top = Math.max(12, Math.round((vh - ui.card.offsetHeight) / 2)) + 'px';
      return;
    }
    var r = stop.el.getBoundingClientRect();
    var pad = 6;
    ui.ring.hidden = false;
    ui.ring.style.left = (r.left - pad) + 'px';
    ui.ring.style.top = (r.top - pad) + 'px';
    ui.ring.style.width = (r.width + pad * 2) + 'px';
    ui.ring.style.height = (r.height + pad * 2) + 'px';

    var cardH = ui.card.offsetHeight;
    var gap = 14;
    var below = r.bottom + pad + gap;
    var top = (below + cardH <= vh - 12) ? below : Math.max(12, r.top - pad - gap - cardH);
    var left = Math.min(Math.max(12, r.left + r.width / 2 - cardW / 2), vw - cardW - 12);
    ui.card.style.left = Math.round(left) + 'px';
    ui.card.style.top = Math.round(top) + 'px';
  }

  function go(index) {
    if (!state) return;
    var total = state.stops.length;
    if (index < 0) index = 0;
    if (index > total) return finish();
    state.index = index;
    var ui = state.ui;
    var stop = state.stops[index];

    if (stop) {
      ui.count.textContent = (index + 1) + ' of ' + total;
      ui.count.hidden = false;
      ui.title.textContent = stop.title;
      ui.text.textContent = stop.text;
      ui.back.hidden = index === 0;
      ui.skip.hidden = false;
      ui.next.textContent = index === total - 1 ? 'Finish' : 'Next';
      stop.el.scrollIntoView({ block: 'center', inline: 'nearest', behavior: reduceMotion ? 'auto' : 'smooth' });
    } else {
      ui.count.hidden = true;
      ui.title.textContent = "You're all set";
      ui.text.textContent = 'That is everything. You can take this tour again any time from Help in the menu.';
      ui.back.hidden = true;
      ui.skip.hidden = true;
      ui.next.textContent = 'Start exploring';
    }
    place();
    // Scrolling is smooth: place again once it settles
    clearTimeout(state.settle);
    state.settle = setTimeout(place, reduceMotion ? 0 : 380);
    ui.next.focus({ preventScroll: true });
  }

  function onKey(e) {
    if (!state) return;
    if (e.key === 'Escape') { e.preventDefault(); finish(); }
    else if (e.key === 'ArrowRight') { e.preventDefault(); go(state.index + 1); }
    else if (e.key === 'ArrowLeft') { e.preventDefault(); go(state.index - 1); }
    else if (e.key === 'Tab') { // keep focus inside the card
      var f = [].slice.call(state.ui.card.querySelectorAll('button')).filter(function (b) { return !b.hidden; });
      if (!f.length) return;
      var i = f.indexOf(document.activeElement);
      if (e.shiftKey && i <= 0) { e.preventDefault(); f[f.length - 1].focus(); }
      else if (!e.shiftKey && i === f.length - 1) { e.preventDefault(); f[0].focus(); }
    }
  }

  function finish() {
    if (!state) return;
    clearTimeout(state.settle);
    window.removeEventListener('resize', place);
    window.removeEventListener('scroll', place, true);
    document.removeEventListener('keydown', onKey, true);
    state.ui.root.remove();
    document.documentElement.classList.remove('rr-tour-open');
    var back = state.returnFocus;
    state = null;
    try { localStorage.setItem(DONE_KEY, '1'); } catch (e) { /* private mode */ }
    if (back && back.focus) back.focus({ preventScroll: true });
  }

  function start() {
    if (state) return;
    // The tour walks Today, so open it first
    var home = document.querySelector('.tab-nav-item[data-tab="home"]');
    if (typeof window.switchTab === 'function') window.switchTab('home', home);
    var stops = resolveStops();
    state = { stops: stops, index: 0, ui: build(), returnFocus: document.activeElement, settle: null };
    document.documentElement.classList.add('rr-tour-open');
    window.addEventListener('resize', place);
    window.addEventListener('scroll', place, true);
    document.addEventListener('keydown', onKey, true);
    go(stops.length ? 0 : stops.length);
  }

  window.RR_TOUR = { start: start, stops: STOPS, finish: finish };
  window.RR_ACTIONS = window.RR_ACTIONS || {};
  // From the last intro slide: close the slides first, then start
  window.RR_ACTIONS.startTour = function () {
    var modalEl = document.getElementById('helpModal');
    var modal = modalEl && window.bootstrap ? bootstrap.Modal.getInstance(modalEl) : null;
    if (modal && modalEl.classList.contains('show')) {
      modalEl.addEventListener('hidden.bs.modal', function () { start(); }, { once: true });
      modal.hide();
    } else {
      start();
    }
  };
})();
