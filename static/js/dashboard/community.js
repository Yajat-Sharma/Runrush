// Runners feed, cheers, follows and suggestions

// ── Community: activity feed, top runs, likes, follows, suggestions ──
var FEED_HOME_COUNT = 3;
var SUGGESTIONS_HOME_COUNT = 4;
var feedRuns = [];

function cmEsc(str) {
  return String(str == null ? '' : str)
    .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;').replace(/'/g, '&#039;');
}

function cmAgo(mins) {
  if (mins == null) return '';
  if (mins < 1) return 'just now';
  if (mins < 60) return mins + 'm ago';
  return Math.floor(mins / 60) + 'h ago';
}

function cmDuration(min) {
  var total = Math.round(min * 60);
  var h = Math.floor(total / 3600), m = Math.floor((total % 3600) / 60), sec = total % 60;
  var mm = h ? String(m).padStart(2, '0') : String(m);
  return (h ? h + ':' : '') + mm + ':' + String(sec).padStart(2, '0');
}

function cmPace(pace) {
  if (!pace) return '';
  var m = Math.floor(pace), sec = Math.round((pace - m) * 60);
  if (sec === 60) { m += 1; sec = 0; }
  return m + ':' + String(sec).padStart(2, '0') + '/km';
}

function cmAvatar(p) {
  var inner = p.has_avatar
    ? '<img src="/avatar/' + encodeURIComponent(p.username) + '" alt="">'
    : cmEsc(p.profile_emoji || '🏃🏻');
  return '<a href="/u/' + encodeURIComponent(p.username) + '" class="cm-av lb-profile-link" title="View profile">' + inner + '</a>';
}

function cmFollowBtn(p) {
  if (p.is_own || p.is_self) return '';
  return '<button type="button" class="cm-follow' + (p.following ? ' following' : '') + '" data-follow-user="' +
    cmEsc(p.username) + '">' + (p.following ? 'Following' : 'Follow') + '</button>';
}

// Row used in the popup's followers/following lists
function personRowHtml(p) {
  return '<div class="cm-item">' +
    '<a href="/u/' + encodeURIComponent(p.username) + '" class="cm-av cm-person-link" data-username="' + cmEsc(p.username) + '">' +
      (p.has_avatar ? '<img src="/avatar/' + encodeURIComponent(p.username) + '" alt="">' : cmEsc(p.profile_emoji)) + '</a>' +
    '<div class="cm-body"><div class="rk-namerow"><a href="/u/' + encodeURIComponent(p.username) + '" class="cm-name cm-person-link" data-username="' +
      cmEsc(p.username) + '">' + cmEsc(p.display_name) + (p.is_self ? ' (you)' : '') + '</a>' +
      rankChipHtml(p.rank, true) + '</div>' +
      '<div class="cm-ago">@' + cmEsc(p.username) + '</div></div>' +
    cmFollowBtn(p) + '</div>';
}

var feedMedals = {};  // run id -> 🥇🥈🥉 for the top performances

// compact = icon + "Lv N" only, for tight rows where the full title would squeeze the name
function rankChipHtml(rk, compact) {
  if (!rk) return '';
  var open = '<span class="rk-chip' + (compact ? ' rk-compact' : '') + '" style="--rk:' + cmEsc(rk.color) +
    '" title="Level ' + rk.level + ' · ' + cmEsc(rk.title) + '"><i class="fas ' + cmEsc(rk.icon) + '"></i> ';
  return compact
    ? open + 'Lv ' + rk.level + '</span>'
    : open + cmEsc(rk.title) + ' <span class="rk-lv">Lv ' + rk.level + '</span></span>';
}

// A like is called a cheer everywhere people see it
function cheerCount(n) { return n + (n === 1 ? ' cheer' : ' cheers'); }
function cheerBtnHtml(r) {
  if (r.is_own) {
    return '<span class="cm-cheers" data-cheers-for="' + r.id + '">' + (r.like_count ? cheerCount(r.like_count) : '') + '</span>';
  }
  return '<button type="button" class="cm-cheer' + (r.liked ? ' liked' : '') + '" data-like-run="' + r.id + '" aria-pressed="' + !!r.liked + '">' +
    cheerLabel(r) + '</button>';
}
function cheerLabel(r) {
  return (r.liked ? 'Cheered' : 'Cheer') + (r.like_count ? ' <small>' + r.like_count + '</small>' : '');
}
function agoLong(mins) {
  if (mins == null) return '';
  if (mins < 1) return 'just now';
  if (mins < 60) return mins + ' min ago';
  var h = Math.floor(mins / 60);
  return h === 1 ? 'an hour ago' : h + ' hours ago';
}

