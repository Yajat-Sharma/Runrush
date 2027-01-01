// Log a run: saving, the step-by-step form and @mentions

async function handleRunSubmit(event) {
  const dateInput = document.getElementById('dateInput');
  const distanceInput = document.getElementById('distanceInput');
  const minutesInput = document.getElementById('minutes');
  const formError = document.getElementById('formError');

  // Get values
  const date = dateInput?.value || new Date().toISOString().split('T')[0];
  const distance = parseFloat(distanceInput?.value);
  const time = parseFloat(minutesInput?.value);
  const notes = '';

  // Client-side validation (same as before)
  const today = new Date();
  today.setHours(0, 0, 0, 0);

  if (dateInput && dateInput.value) {
    const selectedDate = new Date(dateInput.value + 'T00:00:00');
    if (selectedDate > today) {
      event.preventDefault();
      formError.textContent = 'You cannot log runs for future dates.';
      formError.style.display = 'block';
      return false;
    }
  }

  if (isNaN(distance) || distance <= 0) {
    event.preventDefault();
    formError.textContent = 'Distance must be greater than 0 km.';
    formError.style.display = 'block';
    return false;
  }

  if (isNaN(time) || time <= 0) {
    event.preventDefault();
    formError.textContent = 'Duration must be greater than 0 minutes.';
    formError.style.display = 'block';
    return false;
  }

  const pace = time / distance;
  if (pace > 30 || pace < 2) {
    event.preventDefault();
    formError.textContent = 'Pace seems unrealistic. Please check your distance and time.';
    formError.style.display = 'block';
    return false;
  }

  // Check if offline
  if (!navigator.onLine) {
    event.preventDefault();

    try {
      // Save to IndexedDB
      const offlineRun = await saveOfflineRun({
        date: date,
        distance: distance,
        time: time,
        notes: notes
      });

      // Show success message
      formError.className = 'text-success mt-2';
      formError.textContent = 'Run saved offline. Will sync when online.';
      formError.style.display = 'block';

      // Update UI
      await updateOfflineRunsUI();

      // Close modal after 2 seconds
      setTimeout(() => {
        const modal = bootstrap.Modal.getInstance(document.getElementById('addRunModal'));
        if (modal) modal.hide();

        // Reset form
        document.getElementById('addRunForm').reset();
        formError.style.display = 'none';
        formError.className = 'text-danger mt-2';
      }, 2000);

    } catch (error) {
      console.error('Error saving offline run:', error);
      formError.textContent = 'Failed to save offline run: ' + error.message;
      formError.style.display = 'block';
    }

    return false;
  }

  // Online - allow normal form submission
  formError.style.display = 'none';
  return true;
}

