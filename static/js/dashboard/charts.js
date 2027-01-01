// Progress, insights, month comparison, pace trend and training load

    let progressChart = null;

    // Converts a computed hex/rgb color string to an rgba() string with the
    // given alpha, so Chart.js dataset fills can derive translucent shades
    // from design-system tokens instead of hardcoding literal colors.
    function hexToRgba(color, alpha) {
      const c = color.trim();
      if (c.startsWith('rgb')) {
        const nums = c.match(/[\d.]+/g);
        return `rgba(${nums[0]}, ${nums[1]}, ${nums[2]}, ${alpha})`;
      }
      let hex = c.replace('#', '');
      if (hex.length === 3) hex = hex.split('').map(ch => ch + ch).join('');
      const r = parseInt(hex.substring(0, 2), 16);
      const g = parseInt(hex.substring(2, 4), 16);
      const b = parseInt(hex.substring(4, 6), 16);
      return `rgba(${r}, ${g}, ${b}, ${alpha})`;
    }

    function loadProgressData(range, button) {
      // Update active button
      document.querySelectorAll('[data-range]').forEach(btn => {
        btn.classList.remove('active', 'btn-primary-soft');
      });
      button.classList.add('active', 'btn-primary-soft');

      // Fetch data
      fetch(`/api/progress-data?range=${range}`)
        .then(response => response.json())
        .then(data => {
          updateChart(data.labels, data.data);
          updateStats(data.stats);
        })
        .catch(error => {
          console.error('Error loading progress data:', error);
        });
    }

    function updateChart(labels, data) {
      const ctx = document.getElementById('progressChart').getContext('2d');
      
      const computedStyle = getComputedStyle(document.documentElement);
      const accent = computedStyle.getPropertyValue('--accent').trim();
      const accentSoft = computedStyle.getPropertyValue('--accent-soft').trim();
      const textPrimary = computedStyle.getPropertyValue('--text-primary').trim();
      const textSecondary = computedStyle.getPropertyValue('--text-secondary').trim();
      const borderColor = computedStyle.getPropertyValue('--border-color').trim();
      const bgCardHover = computedStyle.getPropertyValue('--bg-card-hover').trim();

      if (progressChart) {
        progressChart.destroy();
      }

      progressChart = new Chart(ctx, {
        type: 'bar',
        data: {
          labels: labels,
          datasets: [{
            label: 'Distance (km)',
            data: data,
            backgroundColor: accent,
            borderRadius: 6,
            borderSkipped: false,
            maxBarThickness: 34
          }]
        },
        options: {
          responsive: true,
          maintainAspectRatio: false,
          plugins: {
            legend: {
              display: false
            },
            tooltip: {
              backgroundColor: bgCardHover,
              padding: 12,
              titleColor: textPrimary,
              bodyColor: accent,
              borderColor: accent,
              borderWidth: 1,
              callbacks: {
                label: function (context) {
                  return context.parsed.y + ' km';
                }
              }
            }
          },
          scales: {
            y: {
              beginAtZero: true,
              grid: {
                color: borderColor,
                drawBorder: false
              },
              ticks: {
                color: textSecondary,
                callback: function (value) {
                  return value + ' km';
                }
              }
            },
            x: {
              grid: {
                display: false
              },
              ticks: {
                color: textSecondary
              }
            }
          },
          animation: {
            duration: 750,
            easing: 'easeInOutQuart'
          }
        }
      });
    }

    function updateChartTheme() {
      if (!progressChart) return;
      const computedStyle = getComputedStyle(document.documentElement);
      const accent = computedStyle.getPropertyValue('--accent').trim();
      const accentSoft = computedStyle.getPropertyValue('--accent-soft').trim();
      const textPrimary = computedStyle.getPropertyValue('--text-primary').trim();
      const textSecondary = computedStyle.getPropertyValue('--text-secondary').trim();
      const borderColor = computedStyle.getPropertyValue('--border-color').trim();
      const bgCardHover = computedStyle.getPropertyValue('--bg-card-hover').trim();

      const dataset = progressChart.data.datasets[0];
      dataset.backgroundColor = accent;

      const options = progressChart.options;
      options.plugins.tooltip.backgroundColor = bgCardHover;
      options.plugins.tooltip.titleColor = textPrimary;
      options.plugins.tooltip.bodyColor = accent;
      options.plugins.tooltip.borderColor = accent;

      options.scales.y.grid.color = borderColor;
      options.scales.y.ticks.color = textSecondary;
      options.scales.x.ticks.color = textSecondary;

      progressChart.update();
    }

    // Re-theme the charts whenever the user switches theme (e.g. from
    // Settings) without a full page reload — dispatched by
    // static/js/theme.js's RunRushTheme.setPreference(). Monthly comparison
    // and pace trend read their colors fresh from tokens on every load, so
    // simply reloading them (only if already initialized this session) is
    // enough to re-theme without duplicating their color logic here.
    document.addEventListener('runrush:theme-changed', () => {
      if (typeof updateChartTheme === 'function') updateChartTheme();
      if (monthlyCompareChart && typeof loadMonthlyComparison === 'function') loadMonthlyComparison();
      if (paceTrendChart && typeof loadPaceTrend === 'function') loadPaceTrend();
    });

    function updateStats(stats) {
      document.getElementById('stat-total').textContent = stats.total;
      document.getElementById('stat-average').textContent = stats.average;
      document.getElementById('stat-best').textContent = stats.best;
      document.getElementById('stat-active').textContent = stats.active_days;
    }

    // Load week data on page load
    document.addEventListener('DOMContentLoaded', function () {
      loadProgressData('week', document.querySelector('[data-range="week"]'));
    });

    function loadInsights() {
      const container = document.getElementById('insightsContainer');
      const loading = document.getElementById('insightsLoading');
      const empty = document.getElementById('insightsEmpty');
      if (!container) return;

      // Show loading state
      if (loading) loading.style.display = '';
      if (empty) empty.style.display = 'none';

      fetch('/api/analytics/insights', { cache: 'no-cache' })
        .then(r => r.json())
        .then(data => {
          if (loading) loading.style.display = 'none';
          const insights = data.insights || [];
          if (insights.length === 0) {
            container.innerHTML = '';
            if (empty) empty.style.display = '';
            return;
          }
          if (empty) empty.style.display = 'none';
          container.innerHTML = insights.map(i => `
            <div class="col-12 col-md-6">
              <div class="insight-item d-flex align-items-start gap-2">
                <span class="insight-icon">${i.icon}</span>
                <div>
                  <div class="insight-title">${i.title}</div>
                  <div class="insight-desc">${i.description}</div>
                </div>
              </div>
            </div>
          `).join('');
        })
        .catch(() => {
          if (loading) loading.style.display = 'none';
          container.innerHTML = '<div class="col-12 text-center text-muted py-2">Could not load insights.</div>';
        });
    }

    let monthlyCompareChart = null;

    function loadMonthlyComparison() {
      fetch('/api/analytics/monthly-comparison', { cache: 'no-cache' })
        .then(r => r.json())
        .then(data => {
          const cs = getComputedStyle(document.documentElement);
          const accent        = cs.getPropertyValue('--accent').trim();
          const borderColor   = cs.getPropertyValue('--border-color').trim();
          const textSec       = cs.getPropertyValue('--text-secondary').trim();
          const bgCard        = cs.getPropertyValue('--bg-card').trim();
          const accentLimeSoft = cs.getPropertyValue('--accent-lime-soft').trim();
          const accentLime    = cs.getPropertyValue('--accent-lime').trim();
          const dangerSoft    = cs.getPropertyValue('--danger-soft').trim();
          const danger        = cs.getPropertyValue('--danger').trim();
          const bgCardHover   = cs.getPropertyValue('--bg-card-hover').trim();
          const textPrimary   = cs.getPropertyValue('--text-primary').trim();

          // Update legend labels
          document.getElementById('thisMonthLegend').textContent = data.this_month_name + ' (this month)';
          document.getElementById('lastMonthLegend').textContent = data.last_month_name + ' (last month)';

          // Update delta badge
          const badge = document.getElementById('monthlyDeltaBadge');
          const delta = data.delta;
          const absDelta = Math.abs(delta).toFixed(1);
          if (delta > 0) {
            badge.textContent = `+${absDelta} km vs ${data.last_month_name}`;
            badge.style.background = accentLimeSoft;
            badge.style.border = `1px solid ${accentLimeSoft}`;
            badge.style.color = accentLime;
          } else if (delta < 0) {
            badge.textContent = `−${absDelta} km vs ${data.last_month_name}`;
            badge.style.background = dangerSoft;
            badge.style.border = `1px solid ${dangerSoft}`;
            badge.style.color = danger;
          } else {
            badge.textContent = `Same as ${data.last_month_name}`;
            badge.style.background = bgCardHover;
            badge.style.border = `1px solid ${borderColor}`;
            badge.style.color = textSec;
          }

          // Update totals line below the badge
          const totalsEl = document.getElementById('monthlyTotalsLine');
          if (totalsEl) {
            totalsEl.textContent = `${data.this_month_name}: ${data.this_total} km • ${data.last_month_name}: ${data.last_total} km`;
          }

          const ctx = document.getElementById('monthlyCompareChart').getContext('2d');
          if (monthlyCompareChart) monthlyCompareChart.destroy();

          monthlyCompareChart = new Chart(ctx, {
            type: 'bar',
            data: {
              labels: data.labels,
              datasets: [
                {
                  label: data.this_month_name,
                  data: data.this_month,
                  backgroundColor: accent,
                  borderRadius: 6,
                  borderSkipped: false,
                },
                {
                  label: data.last_month_name,
                  data: data.last_month,
                  backgroundColor: cs.getPropertyValue('--rival').trim(),
                  borderRadius: 6,
                  borderSkipped: false,
                }
              ]
            },
            options: {
              responsive: true,
              maintainAspectRatio: false,
              plugins: {
                legend: { display: false },
                tooltip: {
                  backgroundColor: bgCard || bgCardHover,
                  padding: 12,
                  titleColor: textPrimary,
                  bodyColor: accent,
                  borderColor: accent,
                  borderWidth: 1,
                  callbacks: {
                    label: ctx => `${ctx.dataset.label}: ${ctx.parsed.y} km`
                  }
                }
              },
              scales: {
                y: {
                  beginAtZero: true,
                  grid: { color: borderColor, drawBorder: false },
                  ticks: {
                    color: textSec,
                    callback: v => v + ' km'
                  }
                },
                x: {
                  grid: { display: false },
                  ticks: { color: textSec }
                }
              },
              animation: { duration: 700, easing: 'easeOutQuart' }
            }
          });
        })
        .catch(err => console.error('Monthly comparison error:', err));
    }

    let paceTrendChart = null;

    // Format decimal pace (min/km) → "MM:SS /km"
    function fmtPace(decPace) {
      const mins = Math.floor(decPace);
      const secs = Math.round((decPace - mins) * 60);
      return `${mins}:${String(secs).padStart(2, '0')} /km`;
    }

    function loadPaceTrend() {
      fetch('/api/analytics/pace-trend', { cache: 'no-cache' })
        .then(r => r.json())
        .then(data => {
          const cs = getComputedStyle(document.documentElement);
          const accent      = cs.getPropertyValue('--accent').trim();
          const accentLime  = cs.getPropertyValue('--accent-lime').trim();
          const accentLimeSoft = cs.getPropertyValue('--accent-lime-soft').trim();
          const borderColor = cs.getPropertyValue('--border-color').trim();
          const textSec     = cs.getPropertyValue('--text-secondary').trim();
          const textPrimary = cs.getPropertyValue('--text-primary').trim();
          const bgCard      = cs.getPropertyValue('--bg-card').trim();
          const bgCardHover = cs.getPropertyValue('--bg-card-hover').trim();
          const danger      = cs.getPropertyValue('--danger').trim();
          const dangerSoft  = cs.getPropertyValue('--danger-soft').trim();

          // Update trend badge with magnitude and data-sufficiency guard
          const badge = document.getElementById('paceTrendBadge');
          if (!data.labels || data.labels.length === 0) {
            badge.textContent = 'Not enough data for a trend';
            badge.style.background = bgCardHover;
            badge.style.border = `1px solid ${borderColor}`;
            badge.style.color = textSec;
            return;
          }

          // Need at least 3 data points and a meaningful slope to state a conclusion
          const n = data.n || 0;
          const slopeSecPerRun = data.slope_sec_per_km || 0; // sec/km change per run-index step
          const isSignificant  = Math.abs(slopeSecPerRun) >= 0.5; // ≥ 0.5 sec/km per run

          if (n < 3) {
            badge.textContent = 'Not enough data for a trend';
            badge.style.background = bgCardHover;
            badge.style.border = `1px solid ${borderColor}`;
            badge.style.color = textSec;
          } else if (data.improving) {
            if (isSignificant) {
              const secDisplay = Math.abs(slopeSecPerRun).toFixed(1);
              badge.textContent = `Getting Faster · ~${secDisplay} sec/km per run`;
            } else {
              badge.textContent = 'Pace Holding Steady (slight improvement)';
            }
            badge.style.background = accentLimeSoft;
            badge.style.border = `1px solid ${accentLimeSoft}`;
            badge.style.color = accentLime;
          } else {
            if (isSignificant) {
              const secDisplay = Math.abs(slopeSecPerRun).toFixed(1);
              badge.textContent = `Pace Slowing · ~${secDisplay} sec/km per run`;
            } else {
              badge.textContent = 'Pace Holding Steady (slight slowdown)';
            }
            badge.style.background = dangerSoft;
            badge.style.border = `1px solid ${dangerSoft}`;
            badge.style.color = danger;
          }

          const trendColor = data.improving ? accentLime : danger;

          const ctx = document.getElementById('paceTrendChart').getContext('2d');
          if (paceTrendChart) paceTrendChart.destroy();

          paceTrendChart = new Chart(ctx, {
            type: 'line',
            data: {
              labels: data.labels,
              datasets: [
                {
                  label: 'Actual Pace',
                  data: data.paces,
                  borderColor: accent,
                  backgroundColor: hexToRgba(accent, 0.08),
                  tension: 0.1,
                  fill: true,
                  pointRadius: data.paces.length > 30 ? 2 : 4,
                  pointHoverRadius: 6,
                  pointBackgroundColor: accent,
                  borderWidth: 2,
                },
                {
                  label: 'Trend',
                  data: data.trend,
                  borderColor: trendColor,
                  borderWidth: 2,
                  borderDash: [6, 4],
                  pointRadius: 0,
                  fill: false,
                  tension: 0,
                }
              ]
            },
            options: {
              responsive: true,
              maintainAspectRatio: false,
              plugins: {
                legend: { display: false },
                tooltip: {
                  backgroundColor: bgCard || bgCardHover,
                  padding: 12,
                  titleColor: textPrimary,
                  bodyColor: accent,
                  borderColor: accent,
                  borderWidth: 1,
                  filter: item => item.datasetIndex === 0, // Only show tooltip for actual pace
                  callbacks: {
                    label: ctx => `Pace: ${fmtPace(ctx.parsed.y)}`
                  }
                }
              },
              scales: {
                y: {
                  reverse: false,
                  grid: { color: borderColor, drawBorder: false },
                  ticks: {
                    color: textSec,
                    callback: v => fmtPace(v)
                  }
                },
                x: {
                  grid: { display: false },
                  ticks: {
                    color: textSec,
                    maxTicksLimit: 10,
                    maxRotation: 45,
                  }
                }
              },
              animation: { duration: 700, easing: 'easeOutQuart' }
            }
          });
        })
        .catch(err => console.error('Pace trend error:', err));
    }

    let acwrChart = null;
    let acwrInfoPopover = null;

    function toggleAcwrInfo(e) {
      e.preventDefault();
      const popover = document.getElementById('acwrInfoPopover');
      const btn = document.getElementById('acwrInfoBtn');
      const rect = btn.getBoundingClientRect();
      if (popover.style.display === 'block') {
        popover.style.display = 'none';
        return;
      }
      // Position below the button
      popover.style.left = rect.left + 'px';
      popover.style.top = (rect.bottom + window.scrollY) + 'px';
      popover.style.display = 'block';
      // Hide when clicking outside
      const handler = (ev) => {
        if (!popover.contains(ev.target) && ev.target !== btn) {
          popover.style.display = 'none';
          document.removeEventListener('click', handler);
        }
      };
      setTimeout(() => document.addEventListener('click', handler), 100);
    }

    function loadTrainingLoad() {
      const container = document.getElementById('trainingLoadSection');
      const empty = document.getElementById('acwrEmpty');
      const msgEl = document.getElementById('acwrMessage');
      const badgeEl = document.getElementById('acwrValueBadge');
      const canvas = document.getElementById('acwrChart');
      if (!container) return;

      fetch('/api/training-load', { cache: 'no-cache' })
        .then(async (r) => {
          if (!r.ok) {
            // Offline or server error — show friendly state, no console error
            const data = await r.json().catch(() => ({}));
            showAcwrEmpty(data.error || 'Unable to load training load.');
            return;
          }
          return r.json();
        })
        .then((data) => {
          if (!data) return;
          if (empty) empty.style.display = 'none';
          container.style.display = '';

          // Badge + message
          const zoneColor = zoneBadgeColor(data.zone);
          if (badgeEl) {
            badgeEl.textContent = data.acwr != null ? data.acwr.toFixed(2) : '—';
            badgeEl.className = 'badge fs-6 px-3 py-2';
            badgeEl.style.background = zoneColor.bg;
            badgeEl.style.color = zoneColor.fg;
            badgeEl.style.borderRadius = '10px';
          }
          if (msgEl) msgEl.textContent = data.message || '';

          // Chart
          renderAcwrChart(data.series || []);
        })
        .catch(() => {
          // Network/offline failure — friendly state, no console error
          showAcwrEmpty('You appear to be offline. Training load will update when you reconnect.');
        });
    }

    function showAcwrEmpty(hint) {
      const container = document.getElementById('trainingLoadSection');
      const empty = document.getElementById('acwrEmpty');
      const msgEl = document.getElementById('acwrMessage');
      const badgeEl = document.getElementById('acwrValueBadge');
      const canvas = document.getElementById('acwrChart');
      if (container) container.style.display = '';
      if (empty) empty.style.display = '';
      if (msgEl) msgEl.textContent = hint || 'Training load unavailable.';
      if (badgeEl) {
        badgeEl.textContent = '—';
        badgeEl.className = 'badge fs-6 px-3 py-2 text-secondary';
        badgeEl.style.background = '';
        badgeEl.style.color = '';
      }
      if (canvas && acwrChart) {
        acwrChart.destroy();
        acwrChart = null;
        canvas.style.display = 'none';
      }
    }

    function zoneBadgeColor(zone) {
      const cs = getComputedStyle(document.documentElement);
      const getVar = (name) => cs.getPropertyValue(name).trim() || '#999';
      const styles = {
        'Sweet spot':   { bg: getVar('--success-soft'), fg: getVar('--success') },
        'Caution':      { bg: getVar('--warning-soft'), fg: getVar('--warning') },
        'High spike':   { bg: getVar('--danger-soft'), fg: getVar('--danger') },
        'Detraining risk': { bg: getVar('--text-tertiary'), fg: getVar('--text-tertiary') },
        null:           { bg: '', fg: '' },
      };
      return styles[zone] || styles[null];
    }

    function renderAcwrChart(series) {
      const canvas = document.getElementById('acwrChart');
      if (!canvas) return;
      canvas.style.display = '';
      const cs = getComputedStyle(document.documentElement);
      const accent = cs.getPropertyValue('--accent').trim();
      const textPrimary = cs.getPropertyValue('--text-primary').trim();
      const textSec = cs.getPropertyValue('--text-secondary').trim();
      const borderColor = cs.getPropertyValue('--border-color').trim();
      const successSoft = cs.getPropertyValue('--success-soft').trim();
      const success = cs.getPropertyValue('--success').trim();
      const bgCardHover = cs.getPropertyValue('--bg-card-hover').trim();

      if (acwrChart) acwrChart.destroy();

      // Build sweet-spot band (0.8 to 1.3) using a hidden dataset drawn as fill between two lines
      const labels = series.map(s => s.date);
      const values = series.map(s => (s.acwr != null ? s.acwr : null));

      acwrChart = new Chart(canvas.getContext('2d'), {
        type: 'line',
        data: {
          labels: labels,
          datasets: [
            {
              label: 'ACWR',
              data: values,
              borderColor: accent,
              backgroundColor: hexToRgba(accent, 0.12),
              borderWidth: 2,
              pointRadius: 3,
              pointHoverRadius: 5,
              pointBackgroundColor: accent,
              pointBorderColor: textPrimary,
              tension: 0.2,
              fill: false,
            },
            // Invisible upper bound of sweet spot (1.3) for band fill
            {
              label: 'Upper (1.3)',
              data: labels.map(() => 1.3),
              borderColor: 'transparent',
              backgroundColor: 'transparent',
              pointRadius: 0,
              fill: '-1',
            },
            // Invisible lower bound of sweet spot (0.8)
            {
              label: 'Lower (0.8)',
              data: labels.map(() => 0.8),
              borderColor: 'transparent',
              backgroundColor: successSoft,
              pointRadius: 0,
              fill: '+1', // fill between this and the previous dataset (upper)
            },
          ],
        },
        options: {
          responsive: true,
          maintainAspectRatio: false,
          plugins: {
            legend: { display: false },
            tooltip: {
              backgroundColor: bgCardHover,
              padding: 10,
              titleColor: textPrimary,
              bodyColor: accent,
              borderColor: accent,
              borderWidth: 1,
              callbacks: {
                label: ctx => {
                  if (ctx.datasetIndex !== 0) return false;
                  const v = ctx.parsed.y;
                  return v != null ? `ACWR: ${v.toFixed(2)}` : 'No data';
                },
              },
            },
          },
          scales: {
            y: {
              min: 0,
              max: 2.0,
              grid: { color: borderColor, drawBorder: false },
              ticks: { color: textSec, stepSize: 0.4 },
              title: {
                display: true,
                text: 'ACWR (acute / chronic)',
                color: textSec,
                font: { size: 11 },
              },
            },
            x: {
              grid: { display: false },
              ticks: {
                color: textSec,
                maxTicksLimit: 8,
                maxRotation: 45,
                callback: function (value) {
                  // Show only every 7th label (weekly)
                  const idx = this.getLabelForValue(value) - 1;
                  if (idx % 7 === 0) return this.getLabelForValue(value);
                  return '';
                },
              },
            },
          },
          animation: { duration: 700, easing: 'easeOutQuart' },
        },
      });
    }
