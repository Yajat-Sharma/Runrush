// Runs tab: the list, filters, run cards and sharing

    document.addEventListener('DOMContentLoaded', () => {

      // Auto-load on initial view
      loadWeeklyGoal();
    });

    // Theme toggling: see static/js/theme.js (window.RunRushTheme). This
    // used to be a second, separately-maintained toggleTheme()
    // implementation referencing a #themeToggleBtn that doesn't exist
    // anywhere in this page's markup, so it (like the one removed
    // earlier in this file) never actually ran from a real click.

    // --- CACHING STATE ---
    let tabCache = {
      analytics: false,
      achievements_personalBests: false,
      achievements_badges: false,
      achievements_challenges: false,
      achievements_personalGoals: false
    };

    function invalidateCache() {
      tabCache.analytics = false;
      tabCache.achievements_personalBests = false;
      tabCache.achievements_badges = false;
      tabCache.achievements_challenges = false;
      tabCache.achievements_personalGoals = false;
    }

    const RUN_GLYPH = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="6" cy="19" r="2.5"/><circle cx="18" cy="5" r="2.5"/><path d="M8.5 19H15a3.5 3.5 0 0 0 0-7H9a3.5 3.5 0 0 1 0-7h6.5"/></svg>';

    async function loadMoreRuns() {
      const container = document.getElementById('runsCardContainer');
      const pbEl = document.getElementById('pbRunIdsData');
      const userEl = document.getElementById('userData');
      const btnContainer = document.getElementById('loadMoreContainer');
      const countEl = document.getElementById('loadMoreCount');
      
      if (!container) return;
      
      if (!window.pbRunIds) {
        window.pbRunIds = pbEl ? JSON.parse(pbEl.textContent) : {};
        window.userData = userEl ? JSON.parse(userEl.textContent) : {display_name: "", username: "", csrf_token: ""};
      }
      
      if (typeof window.currentRunOffset === 'undefined') {
        window.currentRunOffset = 15;
      }
      
      const sortOpt = new URLSearchParams(window.location.search).get('sort') || 'date';
      const filterOpt = new URLSearchParams(window.location.search).get('filter') || 'all';
      
      const btn = btnContainer ? btnContainer.querySelector('button') : null;
      if (btn) {
        btn.disabled = true;
        btn.innerHTML = '<i class="fas fa-spinner fa-spin me-2"></i>Loading...';
      }
      
      try {
        const res = await fetch(`/api/runs?offset=${window.currentRunOffset}&limit=15&sort=${sortOpt}&filter=${filterOpt}`);
        const data = await res.json();
        const batch = data.runs || [];
        
        window.currentRunOffset += batch.length;
      
        batch.forEach(r => {
          // Month grouping is simplified: we don't duplicate the month header logic here to keep it minimal,
          // or we could track last_month globally. To avoid visual glitches, we'll append cards directly.
          // If sorting by date, they are in order.
          
          let rt = r.run_type ? r.run_type.toLowerCase() : 'easy';
          let border_color = rt === 'easy' ? 'var(--success)' : (rt === 'long' ? 'var(--info)' : (rt === 'tempo' ? 'var(--warning)' : (rt === 'interval' ? 'var(--primary)' : 'var(--secondary)')));
          
          let source_text = '';
          let display_notes = r.notes || '';
          if (display_notes.startsWith('[Screenshot Import')) {
            let parts = display_notes.split(']', 2); // Split once by ']'
            source_text = parts[0].substring(1);
            display_notes = parts.length > 1 ? parts[1].trim() : '';
          } else if (display_notes === 'Imported from Strava') {
            source_text = 'Strava Import';
            display_notes = '';
          }
          
          let pbBadges = '';
          if (window.pbRunIds[r.id]) {
            window.pbRunIds[r.id].forEach(title => {
              pbBadges += `<span class="rc-pb" title="${title}">Personal best</span>`;
            });
          }
          
          // The live tracker's "Splits:" line is data for the splits table, not something to read
          display_notes = display_notes.split('\n').filter(ln => !ln.trim().startsWith('Splits:')).join('\n').trim();
          const esc = v => String(v == null ? '' : v).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');

          let notesHtml = '';
          if (display_notes) {
            notesHtml = `
            <div class="rc-note">
              <div class="rc-note-label">Notes</div>
              <div class="rc-note-text">${esc(display_notes)}</div>
            </div>`;
          }

          let sourceHtml = '';
          if (source_text) {
            sourceHtml = `<div class="rc-source"><i class="fas fa-file-import me-1"></i> ${esc(source_text)}</div>`;
          }

          let weatherHtml = '';
          if (r.weather_emoji && r.weather_temp !== null && r.weather_temp !== 'null' && r.weather_temp !== '') {
            weatherHtml = `<div class="rc-weather">${esc(r.weather_emoji)} ${esc(r.weather_temp)}°C</div>`;
          }

          const editOrLocked = r.is_locked
            ? `<span class="rc-btn is-static" title="Locked (>24h old)"><i class="fas fa-lock"></i> Locked</span>`
            : `<a href="/edit/${r.id}" class="rc-btn"><i class="fas fa-pen"></i> Edit</a>`;

          const shareData = {
            date: r.date, distance_km: r.distance_km, time_min: r.time_min, pace: r.pace, calories: r.calories,
            run_type: rt, weather_emoji: r.weather_emoji || "", weather_temp: (r.weather_temp !== null && r.weather_temp !== '') ? r.weather_temp : "",
            weather_condition: r.weather_condition || "", insight: r.insight || "",
            notes: r.notes || "",
            display_name: window.userData.display_name, username: window.userData.username
          };
          const shareJson = JSON.stringify(shareData).replace(/'/g, "&#39;");

          const card = document.createElement('div');
          card.className = "card glass mb-3 border-0 run-card-modern";
          card.style.setProperty('--rt', border_color);
          card.dataset.action = "toggleRunCard";
          card.dataset.args = JSON.stringify([String(r.id)]);
          card.innerHTML = `
            <div class="rc-body">
              <div class="rc-top">
                <div class="rc-thumb" aria-hidden="true"${r.has_route ? ` data-route-run="${r.id}"` : ''}>${RUN_GLYPH}</div>
                <div class="rc-main">
                  <div class="rc-date" data-date="${String(r.date).slice(0, 10)}">${RR_FORMAT.runDay(r.date)}</div>
                  <div class="rc-sub">${RR_FORMAT.duration(r.time_min)} at ${RR_FORMAT.runPace(r.distance_km, r.time_min)} per km</div>
                </div>
                <div class="rc-dist">${r.distance_km}<small>km</small></div>
              </div>

              <div class="rc-row rc-row-foot">
                <div class="rc-tags">
                  <span class="rc-type">${rt.charAt(0).toUpperCase() + rt.slice(1)}</span>
                  <span class="run-type-badge pz-badge" data-pace="${r.pace}"></span>
                  ${r.is_private === 0 ? '' : '<span class="rc-private" title="Private run, visible only to you"><i class="fas fa-lock"></i></span>'}
                  ${pbBadges}
                </div>
                <div class="rc-foot-actions">
                  ${r.like_count ? `<button type="button" class="run-likes-btn has-likes" data-likers-run="${r.id}"
                          data-action="stopPropagation" title="See who cheered this run">${r.like_count} cheer${r.like_count === 1 ? '' : 's'}</button>` : ''}
                  <button type="button" class="run-insights-pill-btn" id="insightsBtn-${r.id}" data-action="toggleRunCard" data-args='["${r.id}"]' aria-expanded="false" aria-controls="runCardDetails-${r.id}">
                    <span class="pill-text">Details</span>
                    <i class="fas fa-chevron-down pill-chevron" id="chevron-${r.id}"></i>
                  </button>
                </div>
              </div>

              <div class="collapse" id="runCardDetails-${r.id}" data-action="stopPropagation">
                <div class="rc-details-inner">

                  <div class="rc-stats run-totals-grid">
                    <div class="rc-stat"><span class="rc-stat-label">Distance</span><b>${r.distance_km}<small>km</small></b></div>
                    <div class="rc-stat"><span class="rc-stat-label">Time</span><b>${RR_FORMAT.duration(r.time_min)}</b></div>
                    <div class="rc-stat"><span class="rc-stat-label">Avg pace</span><b>${RR_FORMAT.runPace(r.distance_km, r.time_min)}<small>/km</small></b></div>
                    <div class="rc-stat"><span class="rc-stat-label">Calories</span><b>${r.calories}<small>kcal</small></b></div>
                  </div>
                  ${weatherHtml}

                  <div class="rc-section run-splits-section" id="runSplitsContainer-${r.id}" style="display: none;">
                    <div class="rc-section-head">
                      <h6 class="rc-section-title">Splits</h6>
                      <span class="rc-section-note" id="splitsBadge-${r.id}"></span>
                    </div>
                    <div class="splits-list-wrap" id="splitsList-${r.id}"
                         data-run-id="${r.id}"
                         data-distance="${r.distance_km}"
                         data-time="${r.time_min}"
                         data-pace="${RR_FORMAT.runPace(r.distance_km, r.time_min)}"
                         data-calories="${Math.round(r.calories || 0)}"
                         data-notes="${esc(r.notes || '')}">
                    </div>
                  </div>

                  ${r.has_route ? `
                  <div class="rc-section run-trail-preview-section" id="runTrailContainer-${r.id}">
                    <div class="rc-section-head">
                      <h6 class="rc-section-title">Route</h6>
                      <div class="rc-legend">
                        <span><i style="background:var(--rc-route)"></i>Route</span>
                        <span id="trailLegendFast-${r.id}" style="display:none;"><i style="background:var(--rc-fast)"></i>Fastest km</span>
                      </div>
                      <button type="button" class="rc-link run-map-btn" data-run-id="${r.id}"
                              data-action="viewRunRoute" data-args='["${r.id}"]' title="Open the interactive map">
                        Full map
                      </button>
                    </div>
                    <div class="trail-mini-svg-container" id="trailSvgContainer-${r.id}"></div>
                  </div>` : ''}

                  <div class="rc-actions">
                    ${r.has_route ? `
                    <button type="button" class="rc-btn" id="shareTrailBtn-${r.id}"
                      data-action="openRunTrailStory" data-args='["${r.id}"]' title="Share your trail as a story or sticker">
                      <i class="fas fa-route"></i> Share trail
                    </button>` : ''}
                    <button type="button" class="rc-btn" title="Share a summary card"
                      data-action="openShareCard" data-share='${shareJson.replace(/'/g, "&#39;")}'>
                      <i class="fas fa-arrow-up-from-bracket"></i> Share card
                    </button>
                  </div>

                  ${r.insight && !r.insight.startsWith('Imported from') ? `
                  <div class="run-rumi-card" id="runRumiNotes-${r.id}">
                    <div class="run-rumi-badge">Rumi notes</div>
                    <div class="run-rumi-text">${esc(r.insight)}</div>
                  </div>` : ''}

                  ${sourceHtml}
                  ${notesHtml}

                  <div class="rc-actions rc-footer">
                    ${editOrLocked}
                    <form action="/delete/${r.id}" method="post">
                      <input type="hidden" name="csrf_token" value="${window.userData.csrf_token}">
                      <button type="button" class="rc-btn danger delete-btn" data-action="handleDeleteClick">
                        <i class="fas fa-trash"></i> <span>Delete</span>
                      </button>
                    </form>
                  </div>

                </div>
              </div>
            </div>
          `;
          container.appendChild(card);
          if (window.RR_TRACK) window.RR_TRACK.watchThumbs(card);
          
          
          // Pace zone label (same thresholds as the server-rendered cards)
          const zoneBadge = card.querySelector('.pz-badge');
          if (zoneBadge) {
            const paceVal = parseFloat(r.pace);
            const zone = paceVal > 0 ? (paceVal < 4 ? 'Z5 Speed' : paceVal < 5 ? 'Z4 Threshold' : paceVal < 6 ? 'Z3 Tempo' : paceVal < 7 ? 'Z2 Aerobic' : 'Z1 Easy') : null;
            if (zone) zoneBadge.textContent = zone; else zoneBadge.remove();
          }
        });
        
        if (btn) {
          const totalRuns = window.RR_DASHBOARD.totalRuns;
          const left = Math.max(0, totalRuns - window.currentRunOffset);
          if (left > 0) {
            btn.innerHTML = `Load more (<span id="loadMoreCount">${left}</span> left)`;
            btn.disabled = false;
          } else {
            if (btnContainer) btnContainer.style.display = 'none';
          }
        }
      } catch (err) {
        console.error("Error loading more runs:", err);
        if (btn) {
          btn.innerHTML = '<i class="fas fa-exclamation-triangle me-2"></i>Error (Retry)';
          btn.disabled = false;
        }
      }
    }

    function switchTab(tabId, el) {
      if (typeof window.triggerHaptic === 'function') {
        window.triggerHaptic(12);
      }

      if (el) {
        document.querySelectorAll('.tab-nav-item').forEach(i => i.classList.remove('active'));
        document.querySelectorAll(`.tab-nav-item[data-tab="${tabId}"]`).forEach(i => i.classList.add('active'));
      }

      // Phones have no Leaderboard tab: it lives inside Duels
      if (tabId === 'leaderboard') {
        document.querySelectorAll('.bottom-tab-nav [data-tab="challenges"]').forEach(i => i.classList.add('active'));
      }
      const scroller = document.querySelector('main');
      if (scroller) scroller.scrollTop = 0;

      ['homeView', 'runsView', 'leaderboardView', 'analyticsView', 'achievementsView', 'challengesView'].forEach(id => {
        const el = document.getElementById(id);
        if (el) el.style.display = 'none';
      });
      const targetViewEl = document.getElementById(tabId + 'View');
      if (targetViewEl) targetViewEl.style.display = 'block';

      setTimeout(() => window.dispatchEvent(new Event('resize')), 50);

      if (tabId === 'home') {
        loadWeeklyGoal();
        if (typeof loadCommunity === 'function') loadCommunity();
        if (window.RR_TRACK) window.RR_TRACK.loadHome();
      }

      if (tabId === 'analytics') {
        if (!tabCache.analytics) {
          loadInsights();
          loadMonthlyComparison();
          loadPaceTrend();
          loadTrainingLoad();
          tabCache.analytics = true;
          const strip = document.querySelector('#heatmapSection .heatmap-scroll-container');
          if (strip) strip.scrollLeft = strip.scrollWidth;
        }
      }

      if (tabId === 'achievements') {
        loadAchievements();
      }

      if (tabId === 'challenges') {
        if (typeof initChallengesTab === 'function') initChallengesTab();
      }

      // Show the rainbow quick-action FAB only on the home tab
      const quickFab = document.getElementById('quickActionsFab');
      if (quickFab) {
        quickFab.style.display = (tabId === 'home') ? '' : 'none';
        if (tabId !== 'home' && typeof closeQuickActions === 'function') closeQuickActions();
      }
    }

    // ──────────────────────────────────────────────
    // ACHIEVEMENTS TAB
    // ──────────────────────────────────────────────
    let currentAchievementTab = 'personalBests';
    
    function switchAchievementTab(tabId) {
      currentAchievementTab = tabId;
      document.querySelectorAll('.achievement-nav-pill').forEach(btn => btn.classList.remove('active'));
      document.getElementById('btn' + tabId.charAt(0).toUpperCase() + tabId.slice(1)).classList.add('active');
      
      document.querySelectorAll('.achievement-tab-content').forEach(content => content.style.display = 'none');
      document.getElementById(tabId + 'Content').style.display = 'block';
      
      if (tabId === 'personalBests') {
        if (!tabCache.achievements_personalBests) { loadPersonalBests(); tabCache.achievements_personalBests = true; }
      } else if (tabId === 'badges') {
        if (!tabCache.achievements_badges) { loadBadges(); tabCache.achievements_badges = true; }
      } else if (tabId === 'challenges') {
        if (!tabCache.achievements_challenges) { loadChallenges(); tabCache.achievements_challenges = true; }
      } else if (tabId === 'personalGoals') {
        if (!tabCache.achievements_personalGoals) { loadPersonalGoals(); tabCache.achievements_personalGoals = true; }
      }
    }

    function loadAchievements() {
      // Called when clicking the main Achievements nav
      switchAchievementTab(currentAchievementTab);
    }
    
    function createRecordCard(title, icon, valueText, dateStr) {
      if (valueText === null) {
        return `
          <div class="col-12 col-md-6 col-lg-4">
            <div class="metric-card p-3 border-0 h-100 unachieved-record d-flex flex-column align-items-center justify-content-center text-center">
              <i class="${icon} mb-2" style="font-size:1.5rem; color:var(--text-muted);"></i>
              <h6 class="fw-bold mb-1" style="color:var(--text-muted);">${title}</h6>
              <div class="small" style="color:var(--text-faint);">Not yet achieved</div>
            </div>
          </div>
        `;
      }
      
      const parsedDate = new Date(dateStr);
      const displayDate = parsedDate.toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric' });
      
      return `
        <div class="col-12 col-md-6 col-lg-4">
          <div class="metric-card p-3 border-0 h-100 position-relative" style="background:var(--premium-surface); border:1px solid var(--premium-border) !important;">
            <div class="d-flex align-items-start gap-3">
              <div class="d-flex justify-content-center align-items-center" style="width:40px;height:40px;border-radius:10px;background:var(--accent-soft);color:var(--cyan-accent);font-size:1.2rem;">
                <i class="${icon}"></i>
              </div>
              <div class="flex-grow-1">
                <h6 class="fw-bold mb-1" style="color:var(--text-muted); font-size:0.85rem; text-transform:uppercase; letter-spacing:0.5px;">${title}</h6>
                <div class="fw-bold mb-1" style="color:var(--text-main); font-size:1.25rem;">${valueText}</div>
                <div class="small" style="color:var(--text-faint);"><i class="fas fa-calendar-alt me-1"></i> ${displayDate}</div>
              </div>
            </div>
          </div>
        </div>
      `;
    }
    
    function loadPersonalBests() {
      const grid = document.getElementById('personalBestsGrid');
      grid.innerHTML = '<div class="col-12 text-center text-secondary py-5"><i class="fa-solid fa-spinner fa-spin fa-2x mb-3"></i><br>Loading records...</div>';
      
      fetch('/api/personal-bests')
        .then(res => res.json())
        .then(data => {
           let html = '';
           html += createRecordCard("Fastest 5K", "fas fa-bolt", data.fastest_5k ? RR_FORMAT.duration(data.fastest_5k.time_min) : null, data.fastest_5k ? data.fastest_5k.date : null);
           html += createRecordCard("Fastest 10K", "fas fa-tachometer-alt", data.fastest_10k ? RR_FORMAT.duration(data.fastest_10k.time_min) : null, data.fastest_10k ? data.fastest_10k.date : null);
           html += createRecordCard("Longest Run", "fas fa-route", data.longest_distance ? data.longest_distance.distance_km + " km" : null, data.longest_distance ? data.longest_distance.date : null);
           html += createRecordCard("Longest Duration", "fas fa-stopwatch", data.longest_duration ? RR_FORMAT.duration(data.longest_duration.time_min) : null, data.longest_duration ? data.longest_duration.date : null);
           html += createRecordCard("Best Pace", "fas fa-wind", data.best_pace ? RR_FORMAT.pace(data.best_pace.pace) + " per km" : null, data.best_pace ? data.best_pace.date : null);
           html += createRecordCard("Most Calories", "fas fa-fire-alt", data.highest_calories ? data.highest_calories.calories + " kcal" : null, data.highest_calories ? data.highest_calories.date : null);
           grid.innerHTML = html;
        })
        .catch(err => {
           console.error('Error loading personal bests:', err);
           grid.innerHTML = '<div class="col-12 text-center text-danger py-5">Failed to load records.</div>';
        });
    }

    function loadBadges() {
      const grid = document.getElementById('achievementsGrid');
      grid.innerHTML = '<div class="col-12 text-center text-secondary py-5"><i class="fa-solid fa-spinner fa-spin fa-2x mb-3"></i><br>Loading achievements...</div>';
      
      fetch('/api/badges')
        .then(res => res.json())
        .then(data => {
          if (data.status === 'success' && data.badges.length > 0) {
            grid.innerHTML = '';
            data.badges.forEach(b => {
              const cardClass = 'metric-card h-100 p-4 border-0';
              const iconStyle = b.earned ? 'font-size: 2.5rem;' : 'font-size: 2.5rem; filter: grayscale(1); opacity: 0.5;';
              const dateText = b.earned ? `<div class="mt-3 small fw-bold text-success"><i class="fa-solid fa-check-circle me-1"></i> Unlocked ${new Date(b.unlocked_at).toLocaleDateString()}</div>` : '';
              
              grid.innerHTML += `
                <div class="col-12 col-md-4 col-lg-4">
                  <div class="${cardClass}" style="border-radius: var(--border-radius-lg); ${!b.earned ? 'opacity: 0.6; filter: grayscale(1);' : ''}">
                    <div class="d-flex flex-column align-items-center text-center">
                      <div class="mb-3" style="${iconStyle}">${b.icon}</div>
                      <h5 class="fw-bold mb-2">${b.name}</h5>
                      <p class="text-secondary small mb-0">${b.description}</p>
                      ${dateText}
                    </div>
                  </div>
                </div>
              `;
            });
          } else {
            grid.innerHTML = '<div class="col-12 text-center text-secondary py-5">No achievements found.</div>';
          }
        })
        .catch(err => {
          console.error('Error loading achievements:', err);
          grid.innerHTML = '<div class="col-12 text-center text-danger py-5">Failed to load achievements.</div>';
        });
    }

    // ──────────────────────────────────────────────
    // CHALLENGES TAB
    // ──────────────────────────────────────────────
    function loadChallenges() {
      const list = document.getElementById('challengesList');
      list.innerHTML = '<div class="text-center text-secondary py-5"><i class="fa-solid fa-spinner fa-spin fa-2x mb-3"></i><br>Loading challenges...</div>';

      fetch('/api/challenges')
        .then(res => res.json())
        .then(data => {
          if (!data.challenges || data.challenges.length === 0) {
            list.innerHTML = `
              <div class="text-center py-5">
                <div class="d-inline-flex justify-content-center align-items-center mb-3"
                     style="width:64px;height:64px;border-radius:16px;background:var(--premium-surface);border:1px solid var(--premium-border);color:var(--text-faint);font-size:1.5rem;">
                  <i class="fas fa-flag-checkered"></i>
                </div>
                <h5 class="fw-bold" style="color:var(--text-main);">No Active Challenges</h5>
                <p style="color:var(--text-muted);">New challenges will appear at the start of each month.</p>
              </div>`;
            return;
          }

          let html = '<div class="d-flex flex-column gap-3">';
          data.challenges.forEach(c => {
            const isComplete = c.completed;
            const pct = c.percent_complete;
            const goalLabel = c.goal_type === 'run_count'
              ? `${Math.min(c.current_progress, c.goal_value).toFixed(0)} / ${c.goal_value.toFixed(0)} runs`
              : `${Math.min(c.current_progress, c.goal_value).toFixed(1)} / ${c.goal_value.toFixed(1)} km`;

            const completedBadge = isComplete
              ? `<span class="ms-auto d-flex align-items-center gap-1" style="color:var(--success);font-size:0.85rem;font-weight:600;">
                   <i class="fas fa-check-circle"></i> Completed
                 </span>`
              : '';

            const rewardPill = c.reward_badge_name
              ? `<div class="challenge-reward-pill">
                   ${isComplete ? '<i class="fas fa-award"></i>' : '<i class="fas fa-gift"></i>'}
                   ${isComplete ? 'Earned: ' : 'Reward: '} ${c.reward_badge_icon} ${c.reward_badge_name}
                 </div>`
              : '';

            html += `
              <div class="challenge-card ${isComplete ? 'challenge-complete' : ''}">
                <div class="d-flex align-items-start gap-3">
                  <div class="d-flex justify-content-center align-items-center flex-shrink-0"
                       style="width:40px;height:40px;border-radius:10px;
                              background:${isComplete ? 'var(--success-soft)' : 'var(--accent-soft)'};
                              color:${isComplete ? 'var(--success)' : 'var(--cyan-accent)'};font-size:1.1rem;">
                    <i class="${c.icon}"></i>
                  </div>
                  <div class="flex-grow-1 min-width-0">
                    <div class="d-flex align-items-center flex-wrap gap-2 mb-1">
                      <h6 class="fw-bold mb-0" style="color:var(--text-main);">${c.name}</h6>
                      ${completedBadge}
                    </div>
                    <p class="small mb-1" style="color:var(--text-muted);">${c.description}</p>
                    <div class="d-flex align-items-center justify-content-between mb-1">
                      <span class="small" style="color:var(--text-faint);">${goalLabel}</span>
                      <span class="small fw-semibold" style="color:${isComplete ? 'var(--success)' : 'var(--cyan-accent)'};">${pct}%</span>
                    </div>
                    <div class="challenge-progress-track">
                      <div class="challenge-progress-fill" style="width:${pct}%;"></div>
                    </div>
                    ${rewardPill}
                  </div>
                </div>
              </div>`;
          });
          html += '</div>';
          list.innerHTML = html;
        })
        .catch(err => {
          console.error('Error loading challenges:', err);
          list.innerHTML = '<div class="text-center text-danger py-5">Failed to load challenges.</div>';
        });
    }

    // ──────────────────────────────────────────────
    // WEEKLY GOAL
    // ──────────────────────────────────────────────
    function loadWeeklyGoal() {
      fetch('/api/weekly-goal-progress')
        .then(res => res.json())
        .then(data => {
          document.getElementById('goalLoading').style.display = 'none';
          
          let dynamicBtnText = 'Log your run';
          
          if (data.error || data.goal_km === null) {
            document.getElementById('goalSetup').style.display = 'block';
            document.getElementById('goalProgressContainer').style.display = 'none';
            document.getElementById('editGoalBtn').style.display = 'none';
            if (data.goal_km === null) {
                document.getElementById('goalInput').value = '';
            }
          } else {
            // Check dynamic context for button
            let remaining = data.goal_km - data.current_km;
            if (remaining > 0 && remaining <= 5.5) {
                dynamicBtnText = `Log your run — ${remaining.toFixed(1)} km left to complete your weekly goal`;
            }
            
            document.getElementById('goalSetup').style.display = 'none';
            document.getElementById('goalProgressContainer').style.display = 'block';
            document.getElementById('editGoalBtn').style.display = 'inline-flex';
            
            // Populate progress
            document.getElementById('goalCurrent').innerText = data.current_km.toFixed(1);
            document.getElementById('goalTarget').innerText = data.goal_km.toFixed(1);
            document.getElementById('weekOf').innerHTML = `of ${data.goal_km.toFixed(1).replace(/\.0$/, '')} km<br>this week`;
            document.getElementById('goalPercent').innerText = Math.round(data.percent_complete) + '%';
            
            let daysText = data.days_remaining_in_week === 1 ? '1 day left' : data.days_remaining_in_week + ' days left';
            if (data.days_remaining_in_week === 0) daysText = 'Last day';
            document.getElementById('goalDaysLeft').innerText = daysText;
            
            // Set bar percentage
            setTimeout(() => {
              document.getElementById('goalProgressBar').style.width = `${data.percent_complete}%`;
              document.getElementById('goalProgressBar').setAttribute('aria-valuenow', data.percent_complete);
            }, 100);
            
            // Status text
            const statusEl = document.getElementById('goalStatusText');
            const barEl = document.getElementById('goalProgressBar');
            const percentEl = document.getElementById('goalPercent');
            
            if (data.percent_complete >= 100) {
              let over = (data.current_km - data.goal_km).toFixed(1);
              statusEl.textContent = over > 0 ? `done, ${over} km over` : 'done';
              barEl.style.backgroundColor = 'var(--success)';
              percentEl.style.color = 'var(--success)';
            } else {
              statusEl.innerText = 'of your goal';
              barEl.style.backgroundColor = 'var(--accent)';
              percentEl.style.color = '';
            }
          }
          
          if (dynamicBtnText === 'Log your run') {
              const hour = new Date().getHours();
              const hasRunTodayStr = String(window.RR_DASHBOARD.ranToday);
              if (hour >= 18 && hasRunTodayStr === 'false') {
                  dynamicBtnText = "Get today's run in";
              }
          }
          const pBtnText = document.getElementById('primaryLogBtnText');
          if (pBtnText) pBtnText.innerText = dynamicBtnText;
          
        })
        .catch(err => {
          console.error('Goal load error', err);
          document.getElementById('goalLoading').innerText = 'Error loading goal';
        });
    }

    function toggleGoalEdit(e) {
      if (e) e.preventDefault();
      document.getElementById('goalSetup').style.display = 'block';
      document.getElementById('goalProgressContainer').style.display = 'none';
      document.getElementById('editGoalBtn').style.display = 'none';
      
      const targetTxt = document.getElementById('goalTarget').innerText;
      if (targetTxt && targetTxt !== '0.0') {
          document.getElementById('goalInput').value = targetTxt;
      }
    }

    function saveWeeklyGoal() {
      const val = parseFloat(document.getElementById('goalInput').value);
      if (isNaN(val) || val <= 0 || val > 500) {
        showToast('Please enter a valid goal (0.1 - 500)', 'danger');
        return;
      }
      
      const btn = document.getElementById('saveGoalBtn');
      const originalText = btn.innerText;
      btn.innerText = 'Saving...';
      btn.disabled = true;
      
      fetch('/api/weekly-goal', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'X-CSRFToken': document.querySelector('input[name="csrf_token"]').value
        },
        body: JSON.stringify({ goal_km: val })
      })
      .then(res => res.json())
      .then(data => {
        btn.innerText = originalText;
        btn.disabled = false;
        
        if (data.success) {
          showToast('Goal saved!', 'success');
          loadWeeklyGoal();
        } else {
          showToast(data.error || 'Failed to save goal', 'danger');
        }
      })
      .catch(err => {
        console.error(err);
        btn.innerText = originalText;
        btn.disabled = false;
        showToast('Network error', 'danger');
      });
    }

    // ──────────────────────────────────────────────
    // SHARE RUN CARD
    // ──────────────────────────────────────────────
    let _shareCardData = null;
    let _shareCardBlobs = [];   // PNG per format, same order as SHARE_STYLES
    let _shareCardRun = 0;      // bumps on every open/close so a stale render is dropped

    // Three formats, one data set. Card = the app's own run card; Poster = one giant number
    // (Nike Run Club style); Stack = big colour-coded metrics (Apple Fitness style).
    const SHARE_STYLES = [
      { key: 'card',   label: 'Card' },
      { key: 'poster', label: 'Poster' },
      { key: 'stack',  label: 'Stack' },
    ];
    const SHARE_STYLE_PREF = 'rr_share_style';
    function savedShareStyle() {
      try {
        const i = SHARE_STYLES.findIndex(x => x.key === localStorage.getItem(SHARE_STYLE_PREF));
        return i >= 0 ? i : 0;
      } catch (e) { return 0; }
    }

    // Run-type dot colours: same mapping as the run cards (.rc-type).
    const SC_RUNTYPE_COLORS = {
      easy: '#22C55E', tempo: '#F59E0B', long: '#00D2FF', interval: '#00D2FF', race: '#9BA3AF',
    };

    function formatShareDate(dateStr) {
      const d = new Date(dateStr + 'T00:00:00');
      return d.toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric' });
    }

    function formatDuration(minutes) {
      if (!minutes) return '00:00';
      let m = Math.floor(minutes);
      let s = Math.round((minutes - m) * 60);
      if (s === 60) {
        m += 1;
        s = 0;
      }
      return m + ':' + (s < 10 ? '0' : '') + s;
    }

    // Splits table for the share card. Only runs recorded with the live tracker
    // carry a "Splits:" line in their notes, so manual runs never get one.
    function renderShareSplits(data) {
      const wrap = document.getElementById('sc-splits');
      const list = document.getElementById('sc-splits-list');
      const fastestEl = document.getElementById('sc-splits-fastest');
      wrap.style.display = 'none';
      list.innerHTML = '';
      fastestEl.innerHTML = '';
      const parse = window.RRParseSavedSplits;
      if (typeof parse !== 'function') return;
      const splits = parse(data.notes || '', parseFloat(data.distance_km) || 0);
      if (!splits.length) return;

      // Keep the card inside the 1920px canvas: fewer rows when a Rumi note takes space.
      const hasNote = !!(data.insight && String(data.insight).trim() && !String(data.insight).startsWith('Imported from'));
      const MAX_ROWS = hasNote ? 6 : 8;
      let shownIdx = splits.map((_, i) => i);
      if (splits.length > MAX_ROWS) {
        const keep = new Set(shownIdx.slice(0, MAX_ROWS));
        const f = splits.findIndex(s => s.isFastest);
        if (f >= MAX_ROWS) { keep.delete(MAX_ROWS - 1); keep.add(f); }   // the fastest km always shows
        shownIdx = Array.from(keep).sort((a, b) => a - b);
      }
      const paces = splits.map(s => s.paceMinPerKm).filter(p => p > 0);
      const fast = Math.min.apply(null, paces);
      const slow = Math.max.apply(null, paces);
      const RED = '#EF4444';

      const fastest = splits.find(s => s.isFastest);
      if (fastest) {
        fastestEl.innerHTML = 'Fastest <span style="color:' + RED + '; font-weight:700;">' + fastest.paceStr + '</span> /km';
      }

      shownIdx.forEach(i => {
        const s = splits[i];
        const color = s.isFastest ? RED : '#F3F4F6';
        const pct = (slow - fast) < 0.01 ? 100 : Math.round(30 + 70 * (slow - s.paceMinPerKm) / (slow - fast));
        const sub = s.isPartial ? '<div style="font-size:22px; font-weight:500; color:#9BA3AF; margin-top:2px;">' + s.distKm + ' km</div>' : '';
        const row = document.createElement('div');
        row.style.cssText = 'display:flex; align-items:center; padding:15px 0; border-top:2px solid rgba(255,255,255,0.06);';
        row.innerHTML =
          '<div style="width:130px;"><div style="font-size:34px; font-weight:700; color:' + color + ';">' + (i + 1) + '</div>' + sub + '</div>' +
          '<div style="flex:1; height:12px; border-radius:6px; background:rgba(255,255,255,0.05); margin:0 28px;">' +
            '<div style="width:' + pct + '%; height:12px; border-radius:6px; background:' + (s.isFastest ? RED : '#6B7280') + ';"></div></div>' +
          '<div style="width:110px; text-align:right; font-size:28px; color:#9BA3AF;">' + s.durationStr + '</div>' +
          '<div style="width:170px; text-align:right; font-size:36px; font-weight:700; color:' + color + ';">' + s.paceStr +
            '<span style="font-size:24px; font-weight:500; color:#9BA3AF;"> /km</span></div>';
        list.appendChild(row);
      });
      if (splits.length > shownIdx.length) {
        const more = document.createElement('div');
        more.style.cssText = 'padding-top:14px; font-size:26px; color:#9BA3AF; border-top:2px solid rgba(255,255,255,0.06);';
        more.textContent = '+ ' + (splits.length - shownIdx.length) + ' more km';
        list.appendChild(more);
      }
      wrap.style.display = 'block';
    }

    function scSet(key, text) {
      document.querySelectorAll('[data-sc="' + key + '"]').forEach(el => { el.textContent = text; });
    }

    function currentShareIndex() {
      const p = document.getElementById('shareCardPreview');
      const w = p.clientWidth || 1;
      return Math.max(0, Math.min(SHARE_STYLES.length - 1, Math.round(p.scrollLeft / w)));
    }

    function syncShareTabs() {
      const idx = currentShareIndex();
      document.querySelectorAll('#shareCardTabs button').forEach((b, i) => {
        b.setAttribute('aria-selected', i === idx ? 'true' : 'false');
      });
      try { localStorage.setItem(SHARE_STYLE_PREF, SHARE_STYLES[idx].key); } catch (e) {}
    }

    function pickShareStyle(index) {
      const p = document.getElementById('shareCardPreview');
      const i = Math.max(0, Math.min(SHARE_STYLES.length - 1, Number(index) || 0));
      p.scrollTo({ left: i * p.clientWidth, behavior: 'smooth' });
    }

    document.getElementById('shareCardPreview').addEventListener('scroll', syncShareTabs, { passive: true });

    // Touch and trackpad swipe natively; a mouse can't scroll-drag, so add drag-to-swipe for it.
    (function enableMouseSwipe() {
      const p = document.getElementById('shareCardPreview');
      let down = false, startX = 0, startLeft = 0;
      p.addEventListener('pointerdown', e => {
        if (e.pointerType !== 'mouse' || e.button !== 0) return;
        down = true; startX = e.clientX; startLeft = p.scrollLeft;
        p.style.scrollSnapType = 'none'; p.style.cursor = 'grabbing';
        p.setPointerCapture(e.pointerId);
      });
      p.addEventListener('pointermove', e => {
        if (down) p.scrollLeft = startLeft - (e.clientX - startX);
      });
      const end = () => {
        if (!down) return;
        down = false; p.style.cursor = ''; p.style.scrollSnapType = '';
        pickShareStyle(Math.round(p.scrollLeft / (p.clientWidth || 1)));
      };
      p.addEventListener('pointerup', end);
      p.addEventListener('pointercancel', end);
    })();

    function openShareCard(data) {
      _shareCardData = data;
      _shareCardBlobs = [];
      _shareCardRun++;

      // Populate every format (textContent only: run data is user-supplied)
      scSet('distance', data.distance_km);
      scSet('duration', formatDuration(data.time_min));
      scSet('pace', RR_FORMAT.runPace(data.distance_km, data.time_min));
      scSet('calories', data.calories);
      scSet('date', formatShareDate(data.date));
      scSet('username', '@' + data.username);

      // The giant Poster number shrinks as the distance gets longer (e.g. 12.4, 100.25)
      const distLen = String(data.distance_km).length;
      document.getElementById('sc-poster-distance').style.fontSize =
        (distLen <= 3 ? 460 : distLen === 4 ? 400 : distLen === 5 ? 330 : 270) + 'px';

      // Run type: coloured dot + label, then the pace zone, as on the run card
      const rt = (data.run_type || 'easy').toLowerCase();
      document.querySelectorAll('[data-sc-dot]').forEach(el => { el.style.background = SC_RUNTYPE_COLORS[rt] || '#9BA3AF'; });
      scSet('runtype', rt.charAt(0).toUpperCase() + rt.slice(1));
      const zone = (typeof getPaceZone === 'function') ? getPaceZone(parseFloat(data.pace)) : null;
      scSet('zone', zone ? zone.label : '');
      document.querySelectorAll('[data-sc="zone"]').forEach(el => { el.style.display = zone ? '' : 'none'; });

      // Card format only: weather, Rumi note and splits
      const weatherEl = document.getElementById('sc-weather');
      if (data.weather_emoji && data.weather_temp !== '' && data.weather_temp != null) {
        weatherEl.textContent = data.weather_emoji + ' ' + data.weather_temp + '°C';
        weatherEl.style.display = 'block';
      } else {
        weatherEl.style.display = 'none';
      }

      // Rumi note (trimmed so a long one can't push the card off the canvas)
      const insightWrap = document.getElementById('sc-insight-wrap');
      const insightEl = document.getElementById('sc-insight');
      let insight = (data.insight || '').trim();
      if (insight.startsWith('Imported from')) insight = '';
      if (insight.length > 140) insight = insight.slice(0, 137).trimEnd() + '…';
      insightEl.textContent = insight;
      insightWrap.style.display = insight ? 'block' : 'none';

      renderShareSplits(data);

      // Show overlay with one placeholder slide per format
      const overlay = document.getElementById('shareCardOverlay');
      const preview = document.getElementById('shareCardPreview');
      const actions = document.getElementById('shareCardActions');
      const loading = document.getElementById('shareCardLoading');
      const tabs = document.getElementById('shareCardTabs');

      preview.innerHTML = '';
      SHARE_STYLES.forEach(() => {
        const slide = document.createElement('div');
        slide.className = 'share-card-slide';
        slide.textContent = 'Generating…';
        preview.appendChild(slide);
      });
      actions.style.display = 'none';
      tabs.style.display = 'none';
      loading.classList.add('active');
      overlay.classList.add('active');
      document.body.style.overflow = 'hidden';

      // Start on the format the person used last time
      const start = savedShareStyle();
      preview.scrollLeft = start * preview.clientWidth;
      syncShareTabs();

      // Without the Web Share API the button copies the stats instead
      const shareBtn = document.getElementById('shareCardShareBtn');
      shareBtn.innerHTML = navigator.canShare
        ? '<i class="fas fa-arrow-up-from-bracket"></i> Share'
        : '<i class="fas fa-copy"></i> Copy';
      shareBtn.style.display = '';

      renderShareCard(start);
    }

    // Renders every format to a PNG, the one on screen first.
    async function renderShareCard(first) {
      const run = _shareCardRun;
      const renderEl = document.getElementById('shareCardRender');
      const preview = document.getElementById('shareCardPreview');
      const actions = document.getElementById('shareCardActions');
      const loading = document.getElementById('shareCardLoading');
      const tabs = document.getElementById('shareCardTabs');
      const roots = Array.from(renderEl.children);
      const order = [first].concat(roots.map((_, i) => i).filter(i => i !== first));

      try {
        // Wait for fonts, then let layout settle before capturing
        if (document.fonts && document.fonts.ready) await document.fonts.ready;
        await new Promise(resolve => setTimeout(resolve, 150));

        for (const i of order) {
          const canvas = await html2canvas(roots[i], {
            width: 1080, height: 1920, scale: 1, useCORS: true, backgroundColor: null, logging: false,
          });
          const blob = await new Promise(resolve => canvas.toBlob(resolve, 'image/png'));
          if (run !== _shareCardRun) return;   // closed or reopened meanwhile

          _shareCardBlobs[i] = blob;
          const img = document.createElement('img');
          img.src = URL.createObjectURL(blob);
          img.alt = 'RunRush run, ' + SHARE_STYLES[i].label + ' format';
          const slide = preview.children[i];
          slide.textContent = '';
          slide.appendChild(img);

          if (order[0] === i) {
            loading.classList.remove('active');
            actions.style.display = 'flex';
            tabs.style.display = 'flex';
            preview.scrollLeft = currentShareIndex() * preview.clientWidth;
          }
        }
      } catch (err) {
        console.error('Share card render failed:', err);
        if (run !== _shareCardRun) return;
        loading.classList.remove('active');
        preview.innerHTML = '<div class="share-card-slide" style="color:#ff6b6b;padding:2rem;text-align:center;">Failed to generate the cards. Please try again.</div>';
        actions.style.display = 'flex';
      }
    }

    function shareCardFileName() {
      return 'runrush_' + _shareCardData.date + '_' + SHARE_STYLES[currentShareIndex()].key + '.png';
    }

    function downloadShareCard() {
      const blob = _shareCardBlobs[currentShareIndex()];
      if (!blob || !_shareCardData) return;
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = shareCardFileName();
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      setTimeout(() => URL.revokeObjectURL(url), 100);
    }

    function shareShareCard() {
      const blob = _shareCardBlobs[currentShareIndex()];
      if (!blob || !_shareCardData) return;
      const file = new File([blob], shareCardFileName(), { type: 'image/png' });

      if (navigator.canShare && navigator.canShare({ files: [file] })) {
        navigator.share({
          title: 'My RunRush Run',
          text: _shareCardData.distance_km + ' km in ' + RR_FORMAT.duration(_shareCardData.time_min) + ', ' + RR_FORMAT.runPace(_shareCardData.distance_km, _shareCardData.time_min) + ' per km',
          files: [file],
        }).catch(() => {});
      } else {
        // Fallback: copy stats text to clipboard
        const text = 'RunRush run, ' + _shareCardData.date + '\n'
          + _shareCardData.distance_km + ' km in ' + RR_FORMAT.duration(_shareCardData.time_min) + '\n'
          + RR_FORMAT.runPace(_shareCardData.distance_km, _shareCardData.time_min) + ' per km, ' + _shareCardData.calories + ' kcal';
        navigator.clipboard.writeText(text).then(() => {
          const btn = document.getElementById('shareCardShareBtn');
          btn.innerHTML = '<i class="fas fa-check"></i> Copied';
          setTimeout(() => { btn.innerHTML = '<i class="fas fa-copy"></i> Copy'; }, 2000);
        });
      }
    }

    function closeShareCard() {
      const overlay = document.getElementById('shareCardOverlay');
      overlay.classList.remove('active');
      document.body.style.overflow = '';
      _shareCardBlobs = [];
      _shareCardRun++;
    }

    // Close on Escape key
    document.addEventListener('keydown', (e) => {
      if (!document.getElementById('shareCardOverlay').classList.contains('active')) return;
      if (e.key === 'Escape') closeShareCard();
      else if (e.key === 'ArrowRight') pickShareStyle(currentShareIndex() + 1);
      else if (e.key === 'ArrowLeft') pickShareStyle(currentShareIndex() - 1);
    });

    // Heatmap Info Popover
    function toggleHeatmapInfo(e) {
      e.stopPropagation();
      const popover = document.getElementById('heatmapInfoPopover');
      if (popover.style.display === 'none') {
        popover.style.display = 'block';
      } else {
        popover.style.display = 'none';
      }
    }

    document.addEventListener('click', (e) => {
      const popover = document.getElementById('heatmapInfoPopover');
      if (popover && popover.style.display === 'block') {
        if (!popover.contains(e.target)) {
          popover.style.display = 'none';
        }
      }
    });