// One line per run on Home; the popup has the full card
function feedRowHtml(r) {
  var pace = cmPace(r.pace).replace('/km', '');
  return '<div class="cm-row" data-run-id="' + r.id + '">' + cmAvatar(r) +
    '<div class="cm-body">' +
      '<div class="cm-row-title"><a href="/u/' + encodeURIComponent(r.username) + '" class="lb-profile-link">' + cmEsc(r.is_own ? 'You' : r.display_name) +
        '</a> ran ' + r.distance_km.toFixed(1) + ' km</div>' +
      '<div class="cm-row-sub">' + (pace ? pace + ' per km, ' : '') + agoLong(r.minutes_ago) + '</div>' +
    '</div>' + cheerBtnHtml(r) + '</div>';
}

function feedItemHtml(r) {
  var typeLabel = r.run_type.charAt(0).toUpperCase() + r.run_type.slice(1) + ' Run';
  var profile = '/u/' + encodeURIComponent(r.username);
  return '<div class="cm-item cm-run' + (feedMedals[r.id] ? ' cm-podium cm-podium-' + feedMedals[r.id] : '') + '" data-run-id="' + r.id + '"' +
    (feedMedals[r.id] ? ' title="Top ' + feedMedals[r.id] + ' run of the last 24 hours"' : '') + '>' +
    '<div class="cm-run-head">' +
      cmAvatar(r) +
      '<div class="cm-body">' +
        '<div class="rk-namerow">' +
          '<a href="' + profile + '" class="cm-name lb-profile-link">' + cmEsc(r.is_own ? 'You' : r.display_name) + '</a>' +
          '<span class="cm-ago">' + cmAgo(r.minutes_ago) + '</span>' +
        '</div>' +
        '<div class="rk-subrow">' + rankChipHtml(r.rank) + '</div>' +
      '</div>' +
      cmFollowBtn(r) +
    '</div>' +
    '<div class="cm-run-type"><span class="run-type-badge rt-' + cmEsc(r.run_type) + '">' + cmEsc(typeLabel) + '</span>' +
    '</div>' +
    '<div class="cm-run-stats">' +
      '<div><b>' + r.distance_km.toFixed(2) + '</b><span>km</span></div>' +
      '<div><b>' + cmDuration(r.time_min) + '</b><span>time</span></div>' +
      '<div><b>' + (cmPace(r.pace).replace('/km', '') || '–') + '</b><span>/km</span></div>' +
    '</div>' +
    '<div class="cm-run-foot">' +
      cheerBtnHtml(r) +
    '</div>' +
  '</div>';
}

function renderFeed() {
  var list = document.getElementById('activityFeedList');
  var more = document.getElementById('activityFeedMore');
  if (!feedRuns.length) {
    list.innerHTML = '<div class="cm-empty py-3">' +
      '<i class="fas fa-running d-block mb-2" style="font-size:1.4rem;color:var(--cyan-accent);opacity:0.8;"></i>' +
      '<div style="color:var(--text-main, #ffffff);font-weight:700;font-size:0.88rem;margin-bottom:3px;">No runs in the last 24 hours</div>' +
      '<div style="color:var(--text-secondary, #9ca3af);font-size:0.78rem;">Log a run to kick off the community feed!</div></div>';
    more.style.display = 'none';
    return;
  }
  // feedRuns arrive most-liked first, so Home shows the top 3
  list.innerHTML = feedRuns.slice(0, FEED_HOME_COUNT).map(feedRowHtml).join('');
  more.style.display = feedRuns.length > FEED_HOME_COUNT ? '' : 'none';
  more.textContent = 'See all ' + feedRuns.length + ' runs';
}

document.getElementById('feedModal').addEventListener('show.bs.modal', function () {
  document.getElementById('feedModalList').innerHTML = feedRuns.length
    ? feedRuns.map(feedItemHtml).join('')
    : '<div class="cm-empty py-3"><i class="fas fa-running d-block mb-2" style="font-size:1.4rem;color:var(--cyan-accent);opacity:0.8;"></i><div style="color:var(--text-main, #ffffff);font-weight:700;font-size:0.88rem;margin-bottom:3px;">No runs in the last 24 hours</div><div style="color:var(--text-secondary, #9ca3af);font-size:0.78rem;">Log a run to kick off the community feed!</div></div>';
});