(function () {
  const wiz = document.getElementById('runWizard');
  const form = document.getElementById('addRunForm');
  const modalEl = document.getElementById('addRunModal');
  if (!wiz || !form || !modalEl) return;

  const $ = (id) => document.getElementById(id);
  const slides = Array.from(wiz.querySelectorAll('.rr-slide'));
  const dots = Array.from(wiz.querySelectorAll('.rr-wiz-dot'));
  const dateEl = $('dateInput'), distEl = $('distanceInput'), minEl = $('minutes');
  const backBtn = $('wizBackBtn'), nextBtn = $('wizNextBtn');
  const submitBtn = $('addRunSubmitBtn'), cancelBtn = $('addRunCancelBtn');
  const formError = $('formError'), paceWarn = $('paceWarn');
  const TOTAL = slides.length;
  let step = 1;

  const pad = (n) => String(n).padStart(2, '0');
  const iso = (d) => d.getFullYear() + '-' + pad(d.getMonth() + 1) + '-' + pad(d.getDate());
  const isoDaysAgo = (n) => { const d = new Date(); d.setDate(d.getDate() - n); return iso(d); };
  const niceDate = (v, long) => new Date(v + 'T00:00:00').toLocaleDateString(undefined,
    long ? { weekday: 'long', day: 'numeric', month: 'long' } : { weekday: 'short', day: 'numeric', month: 'short' });
  const typeInput = () => form.querySelector('input[name="run_type"]:checked');
  const fire = (el) => { el.dispatchEvent(new Event('input', { bubbles: true })); el.dispatchEvent(new Event('change', { bubbles: true })); };

  function paceOf() {
    const d = parseFloat(distEl.value), t = parseFloat(minEl.value);
    return d > 0 && t > 0 ? t / d : NaN;
  }
  const checks = {
    1: () => !!dateEl.value && dateEl.value <= isoDaysAgo(0),
    2: () => parseFloat(distEl.value) >= 0.1,
    3: () => !!typeInput(),
    4: () => { const p = paceOf(); return p >= 2 && p <= 30; }
  };
  const firstIncomplete = () => { for (let i = 1; i <= TOTAL; i++) if (!checks[i]()) return i; return 0; };
  const canReach = (n) => { for (let i = 1; i < n; i++) if (!checks[i]()) return false; return true; };

  function refreshRecap() {
    const box = $('wizRecap');
    box.textContent = '';
    const items = [];
    if (dateEl.value) items.push([1, niceDate(dateEl.value, false)]);
    if (parseFloat(distEl.value) > 0) items.push([2, Number(parseFloat(distEl.value).toFixed(2)) + ' km']);
    const t = typeInput();
    if (t) items.push([3, t.parentElement.querySelector('.rr-type-name').textContent]);
    items.forEach(([n, label]) => {
      const b = document.createElement('button');
      b.type = 'button'; b.className = 'rr-recap-chip'; b.dataset.goto = String(n);
      b.setAttribute('aria-label', 'Change: ' + label);
      b.append(label + ' ');
      const i = document.createElement('i'); i.className = 'fas fa-pen'; b.append(i);
      box.append(b);
    });
  }

  function refresh() {
    // Quick-pick highlights
    wiz.querySelectorAll('[data-date-offset]').forEach((c) =>
      c.classList.toggle('is-on', dateEl.value === isoDaysAgo(+c.dataset.dateOffset)));
    wiz.querySelectorAll('[data-chip-target]').forEach((row) => {
      const v = parseFloat($(row.dataset.chipTarget).value);
      row.querySelectorAll('[data-set]').forEach((c) => c.classList.toggle('is-on', v === parseFloat(c.dataset.set)));
    });
    // Date readout
    const ro = $('dateReadout');
    const okDate = checks[1]();
    ro.textContent = okDate ? niceDate(dateEl.value, true) : 'No day picked yet';
    ro.classList.toggle('is-set', okDate);
    // Pace guidance on the last slide
    const p = paceOf();
    if (p < 2) { paceWarn.textContent = 'That pace looks too fast. Check the distance and time.'; paceWarn.hidden = false; }
    else if (p > 30) { paceWarn.textContent = 'That pace looks too slow. Check the distance and time.'; paceWarn.hidden = false; }
    else paceWarn.hidden = true;
    // Buttons
    nextBtn.disabled = !checks[step]();
    if (form.dataset.submitting !== 'true') submitBtn.disabled = !checks[4]();
    dots.forEach((d, i) => {
      d.classList.toggle('is-active', i + 1 === step);
      d.classList.toggle('is-done', i + 1 < step && checks[i + 1]());
      d.disabled = !(i + 1 === step || (i + 1 < step) || canReach(i + 1));
    });
  }

  function show(n, dir) {
    step = n;
    slides.forEach((s) => {
      const on = +s.dataset.step === n;
      s.hidden = !on;
      s.classList.remove('rr-in-fwd', 'rr-in-back');
      if (on && dir) { void s.offsetWidth; s.classList.add(dir > 0 ? 'rr-in-fwd' : 'rr-in-back'); }
    });
    backBtn.classList.toggle('d-none', n === 1);
    cancelBtn.classList.toggle('d-none', n !== 1);
    nextBtn.classList.toggle('d-none', n === TOTAL);
    submitBtn.classList.toggle('d-none', n !== TOTAL);
    formError.style.display = 'none';
    if (n === TOTAL) refreshRecap();
    refresh();
    if (dir && window.matchMedia('(pointer: fine)').matches) {
      const f = n === 2 ? distEl : n === 4 ? minEl : null;
      if (f) setTimeout(() => f.focus(), 120);
    }
  }

  function shake(el) { el.classList.remove('rr-shake'); void el.offsetWidth; el.classList.add('rr-shake'); }
  function next() {
    if (step >= TOTAL) return;
    if (!checks[step]()) { shake(slides[step - 1]); return; }
    show(step + 1, 1);
  }
  function back() { if (step > 1) show(step - 1, -1); }
  function goto(n) {
    if (n === step) return;
    if (n > step && !canReach(n)) { shake(slides[step - 1]); return; }
    show(n, n > step ? 1 : -1);
  }

  // Clicks: nudge buttons, quick picks, progress bar, recap chips
  wiz.addEventListener('click', (e) => {
    const nudge = e.target.closest('[data-nudge]');
    if (nudge) {
      const el = $(nudge.dataset.nudge);
      const cur = parseFloat(el.value);
      const delta = parseFloat(nudge.dataset.delta);
      const v = isNaN(cur) ? parseFloat(nudge.dataset.start) : Math.max(0.5, cur + delta);
      el.value = Number(v.toFixed(2));
      fire(el); return;
    }
    const chip = e.target.closest('.rr-chip');
    if (chip) {
      if (chip.dataset.dateOffset !== undefined) {
        dateEl.value = isoDaysAgo(+chip.dataset.dateOffset); fire(dateEl);
      } else if (chip.dataset.set !== undefined) {
        const el = $(chip.closest('[data-chip-target]').dataset.chipTarget);
        el.value = chip.dataset.set; fire(el);
      }
      return;
    }
    const go = e.target.closest('[data-goto]');
    if (go) goto(+go.dataset.goto);
  });
  nextBtn.addEventListener('click', next);
  backBtn.addEventListener('click', back);

  // Enter moves forward instead of submitting half a form
  form.addEventListener('keydown', (e) => {
    if (e.key !== 'Enter' || e.target.tagName === 'BUTTON') return;
    e.preventDefault();
    if (step < TOTAL) next();
    else if (checks[4]() && !submitBtn.disabled) submitBtn.click();
  });

  [dateEl, distEl, minEl].forEach((el) => {
    el.addEventListener('input', refresh);
    el.addEventListener('change', refresh);
  });
  form.querySelectorAll('input[name="run_type"]').forEach((r) => r.addEventListener('change', refresh));

  // Fresh slides every time the popup opens
  modalEl.addEventListener('show.bs.modal', () => {
    form.reset();
    $('paceDisplay').textContent = '--:-- min/km';
    $('distanceHint').textContent = '';
    $('dateError').style.display = 'none';
    show(1, 0);
  });

  window.RRRunWizard = {
    isComplete: () => firstIncomplete() === 0,
    goToFirstIncomplete: () => { const n = firstIncomplete(); if (n) show(n, n < step ? -1 : 1); }
  };
  show(1, 0);
})();

  (function () {
    const notesTextarea = document.querySelector('textarea[name="notes"]');
    if (!notesTextarea) return;

    let dropdown = null;
    let debounceTimer = null;
    let activeIndex = -1;
    let currentItems = [];
    let mentionStart = -1;  // caret position where '@' was typed

    // ── Create dropdown element ──
    function createDropdown() {
      if (dropdown) dropdown.remove();
      dropdown = document.createElement('div');
      dropdown.className = 'mention-dropdown';
      document.body.appendChild(dropdown);
    }

    // ── Position dropdown near caret ──
    function positionDropdown() {
      if (!dropdown) return;
      const rect = notesTextarea.getBoundingClientRect();
      dropdown.style.top  = (rect.bottom + window.scrollY + 4) + 'px';
      dropdown.style.left = (rect.left  + window.scrollX)      + 'px';
    }

    // ── Render suggestions ──
    function renderDropdown(users) {
      if (!dropdown) return;
      dropdown.innerHTML = '';
      activeIndex = -1;
      currentItems = users;

      if (!users.length) {
        closeDropdown();
        return;
      }

      users.forEach((u, i) => {
        const item = document.createElement('div');
        item.className = 'mention-dropdown-item';
        item.innerHTML =
          `<span>👤 <strong>${escHtml(u.display_name)}</strong></span>` +
          `<span class="mdi-username">@${escHtml(u.username)}</span>`;
        item.addEventListener('mousedown', (e) => {
          e.preventDefault();  // prevent textarea blur
          insertMention(u.username);
        });
        dropdown.appendChild(item);
      });

      positionDropdown();
    }

    // ── Insert @username into textarea ──
    function insertMention(username) {
      const val   = notesTextarea.value;
      const caret = notesTextarea.selectionStart;
      // Replace from '@' position to caret with '@username '
      const before = val.slice(0, mentionStart);
      const after  = val.slice(caret);
      const insert = '@' + username + ' ';
      notesTextarea.value = before + insert + after;
      // Move caret after the inserted mention
      const newPos = mentionStart + insert.length;
      notesTextarea.setSelectionRange(newPos, newPos);
      notesTextarea.focus();
      closeDropdown();
    }

    // ── Close dropdown ──
    function closeDropdown() {
      if (dropdown) { dropdown.remove(); dropdown = null; }
      currentItems = [];
      activeIndex = -1;
      mentionStart = -1;
    }

    // ── HTML-escape helper (prevents XSS in dropdown) ──
    function escHtml(str) {
      return (str || '').replace(/[&<>"']/g, c =>
        ({ '&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;' }[c]));
    }

    // ── Fetch matching users from API (debounced, 300ms) ──
    function searchUsers(query) {
      clearTimeout(debounceTimer);
      debounceTimer = setTimeout(() => {
        fetch(`/api/users/search?q=${encodeURIComponent(query)}`)
          .then(r => r.ok ? r.json() : { users: [] })
          .then(data => renderDropdown(data.users || []))
          .catch(() => closeDropdown());
      }, 300);
    }

    // ── Main input handler ──
    notesTextarea.addEventListener('input', function () {
      const val   = this.value;
      const caret = this.selectionStart;

      // Find the last '@' before the caret that starts a word
      let atPos = -1;
      for (let i = caret - 1; i >= 0; i--) {
        const ch = val[i];
        if (ch === '@') { atPos = i; break; }
        // Stop if we hit whitespace without finding '@'
        if (/\s/.test(ch)) break;
      }

      if (atPos === -1) { closeDropdown(); return; }

      const fragment = val.slice(atPos + 1, caret);  // text between '@' and caret
      if (/\s/.test(fragment) || fragment.length === 0) { closeDropdown(); return; }

      mentionStart = atPos;

      // Only create dropdown on first need
      if (!dropdown) createDropdown();
      searchUsers(fragment);
    });

    // ── Keyboard navigation within dropdown ──
    notesTextarea.addEventListener('keydown', function (e) {
      if (!dropdown || !currentItems.length) return;
      const items = dropdown.querySelectorAll('.mention-dropdown-item');

      if (e.key === 'ArrowDown') {
        e.preventDefault();
        activeIndex = (activeIndex + 1) % items.length;
        items.forEach((el, i) => el.classList.toggle('active', i === activeIndex));
      } else if (e.key === 'ArrowUp') {
        e.preventDefault();
        activeIndex = (activeIndex - 1 + items.length) % items.length;
        items.forEach((el, i) => el.classList.toggle('active', i === activeIndex));
      } else if (e.key === 'Enter' || e.key === 'Tab') {
        if (activeIndex >= 0 && currentItems[activeIndex]) {
          e.preventDefault();
          insertMention(currentItems[activeIndex].username);
        }
      } else if (e.key === 'Escape') {
        closeDropdown();
      }
    });

    // Close on outside click
    document.addEventListener('mousedown', function (e) {
      if (dropdown && !dropdown.contains(e.target) && e.target !== notesTextarea) {
        closeDropdown();
      }
    });

    // Reposition on scroll/resize
    window.addEventListener('scroll', positionDropdown, { passive: true });
    window.addEventListener('resize', positionDropdown, { passive: true });
  })();
