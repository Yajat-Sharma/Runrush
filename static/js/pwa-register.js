/*
 * PWA Registration & Install Prompt
 * Registers the service worker and handles the "Add to Home Screen" prompt.
 */

// ─── Service Worker Registration ────────────────────────────
window.RunRushPWA = window.RunRushPWA || {};
window.RunRushPWA.registrationPromise = 'serviceWorker' in navigator
  ? navigator.serviceWorker.ready
  : Promise.reject(new Error('Service workers are not supported.'));

if ('serviceWorker' in navigator) {
  window.addEventListener('load', async () => {
    // On a first visit there is no older version to update from
    const hadVersion = !!navigator.serviceWorker.controller;
    try {
      const registration = await navigator.serviceWorker.register('/sw.js', {
        scope: '/'
      });
      console.log('[PWA] Service Worker registered, scope:', registration.scope);

      // Listen for SW updates
      registration.addEventListener('updatefound', () => {
        const newWorker = registration.installing;
        if (!newWorker) return;

        newWorker.addEventListener('statechange', () => {
          if (newWorker.state === 'activated' && hadVersion) {
            // New SW activated — show update banner
            showUpdateBanner();
          }
        });
      });
    } catch (error) {
      console.error('[PWA] Service Worker registration failed:', error);
    }
  });

  // Listen for messages from SW (e.g. background sync trigger)
  navigator.serviceWorker.addEventListener('message', (event) => {
    if (event.data?.type === 'SYNC_OFFLINE_RUNS') {
      console.log('[PWA] Background sync message received from SW');
      if (typeof syncOfflineRuns === 'function') {
        syncOfflineRuns();
      }
    }
  });
}

// ─── Install Prompt ─────────────────────────────────────────
let deferredPrompt = null;

window.addEventListener('beforeinstallprompt', (event) => {
  // Prevent the default mini-infobar
  event.preventDefault();
  deferredPrompt = event;

  // Show custom install banner
  showInstallBanner();
});

window.addEventListener('appinstalled', () => {
  console.log('[PWA] App installed successfully');
  deferredPrompt = null;
  hideInstallBanner();
});

// Expose manual install function
window.triggerInstallPrompt = async function() {
  if (deferredPrompt) {
    deferredPrompt.prompt();
    const { outcome } = await deferredPrompt.userChoice;
    console.log('[PWA] Manual install prompt outcome:', outcome);
    if (outcome === 'accepted') {
      deferredPrompt = null;
      hideInstallBanner();
    }
  } else {
    alert("App is already installed or install prompt is not available.");
  }
};

