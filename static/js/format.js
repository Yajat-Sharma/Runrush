/* Pace and time as minutes:seconds. Mirrors utils/formatting.py. */
(function () {
  'use strict';
  const BLANK = '--:--';

  function totalSeconds(minutes) {
    const m = Number(minutes);
    return Number.isFinite(m) && m > 0 ? Math.round(m * 60) : null;
  }

  function pace(minPerKm) {
    const t = totalSeconds(minPerKm);
    return t === null ? BLANK : `${Math.floor(t / 60)}:${String(t % 60).padStart(2, '0')}`;
  }

  function duration(minutes) {
    const t = totalSeconds(minutes);
    if (t === null) return BLANK;
    const h = Math.floor(t / 3600);
    const m = Math.floor((t % 3600) / 60);
    const s = String(t % 60).padStart(2, '0');
    return h ? `${h}:${String(m).padStart(2, '0')}:${s}` : `${m}:${s}`;
  }

  // Stored pace is already rounded, so work it out from time and distance.
  function runPace(distanceKm, minutes) {
    return pace(Number(minutes) / Number(distanceKm));
  }

  // '2026-12-17' -> 'Thu, 17 Dec'; other years keep the year
  function runDay(iso) {
    const [y, m, d] = String(iso).slice(0, 10).split('-').map(Number);
    if (!y || !m || !d) return String(iso || '');
    const day = new Date(y, m - 1, d);
    const month = day.toLocaleDateString('en-GB', { month: 'short' }).slice(0, 3);
    return y === new Date().getFullYear()
      ? `${day.toLocaleDateString('en-GB', { weekday: 'short' })}, ${d} ${month}`
      : `${d} ${month} ${y}`;
  }

  window.RR_FORMAT = { pace, duration, runPace, runDay };
})();