function renderSuggestions(runners) {
  var list = document.getElementById('suggestedRunnersList');
  runners = runners.filter(function (p) { return !p.following && !p.is_self; });
  if (!runners.length) {
    list.innerHTML = '<div class="cm-empty w-100">You\'re following everyone who has run lately.<br>New runners will show up here.</div>';
    return;
  }
  list.innerHTML = runners.slice(0, SUGGESTIONS_HOME_COUNT).map(function (p) {
    return '<div class="cm-sugg-card" data-sugg-user="' + cmEsc(p.username) + '">' + cmAvatar(p) +
      '<a href="/u/' + encodeURIComponent(p.username) + '" class="cm-name lb-profile-link">' + cmEsc(p.display_name) + '</a>' +
      '<span class="rk-subrow">' + rankChipHtml(p.rank) + '</span>' +
      '<span class="cm-ago cm-handle">@' + cmEsc(p.username) + '</span>' +
      '<span class="cm-ago">' + p.recent_km + ' km · 30 days</span>' + cmFollowBtn(p) + '</div>';
  }).join('');
}

async function loadCommunity() {
  try {
    var feedResp = await fetch('/api/feed');
    if (!feedResp.ok) throw new Error('HTTP ' + feedResp.status);
    var feed = await feedResp.json();
    feedRuns = feed.runs;
    feedMedals = {};
    feed.top_run_ids.forEach(function (id, i) { feedMedals[id] = i + 1; });
    renderFeed();
  } catch (err) {
    console.error('Feed failed', err);
    document.getElementById('activityFeedList').innerHTML = '<div class="cm-empty">Couldn\'t load the feed right now.</div>';
  }
  try {
    var suggResp = await fetch('/api/social/suggested');
    if (!suggResp.ok) throw new Error('HTTP ' + suggResp.status);
    renderSuggestions((await suggResp.json()).runners);
  } catch (err) {
    console.error('Suggestions failed', err);
    document.getElementById('suggestedRunnersList').innerHTML = '<div class="cm-empty w-100">Couldn\'t load suggestions right now.</div>';
  }
}

// Follow / unfollow, keeping every button for that runner in sync
async function setFollowing(username, follow) {
  try {
    var resp = await fetch('/' + (follow ? 'follow' : 'unfollow') + '/' + encodeURIComponent(username), {
      method: 'POST',
      headers: { 'X-CSRFToken': document.querySelector('meta[name="csrf-token"]').getAttribute('content') }
    });
    if (!resp.ok) throw new Error('HTTP ' + resp.status);
  } catch (err) {
    console.error('Follow failed', err);
    return false;
  }
  feedRuns.forEach(function (r) { if (r.username === username) r.following = follow; });
  document.querySelectorAll('[data-follow-user]').forEach(function (btn) {
    if (btn.dataset.followUser !== username) return;
    btn.classList.toggle('following', follow);
    btn.textContent = follow ? 'Following' : 'Follow';
  });
  var modalBtn = document.getElementById('profileModalFollowBtn');
  if (modalBtn && modalBtn.dataset.username === username) setProfileFollowState(modalBtn, follow);
  return true;
}

document.addEventListener('click', async function (e) {
  var followBtn = e.target.closest('[data-follow-user]');
  if (followBtn) {
    followBtn.disabled = true;
    await setFollowing(followBtn.dataset.followUser, !followBtn.classList.contains('following'));
    followBtn.disabled = false;
    return;
  }

  var likeBtn = e.target.closest('[data-like-run]');
  if (likeBtn && !likeBtn.disabled) {
    var runId = Number(likeBtn.dataset.likeRun);
    var run = feedRuns.find(function (r) { return r.id === runId; });
    if (!run) return;
    var like = !run.liked;
    likeBtn.disabled = true;
    try {
      var resp = await fetch('/api/runs/' + runId + '/like', {
        method: like ? 'POST' : 'DELETE',
        headers: { 'X-CSRFToken': document.querySelector('meta[name="csrf-token"]').getAttribute('content') }
      });
      var res = await resp.json();
      if (!resp.ok) throw new Error(res.error || ('HTTP ' + resp.status));
      run.liked = res.liked;
      run.like_count = res.like_count;
      document.querySelectorAll('[data-like-run="' + runId + '"]').forEach(function (btn) {
        btn.classList.toggle('liked', run.liked);
        btn.setAttribute('aria-pressed', String(!!run.liked));
        btn.innerHTML = cheerLabel(run);
      });
    } catch (err) {
      console.error('Like failed', err);
    } finally {
      likeBtn.disabled = false;
    }
  }
});