function showInstallBanner() {
  // Don't show if user previously dismissed
  if (localStorage.getItem('pwa-install-dismissed') === 'true') return;

  // Remove existing banner if any
  const existing = document.getElementById('pwaInstallBanner');
  if (existing) existing.remove();

  const banner = document.createElement('div');
  banner.id = 'pwaInstallBanner';
  banner.innerHTML = `
    <div style="
      position: fixed;
      bottom: calc(${document.querySelector('.bottom-tab-nav') ? 148 : 20}px + env(safe-area-inset-bottom, 0px));
      left: 50%;
      transform: translateX(-50%);
      z-index: 10000;
      background: #1D2326;
      border-radius: 24px;
      padding: 16px 20px;
      display: flex;
      align-items: center;
      gap: 14px;
      box-shadow: 0 12px 32px rgba(0, 0, 0, 0.4);
      max-width: 420px;
      width: calc(100% - 32px);
      font-family: 'Inter', sans-serif;
      animation: pwaSlideUp 0.4s ease-out;
    ">
      <div style="flex: 1; min-width: 0;">
        <div style="color: #fff; font-weight: 700; font-size: 0.95rem;">Install RunRush</div>
        <div style="color: rgba(255,255,255,0.6); font-size: 0.8rem; margin-top: 2px;">Add it to your home screen</div>
      </div>
      <button id="pwaInstallBtn" style="
        background: #2BD4F5;
        color: #00232B;
        border: none;
        border-radius: 999px;
        min-height: 44px;
        padding: 0 20px;
        font-weight: 700;
        font-size: 0.85rem;
        cursor: pointer;
        white-space: nowrap;
        transition: transform 0.15s;
      ">Install</button>
      <button id="pwaInstallDismiss" style="
        background: none;
        border: none;
        color: rgba(255,255,255,0.4);
        font-size: 1.2rem;
        cursor: pointer;
        padding: 4px;
        line-height: 1;
      ">&times;</button>
    </div>
  `;

  // Add animation keyframes
  if (!document.getElementById('pwaAnimStyles')) {
    const style = document.createElement('style');
    style.id = 'pwaAnimStyles';
    style.textContent = `
      @keyframes pwaSlideUp {
        from { opacity: 0; transform: translateX(-50%) translateY(30px); }
        to   { opacity: 1; transform: translateX(-50%) translateY(0); }
      }
    `;
    document.head.appendChild(style);
  }

  document.body.appendChild(banner);

  // Install button handler
  document.getElementById('pwaInstallBtn').addEventListener('click', async () => {
    if (!deferredPrompt) return;

    deferredPrompt.prompt();
    const { outcome } = await deferredPrompt.userChoice;
    console.log('[PWA] Install prompt outcome:', outcome);
    deferredPrompt = null;
    hideInstallBanner();
  });

  // Dismiss button handler
  document.getElementById('pwaInstallDismiss').addEventListener('click', () => {
    hideInstallBanner();
    localStorage.setItem('pwa-install-dismissed', 'true');
  });
}

function hideInstallBanner() {
  const banner = document.getElementById('pwaInstallBanner');
  if (banner) {
    banner.style.transition = 'opacity 0.3s';
    banner.style.opacity = '0';
    setTimeout(() => banner.remove(), 300);
  }
}

// ─── Update Banner ──────────────────────────────────────────
function showUpdateBanner() {
  if (localStorage.getItem('pwa-update-dismissed') === 'true') return;
  const existing = document.getElementById('pwaUpdateBanner');
  if (existing) existing.remove();

  const banner = document.createElement('div');
  banner.id = 'pwaUpdateBanner';
  banner.innerHTML = `
    <div style="
      position: fixed;
      top: calc(14px + env(safe-area-inset-top, 0px));
      left: 50%;
      transform: translateX(-50%);
      z-index: 10000;
      background: #1D2326;
      border-radius: 24px;
      padding: 10px 12px 10px 18px;
      display: flex;
      align-items: center;
      gap: 10px;
      box-shadow: 0 12px 32px rgba(0, 0, 0, 0.4);
      max-width: 380px;
      width: calc(100% - 32px);
      font-family: 'Inter', sans-serif;
    ">
      <div style="flex: 1; color: #F5F8F9; font-size: 0.9375rem; font-weight: 600;">
        A new version is ready
      </div>
      <button id="pwaUpdateBtn" style="
        background: #2BD4F5;
        color: #00232B;
        border: none;
        border-radius: 999px;
        min-height: 40px;
        padding: 0 16px;
        font-weight: 700;
        font-size: 0.9375rem;
        cursor: pointer;
        white-space: nowrap;
      ">Update</button>
      <button id="pwaUpdateDismiss" style="
        background: none;
        border: none;
        color: rgba(255, 255, 255, 0.5);
        font-size: 1.1rem;
        cursor: pointer;
        padding: 2px 4px;
        line-height: 1;
      " title="Dismiss notification">&times;</button>
    </div>
  `;

  document.body.appendChild(banner);

  document.getElementById('pwaUpdateBtn').addEventListener('click', () => {
    window.location.reload();
  });

  document.getElementById('pwaUpdateDismiss').addEventListener('click', () => {
    document.getElementById('pwaUpdateBanner')?.remove();
    localStorage.setItem('pwa-update-dismissed', 'true');
  });
}
