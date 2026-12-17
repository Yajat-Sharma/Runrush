/**
 * live_run_tracker.js — Live GPS Run Tracker & Trail Mapping for RunRush
 * Uses navigator.geolocation + Leaflet.js (OpenStreetMap) for route mapping.
 * Visualizes the route as an athletic running trail with start/finish badges,
 * kilometer splits, an interactive post-run review drawer, and shareable trail
 * cards in custom map shapes: Thumb, Heart, Square, and Oval.
 */

(function () {
  'use strict';

  // ─── State ───────────────────────────────────────────────────────────────
  let watchId = null;
  let timerInterval = null;
  let startTime = null;
  let pausedAt = null;
  let totalPausedMs = 0;
  let isPaused = false;
  let isRunning = false;
  let isSimulating = false;
  let wasDemoRun = false;
  let simInterval = null;
  let routePoints = [];   // [{lat, lng, ts}]
  let totalDistanceKm = 0;
  let leafletMap = null;
  let routeGlowPolyline = null;
  let routePolyline = null;
  let currentMarker = null;
  let startMarker = null;
  let finishMarker = null;
  let splitMarkers = [];
  let fastestPolyline = null;   // red overlay on the fastest kilometre (review map)
  let mapInitialised = false;
  let wakeLock = null;
  let userPannedAway = false;
  let hasGpsFix = false;
  let preGpsWatchId = null;

  // Live GPS Run Splits V1 State
  let runSplits = []; // [{ km, distanceKm, durationMs, paceMinPerKm, paceStr, durationStr, activeElapsedMs, isPartial, isFastest }]
  let lastCompletedKm = 0;
  let lastSplitElapsedMs = 0;
  let lastSplitDistanceKm = 0;
  let splitToastTimeout = null;

  // Voice Coach In-Ear Audio Cues State
  let voiceCoachEnabled = true;
  try {
    const storedVoicePref = localStorage.getItem('runrush_voice_coach');
    if (storedVoicePref !== null) {
      voiceCoachEnabled = storedVoicePref === '1' || storedVoicePref === 'true';
    }
  } catch (e) {}
  let selectedSpeechVoice = null;

  // Web Bluetooth Heart Rate Monitor (BLE) State
  let bleDevice = null;
  let bleServer = null;
  let bleHrCharacteristic = null;
  let bleConnected = false;
  let currentHeartRate = null;
  let hrSamples = [];
  let maxHeartRateRecorded = 0;
  let hrZoneSeconds = { 1: 0, 2: 0, 3: 0, 4: 0, 5: 0 };
  let lastHrSecondTs = null;
  let lastAnnouncedHrZone = null;
  let userMaxHr = 190; // Default athlete Max HR formula: 220 - age

  // Trail Share & Transparent Sticker State
  let trailShareData = null;
  let selectedTrailShape = 'thumb'; // 'thumb' | 'heart' | 'square' | 'oval'
  let selectedTrailFormat = 'story'; // 'story' (9:16) | 'post' (4:5)
  let selectedTrailMode = 'card'; // 'card' | 'transparent' | 'creative'
  let stickerTrailColor = 'white'; // 'white' | 'green'
  let stickerPrivacyFilter = false; // conceal start & finish portions of real route
  let stickerShowBranding = true;
  let stickerShowDate = true;
  let stickerShowStats = true;
  let stickerShowCalories = false;
  let stickerShowMarkers = true;

  // Live Safety Beacon State
  let beaconToken = null;
  let beaconShareUrl = '';
  let isBeaconActive = false;
  let lastBeaconPingMs = 0;
  let beaconPingCount = 0;
  let beaconAutoEnable = false;
  let cachedBattery = null;

  // ─── DOM helper ──────────────────────────────────────────────────────────
  const $ = id => document.getElementById(id);

  function csrfToken() {
    return document.querySelector('meta[name="csrf-token"]')?.getAttribute('content') || '';
  }

  // ─── Haptic Feedback Helper (Athletic Touch Micro-Interactions) ───────────
  function triggerHaptic(pattern = 25) {
    try {
      if (typeof navigator !== 'undefined' && 'vibrate' in navigator) {
        navigator.vibrate(pattern);
      }
    } catch (_) {
      // Gracefully no-op on platforms/browsers without vibration support
    }
  }
  window.triggerHaptic = triggerHaptic;

  // ─── Screen Wake Lock (keeps phone screen on while running) ──────────────
  async function requestWakeLock() {
    if (!('wakeLock' in navigator) || !navigator.wakeLock) return;
    try {
      if (wakeLock !== null) return;
      wakeLock = await navigator.wakeLock.request('screen');
      const badge = $('lrtWakeLockBadge');
      if (badge) badge.style.display = '';
      wakeLock.addEventListener('release', () => {
        wakeLock = null;
        if (badge) badge.style.display = 'none';
      });
    } catch (_) {
      // Fail silently if unsupported, denied, or battery saver is active
      wakeLock = null;
      const badge = $('lrtWakeLockBadge');
      if (badge) badge.style.display = 'none';
    }
  }

  function releaseWakeLock() {
    if (!wakeLock) {
      const badge = $('lrtWakeLockBadge');
      if (badge) badge.style.display = 'none';
      return;
    }
    try {
      wakeLock.release().catch(() => {}).finally(() => {
        wakeLock = null;
        const badge = $('lrtWakeLockBadge');
        if (badge) badge.style.display = 'none';
      });
    } catch (_) {
      wakeLock = null;
      const badge = $('lrtWakeLockBadge');
      if (badge) badge.style.display = 'none';
    }
  }

  document.addEventListener('visibilitychange', () => {
    if (document.visibilityState === 'visible' && (isRunning || isSimulating) && !isPaused) {
      requestWakeLock();
    }
  });

  // ─── Haversine Distance ───────────────────────────────────────────────────
  function haversineKm(lat1, lng1, lat2, lng2) {
    const R = 6371;
    const dLat = (lat2 - lat1) * Math.PI / 180;
    const dLng = (lng2 - lng1) * Math.PI / 180;
    const a = Math.sin(dLat / 2) ** 2 +
      Math.cos(lat1 * Math.PI / 180) * Math.cos(lat2 * Math.PI / 180) *
      Math.sin(dLng / 2) ** 2;
    return R * 2 * Math.atan2(Math.sqrt(a), Math.sqrt(1 - a));
  }

  // Calculate KM split milestones along a point list
  function getKmSplitPoints(points) {
    if (!points || points.length < 2) return [];
    const splits = [];
    let cumDist = 0;
    let nextKm = 1.0;

    for (let i = 1; i < points.length; i++) {
      const d = haversineKm(points[i - 1].lat, points[i - 1].lng, points[i].lat, points[i].lng);
      const prevDist = cumDist;
      cumDist += d;

      while (cumDist >= nextKm) {
        const segDist = cumDist - prevDist;
        const frac = segDist > 0 ? (nextKm - prevDist) / segDist : 0;
        const lat = points[i - 1].lat + frac * (points[i].lat - points[i - 1].lat);
        const lng = points[i - 1].lng + frac * (points[i].lng - points[i - 1].lng);
        splits.push({ km: nextKm, lat, lng });
        nextKm += 1.0;
      }
    }
    return splits;
  }

  // Split a route into consecutive runs tagged 'base' or 'fast', where 'fast'
  // covers the stretch between startKm and endKm measured along the route.
  // Boundary points are interpolated so the runs join without gaps.
  function splitRouteByFastest(points, startKm, endKm) {
    if (!points || points.length < 2) return [];
    if (startKm == null || endKm == null || endKm <= startKm) {
      return [{ type: 'base', pts: points.map(p => ({ lat: p.lat, lng: p.lng })) }];
    }
    const runs = [];
    let cur = null;
    let cum = 0;
    const add = (type, a, b) => {
      if (!cur || cur.type !== type) {
        cur = { type, pts: [a] };
        runs.push(cur);
      }
      cur.pts.push(b);
    };
    for (let i = 1; i < points.length; i++) {
      const a = points[i - 1];
      const b = points[i];
      const d = haversineKm(a.lat, a.lng, b.lat, b.lng);
      const s0 = cum;
      const e0 = cum + d;
      const cuts = [s0];
      if (startKm > s0 && startKm < e0) cuts.push(startKm);
      if (endKm > s0 && endKm < e0) cuts.push(endKm);
      cuts.push(e0);
      const at = c => {
        const t = d > 0 ? (c - s0) / d : 0;
        return { lat: a.lat + t * (b.lat - a.lat), lng: a.lng + t * (b.lng - a.lng) };
      };
      for (let j = 0; j < cuts.length - 1; j++) {
        const mid = (cuts[j] + cuts[j + 1]) / 2;
        const type = (mid >= startKm && mid <= endKm) ? 'fast' : 'base';
        add(type, at(cuts[j]), at(cuts[j + 1]));
      }
      cum = e0;
    }
    return runs;
  }

  // Where along the run (km from the start) the fastest split sits.
  // Needs at least two splits; a single split has nothing to be faster than.
  function fastestRangeFromSplits(splits) {
    if (!splits || splits.length < 2) return null;
    let start = 0;
    for (const s of splits) {
      const dist = s.distKm > 0 ? s.distKm : 1;
      if (s.isFastest) return { startKm: start, endKm: start + dist };
      start += dist;
    }
    return null;
  }

  // ─── Format helpers ───────────────────────────────────────────────────────
  function fmtDuration(ms) {
    const totalSec = Math.floor(Math.max(0, ms) / 1000);
    const h = Math.floor(totalSec / 3600);
    const m = Math.floor((totalSec % 3600) / 60);
    const s = totalSec % 60;
    if (h > 0) return `${h}:${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`;
    return `${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`;
  }

  function fmtPace(distKm, ms) {
    if (distKm < 0.01) return '--:--';
    const minPerKm = ms / 60000 / distKm;
    const m = Math.floor(minPerKm);
    const s = Math.round((minPerKm - m) * 60);
    return `${m}:${String(s).padStart(2, '0')}`;
  }

  function elapsedMs() {
    if (!startTime) return 0;
    const now = isPaused ? pausedAt : Date.now();
    return now - startTime - totalPausedMs;
  }

  // ─── Live Safety Beacon (Real-Time Location Sharing) ─────────────────────
  async function initBatteryTracking() {
    try {
      if (typeof navigator !== 'undefined' && 'getBattery' in navigator) {
        const battery = await navigator.getBattery();
        cachedBattery = {
          level: Math.round(battery.level * 100),
          charging: battery.charging
        };
        battery.addEventListener('levelchange', () => {
          if (cachedBattery) cachedBattery.level = Math.round(battery.level * 100);
        });
        battery.addEventListener('chargingchange', () => {
          if (cachedBattery) cachedBattery.charging = battery.charging;
        });
      }
    } catch (_) {
      cachedBattery = null;
    }
  }

  async function loadSafetySettings() {
    try {
      const resp = await fetch('/settings/safety', {
        headers: { 'Accept': 'application/json' }
      });
      if (resp.ok) {
        const data = await resp.json();
        beaconAutoEnable = Boolean(data.auto_enable);
        const nameInput = $('lrtBeaconEmergencyName');
        const phoneInput = $('lrtBeaconEmergencyPhone');
        if (nameInput && !nameInput.value && data.emergency_name) {
          nameInput.value = data.emergency_name;
        }
        if (phoneInput && !phoneInput.value && data.emergency_phone) {
          phoneInput.value = data.emergency_phone;
        }
      }
    } catch (_) {}

    // Check if user already has an active beacon session
    try {
      const activeResp = await fetch('/api/beacon/active');
      if (activeResp.ok) {
        const activeData = await activeResp.json();
        if (activeData.active && activeData.beacon) {
          beaconToken = activeData.beacon.token;
          beaconShareUrl = activeData.beacon.share_url || (`${window.location.origin}/live/${beaconToken}`);
          isBeaconActive = true;
          updateBeaconUI();
        }
      }
    } catch (_) {}
  }

  function updateBeaconUI() {
    const btn = $('lrtBeaconBtn');
    const dot = $('lrtBeaconDot');
    const text = $('lrtBeaconText');
    const activeBox = $('lrtBeaconActiveBox');
    const inactiveBox = $('lrtBeaconInactiveBox');
    const shareInput = $('lrtBeaconShareInput');
    const waBtn = $('lrtBeaconWhatsAppBtn');
    const pingCountEl = $('lrtBeaconPingCount');

    if (isBeaconActive && beaconToken) {
      if (btn) {
        btn.setAttribute('aria-pressed', 'true');
        btn.classList.add('is-active');
        btn.style.borderColor = 'rgba(34, 197, 94, 0.6)';
        btn.style.background = 'rgba(34, 197, 94, 0.15)';
      }
      if (dot) dot.style.display = 'inline-block';
      if (text) text.textContent = 'Live Beacon';
      if (activeBox) activeBox.style.display = 'block';
      if (inactiveBox) inactiveBox.style.display = 'none';
      if (shareInput) shareInput.value = beaconShareUrl;
      if (pingCountEl) {
        pingCountEl.textContent = `${beaconPingCount} ${beaconPingCount === 1 ? 'ping' : 'pings'} transmitted`;
      }
      if (waBtn) {
        const waMsg = encodeURIComponent(
          `🏃 Track my live run safely on RunRush: ${beaconShareUrl}\nIncludes live GPS location, battery level, and emergency shortcut.`
        );
        waBtn.href = `https://wa.me/?text=${waMsg}`;
      }
    } else {
      if (btn) {
        btn.setAttribute('aria-pressed', 'false');
        btn.classList.remove('is-active');
        btn.style.borderColor = '';
        btn.style.background = '';
      }
      if (dot) dot.style.display = 'none';
      if (text) text.textContent = 'Beacon';
      if (activeBox) activeBox.style.display = 'none';
      if (inactiveBox) inactiveBox.style.display = 'block';
    }
  }

  function toggleSafetyBeacon() {
    const panel = $('lrtBeaconPanel');
    if (!panel) return;
    if (panel.style.display === 'none' || !panel.style.display) {
      panel.style.display = 'block';
    } else {
      panel.style.display = 'none';
    }
  }
  window.toggleSafetyBeacon = toggleSafetyBeacon;

  function closeSafetyBeaconPanel() {
    const panel = $('lrtBeaconPanel');
    if (panel) panel.style.display = 'none';
  }
  window.closeSafetyBeaconPanel = closeSafetyBeaconPanel;

  async function startSafetyBeacon() {
    const startBtn = document.querySelector('[data-action="startSafetyBeacon"]');
    if (startBtn) startBtn.disabled = true;
    try {
      const emName = $('lrtBeaconEmergencyName')?.value?.trim() || '';
      const emPhone = $('lrtBeaconEmergencyPhone')?.value?.trim() || '';

      const resp = await fetch('/api/beacon/create', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'X-CSRFToken': csrfToken()
        },
        body: JSON.stringify({
          emergency_name: emName,
          emergency_phone: emPhone
        })
      });

      if (!resp.ok) {
        const err = await resp.json().catch(() => ({}));
        showToast(err.error || 'Failed to create safety beacon');
        return;
      }

      const data = await resp.json();
      if (data.success && data.beacon) {
        beaconToken = data.beacon.token;
        beaconShareUrl = data.beacon.share_url || (`${window.location.origin}/live/${beaconToken}`);
        isBeaconActive = true;
        beaconPingCount = 0;
        updateBeaconUI();
        triggerHaptic([30, 30]);
        showToast('🛡️ Live Safety Beacon activated!');

        // If we have an existing location fix, immediately send initial ping
        if (routePoints.length > 0) {
          const lastPt = routePoints[routePoints.length - 1];
          pingBeacon(lastPt.lat, lastPt.lng, 5);
        } else if (leafletMap && leafletMap.getCenter()) {
          const c = leafletMap.getCenter();
          pingBeacon(c.lat, c.lng, 10);
        }
      }
    } catch (e) {
      console.error('[LiveRun] Beacon create error:', e);
      showToast('Could not activate Safety Beacon');
    } finally {
      if (startBtn) startBtn.disabled = false;
    }
  }
  window.startSafetyBeacon = startSafetyBeacon;

  async function stopSafetyBeacon() {
    if (!beaconToken) {
      isBeaconActive = false;
      updateBeaconUI();
      return;
    }
    try {
      await fetch(`/api/beacon/${beaconToken}/cancel`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'X-CSRFToken': csrfToken()
        }
      });
    } catch (_) {}
    beaconToken = null;
    beaconShareUrl = '';
    isBeaconActive = false;
    updateBeaconUI();
    showToast('Live Safety Beacon stopped');
  }
  window.stopSafetyBeacon = stopSafetyBeacon;

  function copyBeaconLink() {
    if (!beaconShareUrl) return;
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(beaconShareUrl).then(() => {
        showToast('📋 Live beacon link copied to clipboard!');
        triggerHaptic(20);
      }).catch(() => {
        const input = $('lrtBeaconShareInput');
        if (input) {
          input.select();
          document.execCommand('copy');
          showToast('📋 Link copied!');
        }
      });
    } else {
      const input = $('lrtBeaconShareInput');
      if (input) {
        input.select();
        document.execCommand('copy');
        showToast('📋 Link copied!');
      }
    }
  }
  window.copyBeaconLink = copyBeaconLink;

  async function pingBeacon(lat, lng, accuracy) {
    if (!isBeaconActive || !beaconToken) return;
    const now = Date.now();
    // Throttle to at least 4.5 seconds between pings
    if (now - lastBeaconPingMs < 4500) return;
    lastBeaconPingMs = now;

    const ms = elapsedMs();
    const elapsedSec = Math.floor(ms / 1000);
    const pace = fmtPace(totalDistanceKm, ms);
    let speedKmh = null;
    if (ms > 3000 && totalDistanceKm > 0) {
      speedKmh = Math.round((totalDistanceKm / (ms / 3600000)) * 10) / 10;
    }

    const payload = {
      lat: lat,
      lng: lng,
      accuracy: accuracy || null,
      speed_kmh: speedKmh,
      pace: pace,
      distance_km: Math.round(totalDistanceKm * 100) / 100,
      elapsed_seconds: elapsedSec,
      battery_level: cachedBattery ? cachedBattery.level : null,
      battery_charging: cachedBattery ? (cachedBattery.charging ? 1 : 0) : null,
      status: isPaused ? 'paused' : 'active'
    };

    try {
      const resp = await fetch(`/api/beacon/${beaconToken}/ping`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
        keepalive: true
      });
      if (resp.ok) {
        beaconPingCount++;
        const pingCountEl = $('lrtBeaconPingCount');
        if (pingCountEl) {
          pingCountEl.textContent = `${beaconPingCount} ${beaconPingCount === 1 ? 'ping' : 'pings'} transmitted`;
        }
      }
    } catch (_) {}
  }

  async function finishBeaconRun() {
    if (!isBeaconActive || !beaconToken) return;
    const ms = elapsedMs();
    const elapsedSec = Math.floor(ms / 1000);
    const payload = {
      distance_km: Math.round(totalDistanceKm * 100) / 100,
      elapsed_seconds: elapsedSec
    };
    try {
      const url = `/api/beacon/${beaconToken}/finish`;
      const blob = new Blob([JSON.stringify(payload)], { type: 'application/json' });
      if (navigator.sendBeacon) {
        navigator.sendBeacon(url, blob);
      } else {
        await fetch(url, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(payload),
          keepalive: true
        });
      }
    } catch (_) {}
    isBeaconActive = false;
    updateBeaconUI();
  }

  // ─── Live Voice Coach (In-Ear Audio Cues) Engine ─────────────────────────
  function formatDurationForSpeech(ms) {
    const totalSec = Math.floor(Math.max(0, ms) / 1000);
    const h = Math.floor(totalSec / 3600);
    const m = Math.floor((totalSec % 3600) / 60);
    const s = totalSec % 60;

    const parts = [];
    if (h > 0) parts.push(`${h} hour${h > 1 ? 's' : ''}`);
    if (m > 0) parts.push(`${m} minute${m > 1 ? 's' : ''}`);
    if (s > 0 || parts.length === 0) parts.push(`${s} second${s !== 1 ? 's' : ''}`);
    return parts.join(' ');
  }

  function formatPaceForSpeech(distKm, ms) {
    if (distKm < 0.01) return 'unknown pace';
    const minPerKm = ms / 60000 / distKm;
    const m = Math.floor(minPerKm);
    const s = Math.round((minPerKm - m) * 60);
    if (s === 0) return `${m} minutes per kilometre`;
    return `${m} ${s < 10 ? '0' + s : s} per kilometre`;
  }

  function getSplitMotivationalCheer(split, isFastestSoFar) {
    if (isFastestSoFar) {
      const fastCheers = [
        "That's your fastest kilometre yet! You're flying!",
        "New fastest split! Phenomenal pace!",
        "Speed alert! Fastest split of the run!",
        "You're on fire today! Keep this momentum!"
      ];
      return fastCheers[split.km % fastCheers.length];
    }
    const regularCheers = [
      "Strong and steady! Keep this rhythm!",
      "Looking great, runner! Stay smooth!",
      "Your Pace Pet is hyped! Keep charging!",
      "Great rhythm! Breathe easy and push forward!",
      "Every kilometre makes you stronger!",
      "Crushing it! Stay focused on your stride!"
    ];
    return regularCheers[split.km % regularCheers.length];
  }

  function initSpeechSynthesis() {
    if (!('speechSynthesis' in window)) return;
    const pickVoice = () => {
      const voices = window.speechSynthesis.getVoices();
      if (!voices || voices.length === 0) return;
      selectedSpeechVoice = voices.find(v => (v.name.includes('Natural') || v.name.includes('Google') || v.name.includes('Samantha') || v.name.includes('Daniel') || v.name.includes('Karen')) && (v.lang.startsWith('en')))
        || voices.find(v => v.lang.startsWith('en'))
        || voices[0];
    };
    pickVoice();
    if (window.speechSynthesis.onvoiceschanged !== undefined) {
      window.speechSynthesis.onvoiceschanged = pickVoice;
    }
  }

  function speakVoiceCoach(text, cancelExisting = false) {
    if (!voiceCoachEnabled) return;
    if (!('speechSynthesis' in window)) return;
    try {
      if (cancelExisting || window.speechSynthesis.speaking) {
        window.speechSynthesis.cancel();
      }
      const utterance = new SpeechSynthesisUtterance(text);
      if (selectedSpeechVoice) utterance.voice = selectedSpeechVoice;
      utterance.rate = 1.05;
      utterance.pitch = 1.0;
      utterance.volume = 1.0;
      window.speechSynthesis.speak(utterance);
    } catch (err) {
      console.warn('[VoiceCoach] Speech error:', err);
    }
  }

  function speakSplitAnnouncement(split) {
    if (!voiceCoachEnabled) return;
    const previousSplits = runSplits.filter(s => s.km < split.km && s.paceMinPerKm > 0);
    const isFastestSoFar = previousSplits.length > 0 && previousSplits.every(s => split.paceMinPerKm < s.paceMinPerKm);

    const durWords = formatDurationForSpeech(split.durationMs);
    const paceWords = formatPaceForSpeech(split.distanceKm, split.durationMs);
    const cheer = getSplitMotivationalCheer(split, isFastestSoFar);

    let hrPhrase = '';
    if (split.avgHr) {
      hrPhrase = ` Average heart rate ${split.avgHr} beats per minute.`;
    } else if (currentHeartRate) {
      hrPhrase = ` Heart rate ${currentHeartRate} beats per minute.`;
    }

    const speechText = `Kilometre ${split.km} complete! Split time ${durWords}. Pace ${paceWords}.${hrPhrase} ${cheer}`;
    speakVoiceCoach(speechText, true);
  }

  window.toggleVoiceCoach = function () {
    voiceCoachEnabled = !voiceCoachEnabled;
    try {
      localStorage.setItem('runrush_voice_coach', voiceCoachEnabled ? '1' : '0');
    } catch (e) {}
    updateVoiceCoachUI();
    if (voiceCoachEnabled) {
      speakVoiceCoach('Voice Coach enabled. In-ear split announcements active.');
      showToast('🔊 Voice Coach enabled');
    } else {
      if ('speechSynthesis' in window) window.speechSynthesis.cancel();
      showToast('🔇 Voice Coach muted');
    }
  };

  function updateVoiceCoachUI() {
    const btn = $('lrtVoiceCoachBtn');
    const icon = $('lrtVoiceCoachIcon');
    const text = $('lrtVoiceCoachText');
    if (!btn) return;
    btn.setAttribute('aria-pressed', voiceCoachEnabled ? 'true' : 'false');
    if (voiceCoachEnabled) {
      btn.classList.add('is-active', 'active');
      if (icon) icon.className = 'fa-solid fa-microphone lrt-chip-icon';
      if (text) text.textContent = 'Voice';
      btn.title = 'Voice Coach ON (audio split cues active)';
    } else {
      btn.classList.remove('is-active', 'active');
      if (icon) icon.className = 'fa-solid fa-microphone-slash lrt-chip-icon';
      if (text) text.textContent = 'Voice';
      btn.title = 'Voice Coach Muted (tap to enable)';
    }
  }

  window.getVoiceCoachState = function () {
    return {
      enabled: voiceCoachEnabled,
      hasSpeechSynthesis: ('speechSynthesis' in window)
    };
  };

  // ─── Web Bluetooth Heart Rate Monitor (BLE) ──────────────────────────────
  function isWebBluetoothSupported() {
    return typeof navigator !== 'undefined' && 'bluetooth' in navigator && typeof navigator.bluetooth.requestDevice === 'function';
  }

  function getHeartRateZone(bpm) {
    if (!bpm || bpm <= 0) return { zone: 0, name: 'Inactive', shortName: 'Z0 Inactive', color: '#9ca3af' };
    const pct = (bpm / userMaxHr) * 100;
    if (pct < 60) return { zone: 1, name: 'Zone 1 (Recovery)', shortName: 'Z1 Recovery', color: '#60a5fa' };
    if (pct < 70) return { zone: 2, name: 'Zone 2 (Aerobic)', shortName: 'Z2 Aerobic', color: '#10b981' };
    if (pct < 80) return { zone: 3, name: 'Zone 3 (Tempo)', shortName: 'Z3 Tempo', color: '#f59e0b' };
    if (pct < 90) return { zone: 4, name: 'Zone 4 (Threshold)', shortName: 'Z4 Threshold', color: '#fb923c' };
    return { zone: 5, name: 'Zone 5 (VO2 Max)', shortName: 'Z5 Max', color: '#f87171' };
  }

  function parseHeartRateMeasurement(dataView) {
    // Bluetooth SIG GATT 0x2A37 specification
    const flags = dataView.getUint8(0);
    const is16Bit = (flags & 0x01) !== 0;
    let bpm;
    if (is16Bit) {
      bpm = dataView.getUint16(1, /* littleEndian = */ true);
    } else {
      bpm = dataView.getUint8(1);
    }
    return bpm;
  }

  function updateBleHrmUI() {
    const btn = $('lrtBleHrmBtn');
    const icon = $('lrtBleHrmIcon');
    const text = $('lrtBleHrmText');
    const hrCol = $('lrtHrStatCol');
    const avgPaceCol = $('lrtAvgPaceStatCol');
    if (!btn) return;

    if (!isWebBluetoothSupported()) {
      btn.title = 'Web Bluetooth not supported in this browser (Use Chrome or Edge on Android / Desktop)';
      if (text) text.innerHTML = 'HRM <span id="lrtBleHrmVal">--</span>';
      btn.setAttribute('aria-pressed', 'false');
      btn.classList.remove('is-active', 'active');
      btn.classList.add('opacity-50');
      if (hrCol && !isSimulating) hrCol.style.display = 'none';
      if (avgPaceCol) avgPaceCol.style.display = 'flex';
      return;
    }

    if (bleConnected && bleDevice) {
      btn.setAttribute('aria-pressed', 'true');
      btn.classList.add('is-active', 'active');
      if (icon) icon.className = 'fa-regular fa-heart lrt-chip-icon';
      const devName = bleDevice.name || 'HRM';
      if (text) text.innerHTML = currentHeartRate ? `HRM <span id="lrtBleHrmVal">${currentHeartRate}</span>` : `HRM <span id="lrtBleHrmVal">${devName.slice(0, 8)}</span>`;
      btn.title = `Connected to ${devName} — tap to disconnect`;
      if (hrCol) hrCol.style.display = 'flex';
      if (avgPaceCol) avgPaceCol.style.display = 'none';
    } else {
      btn.setAttribute('aria-pressed', 'false');
      btn.classList.remove('is-active', 'active');
      if (icon) icon.className = 'fa-regular fa-heart lrt-chip-icon';
      if (text) text.innerHTML = 'HRM <span id="lrtBleHrmVal">--</span>';
      btn.title = 'Connect Bluetooth Heart Rate Monitor (Polar, Garmin, CooSpo, Apple Watch)';
      if (hrCol && !isSimulating) hrCol.style.display = 'none';
      if (avgPaceCol) avgPaceCol.style.display = 'flex';
    }
  }

  function handleHeartRateReading(bpm) {
    if (!bpm || bpm <= 0 || bpm > 250) return;
    currentHeartRate = bpm;
    const zone = getHeartRateZone(bpm);

    // Live HUD updates
    const hrValEl = $('lrtHeartRate');
    const hrZoneEl = $('lrtHrZoneLabel');
    const hrCol = $('lrtHrStatCol');
    const avgPaceCol = $('lrtAvgPaceStatCol');
    const heartIcon = $('lrtHeartPulseIcon');

    if (hrCol) hrCol.style.display = 'flex';
    if (avgPaceCol) avgPaceCol.style.display = 'none';
    if (hrValEl) {
      hrValEl.textContent = bpm;
      hrValEl.style.color = zone.color;
    }
    if (hrZoneEl) {
      hrZoneEl.textContent = `${bpm} BPM • ${zone.shortName}`;
      hrZoneEl.style.color = zone.color;
    }

    // Dynamic heart pulse scale on reading
    if (heartIcon) {
      heartIcon.style.transform = 'scale(1.35)';
      setTimeout(() => { if (heartIcon) heartIcon.style.transform = 'scale(1)'; }, 140);
    }

    // Update top bar button with current BPM
    const text = $('lrtBleHrmText');
    if (text && bleConnected) text.innerHTML = `HRM <span id="lrtBleHrmVal">${bpm}</span>`;

    // If active run or simulation is ongoing, collect stats
    if (isRunning || isSimulating) {
      hrSamples.push(bpm);
      if (bpm > maxHeartRateRecorded) maxHeartRateRecorded = bpm;

      // Track time in zone (supports fractional seconds for smooth sub-second updates)
      const nowTs = Date.now();
      if (lastHrSecondTs) {
        const deltaSec = Math.min(3, (nowTs - lastHrSecondTs) / 1000);
        if (deltaSec > 0 && zone.zone >= 1 && zone.zone <= 5) {
          hrZoneSeconds[zone.zone] += deltaSec;
        }
      }
      lastHrSecondTs = nowTs;

      // Voice Coach alert on first crossing into Zone 5 (High Intensity)
      if (zone.zone === 5 && lastAnnouncedHrZone !== 5 && voiceCoachEnabled) {
        lastAnnouncedHrZone = 5;
        speakVoiceCoach(`High effort alert. Heart rate is ${bpm} beats per minute in Zone 5 maximum intensity.`);
      }
    }
  }

  function onBleDisconnected() {
    bleConnected = false;
    currentHeartRate = null;
    updateBleHrmUI();
    showToast('📡 Bluetooth Heart Rate Monitor disconnected');
    speakVoiceCoach('Heart rate monitor disconnected.');
    triggerHaptic([30, 50]);
  }

  window.toggleBleHeartRate = async function () {
    if (!isWebBluetoothSupported()) {
      alert('Web Bluetooth is not supported on this browser.\n\nTo pair Bluetooth Heart Rate Monitors, open RunRush in Google Chrome or Microsoft Edge on Android, Windows, Mac, or ChromeOS.');
      return;
    }

    // If already connected, prompt to disconnect
    if (bleConnected && bleDevice) {
      if (confirm(`Disconnect from ${bleDevice.name || 'Heart Rate Monitor'}?`)) {
        try {
          if (bleDevice.gatt && bleDevice.gatt.connected) {
            bleDevice.gatt.disconnect();
          }
        } catch (e) {}
        onBleDisconnected();
      }
      return;
    }

    try {
      showToast('🔍 Scanning for Bluetooth Heart Rate Monitors…');
      triggerHaptic(20);

      // Bluetooth SIG Standard Heart Rate Service (0x180D)
      const device = await navigator.bluetooth.requestDevice({
        filters: [{ services: ['heart_rate'] }],
        optionalServices: ['battery_service']
      });

      if (!device) return;

      device.addEventListener('gattserverdisconnected', onBleDisconnected);
      bleDevice = device;

      const server = await device.gatt.connect();
      bleServer = server;

      const service = await server.getPrimaryService('heart_rate');
      const characteristic = await service.getCharacteristic('heart_rate_measurement');
      bleHrCharacteristic = characteristic;

      await characteristic.startNotifications();
      characteristic.addEventListener('characteristicvaluechanged', (event) => {
        const bpm = parseHeartRateMeasurement(event.target.value);
        handleHeartRateReading(bpm);
      });

      bleConnected = true;
      updateBleHrmUI();
      triggerHaptic([30, 40, 30]);
      showToast(`❤️ Connected to ${device.name || 'Heart Rate Monitor'}!`);
      speakVoiceCoach(`Heart rate monitor ${device.name || ''} connected.`);
    } catch (err) {
      if (err.name === 'NotFoundError') {
        // User cancelled pairing dialog
        return;
      }
      console.warn('[BLE HRM] Connection error:', err);
      showToast(`⚠️ Bluetooth connection failed: ${err.message || err}`);
    }
  };

  window.getHeartRateState = function () {
    return {
      supported: isWebBluetoothSupported(),
      connected: bleConnected,
      currentHeartRate: currentHeartRate,
      deviceName: bleDevice ? bleDevice.name : null,
      maxRecorded: maxHeartRateRecorded,
      sampleCount: hrSamples.length,
      zoneSeconds: Object.assign({}, hrZoneSeconds)
    };
  };

  // ─── Live GPS Run Splits V1 Helpers ─────────────────────────────────────────
  window.dismissSplitToast = function () {
    const toast = $('lrtSplitToast');
    if (toast) toast.style.display = 'none';
    if (splitToastTimeout) {
      clearTimeout(splitToastTimeout);
      splitToastTimeout = null;
    }
  };

  function showLiveSplitNotification(split) {
    if (!split) return;
    const toast = $('lrtSplitToast');
    if (!toast) return;

    if (splitToastTimeout) {
      clearTimeout(splitToastTimeout);
      splitToastTimeout = null;
    }

    const titleEl = $('lrtSplitToastTitle');
    const paceEl = $('lrtSplitToastPace');
    const subEl = $('lrtSplitToastSubtitle');

    if (titleEl) titleEl.textContent = `KM ${split.km} Complete! ⚡`;
    if (paceEl) {
      paceEl.textContent = split.avgHr ? `${split.paceStr} /km • ${split.avgHr} bpm` : `${split.paceStr} /km`;
    }
    if (subEl) {
      const hrNote = split.avgHr ? ` • HR: ${split.avgHr} bpm` : '';
      subEl.textContent = `Split: ${split.durationStr} • Pace: ${split.paceStr} /km${hrNote}`;
    }

    toast.style.display = 'flex';

    // Tactile haptic pulse & in-ear voice split announcement
    triggerHaptic([50, 60, 50]);
    speakSplitAnnouncement(split);

    // Auto-dismiss after 4.5 seconds
    splitToastTimeout = setTimeout(() => {
      if (toast) toast.style.display = 'none';
      splitToastTimeout = null;
    }, 4500);
  }

  function calculateFinalSplits(distKm, totalMs) {
    // If run was resumed, any previous partial split was popped
    const fullKmCount = lastCompletedKm;
    const remainingDist = distKm - fullKmCount;

    // Add final partial split if distance remaining is >= 0.01 km
    if (remainingDist >= 0.01) {
      const partialDuration = Math.max(0, totalMs - lastSplitElapsedMs);
      const roundedDist = Math.round(remainingDist * 100) / 100;
      const paceMin = remainingDist > 0 ? (partialDuration / 60000) / remainingDist : 0;
      const partialSplit = {
        km: fullKmCount + 1,
        distanceKm: roundedDist,
        durationMs: partialDuration,
        paceMinPerKm: paceMin,
        paceStr: fmtPace(roundedDist, partialDuration),
        durationStr: fmtDuration(partialDuration),
        activeElapsedMs: totalMs,
        avgHr: currentHeartRate || (hrSamples.length > 0 ? Math.round(hrSamples.reduce((a, b) => a + b, 0) / hrSamples.length) : null),
        isPartial: true,
        isFastest: false
      };
      runSplits.push(partialSplit);
    }

    // Determine fastest split among valid splits
    let bestPace = Infinity;
    let fastestIdx = -1;
    const minCompareDist = distKm < 0.5 ? 0.01 : 0.2;

    for (let i = 0; i < runSplits.length; i++) {
      const s = runSplits[i];
      if (s.distanceKm >= minCompareDist && s.paceMinPerKm > 0 && s.paceMinPerKm < bestPace) {
        bestPace = s.paceMinPerKm;
        fastestIdx = i;
      }
    }

    if (fastestIdx === -1 && runSplits.length > 0) {
      fastestIdx = 0;
    }

    runSplits.forEach((s, idx) => {
      s.isFastest = (idx === fastestIdx);
    });

    return runSplits;
  }

  function renderRunSplitsSummary() {
    const listEl = $('lrtSplitsList');
    const badgeEl = $('lrtSplitsCountBadge');
    const containerEl = $('lrtSplitsContainer');
    if (!listEl) return;

    if (!runSplits || runSplits.length === 0) {
      if (containerEl) containerEl.style.display = 'none';
      if (badgeEl) badgeEl.textContent = '0 Splits';
      return;
    }

    if (containerEl) containerEl.style.display = 'block';

    if (badgeEl) {
      const fastestSplit = runSplits.find(s => s.isFastest);
      badgeEl.textContent = `${runSplits.length} ${runSplits.length === 1 ? 'Split' : 'Splits'}${fastestSplit ? ` • Best: ${fastestSplit.paceStr}` : ''}`;
    }

    const paces = runSplits.map(s => s.paceMinPerKm).filter(p => p > 0);
    const minPace = paces.length > 0 ? Math.min(...paces) : 1;
    const maxPace = paces.length > 0 ? Math.max(...paces) : 1;

    let html = '';
    runSplits.forEach(s => {
      const fastestBadge = s.isFastest
        ? `<span style="font-size:0.6rem;font-weight:800;background:rgba(16,185,129,0.2);color:#10b981;border:1px solid rgba(16,185,129,0.4);border-radius:10px;padding:1px 6px;margin-left:6px;"><i class="fa-solid fa-bolt me-1"></i>Fastest</span>`
        : '';

      const distLabel = s.isPartial
        ? `${s.distanceKm.toFixed(2)} km <span style="color:#9ca3af;font-size:0.68rem;font-weight:600;">(partial)</span>`
        : `1.00 km`;

      const ratio = (maxPace > minPace)
        ? 100 - Math.round(((s.paceMinPerKm - minPace) / (maxPace - minPace)) * 45)
        : 100;
      const barColor = s.isFastest ? '#10b981' : '#3b82f6';
      const hrPill = s.avgHr
        ? `<div style="font-size:0.68rem;color:#f87171;font-weight:700;margin-top:2px;display:flex;align-items:center;justify-content:flex-end;gap:3px;"><i class="fa-solid fa-heart" style="font-size:0.6rem;"></i>${s.avgHr} bpm</div>`
        : '';

      html += `
        <div class="lrt-split-row ${s.isFastest ? 'lrt-split-row-fastest' : ''}">
          <div style="display:flex;align-items:center;gap:10px;flex:1;min-width:0;">
            <div class="lrt-split-km-badge">${s.km}</div>
            <div style="flex:1;min-width:0;">
              <div style="font-size:0.8rem;font-weight:700;color:#ffffff;display:flex;align-items:center;">
                ${distLabel} ${fastestBadge}
              </div>
              <div class="lrt-split-bar-track">
                <div class="lrt-split-bar-fill" style="width:${ratio}%;background:${barColor};"></div>
              </div>
            </div>
          </div>
          <div style="text-align:right;margin-left:12px;">
            <div style="font-size:0.88rem;font-weight:800;color:#ffffff;line-height:1.1;">
              ${s.paceStr} <span style="font-size:0.65rem;color:#9ca3af;font-weight:600;">/km</span>
            </div>
            <div style="font-size:0.7rem;color:#9ca3af;margin-top:2px;">
              ${s.durationStr}
            </div>
            ${hrPill}
          </div>
        </div>
      `;
    });

    listEl.innerHTML = html;
  }

  window.getRunSplits = function () {
    return runSplits;
  };

  // ─── Custom Leaflet Markers ───────────────────────────────────────────────
  function createPulseRunnerMarker(lat, lng) {
    const icon = L.divIcon({
      html: '<div class="lrt-pulse-container"><div class="lrt-pulse-ring"></div><div class="lrt-pulse-dot"></div></div>',
      iconSize: [22, 22],
      iconAnchor: [11, 11],
      className: ''
    });
    return L.marker([lat, lng], { icon, zIndexOffset: 1200 });
  }

  function createStartMarker(lat, lng) {
    const icon = L.divIcon({
      html: '<div class="lrt-map-badge lrt-badge-start"><i class="fa-solid fa-play" style="font-size:8px;"></i> START</div>',
      iconSize: [68, 24],
      iconAnchor: [34, 12],
      className: ''
    });
    return L.marker([lat, lng], { icon, zIndexOffset: 1000 }).bindTooltip('Run Started Here', { direction: 'top' });
  }

  function createFinishMarker(lat, lng) {
    const icon = L.divIcon({
      html: '<div class="lrt-map-badge lrt-badge-finish"><i class="fa-solid fa-flag-checkered" style="font-size:9px;"></i> FINISH</div>',
      iconSize: [74, 24],
      iconAnchor: [37, 12],
      className: ''
    });
    return L.marker([lat, lng], { icon, zIndexOffset: 1050 }).bindTooltip('Run Finished Here', { direction: 'top' });
  }

  function createSplitMarker(km, lat, lng) {
    const icon = L.divIcon({
      html: `<div class="lrt-split-badge">${km}</div>`,
      iconSize: [24, 24],
      iconAnchor: [12, 12],
      className: ''
    });
    return L.marker([lat, lng], { icon, zIndexOffset: 950 }).bindTooltip(`${km} km split`, { direction: 'top' });
  }

  // ─── Leaflet map initialization ──────────────────────────────────────────
  function initMap() {
    if (mapInitialised) return;
    mapInitialised = true;

    leafletMap = L.map('liveRunMap', {
      zoomControl: true,
      attributionControl: true
    });

    const tileLayer = L.tileLayer('https://{s}.basemaps.cartocdn.com/dark_all/{z}/{x}/{y}{r}.png', {
      attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors &copy; <a href="https://carto.com/attributions">CARTO</a>',
      subdomains: 'abcd',
      maxZoom: 20
    }).addTo(leafletMap);

    let tileErrorCount = 0;
    tileLayer.on('tileerror', function() {
      tileErrorCount++;
      if (!navigator.onLine || tileErrorCount >= 4) {
        const ph = $('lrtOfflineMapPlaceholder');
        if (ph) ph.style.display = 'flex';
      }
    });
    tileLayer.on('tileload', function() {
      if (navigator.onLine && tileErrorCount > 0) {
        tileErrorCount = 0;
        const ph = $('lrtOfflineMapPlaceholder');
        if (ph) ph.style.display = 'none';
      }
    });

    // Glowing casing polyline
    routeGlowPolyline = L.polyline([], {
      color: 'rgba(34, 197, 94, 0.25)',
      weight: 8,
      lineCap: 'round',
      lineJoin: 'round'
    }).addTo(leafletMap);

    // Core athletic trail polyline
    routePolyline = L.polyline([], {
      color: '#22C55E',   // green trail; the fastest km is overlaid in red on the review map
      weight: 4,
      opacity: 1.0,
      lineCap: 'round',
      lineJoin: 'round'
    }).addTo(leafletMap);

    // Track user drag/pan to display recenter button
    leafletMap.on('dragstart', () => {
      if (isRunning && !isPaused) {
        userPannedAway = true;
        const btn = $('lrtRecenterBtn');
        if (btn) btn.style.display = 'flex';
      }
    });

    // Default neutral view until first GPS fix zooms to user
    leafletMap.setView([20, 0], 2);
  }

  function updateGpsIndicator(accuracyM) {
    const ind = $('lrtGpsIndicator');
    const text = $('lrtGpsAccuracyText');
    const statusText = $('lrtGpsStatusText');
    const b1 = $('lrtGpsBar1');
    const b2 = $('lrtGpsBar2');
    const b3 = $('lrtGpsBar3');
    if (!ind || !text) return;
    ind.style.display = 'inline-flex';
    const acc = Math.round(accuracyM || 0);
    text.textContent = acc > 0 ? `Accuracy: ±${acc} m` : 'Accuracy: ±5 m';
    if (statusText) statusText.textContent = 'GPS Ready';
    if (b1 && b2 && b3) {
      b1.className = 'lrt-gps-bar bar-1';
      b2.className = 'lrt-gps-bar bar-2';
      b3.className = 'lrt-gps-bar bar-3';
      if (acc > 0 && acc <= 12) {
        b1.classList.add('active');
        b2.classList.add('active');
        b3.classList.add('active');
      } else if (acc > 0 && acc <= 25) {
        b1.classList.add('active');
        b2.classList.add('active');
      } else {
        b1.classList.add('warning');
      }
    }
  }

  function handleFirstGpsFix(lat, lng, accuracy) {
    hasGpsFix = true;
    const locOverlay = $('lrtLocatingOverlay');
    if (locOverlay) locOverlay.classList.add('is-hidden');
    const mapEl = $('liveRunMap');
    if (mapEl) mapEl.classList.remove('lrt-map-locating');
    const waitingEl = $('lrtWaitingGps');
    if (waitingEl) waitingEl.style.display = 'none';
    const statusText = $('lrtGpsStatusText');
    if (statusText) statusText.textContent = 'GPS Ready';

    const startBtn = $('lrtStartBtn');
    if (startBtn) {
      startBtn.disabled = false;
      startBtn.removeAttribute('aria-disabled');
    }
    const anywayBtn = $('lrtStartAnywayBtn');
    if (anywayBtn) {
      anywayBtn.style.display = 'none';
    }

    updateGpsIndicator(accuracy);

    if (leafletMap) {
      leafletMap.setView([lat, lng], 16);
      if (!currentMarker && !isRunning && !isSimulating) {
        currentMarker = createPulseRunnerMarker(lat, lng).addTo(leafletMap);
      }
    }
  }

  function startPreGpsWatch() {
    if (hasGpsFix || isRunning || isSimulating) return;
    if (navigator.geolocation) {
      preGpsWatchId = navigator.geolocation.watchPosition(
        pos => {
          if (!hasGpsFix) {
            handleFirstGpsFix(pos.coords.latitude, pos.coords.longitude, pos.coords.accuracy);
          } else {
            updateGpsIndicator(pos.coords.accuracy);
          }
        },
        err => {
          console.warn('[LiveRun] Pre-GPS error:', err);
          onGpsError(err);
        },
        { enableHighAccuracy: true, maximumAge: 3000, timeout: 12000 }
      );
    }
  }

  function clearTrailDecorations() {
    if (startMarker) { startMarker.remove(); startMarker = null; }
    if (finishMarker) { finishMarker.remove(); finishMarker = null; }
    splitMarkers.forEach(m => m.remove());
    splitMarkers = [];
    if (fastestPolyline) { fastestPolyline.remove(); fastestPolyline = null; }
  }

  // Review map: paint the fastest kilometre red on top of the green trail.
  function drawFastestStretch() {
    if (fastestPolyline) { fastestPolyline.remove(); fastestPolyline = null; }
    if (!leafletMap || routePoints.length < 2) return;
    const range = fastestRangeFromSplits(runSplits.map(s => ({
      distKm: s.distanceKm, isFastest: s.isFastest
    })));
    if (!range) return;
    const runs = splitRouteByFastest(routePoints, range.startKm, range.endKm)
      .filter(r => r.type === 'fast' && r.pts.length > 1);
    if (!runs.length) return;
    fastestPolyline = L.featureGroup(runs.map(r => L.polyline(r.pts.map(p => [p.lat, p.lng]), {
      color: '#EF4444', weight: 5, opacity: 1, lineCap: 'round', lineJoin: 'round'
    }))).addTo(leafletMap);
  }

  function addPointToMap(lat, lng) {
    if (!leafletMap || !routePolyline) return;

    routeGlowPolyline.addLatLng([lat, lng]);
    routePolyline.addLatLng([lat, lng]);

    // First point sets up the Start badge
    if (routePoints.length === 1 && !startMarker) {
      startMarker = createStartMarker(lat, lng).addTo(leafletMap);
    }

    // Update / create live current position marker
    if (!currentMarker) {
      currentMarker = createPulseRunnerMarker(lat, lng).addTo(leafletMap);
    } else {
      currentMarker.setLatLng([lat, lng]);
    }

    // Auto-center unless runner manually dragged map away
    if (!userPannedAway) {
      if (routePoints.length > 4) {
        leafletMap.panTo([lat, lng], { animate: true });
      } else {
        leafletMap.setView([lat, lng], 17);
      }
    }
  }

  // ─── Timer tick ───────────────────────────────────────────────────────────
  function updateUI() {
    const ms = elapsedMs();
    const el = $('lrtElapsed');
    if (el) el.textContent = fmtDuration(ms);

    const dist = totalDistanceKm;
    const distEl = $('lrtDistance');
    if (distEl) distEl.textContent = dist.toFixed(2);

    const paceEl = $('lrtPace');
    if (paceEl) {
      paceEl.textContent = dist > 0.005 && ms > 1000 ? fmtPace(dist, ms) : '--:--';
    }

    const avgPaceEl = $('lrtAvgPace');
    if (avgPaceEl) {
      avgPaceEl.textContent = dist > 0.005 && ms > 1000 ? fmtPace(dist, ms) : '--:--';
    }
  }

  // ─── GPS position handler ─────────────────────────────────────────────────
  function onPosition(pos) {
    const { latitude: lat, longitude: lng, accuracy } = pos.coords;
    if (!hasGpsFix) {
      handleFirstGpsFix(lat, lng, accuracy);
    } else {
      updateGpsIndicator(accuracy);
    }

    if (isPaused || !isRunning) return;

    const ts = Date.now();
    const prevDist = totalDistanceKm;
    const prevElapsed = elapsedMs();

    // Filter noisy jumps
    if (routePoints.length > 0) {
      const prev = routePoints[routePoints.length - 1];
      const d = haversineKm(prev.lat, prev.lng, lat, lng);
      // Skip implausibly large jump (> 0.5 km in one fix) as GPS noise
      if (d > 0.5) return;
      totalDistanceKm += d;
    }

    routePoints.push({ lat, lng, ts, hr: currentHeartRate || null });
    addPointToMap(lat, lng);

    // Live Safety Beacon ping
    if (isBeaconActive) {
      pingBeacon(lat, lng, accuracy);
    }

    // Live Kilometre Split Detection
    const currentElapsed = elapsedMs();
    const currentKmTarget = Math.floor(totalDistanceKm);
    while (lastCompletedKm < currentKmTarget) {
      const nextKm = lastCompletedKm + 1;
      const segDist = totalDistanceKm - prevDist;
      let splitElapsed = currentElapsed;
      if (segDist > 0.00001) {
        const frac = Math.max(0, Math.min(1, (nextKm - prevDist) / segDist));
        splitElapsed = Math.round(prevElapsed + frac * (currentElapsed - prevElapsed));
      }
      if (splitElapsed < lastSplitElapsedMs) splitElapsed = lastSplitElapsedMs;

      const splitDuration = Math.max(500, splitElapsed - lastSplitElapsedMs);
      const splitDist = 1.0;
      const paceMin = (splitDuration / 60000) / splitDist;

      let splitAvgHr = null;
      if (hrSamples.length > 0) {
        splitAvgHr = currentHeartRate || Math.round(hrSamples.reduce((a, b) => a + b, 0) / hrSamples.length);
      }

      const splitObj = {
        km: nextKm,
        distanceKm: splitDist,
        durationMs: splitDuration,
        paceMinPerKm: paceMin,
        paceStr: fmtPace(splitDist, splitDuration),
        durationStr: fmtDuration(splitDuration),
        activeElapsedMs: splitElapsed,
        avgHr: splitAvgHr,
        isPartial: false,
        isFastest: false
      };

      runSplits.push(splitObj);
      lastCompletedKm = nextKm;
      lastSplitElapsedMs = splitElapsed;
      lastSplitDistanceKm = nextKm;

      // Add split marker to live map
      if (leafletMap) {
        const sm = createSplitMarker(nextKm, lat, lng).addTo(leafletMap);
        splitMarkers.push(sm);
      }

      showLiveSplitNotification(splitObj);
    }

    updateUI();

    const waiting = $('lrtWaitingGps');
    if (waiting) waiting.style.display = 'none';
  }

  function showLiveRunError(title, msg) {
    const banner = $('lrtErrorBanner');
    const titleEl = $('lrtErrorTitle');
    const msgEl = $('lrtErrorMsg');
    const locOverlay = $('lrtLocatingOverlay');
    if (locOverlay) locOverlay.classList.add('is-hidden');
    if (banner && titleEl && msgEl) {
      titleEl.textContent = title;
      msgEl.textContent = msg;
      banner.style.display = 'flex';
    }
  }

  function dismissLiveRunError() {
    const banner = $('lrtErrorBanner');
    if (banner) banner.style.display = 'none';
    if (!hasGpsFix && !isRunning && !isSimulating) {
      const locOverlay = $('lrtLocatingOverlay');
      if (locOverlay) locOverlay.classList.remove('is-hidden');
    }
  }
  window.dismissLiveRunError = dismissLiveRunError;

  function onGpsError(err) {
    console.warn('[LiveRun] GPS error:', err ? err.message : 'Unknown error');
    const statusText = $('lrtGpsStatusText');
    if (statusText) statusText.textContent = 'No GPS';
    const waiting = $('lrtWaitingGps');
    if (err && (err.code === 1 || err.code === (err.PERMISSION_DENIED || 1))) {
      // Permission denied
      if (waiting) {
        waiting.style.display = '';
        waiting.textContent = '🔒 Location permission denied — enable in browser settings';
      }
      showLiveRunError(
        'Location Permission Denied',
        'Please allow location access in your browser or phone settings (tap the lock / tune icon in your address bar → Site settings → Location → Allow), then tap Start anyway or reopen.'
      );
      const locSub = document.querySelector('.lrt-locating-sub');
      if (locSub) locSub.textContent = 'Location blocked. Enable permission in browser settings.';
    } else if (err && (err.code === 2 || err.code === (err.POSITION_UNAVAILABLE || 2))) {
      // Position unavailable
      if (waiting) {
        waiting.style.display = '';
        waiting.textContent = '⚠️ GPS unavailable — move to an open area with clear sky view';
      }
      showLiveRunError(
        'GPS Position Unavailable',
        'Your device cannot find a GPS fix. Move outdoors or to an open area away from tall concrete structures.'
      );
    } else if (err && (err.code === 3 || err.code === (err.TIMEOUT || 3))) {
      // Timeout
      if (waiting) {
        waiting.style.display = '';
        waiting.textContent = '⏱️ GPS fix timed out — searching for satellites…';
      }
      showLiveRunError(
        'GPS Signal Timed Out',
        'Acquiring satellites is taking longer than expected. You can tap "Start anyway" or wait for a strong signal.'
      );
    } else {
      if (waiting) {
        waiting.style.display = '';
        waiting.textContent = '⚠️ GPS error — verify location services are enabled';
      }
    }
  }

  // ─── Countdown & Start Tracking ───────────────────────────────────────────
  let countdownTimerId = null;
  let isCountingDown = false;

  function runStartCountdown(onComplete) {
    if (isCountingDown) return;
    isCountingDown = true;

    const overlay = $('lrtCountdownOverlay');
    const numEl = $('lrtCountdownNum');
    const labelEl = $('lrtCountdownLabel');

    if (!overlay || !numEl) {
      isCountingDown = false;
      if (typeof onComplete === 'function') onComplete();
      return;
    }

    const prefersReducedMotion = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    const steps = ['3', '2', '1', 'GO!'];
    const tickDuration = prefersReducedMotion ? 400 : 900;
    let stepIndex = 0;

    overlay.style.display = 'flex';

    function showStep() {
      if (!isCountingDown) return;
      const stepVal = steps[stepIndex];
      numEl.textContent = stepVal;
      if (labelEl) {
        labelEl.textContent = stepVal === 'GO!' ? 'LET’S GO!' : 'GET READY';
      }

      if (!prefersReducedMotion) {
        numEl.style.animation = 'none';
        void numEl.offsetHeight; // trigger reflow
        numEl.style.animation = 'lrtCountdownPop 0.85s cubic-bezier(0.25, 1, 0.5, 1)';
      }

      triggerHaptic(stepVal === 'GO!' ? [40, 60, 40] : 35);

      stepIndex++;
      if (stepIndex < steps.length) {
        countdownTimerId = setTimeout(showStep, tickDuration);
      } else {
        countdownTimerId = setTimeout(() => {
          overlay.style.display = 'none';
          isCountingDown = false;
          countdownTimerId = null;
          if (typeof onComplete === 'function') {
            onComplete();
          }
        }, prefersReducedMotion ? 250 : 500);
      }
    }

    showStep();
  }

  function cancelCountdown() {
    if (countdownTimerId) {
      clearTimeout(countdownTimerId);
      countdownTimerId = null;
    }
    isCountingDown = false;
    const overlay = $('lrtCountdownOverlay');
    if (overlay) overlay.style.display = 'none';
  }

  // ─── Start Tracking ───────────────────────────────────────────────────────
  function startTracking() {
    if (!navigator.geolocation) {
      alert('GPS not supported on this device/browser.');
      return;
    }

    isRunning = true;
    isPaused = false;
    userPannedAway = false;
    startTime = Date.now();
    totalPausedMs = 0;
    routePoints = [];
    totalDistanceKm = 0;
    runSplits = [];
    lastCompletedKm = 0;
    lastSplitElapsedMs = 0;
    lastSplitDistanceKm = 0;
    dismissSplitToast();

    // Reset HR workout session stats
    hrSamples = [];
    maxHeartRateRecorded = 0;
    hrZoneSeconds = { 1: 0, 2: 0, 3: 0, 4: 0, 5: 0 };
    lastHrSecondTs = null;
    lastAnnouncedHrZone = null;
    if (!bleConnected) {
      currentHeartRate = null;
      if ($('lrtHrStatCol')) $('lrtHrStatCol').style.display = 'none';
    }
    if ($('lrtHeartRateSection')) $('lrtHeartRateSection').style.display = 'none';

    // Reset map layers
    if (routeGlowPolyline) routeGlowPolyline.setLatLngs([]);
    if (routePolyline) routePolyline.setLatLngs([]);
    if (currentMarker) { currentMarker.remove(); currentMarker = null; }
    clearTrailDecorations();

    // Hide finish review elements if open
    $('lrtReviewOverlay').style.display = 'none';
    $('lrtFitTrailBtn').style.display = 'flex';
    if ($('lrtTrailSummaryBadge')) $('lrtTrailSummaryBadge').style.display = 'none';
    $('lrtRecenterBtn').style.display = 'flex';

    // Show live timer and stats HUD
    $('lrtTimerSection').style.display = '';
    $('lrtLiveStatsRow').style.display = 'grid';
    $('lrtControlsRow').style.display = 'flex';
    if ($('lrtStartGroup')) $('lrtStartGroup').style.display = 'none';
    if ($('lrtActiveControlsGroup')) $('lrtActiveControlsGroup').style.display = 'flex';
    if ($('lrtHeaderTitle')) {
      $('lrtHeaderTitle').innerHTML = '<i class="fa-solid fa-person-running me-2" style="color:var(--accent-lime, #22C55E);"></i>LIVE RUN';
    }

    if (preGpsWatchId !== null) {
      navigator.geolocation.clearWatch(preGpsWatchId);
      preGpsWatchId = null;
    }

    watchId = navigator.geolocation.watchPosition(onPosition, onGpsError, {
      enableHighAccuracy: true,
      maximumAge: 2000,
      timeout: 10000
    });

    timerInterval = setInterval(updateUI, 1000);
    requestWakeLock();

    // Tactile haptic pulse & Voice Coach start announcement
    triggerHaptic([35, 50, 35]);
    speakVoiceCoach("Run started. Have a great run!", true);
    updateVoiceCoachUI();

    // Auto-enable safety beacon if runner preference is turned on
    if (beaconAutoEnable && !isBeaconActive) {
      startSafetyBeacon();
    }

    // Update buttons
    if ($('lrtStartGroup')) $('lrtStartGroup').style.display = 'none';
    if ($('lrtActiveControlsGroup')) $('lrtActiveControlsGroup').style.display = 'flex';
    $('lrtPauseBtn').style.display = '';
    $('lrtFinishBtn').style.display = '';
    $('lrtStartBtn').style.display = 'none';
    if ($('lrtStartAnywayBtn')) $('lrtStartAnywayBtn').style.display = 'none';

    setTimeout(() => { if (leafletMap) leafletMap.invalidateSize(); }, 300);
  }

  // ─── Pause / Resume ───────────────────────────────────────────────────────
  function pauseTracking() {
    if (!isRunning || isPaused) return;
    isPaused = true;
    pausedAt = Date.now();
    releaseWakeLock();
    triggerHaptic(25);
    speakVoiceCoach("Run paused.", true);
    const pauseBtn = $('lrtPauseBtn');
    const pauseIcon = $('lrtPauseIcon');
    const pauseLabel = $('lrtPauseLabel');
    if (pauseIcon) pauseIcon.className = 'fa-solid fa-play';
    if (pauseLabel) pauseLabel.textContent = 'Resume';
    if (pauseBtn) {
      pauseBtn.classList.replace('btn-warning', 'btn-success');
      pauseBtn.setAttribute('aria-label', 'Resume run');
    }
  }

  function resumeTracking() {
    if (!isRunning || !isPaused) return;
    totalPausedMs += Date.now() - pausedAt;
    isPaused = false;
    requestWakeLock();
    triggerHaptic([20, 30, 20]);
    speakVoiceCoach("Resuming run.", true);
    const pauseBtn = $('lrtPauseBtn');
    const pauseIcon = $('lrtPauseIcon');
    const pauseLabel = $('lrtPauseLabel');
    if (pauseIcon) pauseIcon.className = 'fa-solid fa-pause';
    if (pauseLabel) pauseLabel.textContent = 'Pause';
    if (pauseBtn) {
      pauseBtn.classList.replace('btn-success', 'btn-warning');
      pauseBtn.setAttribute('aria-label', 'Pause run');
    }
  }

  window.toggleLiveRunPause = function () {
    if (isPaused) resumeTracking(); else pauseTracking();
  };

  // ─── Finish Run & Press-and-hold (800ms) with Progress Ring ───────────────
  let finishHoldStartTime = null;
  let finishHoldAnimFrame = null;
  let finishHoldCompleted = false;
  let holdTooltipTimeout = null;

  function showHoldTooltip(msg) {
    const tip = $('lrtHoldTooltip');
    if (tip) {
      tip.textContent = msg || 'Hold to finish';
      tip.classList.add('is-visible');
      if (holdTooltipTimeout) clearTimeout(holdTooltipTimeout);
      holdTooltipTimeout = setTimeout(() => {
        tip.classList.remove('is-visible');
      }, 1600);
    }
  }

  function announceLiveRun(msg) {
    const liveEl = $('lrtAriaLive');
    if (!liveEl) return;
    liveEl.textContent = '';
    setTimeout(() => {
      liveEl.textContent = msg;
    }, 50);
  }

  function getLrtAccentColor() {
    const overlay = $('liveRunOverlay');
    if (overlay) {
      const col = getComputedStyle(overlay).getPropertyValue('--accent').trim();
      if (col) return col;
    }
    return '#22C55E';
  }

  function setFinishRingProgress(percent) {
    const circle = $('lrtFinishProgressCircle');
    if (!circle) return;
    const circumference = 87.96;
    const offset = circumference - (percent / 100) * circumference;
    circle.style.strokeDashoffset = offset.toFixed(2);
  }

  function startFinishHold(e) {
    if (!isRunning && !isSimulating) return;
    finishHoldCompleted = false;
    finishHoldStartTime = Date.now();
    const finishBtn = $('lrtFinishBtn');
    if (finishBtn) finishBtn.classList.add('is-holding');

    const HOLD_DURATION = 800; // 800ms hold

    function tick() {
      if (!finishHoldStartTime) return;
      const elapsed = Date.now() - finishHoldStartTime;
      const pct = Math.min(100, (elapsed / HOLD_DURATION) * 100);
      setFinishRingProgress(pct);

      if (elapsed >= HOLD_DURATION) {
        finishHoldCompleted = true;
        endFinishHold();
        triggerHaptic([40, 50, 70]);
        finishTracking();
      } else {
        finishHoldAnimFrame = requestAnimationFrame(tick);
      }
    }

    cancelAnimationFrame(finishHoldAnimFrame);
    finishHoldAnimFrame = requestAnimationFrame(tick);
  }

  function endFinishHold() {
    const finishBtn = $('lrtFinishBtn');
    if (finishBtn) finishBtn.classList.remove('is-holding');
    cancelAnimationFrame(finishHoldAnimFrame);
    finishHoldAnimFrame = null;
    finishHoldStartTime = null;
    setFinishRingProgress(0);
  }

  function setupFinishHoldListeners() {
    const finishBtn = $('lrtFinishBtn');
    if (!finishBtn || finishBtn.dataset.holdBound) return;
    finishBtn.dataset.holdBound = 'true';

    finishBtn.addEventListener('pointerdown', (e) => {
      if (e.button !== 0 && e.pointerType === 'mouse') return;
      try { finishBtn.setPointerCapture(e.pointerId); } catch (_) {}
      startFinishHold(e);
    });
    finishBtn.addEventListener('pointerup', (e) => {
      try { finishBtn.releasePointerCapture(e.pointerId); } catch (_) {}
      if (!finishHoldCompleted && finishHoldStartTime) {
        showHoldTooltip('Hold to finish');
        announceLiveRun('Hold to finish');
      }
      endFinishHold();
    });
    finishBtn.addEventListener('pointerleave', endFinishHold);
    finishBtn.addEventListener('pointercancel', endFinishHold);
    finishBtn.addEventListener('contextmenu', (e) => e.preventDefault());

    // Keyboard support (Space / Enter)
    finishBtn.addEventListener('keydown', (e) => {
      if ((e.key === ' ' || e.key === 'Enter') && !finishHoldStartTime && !e.repeat) {
        e.preventDefault();
        startFinishHold(e);
      }
    });
    finishBtn.addEventListener('keyup', (e) => {
      if (e.key === ' ' || e.key === 'Enter') {
        e.preventDefault();
        if (!finishHoldCompleted && finishHoldStartTime) {
          showHoldTooltip('Hold to finish');
          announceLiveRun('Hold to finish');
        }
        endFinishHold();
      }
    });
  }

  function finishTracking() {
    if (!isRunning && !isSimulating) return;

    if (isSimulating) {
      clearInterval(simInterval);
      isSimulating = false;
    }

    // Stop tracking
    isRunning = false;
    isPaused = false;
    releaseWakeLock();
    triggerHaptic([40, 40, 80]);
    if (watchId !== null) { navigator.geolocation.clearWatch(watchId); watchId = null; }
    clearInterval(timerInterval);

    // Safely finish Live Safety Beacon so viewers see 'Run Completed Safely'
    if (isBeaconActive) {
      finishBeaconRun();
    }

    const ms = elapsedMs();
    const distKm = totalDistanceKm;
    const timeMin = ms / 60000;

    // Minimum sanity check
    if (distKm < 0.005 && routePoints.length < 2) {
      alert('Not enough movement recorded. Run or move a bit before finishing!');
      resumeLiveRunFromReview();
      return;
    }

    // 1. Update Header
    const headerTitle = $('lrtHeaderTitle');
    if (headerTitle) {
      headerTitle.innerHTML = '<i class="fa-solid fa-flag-checkered me-2" style="color:var(--accent-lime, #22C55E);"></i>RUN COMPLETE — YOUR TRAIL';
    }

    // 2. Hide live tracking HUD and controls
    $('lrtTimerSection').style.display = 'none';
    $('lrtLiveStatsRow').style.display = 'none';
    $('lrtControlsRow').style.display = 'none';
    $('lrtRecenterBtn').style.display = 'none';

    // 3. Remove current moving pulse marker
    if (currentMarker) {
      currentMarker.remove();
      currentMarker = null;
    }

    // 4. Decorate the completed trail on the map!
    clearTrailDecorations();

    if (routePoints.length > 0) {
      // Start Marker
      startMarker = createStartMarker(routePoints[0].lat, routePoints[0].lng).addTo(leafletMap);

      // Finish Marker
      const lastPt = routePoints[routePoints.length - 1];
      finishMarker = createFinishMarker(lastPt.lat, lastPt.lng).addTo(leafletMap);

      // Kilometer split markers along the trail
      const splits = getKmSplitPoints(routePoints);
      splits.forEach(s => {
        const sm = createSplitMarker(s.km, s.lat, s.lng).addTo(leafletMap);
        splitMarkers.push(sm);
      });

      // Show Fit Trail button on the map
      $('lrtFitTrailBtn').style.display = 'inline-flex';
      if ($('lrtTrailSummaryBadge')) $('lrtTrailSummaryBadge').style.display = 'flex';
      if ($('lrtTrailPillDist')) $('lrtTrailPillDist').textContent = `${distKm.toFixed(2)} km trail`;

      // Auto-fit bounds to the entire route trail with comfortable padding
      if (routePolyline && routePolyline.getLatLngs().length > 0) {
        leafletMap.fitBounds(routePolyline.getBounds(), {
          padding: [50, 50],
          maxZoom: 17
        });
      }
    }

    // 5. Populate Review Drawer Stats
    $('lrtRevDist').textContent = distKm.toFixed(2) + ' km';
    $('lrtRevTime').textContent = fmtDuration(ms);
    const revPaceStr = fmtPace(distKm, ms);
    $('lrtRevPace').textContent = revPaceStr + ' /km';
    const cal = Math.round(timeMin * 8.2); // ~8.2 kcal/min runner estimate
    $('lrtRevCal').textContent = cal + ' kcal';

    $('lrtRevDist').dataset.distKm = distKm;
    $('lrtRevDist').dataset.timeMin = timeMin;

    // Header Date/Time & Pace Zone
    const now = new Date();
    const timeOpts = { hour: 'numeric', minute: '2-digit', hour12: true };
    const dateOpts = { month: 'short', day: 'numeric' };
    const dtEl = $('lrtRevTimeStr');
    if (dtEl) {
      dtEl.textContent = `${now.toLocaleDateString(undefined, dateOpts)} • ${now.toLocaleTimeString(undefined, timeOpts)}`;
    }

    const zoneBadge = $('lrtRevZoneBadge');
    if (zoneBadge) {
      const paceParts = revPaceStr.split(':');
      const paceVal = parseInt(paceParts[0], 10) + (parseInt(paceParts[1] || 0, 10) / 60);
      let zoneLabel = '';
      let zoneBg = '';
      if (paceVal > 0 && paceVal < 4) { zoneLabel = 'Z5 Speed'; zoneBg = 'rgba(239, 68, 68, 0.25)'; }
      else if (paceVal < 5) { zoneLabel = 'Z4 Threshold'; zoneBg = 'rgba(245, 158, 11, 0.25)'; }
      else if (paceVal < 6) { zoneLabel = 'Z3 Tempo'; zoneBg = 'rgba(22, 131, 247, 0.25)'; }
      else if (paceVal < 7) { zoneLabel = 'Z2 Aerobic'; zoneBg = 'rgba(16, 185, 129, 0.25)'; }
      else if (paceVal >= 7) { zoneLabel = 'Z1 Easy'; zoneBg = 'rgba(156, 163, 175, 0.25)'; }

      if (zoneLabel) {
        zoneBadge.textContent = zoneLabel;
        zoneBadge.style.background = zoneBg;
        zoneBadge.style.display = 'inline-block';
        zoneBadge.style.border = '1px solid rgba(255,255,255,0.15)';
      } else {
        zoneBadge.style.display = 'none';
      }
    }

    // 6. Calculate & Render Kilometre Splits Summary
    dismissSplitToast();
    calculateFinalSplits(distKm, ms);
    renderRunSplitsSummary();
    drawFastestStretch();

    // 6b. Rumi AI Notes for Live Run Review
    const rumiContainer = $('lrtRumiNotesContainer');
    const rumiText = $('lrtRumiNotesText');
    if (rumiContainer && rumiText) {
      const fastestSplit = runSplits.find(s => s.isFastest);
      let insightMsg = '';
      if (distKm >= 1.0 && fastestSplit) {
        insightMsg = `Great workout! You covered ${distKm.toFixed(2)} km in ${fmtDuration(ms)} with an average pace of ${revPaceStr}/km. KM ${fastestSplit.km} was your strongest split at ${fastestSplit.paceStr}/km. Keep up this momentum!`;
      } else if (distKm >= 0.5) {
        insightMsg = `Nice run! Logged ${distKm.toFixed(2)} km at ${revPaceStr}/km pace. Smooth consistency across your route trail.`;
      } else {
        insightMsg = `Good activation run! Logged ${distKm.toFixed(2)} km. Ready to build endurance on your next session.`;
      }
      rumiText.textContent = insightMsg;
      rumiContainer.style.display = 'block';
    }

    // 6c. Heart Rate & Zones Breakdown
    const hrSection = $('lrtHeartRateSection');
    let avgHr = null;
    let maxHr = null;
    if (hrSamples.length > 0) {
      avgHr = Math.round(hrSamples.reduce((a, b) => a + b, 0) / hrSamples.length);
      maxHr = maxHeartRateRecorded || Math.max(...hrSamples);
      const badge = $('lrtRevHrSummaryBadge');
      if (badge) badge.textContent = `Avg ${avgHr} bpm • Max ${maxHr} bpm`;

      // Calculate zone breakdown across zones (fallback to sample distribution if total seconds is 0)
      let z1 = Math.round(hrZoneSeconds[1] || 0);
      let z2 = Math.round(hrZoneSeconds[2] || 0);
      let z3 = Math.round(hrZoneSeconds[3] || 0);
      let z4 = Math.round(hrZoneSeconds[4] || 0);
      let z5 = Math.round(hrZoneSeconds[5] || 0);
      let totalZoneSecs = z1 + z2 + z3 + z4 + z5;

      if (totalZoneSecs === 0 && hrSamples.length > 0) {
        const sampleCounts = { 1: 0, 2: 0, 3: 0, 4: 0, 5: 0 };
        hrSamples.forEach(b => {
          const z = getHeartRateZone(b).zone;
          if (z >= 1 && z <= 5) sampleCounts[z]++;
        });
        z1 = sampleCounts[1];
        z2 = sampleCounts[2];
        z3 = sampleCounts[3];
        z4 = sampleCounts[4];
        z5 = sampleCounts[5];
        totalZoneSecs = Math.max(1, z1 + z2 + z3 + z4 + z5);
      }
      const zoneValues = { 1: z1, 2: z2, 3: z3, 4: z4, 5: z5 };
      const safeTotal = Math.max(1, totalZoneSecs);

      for (let z = 1; z <= 5; z++) {
        const pct = Math.round((zoneValues[z] / safeTotal) * 100);
        const bar = $(`lrtZoneBar${z}`);
        const pctLabel = $(`lrtZonePct${z}`);
        if (bar) bar.style.width = `${pct}%`;
        if (pctLabel) pctLabel.textContent = `${pct}%`;
      }

      if (hrSection) hrSection.style.display = 'block';
    } else {
      if (hrSection) hrSection.style.display = 'none';
    }

    // Voice Coach finish workout announcement
    const hrVoiceMsg = avgHr ? `, average heart rate ${avgHr} beats per minute` : '';
    speakVoiceCoach(`Workout complete! Total distance: ${distKm.toFixed(2)} kilometres${hrVoiceMsg}. Fantastic effort!`, true);

    // 7. Display Review Drawer over bottom of map (keeping trail map in full view!)
    const reviewDrawer = $('lrtReviewOverlay');
    reviewDrawer.style.display = 'block';
    reviewDrawer.classList.remove('lrt-collapsed');
    $('lrtToggleMapText').textContent = 'Full Map';
    $('lrtToggleMapIcon').className = 'fa-solid fa-map me-1';

    const saveBtn = $('lrtSaveBtn');
    if (saveBtn) {
      if (wasDemoRun) {
        saveBtn.disabled = true;
        saveBtn.title = 'Demo runs cannot be saved to history';
        saveBtn.innerHTML = '<i class="fa-solid fa-ban me-2"></i>Demo Run — Not Saved';
      } else {
        saveBtn.disabled = false;
        saveBtn.title = '';
        saveBtn.innerHTML = '<i class="fa-solid fa-floppy-disk me-2"></i>Save Run to Log';
      }
    }

    // Invalidate map size so Leaflet resizes smoothly in the available area
    setTimeout(() => {
      if (leafletMap) {
        leafletMap.invalidateSize();
        if (routePolyline && routePolyline.getLatLngs().length > 0) {
          leafletMap.fitBounds(routePolyline.getBounds(), { padding: [50, 50], maxZoom: 17 });
        }
      }
    }, 200);
  }

  window.finishLiveRun = function (e) {
    if (finishHoldCompleted) {
      finishHoldCompleted = false;
      return;
    }
    showHoldTooltip('Hold to finish');
    announceLiveRun('Hold to finish');
    triggerHaptic([20, 20]);

    // Keyboard / screen reader / non-touch confirmation path
    const isTouch = ('ontouchstart' in window) && (navigator.maxTouchPoints > 0);
    const isAssistiveOrNonTouch = (e && e.detail === 0) || !isTouch;
    if (isAssistiveOrNonTouch) {
      if (window.confirm("Finish this run?")) {
        finishTracking();
      }
    }
  };
  window.finishTracking = finishTracking;

  // Toggle review drawer collapse to reveal full-screen map trail
  window.toggleReviewDrawer = function () {
    const drawer = $('lrtReviewOverlay');
    if (!drawer) return;
    drawer.classList.toggle('lrt-collapsed');
    const isCollapsed = drawer.classList.contains('lrt-collapsed');
    $('lrtToggleMapText').textContent = isCollapsed ? 'Show Stats' : 'Full Map';
    $('lrtToggleMapIcon').className = isCollapsed ? 'fa-solid fa-chart-simple me-1' : 'fa-solid fa-map me-1';

    setTimeout(() => {
      if (leafletMap) {
        leafletMap.invalidateSize();
        if (routePolyline && routePolyline.getLatLngs().length > 0) {
          leafletMap.fitBounds(routePolyline.getBounds(), { padding: [40, 40], maxZoom: 17 });
        }
      }
    }, 350);
  };

  // Zoom/fit entire completed trail into view
  window.fitLiveRunTrail = function () {
    if (leafletMap && routePolyline && routePolyline.getLatLngs().length > 0) {
      leafletMap.fitBounds(routePolyline.getBounds(), { padding: [50, 50], maxZoom: 17 });
    }
  };

  // Recenter map on active runner location
  window.recenterLiveRunMap = function () {
    userPannedAway = false;
    $('lrtRecenterBtn').style.display = 'none';
    if (routePoints.length > 0 && leafletMap) {
      const last = routePoints[routePoints.length - 1];
      leafletMap.setView([last.lat, last.lng], 17);
    }
  };

  // Resume tracking if user finished by accident
  window.resumeLiveRunFromReview = function () {
    // Pop temporary partial split if one was added on finish
    if (runSplits.length > 0 && runSplits[runSplits.length - 1].isPartial) {
      runSplits.pop();
    }

    $('lrtReviewOverlay').style.display = 'none';
    $('lrtFitTrailBtn').style.display = 'none';
    if ($('lrtTrailSummaryBadge')) $('lrtTrailSummaryBadge').style.display = 'none';

    $('lrtTimerSection').style.display = '';
    $('lrtLiveStatsRow').style.display = 'grid';
    $('lrtControlsRow').style.display = 'flex';
    if ($('lrtStartGroup')) $('lrtStartGroup').style.display = 'none';
    if ($('lrtActiveControlsGroup')) $('lrtActiveControlsGroup').style.display = 'flex';
    if ($('lrtHeaderTitle')) {
      $('lrtHeaderTitle').innerHTML = '<i class="fa-solid fa-person-running me-2" style="color:var(--accent-lime, #22C55E);"></i>LIVE RUN';
    }

    if (finishMarker) { finishMarker.remove(); finishMarker = null; }
    splitMarkers.forEach(m => m.remove());
    splitMarkers = [];
    if (fastestPolyline) { fastestPolyline.remove(); fastestPolyline = null; }

    isRunning = true;
    isPaused = false;
    requestWakeLock();

    if (routePoints.length > 0) {
      const last = routePoints[routePoints.length - 1];
      if (!currentMarker) {
        currentMarker = createPulseRunnerMarker(last.lat, last.lng).addTo(leafletMap);
      }
      leafletMap.panTo([last.lat, last.lng]);
    }

    watchId = navigator.geolocation.watchPosition(onPosition, onGpsError, {
      enableHighAccuracy: true, maximumAge: 2000, timeout: 10000
    });
    timerInterval = setInterval(updateUI, 1000);

    setTimeout(() => { if (leafletMap) leafletMap.invalidateSize(); }, 200);
  };

  // ─── Discard ──────────────────────────────────────────────────────────────
  window.discardLiveRun = function () {
    if (isSimulating) {
      clearInterval(simInterval);
      isSimulating = false;
    }
    resetTracker();
    closeLiveRunTracker();
  };

  // ─── Save Run ─────────────────────────────────────────────────────────────
  window.saveLiveRun = async function () {
    if (wasDemoRun || isSimulating) {
      alert('Demo runs are simulated for testing and cannot be saved to history.');
      return;
    }

    const distKm = parseFloat($('lrtRevDist').dataset.distKm || 0);
    const timeMin = parseFloat($('lrtRevDist').dataset.timeMin || 0);
    const today = new Date().toISOString().split('T')[0];

    const saveBtn = $('lrtSaveBtn');
    saveBtn.disabled = true;
    saveBtn.innerHTML = '<span class="spinner-border spinner-border-sm me-2"></span>Saving Run…';

    try {
      // 1. Save run with route_json directly to /add
      const formData = new FormData();
      formData.append('date', today);
      formData.append('distance', distKm.toFixed(4));
      formData.append('time', timeMin.toFixed(4));
      formData.append('run_type', 'easy');
      let notesText = 'Recorded with Live GPS Trail Tracker 🗺️';
      if (hrSamples.length > 0) {
        const avgHr = Math.round(hrSamples.reduce((a, b) => a + b, 0) / hrSamples.length);
        const maxHr = maxHeartRateRecorded || Math.max(...hrSamples);
        notesText += `\n❤️ Heart Rate: Avg ${avgHr} bpm, Max ${maxHr} bpm`;
      }
      if (runSplits && runSplits.length > 0) {
        const splitsSummary = runSplits.map(s => `KM ${s.km}: ${s.durationStr} (${s.paceStr}/km)`).join(' | ');
        notesText += `\nSplits: ${splitsSummary}`;
      }
      formData.append('notes', notesText);
      formData.append('route_json', JSON.stringify(routePoints));

      const addResp = await fetch('/add', {
        method: 'POST',
        headers: { 'X-CSRFToken': csrfToken() },
        body: formData,
        redirect: 'follow'
      });

      // Extract run ID from redirect URL query param `open`. /add only ever
      // redirects with `?open=<id>` when the run actually saved; every
      // validation failure (bad pace, future date, zero distance, etc.)
      // flashes a message and redirects back with no `open` param. A missing
      // runId here means the run was rejected server-side and never saved —
      // treat it as a failure instead of claiming success, otherwise the
      // runner sees "Run saved!" for a run that silently never made it in.
      const finalUrl = addResp.url || '';
      const openMatch = finalUrl.match(/[?&]open=(\d+)/);
      const runId = openMatch ? parseInt(openMatch[1]) : null;

      if (!addResp.ok || !runId) {
        saveBtn.disabled = false;
        saveBtn.innerHTML = '<i class="fa-solid fa-floppy-disk me-2"></i>Save Run to Log';
        alert("Your run couldn't be saved — the distance, pace or date was rejected. Check the values below and try again.");
        return;
      }

      // 2. Also ensure route endpoint is synced
      if (runId && routePoints.length > 1) {
        try {
          await fetch(`/api/run/${runId}/route`, {
            method: 'POST',
            headers: {
              'Content-Type': 'application/json',
              'X-CSRFToken': csrfToken()
            },
            body: JSON.stringify({
              route: routePoints,
              total_distance_km: distKm
            })
          });
        } catch (routeErr) {
          console.warn('[LiveRun] Route sync notice:', routeErr);
        }
      }

      resetTracker();
      closeLiveRunTracker();

      if (typeof loadRuns === 'function') loadRuns();
      showToast('🎉 Run saved! Check your history to see your trail.');

    } catch (err) {
      console.error('[LiveRun] Save error:', err);
      saveBtn.disabled = false;
      saveBtn.innerHTML = '<i class="fa-solid fa-floppy-disk me-2"></i>Save Run to Log';
      alert('Could not save run. Please try again.');
    }
  };

  // ─── Open / Close / Reset ─────────────────────────────────────────────────
  window.openLiveRunTracker = function () {
    const fab = $('quickActionsFab');
    if (fab) fab.style.setProperty('display', 'none', 'important');
    const overlay = $('liveRunOverlay');
    if (!overlay) { console.error('[LiveRun] Overlay not found'); return; }
    overlay.style.display = 'flex';
    document.body.style.overflow = 'hidden';

    initSpeechSynthesis();
    initBatteryTracking();
    loadSafetySettings();
    updateVoiceCoachUI();
    updateBleHrmUI();
    setupFinishHoldListeners();
    dismissLiveRunError();
    if (!navigator.onLine) {
      const ph = $('lrtOfflineMapPlaceholder');
      if (ph) ph.style.display = 'flex';
    }
    startPreGpsWatch();

    // Initialise map after overlay is rendered
    if (typeof L !== 'undefined') {
      setTimeout(() => {
        initMap();
        if (leafletMap) leafletMap.invalidateSize();
      }, 200);
    } else {
      console.error('[LiveRun] Leaflet not loaded');
    }
  };

  window.closeLiveRunTracker = function () {
    const hasData = (routePoints && routePoints.length > 0) || totalDistanceKm > 0.005;
    const reviewOpen = $('lrtReviewOverlay') && $('lrtReviewOverlay').style.display !== 'none';
    const active = isRunning || isSimulating || isCountingDown;

    if (active || hasData || reviewOpen) {
      if (!confirm('Discard this run?')) {
        return;
      }
      if (isBeaconActive) {
        stopSafetyBeacon();
      }
      if (isSimulating) {
        clearInterval(simInterval);
        isSimulating = false;
      }
      if (watchId !== null) {
        navigator.geolocation.clearWatch(watchId);
        watchId = null;
      }
      if (timerInterval) {
        clearInterval(timerInterval);
        timerInterval = null;
      }
      cancelCountdown();
      resetTracker();
    } else {
      cancelCountdown();
      resetTracker();
    }

    if ('speechSynthesis' in window) {
      try { window.speechSynthesis.cancel(); } catch (e) {}
    }
    if (preGpsWatchId !== null) {
      navigator.geolocation.clearWatch(preGpsWatchId);
      preGpsWatchId = null;
    }

    const overlay = $('liveRunOverlay');
    if (overlay) overlay.style.display = 'none';
    document.body.style.overflow = '';

    const fab = $('quickActionsFab');
    const homeView = $('homeView');
    if (fab && homeView && homeView.style.display !== 'none') {
      fab.style.removeProperty('display');
    }
  };

  function resetTracker() {
    cancelCountdown();
    if ('speechSynthesis' in window) {
      try { window.speechSynthesis.cancel(); } catch (e) {}
    }
    hasGpsFix = false;
    if (preGpsWatchId !== null) {
      navigator.geolocation.clearWatch(preGpsWatchId);
      preGpsWatchId = null;
    }
    isRunning = false;
    isPaused = false;
    isSimulating = false;
    wasDemoRun = false;
    userPannedAway = false;
    releaseWakeLock();
    watchId = null;
    timerInterval = null;
    startTime = null;
    pausedAt = null;
    totalPausedMs = 0;
    routePoints = [];
    totalDistanceKm = 0;
    runSplits = [];
    lastCompletedKm = 0;
    lastSplitElapsedMs = 0;
    lastSplitDistanceKm = 0;
    dismissSplitToast();

    // Reset HR workout session stats
    hrSamples = [];
    maxHeartRateRecorded = 0;
    hrZoneSeconds = { 1: 0, 2: 0, 3: 0, 4: 0, 5: 0 };
    lastHrSecondTs = null;
    lastAnnouncedHrZone = null;
    if (!bleConnected) {
      currentHeartRate = null;
      if ($('lrtHrStatCol')) $('lrtHrStatCol').style.display = 'none';
    }
    if ($('lrtHeartRateSection')) $('lrtHeartRateSection').style.display = 'none';

    const locOverlay = $('lrtLocatingOverlay');
    if (locOverlay) locOverlay.classList.remove('is-hidden');
    const mapEl = $('liveRunMap');
    if (mapEl) mapEl.classList.add('lrt-map-locating');
    const ind = $('lrtGpsIndicator');
    if (ind) ind.style.display = 'none';

    if ($('lrtHeaderTitle')) {
      $('lrtHeaderTitle').innerHTML = '<i class="fa-solid fa-person-running me-2" style="color:var(--accent-lime, #22C55E);"></i>LIVE RUN';
    }
    if ($('lrtElapsed')) $('lrtElapsed').textContent = '00:00';
    if ($('lrtDistance')) $('lrtDistance').textContent = '0.00';
    if ($('lrtPace')) $('lrtPace').textContent = '--:--';
    if ($('lrtAvgPace')) $('lrtAvgPace').textContent = '--:--';
    if ($('lrtWaitingGps')) {
      $('lrtWaitingGps').style.display = '';
      $('lrtWaitingGps').textContent = '📡 Waiting for GPS fix…';
    }
    if ($('lrtStartGroup')) $('lrtStartGroup').style.display = 'flex';
    if ($('lrtActiveControlsGroup')) $('lrtActiveControlsGroup').style.display = 'none';
    if ($('lrtStartBtn')) {
      $('lrtStartBtn').style.display = '';
      $('lrtStartBtn').disabled = true;
      $('lrtStartBtn').setAttribute('aria-disabled', 'true');
    }
    if ($('lrtStartAnywayBtn')) $('lrtStartAnywayBtn').style.display = '';
    if ($('lrtGpsStatusText')) $('lrtGpsStatusText').textContent = 'GPS Ready';
    if ($('lrtPauseBtn')) {
      $('lrtPauseBtn').style.display = 'none';
      const pIcon = $('lrtPauseIcon');
      if (pIcon) pIcon.className = 'fa-solid fa-pause';
      const pLabel = $('lrtPauseLabel');
      if (pLabel) pLabel.textContent = 'Pause';
      $('lrtPauseBtn').classList.replace('btn-success', 'btn-warning');
    }
    isTouchLocked = false;
    const lIcon = $('lrtLockIcon');
    if (lIcon) lIcon.className = 'fa-solid fa-lock';
    const lLabel = $('lrtLockLabel');
    if (lLabel) lLabel.textContent = 'Lock';
    const mapEl2 = $('liveRunMap');
    if (mapEl2) mapEl2.style.pointerEvents = '';
    if ($('lrtFinishBtn')) $('lrtFinishBtn').style.display = 'none';
    if ($('lrtTimerSection')) $('lrtTimerSection').style.display = '';
    if ($('lrtLiveStatsRow')) $('lrtLiveStatsRow').style.display = 'grid';
    if ($('lrtControlsRow')) $('lrtControlsRow').style.display = 'flex';
    if ($('lrtReviewOverlay')) $('lrtReviewOverlay').style.display = 'none';
    if ($('lrtFitTrailBtn')) $('lrtFitTrailBtn').style.display = 'none';
    if ($('lrtTrailSummaryBadge')) $('lrtTrailSummaryBadge').style.display = 'none';
    if ($('lrtRecenterBtn')) $('lrtRecenterBtn').style.display = 'none';
    dismissLiveRunError();
    if (navigator.onLine) {
      const ph = $('lrtOfflineMapPlaceholder');
      if (ph) ph.style.display = 'none';
    }

    const demoBanner = $('lrtDemoBanner');
    if (demoBanner) demoBanner.style.display = 'none';
    const saveBtn = $('lrtSaveBtn');
    if (saveBtn) {
      saveBtn.disabled = false;
      saveBtn.title = '';
      saveBtn.innerHTML = '<i class="fa-solid fa-floppy-disk me-2"></i>Save Run to Log';
    }

    const simBtn = $('lrtSimulateBtn');
    if (simBtn) {
      simBtn.setAttribute('aria-pressed', 'false');
      simBtn.classList.remove('is-active');
    }

    if (routeGlowPolyline) routeGlowPolyline.setLatLngs([]);
    if (routePolyline) routePolyline.setLatLngs([]);
    if (currentMarker) { currentMarker.remove(); currentMarker = null; }
    clearTrailDecorations();
  }

  window.startLiveRun = function () {
    if (isRunning || isCountingDown) return;
    runStartCountdown(function () {
      startTracking();
    });
  };
  window.cancelLiveRunCountdown = cancelCountdown;
  window.runLiveRunCountdown = runStartCountdown;

  window.startAnywayLiveRun = function () {
    hasGpsFix = true;
    const locOverlay = $('lrtLocatingOverlay');
    if (locOverlay) locOverlay.classList.add('is-hidden');
    const mapEl = $('liveRunMap');
    if (mapEl) mapEl.classList.remove('lrt-map-locating');
    const waitingEl = $('lrtWaitingGps');
    if (waitingEl) waitingEl.style.display = 'none';
    const startBtn = $('lrtStartBtn');
    if (startBtn) {
      startBtn.disabled = false;
      startBtn.removeAttribute('aria-disabled');
    }
    const anywayBtn = $('lrtStartAnywayBtn');
    if (anywayBtn) anywayBtn.style.display = 'none';

    window.startLiveRun();
  };

  // ─── Simulation / Demo Mode ───────────────────────────────────────────────
  // Allows testing realistic live trail tracking and review trail mapping
  window.simulateLiveRunDemo = function () {
    if (isRunning || isSimulating) {
      if (!confirm('Restart and simulate a new live demo trail?')) return;
      if (isSimulating) clearInterval(simInterval);
      resetTracker();
    }

    initMap();
    triggerHaptic([35, 50, 35]);
    isSimulating = true;
    wasDemoRun = true;
    isRunning = true;
    isPaused = false;
    startTime = Date.now();
    totalPausedMs = 0;
    routePoints = [];
    totalDistanceKm = 0;
    runSplits = [];
    lastCompletedKm = 0;
    lastSplitElapsedMs = 0;
    lastSplitDistanceKm = 0;
    dismissSplitToast();

    const banner = $('lrtDemoBanner');
    if (banner) banner.style.display = 'flex';

    const simBtn = $('lrtSimulateBtn');
    if (simBtn) {
      simBtn.setAttribute('aria-pressed', 'true');
      simBtn.classList.add('is-active');
    }
    requestWakeLock();

    // Reset HR workout session stats
    hrSamples = [];
    maxHeartRateRecorded = 0;
    hrZoneSeconds = { 1: 0, 2: 0, 3: 0, 4: 0, 5: 0 };
    lastHrSecondTs = null;
    lastAnnouncedHrZone = null;
    if (!bleConnected) {
      currentHeartRate = null;
      if ($('lrtHrStatCol')) $('lrtHrStatCol').style.display = 'none';
    }
    if ($('lrtHeartRateSection')) $('lrtHeartRateSection').style.display = 'none';

    dismissLiveRunError();
    if ($('lrtWaitingGps')) $('lrtWaitingGps').style.display = 'none';
    if ($('lrtStartGroup')) $('lrtStartGroup').style.display = 'none';
    if ($('lrtActiveControlsGroup')) $('lrtActiveControlsGroup').style.display = 'flex';
    $('lrtPauseBtn').style.display = '';
    $('lrtFinishBtn').style.display = 'flex';
    $('lrtStartBtn').style.display = 'none';
    $('lrtRecenterBtn').style.display = 'flex';
    $('lrtFitTrailBtn').style.display = 'flex';

    // Pick start coordinate: user current location or fallback scenic park loop
    let centerLat = 51.505;
    let centerLng = -0.09;
    if (routePoints.length > 0) {
      centerLat = routePoints[0].lat;
      centerLng = routePoints[0].lng;
    } else if (leafletMap && leafletMap.getCenter() && leafletMap.getZoom() > 5) {
      const c = leafletMap.getCenter();
      centerLat = c.lat;
      centerLng = c.lng;
    }

    handleFirstGpsFix(centerLat, centerLng, 4);

    // Generate ~35 realistic running path points forming a loop (~1.6 km)
    const totalSteps = 36;
    const simPoints = [];
    const radiusLat = 0.0055;
    const radiusLng = 0.0075;

    for (let i = 0; i < totalSteps; i++) {
      const angle = (i / (totalSteps - 1)) * 2 * Math.PI;
      // Add subtle curve perturbation for natural trail look
      const perturbation = 1 + 0.15 * Math.sin(angle * 3);
      const lat = centerLat + radiusLat * Math.sin(angle) * perturbation;
      const lng = centerLng + radiusLng * Math.cos(angle) * perturbation;
      simPoints.push({ lat, lng });
    }

    let stepIndex = 0;
    timerInterval = setInterval(updateUI, 1000);

    simInterval = setInterval(() => {
      if (stepIndex >= simPoints.length) {
        clearInterval(simInterval);
        finishLiveRun();
        return;
      }
      const pt = simPoints[stepIndex++];

      // Simulate realistic athletic HR ramp during demo
      const progress = stepIndex / totalSteps;
      let simHr;
      if (progress < 0.25) {
        simHr = Math.round(118 + progress * 50); // 118 -> 130 bpm (Zone 1/2)
      } else if (progress < 0.75) {
        simHr = Math.round(130 + (progress - 0.25) * 44); // 130 -> 152 bpm (Zone 2/3)
      } else {
        simHr = Math.round(152 + (progress - 0.75) * 60); // 152 -> 167 bpm (Zone 4)
      }
      if (bleConnected) {
        handleHeartRateReading(simHr);
      } else {
        hrSamples.push(simHr);
        if (simHr > maxHeartRateRecorded) maxHeartRateRecorded = simHr;
      }

      onPosition({ coords: { latitude: pt.lat, longitude: pt.lng } });
    }, 120);
  };

  // ─── Toast helper ─────────────────────────────────────────────────────────
  function showToast(msg) {
    if (typeof window.showSuccessToast === 'function') { window.showSuccessToast(msg); return; }
    const t = document.createElement('div');
    t.textContent = msg;
    Object.assign(t.style, {
      position: 'fixed', bottom: '80px', left: '50%', transform: 'translateX(-50%)',
      background: '#10b981', color: '#fff', padding: '10px 20px', borderRadius: '20px',
      zIndex: '9999', fontWeight: '600', boxShadow: '0 4px 12px rgba(0,0,0,.4)',
      transition: 'opacity .4s'
    });
    document.body.appendChild(t);
    setTimeout(() => { t.style.opacity = '0'; setTimeout(() => t.remove(), 400); }, 3000);
  }

  // ─── Route View Map (History Modal) ───────────────────────────────────────
  let viewMap = null;
  let viewBounds = null;
  let currentViewRunId = null;
  let currentViewRoutePoints = [];

  // These panels use Bootstrap's d-flex (display: flex !important), which beats a
  // plain style.display = 'none' — so hide them with an important inline rule.
  // The modal animates open, so the map is first sized while it is still small:
  // resize it and fit the route again once it has settled.
  function refitViewMap() {
    if (!viewMap) return;
    viewMap.invalidateSize();
    if (viewBounds && viewBounds.isValid()) viewMap.fitBounds(viewBounds, { padding: [40, 40] });
  }

  function setRouteModalPanel(id, visible) {
    const el = $(id);
    if (!el) return;
    if (visible) {
      el.style.removeProperty('display');
    } else {
      el.style.setProperty('display', 'none', 'important');
    }
  }

  window.viewRunRoute = async function (runId) {
    currentViewRunId = runId;
    currentViewRoutePoints = [];
    const modal = $('routeViewModal');
    if (!modal) return;

    const bsModal = bootstrap.Modal.getOrCreateInstance(modal);
    bsModal.show();

    setRouteModalPanel('routeViewLoading', true);
    setRouteModalPanel('routeViewMapContainer', false);
    setRouteModalPanel('routeViewError', false);

    try {
      const resp = await fetch(`/api/run/${runId}/route`, {
        headers: { 'X-CSRFToken': csrfToken() }
      });
      if (!resp.ok) throw new Error('No route data');
      const data = await resp.json();
      const points = data.route || [];
      if (points.length < 2) throw new Error('Route too short');

      currentViewRoutePoints = points;

      setRouteModalPanel('routeViewLoading', false);
      setRouteModalPanel('routeViewMapContainer', true);

      if (!viewMap) {
        viewMap = L.map('routeViewMap', { zoomControl: true });
        L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
          attribution: '© OpenStreetMap contributors', maxZoom: 19
        }).addTo(viewMap);
      } else {
        viewMap.eachLayer(layer => { if (!(layer instanceof L.TileLayer)) viewMap.removeLayer(layer); });
      }

      const latlngs = points.map(p => [p.lat, p.lng]);

      // Green trail, with the fastest kilometre painted red (live-tracked runs only)
      const viewRange = getFastestRangeForRun(runId);
      const viewRuns = splitRouteByFastest(points, viewRange ? viewRange.startKm : null, viewRange ? viewRange.endKm : null);
      const poly = L.featureGroup();
      viewRuns.forEach(r => {
        if (r.pts.length < 2) return;
        L.polyline(r.pts.map(p => [p.lat, p.lng]), {
          color: r.type === 'fast' ? '#EF4444' : '#22C55E',
          weight: 5,
          opacity: 1,
          lineCap: 'round',
          lineJoin: 'round'
        }).addTo(poly);
      });
      poly.addTo(viewMap);
      const legendEl = $('routeViewLegendFast');
      if (legendEl) legendEl.style.display = viewRange ? 'inline-flex' : 'none';

      // Start & Finish Markers
      createStartMarker(latlngs[0][0], latlngs[0][1]).addTo(viewMap);
      createFinishMarker(latlngs[latlngs.length - 1][0], latlngs[latlngs.length - 1][1]).addTo(viewMap);

      // Kilometer split markers
      const splits = getKmSplitPoints(points);
      splits.forEach(s => {
        createSplitMarker(s.km, s.lat, s.lng).addTo(viewMap);
      });

      viewBounds = poly.getBounds();
      viewMap.fitBounds(viewBounds, { padding: [40, 40] });
      setTimeout(() => refitViewMap(), 200);

      // Stats
      $('rvDistance').textContent = (data.total_distance_km || 0).toFixed(2) + ' km';
      $('rvPoints').textContent = points.length + ' GPS points';

    } catch (err) {
      setRouteModalPanel('routeViewLoading', false);
      setRouteModalPanel('routeViewError', true);
      console.warn('[LiveRun] Route view error:', err);
    }
  };

  // Invalidate map size when modal is shown
  document.addEventListener('shown.bs.modal', function (e) {
    if (e.target.id === 'routeViewModal' && viewMap) {
      setTimeout(() => refitViewMap(), 150);
    }
  });

  // Handle GPS route deletion from route modal
  document.addEventListener('DOMContentLoaded', function () {
    const deleteBtn = $('deleteRouteBtn');
    if (deleteBtn) {
      deleteBtn.onclick = async () => {
        if (!currentViewRunId) return;
        if (!confirm('Are you sure you want to permanently delete the GPS route for this run? Running distance and duration will remain saved.')) {
          return;
        }
        deleteBtn.disabled = true;
        deleteBtn.innerHTML = '<span class="spinner-border spinner-border-sm me-1"></span> Deleting…';
        try {
          const resp = await fetch(`/api/run/${currentViewRunId}/route`, {
            method: 'DELETE',
            headers: { 'X-CSRFToken': csrfToken() }
          });
          const res = await resp.json();
          if (resp.ok && res.success) {
            routeCache[currentViewRunId] = false;
            const mapBtn = document.querySelector(`.run-map-btn[data-run-id="${currentViewRunId}"]`);
            if (mapBtn) mapBtn.style.setProperty('display', 'none', 'important');
            const modalEl = document.getElementById('routeViewModal');
            if (modalEl) {
              const m = bootstrap.Modal.getInstance(modalEl);
              if (m) m.hide();
            }
            showToast('GPS route deleted.');
          } else {
            alert(res.error || 'Failed to delete route.');
          }
        } catch (err) {
          alert('Error deleting route.');
        } finally {
          deleteBtn.disabled = false;
          deleteBtn.innerHTML = '<i class="fas fa-trash-alt"></i> Delete GPS Route';
        }
      };
    }
  });

  // ─── RUN CARD INSIGHTS: MINI TRAIL SVG & REAL GPS NORMALIZATION ─────────
  function renderMiniTrailSvg(container, points, range) {
    if (!container || !points || points.length < 2) return;
    const lats = points.map(p => p.lat);
    const lngs = points.map(p => p.lng);
    const minLat = Math.min(...lats);
    const maxLat = Math.max(...lats);
    const minLng = Math.min(...lngs);
    const maxLng = Math.max(...lngs);

    const latRange = Math.max(0.0001, maxLat - minLat);
    const lngRange = Math.max(0.0001, maxLng - minLng);

    const pad = 24;
    const w = 320;
    const h = 135;
    const drawW = w - pad * 2;
    const drawH = h - pad * 2;

    const toXY = p => [
      pad + ((p.lng - minLng) / lngRange) * drawW,
      pad + (1 - ((p.lat - minLat) / latRange)) * drawH
    ];
    const pathOf = pts => 'M ' + pts.map(toXY).map(c => `${c[0].toFixed(1)} ${c[1].toFixed(1)}`).join(' L ');

    const runs = splitRouteByFastest(points, range ? range.startKm : null, range ? range.endKm : null);
    const paths = runs.filter(r => r.pts.length > 1).map(r =>
      `<path d="${pathOf(r.pts)}" fill="none" stroke="${r.type === 'fast' ? '#EF4444' : '#22C55E'}" stroke-width="${r.type === 'fast' ? 4 : 3.5}" stroke-linecap="round" stroke-linejoin="round" />`
    ).join('');

    const startPt = toXY(points[0]);
    const finishPt = toXY(points[points.length - 1]);

    container.innerHTML = `
      <svg width="100%" height="100%" viewBox="0 0 ${w} ${h}" preserveAspectRatio="xMidYMid meet" style="display:block; overflow:visible;" role="img" aria-label="Route trail">
        ${paths}
        <circle cx="${startPt[0].toFixed(1)}" cy="${startPt[1].toFixed(1)}" r="5" fill="#22C55E" stroke="#FFFFFF" stroke-width="2" />
        <circle cx="${finishPt[0].toFixed(1)}" cy="${finishPt[1].toFixed(1)}" r="5" fill="#111827" stroke="#FFFFFF" stroke-width="2" />
      </svg>
    `;
  }

  // Real splits only exist for runs recorded with the live tracker: it writes a
  // "Splits: KM 1: 06:04 (6:04/km) | ..." line into the notes. Manual and
  // imported runs have no such line, so they get no splits at all.
  function parseSavedSplits(notes, distKm) {
    const splits = [];
    const match = (notes || '').match(/Splits:\s*(.+)$/m);
    if (!match || !match[1]) return splits;
    match[1].split('|').map(t => t.trim()).filter(Boolean).forEach(tok => {
      const m = tok.match(/KM\s*([\d.]+):\s*([\d:]+)\s*\(([\d:]+)\/km\)/i);
      if (!m) return;
      const kmVal = parseFloat(m[1]);
      const pParts = m[3].split(':');
      const paceMin = parseInt(pParts[0], 10) + (parseInt(pParts[1], 10) / 60);
      splits.push({
        km: kmVal,
        isPartial: kmVal !== Math.floor(kmVal),
        distKm: kmVal === Math.floor(kmVal) ? 1.0 : Number((kmVal - Math.floor(kmVal)).toFixed(2)),
        durationStr: m[2],
        paceStr: m[3],
        paceMinPerKm: paceMin,
        isFastest: false
      });
    });

    // The tracker labels a final partial split with a whole number, so work out
    // its real length from the total distance.
    if (splits.length > 0 && distKm > 0) {
      const last = splits[splits.length - 1];
      const remainder = Number((distKm - (splits.length - 1)).toFixed(2));
      if (!last.isPartial && remainder > 0.01 && remainder < 0.98) {
        last.isPartial = true;
        last.distKm = remainder;
      }
    }

    // Fastest split: a sliver of a kilometre shouldn't win on pace alone.
    const minCompare = distKm < 0.5 ? 0.01 : 0.2;
    let best = Infinity;
    let bestIdx = -1;
    splits.forEach((s, i) => {
      if (s.distKm >= minCompare && s.paceMinPerKm > 0 && s.paceMinPerKm < best) {
        best = s.paceMinPerKm;
        bestIdx = i;
      }
    });
    if (bestIdx !== -1 && splits.length > 1) splits[bestIdx].isFastest = true;
    return splits;
  }

  // Used by the share card (index.html) to show the same real splits as the run card.
  window.RRParseSavedSplits = parseSavedSplits;

  function getFastestRangeForRun(runId) {
    const el = document.getElementById(`splitsList-${runId}`);
    if (!el) return null;
    const distKm = parseFloat(el.dataset.distance) || 0;
    return fastestRangeFromSplits(parseSavedSplits(el.dataset.notes || '', distKm));
  }

  // ─── RUN CARD INSIGHTS: PER-KM SPLITS & TRAIL PREVIEW ─────────────────────
  window.renderRunCardInsights = async function (runId) {
    const splitsList = document.getElementById(`splitsList-${runId}`);
    if (!splitsList) return;

    if (splitsList.dataset.loaded === 'true') return;

    const splitsBadge = document.getElementById(`splitsBadge-${runId}`);
    const splitsContainer = document.getElementById(`runSplitsContainer-${runId}`);
    const trailSvgContainer = document.getElementById(`trailSvgContainer-${runId}`);

    const distKm = parseFloat(splitsList.dataset.distance) || 0;
    const splits = parseSavedSplits(splitsList.dataset.notes || '', distKm);

    if (splits.length > 0) {
      const fastest = splits.find(s => s.isFastest);
      if (splitsBadge) {
        splitsBadge.innerHTML = fastest
          ? `Fastest <strong>${fastest.paceStr}</strong> /km`
          : '';
      }

      const paces = splits.map(s => s.paceMinPerKm).filter(p => p > 0);
      const fastestPace = Math.min(...paces);
      const slowestPace = Math.max(...paces);
      const paceRange = Math.max(0.1, slowestPace - fastestPace);

      splitsList.innerHTML = splits.map(s => {
        const perfRatio = 1 - ((s.paceMinPerKm - fastestPace) / (paceRange * 1.4));
        const barWidth = Math.max(25, Math.min(100, Math.round(perfRatio * 100)));
        return `
          <div class="split-row${s.isFastest ? ' is-fastest' : ''}">
            <span class="split-km">${Math.floor(s.km)}${s.isPartial ? `<small>${s.distKm} km</small>` : ''}</span>
            <span class="split-bar"><span style="width:${barWidth}%"></span></span>
            <span class="split-time">${s.durationStr}</span>
            <span class="split-pace">${s.paceStr}<small>/km</small></span>
          </div>`;
      }).join('');
      if (splitsContainer) splitsContainer.style.display = 'block';
    } else if (splitsContainer) {
      splitsContainer.style.display = 'none';
    }

    splitsList.dataset.loaded = 'true';

    // Route preview: green trail, fastest kilometre in red
    if (trailSvgContainer) {
      let routePointsData = routeCache[runId];
      if (routePointsData === undefined) {
        try {
          const resp = await fetch(`/api/run/${runId}/route`, {
            headers: { 'X-CSRFToken': csrfToken() }
          });
          if (resp.ok) {
            const data = await resp.json();
            routePointsData = data.route || [];
            routeCache[runId] = routePointsData;
          } else {
            routeCache[runId] = null;
          }
        } catch (err) {
          routeCache[runId] = null;
        }
      }

      const trailSection = document.getElementById(`runTrailContainer-${runId}`);
      if (routePointsData && routePointsData.length > 1) {
        const range = fastestRangeFromSplits(splits);
        renderMiniTrailSvg(trailSvgContainer, routePointsData, range);
        const legendFast = document.getElementById(`trailLegendFast-${runId}`);
        if (legendFast) legendFast.style.display = range ? 'inline-flex' : 'none';
        if (trailSection) trailSection.style.display = '';
      } else {
        // No GPS route (manual / imported run): nothing to draw or share as a trail
        if (trailSection) trailSection.style.display = 'none';
        const shareTrailBtn = document.getElementById(`shareTrailBtn-${runId}`);
        if (shareTrailBtn) shareTrailBtn.style.display = 'none';
      }
    }
  };

  // ─── OPEN TRAIL STORY MODAL FROM RUN CARD ────────────────────────────────
  window.openRunTrailStory = async function (runId) {
    const splitsList = document.getElementById(`splitsList-${runId}`);
    const distKm = splitsList ? parseFloat(splitsList.dataset.distance) : 0;
    const timeMin = splitsList ? parseFloat(splitsList.dataset.time) : 0;
    const totalMs = Math.round(timeMin * 60000);
    const paceStr = splitsList ? (splitsList.dataset.pace || fmtPace(distKm, totalMs)) : '--:--';
    const cal = (splitsList && splitsList.dataset.calories) || '0';

    let points = routeCache[runId];
    if (points === undefined) {
      try {
        const resp = await fetch(`/api/run/${runId}/route`, {
          headers: { 'X-CSRFToken': csrfToken() }
        });
        if (resp.ok) {
          const d = await resp.json();
          points = d.route || [];
          routeCache[runId] = points;
        }
      } catch (e) {
        points = [];
      }
    }

    const runCard = splitsList ? splitsList.closest('.run-card-modern') : null;
    const dateStr = runCard ? (runCard.querySelector('.rc-date')?.textContent?.trim() || '') : '';
    const username = (window.userData && window.userData.username) || (document.getElementById('profileUsername')?.textContent?.trim() || 'runner').replace('@', '');

    window.openTrailShareModal({
      runId: runId,
      distKm: distKm,
      timeStr: fmtDuration(totalMs),
      paceStr: paceStr,
      cal: cal,
      points: points || [],
      username: username,
      date: dateStr
    });
  };

  // Auto-render insights & show Map button when run card expands
  const routeCache = {};
  document.addEventListener('show.bs.collapse', function (e) {
    const el = e.target;
    if (!el || !el.id || !el.id.startsWith('runCardDetails-')) return;
    const runId = parseInt(el.id.replace('runCardDetails-', ''), 10);
    if (!runId) return;

    if (window.renderRunCardInsights) {
      window.renderRunCardInsights(runId);
    }
  });

  function showMapBtn(runId) {
    const btn = document.querySelector(`.run-map-btn[data-run-id="${runId}"]`);
    if (btn) btn.style.setProperty('display', 'flex', 'important');
  }

  // ═══════════════════════════════════════════════════════════════════════════
  // ─── TRAIL SHARE MODAL & VISUAL TRAIL ART SHAPES ────────────────────────────
  // ═══════════════════════════════════════════════════════════════════════════

  // Continuous visual trail art geometries (normalized in 400x400 space)
  const TRAIL_SHAPES = {
    // 1. THUMB 👍: Recognizable continuous thumbs-up gesture running trail
    thumb: {
      d: 'M 130 330 L 130 250 C 130 190, 138 130, 150 90 C 158 65, 175 48, 192 48 C 208 48, 220 62, 222 85 C 224 110, 220 145, 222 170 C 223 178, 230 182, 238 180 C 255 174, 280 174, 292 182 C 302 189, 298 202, 282 206 C 264 210, 248 208, 238 210 C 258 212, 284 214, 294 224 C 302 232, 296 244, 280 248 C 262 252, 246 250, 236 252 C 254 254, 278 256, 286 266 C 294 274, 288 284, 274 288 C 258 292, 244 290, 234 292 C 248 294, 268 298, 272 308 C 276 316, 268 326, 252 328 C 230 330, 200 332, 170 332 L 130 330 Z',
      start: [130, 330],
      finish: [168, 332]
    },
    // 2. HEART ❤️: Continuous heart-shaped running trail
    heart: {
      d: 'M 200 335 C 120 260, 60 185, 60 130 C 60 75, 115 50, 170 75 C 188 85, 196 102, 200 112 C 204 102, 212 85, 230 75 C 285 50, 340 75, 340 130 C 340 185, 280 260, 200 335 Z',
      start: [194, 332],
      finish: [206, 332]
    },
    // 3. SQUARE ⬛: Geometrically recognizable square running trail with 4 crisp sides
    square: {
      d: 'M 80 80 L 320 80 L 320 320 L 80 320 Z',
      start: [80, 80],
      finish: [80, 100]
    },
    // 4. OVAL ⬭: Smooth athletic stadium oval running track trail
    oval: {
      d: 'M 130 100 L 270 100 C 325 100, 350 145, 350 200 C 350 255, 325 300, 270 300 L 130 300 C 75 300, 50 255, 50 200 C 50 145, 75 100, 130 100 Z',
      start: [130, 100],
      finish: [120, 100]
    }
  };

  // ─── Privacy Filter Helper (Visual only — never modifies raw GPS data) ─────
  function applyGpsPrivacyFilter(points) {
    if (!points || points.length < 8) return points;
    // Trim approximately 10% from start and 10% from end for home/office concealment
    const trimCount = Math.max(1, Math.floor(points.length * 0.1));
    if (points.length <= trimCount * 2 + 2) return points;
    return points.slice(trimCount, points.length - trimCount);
  }

  function generateTrailSvg(points, shapeName, w, h, options) {
    w = w || 400;
    h = h || 400;
    shapeName = shapeName || selectedTrailShape || 'thumb';
    options = options || {};

    const isTransparent = Boolean(options.transparent);
    const trailColor = options.trailColor || (isTransparent ? stickerTrailColor : 'green');
    const showMarkers = options.showMarkers !== undefined ? options.showMarkers : (isTransparent ? stickerShowMarkers : true);
    const privacyFilter = Boolean(options.privacyFilter);

    const isCreativeShape = shapeName !== 'real' && TRAIL_SHAPES[shapeName];

    let pathD = '';
    let startPt = [80, 80];
    let endPt = [320, 320];
    let splitSvg = '';

    if (isCreativeShape) {
      // Use clean continuous shape geometry
      const shapeConfig = TRAIL_SHAPES[shapeName];
      pathD = shapeConfig.d;
      startPt = shapeConfig.start;
      endPt = shapeConfig.finish;
      splitSvg = '';
    } else {
      // Real recorded GPS route
      let rawPoints = points || [];
      if (privacyFilter && rawPoints.length > 8) {
        rawPoints = applyGpsPrivacyFilter(rawPoints);
      }

      if (!rawPoints || rawPoints.length < 2) {
        pathD = 'M 100 280 C 120 180, 200 120, 280 200 S 320 100, 260 80';
        startPt = [100, 280];
        endPt = [260, 80];
      } else {
        let minLat = Infinity, maxLat = -Infinity, minLng = Infinity, maxLng = -Infinity;
        rawPoints.forEach(p => {
          if (p.lat < minLat) minLat = p.lat;
          if (p.lat > maxLat) maxLat = p.lat;
          if (p.lng < minLng) minLng = p.lng;
          if (p.lng > maxLng) maxLng = p.lng;
        });

        const avgLat = ((minLat + maxLat) / 2) * (Math.PI / 180);
        const cosLat = Math.cos(avgLat);
        const dLat = Math.max(0.0001, maxLat - minLat);
        const dLng = Math.max(0.0001, (maxLng - minLng) * cosLat);

        const usableW = 260;
        const usableH = 260;
        const scale = Math.min(usableW / dLng, usableH / dLat);
        const centerLat = (minLat + maxLat) / 2;
        const centerLng = (minLng + maxLng) / 2;

        function toScreen(lat, lng) {
          const x = 200 + (lng - centerLng) * cosLat * scale;
          const y = 200 - (lat - centerLat) * scale;
          return [Math.round(x * 10) / 10, Math.round(y * 10) / 10];
        }

        const screenCoords = rawPoints.map(p => toScreen(p.lat, p.lng));
        pathD = screenCoords.map((c, i) => (i === 0 ? `M ${c[0]} ${c[1]}` : `L ${c[0]} ${c[1]}`)).join(' ');
        startPt = screenCoords[0];
        endPt = screenCoords[screenCoords.length - 1];

        if (showMarkers) {
          const splits = getKmSplitPoints(rawPoints);
          splitSvg = splits.map(s => {
            const [sx, sy] = toScreen(s.lat, s.lng);
            return `<g transform="translate(${sx},${sy})">
              <circle r="10" fill="#111827" stroke="${trailColor === 'white' ? '#ffffff' : '#10b981'}" stroke-width="2"/>
              <text y="3.5" font-size="9" font-weight="800" fill="#ffffff" text-anchor="middle" font-family="'Inter', sans-serif">${s.km}</text>
            </g>`;
          }).join('');
        }
      }
    }

    const coreStroke = trailColor === 'white' ? '#ffffff' : '#10b981';
    const casingStroke = trailColor === 'white' ? 'rgba(255, 255, 255, 0.45)' : 'rgba(16, 185, 129, 0.45)';

    let markersSvg = '';
    if (showMarkers) {
      markersSvg = `
        <!-- Start Marker (Green) -->
        <g transform="translate(${startPt[0]},${startPt[1]})" style="filter:drop-shadow(0 2px 8px rgba(0,0,0,0.85));">
          <circle r="13" fill="rgba(16,185,129,0.3)"/>
          <circle r="7.5" fill="#10b981" stroke="#ffffff" stroke-width="2.5"/>
          <text y="-14" font-size="9" font-weight="800" fill="#10b981" text-anchor="middle" font-family="'Inter', sans-serif">START</text>
        </g>

        <!-- Finish Marker (Red) -->
        <g transform="translate(${endPt[0]},${endPt[1]})" style="filter:drop-shadow(0 2px 8px rgba(0,0,0,0.85));">
          <circle r="13" fill="rgba(239,68,68,0.3)"/>
          <circle r="7.5" fill="#ef4444" stroke="#ffffff" stroke-width="2.5"/>
          <text y="-14" font-size="9" font-weight="800" fill="#ef4444" text-anchor="middle" font-family="'Inter', sans-serif">FINISH</text>
        </g>
      `;
    }

    if (isTransparent) {
      // 100% PURE TRANSPARENT ALPHA CHANNEL SVG — Zero background rects, zero opaque fills
      return `<svg width="100%" height="100%" viewBox="0 0 400 400" xmlns="http://www.w3.org/2000/svg" style="background:transparent!important;">
        <defs>
          <filter id="stkGlow_${w}_${shapeName}_${trailColor}" x="-25%" y="-25%" width="150%" height="150%">
            <feGaussianBlur stdDeviation="6" result="blur"/>
            <feComposite in="SourceGraphic" in2="blur" operator="over"/>
          </filter>
        </defs>

        <!-- Glowing casing polyline -->
        <path d="${pathD}" fill="none" stroke="${casingStroke}" stroke-width="14" stroke-linecap="round" stroke-linejoin="round" filter="url(#stkGlow_${w}_${shapeName}_${trailColor})"/>
        <!-- Core trail polyline with drop shadow for photo legibility -->
        <path d="${pathD}" fill="none" stroke="${coreStroke}" stroke-width="6" stroke-linecap="round" stroke-linejoin="round" style="filter:drop-shadow(0 4px 12px rgba(0,0,0,0.85));"/>

        ${splitSvg}
        ${markersSvg}
      </svg>`;
    }

    // Standard Story Card SVG with dark athletic terrain canvas
    return `<svg width="100%" height="100%" viewBox="0 0 400 400" xmlns="http://www.w3.org/2000/svg">
      <defs>
        <radialGradient id="tBgGrad_${w}_${shapeName}" cx="50%" cy="50%" r="55%">
          <stop offset="0%" stop-color="#141c27"/>
          <stop offset="60%" stop-color="#0a1017"/>
          <stop offset="100%" stop-color="#06090e"/>
        </radialGradient>
        <pattern id="tGrid_${w}_${shapeName}" width="40" height="40" patternUnits="userSpaceOnUse">
          <path d="M 40 0 L 0 0 0 40" fill="none" stroke="rgba(255,255,255,0.035)" stroke-width="1"/>
        </pattern>
        <filter id="tGlow_${w}_${shapeName}" x="-20%" y="-20%" width="140%" height="140%">
          <feGaussianBlur stdDeviation="6" result="blur"/>
          <feComposite in="SourceGraphic" in2="blur" operator="over"/>
        </filter>
      </defs>

      <!-- Dark athletic terrain canvas -->
      <rect width="400" height="400" rx="20" fill="url(#tBgGrad_${w}_${shapeName})"/>
      <rect width="400" height="400" rx="20" fill="url(#tGrid_${w}_${shapeName})"/>

      <!-- Subtle background compass accents -->
      <circle cx="200" cy="200" r="145" fill="none" stroke="rgba(16,185,129,0.06)" stroke-width="1.5" stroke-dasharray="4 6"/>
      <circle cx="200" cy="200" r="80" fill="none" stroke="rgba(16,185,129,0.06)" stroke-width="1.5" stroke-dasharray="4 6"/>

      <!-- Glowing casing polyline -->
      <path d="${pathD}" fill="none" stroke="rgba(16, 185, 129, 0.45)" stroke-width="13" stroke-linecap="round" stroke-linejoin="round" filter="url(#tGlow_${w}_${shapeName})"/>
      <!-- Core neon polyline -->
      <path d="${pathD}" fill="none" stroke="#10b981" stroke-width="5.5" stroke-linecap="round" stroke-linejoin="round"/>

      <!-- Kilometer Splits (for real route) -->
      ${splitSvg}

      <!-- Start Marker -->
      <g transform="translate(${startPt[0]},${startPt[1]})">
        <circle r="13" fill="rgba(16,185,129,0.3)"/>
        <circle r="7.5" fill="#10b981" stroke="#ffffff" stroke-width="2.5"/>
        <text y="-14" font-size="9" font-weight="800" fill="#10b981" text-anchor="middle" font-family="'Inter', sans-serif">START</text>
      </g>

      <!-- Finish Marker -->
      <g transform="translate(${endPt[0]},${endPt[1]})">
        <circle r="13" fill="rgba(239,68,68,0.3)"/>
        <circle r="7.5" fill="#ef4444" stroke="#ffffff" stroke-width="2.5"/>
        <text y="-14" font-size="9" font-weight="800" fill="#ef4444" text-anchor="middle" font-family="'Inter', sans-serif">FINISH</text>
      </g>
    </svg>`;
  }

  function updateStickerElementsVisibility() {
    const isSticker = selectedTrailMode !== 'card';

    // Preview elements
    const transparentBadge = $('tscTransparentBadge');
    if (transparentBadge) transparentBadge.style.display = isSticker ? 'inline-block' : 'none';

    const brandingEl = $('tscBranding');
    if (brandingEl) brandingEl.style.display = (isSticker && !stickerShowBranding) ? 'none' : 'flex';

    const dateEl = $('tscRunDate');
    if (dateEl) dateEl.style.display = (isSticker && !stickerShowDate) ? 'none' : 'block';

    const statsGrid = $('tscStatsGrid');
    if (statsGrid) statsGrid.style.display = (isSticker && !stickerShowStats) ? 'none' : 'grid';

    const calBox = $('tscCalBox');
    if (calBox) calBox.style.display = (isSticker && !stickerShowCalories) ? 'none' : 'block';

    // Export sticker elements
    document.querySelectorAll('.stkExportBranding').forEach(el => {
      el.style.display = stickerShowBranding ? 'flex' : 'none';
    });
    document.querySelectorAll('.stkExportRunDate').forEach(el => {
      el.style.display = stickerShowDate ? 'block' : 'none';
    });
    document.querySelectorAll('.stkExportStatsBar').forEach(el => {
      el.style.display = stickerShowStats ? 'flex' : 'none';
    });
    document.querySelectorAll('.stkExportCalBox').forEach(el => {
      el.style.display = stickerShowCalories ? 'block' : 'none';
    });
  }

  function updateAllTrailVisualizations() {
    const pts = (trailShareData && trailShareData.points) ? trailShareData.points : (typeof routePoints !== 'undefined' && routePoints ? routePoints : []);
    const isSticker = selectedTrailMode !== 'card';

    // 1. Preview SVG
    const previewOptions = {
      transparent: isSticker,
      trailColor: stickerTrailColor,
      showMarkers: stickerShowMarkers,
      privacyFilter: (selectedTrailMode === 'transparent' && stickerPrivacyFilter)
    };
    const activeShape = (selectedTrailMode === 'transparent') ? 'real' : selectedTrailShape;
    const previewSvg = generateTrailSvg(pts, activeShape, 400, 400, previewOptions);
    if ($('trailSvgContainer')) $('trailSvgContainer').innerHTML = previewSvg;

    // 2. Card High-Res Exports
    const storyCardSvg = generateTrailSvg(pts, selectedTrailShape, 860, 860, { transparent: false, trailColor: 'green', showMarkers: true });
    const postCardSvg = generateTrailSvg(pts, selectedTrailShape, 720, 720, { transparent: false, trailColor: 'green', showMarkers: true });
    if ($('exportStorySvgContainer')) $('exportStorySvgContainer').innerHTML = storyCardSvg;
    if ($('exportPostSvgContainer')) $('exportPostSvgContainer').innerHTML = postCardSvg;

    // 3. Sticker High-Res Exports (Pure Transparent Alpha Channel)
    const stickerOptions = {
      transparent: true,
      trailColor: stickerTrailColor,
      showMarkers: stickerShowMarkers,
      privacyFilter: (selectedTrailMode === 'transparent' && stickerPrivacyFilter)
    };
    const stickerShape = (selectedTrailMode === 'transparent') ? 'real' : selectedTrailShape;
    const stickerStorySvg = generateTrailSvg(pts, stickerShape, 920, 920, stickerOptions);
    const stickerPostSvg = generateTrailSvg(pts, stickerShape, 760, 760, stickerOptions);
    if ($('stkStorySvgContainer')) $('stkStorySvgContainer').innerHTML = stickerStorySvg;
    if ($('stkPostSvgContainer')) $('stkPostSvgContainer').innerHTML = stickerPostSvg;

    // 4. Update preview card appearance (checkerboard if sticker)
    const previewCard = $('trailPreviewCard');
    if (previewCard) {
      if (isSticker) {
        previewCard.classList.add('preview-checkerboard');
      } else {
        previewCard.classList.remove('preview-checkerboard');
      }
    }

    // 5. Update visibility of branding, date, stats, cal based on toggles
    updateStickerElementsVisibility();
  }

  window.openTrailShareModal = function (data) {
    data = data || {};
    if (!data.points || data.points.length === 0) {
      if (typeof routePoints !== 'undefined' && routePoints && routePoints.length > 0) {
        data.points = routePoints;
      } else if (typeof currentViewRoutePoints !== 'undefined' && currentViewRoutePoints && currentViewRoutePoints.length > 0) {
        data.points = currentViewRoutePoints;
      } else {
        data.points = [];
      }
    }

    trailShareData = data;
    selectedTrailShape = selectedTrailShape || 'thumb';
    selectedTrailFormat = selectedTrailFormat || 'story';
    selectedTrailMode = selectedTrailMode || 'card';

    const username = data.username || (document.getElementById('profileUsername')?.textContent?.trim() || 'runner').replace('@', '');
    const dateStr = data.date || new Date().toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric' });

    // Populate Modal Preview text
    if ($('tscRunnerName')) $('tscRunnerName').textContent = '@' + username;
    if ($('tscRunDate')) $('tscRunDate').textContent = dateStr;
    if ($('tscDist')) $('tscDist').textContent = Number(data.distKm).toFixed(2);
    if ($('tscTime')) $('tscTime').textContent = data.timeStr || '00:00';
    if ($('tscPace')) $('tscPace').textContent = data.paceStr || '--:--';
    if ($('tscCal')) $('tscCal').textContent = data.cal || '0';

    // Populate Card Export Containers text
    document.querySelectorAll('.exportRunnerName').forEach(el => el.textContent = '@' + username);
    document.querySelectorAll('.exportRunDate').forEach(el => el.textContent = dateStr);
    document.querySelectorAll('.exportDist').forEach(el => el.textContent = Number(data.distKm).toFixed(2));
    document.querySelectorAll('.exportTime').forEach(el => el.textContent = data.timeStr || '00:00');
    document.querySelectorAll('.exportPace').forEach(el => el.textContent = data.paceStr || '--:--');
    document.querySelectorAll('.exportCal').forEach(el => el.textContent = data.cal || '0');

    // Populate Sticker Export Containers text
    document.querySelectorAll('.stkExportRunnerName').forEach(el => el.textContent = '@' + username);
    document.querySelectorAll('.stkExportRunDate').forEach(el => el.textContent = dateStr);
    document.querySelectorAll('.stkExportDist').forEach(el => el.textContent = Number(data.distKm).toFixed(2));
    document.querySelectorAll('.stkExportTime').forEach(el => el.textContent = data.timeStr || '00:00');
    document.querySelectorAll('.stkExportPace').forEach(el => el.textContent = data.paceStr || '--:--');
    document.querySelectorAll('.stkExportCal').forEach(el => el.textContent = data.cal || '0');

    // Update active mode, format & shape
    selectTrailMode(selectedTrailMode);
    applyTrailFormat(selectedTrailFormat);
    applyTrailShape(selectedTrailShape);

    // Show modal
    const overlay = $('trailShareOverlay');
    if (overlay) overlay.classList.add('active');
  };

  window.selectTrailMode = function (mode) {
    if (typeof mode !== 'string') {
      if (mode && mode.target) {
        const btn = mode.target.closest('[data-mode]');
        mode = btn ? btn.getAttribute('data-mode') : null;
      } else if (this && this.getAttribute) {
        mode = this.getAttribute('data-mode');
      }
    }
    if (!mode) return;
    selectedTrailMode = mode;

    // Update Mode button active classes
    const buttons = document.querySelectorAll('#trailModeSelector .btn-mode-pill');
    buttons.forEach(btn => {
      if (btn.getAttribute('data-mode') === mode) {
        btn.classList.add('active');
      } else {
        btn.classList.remove('active');
      }
    });

    // Control visibility of panels
    const shapeSelectorSection = $('trailShapeSelectorSection');
    const stickerCustomizationSection = $('stickerCustomizationSection');
    const cardActions = $('trailCardActions');
    const stickerActions = $('trailStickerActions');

    if (mode === 'card') {
      if (shapeSelectorSection) shapeSelectorSection.style.display = 'block';
      document.querySelectorAll('#trailShapeSelector .btn-shape-pill').forEach(btn => btn.style.display = 'inline-flex');
      if (stickerCustomizationSection) stickerCustomizationSection.style.display = 'none';
      if (cardActions) cardActions.style.display = 'flex';
      if (stickerActions) stickerActions.style.display = 'none';
    } else if (mode === 'transparent') {
      // Real route transparent sticker
      if (shapeSelectorSection) shapeSelectorSection.style.display = 'none';
      if (stickerCustomizationSection) stickerCustomizationSection.style.display = 'block';
      const privBtn = $('stickerPrivacyBtn');
      if (privBtn) privBtn.style.display = 'inline-flex';
      if (cardActions) cardActions.style.display = 'none';
      if (stickerActions) stickerActions.style.display = 'flex';
    } else if (mode === 'creative') {
      // Creative shapes transparent sticker
      if (shapeSelectorSection) shapeSelectorSection.style.display = 'block';
      document.querySelectorAll('#trailShapeSelector .btn-shape-pill').forEach(btn => {
        btn.style.display = (btn.getAttribute('data-shape') === 'real') ? 'none' : 'inline-flex';
      });
      if (selectedTrailShape === 'real') {
        selectedTrailShape = 'thumb';
        applyTrailShape('thumb');
      }
      if (stickerCustomizationSection) stickerCustomizationSection.style.display = 'block';
      const privBtn = $('stickerPrivacyBtn');
      if (privBtn) privBtn.style.display = 'none';
      if (cardActions) cardActions.style.display = 'none';
      if (stickerActions) stickerActions.style.display = 'flex';
    }

    updateAllTrailVisualizations();
  };

  window.toggleStickerTrailColor = function (color) {
    if (typeof color !== 'string') {
      if (this && this.getAttribute) color = this.getAttribute('data-args');
    }
    if (!color) return;
    try { if (color.startsWith('[')) color = JSON.parse(color)[0]; } catch (e) {}
    stickerTrailColor = color;

    const wBtn = $('stkColorWhiteBtn');
    const gBtn = $('stkColorGreenBtn');
    if (wBtn) {
      if (color === 'white') wBtn.classList.add('active');
      else wBtn.classList.remove('active');
    }
    if (gBtn) {
      if (color === 'green') gBtn.classList.add('active');
      else gBtn.classList.remove('active');
    }
    updateAllTrailVisualizations();
  };

  window.toggleStickerPrivacy = function () {
    stickerPrivacyFilter = !stickerPrivacyFilter;
    const btn = $('stickerPrivacyBtn');
    if (btn) {
      if (stickerPrivacyFilter) btn.classList.add('active');
      else btn.classList.remove('active');
    }
    updateAllTrailVisualizations();
  };

  window.toggleStickerOption = function (opt) {
    if (typeof opt !== 'string') {
      if (this && this.getAttribute) opt = this.getAttribute('data-args');
    }
    if (!opt) return;
    try { if (opt.startsWith('[')) opt = JSON.parse(opt)[0]; } catch (e) {}

    let isActive = false;
    let btn = null;
    if (opt === 'branding') {
      stickerShowBranding = !stickerShowBranding;
      isActive = stickerShowBranding;
      btn = $('stkOptBrandingBtn');
    } else if (opt === 'date') {
      stickerShowDate = !stickerShowDate;
      isActive = stickerShowDate;
      btn = $('stkOptDateBtn');
    } else if (opt === 'stats') {
      stickerShowStats = !stickerShowStats;
      isActive = stickerShowStats;
      btn = $('stkOptStatsBtn');
    } else if (opt === 'calories') {
      stickerShowCalories = !stickerShowCalories;
      isActive = stickerShowCalories;
      btn = $('stkOptCalBtn');
    } else if (opt === 'markers') {
      stickerShowMarkers = !stickerShowMarkers;
      isActive = stickerShowMarkers;
      btn = $('stkOptMarkersBtn');
    }

    if (btn) {
      if (isActive) btn.classList.add('active');
      else btn.classList.remove('active');
    }
    updateAllTrailVisualizations();
  };

  function applyTrailFormat(format) {
    selectedTrailFormat = format;
    const formatBtns = document.querySelectorAll('#trailFormatSelector .btn-format-pill');
    formatBtns.forEach(btn => {
      if (btn.getAttribute('data-format') === format) {
        btn.classList.add('active');
      } else {
        btn.classList.remove('active');
      }
    });

    const card = $('trailPreviewCard');
    if (card) {
      card.classList.remove('format-story', 'format-post');
      card.classList.add(`format-${format}`);
    }
  }

  window.selectTrailFormat = function (format) {
    if (typeof format !== 'string') {
      if (format && format.target) {
        const btn = format.target.closest('[data-format]');
        format = btn ? btn.getAttribute('data-format') : null;
      } else if (this && this.getAttribute) {
        format = this.getAttribute('data-format');
      }
    }
    if (format) applyTrailFormat(format);
  };

  function applyTrailShape(shape) {
    selectedTrailShape = shape;

    // Update Shape Buttons
    const buttons = document.querySelectorAll('#trailShapeSelector .btn-shape-pill');
    buttons.forEach(btn => {
      if (btn.getAttribute('data-shape') === shape) {
        btn.classList.add('active');
      } else {
        btn.classList.remove('active');
      }
    });

    // Re-render the visual trail SVG immediately
    updateAllTrailVisualizations();
  }

  window.selectTrailShareShape = function (shape) {
    if (typeof shape !== 'string') {
      if (shape && shape.target) {
        const btn = shape.target.closest('[data-shape]');
        shape = btn ? btn.getAttribute('data-shape') : null;
      } else if (this && this.getAttribute) {
        shape = this.getAttribute('data-shape');
      }
    }
    if (shape && typeof shape === 'string') {
      applyTrailShape(shape);
    }
  };

  window.closeTrailShareModal = function () {
    const overlay = $('trailShareOverlay');
    if (overlay) overlay.classList.remove('active');
  };

  window.closeTrailShareBackdrop = function (e) {
    if (e.target && e.target.id === 'trailShareOverlay') {
      window.closeTrailShareModal();
    }
  };

  // Launch Share Modal from Live Run Review
  window.openTrailShareFromLiveRun = function () {
    const distKm = parseFloat($('lrtRevDist')?.dataset?.distKm || totalDistanceKm || 0);
    const ms = elapsedMs();
    const timeStr = $('lrtRevTime')?.textContent || fmtDuration(ms);
    const paceStr = $('lrtRevPace')?.textContent || fmtPace(distKm, ms);
    const cal = $('lrtRevCal')?.textContent?.replace(/\D/g, '') || Math.round((ms / 60000) * 8.2);

    openTrailShareModal({
      points: routePoints,
      distKm: distKm,
      timeStr: timeStr,
      paceStr: paceStr,
      cal: cal,
      date: new Date().toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric' })
    });
  };

  // Launch Share Modal from Route History Modal
  window.shareTrailFromRouteModal = function () {
    if (!currentViewRoutePoints || currentViewRoutePoints.length === 0) {
      alert('Route data still loading or unavailable.');
      return;
    }
    const distText = $('rvDistance')?.textContent?.replace(' km', '') || '0';
    openTrailShareModal({
      points: currentViewRoutePoints,
      distKm: parseFloat(distText),
      timeStr: '--:--',
      paceStr: '--:--',
      cal: Math.round(parseFloat(distText) * 65),
      date: 'Saved Run'
    });
  };

  // Capture canvas helper for html2canvas
  async function captureExportBlob(containerId, width, height, isTransparent) {
    if (typeof html2canvas === 'undefined') {
      throw new Error('html2canvas library is not loaded');
    }
    const el = $(containerId);
    if (!el) throw new Error(`Export container ${containerId} not found`);

    const canvas = await html2canvas(el, {
      width: width,
      height: height,
      scale: 1,
      useCORS: true,
      backgroundColor: isTransparent ? null : '#090d14',
      logging: false
    });

    return new Promise(resolve => canvas.toBlob(resolve, 'image/png'));
  }

  // Execute Web Share API or download fallback
  window.executeTrailShare = async function () {
    const btn = $('trailShareActionBtn');
    if (btn) {
      btn.disabled = true;
      btn.innerHTML = '<span class="spinner-border spinner-border-sm me-2"></span>Sharing…';
    }

    try {
      const isStory = selectedTrailFormat === 'story';
      const containerId = isStory ? 'trailShareStoryExport' : 'trailSharePostExport';
      const w = 1080;
      const h = isStory ? 1920 : 1350;

      const blob = await captureExportBlob(containerId, w, h, false);
      const filename = `runrush_trail_${selectedTrailShape}_${selectedTrailFormat}.png`;
      const file = new File([blob], filename, { type: 'image/png' });

      if (navigator.canShare && navigator.canShare({ files: [file] })) {
        await navigator.share({
          title: 'My RunRush Trail',
          text: `Crushed a ${trailShareData.distKm} km run on RunRush! ⚡🏃`,
          files: [file]
        });
      } else {
        const url = URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.href = url;
        a.download = filename;
        document.body.appendChild(a);
        a.click();
        document.body.removeChild(a);
        setTimeout(() => URL.revokeObjectURL(url), 200);
        showToast('Story card downloaded! Ready to share.');
      }
    } catch (err) {
      console.warn('[LiveRun] Share canceled or failed:', err);
    } finally {
      if (btn) {
        btn.disabled = false;
        btn.innerHTML = '<i class="fa-solid fa-share-nodes me-2"></i>Share Story';
      }
    }
  };

  // Download Story (9:16) PNG
  window.downloadTrailStoryPng = async function () {
    const btn = $('trailDownloadStoryBtn');
    if (btn) {
      btn.disabled = true;
      btn.innerHTML = '<span class="spinner-border spinner-border-sm me-1"></span>Rendering…';
    }

    try {
      const blob = await captureExportBlob('trailShareStoryExport', 1080, 1920, false);
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `runrush_trail_story_${selectedTrailShape}.png`;
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      setTimeout(() => URL.revokeObjectURL(url), 200);
      showToast('Story card (1080×1920) downloaded!');
    } catch (err) {
      console.error('[LiveRun] Download failed:', err);
      alert('Could not generate story image. Please try again.');
    } finally {
      if (btn) {
        btn.disabled = false;
        btn.innerHTML = '<i class="fa-solid fa-download me-1"></i>Story (9:16)';
      }
    }
  };

  // Download Post (4:5) PNG
  window.downloadTrailPostPng = async function () {
    const btn = $('trailDownloadPostBtn');
    if (btn) {
      btn.disabled = true;
      btn.innerHTML = '<span class="spinner-border spinner-border-sm me-1"></span>Rendering…';
    }

    try {
      const blob = await captureExportBlob('trailSharePostExport', 1080, 1350, false);
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `runrush_trail_post_${selectedTrailShape}.png`;
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      setTimeout(() => URL.revokeObjectURL(url), 200);
      showToast('Feed post (1080×1350) downloaded!');
    } catch (err) {
      console.error('[LiveRun] Download failed:', err);
      alert('Could not generate post image. Please try again.');
    } finally {
      if (btn) {
        btn.disabled = false;
        btn.innerHTML = '<i class="fa-solid fa-download me-1"></i>Post (4:5)';
      }
    }
  };

  // ─── Transparent Sticker Exports ─────────────────────────────────────────

  // Download Transparent Sticker Story (9:16) PNG
  window.downloadStickerStoryPng = async function () {
    const btn = $('stickerDownloadStoryBtn');
    if (btn) {
      btn.disabled = true;
      btn.innerHTML = '<span class="spinner-border spinner-border-sm me-1"></span>Rendering…';
    }

    try {
      const blob = await captureExportBlob('trailStickerStoryExport', 1080, 1920, true);
      const filename = `runrush_sticker_story_${selectedTrailShape || 'trail'}.png`;
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = filename;
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      setTimeout(() => URL.revokeObjectURL(url), 200);
      showToast('Transparent sticker (1080×1920) downloaded!');
    } catch (err) {
      console.error('[LiveRun] Sticker download failed:', err);
      alert('Could not generate transparent sticker. Please try again.');
    } finally {
      if (btn) {
        btn.disabled = false;
        btn.innerHTML = '<i class="fa-solid fa-download me-1"></i>Story (9:16) Sticker';
      }
    }
  };

  // Download Transparent Sticker Post (4:5) PNG
  window.downloadStickerPostPng = async function () {
    const btn = $('stickerDownloadPostBtn');
    if (btn) {
      btn.disabled = true;
      btn.innerHTML = '<span class="spinner-border spinner-border-sm me-1"></span>Rendering…';
    }

    try {
      const blob = await captureExportBlob('trailStickerPostExport', 1080, 1350, true);
      const filename = `runrush_sticker_post_${selectedTrailShape || 'trail'}.png`;
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = filename;
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      setTimeout(() => URL.revokeObjectURL(url), 200);
      showToast('Transparent sticker (1080×1350) downloaded!');
    } catch (err) {
      console.error('[LiveRun] Sticker download failed:', err);
      alert('Could not generate transparent sticker. Please try again.');
    } finally {
      if (btn) {
        btn.disabled = false;
        btn.innerHTML = '<i class="fa-solid fa-download me-1"></i>Post (4:5) Sticker';
      }
    }
  };

  // Execute Web Share API or download fallback for Transparent Sticker
  window.executeStickerShare = async function () {
    const btn = $('stickerShareActionBtn');
    if (btn) {
      btn.disabled = true;
      btn.innerHTML = '<span class="spinner-border spinner-border-sm me-2"></span>Sharing…';
    }

    try {
      const isStory = selectedTrailFormat === 'story';
      const containerId = isStory ? 'trailStickerStoryExport' : 'trailStickerPostExport';
      const w = 1080;
      const h = isStory ? 1920 : 1350;

      const blob = await captureExportBlob(containerId, w, h, true);
      const filename = `runrush_sticker_${selectedTrailShape}_${selectedTrailFormat}.png`;
      const file = new File([blob], filename, { type: 'image/png' });

      if (navigator.canShare && navigator.canShare({ files: [file] })) {
        await navigator.share({
          title: 'My RunRush Trail Sticker',
          text: `Check out my run on RunRush! ⚡🏃`,
          files: [file]
        });
      } else {
        const url = URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.href = url;
        a.download = filename;
        document.body.appendChild(a);
        a.click();
        document.body.removeChild(a);
        setTimeout(() => URL.revokeObjectURL(url), 200);
        showToast('Transparent sticker downloaded! Add it as a photo sticker in Instagram Stories.');
      }
    } catch (err) {
      console.warn('[LiveRun] Sticker share canceled or failed:', err);
    } finally {
      if (btn) {
        btn.disabled = false;
        btn.innerHTML = '<i class="fa-solid fa-share-nodes me-2"></i>Share Transparent Sticker';
      }
    }
  };

  // ─── Expose Global Actions ───────────────────────────────────────────────
  window.RR_ACTIONS = window.RR_ACTIONS || {};
  window.RR_ACTIONS.closeLiveRunTracker = function() { if (window.closeLiveRunTracker) window.closeLiveRunTracker(); };
  window.RR_ACTIONS.startLiveRun = function() { if (window.startLiveRun) window.startLiveRun(); };
  window.RR_ACTIONS.startAnywayLiveRun = function() { if (window.startAnywayLiveRun) window.startAnywayLiveRun(); };
  window.RR_ACTIONS.toggleLiveRunPause = function() { if (window.toggleLiveRunPause) window.toggleLiveRunPause(); };
  window.RR_ACTIONS.finishLiveRun = function(e) { if (window.finishLiveRun) window.finishLiveRun(e); };
  window.RR_ACTIONS.saveLiveRun = function() { if (window.saveLiveRun) window.saveLiveRun(); };
  window.RR_ACTIONS.discardLiveRun = function() { if (window.discardLiveRun) window.discardLiveRun(); };
  window.RR_ACTIONS.toggleReviewDrawer = function() { if (window.toggleReviewDrawer) window.toggleReviewDrawer(); };
  window.RR_ACTIONS.resumeLiveRunFromReview = function() { if (window.resumeLiveRunFromReview) window.resumeLiveRunFromReview(); };
  window.RR_ACTIONS.fitLiveRunTrail = function() { if (window.fitLiveRunTrail) window.fitLiveRunTrail(); };
  window.RR_ACTIONS.recenterLiveRunMap = function() { if (window.recenterLiveRunMap) window.recenterLiveRunMap(); };
  window.RR_ACTIONS.simulateLiveRunDemo = function() { if (window.simulateLiveRunDemo) window.simulateLiveRunDemo(); };
  window.RR_ACTIONS.dismissSplitToast = function() { if (window.dismissSplitToast) window.dismissSplitToast(); };
  window.RR_ACTIONS.viewRunRoute = function(runId) { if (window.viewRunRoute) window.viewRunRoute(runId); };

  // Trail Share Actions
  window.RR_ACTIONS.openTrailShareFromLiveRun = function() { if (window.openTrailShareFromLiveRun) window.openTrailShareFromLiveRun(); };
  window.RR_ACTIONS.shareTrailFromRouteModal = function() { if (window.shareTrailFromRouteModal) window.shareTrailFromRouteModal(); };
  window.RR_ACTIONS.selectTrailMode = function(arg1, arg2) {
    var mode = (typeof arg1 === 'string') ? arg1 : ((typeof arg2 === 'string') ? arg2 : null);
    if (!mode && this && this.getAttribute) mode = this.getAttribute('data-mode') || this.getAttribute('data-args');
    if (!mode && arg1 && arg1.target && arg1.target.closest) {
      var btn = arg1.target.closest('[data-mode]');
      if (btn) mode = btn.getAttribute('data-mode');
    }
    try { if (mode && typeof mode === 'string' && mode.startsWith('[')) mode = JSON.parse(mode)[0]; } catch(e){}
    if (mode && window.selectTrailMode) window.selectTrailMode(mode);
  };
  window.RR_ACTIONS.toggleStickerTrailColor = function(arg1, arg2) {
    var col = (typeof arg1 === 'string') ? arg1 : ((typeof arg2 === 'string') ? arg2 : null);
    if (!col && this && this.getAttribute) col = this.getAttribute('data-args');
    try { if (col && typeof col === 'string' && col.startsWith('[')) col = JSON.parse(col)[0]; } catch(e){}
    if (col && window.toggleStickerTrailColor) window.toggleStickerTrailColor(col);
  };
  window.RR_ACTIONS.toggleStickerPrivacy = function() { if (window.toggleStickerPrivacy) window.toggleStickerPrivacy(); };
  window.RR_ACTIONS.toggleStickerOption = function(arg1, arg2) {
    var opt = (typeof arg1 === 'string') ? arg1 : ((typeof arg2 === 'string') ? arg2 : null);
    if (!opt && this && this.getAttribute) opt = this.getAttribute('data-args');
    try { if (opt && typeof opt === 'string' && opt.startsWith('[')) opt = JSON.parse(opt)[0]; } catch(e){}
    if (opt && window.toggleStickerOption) window.toggleStickerOption(opt);
  };
  window.RR_ACTIONS.selectTrailFormat = function(arg1, arg2) {
    var fmt = (typeof arg1 === 'string') ? arg1 : ((typeof arg2 === 'string') ? arg2 : null);
    if (!fmt && this && this.getAttribute) fmt = this.getAttribute('data-format');
    if (!fmt && arg1 && arg1.target && arg1.target.closest) {
      var btn = arg1.target.closest('[data-format]');
      if (btn) fmt = btn.getAttribute('data-format');
    }
    if (fmt && window.selectTrailFormat) window.selectTrailFormat(fmt);
  };
  window.RR_ACTIONS.selectTrailShareShape = function(arg1, arg2) {
    var shape = null;
    if (typeof arg1 === 'string') {
      shape = arg1;
    } else if (typeof arg2 === 'string') {
      shape = arg2;
    } else if (this && this.getAttribute) {
      shape = this.getAttribute('data-shape') || (this.dataset ? this.dataset.shape : null);
    }
    if (!shape && arg1 && arg1.target && arg1.target.closest) {
      var btn = arg1.target.closest('[data-shape]');
      if (btn) shape = btn.getAttribute('data-shape');
    }
    if (shape && window.selectTrailShareShape) {
      window.selectTrailShareShape(shape);
    }
  };
  window.RR_ACTIONS.closeTrailShareModal = function() { if (window.closeTrailShareModal) window.closeTrailShareModal(); };
  window.RR_ACTIONS.closeTrailShareBackdrop = function(e) { if (window.closeTrailShareBackdrop) window.closeTrailShareBackdrop(e); };
  window.RR_ACTIONS.executeTrailShare = function() { if (window.executeTrailShare) window.executeTrailShare(); };
  window.RR_ACTIONS.downloadTrailStoryPng = function() { if (window.downloadTrailStoryPng) window.downloadTrailStoryPng(); };
  window.RR_ACTIONS.downloadTrailPostPng = function() { if (window.downloadTrailPostPng) window.downloadTrailPostPng(); };
  window.RR_ACTIONS.downloadStickerStoryPng = function() { if (window.downloadStickerStoryPng) window.downloadStickerStoryPng(); };
  window.RR_ACTIONS.downloadStickerPostPng = function() { if (window.downloadStickerPostPng) window.downloadStickerPostPng(); };
  window.RR_ACTIONS.executeStickerShare = function() { if (window.executeStickerShare) window.executeStickerShare(); };
  window.RR_ACTIONS.toggleVoiceCoach = function() { if (window.toggleVoiceCoach) window.toggleVoiceCoach(); };
  window.RR_ACTIONS.toggleBleHeartRate = function() { if (window.toggleBleHeartRate) window.toggleBleHeartRate(); };
  window.RR_ACTIONS.openRunTrailStory = function(runId) { if (window.openRunTrailStory) window.openRunTrailStory(runId); };
  window.RR_ACTIONS.dismissLiveRunError = function() { if (window.dismissLiveRunError) window.dismissLiveRunError(); };
  window.RR_ACTIONS.toggleTouchLock = function() { if (window.toggleTouchLock) window.toggleTouchLock(); };
  window.RR_ACTIONS.toggleSafetyBeacon = function() { if (window.toggleSafetyBeacon) window.toggleSafetyBeacon(); };
  window.RR_ACTIONS.closeSafetyBeaconPanel = function() { if (window.closeSafetyBeaconPanel) window.closeSafetyBeaconPanel(); };
  window.RR_ACTIONS.startSafetyBeacon = function() { if (window.startSafetyBeacon) window.startSafetyBeacon(); };
  window.RR_ACTIONS.stopSafetyBeacon = function() { if (window.stopSafetyBeacon) window.stopSafetyBeacon(); };
  window.RR_ACTIONS.copyBeaconLink = function() { if (window.copyBeaconLink) window.copyBeaconLink(); };

  // ─── Touch Lock ───────────────────────────────────────────────────────────
  let isTouchLocked = false;
  window.toggleTouchLock = function () {
    isTouchLocked = !isTouchLocked;
    const icon = $('lrtLockIcon');
    const label = $('lrtLockLabel');
    const mapEl = $('liveRunMap');
    if (isTouchLocked) {
      if (icon) icon.className = 'fa-solid fa-lock-open';
      if (label) label.textContent = 'Unlock';
      if (mapEl) mapEl.style.pointerEvents = 'none';
      triggerHaptic(20);
      if (typeof showToast === 'function') showToast('🔒 Screen touches locked. Tap Unlock to interact.');
    } else {
      if (icon) icon.className = 'fa-solid fa-lock';
      if (label) label.textContent = 'Lock';
      if (mapEl) mapEl.style.pointerEvents = '';
      triggerHaptic([20, 20]);
      if (typeof showToast === 'function') showToast('🔓 Screen unlocked');
    }
  };

  window.addEventListener('online', () => {
    const ph = $('lrtOfflineMapPlaceholder');
    if (ph) ph.style.display = 'none';
    if (leafletMap) leafletMap.invalidateSize();
  });
  window.addEventListener('offline', () => {
    const ph = $('lrtOfflineMapPlaceholder');
    if (ph) ph.style.display = 'flex';
  });

  // Dynamic Viewport / Orientation Change Map Reflow for Mobile Devices
  function invalidateActiveLiveMap() {
    const overlay = $('liveRunOverlay');
    if (leafletMap && overlay && overlay.style.display !== 'none') {
      try { leafletMap.invalidateSize(); } catch (_) {}
    }
  }
  window.addEventListener('resize', invalidateActiveLiveMap);
  window.addEventListener('orientationchange', () => {
    setTimeout(invalidateActiveLiveMap, 250);
  });

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', setupFinishHoldListeners);
  } else {
    setupFinishHoldListeners();
  }

})();