// Runs tab: tap a run's ❤️ count to see who liked it
var likersRunId = null;
document.addEventListener('click', function (e) {
  var btn = e.target.closest('[data-likers-run]');
  if (!btn) return;
  e.preventDefault();
  e.stopPropagation();
  likersRunId = btn.dataset.likersRun;
  bootstrap.Modal.getOrCreateInstance(document.getElementById('likersModal')).show();
}, true);  // capture: the buttons stop propagation so the run card doesn't toggle

document.getElementById('likersModal').addEventListener('show.bs.modal', async function () {
  var list = document.getElementById('likersModalList');
  var subtitle = document.getElementById('likersModalSubtitle');
  if (!likersRunId) return;  // reopened after viewing a profile: keep the list as it was
  var runId = likersRunId;
  likersRunId = null;
  list.innerHTML = '<div class="cm-empty">Loading…</div>';
  subtitle.textContent = '';
  try {
    var resp = await fetch('/api/runs/' + encodeURIComponent(runId) + '/likers');
    if (!resp.ok) throw new Error('HTTP ' + resp.status);
    var data = await resp.json();
    subtitle.textContent = cheerCount(data.like_count);
    list.innerHTML = data.likers.length ? data.likers.map(function (p) {
      return '<div class="cm-item">' + cmAvatar(p) +
        '<div class="cm-body"><div class="rk-namerow"><a href="/u/' + encodeURIComponent(p.username) + '" class="cm-name lb-profile-link">' +
          cmEsc(p.is_self ? 'You' : p.display_name) + '</a>' +
          rankChipHtml(p.rank, true) + '</div>' +
          '<div class="cm-ago">@' + cmEsc(p.username) + ' · cheered ' + cmAgo(p.minutes_ago) + '</div></div>' +
        cmFollowBtn(p) + '</div>';
    }).join('') : '<div class="cm-empty">No cheers yet.<br>Runs show up in the Runners Feed for 24 hours.</div>';
  } catch (err) {
    console.error('Likers failed', err);
    list.innerHTML = '<div class="cm-empty">Couldn\'t load cheers right now.</div>';
  }
});

document.getElementById('runnersModal').addEventListener('show.bs.modal', async function () {
  var list = document.getElementById('runnersModalList');
  list.innerHTML = '<div class="cm-empty">Loading runners…</div>';
  try {
    var resp = await fetch('/api/social/runners');
    if (!resp.ok) throw new Error('HTTP ' + resp.status);
    var runners = (await resp.json()).runners;
    list.innerHTML = runners.length ? runners.map(function (p) {
      return '<div class="cm-item">' + cmAvatar(p) +
        '<div class="cm-body"><div class="rk-namerow"><a href="/u/' + encodeURIComponent(p.username) + '" class="cm-name lb-profile-link">' +
          cmEsc(p.display_name) + '</a>' +
          rankChipHtml(p.rank, true) + '</div>' +
          '<div class="cm-ago">@' + cmEsc(p.username) + ' · ' + p.recent_km + ' km in 30 days</div></div>' +
        cmFollowBtn(p) + '</div>';
    }).join('') : '<div class="cm-empty">No other runners yet.</div>';
  } catch (err) {
    console.error('Runners list failed', err);
    list.innerHTML = '<div class="cm-empty">Couldn\'t load runners right now.</div>';
  }
});

document.addEventListener('DOMContentLoaded', loadCommunity);

// ── Goals & Progress: this month's target and last month's total ──
async function loadMonthProgress() {
  var now = new Date();
  try {
    var resp = await fetch('/api/monthly-progress?year=' + now.getFullYear() + '&month=' + (now.getMonth() + 1));
    if (resp.ok) {
      var m = await resp.json();
      if (m.target_km) {
        var pct = Math.min(100, Math.round((m.total_distance / m.target_km) * 100));
        document.getElementById('monthGoalBar').style.width = pct + '%';
        document.getElementById('monthGoalText').textContent = m.total_distance + ' / ' + m.target_km + ' km monthly goal';
        document.getElementById('monthGoalPercent').textContent = pct + '%';
        document.getElementById('monthGoalProgress').style.display = '';
      }
    }
  } catch (err) {
    console.error('Monthly progress failed', err);
  }
  try {
    var cmpResp = await fetch('/api/analytics/monthly-comparison');
    if (cmpResp.ok) {
      var c = await cmpResp.json();
      if (c.last_month_name) {
        document.getElementById('monthCompareText').textContent =
          c.last_month_name + ': ' + Number(c.last_total || 0).toFixed(1) + ' km in total';
      }
    }
  } catch (err) {
    console.error('Monthly comparison failed', err);
  }
}
document.addEventListener('DOMContentLoaded', loadMonthProgress);
